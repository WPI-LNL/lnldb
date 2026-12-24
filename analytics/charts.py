"""The Overview tab's charts, and what every tab is built from (``analytics/money.py`` has the Money tab's): what each
chart counts, and the answer the page, the table under it and its CSV are all drawn from.

Each is one function and one row in ``CHARTS``, as an event list is one row in ``events/lists.py``. The function takes
the shows the page loaded (``finance.activity.Work`` rows, from ``load``) and what the page was asked for (an ``Ask``),
and returns an ``Answer``: the labels, the series, the unit and the shape. The drawing, the table of figures, the CSV
and the empty state all follow from that answer, so a new chart needs no view, template or script of its own. To add
one, write its function and add it to ``CHARTS`` (docs/reference/analytics.rst, "Adding a chart").

Nothing here keeps a rule of its own. Prices and client types are finance's (``finance/activity.py``), terms are
``events/terms.py``'s, fiscal years are finance's, and which events are films is ``events.models``'s. Nothing here
reads the Workday ledger (docs/plans/event-analytics.md, D6 and D7).
"""
import datetime
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Callable

from django.db.models import Prefetch, Q

from events import terms
from events.models import EventKind, projection_q
from finance import activity
from finance.models import ZERO, ClientType, dollars, fiscal_year_bounds, fiscal_year_for, started_between
from finance.reports import Column, Period, Stat

#: What a series counts.
COUNT, MONEY = 'count', 'money'
#: How a chart is drawn: bars stacked into a whole, lines, one horizontal bar for each label, or for each label a bar
#: from the first series to the third with a mark at the second (a middle half and its median).
STACKED, LINES, BARS, RANGE = 'stacked', 'lines', 'bars', 'range'

#: The colors a series takes, in order, as names of the site's tokens (``lnl-theme.css``). The fifth chart color is
#: left out because it reads as purple, which is Projection's alone (``DESIGN.md``, "The Purple Is Taken Rule").
#: The four that stand out most against a white panel come first, as most charts have few series, and red comes after
#: brown because finance uses it for money out.
COLORS = tuple('--lnl-chart-%d' % n for n in (1, 8, 4, 3, 2, 7, 6))
#: Films, and anything that isn't known (not classified, no term) or is only there to compare against (last year).
PURPLE, GRAY = '--lnl-projection', '--lnl-chart-quiet'
#: The mark at the median of a range.
MARK = '--lnl-emphasis'
#: How many fiscal years a chart can cover. The first is what a page opens on.
YEARS = ('3', '5', '10')
#: A chart has at most this many series. The smallest are added up as Other.
MOST = 6
#: What the foot of the Overview tab says besides what every tab does (``analytics.views.NOTES``).
NOTES = (
    "An SGA-funded event counts at its full service value, though SGA isn't charged for LNL's services or the rental "
    "fee, so service value is not what was billed or paid.",
)
#: How many clients "Who we work for" names.
TOP_CLIENTS = 10

#: The labels for what a chart can't place or name, and the steps either side of a term's weeks.
NO_TERM, OTHER, NOTHING_BOOKED = 'No term', 'Other', 'Nothing booked'
#: The first chart's group for LNL's fee on hired-in gear, which belongs to no service.
RENTAL_FEE = 'Rental fee'
NO_CLIENT = 'No client on file'
BEFORE_CLASSES, AFTER_CLASSES = 'Before classes', 'After classes'


@dataclass
class Series:
    """One line or one set of bars: a figure for each label, or None where there is none. ``unit`` is for a series
    counted in something other than its chart, and one not ``drawn`` is only in the table and the CSV."""
    label: str
    data: list
    color: str
    unit: str = ''
    drawn: bool = True


