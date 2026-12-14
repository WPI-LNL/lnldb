"""
Every event in a span of fiscal years with every figure the reports read, and every charge line with what it is.

:func:`build_facts` loads each kind of event in one go with what it is priced from, so the number of queries doesn't
grow with the number of events: pricing one show through the model costs a query for every service on it, and a
five-year report prices thousands. The arithmetic is finance's (:mod:`finance.activity`), held to the model by
``finance.tests.test_activity`` and ``analytics.tests.test_facts``. :func:`charge_lines` adds every rental, one-off
charge, multi-bill charge and worked-out rental fee.

An event **counts** when its kind counts in stats, it wasn't called off, and nobody left it out. Each one is at a
**stage**: held (Happened, Reviewed, Closed, or Confirmed and over), booked (Confirmed, still to come) or not confirmed
(Expected, Requested, Accepted).
"""
import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Prefetch
from django.utils import timezone

from analytics.classify import (ChargeLine, Rules, line_for_multibill_charge, line_for_oneoff, line_for_rental)
from analytics.models import ChargeClassification
from events.models import Event, Event2019
from events.states import OFF, State
from finance.activity import PriceBook, event_price_parts, lines_2019, lines_legacy, rental_fee_of
from finance.calculators import event_prices
from finance.models import ZERO, MultiBilling, client_type_answer, fiscal_year_bounds, fiscal_year_for, money

HELD, BOOKED, NOT_CONFIRMED, CALLED_OFF = 'held', 'booked', 'not-confirmed', 'called-off'
STAGE_WORDS = {HELD: 'Held', BOOKED: 'Booked', NOT_CONFIRMED: 'Not confirmed', CALLED_OFF: 'Called off'}

FALL, SPRING = 'Fall', 'Spring'

#: Billing status, in the order the report lists them.
PAID, BILLED, NOT_BILLED, NO_BILL_NEEDED, NOT_BILLABLE, CANCELLED, CANCELLED_BILLED = (
    'Paid', 'Billed, unpaid', 'Not billed', 'No bill needed', 'Not billable', 'Cancelled', 'Cancelled, costs billed')
BILLING_STATUSES = (PAID, BILLED, NOT_BILLED, NO_BILL_NEEDED, NOT_BILLABLE, CANCELLED, CANCELLED_BILLED)

#: Why an event doesn't count, in words.
NOT_COUNTED_KIND, NOT_COUNTED_OFF, NOT_COUNTED_LEFT_OUT = (
    "Its kind doesn't count in stats", 'Called off', 'Left out of analytics')


def stage_of(event, now=None):
    """Held, booked, not confirmed or called off. A confirmed event that has ended is held: the scheduled job that moves
    it to Happened may not have run yet."""
    if event.state in OFF or event.costs_billed:
        return CALLED_OFF
    if event.state in (State.HAPPENED, State.REVIEWED, State.CLOSED):
        return HELD
    if event.state == State.CONFIRMED:
        return HELD if event.datetime_end <= (now or timezone.now()) else BOOKED
    return NOT_CONFIRMED


@dataclass
class EventFact:
    """One event and every figure the reports read about it."""
    event: object
    day: datetime.date
    fiscal_year: int
    stage: str
    why_not: str
    client: object
    payer: object
    client_type: object
    lines: list
    full_price: Decimal
    charged: Decimal
    sga_funded: bool
    rentals_in_price: bool
    rental_fee: Decimal
    billing_status: str
    latest_bill: object = None
    charges: list = field(default_factory=list)

    @property
    def pk(self):
        return self.event.pk

    @property
    def name(self):
        return self.event.event_name

    @property
    def counts(self):
        return not self.why_not

    @property
    def group(self):
        """The client group finance sums by (``ClientType``)."""
        return self.client_type.group

    @property
    def half(self):
        """Fall is the fiscal year's first six months, spring the rest."""
        start = fiscal_year_bounds(self.fiscal_year)[0]
        months = (self.day.year - start.year) * 12 + self.day.month - start.month
        return FALL if months < 6 else SPRING

    @property
    def day_of_year(self):
        """Days since the fiscal year began: 0 on its first day."""
        return (self.day - fiscal_year_bounds(self.fiscal_year)[0]).days

    @property
    def covered_by_sga(self):
        return self.full_price - self.charged

    @property
    def value(self):
        """Service value: every service and extra after its share of discounts and fees."""
        return sum((line.net for line in self.lines), ZERO)

    def value_in(self, category_name):
        return sum((line.net for line in self.lines if line.category_name == category_name), ZERO)

    @property
    def categories(self):
        return {line.category_name for line in self.lines}

    @property
    def pass_through(self):
        return sum((line.amount for line in self.charges if line.kind is not None and line.kind.pass_through), ZERO)

    @property
    def lnl_work(self):
        return self.full_price - self.pass_through


