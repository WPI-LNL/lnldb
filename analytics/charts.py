"""What every analytics tab is built from: what a chart's answer is, what a page can be asked for, and the shows the
charts read.

A tab is a module (``overview.py``, ``timing.py``, ``clients.py``, ``services.py``, ``money.py``, ``crew.py``,
``explore.py``) and a row in
``views.TABS``.
``views.page`` draws any of them from these names, which every tab has:

- ``TITLE``: the page's heading.
- ``selects(ask)``: the menus at the top that are the tab's own, each a ``Select``. What every tab has (the years,
  building, funding, the partition switch and More filters) is the view's, in the bar under the tabs.
- ``load(ask)``: what the tab's charts read, each part from the database once, now or when a chart first asks. Only
  the tab looks inside what it returns.
- ``CHARTS``: a ``Chart`` for each chart, in the order the page shows them.
- ``tiles(loaded, ask)``: the figures across the top, each a finance ``Stat`` (``tile``).
- ``NOTES``: how the figures are worked out, for the foot of the page.

A tab may also have ``SETTINGS``: each ``Choice`` it reads that another tab has the menu for (Overview's tile and the
rental fee). The bar says so when one isn't how the page opens.

A chart is a function and a row in its tab's ``CHARTS``. The function takes what the tab loaded and what the page was asked
for (an ``Ask``), and returns an ``Answer``: the labels, the series, the unit and the shape. The drawing, the table of
figures, the CSV and the empty state all follow from that answer, so a new chart needs no view, template or script of its
own (docs/reference/analytics.rst, "Adding a chart").

Nothing here keeps a rule of its own. Prices and client types are finance's (``finance/activity.py``), terms are
``events/terms.py``'s, fiscal years are finance's, and which events are films is ``events.models``'s
(docs/plans/event-analytics.md, D7). Only ``payments.py`` reads the Workday ledger, and only its yearly totals.
"""
import datetime
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Callable

from django.contrib.humanize.templatetags.humanize import intcomma
from django.db.models import Min, Prefetch, Q
from django.utils import timezone

from events import terms
from events.models import BaseEvent, Building, ClientCategory, Event2019, EventKind, Organization, projection_q
from events.visibility import visible_to
from finance import activity
from finance.models import ZERO, ClientType, fiscal_year_bounds, fiscal_year_for, started_between
from finance.reports import Column, Period, Stat, date_words, plural, short_year

#: What a series counts.
COUNT, MONEY, PERCENT = 'count', 'money', 'percent'
#: How a chart is drawn: bars stacked into a whole, lines, one horizontal bar for each label, or for each label a bar
#: from the first series to the third with a mark at the second (a middle half and its median), or a grid of cells
#: shaded by their figure, a row for each label and a column for each series.
STACKED, LINES, BARS, RANGE, HEAT = 'stacked', 'lines', 'bars', 'range', 'heat'
#: The colors a series takes, in order, as names of the site's tokens (``lnl-theme.css``). The fifth chart color is
#: left out because it reads as purple, which is Projection's alone (``DESIGN.md``, "The Purple Is Taken Rule").
#: They start in the order finance's charts take theirs (``finance.calculators``): blue, orange, green, red. Brown is
#: last, as the dullest of them, and red is never first because finance uses it for money out.
COLORS = tuple('--lnl-chart-%d' % n for n in (1, 2, 3, 4, 7, 6, 8))
#: Films, and anything that isn't known (not classified, no term) or is only there to compare against (last year).
PURPLE, GRAY = '--lnl-projection', '--lnl-chart-quiet'
#: The mark at the median of a range.
MARK = '--lnl-emphasis'
#: A heatmap's shades, from nothing to the most, and the color of a figure on a pale one and on a strong one.
SHADES = tuple('--lnl-heat-%d' % n for n in range(6))
SHADE_INK = ('--lnl-heat-ink', '--lnl-heat-ink-strong')
#: A chart of more rows than the first is drawn taller, and of more than the second taller still.
MANY_ROWS, VERY_MANY_ROWS = 12, 30
#: And so is one of more columns than this, such as ten years of months: the script names only some of them.
MANY_COLUMNS = 36
#: The column of days no term is typed in for.
NO_TERM = 'No term'
#: What the address says of one chart, each with its key after it: the parts taken off it, the only ones left on it, and
#: whether its figures are percents. Names are joined by ``BETWEEN``, and ``only`` says ``NO_PART`` with none left.
HIDE, ONLY, AS = 'hide-', 'only-', 'as-'
BETWEEN, NO_PART, SHARE = '|', 'none', 'percent'
#: A chart's Show menu has at least this many parts, and names at most this many, the biggest.
FEWEST_PARTS, MOST_PARTS = 3, 60
#: What a tile counts, where a report lists them (``tile``).
EVENTS, CLIENTS, NEW_CLIENTS = 'events', 'clients', 'new-clients'
#: The groups too small to name, added up.
OTHER = 'Other'
#: LNL's fee on sub-rentals, which belongs to no service.
RENTAL_FEE = 'Rental fee'
#: A chart has at most this many series, but for a heatmap. The smallest are added up as one, such as Other.
MOST = 6

SERVICE_VALUE_NOTE = ("Service value is what the events app would charge for LNL's own "
                      "services and extras, after its discounts and fees: what the work is "
                      "worth at full rates, whether or not anybody was billed for it. Prices "
                      "are the ones frozen on the event when it was quoted or billed, or else "
                      "its price list's. Sub-rentals, one-off charges and LNL's own gear "
                      "rented out are left out.")
#: What the foot of a tab says about service value.
VALUE_NOTES = (
    SERVICE_VALUE_NOTE,
    "With rental fee adds LNL's fee on an event's sub-rentals, a percentage of what the gear cost, on events "
    "that were priced with one. Events on the original 15% discount were not. The gear's own cost is never counted. "
    "The fee pays for the wear on the cable, power and other gear of LNL's own that hired gear runs on, and covers late "
    "changes to a quote. Every tab and report opens with it, and says in its headings which one it shows.",
    "With the rental fee, service value is close to what LNL's gross profit would be if every client were charged: "
    "crew are volunteers, sub-rentals are passed on at cost, and supplies such as tape and batteries are overhead. "
    "Overhead, and buying and repairing gear, still have to come out of it.",
)
#: What it says about which events count.
COUNTED_NOTE = ("Every approved event that has started counts. Canceled and test events are left out, and so is any kind "
                "of event set not to count in statistics.")


# ---------------------------------------------------------------------------
# A chart and its answer
# ---------------------------------------------------------------------------

@dataclass
class Series:
    """One line or one set of bars: a figure for each label, or None where there is none. ``unit`` is for a series
    counted in something other than its chart, and one not ``drawn`` is only in the table and the CSV."""
    label: str
    data: list
    color: str
    unit: str = ''
    drawn: bool = True
    #: The figures as counted, where ``data`` is their percents.
    counted: list = None


