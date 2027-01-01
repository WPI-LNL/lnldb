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
import copy
import datetime
import decimal
from collections import Counter, OrderedDict
from typing import NamedTuple

from django.db.models import Prefetch, Q, prefetch_related_objects
from django.utils import timezone
from django.utils.functional import cached_property

from events import terms
from events.models import (BaseEvent, Category, Discount, DiscountPrice, Event, Event2019, EventDiscount, EventFee, Extra,
                           ExtraInstance, ExtraPrice, Fee, FeePrice, Service, ServiceInstance, ServicePrice)
from events.states import WENT_AHEAD

# calculators imports this module too, so its names are read as calculators.<name> when called, not copied here.
from finance import calculators
from finance.models import (ZERO, ClientType, as_lists, client_of, client_type_answer, fiscal_year_for, money,
                            started_between)

#: Who a show was for, as the reports group them. The client's category says,
#: or the Workday fund when it doesn't: one marked as student organizations' (a
#: Workday Fund in the admin) is a student organization, any other a department.
#: Outside clients are with the departments, as both are billed at full rates.
#: With no category and no fund a show cannot be placed. An event LNL put on
#: itself is in neither, whatever client it is on. The whole rule is
#: :func:`finance.models.client_type_answer`.
CLIENT_GROUPS = OrderedDict((
    (ClientType.STUDENT_ORG, 'Student organizations'),
    (ClientType.DEPARTMENT, 'Departments and outside clients'),
    (ClientType.INTERNAL, "LNL's own events"),
    (ClientType.UNKNOWN, 'Not classified'),
))


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------

CENT = decimal.Decimal('0.01')

#: The events app's original discount: this much off the services
#: ``Category.OLD_DISCOUNT`` names, and every extra, on a show that has both
#: lighting and sound.
OLD_DISCOUNT_RATE = decimal.Decimal('.15')


class PriceBook:
    """ Every price-list price, discount and fee rate, loaded once. """

    def __init__(self):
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


#: The columns of an event that a price, :class:`Work` or a chart reads. An event has three times as many, and a long list
#: spent most of its time loading them. Any other is still there, at a query for each event that asks, so add it here.
EVENT_COLUMNS = ('polymorphic_ctype', 'kind', 'event_name', 'location', 'submitted_on', 'datetime_start', 'datetime_end',
                 'time_unknown', 'state', 'billing_org', 'lnl_own', 'category_override')
COLUMNS_2019 = ('workday_fund', 'is_sga_funded', 'pricelist', 'uses_new_discounts', 'frozen_rental_fee_percent')
LEVELS_2012 = ('lighting', 'sound', 'projection')

#: The categories of the extras a 2012 event counts, by their ``purpose``.
LEGACY_EXTRAS = ('lighting', 'sound', 'projection', 'misc')


def _put_rows(shows, name, rows, *columns):
    """
    Give each show a plain list named ``name``: the ``columns`` of its rows in
    ``rows``, as tuples. A model instance for every service booked, each with
    its own service looked up, took longer than all the arithmetic.
    """
    held = {show.pk: [] for show in shows}
    if held:
        for event, *values in rows.filter(event__in=held).values_list('event', *columns):
            held[event].append(values)
    for show in shows:
        setattr(show, name, held[show.pk])


def _load_booked(new, old, adjusted):
    """
    What 2019 events (``new``) and 2012 ones (``old``) booked, as lists on
    each: ``priced_services`` of ``(service, frozen price, frozen category's
    pk, its purpose)`` (2012 events' of ``(service, None)``) and ``priced_extras``
    of ``(extra, how many, frozen price, frozen category's pk, its purpose)``.
    ``adjusted`` adds the 2019 events' ``priced_discounts`` and
    ``priced_fees``, each of ``(its pk, frozen percent, the pks of the
    categories it covers)``.
    """
    kept = ('frozen_unit_price', 'frozen_category', 'frozen_category__purpose')
    _put_rows(new, 'priced_services', ServiceInstance.objects, 'service', *kept)
    _put_rows(new + old, 'priced_extras', ExtraInstance.objects, 'extra', 'quant', *kept)
    if old:
        _put_rows(old, 'priced_services', Event.otherservices.through.objects.order_by('service'), 'service')
    # After what was booked, so nothing booked a moment ago is missing from them.
    services = {row.pk: row for row in Service.objects.select_related('category').defer('help_desc')}
    extras = {row.pk: row for row in Extra.objects.select_related('category').defer('desc')}
    for show in new:
        show.priced_services = [(services[pk], *rest) for pk, *rest in show.priced_services]
    for show in new + old:
        show.priced_extras = [(extras[pk], *rest) for pk, *rest in show.priced_extras]
    for show in old:
        levels = [getattr(show, level + '_id') for level in LEVELS_2012]
        show.priced_services = [(services[pk], None) for pk in levels if pk is not None] + [
            (services[pk], None) for pk, in show.priced_services]
    if adjusted:
        for name, rows, model in (('priced_discounts', EventDiscount.objects, Discount),
                                  ('priced_fees', EventFee.objects, Fee)):
            field = model._meta.model_name
            _put_rows(new, name, rows, field, 'frozen_percent', 'frozen_categories')
            covered = {}
            for pk, category in model.categories.through.objects.values_list(field, 'category'):
                covered.setdefault(pk, set()).add(category)
            for show in new:
                setattr(show, name, [
                    (pk, frozen, covered.get(pk, ()) if names is None else {int(category) for category in names})
                    for pk, frozen, names in getattr(show, name)])


