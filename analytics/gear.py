"""What the charges on events were for, and what the gear LNL hires in costs beside buying it.

The rules (``ChargeRule``) are read in order, twice. **The kind** is the first match's that names one, else the kind marked
for charges no rule places. **The equipment type**, only for a kind that is gear, is the first match's that decides alone.
With none, the words that match are gathered: one type is the type, and several are a mixed charge, unless the others go
with the first. A priced line on an event whose kind is priced by its gear is LNL's own gear rented out, whatever it is
called. What a person said (``ChargeChoice``) comes before all of it. Working this out writes nothing.
"""
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Min
from django.utils import timezone

from events.models import BaseEvent, EventArbitrary, PullItem, Rental
from events.states import WENT_AHEAD
from finance.models import (ZERO, MultiBilling, MultiBillingCharge, fiscal_year_bounds, fiscal_year_for, money,
                            started_between)

from .charts import (BARS, COLORS, GRAY, MONEY, MOST, STACKED, Answer, Chart, Choice, Series, fy, in_years, narrowing,
                     rental_fee_of, year_labels, year_spans)
from .models import ChargeChoice, ChargeKind, ChargeRule, EquipmentType

BY = Choice('charges', 'Split by', (('equipment', 'Equipment type'), ('kind', 'What it was for')))
OTHER = 'Other types'


@dataclass
class Charge:
    """One charge, wherever it is. ``source`` and ``pk`` name its row, and one with no ``pk`` can't be changed here."""
    source: str
    pk: int
    item: str
    amount: Decimal
    event: str
    event_pk: int
    day: object
    by_gear: bool = False
    kind: object = None
    equipment: object = None
    chosen: bool = False
    splits: list = field(default_factory=list)

    @property
    def year(self):
        return fiscal_year_for(self.day)

    @property
    def parts(self):
        """Its equipment types and how much of it each was. Parts that don't add up leave the rest under its own type."""
        if not self.splits:
            return [(self.equipment, self.amount)]
        rest = self.amount - sum((amount for _, amount in self.splits), ZERO)
        return self.splits + ([(self.equipment, rest)] if rest else [])

    @property
    def unsure(self):
        """Whether a person should look: no rule placed it, or it is several sorts of gear nobody has split."""
        if self.chosen or self.pk is None or self.kind is None:
            return False
        return (self.kind.purpose == ChargeKind.Purpose.UNKNOWN
                or self.equipment is not None and bool(self.equipment.purpose))


class Rules:
    """Every active rule and the rows code has to pick itself, read once."""

    def __init__(self):
        self.kinds = {kind.pk: kind for kind in ChargeKind.objects.all()}
        self.types = {row.pk: row for row in EquipmentType.objects.prefetch_related('goes_with')}
        self.goes_with = {pk: {other.pk for other in row.goes_with.all()} for pk, row in self.types.items()}
        self.rules = [(rule, self._words(rule.pattern), self._words(rule.event_pattern))
                      for rule in ChargeRule.objects.filter(active=True)]

    @staticmethod
    def _words(pattern):
        return re.compile(pattern, re.IGNORECASE) if pattern else None

    def kind_for(self, purpose):
        return next((kind for kind in self.kinds.values() if kind.purpose == purpose), None)

    def type_for(self, purpose):
        return next((row for row in self.types.values() if row.purpose == purpose), None)

    def _matches(self, charge):
        for rule, words, event_words in self.rules:
            if (rule.source and rule.source != charge.source or rule.credit and charge.amount >= 0
                    or words and not words.search(charge.item) or event_words and not event_words.search(charge.event)):
                continue
            yield rule

    def place(self, charge):
        """Say what a charge is, going by the rules."""
        found = list(self._matches(charge))
        if charge.by_gear and charge.amount > 0 and charge.source != 'rental':
            charge.kind = self.kind_for(ChargeKind.Purpose.OWN_GEAR)
        else:
            kind = next((rule.kind_id for rule in found if rule.kind_id), None)
            charge.kind = self.kinds.get(kind) or self.kind_for(ChargeKind.Purpose.UNKNOWN)
        if charge.kind is None or not charge.kind.takes_equipment:
            return
        types = [rule for rule in found if rule.equipment_id]
        alone = next((rule for rule in types if not rule.is_word), None)
        words = list(dict.fromkeys(rule.equipment_id for rule in types))
        if alone is not None:
            charge.equipment = self.types[alone.equipment_id]
        elif not words:
            charge.equipment = self.type_for(EquipmentType.Purpose.UNKNOWN)
        elif set(words[1:]) <= self.goes_with[words[0]]:
            charge.equipment = self.types[words[0]]
        else:
            charge.equipment = self.type_for(EquipmentType.Purpose.MIXED) or self.types[words[0]]