@dataclass
class Answer:
    """What a chart shows. ``first`` heads the column of labels in the table. ``muted`` is the labels drawn gray.
    ``covers`` is the line under the chart saying what it counts, ``empty`` what to say with nothing to draw,
    ``missing`` why a figure in the table isn't there, ``percent`` that a count is a share of a hundred,
    and ``spans`` the first and last day of each label, where they are terms or years, for the milestones.

    ``parts`` is what a reader can take off the chart, as ``(what they are, names)`` groups. Without it, it is the series
    of a stack or of lines, and the rows of bars. ``whole`` is what a figure is a percent of, from its series' label and
    its own, and ``whole_words`` what that is in words. A stack needs neither: its whole is its bar."""
    labels: list
    series: list
    first: str
    unit: str = COUNT
    shape: str = STACKED
    covers: str = ''
    title: str = ''
    muted: tuple = ()
    empty: str = 'No events'
    spans: list = None
    percent: bool = False
    missing: str = 'Not reached yet'
    marks: list = field(default_factory=list)
    parts: tuple = ()
    whole: Callable = field(default=None, repr=False, compare=False)
    whole_words: str = ''
    counted_in: str = ''

    @property
    def drawn(self):
        return [series for series in self.series if series.drawn]

    @property
    def is_shared(self):
        """Whether these are percents of figures counted in something else."""
        return any(series.counted is not None for series in self.series)

    @property
    def can_share(self):
        """Whether a figure here is part of a whole."""
        return not self.percent and (self.whole is not None or self.shape == STACKED and len(self.drawn) > 1)

    def groups(self):
        """What can be taken off the chart, as ``(what they are, names)`` groups. Empty for a chart of too few."""
        found = self.parts
        if not found and self.shape in (STACKED, LINES):
            found = (('', [series.label for series in self.drawn]),)
        elif not found and self.shape in (BARS, RANGE):
            found = ((self.first, self.labels),)
        return [(words, list(names)[:MOST_PARTS]) for words, names in found if len(names) >= FEWEST_PARTS]

    def without(self, hidden):
        """Take these parts off: series and rows by their names."""
        self.series = [series for series in self.series if not series.drawn or series.label not in hidden]
        left = [index for index, label in enumerate(self.labels) if label not in hidden]
        if len(left) < len(self.labels):
            self.labels = [self.labels[index] for index in left]
            self.spans = [self.spans[index] for index in left if index < len(self.spans)] if self.spans else self.spans
            for series in self.series:
                series.data = [series.data[index] for index in left]

    def share(self):
        """Turn each figure into its percent of the whole. A series only in the table stays as counted."""
        drawn = self.drawn
        bars = [sum(series.data[index] or 0 for series in drawn) for index in range(len(self.labels))]

        def percent(series, index):
            whole = self.whole(series.label, self.labels[index]) if self.whole else bars[index]
            if series.data[index] is None or not whole or whole < 0:
                return None
            found = round(float(100 * series.data[index] / whole), 0 if self.shape == HEAT else 1)
            return int(found) if found == int(found) else found
        shares = [[percent(series, index) for index in range(len(self.labels))] for series in drawn]
        for series, data in zip(drawn, shares):
            series.data, series.counted = data, series.data
        if self.shape == LINES:  # a line that is no part of the whole, such as what is booked, has nothing to draw
            self.series = [series for series in self.series if not series.drawn or any(v is not None for v in series.data)]
        for series in self.series:
            if not series.drawn:
                series.unit = series.unit or self.unit
        self.counted_in, self.unit, self.percent = self.unit, COUNT, True
        self.covers = ('%s Percent of %s.' % (self.covers, self.whole_words or 'what each bar shows')).strip()

    @property
    def is_empty(self):
        if self.shape == RANGE:
            return all(low is None for low in self.series[0].data)
        return not any(value for series in self.series if series.drawn for value in series.data)

    @property
    def height(self):
        """The class that makes room for every row, or '' for the usual height."""
        rows = len(self.labels) if self.shape == BARS else 0  # a heatmap's box is sized by its rows (analytics.js)
        if self.shape in (STACKED, LINES) and len(self.labels) > MANY_COLUMNS:
            return 'is-tall'
        return 'is-tallest' if rows > VERY_MANY_ROWS else 'is-tall' if rows > MANY_ROWS else ''

    def rows(self):
        """The table: each label with its figure in each series, and what that figure is counted in (``MONEY``,
        ``PERCENT`` or ``COUNT``). A series with a unit of its own keeps it, so a head count beside percentages has no
        percent sign."""
        whole = PERCENT if self.percent else self.unit
        return [(label, [(series.data[index], series.unit or whole) for series in self.series])
                for index, label in enumerate(self.labels)]

    def mark(self, milestones):
        """Put the milestones that fall in this chart's days on it, and name them in the line under it."""
        for milestone in milestones:
            for index, (first, last) in enumerate(self.spans or ()):
                if first <= milestone.day <= last:
                    self.marks.append(index + (milestone.day - first).days / ((last - first).days + 1))
                    self.covers += ' %d: %s, %s.' % (len(self.marks), milestone.label, date_words(milestone.day))
                    break

    def payload(self):
        """What the script draws, as plain JSON. ``quiet`` is the token the muted labels are drawn in and ``mark`` the
        one a range's median is. A range leaves out a label with no bar, which is only in the table."""
        drawn = self.drawn
        shown = [index for index in range(len(self.labels)) if self.shape != RANGE or drawn[0].data[index] is not None]
        labels = [self.labels[index] for index in shown]

        def plain(value, unit=self.unit):
            return float(value) if unit == MONEY and value is not None else value
        shared = self.is_shared
        return {'labels': labels, 'unit': self.unit, 'shape': self.shape, 'quiet': GRAY, 'mark': MARK, 'marks': self.marks,
                'percent': self.percent, 'whole': shared and self.shape == STACKED,
                **({'countedIn': self.counted_in} if shared else {}),
                **({'shades': SHADES, 'ink': SHADE_INK} if self.shape == HEAT else {}),
                'muted': [labels.index(label) for label in self.muted if label in labels],
                'series': [{'label': series.label, 'color': series.color,
                            'data': [plain(series.data[index]) for index in shown],
                            **({'counted': [plain(series.counted[index], self.counted_in) for index in shown]}
                               if shared else {})} for series in drawn]}


@dataclass(frozen=True)
class Chart:
    """One chart on the page: its key in the address, its title, and the function that answers it. ``selects`` gives
    the choices it offers, if any, and a ``wide`` chart takes the page's whole width. ``all_years`` says it reads every
    fiscal year the page was asked for. A chart without it reads this year and last (and the terms Overview's ``load``
    adds), so its CSV loads no more than that. ``tall`` matches a chart to a taller one beside it. ``events=False`` keeps
    its years from linking to the events held in them, for a chart of something else. ``permission`` is what a reader needs
    besides analytics: without it the page has no such chart. ``more`` is a link under it to a tab or a report that says
    more: its words and the tab's key, or ``report:`` and the report's name."""
    key: str
    title: str
    answer: Callable
    selects: Callable = None
    wide: bool = False
    all_years: bool = False
    tall: bool = False
    events: bool = True
    permission: str = ''
    more: tuple = ()


# ---------------------------------------------------------------------------
# What a page was asked for
# ---------------------------------------------------------------------------

#: What the second chart's term is compared with, when it isn't a term picked by its code.
YEAR_BEFORE, NOTHING = 'year', 'none'