def _load_clients(shows):
    """
    The clients of each show that names nobody to bill, which is when
    :func:`client_of` asks for them, as a plain list on the show
    (:func:`finance.models.as_lists`).
    """
    prefetch_related_objects([show for show in shows if show.billing_org_id is None], *as_lists('org'))


def priced_shows(*filters, related=(), priced=True, costs=True, booked=False):
    """
    Every show matching ``filters``, 2019 events and then 2012 ones, each with
    what its price is worked out from loaded, and ``related`` besides: what
    :func:`event_price` and :class:`Work` read.

    ``priced=False`` leaves out the services, extras, discounts and fees
    (``booked=True`` still loads the first two, for ``Work.booked``), and
    ``costs=False`` the hired gear, one-off charges and pull list, for a
    reader that never asks for those figures. Each is several queries and most
    of the time a long list takes.
    """
    new = Event2019.objects.filter(*filters).only(*EVENT_COLUMNS, *COLUMNS_2019)
    old = Event.objects.filter(*filters).select_related(None).only(*EVENT_COLUMNS, *LEVELS_2012)
    new_loads, old_loads = list(related), list(related)
    if priced:
        new_loads.append('pricelist')
    if costs:
        new_loads += _as_lists('rentals', 'arbitraryfees', 'pull_list')
        old_loads += _as_lists('rentals', 'arbitraryfees')
    new, old = list(new.prefetch_related(*new_loads)), list(old.prefetch_related(*old_loads))
    if priced or booked:
        _load_booked(new, old, adjusted=priced)
    return new + old


class Line:
    """
    One priced thing on a show: a service, or an extra and how many of it.

    ``amount`` is its price; ``net`` is its price after its share of the
    show's discounts and fees, so the lines of a show add up to its value.
    ``category`` is today's, which the reports group by. ``priced_as`` is the
    pk and purpose of the one its discounts and fees go by: the one frozen with
    its price, when there is one.
    """

    SERVICE, EXTRA = 'service', 'extra'

    def __init__(self, kind, item, category, quantity, amount, frozen=(None, None)):
        self.kind = kind
        self.item = item
        self.category = category
        self.quantity = quantity
        self.amount = amount
        self.net = amount
        self.priced_as = (category.pk, category.purpose) if frozen[0] is None else frozen

    @property
    def key(self):
        """ What the line is, across shows: ``('service', pk)`` or ``('extra', pk)``. """
        return (self.kind, self.item.pk)

    @property
    def category_name(self):
        return self.category.name if self.category is not None else 'Other'


class Adjustment(NamedTuple):
    """
    What one discount took off a show, or one fee added: which, by its pk (the
    original 15% discount, which is a rule and not a row, has none), and how
    much, always above zero.
    """
    kind: str
    pk: object
    amount: decimal.Decimal

    @property
    def key(self):
        """ Which one it is, across shows. """
        return (self.kind, self.pk)


#: The kinds of :class:`Adjustment`.
DISCOUNT, FEE = 'discount', 'fee'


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