def _classifications():
    return Prefetch('classification', queryset=ChargeClassification.objects.select_related(
        'kind', 'equipment_type', 'vendor').prefetch_related('splits__equipment_type'))


def _events(model, first, last, *related, select=()):
    queryset = model.objects.filter(datetime_start__gte=first, datetime_start__lt=last)
    return (queryset.select_related('kind', 'billing_org', 'billing_org__client_type', 'program', 'group', 'location',
                                    'location__building', 'analytics_exclusion', 'no_bill_needed', *select)
            .prefetch_related('org', 'billings', 'multibillings__org', 'multibillings__events',
                              'extrainstance_set__extra__category',
                              Prefetch('rentals', queryset=_rentals_queryset()),
                              Prefetch('arbitraryfees', queryset=_oneoffs_queryset()), *related))


def _rentals_queryset():
    from events.models import Rental
    return Rental.objects.select_related('vendor', 'classification__kind', 'classification__equipment_type',
                                         'classification__vendor').prefetch_related('classification__splits')


def _oneoffs_queryset():
    from events.models import EventArbitrary
    return EventArbitrary.objects.select_related('classification__kind', 'classification__equipment_type',
                                                 'classification__vendor').prefetch_related('classification__splits')


def _span(first_fy, last_fy):
    """The first and the day after the last moment of the fiscal years, as aware datetimes in local time."""
    tz = timezone.get_current_timezone()
    first = fiscal_year_bounds(first_fy)[0]
    last = fiscal_year_bounds(last_fy)[1] + datetime.timedelta(days=1)
    return (timezone.make_aware(datetime.datetime.combine(first, datetime.time()), tz),
            timezone.make_aware(datetime.datetime.combine(last, datetime.time()), tz))


def billing_status_of(event, latest):
    if stage_of(event) == CALLED_OFF:
        return CANCELLED_BILLED if event.costs_billed and latest is not None else CANCELLED
    if not event.kind.billable:
        return NOT_BILLABLE
    if latest is not None:
        return PAID if latest.date_paid else BILLED
    if getattr(event, 'no_bill_needed', None) is not None:
        return NO_BILL_NEEDED
    return NOT_BILLED


def _latest_bill(event):
    bills = sorted(event.billings.all(), key=lambda b: (b.date_billed, b.pk))
    if bills:
        return bills[-1]
    multis = sorted(event.multibillings.all(), key=lambda m: (m.date_billed, m.pk))
    return multis[-1] if multis else None


def _payer(event, latest, client):
    if isinstance(latest, MultiBilling) and latest.org_id:
        return latest.org
    return client


def _why_not(event):
    if not event.kind.counts_in_stats:
        return NOT_COUNTED_KIND
    if stage_of(event) == CALLED_OFF:
        return NOT_COUNTED_OFF
    if getattr(event, 'analytics_exclusion', None) is not None:
        return NOT_COUNTED_LEFT_OUT
    return ''


def build_facts(first_fy, last_fy, rules=None):
    """An :class:`EventFact` for every event that starts in the fiscal years ``first_fy`` to ``last_fy``, whether it
    counts or not, in the order they start. Each carries its charge lines (:func:`charge_lines` adds the multi-bills')."""
    first, last = _span(first_fy, last_fy)
    book, rules = PriceBook(), rules or Rules()
    facts = []
    for event in _events(Event2019, first, last, 'serviceinstance_set__service__category',
                         'discount_rows__discount__categories', 'fee_rows__fee__categories', select=('pricelist',)):
        facts.append(_fact(event, lines_2019(event, book), book, rules))
    for event in _events(Event, first, last, 'otherservices__category',
                         select=('lighting__category', 'sound__category', 'projection__category')):
        facts.append(_fact(event, lines_legacy(event), book, rules))
    facts.sort(key=lambda fact: (fact.event.datetime_start, fact.pk))
    return facts


