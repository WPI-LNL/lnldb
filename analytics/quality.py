"""
What makes the figures less trustworthy, each with where to fix it: the "to check" list.

Every item is worked out from the same facts the reports read (:mod:`analytics.facts`), so the list and the figures
can't disagree about which events count. Nothing here writes.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from analytics.facts import NOT_CONFIRMED, counted
from analytics.models import ChargeKind, EquipmentType
from finance.models import TYPE_FROM_EVENT, MultiBilling, client_type_of_fund, dollars, org_client_type

#: How far a bill may be from its event's price before it is worth a look.
BILL_TOLERANCE = Decimal('0.10')
#: How many rows each item lists.
SHOWN = 50


@dataclass
class Item:
    """One thing to check: what it is, how many, a few of them, and where they are fixed. One that isn't
    ``countable`` is to look over by eye, not a problem: it adds nothing to the count, and may have rows or only a link
    to a list."""
    key: str
    title: str
    why: str
    fix_url: str = ''
    fix_words: str = ''
    rows: list = field(default_factory=list)
    countable: bool = True

    @property
    def count(self):
        return len(self.rows)

    @property
    def shown(self):
        return self.rows[:SHOWN]


@dataclass
class Found:
    """One row of an item: words, and a link to the record, with the event's day when it is about one."""
    words: str
    url: str = ''
    note: str = ''
    day: object = None


def _event_row(fact, note=''):
    return Found(fact.name, fact.event.get_absolute_url(), note, fact.day)


def disagrees_with_fund(org):
    """A client whose type is set on it and puts it in another group than its Workday fund would."""
    if org is None or not org.client_type_id or org.workday_fund is None:
        return False
    return org_client_type(org).group != client_type_of_fund(org.workday_fund)


