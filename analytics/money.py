"""The Money tab's charts and tiles: what LNL's own work was worth each year and how much of it was charged, what a typical
event comes to, what gear LNL hires in, and what buying it would save.

The tiles and the first two charts are service value, from prices and not bills, so a mistyped bill can't bend a year. What
LNL passes on at cost (hired-in gear) and one-off charges are in none of it, so the parts of a bar add up to the whole. The
next two charts are of those charges (``charges.py``). The last five, only for people who can see the books, are of what
came in and what was spent (``payments.py``).
"""
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Prefetch
from django.utils.functional import cached_property

from finance.models import ZERO, ClientType, dollars, fiscal_year_for, money
from finance.reports import Column, plural, short_year

from . import charts, payments
from .charges import NO_KIND, for_page, hired_by_type, to_sort
from .charts import (BARS, CLIENT_GROUPS, COLORS, COUNT, COUNTED_NOTE, FEE, GRAY, MONEY, MOST, RANGE, STACKED,
                     VALUE_NOTES, Answer, Chart, Choice, Series, client_group, counting_for, during, in_years,
                     picked, span, tile, year_labels, year_spans)
from .crew import hours_on
from .models import ChargeKind, EquipmentType

TITLE = 'Money'

#: The parts of what the work was worth. The first is not Explore's *Charged* (``charts.COUNTS``), which is everything
#: an event's prices charge, sub-rentals and one-off charges too, so it has a name of its own.
CHARGED, NOT_CHARGED, OWN = 'Charged for services', 'SGA-funded, not charged', "LNL's own events"
#: What the foot of the tab says.
NOTES = (
    *VALUE_NOTES,
    "Charged for services is LNL's own work that the client pays for. SGA-funded, not charged is the same work on events "
    "SGA funds, where the client pays only for sub-rentals and one-off charges. LNL's own events is the work on events LNL "
    "put on itself, which nobody pays for, unless SGA funded them. Together the three are what the work was worth.",
    "Charged on Explore and in the SGA-funded events by client report is more: it adds sub-rentals and one-off charges, and counts "
    "LNL's own events at their full price.",
    "All three come from each event's prices, not its bills or what was paid. What was paid is in Finance, and in the "
    "charts of income, payments and spending here for people who can see the books.",
    "What a charge was for comes from its name, by rules edited in the admin, unless somebody said. Sub-rentals are "
    "passed on at cost, so it is what clients paid for them too.",
    "Saved a year by buying is the share of the renting a purchase would replace, less the upkeep of owning it. Years to "
    "pay off is the price to buy over that.",
    COUNTED_NOTE,
)
#: A group with fewer priced events than this has no bar: the middle half of three events says nothing.
FEWEST = 5
#: What the typical event can be split by.
#: What The typical event measures an event by.
TYPICAL_OF = Choice('typical-of', 'Count', (('value', 'Service value'), ('hours', 'Crew-hours')))
TYPICAL = Choice('typical', 'Split by', (('client', 'Client type'), ('kind', 'Kind of event'), ('year', 'Fiscal year')))
#: What the charges can be split by, and the types or kinds too small to name.
SPENDING = Choice('charges', 'Split by', (('equipment', 'Equipment type'), ('kind', 'What it was for')))
OTHER_TYPES = 'Other types'


class Loaded:
    """What the tab reads, each part once, when a chart first asks: a file of what came in needs no show."""

    def __init__(self, ask):
        self.ask, self.paid = ask, payments.Payments(ask)

    @cached_property
    def work(self):
        """The shows of the years asked for and the last two, all with their prices."""
        # What was hired in for each show is wanted whether or not service value has the fee on it.
        hired = () if FEE.of(self.ask) == 'with' else (Prefetch('rentals', to_attr='priced_rentals'),)
        return charts.load(self.ask, priced=True, related=hired)

    @cached_property
    def hours(self):
        """The crew-hours on each of them, by the event's id."""
        return hours_on(self.work)

    @cached_property
    def charges(self):
        """The charges on them."""
        return for_page(self.ask)


def selects(ask):
    return [FEE.select(ask)]


def load(ask):
    """What the tab reads (``Loaded``). Nothing is read until a chart asks."""
    return Loaded(ask)


def _worth(ask):
    """What a show's work was worth, as the page was asked to count it (with the rental fee or without)."""
    return counting_for(ask, 'value').of


def _part(item):
    """Which part of the bar a show's work is in. An SGA-funded event pays for hired-in gear and one-off charges only
    (``Event2019.cost_total``), LNL's own too, and nobody pays for the rest of LNL's own."""
    if item.is_sga_funded:
        return NOT_CHARGED
    return OWN if item.client_type == ClientType.INTERNAL else CHARGED