def _lines_2019(event, book, applied=None):
    """
    A 2019 event's services and extras, priced and with discounts and fees
    shared out. A frozen price wins, and so does a frozen category. What each
    discount and fee came to is added to the list ``applied``, if there is
    one, as an :class:`Adjustment`.
    """
    pricelist = event.pricelist_id
    lines, applied = [], [] if applied is None else applied
    for service, cost, *frozen in event.priced_services:
        if cost is None and pricelist:
            cost = book.services.get((service.pk, pricelist))
        lines.append(Line(Line.SERVICE, service, service.category, 1,
                          service.base_cost if cost is None else cost, frozen))
    for extra, quantity, cost, *frozen in event.priced_extras:
        if cost is None and pricelist:
            cost = book.extras.get((extra.pk, pricelist))
        cost = extra.cost if cost is None else cost
        lines.append(Line(Line.EXTRA, extra, extra.category, quantity, quantity * cost, frozen))

    if not event.uses_new_discounts:
        # Event2019.discount_applied and discount_value.
        purposes = {line.priced_as[1] for line in lines if line.kind == Line.SERVICE}
        if 'lighting' in purposes and 'sound' in purposes:
            covered = [line for line in lines
                       if line.kind == Line.EXTRA or line.priced_as[1] in Category.OLD_DISCOUNT]
            total = sum((line.amount for line in covered), ZERO)
            discount = (total * OLD_DISCOUNT_RATE).quantize(CENT, rounding=decimal.ROUND_DOWN)
            _share_out(covered, discount, -1)
            applied.append(Adjustment(DISCOUNT, None, discount))
        return lines

    # Event2019.get_discount_values and get_fee_values: each one only with a
    # frozen rate or a price list that gives it one, over the categories it names.
    for kind, rows, rates, sign in ((DISCOUNT, event.priced_discounts, book.discounts, -1),
                                    (FEE, event.priced_fees, book.fees, 1)):
        for adjustment, percent, categories in rows:
            if percent is None and pricelist:
                percent = rates.get((adjustment, pricelist))
            if percent is None:
                continue
            covered = [line for line in lines if line.priced_as[0] in categories]
            total = sum((line.amount for line in covered), ZERO)
            if total:
                amount = _percent_of(total, percent)
                _share_out(covered, amount, sign)
                applied.append(Adjustment(kind, adjustment, amount))
    return lines


def _legacy_extras(event):
    """ The extras a 2012 event counts, as ``(extra, how many)``. """
    return [(extra, quantity) for extra, quantity, *_ in event.priced_extras
            if extra.category.purpose in LEGACY_EXTRAS]


def _lighting_and_sound(event):
    """ The two services of a 2012 event with both, which are its first two and get 15% off, else none. """
    return [service for service, _ in event.priced_services[:2]] if event.lighting_id and event.sound_id else []


def _lines_legacy(event, applied):
    """
    A 2012 event's services and extras, as ``Event.cost_total`` prices them:
    list prices, extras only in the four categories it counts, and 15% off the
    lighting and sound services when the show has both, which is added to the
    list ``applied``.
    """
    lines = [Line(Line.SERVICE, service, service.category, 1, service.base_cost)
             for service, _ in event.priced_services]
    lines += [Line(Line.EXTRA, extra, extra.category, quantity, quantity * extra.cost)
              for extra, quantity in _legacy_extras(event)]
    both = _lighting_and_sound(event)
    if both:
        discount = money(sum(service.base_cost for service in both) * OLD_DISCOUNT_RATE)
        _share_out(lines[:2], discount, -1)
        applied.append(Adjustment(DISCOUNT, None, discount))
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
        total = sum((service.base_cost for service, _ in event.priced_services), ZERO)
        total += sum((quantity * extra.cost for extra, quantity in _legacy_extras(event)), ZERO)
        total -= sum((service.base_cost for service in _lighting_and_sound(event)), ZERO) * OLD_DISCOUNT_RATE
        return total + oneoffs
    return getattr(event, 'cost_total', ZERO)


# ---------------------------------------------------------------------------
# Every show in a stretch of time
# ---------------------------------------------------------------------------

