"""
Every show LNL did in a stretch of time, priced, with who it was for.

A report prices hundreds of shows, and pricing one through the model costs a
query for every service on it, so the prices come from finance's bulk copy of
the events app's arithmetic (:mod:`finance.activity`, held to the model by
``finance.tests.test_activity``). :func:`load_work` loads each kind of event
in one go with everything it is priced from.
"""
from collections import OrderedDict

from django.utils import timezone

from events.models import BaseEvent, Category, Event, Event2019
from events.states import WENT_AHEAD
from finance.activity import PriceBook, lines_2019, lines_legacy, rental_fee_of
from finance.calculators import event_billed
from finance.models import ZERO, ClientType, client_of, client_type_for, money, started_between

#: Who a show was for, as the reports group them: the groups of
#: :func:`finance.models.client_type_for`. A type set on the client places it
#: first; otherwise the student organization Workday fund (810, set in the
#: Finance Configuration) is a student organization and any other fund a
#: department or an outside client billed at full rates; with nothing to go by
#: it cannot be placed. An event LNL put on itself is neither, whatever client
#: it is on.
CLIENT_GROUPS = OrderedDict((
    (ClientType.STUDENT_ORG, 'Student organizations'),
    (ClientType.DEPARTMENT, 'Departments and external'),
    (ClientType.INTERNAL, "LNL's own events"),
    (ClientType.UNKNOWN, 'Not classified'),
))


class Work(object):
    """ One show: who it was for, what LNL brought to it, and what that was worth. """

    def __init__(self, event, lines, billed):
        self.event = event
        self.lines = lines
        self.billed = billed
        self.day = timezone.localtime(event.datetime_start).date()
        self.client = client_of(event)
        self.client_type = client_type_for(event)
        rentals = list(event.rentals.all())
        self.rental_items = sum((rental.quantity for rental in rentals), 0)
        self.rental_cost = sum((money(rental.totalcost) for rental in rentals), ZERO)
        self.rental_fee = rental_fee_of(event, rentals)
        self.oneoff_cost = sum((money(fee.totalcost) for fee in event.arbitraryfees.all()), ZERO)
        self.is_sga_funded = getattr(event, 'is_sga_funded', False)

    @property
    def value(self):
        """ The show's service value: every line after discounts and fees. """
        return sum((line.net for line in self.lines), ZERO)

    @property
    def full_price(self):
        """
        What the show costs at full price: its service value, its one-off
        charges, the gear hired in for it and LNL's fee on that gear.
        """
        return self.value + self.oneoff_cost + self.rental_cost + self.rental_fee

    @property
    def charged(self):
        """
        What the show is charged: an SGA-funded show only its hired gear, at
        cost, and its one-off charges (``Event2019.cost_total``), any other
        show its full price.
        """
        if self.is_sga_funded:
            return self.oneoff_cost + self.rental_cost
        return self.full_price

    def value_in(self, category_name):
        """ The part of its value in one service category. """
        return sum((line.net for line in self.lines if line.category_name == category_name),
                   ZERO)

    def uses(self, category_name):
        """ Whether LNL brought anything in that category. """
        return any(line.category_name == category_name for line in self.lines)


def load_work(first=None, last=None, today=None):
    """
    Every approved show that ran between ``first`` and ``last`` (and no later
    than today, since a show still to come is a booking, not work done)
    priced. Either end may be ``None`` for no limit. Cancelled and test events
    are left out.
    """
    today = today or timezone.localdate()
    last = min(last, today) if last is not None else today
    book = PriceBook()

    def shows(model, *related, **selected):
        queryset = model.objects.filter(started_between(first, last), WENT_AHEAD,
                                        kind__counts_in_stats=True)
        return (queryset.select_related('billing_org', *selected.get('select', ()))
                .prefetch_related('org', 'rentals', 'arbitraryfees', 'billings',
                                  'multibillings__events', 'extrainstance_set__extra__category',
                                  *related))

    cache, out = {}, []
    for event in shows(Event2019, 'serviceinstance_set__service__category',
                       'discount_rows__discount__categories', 'fee_rows__fee__categories',
                       select=('pricelist',)):
        out.append(Work(event, lines_2019(event, book), event_billed(event, cache)[0]))
    for event in shows(Event, 'otherservices__category',
                       select=('lighting__category', 'sound__category', 'projection__category')):
        out.append(Work(event, lines_legacy(event), event_billed(event, cache)[0]))
    out.sort(key=lambda work: (work.event.datetime_start, work.event.pk))
    return out


def category_names():
    """ The events app's service categories, in its own order. """
    return list(Category.objects.order_by('pk').values_list('name', flat=True))


def earliest_event_date():
    """ The day the first approved show ran, or ``None`` with none on file. """
    first = (BaseEvent.objects.filter(WENT_AHEAD, kind__counts_in_stats=True)
             .order_by('datetime_start').values_list('datetime_start', flat=True).first())
    return timezone.localtime(first).date() if first is not None else None