def by_year(loaded, ask):
    """What the work was worth in each fiscal year, split by whether anybody was charged for it (``_part``)."""
    worth, years = _worth(ask), ask.years
    parts = {part: dict.fromkeys(years, ZERO) for part in (CHARGED, NOT_CHARGED, OWN)}
    for item in loaded.work:
        year = fiscal_year_for(item.day)
        if year in years:
            parts[_part(item)][year] += worth(item)
    return Answer(year_labels(ask),
                  [Series(part, list(by_year.values()), color) for (part, by_year), color in zip(parts.items(), COLORS)],
                  'Fiscal year', unit=MONEY, spans=year_spans(ask),
                  covers="%s. Sub-rentals at cost and one-off charges aren't in it, so a bill can come to more."
                         % counting_for(ask, 'value').covers)


def _group(item, by):
    if by == 'year':
        return short_year(fiscal_year_for(item.day))
    return client_group(item) if by == 'client' else item.event.kind.name


def typical(loaded, ask):
    """What a typical event is worth in each group, or the crew-hours it takes: the median and the middle half, which a few
    large shows don't move as they would an average. An event with nothing priced on it, or no hours in, is left out, and
    the line under the chart counts them."""
    by_hours = TYPICAL_OF.of(ask) == 'hours'
    by, groups, unpriced = TYPICAL.of(ask), defaultdict(list), 0
    worth = (lambda item: loaded.hours[item.event.pk]) if by_hours else _worth(ask)
    shown = (lambda figure: round(float(figure), 1)) if by_hours else money
    for item in in_years(loaded.work, ask):
        value = worth(item)
        if value:
            groups[_group(item, by)].append(value)
        else:
            unpriced += 1
    rows = []
    for label, values in groups.items():
        low, high = None, None
        if len(values) >= FEWEST:
            low, _, high = (shown(value) for value in statistics.quantiles(values, n=4, method='inclusive'))
        rows.append((label, low, shown(statistics.median(values)), high, len(values), shown(max(values))))
    # Years in order, so a change from one to the next shows. Any other group by what it comes to.
    rows.sort(key=(lambda row: row[0]) if by == 'year' else (lambda row: (-row[2], row[0])))
    labels, low, median, high, events, largest = map(list, zip(*rows)) if rows else ([],) * 6
    covers = ('%s of one event, %s. A bar is the middle half of the events and the mark on it the median.'
              % ('Crew-hours' if by_hours else 'Service value', span(ask.years)))
    if any(count < FEWEST for count in events):
        covers += ' A group with fewer than %d events is only in the table.' % FEWEST
    if unpriced:
        covers += ' %s with %s left out.' % (plural(unpriced, 'event', 'events'), 'no hours in' if by_hours else 'nothing priced')
    less, more = ('A quarter took less than', 'A quarter took more than') if by_hours else (
        'A quarter came to less than', 'A quarter came to more than')
    return Answer(labels, [Series(less, low, COLORS[0]), Series('Median', median, COLORS[0]),
                           Series(more, high, COLORS[0]),
                           Series('Events', events, COLORS[0], unit=COUNT, drawn=False),
                           Series('Largest', largest, COLORS[0], drawn=False)],
                  TYPICAL.words(ask), unit=COUNT if by_hours else MONEY, shape=RANGE, covers=covers,
                  muted=(CLIENT_GROUPS[ClientType.UNKNOWN],), missing='Fewer than %d events' % FEWEST,
                  empty='Too few events to say' if groups else 'No events')


def spending(loaded, ask):
    """What each year's charges were for: gear hired in by its type, or every charge by its kind."""
    if SPENDING.of(ask) == 'kind':
        return _by_kind(loaded, ask)
    covers = 'What sub-rentals cost, passed on to clients at that price. ' + to_sort(
        charge for charge in loaded.charges if charge.is_hired)
    groups = hired_by_type(loaded.charges)
    return Answer(year_labels(ask), _grouped(ask, groups), 'Fiscal year', unit=MONEY,
                  shape=STACKED, parts=(('Equipment type', _ranked(groups, menu=True)),), covers=covers.strip(),
                  spans=year_spans(ask), title='Sub-rentals', empty='No charges')


def _by_kind(loaded, ask):
    """Every charge by its kind, with LNL's fee on sub-rentals. Credits come off something else, so they are in the
    table and not in a bar."""
    groups, credits = defaultdict(Counter), Counter()
    for charge in loaded.charges:
        (groups[str(charge.kind or NO_KIND)] if charge.amount > 0 else credits)[charge.year] += charge.amount
    fee = ChargeKind.objects.filter(purpose=ChargeKind.Purpose.RENTAL_FEE).first()
    for item in in_years(loaded.work, ask):
        if item.rental_fee:
            groups[str(fee or NO_KIND)][fiscal_year_for(item.day)] += item.rental_fee
    series, covers = _grouped(ask, groups), ['Every charge that is not a service or an extra.']
    if credits:
        covers.append('Credits are in the table.')
        series.append(Series('Credits', [credits[year] for year in ask.years], GRAY, drawn=False))
    unsure = to_sort(loaded.charges)
    if unsure:
        covers.append(unsure)
    return Answer(year_labels(ask), series, 'Fiscal year', unit=MONEY, shape=STACKED, covers=' '.join(covers),
                  parts=(('What it was for', _ranked(groups, menu=True)),),
                  spans=year_spans(ask), title='Charges besides services', empty='No charges')