def _held(first, last, narrowed=()):
    return BaseEvent.objects.filter(WENT_AHEAD, started_between(first, last), *narrowed, kind__counts_in_stats=True,
                                    datetime_start__lte=timezone.now()).order_by()


def _day(moment):
    return timezone.localtime(moment).date()


def _on_multibills(events):
    """The charges on multi-bills, each counted once, on the day of the bill's first event."""
    first = dict(MultiBilling.objects.filter(charges__isnull=False).order_by().annotate(
        first=Min('events__datetime_start')).values_list('pk', 'first'))
    held = dict(events.filter(multibillings__in=first).values_list('multibillings', 'event_name'))
    rows = list(MultiBillingCharge.objects.filter(multibilling__in=held))
    totals = _bill_totals({row.multibilling_id for row in rows if row.kind == row.PERCENT})
    for row in rows:
        bill = row.multibilling_id
        amount, fee = row.amounts(totals.get(bill, ZERO))
        source = 'rental' if row.kind == row.RENTAL else 'multibill'
        yield Charge(source, row.pk, row.description, amount, held[bill], None, _day(first[bill])), fee


def _bill_totals(bills):
    """What the events on each of these multi-bills come to, which a percentage on it is of. Priced all at once."""
    from finance.calculators import event_prices
    on = list(MultiBilling.objects.filter(pk__in=bills).order_by().values_list('pk', 'events')) if bills else []
    prices, totals = event_prices({event for _, event in on if event is not None}), Counter()
    for bill, event in on:
        totals[bill] += prices.get(event, ZERO)
    return totals


def load(first, last, narrowed=(), rules=None):
    """Every charge on the events held between two days, each placed by a person or by the rules. LNL's fee on what is
    hired in for one event isn't here: it is worked out from the show (``charts.rental_fee_of``)."""
    rules, events = rules or Rules(), _held(first, last, narrowed)
    on = {'event__in': events.values('pk')}
    about = ('event__event_name', 'event', 'event__datetime_start', 'event__kind__priced_by_gear')
    found = [(Charge('rental', pk, item, money(price * number), name, event, _day(start), by_gear), 'rental')
             for pk, item, price, number, name, event, start, by_gear in Rental.objects.filter(**on).values_list(
                 'pk', 'name', 'cost', 'quantity', *about)]
    found += [(Charge('oneoff', pk, item, money(price * number), name, event, _day(start), by_gear), 'oneoff')
              for pk, item, price, number, name, event, start, by_gear in EventArbitrary.objects.filter(**on).values_list(
                  'pk', 'key_name', 'key_value', 'key_quantity', *about)]
    fees = []
    for charge, fee in _on_multibills(events):
        found.append((charge, 'multibill'))
        if fee:
            fees.append(Charge('fee', None, charge.item, fee, charge.event, None, charge.day,
                               kind=rules.kind_for(ChargeKind.Purpose.RENTAL_FEE)))
    chosen = {}
    for choice in ChargeChoice.objects.prefetch_related('splits'):
        for column in ('rental', 'oneoff', 'multibill'):
            if getattr(choice, column + '_id'):
                chosen[column, getattr(choice, column + '_id')] = choice
    for charge, column in found:
        choice = chosen.get((column, charge.pk))
        if choice is None:
            rules.place(charge)
        else:
            charge.chosen = True
            charge.kind, charge.equipment = rules.kinds[choice.kind_id], rules.types.get(choice.equipment_id)
            charge.splits = [(rules.types[split.equipment_id], split.amount) for split in choice.splits.all()]
        charge.column = column
    for item in PullItem.objects.filter(event__kind__priced_by_gear=True, unit_price__isnull=False,
                                        **on).select_related('event'):
        charge = Charge('gear', None, item.item, money(item.totalcost), item.event.event_name, item.event_id,
                        _day(item.event.datetime_start), True)
        rules.place(charge)
        found.append((charge, 'gear'))
    return [charge for charge, _ in found if charge.amount] + fees


def for_page(ask, rules=None):
    """The charges of the fiscal years a page was asked for, narrowed as the rest of it is."""
    first, last = fiscal_year_bounds(min(ask.years))[0], fiscal_year_bounds(max(ask.years))[1]
    return load(first, min(last, ask.today), narrowing(ask), rules)


def _grouped(groups, years, order):
    """The biggest groups by name, the rest as one, each with a figure for every year."""
    totals = {name: sum(by_year.values(), ZERO) for name, by_year in groups.items()}
    ranked = sorted(groups, key=lambda name: (-totals[name], order.get(name, 0), name))
    kept, rest = (ranked, []) if len(ranked) <= MOST else (ranked[:MOST - 1], ranked[MOST - 1:])
    series = [Series(name, [groups[name][year] for year in years], color) for name, color in zip(kept, COLORS)]
    if rest:
        series.append(Series(OTHER, [sum((groups[name][year] for name in rest), ZERO) for year in years],
                             COLORS[len(kept)]))
    return series