@dataclass
class Ask:
    """What the page was asked for. Whatever is picked from a fixed list is a ``Choice``, read from ``picks`` (the
    address). The fields are the rest: what depends on the day or on what is on file.

    ``today`` is the day the page is read as of: today, or the last day of an earlier fiscal year the page was asked to
    end at (``past``). ``years`` are the fiscal years a chart of years or terms covers, in order. ``term`` is the term the
    second chart follows and ``against`` what it is compared with (``YEAR_BEFORE``, ``NOTHING`` or a term's code).
    ``partition`` is the Event Production and Projection switch (``show``, ``hide`` or ``only``) and ``user`` who is
    reading. ``building`` and ``kind`` are the ids the page is narrowed to, ``service`` the categories' names and ``types``
    the client groups in words, each a tuple of any of them, and ``client`` one client's id and ``item`` one service or
    extra, keyed as a ``finance.activity.Line`` is (``('service', pk)``), each None for all. ``kept`` is ``narrowing``'s own: the first day it read, and the events from then on that the choices only
    code can read keep.

    The rest are filled in by a tab's ``load``: ``visible`` is the ids of the events this reader may see by name (None
    for every one), ``coming`` the shows still to come, by what to call them, ``first_years`` each client's first fiscal
    year, ``hours`` the crew-hours typed in for each show by its event's id, and ``categories`` the client categories' names
    by id. The last two are read only when a count or a split needs them. ``own_placed`` is whether any client counts
    as LNL itself, asked once by the first chart that leaves LNL's own events out (``own_left_out``)."""
    today: object
    years: tuple
    picks: dict = field(default_factory=dict)
    user: object = None
    partition: str = 'show'
    past: bool = False
    building: object = None
    terms: object = None
    kind: object = None
    service: object = None
    types: object = None
    item: object = None
    client: object = None
    kept: object = None
    term: object = None
    against: str = YEAR_BEFORE
    visible: object = None
    coming: dict = field(default_factory=dict)
    first_years: dict = None
    hours: dict = None
    categories: dict = None
    own_placed: bool = None

    @property
    def fiscal_year(self):
        """The fiscal year that is on."""
        return fiscal_year_for(self.today)

    @property
    def first_day(self):
        """The first day of the years asked for."""
        return fiscal_year_bounds(self.years[0])[0]

    @property
    def this_year(self):
        """The fiscal year so far, as finance's reports name it (FY27 to date)."""
        return Period.for_fiscal_year(self.fiscal_year, self.today)

    @property
    def last_year(self):
        """The same days of the fiscal year before."""
        return self.this_year.year_earlier()

    @property
    def whole_years(self):
        """Those of ``years`` that are over: all of them for a page ending at an earlier year, else all but this one."""
        return [year for year in self.years if self.past or year < self.fiscal_year]

    def shows(self, key, name):
        """Whether the reader left this part on the chart with this key."""
        only, hidden = self.picks.get(ONLY + key), self.picks.get(HIDE + key)
        if only:
            return name in only.split(BETWEEN)
        return not hidden or name not in hidden.split(BETWEEN)

    def as_percent(self, key):
        return self.picks.get(AS + key) == SHARE

    def may_see(self, event):
        """Whether this reader may see the event with this id by name."""
        return self.visible is None or event in self.visible

    @property
    def compared(self):
        """The term the second chart's is compared with, or None for none."""
        if self.term is None or self.against == NOTHING:
            return None
        if self.against == YEAR_BEFORE:
            return terms.year_before(self.term)
        return next((period for period in started_terms(self.today) if period.code == self.against), None)


@dataclass(frozen=True)
class Select:
    """One choice a chart offers: the name it has in the address, its label, its options and the one chosen. ``grouped``
    is the options again as the menu lists them, in ``(heading, options)`` groups, '' for no heading. ``quiet`` is what an
    address may ask for that isn't on the menu and needs no warning. One that takes ``several`` is a menu of boxes to
    tick: ``chosen`` is then the values ticked, joined by commas as the address has them, or the first option's with none
    ticked, which is every one."""
    name: str
    label: str
    options: tuple
    chosen: str
    grouped: tuple = ()
    quiet: tuple = ()
    several: bool = False

    @property
    def picked(self):
        """The values chosen: the ones ticked, or the one the menu is on."""
        if not self.several:
            return (self.chosen,)
        return tuple(self.chosen.split(',')) if self.is_set else ()

    @property
    def is_set(self):
        """Whether the menu is off its first choice, which is what it opens on."""
        return self.chosen != self.options[0][0]

    @property
    def words(self):
        """What is chosen, as the menu says it."""
        names = dict(self.options)
        return ', '.join(names[value] for value in self.picked) or self.options[0][1]


def several(name, label, options, asked_for):
    """A menu to tick any of ``options`` in, the first of which is every one: what ``asked_for`` (the address's
    ``3,7``) has of them. Anything else it has is left out, and ``not_choices`` says so."""
    offered = [value for value, _ in options[1:]]
    wanted = (asked_for or '').split(',')
    return Select(name, label, tuple(options), ','.join(value for value in offered if value in wanted) or options[0][0],
                  several=True)


@dataclass(frozen=True)
class Number:
    """A box a number is typed in, among a report's menus: its name in the address, its label and what is in it. It has no
    options, so whatever reads it says what was wrong with a number (``not_choices`` can't)."""
    name: str
    label: str
    chosen: str
    options: tuple = ()
    is_number = True


@dataclass(frozen=True)
class Switch:
    """A row of joined buttons, each a ``(words, what it is in full, what it changes in the address, whether it is on)``.
    A change to None takes that name out of the address."""
    label: str
    buttons: tuple


@dataclass(frozen=True)
class Choice:
    """One of a tab's own choices: its name in the address, its label and its options as ``(value, words)``. The first
    is what the page opens on, and what anything asked for wrongly falls back to."""
    name: str
    label: str
    options: tuple

    def picked(self, picks):
        """The value an address (``picks``) asks for."""
        values = [value for value, _ in self.options]
        return picks.get(self.name) if picks.get(self.name) in values else values[0]

    def of(self, ask):
        """The value that was asked for."""
        return self.picked(ask.picks)

    def words(self, ask):
        """The one that was asked for, as the menu says it."""
        return dict(self.options)[self.of(ask)]

    def select(self, ask):
        return Select(self.name, self.label, self.options, self.of(ask))


#: How many fiscal years a page covers when it is not told its first: the usual three, the workbook's menu, and what
#: an older address asks for (``?years=5``).
YEARS = Choice('years', 'Years', (('3', 'Last 3'), ('5', 'Last 5'), ('10', 'Last 10')))
#: The first fiscal year a page covers, in the address. Without it a page covers the last three, or as many as ``YEARS``
#: says, which is all an address could say before any first year could be picked.
SINCE = 'since'
#: No year at or before this one is taken from an address: the club's records start well after it.
EARLIEST = 1990
#: What a chart has a column for.
PER = Choice('per', 'Per', (('term', 'Term'), ('year', 'Fiscal year'), ('month', 'Month')))
#: Whether service value has LNL's fee on sub-rentals added.
FEE = Choice('fee', 'Service value', (('with', 'With rental fee'), ('without', 'Without rental fee')))
#: Every tab can be narrowed to events SGA funds, or to the rest.
FUNDING = Choice('funding', 'Funding', (('all', 'Any'), ('funded', 'SGA-funded'), ('other', 'Not SGA-funded')))
#: The choices the list of events takes from the page it was reached from: every menu that narrows a tab.
LISTED = ('terms', 'building', 'funding', 'type', 'kind', 'service', 'item', 'client', 'projection')
#: Whether the Clients by year report lists every client, the ones with an event in its last year, or the ones new in it.
WHICH = Choice('which', 'Show', (('all', 'Every client'), ('year', 'With an event in the last year'),
                                 ('new', 'New in the last year')))