@dataclass
class Answer:
    """What a chart shows. ``first`` heads the column of labels in the table. ``muted`` is the labels drawn gray.
    ``covers`` is the line under the chart saying what it counts, ``empty`` what to say with nothing to draw,
    and ``missing`` why a figure in the table isn't there."""
    labels: list
    series: list
    first: str
    unit: str = COUNT
    shape: str = STACKED
    covers: str = ''
    title: str = ''
    muted: tuple = ()
    empty: str = 'No events'
    missing: str = 'Not reached yet'

    @property
    def is_empty(self):
        if self.shape == RANGE:
            return all(low is None for low in self.series[0].data)
        return not any(value for series in self.series if series.drawn for value in series.data)

    def rows(self):
        """The table: each label with its figure in each series, and whether that figure is money."""
        return [(label, [(series.data[index], (series.unit or self.unit) == MONEY) for series in self.series])
                for index, label in enumerate(self.labels)]

    def payload(self):
        """What the script draws, as plain JSON. ``quiet`` is the token the muted labels are drawn in and ``mark`` the
        one a range's median is. A range leaves out a label with no bar, which is only in the table."""
        drawn = [series for series in self.series if series.drawn]
        shown = [index for index in range(len(self.labels)) if self.shape != RANGE or drawn[0].data[index] is not None]
        labels = [self.labels[index] for index in shown]

        def plain(value):
            return float(value) if self.unit == MONEY and value is not None else value
        return {'labels': labels, 'unit': self.unit, 'shape': self.shape, 'quiet': GRAY, 'mark': MARK,
                'muted': [labels.index(label) for label in self.muted if label in labels],
                'series': [{'label': series.label, 'color': series.color,
                            'data': [plain(series.data[index]) for index in shown]} for series in drawn]}


#: What the second chart's term is compared with, when it isn't a term picked by its code.
YEAR_BEFORE, NOTHING = 'year', 'none'


@dataclass
class Ask:
    """What the page was asked for. ``years`` are the fiscal years a chart of years or terms covers. ``term`` is the term
    the second chart follows and ``against`` what it is compared with (``YEAR_BEFORE``, ``NOTHING`` or a term's code).
    ``visible`` is the ids of the events this reader may see by name (None for every one), ``rental_fee`` whether
    service value has LNL's fee on hired-in gear added to it, and ``typical`` how the Money tab groups events."""
    today: object
    years: tuple
    count: str = 'events'
    split: str = 'kind'
    per: str = 'term'
    term: object = None
    against: str = YEAR_BEFORE
    visible: object = None
    rental_fee: bool = True
    typical: str = 'client'

    @property
    def fiscal_year(self):
        """The fiscal year that is on."""
        return fiscal_year_for(self.today)

    @property
    def this_year(self):
        """The fiscal year so far, as finance's reports name it (FY27 to date)."""
        return Period.for_fiscal_year(self.fiscal_year, self.today)

    @property
    def compared(self):
        """The term the second chart's is compared with, or None for none."""
        if self.term is None or self.against == NOTHING:
            return None
        if self.against == YEAR_BEFORE:
            return terms.year_before(self.term)
        return next((period for period in started_terms(self.today) if period.code == self.against), None)


def stretches(ask):
    """The days the page's charts read, as two filters on when a show started. The first is last fiscal year and this
    one, which the tiles and every chart read. The second is what only the first two charts read, or None: the older
    years asked for, and the term being followed and the one it is compared with where they are older still. Nothing
    between those is loaded, so following an old term costs two terms and not every year since."""
    recent = fiscal_year_bounds(ask.fiscal_year - 1)[0]
    opens = min(recent, fiscal_year_bounds(min(ask.years))[0])
    older = [(opens, recent - datetime.timedelta(days=1))] if opens < recent else []
    if ask.term is not None:
        for period in (ask.term, ask.compared):
            if period is not None and period.first < opens:
                older.append((period.first, min(period.last, opens - datetime.timedelta(days=1))))
    days = Q()
    for first, last in older:
        days |= started_between(first, last)
    return started_between(recent), days if older else None


def load(ask, partition='show', priced=False):
    """Every show the page's charts read, loaded once, without their bills or anything but their services and extras
    (and the gear hired in for them, when service value has the rental fee added).
    ``partition`` is the switch: ``only`` keeps the films (Projection) and ``hide`` everything else (Event Production).

    The shows older than last fiscal year are loaded without their prices (their ``lines`` is None), which is most of
    what a long list costs, unless the first chart reads prices: a count in money, or a split whose row says
    ``priced``. ``priced`` asks for every price, for a page whose charts are all money."""
    side = [q for q in (projection_q(partition),) if q is not None]

    def shows(days, prices=True):
        # Only the hired gear, in the form Work.rental_fee reads it. costs=True would load every other charge as well.
        hired = [Prefetch('rentals', to_attr='priced_rentals')] if ask.rental_fee and prices else []
        return activity.load_work(None, None, ask.today, billed=False, costs=False, priced=prices,
                                  related=('kind', *hired), filters=(days, *side))
    recent, older = stretches(ask)
    if older is None:
        return shows(recent)
    if priced or COUNTS[ask.count].unit == MONEY or SPLITS[ask.split].priced:
        return shows(recent | older)
    return shows(older, prices=False) + shows(recent)


def fy(year):
    return 'FY%02d' % (year % 100)


def during(work, period):
    return [item for item in work if period.first <= item.day <= period.last]