def _fact(event, lines, book, rules):
    day = timezone.localtime(event.datetime_start).date()
    price = event_price_parts(event, book, lines if isinstance(event, Event2019) else None)
    latest = _latest_bill(event)
    client_list = list(event.org.all())
    client = event.billing_org if event.billing_org_id else (client_list[0] if client_list else None)
    new = isinstance(event, Event2019) and event.uses_new_discounts
    rentals = list(event.rentals.all())
    fact = EventFact(
        event=event, day=day, fiscal_year=fiscal_year_for(day), stage=stage_of(event), why_not=_why_not(event),
        client=client, payer=_payer(event, latest, client), client_type=client_type_answer(event), lines=lines,
        full_price=money(price.full), charged=money(price.charged), sga_funded=getattr(event, 'is_sga_funded', False),
        rentals_in_price=new, rental_fee=rental_fee_of(event, rentals) if new else ZERO,
        billing_status=billing_status_of(event, latest), latest_bill=latest)
    fact.charges = [_with_classification(line_for_rental(row, event), row, rules) for row in rentals]
    fact.charges += [_with_classification(line_for_oneoff(row, event), row, rules) for row in event.arbitraryfees.all()]
    if fact.rental_fee:
        fee = ChargeLine('rental-fee', "LNL's fee on this event's rentals", fact.rental_fee, event=event,
                         event_name=event.event_name, event_kind_id=event.kind_id)
        fee.kind = rules.rental_fee_kind
        fact.charges.append(fee)
    for line in fact.charges:
        line.fact, line.fiscal_year = fact, fact.fiscal_year
    return fact


def _with_classification(line, row, rules):
    """The line with what it is: its stored classification, or what the rules make of it now (never saved here)."""
    stored = getattr(row, 'classification', None) if _has_classification(row) else None
    line.classification = stored
    if stored is not None:
        line.kind, line.equipment_type, line.splits = stored.kind, stored.equipment_type, list(stored.splits.all())
        line.vendor = line.vendor or stored.vendor
        line.decided_by = stored.source
    else:
        decision = rules.decide(line)
        line.kind, line.equipment_type, line.splits = decision.kind, decision.equipment_type, []
        line.decided_by = 'rule, not saved'
    return line


def _has_classification(row):
    try:
        return row.classification is not None
    except ChargeClassification.DoesNotExist:
        return False


def charge_lines(facts, rules=None):
    """Every charge line on these events, and each multi-bill charge counted once, in the fiscal year of its bill's
    earliest event and only if one of the bill's events is among ``facts``. A charge line from a multi-bill has
    ``fact`` set to that earliest event's fact when it is here."""
    rules = rules or Rules()
    lines = [line for fact in facts for line in fact.charges]
    by_pk = {fact.pk: fact for fact in facts}
    bills = {}
    for fact in facts:
        for bill in fact.event.multibillings.all():
            bills[bill.pk] = bill
    if not bills:
        return lines
    charges = list(_multibill_charges(bills))
    wanted = [event.pk for bill in bills.values() for event in bill.events.all()]
    prices = event_prices(wanted) if any(charge.kind == charge.PERCENT for charge in charges) else {}
    for charge in charges:
        bill = bills[charge.multibilling_id]
        charge.multibilling = bill
        earliest = min(bill.events.all(), key=lambda event: (event.datetime_start, event.pk))
        line = _with_classification(line_for_multibill_charge(charge, prices), charge, rules)
        line.fact = by_pk.get(earliest.pk)
        line.fiscal_year = fiscal_year_for(timezone.localtime(earliest.datetime_start).date())
        lines.append(line)
    return lines


def _multibill_charges(bills):
    from finance.models import MultiBillingCharge
    return (MultiBillingCharge.objects.filter(multibilling__in=list(bills))
            .select_related('classification__kind', 'classification__equipment_type', 'classification__vendor')
            .prefetch_related('classification__splits__equipment_type').order_by('pk'))


def counted(facts, include_not_confirmed=False):
    """The facts that count: their kind counts, they weren't called off or left out, and, unless asked, they are held
    or booked."""
    return [fact for fact in facts if fact.counts and (include_not_confirmed or fact.stage != NOT_CONFIRMED)]


def splits_by_type(line):
    """``[(equipment type, amount)]`` for a line: its splits, or the whole line under its own type."""
    if line.splits:
        return [(split.equipment_type, split.amount) for split in line.splits]
    return [(line.equipment_type, line.amount)]