class Work:
    """
    One show: who it was for, what LNL brought to it, and what that was worth.

    ``lines`` is ``None`` for a show loaded without its prices, which can be
    counted and placed but has no value. ``adjustments`` is what each discount
    and fee on it came to (:class:`Adjustment`). Its hired gear, one-off charges and
    own gear are added up when first asked for, so a show loaded without them
    (:func:`load_work` with ``costs=False``) fails loudly there instead of
    reading as $0.
    """

    def __init__(self, event, lines, billed, adjustments=()):
        self.event = event
        self.lines = lines
        self.adjustments = adjustments
        self.billed = billed
        self.day = timezone.localtime(event.datetime_start).date()
        self.is_sga_funded = getattr(event, 'is_sga_funded', False)

    @cached_property
    def client(self):
        return client_of(self.event)

    @cached_property
    def _answer(self):
        return client_type_answer(self.event)

    @property
    def client_type(self):
        return self._answer.group

    @property
    def is_external(self):
        return self._answer.external

    @property
    def category(self):
        """ The id of the client category that says who it was for, or ``None`` when none does. """
        return self._answer.category

    @cached_property
    def booked(self):
        """
        The names of the service categories the show has a service or an extra
        in. It needs no price, only what was booked (:func:`load_work` with
        ``booked=True`` where ``priced`` is off).
        """
        extras = (_legacy_extras(self.event) if not hasattr(self.event, 'pricelist_id') else self.event.priced_extras)
        return {item.category.name for item, *_ in (*self.event.priced_services, *extras)}

    @cached_property
    def items(self):
        """
        The services and extras the show booked, each keyed as a :class:`Line`
        is: ``('service', pk)`` or ``('extra', pk)``. Loaded with ``booked``,
        so it costs nothing ``booked`` doesn't.
        """
        extras = (_legacy_extras(self.event) if not hasattr(self.event, 'pricelist_id') else self.event.priced_extras)
        return ({(Line.SERVICE, item.pk) for item, *_ in self.event.priced_services}
                | {(Line.EXTRA, item.pk) for item, *_ in extras})

    @cached_property
    def rental_items(self):
        return sum((rental.quantity for rental in self.event.priced_rentals), 0)

    @cached_property
    def rental_cost(self):
        return sum((money(rental.totalcost) for rental in self.event.priced_rentals), ZERO)

    @property
    def hire_is_charged(self):
        """ Whether its price has the hired gear in it: the original discount system and 2012 events leave it out. """
        return getattr(self.event, 'uses_new_discounts', False)

    @property
    def hire_charged(self):
        """ The gear hired in for it, at cost, where that is part of its price. """
        return self.rental_cost if self.hire_is_charged else ZERO

    @cached_property
    def rental_fee(self):
        """ LNL's fee on the gear hired in, where the show was charged one. """
        return _rental_fee(self.event, self.event.priced_rentals) if self.hire_is_charged else ZERO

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
        fee on that gear, where it was charged (``Event2019.cost_total_pre_sga``).
        """
        return self.value + self.oneoff_cost + self.gear_cost + self.hire_charged + self.rental_fee

    @property
    def charged(self):
        """
        What the show is charged, ``Event2019.cost_total``: an SGA-funded show
        only its hired gear, at cost, and its one-off charges, any other show
        its full price.
        """
        if self.is_sga_funded:
            return self.oneoff_cost + self.hire_charged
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


def load_work(first=None, last=None, today=None, billed=True, related=(), priced=True, costs=True, filters=(),
              booked=False, clients=True):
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
    ``Work.lines`` is ``None``. What was billed needs both. ``booked=True``
    with it loads what each show booked all the same, for ``Work.booked``.
    ``clients=False`` leaves out who the shows were for, for a reader that
    never asks: ``Work.client`` and ``client_type`` would each be a query.
    """
    today = today or timezone.localdate()
    last = min(last, today) if last is not None else today
    if today == timezone.localdate():
        # A show later today is still to come. A day in the past, as a report or a test passes, is whole.
        filters = (*filters, Q(datetime_start__lte=timezone.now()))

    # Sharing out a multi-bill needs to know which events are on it, and nothing else about them.
    on_bill = Prefetch('multibillings__events', BaseEvent.objects.non_polymorphic().only('pk'))
    bills = ('billings', on_bill) if billed else ()
    shows = priced_shows(started_between(first, last), WENT_AHEAD, Q(kind__counts_in_stats=True), *filters,
                         related=(*(('billing_org',) if clients else ()), *bills, *related), priced=priced, costs=costs,
                         booked=booked)
    if clients:
        _load_clients(shows)
    prices = Prices()
    if billed:
        calculators.price_multibilled(shows, prices, loaded=shows)
    cache = {'prices': prices}

    out = []
    for event in shows:
        lines, applied = None, []
        if priced:
            lines = (_lines_2019(event, prices.book, applied) if isinstance(event, Event2019)
                     else _lines_legacy(event, applied))
        out.append(Work(event, lines, calculators.event_billed(event, cache)[0] if billed else None, applied))
    out.sort(key=lambda work: (work.event.datetime_start, work.event.pk))
    return out


def service_prices(events):
    """
    ``{event pk: {service category: what the event's services in it cost}}``, for the events with these pks: each at the
    price frozen on it, else its price list's, before discounts and fees. An event with no service has an empty one.
    """
    shows, book, out = priced_shows(Q(pk__in=events), costs=False), PriceBook(), {}
    for event in shows:
        costs = out[event.pk] = {}
        for line in _lines_2019(event, book) if isinstance(event, Event2019) else _lines_legacy(event, []):
            if line.kind == Line.SERVICE:
                costs[line.category_name] = costs.get(line.category_name, ZERO) + line.amount
    return out


