"""The Money tab's charts and tiles: what LNL's own work was worth each year and how much of it was charged, and what a
typical event comes to. Built from the same pieces as the Overview tab's (``analytics/charts.py``).

Everything here is service value, from prices and not bills, so a mistyped bill can't bend a year. What LNL passes on at
cost (hired-in gear) and one-off charges are in none of it, so the parts of a bar add up to the whole.
"""
import statistics
from collections import defaultdict

from django.db.models import Prefetch

from finance.models import ZERO, ClientType, dollars, fiscal_year_for, money
from finance.reports import Stat

from . import charts, gear
from .charts import (CLIENT_GROUPS, COLORS, COUNT, COUNTED_NOTE, MONEY, RANGE, VALUE_NOTES, Answer, Chart, Choice, Series, client_group,
                     counting_for,
                     during, span, year_labels, year_spans, years_select)

TITLE = 'Money'

CHARGED, NOT_CHARGED = 'Charged', 'SGA-funded, not charged'
#: What the foot of the tab says.
NOTES = (
    *VALUE_NOTES,
    "Charged is LNL's own work that the client pays for. SGA-funded, not charged is the same work on events SGA funds, "
    "where the client pays only for hired-in gear and one-off charges. Together they are what the work was worth.",
    "Both come from each event's prices, not its bills or what was paid. For money billed and received, see Finance.",
    "What a charge was for comes from its name, by rules edited in the admin, unless somebody said. Gear hired in is "
    "passed on at cost, so it is what clients paid for it too. Years to pay off is the price to buy, over what hiring "
    "costs a year less the upkeep of owning it.",
    COUNTED_NOTE,
)
#: A group with fewer priced events than this has no bar: the middle half of three events says nothing.
FEWEST = 5
#: What the typical event can be split by.
TYPICAL = Choice('typical', 'Split by', (('client', 'Client type'), ('kind', 'Kind of event')))


def _worth(ask):
    """What a show's work was worth, as the page was asked to count it (with the rental fee or without)."""
    return counting_for(ask, 'value').of


def by_year(data, ask):
    """What the work was worth in each fiscal year, split into what was charged and what an SGA-funded event wasn't. Such
    an event pays for hired-in gear and one-off charges only (``Event2019.cost_total``)."""
    work, _ = data
    worth, years = _worth(ask), sorted(ask.years)
    charged, not_charged = dict.fromkeys(years, ZERO), dict.fromkeys(years, ZERO)
    for item in work:
        year = fiscal_year_for(item.day)
        if year in charged:
            (not_charged if item.is_sga_funded else charged)[year] += worth(item)
    return Answer(year_labels(ask),
                  [Series(CHARGED, [charged[year] for year in years], COLORS[0]),
                   Series(NOT_CHARGED, [not_charged[year] for year in years], COLORS[1])],
                  'Fiscal year', unit=MONEY, spans=year_spans(ask),
                  covers="%s. Hired-in gear at cost and one-off charges aren't in it, so a bill can come to more."
                         % counting_for(ask, 'value').covers)


def _group(item, by):
    return client_group(item) if by == 'client' else item.event.kind.name


def typical(data, ask):
    """What a typical event is worth in each group: the median and the middle half, which a few large shows don't move as
    they would an average. An event with nothing priced on it is left out, and the line under the chart counts them."""
    work, _ = data
    worth, by, groups, unpriced = _worth(ask), TYPICAL.of(ask), defaultdict(list), 0
    for item in work:
        if fiscal_year_for(item.day) in ask.years:
            value = worth(item)
            if value:
                groups[_group(item, by)].append(value)
            else:
                unpriced += 1
    rows = []
    for label, values in groups.items():
        low, high = None, None
        if len(values) >= FEWEST:
            low, _, high = (money(value) for value in statistics.quantiles(values, n=4, method='inclusive'))
        rows.append((label, low, money(statistics.median(values)), high, len(values), max(values)))
    rows.sort(key=lambda row: (-row[2], row[0]))
    labels, low, median, high, events, largest = map(list, zip(*rows)) if rows else ([],) * 6
    covers = 'Service value of one event, %s. A bar is the middle half of the events and the mark on it the median.' % span(ask)
    if any(count < FEWEST for count in events):
        covers += ' A group with fewer than %d events is only in the table.' % FEWEST
    if unpriced:
        covers += ' %d %s with nothing priced left out.' % (unpriced, 'event' if unpriced == 1 else 'events')
    return Answer(labels, [Series('A quarter came to less than', low, COLORS[0]), Series('Median', median, COLORS[0]),
                           Series('A quarter came to more than', high, COLORS[0]),
                           Series('Events', events, COLORS[0], unit=COUNT, drawn=False),
                           Series('Largest', largest, COLORS[0], drawn=False)],
                  dict(TYPICAL.options)[by], unit=MONEY, shape=RANGE, covers=covers,
                  muted=(CLIENT_GROUPS[ClientType.UNKNOWN],), missing='Fewer than %d events' % FEWEST,
                  empty='Too few events to say' if groups else 'No events')


def load(ask):
    """The shows of the years asked for and the last two, all with their prices, and the charges on them. No term is
    followed here."""
    ask.term = None
    # What was hired in for each show is wanted whether or not service value has the fee on it.
    hired = () if ask.rental_fee else (Prefetch('rentals', to_attr='priced_rentals'),)
    return charts.load(ask, priced=True, related=hired), gear.for_page(ask)


def selects(ask):
    return [years_select(ask)]


#: Every chart on the Money tab, in the order the page shows them.
CHARTS = (
    Chart('worth', 'What the work was worth', by_year, wide=True, all_years=True),
    Chart('typical', 'The typical event', typical, lambda ask: [TYPICAL.select(ask)], wide=True, all_years=True),
    *gear.CHARTS,
)


def tiles(data, ask):
    """What the work of this fiscal year so far was worth, and the two parts it is made of, each with the same days of
    last year under it."""
    work, _ = data
    this = ask.this_year
    last = this.year_earlier()
    worth = counting_for(ask, 'value')

    def total(period, funded=None):
        return sum((worth.of(item) for item in during(work, period) if funded in (None, item.is_sga_funded)), ZERO)
    return [Stat('%s, %s' % (label, this.label), total(this, funded),
                 '%s in %s' % (dollars(total(last, funded)), last.label))
            for label, funded in ((worth.label, None), (CHARGED, False), (NOT_CHARGED, True))]