def shows_this_year(work, ask):
    """The shows of the fiscal year so far."""
    return during(work, ask.this_year)


# -- The first chart's three choices -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Counting:
    """What the first chart counts: its label, how the line under the chart says it, its unit, and a show's figure.
    ``rental_fee`` says the figure has LNL's fee on hired-in gear in it, which belongs to no service."""
    label: str
    covers: str
    unit: str
    of: Callable
    rental_fee: bool = False

    @property
    def zero(self):
        """Nothing, in its unit, to start a sum from."""
        return ZERO if self.unit == MONEY else 0


@dataclass(frozen=True)
class Split:
    """How the first chart is split. ``parts`` gives a show's groups as ``(label, figure, color or None)``. A split whose
    groups overlap when events are counted (one event books several services) is drawn as lines, never stacked, because
    a stack would add up to more events than there were. A split that reads a show's ``lines`` says ``priced``, so the
    older shows are loaded with their prices for it (``load``)."""
    label: str
    parts: Callable
    overlaps: bool = False
    priced: bool = False


def _rental_fee(item):
    """LNL's fee on the gear hired in for a show, where it was charged one: the original discount system never did."""
    return item.rental_fee if getattr(item.event, 'uses_new_discounts', False) else ZERO


def _by_kind(item, counting):
    kind = item.event.kind  # every event has one
    return [(kind.name, counting.of(item), PURPLE if kind.purpose == EventKind.Purpose.FILM else None)]


def _by_client_type(item, counting):
    unknown = item.client_type == ClientType.UNKNOWN
    return [(activity.CLIENT_GROUPS[item.client_type], counting.of(item), GRAY if unknown else None)]


def _by_service(item, counting):
    names = sorted({line.category_name for line in item.lines})
    if counting.unit == MONEY:
        # With no service an event has no value, so by value it is in no group: a series that is always zero.
        fee = [(RENTAL_FEE, _rental_fee(item), None)] if counting.rental_fee and _rental_fee(item) else []
        return [(name, item.value_in(name), None) for name in names] + fee
    if not names:
        return [(NOTHING_BOOKED, counting.of(item), GRAY)]
    return [(name, 1, None) for name in names]


#: To add a comparison or a breakdown, add a row. A split that reads prices says ``priced``.
COUNTS = {
    'events': Counting('Events', 'Events held', COUNT, lambda item: 1),
    'value': Counting('Service value', 'Service value of events held', MONEY, lambda item: item.value),
}
SPLITS = {
    'kind': Split('Kind of event', _by_kind),
    'client': Split('Client type', _by_client_type),
    'service': Split('Service', _by_service, overlaps=True, priced=True),
}
PER = {'term': 'Term', 'year': 'Fiscal year'}
#: Service value with LNL's fee on hired-in gear added, in place of ``COUNTS['value']`` when the page asks for it.
VALUE_WITH_FEE = Counting('Service value with rental fee', 'Service value of events held, with the rental fee', MONEY,
                          lambda item: item.value + _rental_fee(item), rental_fee=True)


def counting_for(ask, count):
    """What ``count`` counts. Service value is the one the page's rental fee choice changes."""
    return VALUE_WITH_FEE if count == 'value' and ask.rental_fee else COUNTS[count]


def _columns(work, ask):
    """The first chart's columns: their labels, and a function placing a show in one (or None, for a show outside them)."""
    if ask.per == 'year':
        years = sorted(ask.years)
        labels = [fy(year) + (' so far' if year == ask.fiscal_year else '') for year in years]
        place = {year: index for index, year in enumerate(years)}
        return labels, lambda item: place.get(fiscal_year_for(item.day))
    shown = [term for term in activity.terms_in(ask.years) if term.first <= ask.today]
    labels = [term.code + (' so far' if term.last > ask.today else '') for term in shown]
    place = {(term.term, term.year): index for index, term in enumerate(shown)}
    find, opens = terms.finder(), fiscal_year_bounds(min(ask.years))[0]

    def column(item):
        term = find(item.day)
        if term is not None:
            return place.get((term.term, term.year))
        # A day no term is typed in for: nothing is guessed, so it gets a column of its own.
        return len(shown) if item.day >= opens else None
    return labels + [NO_TERM], column


def _add_up(work, column, split, counting, width):
    """Each group's figure in each of ``width`` columns, its color, and its total over them all."""
    figures, colors, totals = defaultdict(lambda: [counting.zero] * width), {}, Counter()
    for item in work:
        index = column(item)
        if index is None:
            continue
        for label, figure, color in split.parts(item, counting):
            figures[label][index] += figure
            totals[label] += figure
            colors[label] = color
    return figures, colors, totals