def _is_year(text):
    """Whether an address's text can be read as a year. isdecimal, not isdigit: a superscript two is a digit that int()
    can't read. And no longer than a year is, since int() refuses a number of thousands of digits."""
    return text.isdecimal() and len(text) <= 4


def asked(request, narrows=False):
    """What any page of analytics is asked for: the day it is read as of, the fiscal years up to it, who is reading and
    the address. With ``?upto=`` an earlier fiscal year, that day is the year's last, so every chart, tile and report
    reads the year as it stood then with nothing else changed. ``?since=`` is the first fiscal year, any one up to the
    last.

    Only a page with the menus that narrow it ``narrows``. On any other, funding or a client type typed into the address
    is left out, or it would cut the figures with nothing on the page to say so."""
    today = timezone.localdate()
    upto = request.GET.get('upto', '')
    past = _is_year(upto) and EARLIEST < int(upto) < fiscal_year_for(today)
    if past:
        today = fiscal_year_bounds(int(upto))[1]
    this = fiscal_year_for(today)
    # The first year asked for, or else as many years as an older address says (?years=5), or the usual three. A first
    # year after the last is no span, so that too is the usual three: the last year was moved back past it.
    since = request.GET.get(SINCE, '')
    first = int(since) if _is_year(since) and EARLIEST < int(since) <= this else this - int(YEARS.picked(request.GET)) + 1
    years = tuple(range(first, this + 1))
    picks = request.GET if narrows else {name: value for name, value in request.GET.items()
                                         if name not in (FUNDING.name, TYPE.name)}
    return Ask(today, years, picks=picks, user=request.user, past=past)


def period_selects(ask):
    """The fiscal years a page covers, as the two menus of one filter: the first year and the last (``_years.html``).
    Each has every year with an event on file. The first stops at the last, and the year a page starts at unasked has no
    value, so an address that never says keeps to the usual three years as they move on. A year from before the first
    event, asked for by hand, is on its menu while the page has it."""
    now = fiscal_year_for(timezone.localdate())
    first = BaseEvent.objects.aggregate(first=Min('datetime_start'))['first']
    usual = ask.fiscal_year - int(YEARS.options[0][0]) + 1
    oldest = min(fiscal_year_for(day_of(first)) if first is not None else now, ask.years[0], usual)
    asked_for = ask.picks.get(SINCE, '')
    since = Select(SINCE, 'Years', tuple(('' if year == usual else str(year), short_year(year))
                                         for year in range(ask.fiscal_year, oldest - 1, -1)),
                   '' if ask.years[0] == usual else str(ask.years[0]),
                   # A first year the last one was moved back past is let go without a word, and the year a page
                   # starts at unasked is one whether or not the address names it.
                   quiet=(asked_for,) if _is_year(asked_for) and (int(asked_for) > ask.fiscal_year
                                                                   or int(asked_for) == usual) else ())
    upto = Select('upto', 'to', (('', '%s so far' % short_year(now)),
                                 *((str(year), short_year(year)) for year in range(now - 1, oldest - 1, -1))),
                  str(ask.fiscal_year) if ask.past else '',
                  # This fiscal year by its number is the same as not asked.
                  quiet=(str(now),))
    return since, upto


def building_select(ask, places, asked_for):
    """The buildings every tab can be narrowed to, any of ``places`` (``buildings``), and ``ask`` narrowed to the ones
    the address asks for."""
    select = several('building', 'Building', (('', 'Every building'), *((str(pk), name) for pk, name in places)), asked_for)
    ask.building = tuple(int(pk) for pk in select.picked) or None
    return select


def terms_select(ask, asked_for):
    """The terms every tab can be narrowed to, any of A to D and the two E-Terms, and ``ask`` narrowed to the ones the
    address asks for (``?terms=A,B,C,D``)."""
    select = several('terms', 'Terms', (('', 'Every term'), *terms.LABELS.items()), asked_for)
    ask.terms = tuple(select.picked) or None
    return select


def _in_terms(letters):
    """The filter for events that started in one of these terms, in any year: the days each typed-in term counts
    (``events.terms``). A day no term is typed in for is in none, so its events are left out."""
    found = Q(pk__in=())
    for period in terms.periods():
        if period.term in letters:
            found |= started_between(period.first, period.last)
    return found


def buildings():
    """Every building with an event in it, as ``(id, name)``, under the name it has on file. One query."""
    used = BaseEvent.objects.filter(location__isnull=False).order_by().values('location__building')
    return list(Building.objects.filter(pk__in=used).values_list('pk', 'name'))


def started_terms(today):
    """The terms that have begun, newest first: the ones the second chart can follow."""
    return [period for period in terms.all_terms() if period.first <= today]


# ---------------------------------------------------------------------------
# The shows
# ---------------------------------------------------------------------------

def stretches(ask, followed=()):
    """The days a page's charts read, as two filters on when a show started. The first is last fiscal year and this
    one, which the tiles and every chart read. The second is what only some charts read, or None: the older years asked
    for, and the terms ``followed`` where they are older still. Nothing between those is loaded, so following an old term
    costs two terms and not every year since."""
    recent = fiscal_year_bounds(ask.fiscal_year - 1)[0]
    opens = min(recent, ask.first_day)
    older = [(opens, recent - datetime.timedelta(days=1))] if opens < recent else []
    for period in followed:
        if period.first < opens:
            older.append((period.first, min(period.last, opens - datetime.timedelta(days=1))))
    days = Q()
    for first, last in older:
        days |= started_between(first, last)
    return started_between(recent), days if older else None


def narrowing(ask, since=None):
    """What narrows every load on a page, as filters on events: the partition switch, a building, a kind of event, SGA
    funding, and the events ``_kept`` by the choices only code can read. They cut the events before any chart sees them,
    so no chart knows about them. One client's are only those the reader may see (``only_visible``). ``since`` is the
    first day the caller reads, or None for any day: ``_kept`` then reads no event older than the page does."""
    found = _asked_of_the_database(ask)
    kept = _kept(ask, found, since)
    return found if kept is None else [*found, Q(pk__in=kept)]


def only_visible(ask):
    """What keeps a page narrowed to one client to the events its reader may see, as a list of filters on events. Every
    figure there is that client's, so a total would name whose a hidden event is. Empty on any other page, and for
    somebody who may see every event."""
    if ask.client is None or _sees_every_event(ask.user):
        return []
    return [Q(pk__in=visible_to(ask.user, BaseEvent.objects.order_by()).values('pk'))]