def load_any(filters=(), booked=False, clients=True):
    """
    Every event matching ``filters``, whatever its status or its day, as a
    :class:`Work` with no prices: for asking who each was for
    (``Work.client_type``) and, with ``booked``, what it booked. Analytics
    narrows a page by those, which only code can say. ``clients=False``
    leaves out who they were for, for a reader that only asks what was booked.
    """
    shows = priced_shows(*filters, related=('billing_org',) if clients else (), priced=False, costs=False,
                         booked=booked)
    if clients:
        _load_clients(shows)
    return [Work(event, None, None) for event in shows]


def load_coming(states, today=None, related=(), priced=True, filters=(), costs=False):
    """
    Every show still to come in one of these ``states``, as :func:`load_work`
    gives the ones that have started. They are bookings and not work done, so
    a reader has to show them apart. Hired gear and one-off charges are left
    out unless ``costs`` asks for them, and nothing says what was billed.
    """
    today = today or timezone.localdate()
    starts = (Q(datetime_start__gt=timezone.now()) if today == timezone.localdate()
              else started_between(today + datetime.timedelta(days=1)))
    book = PriceBook() if priced else None
    shows = [event for event in priced_shows(starts, Q(state__in=states, costs_billed=False, kind__counts_in_stats=True),
                                             *filters, related=('billing_org', *related), priced=priced,
                                             costs=costs)
             if isinstance(event, Event2019)]
    _load_clients(shows)
    out = [Work(event, _lines_2019(event, book) if priced else None, None) for event in shows]
    out.sort(key=lambda work: (work.event.datetime_start, work.event.pk))
    return out


class OtherList:
    """
    What events would come to on another price list, with ``percent`` on top
    of every price on it.

    :meth:`priced` puts the list's prices and rates where an event keeps its
    frozen ones and prices it again with :func:`_lines_2019`, so the two
    prices can differ only by the list. What the list has no price for keeps
    the one it had. ``missing`` counts the events with each such thing, by its
    :attr:`Line.key` or :attr:`Adjustment.key`.
    """

    def __init__(self, pricelist, percent=ZERO):
        self.pricelist = pricelist
        self.factor = 1 + decimal.Decimal(percent) / 100
        self.book = PriceBook()
        self.missing = Counter()

    def _on_list(self, rows, kind, prices, at, missing):
        """ ``rows`` with the price or rate at index ``at`` of each replaced by the list's. """
        scaled = kind in (Line.SERVICE, Line.EXTRA)
        for row in rows:
            pk = row[0].pk if scaled else row[0]
            price = prices.get((pk, self.pricelist.pk))
            if price is None:
                missing.add((kind, pk))
                yield row
            else:
                yield (*row[:at], money(price * self.factor) if scaled else price, *row[at + 1:])

    def priced(self, work):
        """
        The :class:`Work` of a 2019 event, loaded with its prices
        (:func:`load_work`), as it would be on this list.
        """
        event, missing, applied = copy.copy(work.event), set(), []
        for name, kind, prices, at in (('priced_services', Line.SERVICE, self.book.services, 1),
                                       ('priced_extras', Line.EXTRA, self.book.extras, 2),
                                       ('priced_discounts', DISCOUNT, self.book.discounts, 1),
                                       ('priced_fees', FEE, self.book.fees, 1)):
            setattr(event, name, list(self._on_list(getattr(event, name), kind, prices, at, missing)))
        event.frozen_rental_fee_percent = self.pricelist.rental_fee_percentage
        self.missing.update(missing)
        return Work(event, _lines_2019(event, self.book, applied), None, applied)


def terms_in(fiscal_years):
    """
    The typed-in terms (:mod:`events.terms`) of these fiscal years, in order.
    Each is whole and in the fiscal year its classes start in, so a year reads
    E2, A, B, C, D, E1 and no term is split, though E-Term 1 counts a few days
    into the next year. The Term and year comparison report and the analytics charts
    both ask here, so they put every term in the same year.
    """
    return [term for term in terms.periods() if fiscal_year_for(term.classes_start) in fiscal_years]


def category_names():
    """ The events app's service categories, in its own order (the one set in the admin). """
    return list(Category.objects.values_list('name', flat=True))


def earliest_event_date():
    """ The day the first approved show ran, or ``None`` with none on file. """
    first = (BaseEvent.objects.filter(WENT_AHEAD, kind__counts_in_stats=True)
             .order_by('datetime_start').values_list('datetime_start', flat=True).first())
    return timezone.localtime(first).date() if first is not None else None