def spending(data, ask):
    """What each year's charges were for: gear hired in by its type, or every charge by its kind. Credits come off
    something else, so they are in the table and not in a bar."""
    work, charges = data
    years, groups, credits = sorted(ask.years), defaultdict(lambda: Counter()), Counter()
    by = BY.of(ask)
    for charge in charges:
        if charge.kind is None:
            continue
        if by == 'equipment':
            if charge.kind.purpose == ChargeKind.Purpose.HIRED:
                for equipment, amount in charge.parts:
                    groups[str(equipment or 'No type')][charge.year] += amount
        elif charge.amount > 0:
            groups[charge.kind.name][charge.year] += charge.amount
        else:
            credits[charge.year] += charge.amount
    if by == 'kind':
        fee = ChargeKind.objects.filter(purpose=ChargeKind.Purpose.RENTAL_FEE).first()
        for item in in_years(work, ask):
            if rental_fee_of(item) and fee is not None:
                groups[fee.name][fiscal_year_for(item.day)] += rental_fee_of(item)
    unsure = sum(1 for charge in charges if charge.unsure and (
        by == 'kind' or charge.kind.purpose == ChargeKind.Purpose.HIRED))
    covers = ('What hired-in gear cost, passed on to clients at that price.' if by == 'equipment' else
              'Every charge that is not a service or an extra.' + (
                  ' Credits are in the table.' if any(credits.values()) else ''))
    if unsure:
        covers += ' %d %s to be sorted by a person.' % (unsure, 'charge needs' if unsure == 1 else 'charges need')
    series = [each for each in _grouped(groups, years, {})]
    for each in series:
        each.data = [Decimal(value) for value in each.data]
    if by == 'kind' and any(credits.values()):
        series.append(Series('Credits', [Decimal(credits[year]) for year in years], GRAY, drawn=False))
    return Answer(year_labels(ask), series, 'Fiscal year', unit=MONEY, shape=STACKED, covers=covers, spans=year_spans(ask),
                  title='Gear we hire in' if by == 'equipment' else 'Charges besides services', empty='No charges')


def buy_or_rent(data, ask):
    """What hiring each type costs in an average whole year, beside what buying it would, for types with a price typed in
    and the ones LNL hires most."""
    _, charges = data
    whole = [year for year in sorted(ask.years) if year < ask.fiscal_year]
    spend = Counter()
    for charge in charges:
        if charge.kind is not None and charge.kind.purpose == ChargeKind.Purpose.HIRED and charge.year in whole:
            for equipment, amount in charge.parts:
                if equipment is not None and not equipment.purpose:
                    spend[equipment.pk] += amount
    rows = []
    for equipment in EquipmentType.objects.filter(purpose=''):
        yearly = money(spend[equipment.pk] / Decimal(len(whole))) if whole else ZERO
        if yearly <= 0 and equipment.purchase_price is None:
            continue
        saved = money(yearly * equipment.replace_percent / Decimal(100) - (equipment.yearly_upkeep or ZERO))
        payback = (round(equipment.purchase_price / saved, 1)
                   if equipment.purchase_price is not None and saved > 0 else None)
        rows.append((equipment, yearly, equipment.purchase_price, saved if equipment.purchase_price is not None else None,
                     payback))
    rows.sort(key=lambda row: (row[2] is None, -row[1]))
    priced = any(row[2] is not None for row in rows)
    span = '%s to %s' % (fy(whole[0]), fy(whole[-1])) if whole else ''
    covers = 'The average whole year, %s.' % span
    if not priced:
        covers += ' No purchase prices are typed in yet, so nothing here says when buying would pay off.'
    return Answer([row[0].name for row in rows],
                  [Series('Hired in a year', [row[1] for row in rows], COLORS[0]),
                   Series('Price to buy', [row[2] for row in rows], COLORS[1], drawn=priced),
                   Series('Saved a year by buying', [row[3] for row in rows], GRAY, drawn=False),
                   Series('Years to pay off', [row[4] for row in rows], GRAY, unit='count', drawn=False)],
                  'Equipment type', unit=MONEY, shape=BARS, covers=covers, missing='No price typed in, or it never pays off',
                  empty='No gear hired in before this year')


#: The two charts the Money tab adds, each given the shows and the charges.
CHARTS = (
    Chart('charges', 'Gear we hire in', spending, lambda ask: [BY.select(ask)], all_years=True),
    Chart('buy-or-rent', 'Buy or rent', buy_or_rent, all_years=True),
)