def find(facts, lines, options, today=None):
    """Every :class:`Item`, in the order the page lists them. ``facts`` and ``lines`` are for the years on the page."""
    today = today or timezone.localdate()
    years = set(options.years)
    mine = [fact for fact in counted(facts, include_not_confirmed=True) if fact.fiscal_year in years]
    keep = {fact.pk for fact in mine}
    my_lines = [line for line in lines if line.fact is not None and line.fact.pk in keep]
    review = reverse('analytics:review')
    items = []

    bills = []
    for fact in mine:
        bill = fact.latest_bill
        if bill is None or isinstance(bill, MultiBilling):
            continue
        if bill.amount < 0 or (fact.charged and abs(bill.amount - fact.charged) > fact.charged * BILL_TOLERANCE):
            bills.append(_event_row(fact, 'billed %s, priced %s' % (dollars(bill.amount), dollars(fact.charged))))
    items.append(Item('bills', 'Bills far from their price',
                      "A bill below zero, or more than 10% away from what its event is priced at. The figures use "
                      "prices, so they aren't moved; the bill may still be wrong.", rows=bills,
                      fix_words='Fix it on the Billing page'))

    items.append(Item('no-payer', 'Events with no client',
                      "A counted event with no payer and no client can't be put under any client type.",
                      rows=[_event_row(fact) for fact in mine if fact.payer is None and fact.client is None]))

    unknown, disagree, seen = [], [], set()
    for fact in mine:
        org = fact.client
        if org is None or org.pk in seen:
            continue
        seen.add(org.pk)
        url = org.get_absolute_url()
        if fact.client_type.type is None and not fact.event.lnl_own:
            unknown.append(Found(org.name, url))
        if disagrees_with_fund(org):
            disagree.append(Found(org.name, url, 'set as %s, fund %s' % (org.client_type, org.workday_fund)))
    clients = reverse('analytics:clients')
    items.append(Item('unknown-clients', 'Clients not classified',
                      "No type set and no Workday fund on file, so their events are under Not classified.",
                      clients + '?show=unknown', 'Set their types', rows=unknown))
    items.append(Item('disagree', 'Client types that disagree with the fund',
                      "Set by hand or loaded as one sort of client while the Workday fund on file says the other. "
                      "Often right (a department paid from the student fund), worth a look.",
                      clients + '?show=disagree', 'Look at them', rows=disagree))

    mixed, gaps, other, no_vendor = [], [], [], []
    for line in my_lines:
        if line.row is None:
            continue
        url = reverse('analytics:split', args=[line.source, line.row.pk])
        words = '%s: %s' % (line.fact.name, line.item)
        if line.equipment_type is not None and line.equipment_type.purpose == EquipmentType.MIXED and not line.splits:
            mixed.append(Found(words, url, dollars(line.amount)))
        if line.splits and line.classification is not None and line.classification.split_gap(line.splits):
            gaps.append(Found(words, url, 'off by %s' % dollars(line.classification.split_gap(line.splits))))
        if (line.kind is not None and line.kind.purpose == ChargeKind.FALLBACK) or \
                (line.equipment_type is not None and line.equipment_type.purpose == EquipmentType.FALLBACK):
            other.append(Found(words, review + '?show=other'))
        if line.kind is not None and line.kind.purpose == ChargeKind.RENTED_IN and line.vendor is None:
            no_vendor.append(Found(words, review + '?show=vendor'))
    items.append(Item('mixed', 'Mixed packages with no split',
                      "Several sorts of gear on one line. Until it is split, buy or rent can't count it toward any one "
                      "sort.", review + '?show=mixed', 'Split them', rows=mixed))
    items.append(Item('gaps', "Splits that don't add up",
                      "Saved with a reason. The figures count the splits as they are.", rows=gaps))
    items.append(Item('other', 'Charge lines still Other',
                      "No rule knew what they were.", review + '?show=other', 'Classify them', rows=other))
    items.append(Item('vendor', 'Hired-in gear with no vendor',
                      "Top vendors can't count it.", review + '?show=vendor', 'Add the vendors', rows=no_vendor))

    items.append(Item('rentals-not-priced', 'Rentals not in the price',
                      "On the old discount system an event's rentals aren't in its price. They still count as "
                      "hired-in spend.", rows=[_event_row(fact) for fact in mine
                                               if not fact.rentals_in_price and fact.event.rentals.all()]))

    items.append(Item('price-problems', 'Prices with a problem',
                      "No price list, or a discount or fee with no percentage, so the price leaves something out.",
                      rows=[_event_row(fact, '; '.join(found)) for fact, found in _price_problems(mine)]))

    items.append(Item('not-confirmed', 'Past events never confirmed',
                      "Asked for, expected or accepted, and over. Confirm them, or call them off.",
                      rows=[_event_row(fact) for fact in mine if fact.stage == NOT_CONFIRMED and fact.day < today]))

    from analytics.crew import SETUP_AND_STRIKE, chief_events, events_without_chief, hours_url, impossible_hours
    items.append(Item('impossible-hours', 'Hours longer than the event',
                      "More hours than the event lasted, plus %s hours for setup and strike: most likely typed "
                      "wrong. The Crew page leaves them out until they are corrected." % SETUP_AND_STRIKE,
                      rows=[Found(row.name, hours_url(row.event),
                                  '%s hours, %s' % (format(row.hours.normalize(), 'f'), who), row.day)
                            for row, who in impossible_hours(options)]))
    items.append(Item('no-chief', 'Held events with no crew chief',
                      "Events that need crew and were held with nobody as crew chief, so nobody owed a report.",
                      rows=[_event_row(fact) for fact in events_without_chief(None, facts, options,
                                                                               chief_events(options))]))

    overridden = [_event_row(fact, '%s, over its client: %s' % (fact.client_type.type, fact.event.client_type_reason))
                  for fact in mine if fact.client_type.source == TYPE_FROM_EVENT]
    items.append(Item('overridden', 'Events counted as another type than their client',
                      "Set on the event's page, with a reason. Listed to look over, not as problems.",
                      rows=overridden, countable=False))

    items.append(Item('likely-kinds', 'Events that may be the wrong kind',
                      "Events of the ordinary kind whose names say rental, internal or placeholder. The events admin "
                      "lists them.", reverse('admin:events_baseevent_changelist'), 'Open the list', countable=False))
    return items


def _price_problems(facts):
    """``(fact, problems)`` for each event whose price has one (``events.pricing.problems``), asking only about events
    where one is possible, so the page doesn't ask about every event."""
    from events.pricing import problems
    for fact in facts:
        event = fact.event
        if not getattr(event, 'uses_new_discounts', False):
            continue
        maybe = (event.pricelist_id is None and event.prices_frozen_on is None) or any(
            row.frozen_percent is None for row in [*event.discount_rows.all(), *event.fee_rows.all()])
        if maybe:
            found = problems(event)
            if found:
                yield fact, found


def count(items):
    """How many things there are to check, all items together. What is only to look over by eye isn't counted."""
    return sum(item.count for item in items if item.countable)
