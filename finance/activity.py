"""
What LNL's work was worth, and who it was for, read from the events app.

The ledger knows what was paid. This module answers a different question
(what LNL *did*) from the events lnldb holds: every approved event that has
run, whether or not anybody was charged for it, at the prices frozen on it when
it was quoted or billed, else at its own price list.
From FY27 an SGA-funded show is charged only for its sub-rentals and one-off
charges, so it brings in little or nothing, but the work and the wear on the
gear are the same as any other show's. Comparing what each kind of client used
means pricing every show.

**Service value** is what the events app would charge for LNL's own services
and extras, after its discounts and fees: ``Event2019.lnl_services_subtotal``.
It leaves out two things the client may also be charged for, because neither is
LNL's work or LNL's gear: hired-in gear (passed through at cost, plus a fee)
and one-off charges.

Pricing one show through the model costs a query for every service on it, and
a report prices hundreds. :class:`PriceBook` loads every price once and
:func:`load_work` works the same figures out in memory, line by line, with the
discounts and fees shared out across the lines they apply to so that each
service, each category and each show add up to the cent. The arithmetic
mirrors the events app's; ``finance.tests.test_activity`` holds the two
together.
"""
import datetime
import decimal
from collections import OrderedDict

from django.db.models import Prefetch, Q
from django.utils import timezone
from django.utils.functional import cached_property

from events import terms
from events.states import WENT_AHEAD

from finance.models import (ZERO, ClientType, client_of, client_type_answer, fiscal_year_for, money,
                            started_between)

#: Who a show was for, as the reports group them. A client on the student
#: organization Workday fund (810, set in the Finance Configuration) is a
#: student organization; any other fund is a department or an outside client
#: billed at full rates; no fund on the event or its client cannot be placed.
#: An event LNL put on itself is neither, whatever client it is on.
#: Its client's category says so first. See :func:`finance.models.client_type_answer`.
CLIENT_GROUPS = OrderedDict((
    (ClientType.STUDENT_ORG, 'Student organizations'),
    (ClientType.DEPARTMENT, 'Departments and external'),
    (ClientType.INTERNAL, "LNL's own events"),
    (ClientType.UNKNOWN, 'Not classified'),
))


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------

CENT = decimal.Decimal('0.01')

#: The categories the events app's original discount covers: 15% off these
#: services, and every extra, on a show that has both lighting and sound.
OLD_DISCOUNT_CATEGORIES = ('Lighting', 'Sound', 'Rigging', 'Power')
OLD_DISCOUNT_RATE = decimal.Decimal('.15')


class PriceBook:
    """ Every price-list price, discount and fee rate, loaded once. """

    def __init__(self):
        from events.models import DiscountPrice, ExtraPrice, FeePrice, ServicePrice

        self.services = {(row.service_id, row.pricelist_id): row.cost
                         for row in ServicePrice.objects.all()}
        self.extras = {(row.extra_id, row.pricelist_id): row.cost
                       for row in ExtraPrice.objects.all()}
        self.discounts = {(row.discount_id, row.pricelist_id): row.percent
                          for row in DiscountPrice.objects.all()}
        self.fees = {(row.fee_id, row.pricelist_id): row.percent
                     for row in FeePrice.objects.all()}


class Prices(dict):
    """
    ``{event pk: price}``, with the :class:`PriceBook` they are worked out from,
    loaded when the first price is needed. A page hands one around, so each
    event is priced once and the book is loaded once.
    """

    @cached_property
    def book(self):
        return PriceBook()


def _as_lists(*names):
    """
    Prefetches that put each relation on the show as a plain list named
    ``priced_`` and the relation's name. A plain prefetch builds a manager and
    a queryset for every show and relation, nearly all of them empty, which
    took longer than the rest of the pricing together.
    """
    return [Prefetch(name, to_attr='priced_%s' % name) for name in names]