def may_name(user, client):
    """Whether this reader may be told a client's name: one who may look every client up, or see an event of its."""
    if user.has_perm('events.view_org') or _sees_every_event(user):
        return True
    on = BaseEvent.org.through.objects.filter(organization=client).values('baseevent')
    return visible_to(user, BaseEvent.objects.order_by()).filter(Q(billing_org=client) | Q(pk__in=on)).exists()


#: What the foot of a page kept to them says.
ONLY_VISIBLE_NOTE = "Narrowed to one client, this counts only the events you can see."


def is_narrowed(ask):
    """Whether any menu narrows the page. It asks the database nothing."""
    return bool(_asked_of_the_database(ask) or _only_code_can_say(ask))


def _asked_of_the_database(ask):
    """The choices a query can make."""
    found = [projection_q(ask.partition)]
    if ask.building is not None:
        found.append(Q(location__building__in=ask.building))
    if ask.terms is not None:
        found.append(_in_terms(ask.terms))
    if ask.kind is not None:
        found.append(Q(kind__in=ask.kind))
    if ask.client is not None:
        # Asked of the clients' own table: joined to the events, one billed to this client came once for each client on it.
        on = BaseEvent.org.through.objects.filter(organization=ask.client).values('baseevent')
        found += [Q(billing_org=ask.client) | Q(pk__in=on), *only_visible(ask)]
    if FUNDING.of(ask) != 'all':
        # Only a 2019 event has the box, and this is asked of 2012 ones too.
        funded = Q(pk__in=Event2019.objects.filter(is_sga_funded=True).values('pk'))
        found.append(funded if FUNDING.of(ask) == 'funded' else ~funded)
    return [q for q in found if q is not None]


def _only_code_can_say(ask):
    """Whether a client type, a service or a client is picked: the choices no query can make."""
    return bool(ask.types) or ask.service is not None or ask.item is not None or ask.client is not None


def _kept(ask, found, since):
    """The ids of the events kept by what no query can say: who an event counts as being for, which service categories
    it booked, one service or extra it booked, and who its client is (``finance.activity.Work``). None with none of
    those picked.

    Only the events from ``since`` on are read, which is most of what this costs: a page of three years has no use for
    twenty. It is once a page, as long as the first to ask reads the earliest days. A caller that reads earlier ones
    than were read has them all read again."""
    if not _only_code_can_say(ask):
        return None
    read_from = ask.kept[0] if ask.kept is not None else None
    if ask.kept is None or read_from is not None and (since is None or since < read_from):
        who = bool(ask.types) or ask.client is not None
        days = [started_between(since)] if since is not None else []
        ask.kept = since, [item.event.pk for item in activity.load_any([*found, *days], booked=ask.service is not None or ask.item is not None,
                                                                        clients=who)
                           if (not ask.types or client_group(item) in ask.types)
                           and (ask.service is None or not item.booked.isdisjoint(ask.service))
                           and (ask.item is None or ask.item in item.items)
                           and (ask.client is None or item.client is not None and item.client.pk == ask.client)]
    return ask.kept[1]


def _hired(ask, priced, costs=False):
    """What to load with every show. Only the hired gear, in the form ``Work.rental_fee`` reads it: ``costs=True`` would
    load every other charge as well, and loads this too."""
    fee = FEE.of(ask) == 'with' and priced and not costs
    return ('kind', *([Prefetch('rentals', to_attr='priced_rentals')] if fee else []))


def load(ask, priced=False, recent_priced=True, related=(), booked=False, clients=True, followed=(), costs=False):
    """Every show the page's charts read, loaded once, without their bills or anything but their services and extras
    (and the gear hired in for them, when service value has the rental fee added), and ``related`` besides.

    The shows older than last fiscal year are loaded without their prices (their ``lines`` is None), which is most of
    what a long list costs, unless the tab says a chart reads them (``priced``). A tab that only counts events asks for
    none at all (``recent_priced=False``). ``booked`` loads which services each booked where the prices aren't
    (``Work.booked``), at a fraction of what those take, and ``clients=False`` leaves out who the shows were for.
    ``followed`` is terms to load whatever years were asked for. ``costs`` loads the priced shows' one-off charges, hired
    gear and pull lists too, for a count that reads them (``Counting.costs``). Nothing else may ask: they are several
    queries a show's price doesn't need."""

    # The first day read: last fiscal year's, the first of the years asked for, or a term followed from before both.
    since = min(fiscal_year_bounds(ask.fiscal_year - 1)[0], ask.first_day, *(period.first for period in followed))

    def shows(days, prices=True):
        return activity.load_work(None, None, ask.today, billed=False, costs=costs and prices, priced=prices,
                                  booked=booked, clients=clients, related=(*_hired(ask, prices, costs), *related),
                                  filters=(days, *narrowing(ask, since)))
    recent, older = stretches(ask, followed)
    if older is None:
        return shows(recent, recent_priced)
    if priced == recent_priced:
        return shows(recent | older, priced)
    return shows(older, priced) + shows(recent, recent_priced)


def load_coming(ask, states, priced, costs=False):
    """The shows still to come in these states, narrowed as ``load``'s are."""
    return activity.load_coming(states, ask.today, _hired(ask, priced, costs), priced, narrowing(ask, ask.today),
                                costs=costs and priced)


def client_categories():
    """Every client category's name by its id, for a label. One query."""
    return dict(ClientCategory.objects.values_list('pk', 'name'))


def visible(user, events):
    """Which of the events with these ids this person may see by name. One query."""
    return set(visible_to(user, BaseEvent.objects.filter(pk__in=events)).values_list('pk', flat=True))


def _sees_every_event(user):
    return user is None or user.has_perm('events.view_hidden_event')


def seen_by(user, work):
    """The ids of these shows this person may see the client of, or None for every one."""
    if _sees_every_event(user):
        return None
    return visible(user, [item.event.pk for item in work])


def find_visible(ask, work):
    """Find out which of these shows the reader may see the client of, for ``Ask.may_see``."""
    if ask.user is not None:
        ask.visible = seen_by(ask.user, work)


def day_of(moment):
    """The day a time falls on here."""
    return timezone.localtime(moment).date()


def during(work, period):
    return [item for item in work if period.first <= item.day <= period.last]


def in_years(work, ask):
    """The shows of the fiscal years asked for."""
    return [item for item in work if fiscal_year_for(item.day) in ask.years]


def served(work):
    """The shows done for a client other than LNL itself."""
    return [item for item in work if item.client is not None and item.client_type != ClientType.INTERNAL]


#: Who a show was for, as the charts group them: finance's groups, with outside clients apart from departments.
OUTSIDE = 'Outside clients'
#: What a chart, a report and the workbook write for an event nobody is the client of.
NO_CLIENT = 'No client on file'
CLIENT_GROUPS = {**activity.CLIENT_GROUPS, ClientType.DEPARTMENT: 'Departments'}


def client_group(item):
    return OUTSIDE if item.is_external else CLIENT_GROUPS[item.client_type]


#: Every tab can be narrowed to the events for one of the groups.
TYPE = Choice('type', 'Client type', (('all', 'Any'), *((kind.value, label) for kind, label in CLIENT_GROUPS.items()),
                                      ('outside', OUTSIDE)))