def _other(work, column, split, counting, figures, rest, overlaps):
    """The groups too small to name (``rest``), added up as one figure for each column."""
    width = len(figures[rest[0]])
    if not overlaps:
        return [sum((figures[label][index] for label in rest), counting.zero) for index in range(width)]
    # An event under two of the groups being added up is still one event.
    other = [0] * width
    for item in work:
        index = column(item)
        if index is not None and any(part[0] in rest for part in split.parts(item, counting)):
            other[index] += 1
    return other


def _notes(counting, split, per, overlaps):
    """The line under the first chart: what it counts, and what a reader could otherwise take wrongly."""
    notes = ['%s, by %s.' % (counting.covers, split.label.lower())]
    if overlaps:
        notes.append('An event counts under each service it booked.')
    if per == 'term':
        notes.append('Each term is whole, in the fiscal year its classes start in, so a few days of July count in the '
                     'E-Term before, and those of the first year shown are left out.')
    return ' '.join(notes)


def over_time(work, ask):
    """Events by term: what LNL did in each term or fiscal year, counted or priced, split one way."""
    counting, split = counting_for(ask, ask.count), SPLITS[ask.split]
    overlaps = split.overlaps and counting.unit == COUNT
    labels, column = _columns(work, ask)
    figures, colors, totals = _add_up(work, column, split, counting, len(labels))

    ranked = sorted(figures, key=lambda label: (-totals[label], label))
    kept, rest = (ranked, []) if len(ranked) <= MOST else (ranked[:MOST - 1], ranked[MOST - 1:])
    palette = iter(COLORS)
    series = [Series(label, figures[label], colors[label] or next(palette)) for label in kept]
    if rest:
        series.append(Series(OTHER, _other(work, column, split, counting, figures, rest, overlaps), next(palette)))
    if ask.per == 'term' and not any(row[-1] for row in figures.values()):
        # Every show has a term, so the No term column is left out.
        labels = labels[:-1]
        for each in series:
            each.data = each.data[:-1]
    return Answer(labels, series, PER[ask.per], counting.unit, LINES if overlaps else STACKED,
                  _notes(counting, split, ask.per, overlaps),
                  title='%s by %s' % (counting.label, PER[ask.per].lower()), muted=(NO_TERM,))


# -- The other three -----------------------------------------------------------------------------------------------

def this_term(work, ask):
    """One term against another, a year before unless another is picked: events adding up week by week through each. A
    whole term's line runs to its end and one still running stops at today, so it is labeled *so far* and the other is
    not cut to match.
    The days before the week classes start in are one step and the days
    after the week they end in another, so a break is a step and not a run of empty weeks."""
    term = ask.term
    if term is None:
        return Answer([], [], 'Week', shape=LINES, empty='No term typed in')
    before = ask.compared
    weeks = max(terms.weeks_in(period) for period in (term, before) if period is not None)
    labels = [BEFORE_CLASSES] + ['Week %d' % week for week in range(1, weeks + 1)] + [AFTER_CLASSES]

    def step(period, day):
        week = terms.week_of(period, day)
        return week if week <= terms.weeks_in(period) else weeks + 1

    def line(period):
        steps = Counter(step(period, item.day) for item in during(work, period))
        reached = step(period, ask.today) if period.last > ask.today else len(labels) - 1
        total, data = 0, []
        for index in range(len(labels)):
            total += steps[index]
            data.append(total if index <= reached else None)
        return data

    def name(period):
        return period.code + (' so far' if period.last > ask.today else '')

    series = [Series(name(term), line(term), COLORS[0])]
    if before is not None:
        series.append(Series(name(before), line(before), GRAY))
    missing = before is None and ask.against == YEAR_BEFORE
    return Answer(labels, series, 'Week', shape=LINES,
                  covers='Events held, added up through the term.' + (' No term typed in a year before.' if missing else ''),
                  title='%s against %s' % (term.code, before.code) if before is not None else term.code)


def services(work, ask):
    """What people book: the events using each service this fiscal year, beside the same days of last year."""
    this = ask.this_year
    last = this.year_earlier()
    series, names = [], set()
    for period, color in ((this, COLORS[0]), (last, GRAY)):
        used = Counter(name for item in during(work, period) for name in {line.category_name for line in item.lines})
        names.update(used)
        series.append((period.label, used, color))
    order = activity.category_names()
    labels = sorted(names, key=lambda name: (-series[0][1][name], order.index(name) if name in order else len(order)))
    return Answer(labels, [Series(label, [used[name] for name in labels], color) for label, used, color in series],
                  'Service', shape=BARS, covers='Events that booked each service. An event counts under each.')