def priced_shows(*filters, related=(), priced=True, costs=True):
    """
    Every show matching ``filters``, 2019 events and then 2012 ones, each with
    what its price is worked out from loaded, and ``related`` besides: what
    :func:`event_price` and :class:`Work` read.

    ``priced=False`` leaves out the services, extras, discounts and fees, and
    ``costs=False`` the hired gear, one-off charges and pull list, for a
    reader that never asks for those figures. Each is several queries and most
    of the time a long list takes.
    """
    from events.models import Event, Event2019

    new, old = Event2019.objects.filter(*filters), Event.objects.filter(*filters)
    new_loads, old_loads = list(related), list(related)
    if priced:
        new = new.select_related('pricelist')
        old = old.select_related('lighting__category', 'sound__category', 'projection__category')
        new_loads += [*_as_lists('serviceinstance_set', 'extrainstance_set', 'discount_rows', 'fee_rows'),
                      'priced_serviceinstance_set__service__category', 'priced_extrainstance_set__extra__category',
                      'priced_discount_rows__discount__categories', 'priced_fee_rows__fee__categories']
        old_loads += [*_as_lists('otherservices', 'extrainstance_set'),
                      'priced_otherservices__category', 'priced_extrainstance_set__extra__category']
    if costs:
        new_loads += _as_lists('rentals', 'arbitraryfees', 'pull_list')
        old_loads += _as_lists('rentals', 'arbitraryfees')
    yield from new.prefetch_related(*new_loads)
    yield from old.prefetch_related(*old_loads)


class Line:
    """
    One priced thing on a show: a service, or an extra and how many of it.

    ``amount`` is its price; ``net`` is its price after its share of the
    show's discounts and fees, so the lines of a show add up to its value.
    """

    SERVICE, EXTRA = 'service', 'extra'

    def __init__(self, kind, item, category, quantity, amount):
        self.kind = kind
        self.item = item
        self.category = category
        self.quantity = quantity
        self.amount = amount
        self.net = amount

    @property
    def key(self):
        """ What the line is, across shows: ``('service', pk)`` or ``('extra', pk)``. """
        return (self.kind, self.item.pk)

    @property
    def category_name(self):
        return self.category.name if self.category is not None else 'Other'


def _allocate(amount, weights):
    """
    ``amount`` split across ``weights`` in proportion, to the cent, adding up
    to ``amount`` exactly: each part is rounded down and the cents left over
    go to the parts that lost the most to rounding.
    """
    total = sum(weights, ZERO)
    if not total:
        return [ZERO for _ in weights]
    cents = int((amount / CENT).to_integral_value())
    raw = [decimal.Decimal(cents) * weight / total for weight in weights]
    parts = [int(share) for share in raw]
    left = cents - sum(parts)
    for index in sorted(range(len(raw)), key=lambda i: parts[i] - raw[i])[:left]:
        parts[index] += 1
    return [decimal.Decimal(part) * CENT for part in parts]


def _share_out(lines, amount, sign):
    """ Take ``amount`` off (``sign`` -1) or add it to (+1) ``lines``, by price. """
    for line, part in zip(lines, _allocate(amount, [line.amount for line in lines])):
        line.net += sign * part


def _percent_of(total, percent):
    """ A discount or fee, as the events app works it out: rounded down to the cent. """
    value = total * decimal.Decimal(percent) / decimal.Decimal('100')
    return value.quantize(CENT, rounding=decimal.ROUND_DOWN)