@dataclass(frozen=True)
class Counting:
    """What Explore counts: its label, how the line under the chart says it, its unit, and a show's figure.
    ``rental_fee`` says the figure has LNL's fee on sub-rentals in it, which belongs to no service. ``in_services`` says
    the figure is made of the show's services, so it can be shared out among them and still add up.

    ``costs`` says the figure reads the show's one-off charges, hired gear or pull list, so the tab's ``load`` has to ask
    for them (``load``): a show loaded without them fails loudly and never reads as $0. ``hours`` says it is the crew's
    hours, which the load reads once onto the ``Ask`` (``counting_for``). ``note`` is what else the line under the chart
    has to say."""
    label: str
    covers: str
    unit: str
    of: Callable
    rental_fee: bool = False
    in_services: bool = False
    costs: bool = False
    hours: bool = False
    note: str = ''

    @property
    def zero(self):
        """Nothing, in its unit, to start a sum from."""
        return ZERO if self.unit == MONEY else 0


#: What the crew-hours of a chart are said to be, wherever they are counted.
HOURS_NOTE = 'Crew-hours are a floor until every event has its hours in.'
#: Why the crew-hours of events held can come to less than the Crew tab's (docs/plans/event-analytics.md, C7).
HELD_HOURS_NOTE = 'The Crew tab also counts hours on an event called off after people worked, so it can show more.'
#: What Explore can count. To add a comparison, add a row. One in ``MONEY`` has the older shows loaded with prices.
#: Charged and Not charged are the SGA-funded events by client report's figures, under its words.
COUNTS = {
    'events': Counting('Events', 'Events held', COUNT, lambda item: 1),
    'value': Counting('Service value', 'Service value of events held', MONEY, lambda item: item.value, in_services=True),
    'full': Counting('Full price', 'Full price of events held', MONEY, lambda item: item.full_price, costs=True,
                     note="Service value, one-off charges, sub-rentals with LNL's fee on them, and LNL's own gear rented "
                          "out, whether or not anybody was charged."),
    'charged': Counting('Charged', 'What events held were charged', MONEY, lambda item: item.charged, costs=True,
                        note="An SGA-funded event is charged its one-off charges and sub-rentals. Any other counts at its "
                             "full price, LNL's own too, though nobody pays for those. From prices, not bills."),
    'uncharged': Counting('Not charged', 'What events held were not charged', MONEY,
                          lambda item: item.full_price - item.charged, costs=True,
                          note='The full price less what was charged, which only an SGA-funded event has any of.'),
    # Its figure is looked up on the Ask, which the row can't see: ``counting_for`` gives the one that can.
    'hours': Counting('Crew-hours', 'Crew-hours typed in for events held', COUNT, None, hours=True,
                      note='%s %s' % (HOURS_NOTE, HELD_HOURS_NOTE)),
}
#: Service value as a page counts it, in place of ``COUNTS['value']``: with LNL's fee on sub-rentals unless the page asks
#: for it without (``FEE``). Each says which in its name, so a heading, a file and a kept copy say it too.
VALUE_WITH_FEE = Counting('Service value with rental fee', 'Service value of events held, with the rental fee', MONEY,
                          lambda item: item.value + item.rental_fee, rental_fee=True, in_services=True)
VALUE_WITHOUT_FEE = replace(COUNTS['value'], label='Service value without rental fee',
                            covers='Service value of events held, without the rental fee')


def with_fee(ask):
    """Whether service value has the rental fee in it on this page: it has, unless the address says ``fee=without``."""
    return FEE.of(ask) == 'with'


def fee_kept(ask):
    """What a link to a report carries so it counts service value as this page does. Nothing while the fee is in."""
    return {} if with_fee(ask) else {FEE.name: 'without'}


def hired_for_fee(ask):
    """The gear hired in, to load with every show where the fee is in service value (``Work.rental_fee`` reads it)."""
    return (Prefetch('rentals', to_attr='priced_rentals'),) if with_fee(ask) else ()


def fee_note(fee):
    """What the foot of a report says about the rental fee in its service value."""
    if fee:
        return ("Service value has LNL's rental fee in it: a percentage of what an event's sub-rentals cost, on events "
                "priced with one. The sub-rentals themselves are not in it. Set Service value to Without rental fee to "
                "leave the fee out.")
    return ("Service value is without LNL's rental fee here. Every page opens with the fee in it: set Service value to "
            "With rental fee to add it.")


def counting_for(ask, count):
    """What ``count`` counts. Service value is the one the page's rental fee choice changes, and crew-hours are looked up
    in what the tab's ``load`` read (``Ask.hours``, by ``crew.hours_on``)."""
    if count == 'value':
        return VALUE_WITH_FEE if with_fee(ask) else VALUE_WITHOUT_FEE
    if COUNTS[count].hours:
        return replace(COUNTS[count], of=lambda item: ask.hours[item.event.pk])
    return COUNTS[count]


# ---------------------------------------------------------------------------
# Labels, columns and sentences
# ---------------------------------------------------------------------------

def year_spans(ask):
    """The days of each fiscal year asked for, for a chart of years (``Answer.spans``)."""
    return [fiscal_year_bounds(year) for year in ask.years]


def year_labels(ask, unfinished=' so far'):
    """A label for each fiscal year asked for, the one that is on marked as part of a year."""
    return [short_year(year) + (unfinished if year == ask.fiscal_year and not ask.past else '') for year in ask.years]


def span(years):
    """A run of fiscal years in words, or the one year."""
    return '%s to %s' % (short_year(years[0]), short_year(years[-1])) if len(years) > 1 else short_year(years[0])


def _months(first, last):
    """The first and last day of each month from the one ``first`` is in to the one ``last`` is in."""
    found, day = [], first.replace(day=1)
    while day <= last:
        following = (day + datetime.timedelta(days=32)).replace(day=1)
        found.append((day, following - datetime.timedelta(days=1)))
        day = following
    return found


def columns(ask):
    """The columns of a chart of terms, fiscal years or months, whichever ``PER`` says: their labels, the days of each,
    and a function placing anything with a ``day`` in one (or None, for a day outside them). A term or a month still to
    come has a column only when something is booked in it."""
    if PER.of(ask) == 'year':
        place = {year: index for index, year in enumerate(ask.years)}
        return year_labels(ask), year_spans(ask), lambda item: place.get(fiscal_year_for(item.day))
    booked = [item.day for shows in ask.coming.values() for item in shows]
    if PER.of(ask) == 'month':
        months = [(first, last) for first, last in _months(ask.first_day, fiscal_year_bounds(ask.fiscal_year)[1])
                  if first <= ask.today or any(first <= day <= last for day in booked)]
        labels = [first.strftime('%b %Y') + (' to come' if first > ask.today else ' so far' if last > ask.today else '')
                  for first, last in months]
        place = {(first.year, first.month): index for index, (first, _) in enumerate(months)}
        return labels, months, lambda item: place.get((item.day.year, item.day.month))
    shown = [term for term in activity.terms_in(ask.years)
             # A term the page leaves out has no column, rather than an empty one.
             if (ask.terms is None or term.term in ask.terms)
             and (term.first <= ask.today or any(term.first <= day <= term.last for day in booked))]
    labels = [term.code + (' to come' if term.first > ask.today else ' so far' if term.last > ask.today else '')
              for term in shown]
    place = {(term.term, term.year): index for index, term in enumerate(shown)}
    find, opens, closes = terms.finder(), ask.first_day, fiscal_year_bounds(ask.fiscal_year)[1]

    def column(item):
        term = find(item.day)
        if term is not None:
            return place.get((term.term, term.year))
        # A day no term is typed in for: nothing is guessed, so it gets a column of its own.
        return len(shown) if opens <= item.day <= closes else None
    return labels + [NO_TERM], [(term.first, term.last) for term in shown], column