def clients(work, ask):
    """Who we work for: the clients with the most events this fiscal year. LNL's own events are left out, and so is any
    event the reader may not see, because this chart names clients."""
    held = [item for item in during(work, ask.this_year) if item.client_type != ClientType.INTERNAL]
    seen = [item for item in held if ask.visible is None or item.event.pk in ask.visible]
    counts, names = Counter(), {}
    for item in seen:
        key = item.client.pk if item.client is not None else None
        counts[key] += 1
        names[key] = item.client.name if item.client is not None else NO_CLIENT
    top = sorted(counts, key=lambda key: (-counts[key], names[key]))[:TOP_CLIENTS]
    hidden = len(held) - len(seen)
    covers = "Events held, %s. LNL's own events are left out." % ask.this_year.label
    if hidden:
        covers += ' %d %s you can\'t see %s left out.' % (hidden, *(('event', 'is') if hidden == 1 else ('events', 'are')))
    return Answer([names[key] for key in top], [Series('Events', [counts[key] for key in top], COLORS[0])], 'Client',
                  shape=BARS, covers=covers, empty="No events you can see. %d left out." % hidden if hidden else 'No events')


@dataclass(frozen=True)
class Select:
    """One choice a chart offers: the name it has in the address, its label, its options and the one chosen."""
    name: str
    label: str
    options: tuple
    chosen: str


def years_select(ask):
    return Select('years', 'Years', tuple((value, 'Last %s' % value) for value in YEARS), str(len(ask.years)))


def _over_time_selects(ask):
    return [years_select(ask),
            Select('count', 'Count', tuple((key, row.label) for key, row in COUNTS.items()), ask.count),
            Select('split', 'Split by', tuple((key, row.label) for key, row in SPLITS.items()), ask.split),
            Select('per', 'Per', tuple(PER.items()), ask.per)]


def started_terms(today):
    """The terms that have begun, newest first: the ones the second chart can follow."""
    return [period for period in terms.all_terms() if period.first <= today]


def _term_selects(ask):
    if ask.term is None:
        return []
    codes = tuple((period.code, period.code) for period in started_terms(ask.today))
    others = tuple(code for code in codes if code[0] != ask.term.code)
    return [Select('term', 'Compare', codes, ask.term.code),
            Select('against', 'with', ((YEAR_BEFORE, 'A year before'), (NOTHING, 'Nothing')) + others, ask.against)]


@dataclass(frozen=True)
class Chart:
    """One chart on the page: its key in the address, its title, and the function that answers it. ``selects`` gives
    the choices it offers, if any, and a ``wide`` chart takes the page's whole width. ``all_years`` says it reads every
    fiscal year the page was asked for. A chart without it reads this year and last (and the terms ``stretches``
    adds), so its CSV loads no more than that."""
    key: str
    title: str
    answer: Callable
    selects: Callable = None
    wide: bool = False
    all_years: bool = False


#: Every chart on the Overview tab, in the order the page shows them.
CHARTS = (
    Chart('over-time', 'Events by term', over_time, _over_time_selects, wide=True, all_years=True),
    Chart('term', 'One term against another', this_term, _term_selects, wide=True),
    Chart('services', 'What people book', services),
    Chart('clients', 'Who we work for', clients),
)


def tiles(work, ask):
    """The three figures across the top: events, service value and clients this fiscal year so far, each with the same
    days of last year under it. They count every event, seen or not, and name none. The clients tile counts clients
    other than LNL itself, as *Who we work for* does, so an event with no client or one of LNL's own adds to the first
    two tiles and not to the third."""
    this = ask.this_year
    last = this.year_earlier()
    now, then = during(work, this), during(work, last)
    worth = counting_for(ask, 'value')

    def value(items):
        return sum((worth.of(item) for item in items), ZERO)

    def served(items):
        return len({item.client.pk for item in items if item.client is not None
                    and item.client_type != ClientType.INTERNAL})

    def earlier(figure):
        return '%s in %s' % (figure, last.label)
    return [
        Stat('Events, %s' % this.label, len(now), earlier(len(then)), kind=Column.NUMBER),
        Stat('%s, %s' % (worth.label, this.label), value(now), earlier(dollars(value(then)))),
        Stat('Clients, %s' % this.label, served(now), earlier(served(then)), kind=Column.NUMBER),
    ]