def _lines_2019(event, book):
    """ A 2019 event's services and extras, priced and with discounts and fees shared out. A frozen price wins. """
    pricelist = event.pricelist_id
    lines = []
    for instance in event.priced_serviceinstance_set:
        service = instance.service
        cost = instance.frozen_unit_price
        if cost is None and pricelist:
            cost = book.services.get((service.pk, pricelist))
        lines.append(Line(Line.SERVICE, service, service.category, 1,
                          service.base_cost if cost is None else cost))
    for instance in event.priced_extrainstance_set:
        extra = instance.extra
        cost = instance.frozen_unit_price
        if cost is None and pricelist:
            cost = book.extras.get((extra.pk, pricelist))
        cost = extra.cost if cost is None else cost
        lines.append(Line(Line.EXTRA, extra, extra.category, instance.quant,
                          instance.quant * cost))

    if not event.uses_new_discounts:
        # Event2019.discount_applied and discount_value.
        names = {line.category_name for line in lines if line.kind == Line.SERVICE}
        if 'Lighting' in names and 'Sound' in names:
            covered = [line for line in lines
                       if line.kind == Line.EXTRA or line.category_name in OLD_DISCOUNT_CATEGORIES]
            total = sum((line.amount for line in covered), ZERO)
            discount = (total * OLD_DISCOUNT_RATE).quantize(CENT, rounding=decimal.ROUND_DOWN)
            _share_out(covered, discount, -1)
        return lines

    # Event2019.get_discount_values and get_fee_values: each one only with a
    # frozen rate or a price list that gives it one, over the categories it names.
    for rows, rates, sign in ((event.priced_discount_rows, book.discounts, -1),
                              (event.priced_fee_rows, book.fees, 1)):
        for row in rows:
            adjustment, percent = row.item, row.frozen_percent
            if percent is None and pricelist:
                percent = rates.get((adjustment.pk, pricelist))
            if percent is None:
                continue
            categories = {category.pk for category in adjustment.categories.all()}
            covered = [line for line in lines if line.category is not None and
                       line.category.pk in categories]
            total = sum((line.amount for line in covered), ZERO)
            if total:
                _share_out(covered, _percent_of(total, percent), sign)
    return lines


def _lines_legacy(event):
    """
    A 2012 event's services and extras, as ``Event.cost_total`` prices them:
    list prices, extras only in the four categories it counts, and 15% off the
    lighting and sound services when the show has both.
    """
    lines = [Line(Line.SERVICE, service, service.category, 1, service.base_cost)
             for service in (event.lighting, event.sound, event.projection)
             if service is not None]
    lines += [Line(Line.SERVICE, service, service.category, 1, service.base_cost)
              for service in event.priced_otherservices]
    lines += [Line(Line.EXTRA, instance.extra, instance.extra.category, instance.quant,
                   instance.quant * instance.extra.cost)
              for instance in event.priced_extrainstance_set
              if instance.extra.category.name in ('Lighting', 'Sound', 'Projection', 'Misc')]
    if event.lighting is not None and event.sound is not None:
        discount = money((event.lighting.base_cost + event.sound.base_cost) * OLD_DISCOUNT_RATE)
        _share_out(lines[:2], discount, -1)
    return lines


def event_price(event, book):
    """
    What the events app charges for a show, ``cost_total``, worked out in
    memory from ``book`` and a show from :func:`priced_shows`, which comes with
    its services, extras, discounts, fees, rentals and one-off charges.

    It follows the model step for step, quirks included, because a multi-bill
    is shared out by it and the share has to be what the model would give: a
    2019 show on the original discount leaves its hired gear out, fee and all,
    so an SGA-funded one of those comes to its one-off charges alone; a 2012
    show's discount is not rounded. ``finance.tests.test_activity``
    holds it to the model.
    """
    from events.models import Event, Event2019

    oneoffs = sum((fee.totalcost for fee in event.priced_arbitraryfees), ZERO)
    if isinstance(event, Event2019):
        services = sum((line.net for line in _lines_2019(event, book)), ZERO)
        # LNL's own gear rented out takes no discount or fee, and like its services SGA-funded doesn't pay it
        gear = _gear(event)
        rentals = event.priced_rentals
        # The original discount never charged for hired gear, so there is no fee to take back off.
        rental_fee = _rental_fee(event, rentals) if event.uses_new_discounts else ZERO
        if event.uses_new_discounts:
            before_sga = (services + oneoffs + gear + sum((rental.totalcost for rental in rentals), ZERO)
                          + rental_fee)
        else:
            before_sga = services + oneoffs + gear
        if event.is_sga_funded:
            return before_sga - services - gear - rental_fee
        return before_sga
    if isinstance(event, Event):
        total = sum((service.base_cost for service in (event.lighting, event.sound, event.projection)
                     if service is not None), ZERO)
        total += sum((service.base_cost for service in event.priced_otherservices), ZERO)
        total += sum((instance.quant * instance.extra.cost for instance in event.priced_extrainstance_set
                      if instance.extra.category.name in ('Lighting', 'Sound', 'Projection', 'Misc')),
                     ZERO)
        if event.lighting is not None and event.sound is not None:
            total -= (decimal.Decimal(event.sound.base_cost + event.lighting.base_cost)
                      * OLD_DISCOUNT_RATE)
        return total + oneoffs
    return getattr(event, 'cost_total', ZERO)