def _ranked(groups, menu=False):
    """The groups' names, the biggest first, with the one for the rest where the Show ``menu`` lists them."""
    totals = {name: sum(by_year.values(), ZERO) for name, by_year in groups.items()}
    ranked = sorted(groups, key=lambda name: (-totals[name], name))
    return [*ranked, OTHER_TYPES] if menu and len(ranked) > MOST else ranked


def _grouped(ask, groups):
    """The biggest groups by name, the rest as one, each with a figure for every year."""
    years = ask.years
    kept, rest, colors = picked(ask, 'charges', _ranked(groups))
    series = [Series(name, [groups[name][year] for year in years], colors[name]) for name in kept]
    if rest:
        series.append(Series(OTHER_TYPES, [sum((groups[name][year] for name in rest), ZERO) for year in years],
                             colors[charts.OTHER]))
    return series


@dataclass
class Buying:
    """What a type of gear costs to hire in an average year, beside buying it. ``price`` is None when nobody typed one in,
    and then so is what buying would save. ``payback`` is the years until it had paid for itself, or None for never."""
    name: str
    yearly: Decimal
    price: Decimal
    saved: Decimal = None
    payback: Decimal = None

    @classmethod
    def of(cls, equipment, yearly):
        price = equipment.purchase_price
        if price is None:
            return cls(equipment.name, yearly, None)
        saved = money(yearly * equipment.replace_percent / Decimal(100) - (equipment.yearly_upkeep or ZERO))
        return cls(equipment.name, yearly, price, saved, round(price / saved, 1) if saved > 0 else None)


def buy_or_rent(loaded, ask):
    """What hiring each type costs in an average whole year, beside what buying it would. A type is here if LNL hired it in
    those years or somebody typed in its price."""
    whole = ask.whole_years
    if not whole:  # only the year that is on was asked for, and it isn't over
        return Answer([], [], 'Equipment type', unit=MONEY, shape=BARS, empty='No whole year in the years shown')
    hired = hired_by_type(loaded.charges)
    rows = []

    def in_a_year(name):
        return money(sum((hired[name][year] for year in whole), ZERO) / len(whole))
    types = EquipmentType.objects.all()
    for equipment in types:
        if equipment.purpose:
            continue  # several sorts in one charge, or one no rule places: nothing anybody could buy
        yearly = in_a_year(equipment.name)
        if yearly > 0 or equipment.purchase_price is not None:
            rows.append(Buying.of(equipment, yearly))
    rows.sort(key=lambda row: (row.price is None, -row.yearly))
    priced = any(row.price is not None for row in rows)
    covers = 'The average whole year, %s.' % span(whole)
    unsorted = sum((in_a_year(equipment.name) for equipment in types if equipment.purpose), ZERO)
    if unsorted:
        covers += ' Another %s a year was mixed or not placed, so it is in none of these.' % dollars(unsorted)
    if not priced:
        covers += ' No purchase prices are typed in yet, so nothing here says when buying would pay off.'
    return Answer([row.name for row in rows],
                  [Series('Sub-rentals a year', [row.yearly for row in rows], COLORS[0]),
                   Series('Price to buy', [row.price for row in rows], COLORS[1], drawn=priced),
                   Series('Saved a year by buying', [row.saved for row in rows], GRAY, drawn=False),
                   Series('Years to pay off', [row.payback for row in rows], GRAY, unit=COUNT, drawn=False)],
                  'Equipment type', unit=MONEY, shape=BARS, covers=covers, missing='No price typed in, or it never pays off',
                  empty='No sub-rentals before this year')


#: Every chart on the Money tab, in the order the page shows them.
CHARTS = (
    Chart('worth', 'What the work was worth', by_year, wide=True, all_years=True),
    Chart('typical', 'The typical event', typical, lambda ask: [TYPICAL_OF.select(ask), TYPICAL.select(ask)], wide=True,
          # It leaves out the events with nothing priced, which a list of a group's events would have.
          all_years=True, events=False),
    Chart('charges', 'Sub-rentals', spending, lambda ask: [SPENDING.select(ask)], all_years=True),
    Chart('buy-or-rent', 'Buy or rent', buy_or_rent, all_years=True),
    *payments.CHARTS,
)


def tiles(loaded, ask):
    """What the work of this fiscal year so far was worth, and the three parts it is made of, each with the same days
    of last year under it."""
    worth = counting_for(ask, 'value')

    def total(period, part=None):
        return sum((worth.of(item) for item in during(loaded.work, period) if part in (None, _part(item))), ZERO)
    return [tile(ask, label, total(ask.this_year, part), dollars(total(ask.last_year, part)), kind=Column.MONEY,
                 leads=leads)
            for label, part, leads in ((worth.label, None, charts.EVENTS), (CHARGED, CHARGED, '#worth'),
                                       (NOT_CHARGED, NOT_CHARGED, '#worth'), (OWN, OWN, '#worth'))]