def drop_empty_no_term(ask, labels, series):
    """The labels of a chart of terms, without the No term column when every figure has a term. The series lose it too.
    Only a chart of terms has the column."""
    if PER.of(ask) != 'term' or any(each.data[-1] for each in series):
        return labels
    for each in series:
        each.data = each.data[:-1]
    return labels[:-1]


def biggest(ranked, most=MOST):
    """The groups to name, of some already in order, and the rest, which are added up as one so there are at most ``most``."""
    return (ranked, []) if len(ranked) <= most else (ranked[:most - 1], ranked[most - 1:])


def picked(ask, key, ranked, most=MOST, fixed=None):
    """``biggest`` of the groups the reader left on a chart: ``(the ones to name, the rest, the color of each and of
    OTHER)``. Taking one off lets the next biggest be named. The ones that stay keep their colors, so a color never
    changes hands, and a newly named one takes a color nobody has. ``fixed`` is colors that are already decided."""
    fixed = fixed or {}
    palette = iter(COLORS)
    colors = {name: fixed.get(name) or next(palette) for name in biggest(ranked, most)[0]}
    colors[OTHER] = next(palette)
    kept, rest = biggest([name for name in ranked if ask.shows(key, name)], most)
    taken = {colors.get(name) for name in kept} | ({colors[OTHER]} if rest else set())
    spare = iter([color for color in COLORS if color not in taken])
    return kept, rest, {**{name: colors.get(name) or fixed.get(name) or next(spare) for name in kept},
                        OTHER: colors[OTHER]}


def with_other(ranked, most=MOST):
    """The names a Show menu lists for groups ``picked`` ranks: all of them, and OTHER where some are added up."""
    return [*ranked, OTHER] if len(ranked) > most else list(ranked)


def viewed(ask, chart, loaded):
    """A chart's answer as its reader asked to see it: without the parts they took off, and in percents if they chose
    that. Returns the answer, the groups its Show menu lists as ``(what they are, [(name, whether it is on)])``, and
    whether it can be in percents. The table and the CSV are drawn from the same answer, so they change with the chart."""
    key = chart.key
    answer = chart.answer(loaded, ask)
    if answer.is_empty and not any(ask.picks.get(name + key) for name in (HIDE, ONLY)):
        return answer, [], False

    def listed():
        return [(words, [(name, ask.shows(key, name)) for name in names]) for words, names in answer.groups()]
    groups = listed()
    if ask.picks.get(ONLY + key, NO_PART) != NO_PART and not any(on for _, names in groups for _, on in names):
        # What was left on belongs to another choice of the chart's own menus, such as another category's services.
        ask.picks = {name: value for name, value in ask.picks.items() if name != ONLY + key}
        answer = chart.answer(loaded, ask)
        groups = listed()
    can_share = answer.can_share
    hidden = [name for _, names in groups for name, on in names if not on]
    if hidden:
        answer.without(hidden)
        answer.covers = ('%s Not shown: %s.' % (answer.covers, ', '.join(hidden) if len(hidden) <= MOST
                                                else '%d of them' % len(hidden))).strip()
        answer.empty = 'Nothing is ticked under Show.'
    if can_share and ask.as_percent(key):
        answer.share()
    return answer, groups, can_share


def none_seen(hidden):
    """What a chart that names clients says with nothing to draw, when ``hidden`` events are left out of it."""
    return 'No events you can see. %d left out.' % hidden if hidden else 'No events'


def own_client_warning():
    """What to say when no client is in a category that counts as LNL's own. The club's own client then counts as its
    fund says, and its events are a student organization's or a department's on every page. '' when one is."""
    if Organization.objects.filter(category__counts_as=ClientCategory.CountsAs.INTERNAL).exists():
        return ''
    return ("LNL's own events are counted as a student organization's or a department's here, because no client's "
            "category counts as LNL itself. Open LNL's client page and set its category to one that does.")


def own_left_out(ask):
    """What the line under a chart that leaves LNL's own events out says of them. Until a client counts as LNL itself
    they can't be told from a client's, so they are in the chart, and the line says so as the page's warning does."""
    if ask.own_placed is None:
        ask.own_placed = not own_client_warning()
    return ("LNL's own events are left out." if ask.own_placed
            else "LNL's client has no category yet, so its events are in it.")


def not_choices(picks, selects):
    """What an address asks for that isn't a choice, as sentences. A link with a mistyped or outdated value would
    otherwise show everything and say nothing."""
    found = []
    for select in selects:
        asked_for = picks.get(select.name)
        if not select.options or not asked_for or asked_for in select.quiet:
            continue
        offered = [value for value, _ in select.options]
        # A menu of boxes says which of the ones asked for it doesn't have.
        wrong = [value for value in (asked_for.split(',') if getattr(select, 'several', False) else [asked_for])
                 if value not in offered]
        if wrong:
            found.append('%s "%s" is not a choice here, so this shows %s.'
                         % (select.label, ','.join(wrong), select.words if isinstance(select, Select)
                            else dict(select.options)[select.chosen]))
    return found




def tile(ask, label, now, then, kind=Column.NUMBER, leads=''):
    """A figure of this fiscal year so far, with the one of the same days of last year (``then``, if any) under it.
    ``leads`` says where the figure leads: ``EVENTS``, ``CLIENTS`` or ``NEW_CLIENTS`` for the list a report has of what
    it counts, narrowed as the page is, ``report:`` and a report's name for that report, or ``#`` and a chart's key for
    the chart on the same tab that says more (``views._tile_links``)."""
    stat = Stat('%s, %s' % (label, ask.this_year.label), now,
                '%s in %s' % (intcomma(then), ask.last_year.label) if then is not None else '', kind=kind)
    stat.leads = leads
    return stat


# ---------------------------------------------------------------------------
# A count split one way: the first Overview chart, and Explore
# ---------------------------------------------------------------------------

#: A place with no building on file.
NO_BUILDING = 'No place given'
#: A split's group for an event with no service, and for one no client category answers for.
NOTHING_BOOKED = 'Nothing booked'
NO_CATEGORY = 'No category'
#: What the foot of a tab that offers every count says about the ones that aren't service value.
MORE_NOTES = (
    "Full price is service value with one-off charges, sub-rentals, LNL's fee on them and LNL's own gear rented out. "
    "Charged is what an event's prices charge its client: for an SGA-funded event only its one-off charges and "
    "sub-rentals, for any other its full price. Not charged is the difference. All three are worked out from prices, "
    "never from bills, as the SGA-funded events by client report does.",
    "Crew-hours are the hours typed in for each event, less any row far longer than its event. An event with none in "
    "adds nothing, so they are a floor. " + HELD_HOURS_NOTE,
    "A client category is the one that says who an event counts as being for: the one set on the event, or else its "
    "client's. An event placed by the LNL's own box or by a Workday fund has none.",
)