# ---------------------------------------------------------------------------
# Every show in a stretch of time
# ---------------------------------------------------------------------------

class Work:
    """
    One show: who it was for, what LNL brought to it, and what that was worth.

    ``lines`` is ``None`` for a show loaded without its prices, which can be
    counted and placed but has no value. Its hired gear, one-off charges and
    own gear are added up when first asked for, so a show loaded without them
    (:func:`load_work` with ``costs=False``) fails loudly there instead of
    reading as $0.
    """

    def __init__(self, event, lines, billed):
        self.event = event
        self.lines = lines
        self.billed = billed
        self.day = timezone.localtime(event.datetime_start).date()
        self.client = client_of(event)
        answer = client_type_answer(event)
        self.client_type, self.is_external = answer.group, answer.external
        self.is_sga_funded = getattr(event, 'is_sga_funded', False)

    @cached_property
    def rental_items(self):
        return sum((rental.quantity for rental in self.event.priced_rentals), 0)

    @cached_property
    def rental_cost(self):
        return sum((money(rental.totalcost) for rental in self.event.priced_rentals), ZERO)

    @cached_property
    def rental_fee(self):
        return _rental_fee(self.event, self.event.priced_rentals)

    @cached_property
    def oneoff_cost(self):
        return sum((money(fee.totalcost) for fee in self.event.priced_arbitraryfees), ZERO)

    @cached_property
    def gear_cost(self):
        return money(_gear(self.event))

    @property
    def value(self):
        """ The show's service value: every line after discounts and fees. """
        return sum((line.net for line in self.lines), ZERO)

    @property
    def full_price(self):
        """
        What the show costs at full price: its service value, its one-off
        charges, LNL's own gear rented out, the gear hired in for it and LNL's
        fee on that gear.
        """
        return self.value + self.oneoff_cost + self.gear_cost + self.rental_cost + self.rental_fee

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


def _gear(event):
    """
    LNL's own gear rented out on a 2019 event, as ``Event2019.gear_total``
    adds it up from the priced lines of its prefetched pull list. A 2012
    event has none.
    """
    if not hasattr(event, 'pricelist_id'):
        return ZERO
    return sum((line.totalcost for line in event.priced_pull_list if line.charged), ZERO)


def _rental_fee(event, rentals):
    """
    LNL's fee on a 2019 event's hired gear, as ``Event2019.rental_fee_total``
    works it out. A 2012 event charged none.
    """
    if not hasattr(event, 'pricelist_id'):
        return ZERO
    percent = event.rental_fee_percent
    applicable = sum((decimal.Decimal(rental.totalcost) for rental in rentals
                      if rental.rental_fee_applied), ZERO)
    return (applicable * decimal.Decimal(percent) / 100).quantize(CENT, rounding=decimal.ROUND_DOWN)


def load_work(first=None, last=None, today=None, billed=True, related=(), priced=True, costs=True, filters=()):
    """
    Every approved show that ran between ``first`` and ``last`` (and has
    started by now, since a show still to come is a booking, not work done)
    priced. Either end may be ``None`` for no limit. Canceled and test events
    are left out.

    ``billed=False`` skips working out what each show was billed, for a reader
    that only wants the work and its prices (the analytics charts): its bills
    are not loaded and ``Work.billed`` is ``None``. ``related`` is anything
    else to load with every show, and ``filters`` any more filters to narrow
    the shows by.

    Such a reader can load less still (see :func:`priced_shows`).
    ``costs=False`` leaves out the hired gear, one-off charges and pull list,
    when only the service lines and their value are read. ``priced=False``
    leaves the prices out as well, for shows that are only counted: their
    ``Work.lines`` is ``None``. What was billed needs both.
    """
    from events.models import Event2019

    from finance.calculators import event_billed, price_multibilled

    today = today or timezone.localdate()
    last = min(last, today) if last is not None else today
    if today == timezone.localdate():
        # A show later today is still to come. A day in the past, as a report or a test passes, is whole.
        filters = (*filters, Q(datetime_start__lte=timezone.now()))

    bills = ('billings', 'multibillings__events') if billed else ()
    shows = list(priced_shows(started_between(first, last), WENT_AHEAD, Q(kind__counts_in_stats=True), *filters,
                              related=('billing_org', 'org', *bills, *related), priced=priced, costs=costs))
    prices = Prices()
    if billed:
        price_multibilled(shows, prices, loaded=shows)
    cache = {'prices': prices}
    def lines(event):
        if not priced:
            return None
        return _lines_2019(event, prices.book) if isinstance(event, Event2019) else _lines_legacy(event)

    out = [Work(event, lines(event), event_billed(event, cache)[0] if billed else None) for event in shows]
    out.sort(key=lambda work: (work.event.datetime_start, work.event.pk))
    return out


def load_coming(states, today=None, related=(), priced=True, filters=()):
    """
    Every show still to come in one of these ``states``, as :func:`load_work`
    gives the ones that have started. They are bookings and not work done, so
    a reader has to show them apart. Hired gear and one-off charges are left
    out, and nothing says what was billed.
    """
    from events.models import Event2019

    today = today or timezone.localdate()
    starts = (Q(datetime_start__gt=timezone.now()) if today == timezone.localdate()
              else started_between(today + datetime.timedelta(days=1)))
    book = PriceBook() if priced else None
    shows = [event for event in priced_shows(starts, Q(state__in=states, costs_billed=False, kind__counts_in_stats=True),
                                             *filters, related=('billing_org', 'org', *related), priced=priced,
                                             costs=False)
             if isinstance(event, Event2019)]
    out = [Work(event, _lines_2019(event, book) if priced else None, None) for event in shows]
    out.sort(key=lambda work: (work.event.datetime_start, work.event.pk))
    return out


def terms_in(fiscal_years):
    """
    The typed-in terms (:mod:`events.terms`) of these fiscal years, in order.
    Each is whole and in the fiscal year its classes start in, so a year reads
    E2, A, B, C, D, E1 and no term is split, though E-Term 1 counts a few days
    into the next year. The Event activity report and the analytics charts
    both ask here, so they put every term in the same year.
    """
    return [term for term in terms.periods() if fiscal_year_for(term.classes_start) in fiscal_years]


def category_names():
    """ The events app's service categories, in its own order (the one set in the admin). """
    from events.models import Category

    return list(Category.objects.values_list('name', flat=True))


def earliest_event_date():
    """ The day the first approved show ran, or ``None`` with none on file. """
    from events.models import BaseEvent

    first = (BaseEvent.objects.filter(WENT_AHEAD, kind__counts_in_stats=True)
             .order_by('datetime_start').values_list('datetime_start', flat=True).first())
    return timezone.localtime(first).date() if first is not None else None