def building_of(item):
    """The name of the building an event is in, or ``NO_BUILDING``."""
    location = item.event.location
    return location.building.name if location is not None and location.building is not None else NO_BUILDING


def whole_hours(hours):
    """Hours rounded to a whole number, as the charts and reports show them."""
    return int(Decimal(hours).quantize(Decimal('1')))


@dataclass(frozen=True)
class Split:
    """How a count is split. ``parts`` takes a show, what is counted and the ``Ask``, and gives the show's groups
    as ``(label, figure, color or None)``. A split whose groups overlap (one event books several services) is drawn as
    lines, never stacked, because a stack would add up to more than there was. Service value is the exception: it is
    shared out among the services, so it adds up (``Counting.in_services``).

    What a split reads, the tab's ``load`` loads: what a show ``booked``, anything ``related`` to its event, and the
    client ``categories``' names (``Ask.categories``)."""
    label: str
    parts: Callable
    overlaps: bool = False
    booked: bool = False
    related: tuple = ()
    categories: bool = False

    @property
    def words(self):
        """Its label inside a sentence: lower case, but for one that opens with initials (SGA)."""
        return self.label if self.label[:2].isupper() else self.label.lower()


def _by_kind(item, counting, ask):
    kind = item.event.kind  # every event has one
    return [(kind.name, counting.of(item), PURPLE if kind.purpose == EventKind.Purpose.FILM else None)]


def _by_client_type(item, counting, ask):
    unknown = item.client_type == ClientType.UNKNOWN
    return [(client_group(item), counting.of(item), GRAY if unknown else None)]


def _by_service(item, counting, ask):
    names = sorted(item.booked)
    if counting.in_services:
        # With no service an event has no value, so by value it is in no group: a series that is always zero.
        fee = [(RENTAL_FEE, item.rental_fee, None)] if counting.rental_fee and item.rental_fee else []
        return [(name, item.value_in(name), None) for name in names] + fee
    if not names:
        return [(NOTHING_BOOKED, counting.of(item), GRAY)]
    return [(name, counting.of(item), None) for name in names]


def _by_building(item, counting, ask):
    name = building_of(item)  # as recorded, misspellings and all
    return [(name, counting.of(item), GRAY if name == NO_BUILDING else None)]


def _by_funding(item, counting, ask):
    return [(dict(FUNDING.options)['funded' if item.is_sga_funded else 'other'], counting.of(item), None)]


def _by_category(item, counting, ask):
    """By the client category finance's rule went by (``Work.category``), never the client's own read here."""
    name = ask.categories.get(item.category)
    return [(name or NO_CATEGORY, counting.of(item), None if name else GRAY)]


SPLITS = {
    'kind': Split('Kind of event', _by_kind),
    'client': Split('Client type', _by_client_type),
    'service': Split('Service', _by_service, overlaps=True, booked=True),
    'building': Split('Building', _by_building, related=('location__building',)),
    'funding': Split('SGA-funded or not', _by_funding),
    'category': Split('Client category', _by_category, categories=True),
}


def _add_up(ask, work, column, split, counting, width):
    """Each group's figure in each of ``width`` columns, its color, and its total over them all."""
    figures, colors, totals = defaultdict(lambda: [counting.zero] * width), {}, Counter()
    for item in work:
        index = column(item)
        if index is None:
            continue
        for label, figure, color in split.parts(item, counting, ask):
            figures[label][index] += figure
            totals[label] += figure
            colors[label] = color
    return figures, colors, totals


def _other(ask, work, column, split, counting, figures, rest, overlaps):
    """The groups too small to name (``rest``), added up as one figure for each column."""
    width = len(figures[rest[0]])
    if not overlaps:
        return [sum((figures[label][index] for label in rest), counting.zero) for index in range(width)]
    # An event under two of the groups being added up is still one event.
    other = [counting.zero] * width
    for item in work:
        index = column(item)
        if index is not None and any(part[0] in rest for part in split.parts(item, counting, ask)):
            other[index] += counting.of(item)
    return other


def _shown(counting, data):
    """A column's figures as the chart shows them: crew-hours whole, anything else as counted."""
    return [whole_hours(figure) for figure in data] if counting.hours else data


def _notes(counting, split, per, overlaps, coming, later):
    """The line under a count split one way: what it counts, and what a reader could otherwise take wrongly."""
    notes = ['%s, by %s.' % (counting.covers, split.words)]
    if counting.note:
        notes.append(counting.note)
    if overlaps:
        notes.append('An event counts under each service it booked.')
    if coming:
        notes.append('Booked is confirmed and still to come.')
    if later:
        notes.append('%s after this fiscal year left out.' % plural(later, 'event', 'events'))
    if per == 'month':
        notes.append('A month still to come has a column only when something is booked in it.')
    if per == 'term':
        notes.append('Each term is whole, in the fiscal year its classes start in, so a few days of July count in the '
                     'E-Term before, and those of the first year shown are left out.')
    return ' '.join(notes)


def over_columns(work, ask, key, counting, split, coming=(), later=0):
    """What ``counting`` comes to in each term, fiscal year or month, split one way: the answer of the first Overview chart
    and of Explore's, by the chart's ``key``. ``coming`` is series of events still to come, to stand beside what was held,
    and ``later`` how many of those fall in no column."""
    overlaps = split.overlaps and not counting.in_services
    labels, spans, column = columns(ask)
    figures, colors, totals = _add_up(ask, work, column, split, counting, len(labels))

    ranked = sorted(figures, key=lambda label: (-totals[label], label))
    coming = list(coming)
    most = MOST - len(coming)
    kept, rest, colors = picked(ask, key, ranked, most, colors)
    series = [Series(label, _shown(counting, figures[label]), colors[label]) for label in kept]
    if rest:
        other = _other(ask, work, column, split, counting, figures, rest, overlaps)
        series.append(Series(OTHER, _shown(counting, other), colors[OTHER]))
    series += coming
    held = Counter()  # what each column's events come to, which a group that overlaps others is a share of
    for item in work if overlaps else ():
        if column(item) is not None:
            held[labels[column(item)]] += counting.of(item)
    booked = {each.label for each in coming}  # not held yet, so no part of the events held
    labels = drop_empty_no_term(ask, labels, series)
    return Answer(labels, series, PER.words(ask), counting.unit, LINES if overlaps else STACKED,
                  _notes(counting, split, PER.of(ask), overlaps, coming, later),
                  title='%s by %s' % (counting.label, PER.words(ask).lower()), muted=(NO_TERM,), spans=spans,
                  parts=((split.label, with_other(ranked, most)),),
                  whole=(lambda name, label: None if name in booked else held[label]) if overlaps else None,
                  whole_words='the events held then' if counting.unit == COUNT and not counting.hours
                  else 'what the events held then come to')
