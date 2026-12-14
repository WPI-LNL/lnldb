"""
Event analytics' figures: one function per report, from the facts (:mod:`analytics.facts`) to a finance
:class:`~finance.reports.Report`.

Nothing here draws HTML or writes a spreadsheet. The pages, the CSV downloads and the spreadsheet all read these
reports, so they can't disagree. Each takes the facts, the charge lines and the :class:`Options` a page was asked for.

A figure follows the site's rule: ``None`` is a cell that doesn't apply (a grey dash), ``UNKNOWN`` one not known
(``?``), and money going out or below zero is below zero.
"""
import datetime
import statistics
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.contrib.humanize.templatetags.humanize import intcomma
from django.urls import reverse
from django.utils import timezone

from analytics.facts import (BILLING_STATUSES, BOOKED, CALLED_OFF, HELD, NOT_CONFIRMED, NOT_COUNTED_LEFT_OUT,
                             STAGE_WORDS, counted, splits_by_type)
from analytics.models import ChargeKind, Milestone
from data.terms import term_for, terms_between
from finance.activity import Line
from finance.calculators import _percent
from finance.models import ZERO, ClientType, dollars, fiscal_year_bounds, fiscal_year_for, money
from finance.reports import UNKNOWN, Column, Report, Row, Section, Stat, _day, _short

RENTED_IN, GEAR_OUT, RENTAL_FEE = ChargeKind.RENTED_IN, ChargeKind.GEAR_OUT, ChargeKind.RENTAL_FEE
NOT_CLASSIFIED = 'Not classified'
#: How many rows the "top" tables list.
TOP = 20


@dataclass
class Options:
    """What a page asked for: the fiscal years, the day of the year to compare years up to, and what counts."""
    first_fy: int
    last_fy: int
    cutoff_day: int = None
    include_not_confirmed: bool = False
    include_lnl_own: bool = True
    today: datetime.date = field(default_factory=timezone.localdate)
    visible: object = None  # pks of events the person may see by name; None for all
    projection: set = field(default_factory=set)  # pks of events with projection, for the purple bar
    # Which events every figure is about (the address's kind, building, sga and program), and the pks of the events
    # that match while any is set, for figures read from crew rows rather than facts. None when no filter is on.
    kind: int = None
    building: int = None
    sga: str = ''  # 'yes', 'no' or ''
    program: int = None
    allowed: object = None
    scope: str = ''  # the filters that are on, in words, for notes and the workbook

    @property
    def filtered(self):
        return bool(self.kind or self.building or self.sga or self.program)

    def matches(self, fact):
        """Whether an event is one the filters ask for."""
        event = fact.event
        if self.kind and event.kind_id != self.kind:
            return False
        if self.building and (event.location is None or event.location.building_id != self.building):
            return False
        if self.sga and fact.sga_funded != (self.sga == 'yes'):
            return False
        if self.program and event.program_id != self.program:
            return False
        return True

    def keeps(self, event_pk):
        """Whether a row about this event (hours, a check-in, a crew chief) is one the filters ask for."""
        return self.allowed is None or event_pk in self.allowed

    @property
    def years(self):
        return list(range(self.first_fy, self.last_fy + 1))

    @property
    def cutoff(self):
        """Days into each fiscal year to compare up to: as asked, else today's."""
        if self.cutoff_day is not None:
            return self.cutoff_day
        return (self.today - fiscal_year_bounds(fiscal_year_for(self.today))[0]).days

    def label(self, year):
        """``FY27``, or ``FY27 so far`` while it runs."""
        first, last = fiscal_year_bounds(year)
        if first <= self.today <= last:
            return '%s so far' % _short(year)
        return _short(year)

    def complete(self, year):
        """Whether the fiscal year has ended."""
        return fiscal_year_bounds(year)[1] < self.today

    @property
    def period(self):
        if self.first_fy == self.last_fy:
            return self.label(self.first_fy)
        return '%s to %s' % (_short(self.first_fy), self.label(self.last_fy))

    @property
    def file_part(self):
        return ('%s-%s' % (_short(self.first_fy), _short(self.last_fy))).lower()


def type_name(fact):
    """The client type a fact counts under: the finer type's name, or not classified."""
    return fact.client_type.type.name if fact.client_type.type is not None else NOT_CLASSIFIED


def _wanted(facts, options):
    """The facts a report counts: counted, in the years asked for, with or without LNL's own."""
    years = set(options.years)
    out = [fact for fact in counted(facts, options.include_not_confirmed) if fact.fiscal_year in years]
    if not options.include_lnl_own:
        out = [fact for fact in out if fact.group != ClientType.INTERNAL]
    return out


def _counted_lines(lines, options, wanted):
    """Charge lines that count: on a counted event, or a multi-bill's whose earliest event counts."""
    keep = {fact.pk for fact in wanted}
    return [line for line in lines if line.fact is not None and line.fact.pk in keep]


def _by_year(items, key=lambda item: item.fiscal_year):
    out = defaultdict(list)
    for item in items:
        out[key(item)].append(item)
    return out


def _sum(values):
    return sum(values, ZERO)


def _kind_purpose_lines(lines, test):
    return [line for line in lines if line.kind is not None and test(line.kind)]


def _running(options):
    """Whether the last year asked for hasn't ended, so its figures are part of a year."""
    return bool(options.years) and not options.complete(options.years[-1])


def _year_columns(options, kind, change=True, key='y', stretch=False):
    """A column for each year, then the change over the last year. While the last year runs, a part year less a whole
    one would mislead, so the change is only given for a table with same-stretch rows (``stretch``), and only on them."""
    columns = [Column('%s%s' % (key, year), options.label(year), kind) for year in options.years]
    if change and len(options.years) > 1:
        if not _running(options):
            columns.append(Column('change', 'Change', kind, signed=True,
                                  title='The last year less the one before it'))
        elif stretch:
            columns.append(Column('change', 'Change, same stretch', kind, signed=True,
                                  title='The same days of the last year less those of the one before it. '
                                        'While a year runs, only the same stretch is compared'))
    return columns


def _year_row(label, values, options, change=True, key='y', stretch=False, **row):
    """A row with one cell for each year from ``values`` (``{year: value}``), and the change over the last year: on
    every row once the last year has ended, and while it runs only on a same-stretch row (``stretch``)."""
    cells = {'line': label}
    for year in options.years:
        cells['%s%s' % (key, year)] = values.get(year)
    years = options.years
    if change and len(years) > 1 and (stretch or not _running(options)):
        last, before = values.get(years[-1]), values.get(years[-2])
        cells['change'] = last - before if last is not None and before is not None else None
    return Row(cells, **row)


# ---------------------------------------------------------------------------
# The figures the check against the prototype reads
# ---------------------------------------------------------------------------

def year_figures(facts, lines, options):
    """``{year: {figure: value}}`` for the headline: what the check against the prototype compares."""
    wanted = _wanted(facts, options)
    mine = _counted_lines(lines, options, wanted)
    out = {}
    for year in options.years:
        shows = [fact for fact in wanted if fact.fiscal_year == year]
        year_lines = [line for line in mine if line.fiscal_year == year]
        out[year] = {
            'events': len(shows),
            'full_price': _sum(fact.full_price for fact in shows),
            'charged': _sum(fact.charged for fact in shows),
            'pass_through': _sum(line.amount for line in _kind_purpose_lines(year_lines, lambda k: k.pass_through)),
            'student_events': sum(1 for fact in shows if fact.client_type.type is not None
                                  and fact.client_type.type.purpose == ClientType.STUDENT_ORG),
            'department_events': sum(1 for fact in shows if fact.client_type.type is not None
                                     and fact.client_type.type.purpose == ClientType.DEPARTMENT),
            'rented_in': _purpose_total(year_lines, RENTED_IN),
            'rental_fee': _purpose_total(year_lines, RENTAL_FEE),
            'gear_out': _purpose_total(year_lines, GEAR_OUT),
        }
    return out


def _purpose_total(lines, purpose):
    return _sum(line.amount for line in _kind_purpose_lines(lines, lambda k: k.purpose == purpose))


# ---------------------------------------------------------------------------
# 1. The headline, year by year
# ---------------------------------------------------------------------------

def headline(facts, lines, options):
    wanted = _wanted(facts, options)
    mine = _counted_lines(lines, options, wanted)
    by_year, lines_by_year = _by_year(wanted), _by_year(mine)
    years = options.years
    called_off = [fact for fact in facts if fact.stage == CALLED_OFF and fact.why_not != NOT_COUNTED_LEFT_OUT
                  and fact.event.kind.counts_in_stats and fact.fiscal_year in years]

    def per_year(make):
        return {year: make(by_year.get(year, []), lines_by_year.get(year, [])) for year in years}

    money_rows = [
        ('Full price', lambda shows, ls: _sum(f.full_price for f in shows),
         "Services, extras, discounts, fees, rentals with LNL's fee, and one-off charges"),
        ('Pass-through', lambda shows, ls: _sum(line.amount for line in ls if line.kind and line.kind.pass_through),
         'Hired-in gear, its transport and film rights: passed on at cost'),
        ('LNL work', lambda shows, ls: _sum(f.full_price for f in shows) - _sum(
            line.amount for line in ls if line.kind and line.kind.pass_through), 'Full price less pass-through'),
        ('Charged to clients', lambda shows, ls: _sum(f.charged for f in shows),
         "What clients are charged: an SGA-funded event pays only its rentals and one-off charges"),
        ('Covered by SGA', lambda shows, ls: _sum(f.covered_by_sga for f in shows), 'Full price less charged'),
        ('Average full price', lambda shows, ls: money(_sum(f.full_price for f in shows) / len(shows))
         if shows else None, 'Full price over events'),
    ]
    count_rows = [
        ('Events', lambda shows, ls: len(shows), 'Counted events'),
        ('Held', lambda shows, ls: sum(1 for f in shows if f.stage == HELD), 'Happened, reviewed or closed'),
        ('Booked', lambda shows, ls: sum(1 for f in shows if f.stage == BOOKED), 'Confirmed, still to come'),
    ]
    if options.include_not_confirmed:
        count_rows.append(('Not confirmed', lambda shows, ls: sum(1 for f in shows if f.stage == NOT_CONFIRMED),
                           'Expected, requested or accepted'))
    count_rows += [
        ('SGA-funded', lambda shows, ls: sum(1 for f in shows if f.sga_funded), 'Events SGA funds in full'),
    ]
    columns = [Column('line', 'Line')] + _year_columns(options, Column.NUMBER, stretch=True)
    money_columns = [Column('line', 'Line')] + _year_columns(options, Column.MONEY, stretch=True)
    counts = [_year_row(label, per_year(make), options, note=note) for label, make, note in count_rows]
    counts.append(_year_row('Called off', {year: sum(1 for f in called_off if f.fiscal_year == year)
                                           for year in years}, options, note='Cancelled or declined, not counted'))
    money_lines = [_year_row(label, per_year(make), options, note=note) for label, make, note in money_rows]

    # The same stretch of each year, so a year still running is compared with the same days of the others. Each sits
    # under the figure it is a stretch of, so the like-for-like change reads beside the whole year's.
    cutoff = options.cutoff
    same = _by_year([fact for fact in wanted if fact.day_of_year <= cutoff])
    stretch = 'Day 0 to day %s of each year' % cutoff
    same_events = {y: len(same.get(y, [])) for y in years}
    same_full = {y: _sum(f.full_price for f in same.get(y, [])) for y in years}
    same_charged = {y: _sum(f.charged for f in same.get(y, [])) for y in years}
    counts.insert(1, _year_row('Events, same stretch', same_events, options, note=stretch, stretch=True))
    money_lines.insert(1, _year_row('Full price, same stretch', same_full, options, note=stretch, stretch=True))
    money_lines.insert(5, _year_row('Charged, same stretch', same_charged, options, note=stretch, stretch=True))
    sections = [Section('Events', counts, columns=columns),
                Section('Money', money_lines, columns=money_columns, chart='worth' if len(years) > 1 else '')]
    stats = []
    if years:
        last = by_year.get(years[-1], [])
        label = options.label(years[-1])

        def compared(figures, words):
            """Under a year still running, its same stretch against the year before's: the fair comparison, since
            the year's figure counts events booked for later in it."""
            if len(years) < 2 or not _running(options):
                return ''
            return 'By day %s: %s, against %s in %s' % (cutoff, words(figures[years[-1]]),
                                                        words(figures[years[-2]]), _short(years[-2]))

        stats = [
            Stat('Events, %s' % label, len(last), kind=Column.NUMBER, sub=compared(same_events, intcomma)),
            Stat('Full price, %s' % label, _sum(f.full_price for f in last), sub=compared(same_full, dollars)),
            Stat('Charged, %s' % label, _sum(f.charged for f in last), sub=compared(same_charged, dollars)),
        ]
    return Report('trends', 'Trends', options.period, _dates(options), options.file_part, columns, sections, stats,
                  notes=notes(options))


def _dates(options):
    """``Jul 2024 – Jun 2027``: the months the fiscal years cover."""
    first, last = fiscal_year_bounds(options.first_fy)[0], fiscal_year_bounds(options.last_fy)[1]
    return '%s %s – %s %s' % (first.strftime('%b'), first.year, last.strftime('%b'), last.year)


def notes(options):
    out = [
        "An event counts when its kind counts in stats, it wasn't called off, and nobody left it out. "
        + ("Events not confirmed yet are counted." if options.include_not_confirmed else
           "Held and booked events count; events not confirmed yet don't.")
        + " Event Production and Projection count together here, and films count under the Projection service.",
        "Full price is what the events app prices an event at before the SGA-funded rule, at its frozen prices once "
        "it was quoted or billed. Prices, not bills, are what is added up, so a bill typed wrong can't move a year.",
        "A client's type is the one set on its page, or else its Workday fund decides. An event with a type set "
        "on its own page counts as that instead.",
        "A multi-bill's own charges count once, in the year of the bill's earliest event.",
    ]
    if not options.include_lnl_own:
        out.append("LNL's own events are left out.")
    if options.filtered:
        out.append("Only %s events count. A multi-bill's own charges count when the bill's earliest event is one of "
                   "them." % (options.scope or 'the filtered'))
    return out


# ---------------------------------------------------------------------------
# 2. Client types
# ---------------------------------------------------------------------------

def client_types(facts, lines, options):
    wanted = _wanted(facts, options)
    names = _type_order(wanted)
    columns = [Column('type', 'Client type'), Column('events', 'Events', Column.NUMBER),
               Column('events_share', 'Share of events', Column.PERCENT),
               Column('full', 'Full price', Column.MONEY), Column('full_share', 'Share', Column.PERCENT),
               Column('charged', 'Charged', Column.MONEY), Column('charged_share', 'Share', Column.PERCENT),
               Column('average', 'Average full price', Column.MONEY)]
    sections = []
    for year in options.years:
        shows = [fact for fact in wanted if fact.fiscal_year == year]
        groups = _by_year(shows, key=type_name)
        events, full, charged = len(shows), _sum(f.full_price for f in shows), _sum(f.charged for f in shows)
        rows = []
        for name in names:
            mine = groups.get(name, [])
            if not mine:
                continue
            mine_full, mine_charged = _sum(f.full_price for f in mine), _sum(f.charged for f in mine)
            rows.append(Row({'type': name, 'events': len(mine), 'events_share': _percent(len(mine), events),
                             'full': mine_full, 'full_share': _percent(mine_full, full),
                             'charged': mine_charged, 'charged_share': _percent(mine_charged, charged),
                             'average': money(mine_full / len(mine))}))
        total = Row({'type': 'All events', 'events': events, 'full': full, 'charged': charged,
                     'average': money(full / events) if events else None})
        sections.append(Section(options.label(year), rows, total, empty="No events this year."))
    return Report('client-types', 'Client types', options.period, _dates(options), options.file_part, columns,
                  sections, notes=notes(options))


# ---------------------------------------------------------------------------
# 2b. Terms
# ---------------------------------------------------------------------------

def _terms(options):
    """Every term that overlaps the years asked for, with whether the years cut it short."""
    first, last = fiscal_year_bounds(options.first_fy)[0], fiscal_year_bounds(options.last_fy)[1]
    return [(term, term.first < first or term.last > last) for term in terms_between(first, last)]


def _year_before(code):
    """``A25`` for ``A26``: the same term a year earlier."""
    return '%s%02d' % (code[0], (int(code[1:]) - 1) % 100)


def terms(facts, lines, options):
    """Events in each term by client type, each against the same term a year earlier. A term still running, still to
    come or cut short by the years asked for has no change: a part term against a whole one would mislead."""
    wanted = _wanted(facts, options)
    names = _type_order(wanted)
    by_term = _by_year(wanted, key=lambda fact: term_for(fact.day).code)
    shown = [(term, cut) for term, cut in _terms(options) if term.first <= options.today or by_term.get(term.code)]
    codes = {term.code for term, cut in shown if not cut}
    columns = ([Column('term', 'Term')]
               + [Column('t%s' % index, name, Column.NUMBER) for index, name in enumerate(names)]
               + [Column('events', 'Events', Column.NUMBER),
                  Column('before', 'A year earlier', Column.NUMBER, title='The same term the year before'),
                  Column('change', 'Change', Column.NUMBER, signed=True)])
    rows = []
    for term, cut in shown:
        shows = by_term.get(term.code, [])
        cells = {'term': term.code, 'events': len(shows)}
        for index, name in enumerate(names):
            cells['t%s' % index] = sum(1 for fact in shows if type_name(fact) == name)
        before = _year_before(term.code)
        if before in codes and not cut:
            cells['before'] = len(by_term.get(before, []))
            if term.last < options.today:
                cells['change'] = cells['events'] - cells['before']
        if cut:
            note = 'Part of the term: only the days in the years asked for'
        elif term.first > options.today:
            note = 'Still to come: booked events only'
        elif term.last >= options.today:
            note = 'Still running'
        else:
            note = ''
        rows.append(Row(cells, note=note))
    return Report('terms', 'Terms', options.period, _dates(options), options.file_part, columns,
                  [Section('Events by term', rows, empty="No terms in these years.")],
                  notes=["Each term starts on a fixed day in the break before it, so new student orientation is A "
                         "term. Change is given only for a term that has ended, against the same term a year "
                         "earlier."])


# ---------------------------------------------------------------------------
# 2c. What one event costs
# ---------------------------------------------------------------------------

def _quarters(values):
    """The value a quarter fall below, the median, and the value a quarter rise above."""
    values = sorted(values)
    if not values:
        return None, None, None
    if len(values) == 1:
        return values[0], values[0], values[0]
    low, middle, high = statistics.quantiles(values, n=4, method='inclusive')
    return money(low), money(middle), money(high)


def price_spread(facts, lines, options):
    """Full price per event for each client type and each kind of event: the median and the middle half, so "what
    does an event cost" has an answer a few big shows don't skew."""
    wanted = _wanted(facts, options)
    columns = [Column('line', 'Client type'), Column('events', 'Events', Column.NUMBER),
               Column('low', 'A quarter cost less than', Column.MONEY),
               Column('median', 'Median', Column.MONEY),
               Column('high', 'A quarter cost more than', Column.MONEY),
               Column('largest', 'Largest', Column.MONEY), Column('total', 'Full price', Column.MONEY)]

    def row(label, shows):
        prices = [fact.full_price for fact in shows]
        low, middle, high = _quarters(prices)
        return Row({'line': label, 'events': len(shows), 'low': low, 'median': middle, 'high': high,
                    'largest': max(prices) if prices else None, 'total': _sum(prices)})

    by_type = _by_year(wanted, key=type_name)
    by_kind = _by_year(wanted, key=lambda fact: fact.event.kind)
    kinds = sorted(by_kind, key=lambda kind: (kind.order, kind.name))
    total = row('All events', wanted)
    sections = [
        Section('Full price per event, by client type', [row(name, by_type[name]) for name in _type_order(wanted)],
                total, empty="No events.", note='Every year asked for together.'),
        Section('Full price per event, by kind of event', [row(kind.name, by_kind[kind]) for kind in kinds],
                total, empty="No events.", columns=[Column('line', 'Kind of event')] + columns[1:]),
    ]
    return Report('price-spread', 'Full price per event', options.period, _dates(options), options.file_part, columns,
                  sections, notes=["The median is the middle event: half cost less and half more. Between the two "
                                   "quarter figures lie the middle half of events."])


def _type_order(facts):
    from events.models import ClientType as ClientTypeRow
    known = list(ClientTypeRow.objects.values_list('name', flat=True))
    seen = {type_name(fact) for fact in facts}
    return [name for name in known if name in seen] + sorted(seen - set(known) - {NOT_CLASSIFIED}) + \
        ([NOT_CLASSIFIED] if NOT_CLASSIFIED in seen else [])


# ---------------------------------------------------------------------------
# 3. Service mix
# ---------------------------------------------------------------------------

def _categories():
    from events.models import Category
    return list(Category.objects.order_by('order', 'name').values_list('name', flat=True))


def service_mix(facts, lines, options):
    wanted = _wanted(facts, options)
    categories = _categories()
    columns = [Column('category', 'Service'), Column('events', 'Events booking it', Column.NUMBER),
               Column('events_share', 'Share of events', Column.PERCENT),
               Column('value', 'Service value', Column.MONEY), Column('value_share', 'Share of value', Column.PERCENT),
               Column('student', 'Student organization events', Column.NUMBER),
               Column('department', 'Department and external events', Column.NUMBER)]
    sections = []
    for year in options.years:
        shows = [fact for fact in wanted if fact.fiscal_year == year]
        value = _sum(f.value for f in shows)
        names = categories + sorted({c for f in shows for c in f.categories} - set(categories))
        rows = []
        for name in names:
            using = [f for f in shows if name in f.categories]
            if not using:
                continue
            mine = _sum(f.value_in(name) for f in using)
            rows.append(Row({'category': name, 'events': len(using), 'events_share': _percent(len(using), len(shows)),
                             'value': mine, 'value_share': _percent(mine, value),
                             'student': sum(1 for f in using if f.group == ClientType.STUDENT_ORG),
                             'department': sum(1 for f in using if f.group == ClientType.DEPARTMENT)}))
        total = Row({'category': 'All events', 'events': len(shows), 'value': value,
                     'student': sum(1 for f in shows if f.group == ClientType.STUDENT_ORG),
                     'department': sum(1 for f in shows if f.group == ClientType.DEPARTMENT)})
        sections.append(Section(options.label(year), rows, total, empty="No service was booked this year."))
    return Report('service-mix', 'Service mix', options.period, _dates(options), options.file_part, columns, sections,
                  notes=notes(options) + [
                      "Service value is each service and extra after its share of the event's discounts and fees, so "
                      "the services add up to the event's value to the cent. An event books a service when any "
                      "service or extra in its category is on it."])


# ---------------------------------------------------------------------------
# 4. Fall and spring
# ---------------------------------------------------------------------------

def halves(facts, lines, options):
    wanted = _wanted(facts, options)
    columns = [Column('half', 'Half'), Column('events', 'Events', Column.NUMBER),
               Column('full', 'Full price', Column.MONEY),
               Column('student', 'Student organization events', Column.NUMBER),
               Column('department', 'Department and external events', Column.NUMBER)]
    rows = []
    for year in options.years:
        for half in ('Fall', 'Spring'):
            shows = [f for f in wanted if f.fiscal_year == year and f.half == half]
            rows.append(Row({'half': '%s %s' % (_short(year), half.lower()), 'events': len(shows),
                             'full': _sum(f.full_price for f in shows),
                             'student': sum(1 for f in shows if f.group == ClientType.STUDENT_ORG),
                             'department': sum(1 for f in shows if f.group == ClientType.DEPARTMENT)},
                            note='' if options.complete(year) else 'So far'))
    return Report('halves', 'Fall and spring', options.period, _dates(options), options.file_part, columns,
                  [Section('Fall and spring', rows)],
                  notes=["Fall is the first six months of the fiscal year, spring the rest."])


# ---------------------------------------------------------------------------
# 5. Billing status
# ---------------------------------------------------------------------------

def billing(facts, lines, options):
    years = set(options.years)
    shows = [f for f in facts if f.fiscal_year in years and f.event.kind.counts_in_stats
             and f.why_not != NOT_COUNTED_LEFT_OUT and (options.include_not_confirmed or f.stage != NOT_CONFIRMED)]
    columns = [Column('line', 'Status')]
    for year in options.years:
        columns += [Column('n%s' % year, '%s events' % options.label(year), Column.NUMBER),
                    Column('c%s' % year, '%s charged' % options.label(year), Column.MONEY)]
    rows = []
    for status in BILLING_STATUSES:
        cells = {'line': status}
        mine = [f for f in shows if f.billing_status == status]
        if not mine:
            continue
        for year in options.years:
            those = [f for f in mine if f.fiscal_year == year]
            cells['n%s' % year], cells['c%s' % year] = len(those), _sum(f.charged for f in those)
        rows.append(Row(cells))
    return Report('billing', 'Billing status', options.period, _dates(options), options.file_part, columns,
                  [Section('Billing status', rows, empty="No events in these years.")],
                  notes=["Charged is the price, not what the bill says. A cancelled event whose costs were still "
                         "billed has a line of its own."])


# ---------------------------------------------------------------------------
# 6. Top clients
# ---------------------------------------------------------------------------

def top_clients(facts, lines, options):
    wanted = [f for f in _wanted(facts, options) if f.group != ClientType.INTERNAL]
    clients, by_client = {}, defaultdict(list)
    for fact in wanted:
        key = fact.payer.pk if fact.payer is not None else None
        clients[key] = fact.payer
        by_client[key].append(fact)
    ranked = sorted(by_client, key=lambda key: (-_sum(f.full_price for f in by_client[key]),
                                                clients[key].name if clients[key] else ''))
    columns = [Column('client', 'Client'), Column('type', 'Type')]
    for year in options.years:
        columns += [Column('n%s' % year, '%s events' % options.label(year), Column.NUMBER),
                    Column('f%s' % year, '%s full price' % options.label(year), Column.MONEY)]
    rows = []
    for key in ranked[:TOP]:
        mine = by_client[key]
        cells = {'client': clients[key].name if clients[key] else 'No client on file', 'type': type_name(mine[0])}
        for year in options.years:
            those = [f for f in mine if f.fiscal_year == year]
            cells['n%s' % year], cells['f%s' % year] = len(those), _sum(f.full_price for f in those)
        rows.append(Row(cells, url=reverse('orgs:detail', args=[key]) if key else None))
    return Report('top-clients', 'Top clients', options.period, _dates(options), options.file_part, columns,
                  [Section('The %s clients with the highest full price' % TOP, rows, empty="No events.")],
                  notes=["LNL's own events are left out. The client is who paid: a multi-bill's Bill to, else the "
                         "event's payer, else its first client."])


# ---------------------------------------------------------------------------
# 7. Rentals and buy or rent
# ---------------------------------------------------------------------------

def _gear_lines(lines, test):
    return [line for line in lines if line.kind is not None and test(line.kind)]


def _type_rows(gear, options, count=True):
    """Spend by equipment type and year, with times hired and distinct events: a split counts toward its own types."""
    spend, times, events = defaultdict(lambda: defaultdict(lambda: ZERO)), defaultdict(int), defaultdict(set)
    names = {}
    for line in gear:
        for kind_type, amount in splits_by_type(line):
            name = kind_type.name if kind_type is not None else 'Other'
            names[name] = kind_type.order if kind_type is not None else 999
            spend[name][line.fiscal_year] += amount
            times[name] += 1
            if line.fact is not None:
                events[name].add(line.fact.pk)
    rows = []
    for name in sorted(spend, key=lambda n: (-_sum(spend[n].values()), names[n], n)):
        row = _year_row(name, dict(spend[name]), options)
        if count:
            row.cells['times'], row.cells['events'] = times[name], len(events[name])
        rows.append(row)
    return rows


def rentals(facts, lines, options):
    wanted = _wanted(facts, options)
    mine = _counted_lines(lines, options, wanted)
    sections = []

    rented = _gear_lines(mine, lambda k: k.purpose == RENTED_IN)
    type_columns = [Column('line', 'Equipment type')] + _year_columns(options, Column.MONEY) + [
        Column('times', 'Times hired', Column.NUMBER), Column('events', 'Events', Column.NUMBER)]
    rows = _type_rows(rented, options)
    total = _year_row('All hired-in gear', {y: _sum(line.amount for line in rented if line.fiscal_year == y)
                                            for y in options.years}, options)
    sections.append(Section('Hired in, by equipment type', rows, total, columns=type_columns,
                            empty="No gear was hired in these years.", chart='rented-in'))

    kinds = OrderedDict()
    for line in mine:
        if line.kind is not None:
            kinds.setdefault(line.kind.name, (line.kind.order, []))[1].append(line)
    kind_rows = [_year_row(name, {y: _sum(line.amount for line in group if line.fiscal_year == y) for y in options.years},
                           options) for name, (order, group) in sorted(kinds.items(), key=lambda i: (i[1][0], i[0]))]
    sections.append(Section('Charge lines, by kind', kind_rows,
                            columns=[Column('line', 'Kind')] + _year_columns(options, Column.MONEY),
                            empty="No charge lines in these years."))

    vendors = defaultdict(lambda: ZERO)
    for line in _gear_lines(mine, lambda k: k.pass_through):
        vendors[line.vendor.name if line.vendor is not None else 'No vendor on file'] += line.amount
    vendor_rows = [Row({'vendor': name, 'spend': amount}) for name, amount in
                   sorted(vendors.items(), key=lambda item: (-item[1], item[0]))[:TOP]]
    vendor_columns = [Column('vendor', 'Vendor'), Column('spend', 'Passed through', Column.MONEY)]
    sections.append(Section('Top vendors', vendor_rows, columns=vendor_columns,
                            empty="No vendor was paid through LNL in these years."))

    sections.append(buy_or_rent(rented, options))

    out = _gear_lines(mine, lambda k: k.purpose == GEAR_OUT)
    sections.append(Section("LNL's gear rented out, by equipment type", _type_rows(out, options, count=False),
                            columns=[Column('line', 'Equipment type')] + _year_columns(options, Column.MONEY),
                            empty="No gear was rented out in these years."))

    sections.append(extras(wanted, options))

    biggest = sorted(rented, key=lambda line: -line.amount)[:TOP]
    sections.append(Section('The %s biggest hired-in lines' % TOP, [_line_row(line, options) for line in biggest],
                            columns=_line_columns(), empty="No gear was hired in these years."))
    return Report('rentals', 'Rentals and buy or rent', options.period, _dates(options), options.file_part,
                  type_columns, sections, notes=notes(options) + [
                      "Hired-in gear is every line of the kind for gear hired in. A mixed package "
                      "counts toward each of its splits' types; one not split yet counts as a mixed package.",
                      "Buy or rent uses the complete fiscal years in range only: average yearly hire, times the share "
                      "a purchase would replace, less yearly upkeep, is the yearly gain. Payback is the price over "
                      "that gain."])


def buy_or_rent(rented, options):
    complete = [year for year in options.years if options.complete(year)]
    from analytics.models import EquipmentType
    spend = defaultdict(lambda: ZERO)
    for line in rented:
        if line.fiscal_year in complete:
            for kind_type, amount in splits_by_type(line):
                if kind_type is not None:
                    spend[kind_type.pk] += amount
    columns = [Column('type', 'Equipment type'),
               Column('average', 'Hired a year', Column.MONEY,
                      title='Average over the complete fiscal years in range'),
               Column('price', 'Purchase price', Column.MONEY), Column('upkeep', 'Upkeep a year', Column.MONEY),
               Column('share', 'Share replaced', Column.PERCENT), Column('gain', 'Gain a year', Column.MONEY),
               Column('payback', 'Payback (years)', Column.NUMBER),
               Column('five', 'Five-year return', Column.MONEY, coloured=True)]
    rows = []
    for kind_type in EquipmentType.objects.filter(active=True).exclude(purpose__in=('mixed', 'fallback')):
        average = money(spend[kind_type.pk] / len(complete)) if complete else None
        if not average and kind_type.purchase_price is None:
            continue
        price = kind_type.purchase_price
        upkeep = kind_type.yearly_upkeep or ZERO
        gain = money(average * kind_type.replace_share - upkeep) if average is not None else None
        cells = {'type': kind_type.name, 'average': average, 'price': price if price is not None else UNKNOWN,
                 'upkeep': kind_type.yearly_upkeep if kind_type.yearly_upkeep is not None else UNKNOWN,
                 'share': money(kind_type.replace_share * 100), 'gain': gain}
        if price is None or gain is None:
            cells['payback'], cells['five'] = UNKNOWN, UNKNOWN
        else:
            cells['payback'] = (price / gain).quantize(Decimal('0.1')) if gain > 0 else None
            cells['five'] = gain * 5 - price
        rows.append(Row(cells, url=reverse('analytics:equipment') + '#type-%s' % kind_type.pk
                        if _has_url('analytics:equipment') else None))
    unpriced = sum(1 for row in rows if row.cells['price'] is UNKNOWN)
    note = ''
    if rows and unpriced == len(rows):
        note = "No purchase price is set yet, so payback and return show ?. Prices are set under Classify, Equipment."
    elif unpriced:
        note = "%s of %s types have no purchase price yet, so their payback shows ?." % (unpriced, len(rows))
    return Section('Buy or rent', rows, columns=columns, note=note,
                   empty="No complete fiscal year in range, or no gear hired in it." if not complete else
                   "No gear was hired in the complete years in range, and no purchase price is set.")


def _has_url(name):
    try:
        reverse(name)
        return True
    except Exception:
        return False


def extras(wanted, options):
    qty, amount, names = defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(lambda: ZERO)), {}
    for fact in wanted:
        for line in fact.lines:
            if line.kind != Line.EXTRA:
                continue
            names[line.item.pk] = line.item.name
            qty[line.item.pk][fact.fiscal_year] += line.quantity
            amount[line.item.pk][fact.fiscal_year] += line.amount
    columns = [Column('line', 'Extra')]
    for year in options.years:
        columns += [Column('q%s' % year, '%s how many' % options.label(year), Column.NUMBER),
                    Column('a%s' % year, '%s at list price' % options.label(year), Column.MONEY)]
    rows = []
    for pk in sorted(names, key=lambda pk: (-_sum(amount[pk].values()), names[pk])):
        cells = {'line': names[pk]}
        for year in options.years:
            cells['q%s' % year], cells['a%s' % year] = qty[pk].get(year, 0), amount[pk].get(year, ZERO)
        rows.append(Row(cells))
    return Section('Extras booked', rows, columns=columns, empty="No extras were booked in these years.")


def _line_columns():
    return [Column('event', 'Event'), Column('day', 'Date', Column.DATE), Column('item', 'Line', wraps=True),
            Column('kind', 'Kind'), Column('type', 'Equipment type'), Column('vendor', 'Vendor'),
            Column('amount', 'Amount', Column.MONEY)]


def _line_row(line, options):
    fact = line.fact
    shown = fact is not None and (options.visible is None or fact.pk in options.visible)
    event = fact.name if shown else ('A hidden event' if fact is not None else line.event_name or 'A multi-bill')
    type_words = ''
    if line.splits:
        type_words = ', '.join('%s %s' % (split.equipment_type, split.amount) for split in line.splits)
    elif line.equipment_type is not None:
        type_words = line.equipment_type.name
    return Row({'event': event, 'day': fact.day if fact is not None else None, 'item': line.item,
                'kind': line.kind.name if line.kind else NOT_CLASSIFIED, 'type': type_words or None,
                'vendor': line.vendor.name if line.vendor is not None else None, 'amount': line.amount},
               url=fact.event.get_absolute_url() if shown else None,
               projection=shown and fact.pk in options.projection)


# ---------------------------------------------------------------------------
# The tables of events and of charge lines
# ---------------------------------------------------------------------------

def events_table(facts, lines, options, filters=None):
    """Every event in the years, counted or not, as one row each, with ``filters`` (``client_type``, ``category``,
    ``status``, ``counts``) applied. Events the person can't see by name are counted in a note, not listed."""
    filters = filters or {}
    years = set(options.years)
    shown, hidden = [], 0
    for fact in facts:
        if fact.fiscal_year not in years or not _matches(fact, filters, options):
            continue
        if options.visible is not None and fact.pk not in options.visible:
            hidden += 1
            continue
        shown.append(fact)
    columns = [Column('event', 'Event'), Column('day', 'Date', Column.DATE), Column('stage', 'Stage'),
               Column('client', 'Client', wraps=True), Column('type', 'Client type'),
               Column('services', 'Services', wraps=True),
               Column('full', 'Full price', Column.MONEY), Column('charged', 'Charged', Column.MONEY),
               Column('pass', 'Pass-through', Column.MONEY), Column('status', 'Billing status'),
               Column('counts', 'Counts', title="Why not, if it doesn't")]
    rows = [Row({'event': f.name, 'day': f.day, 'stage': STAGE_WORDS[f.stage],
                 'client': f.payer.name if f.payer else None, 'type': type_name(f),
                 'services': ', '.join(sorted(f.categories)) or None, 'full': f.full_price, 'charged': f.charged,
                 'pass': f.pass_through, 'status': f.billing_status, 'counts': f.why_not or 'Yes'},
                url=f.event.get_absolute_url(), tone='' if f.counts else 'muted', projection=f.pk in options.projection)
            for f in shown]
    warnings = ['%s event%s you can\'t see by name %s left out of this table.' % (
        hidden, '' if hidden == 1 else 's', 'is' if hidden == 1 else 'are')] if hidden else []
    total = Row({'event': '%s event%s' % (len(shown), '' if len(shown) == 1 else 's'),
                 'full': _sum(f.full_price for f in shown if f.counts),
                 'charged': _sum(f.charged for f in shown if f.counts),
                 'pass': _sum(f.pass_through for f in shown if f.counts)})
    return Report('events', 'Events', options.period, _dates(options), options.file_part, columns,
                  [Section('Events', rows, total, empty="No events match.", find=True)], warnings=warnings,
                  notes=["Totals add up the events that count. One that doesn't is greyed, with why."])


def _matches(fact, filters, options):
    if filters.get('client_type') and type_name(fact) != filters['client_type']:
        return False
    if filters.get('category') and filters['category'] not in fact.categories:
        return False
    if filters.get('status') and fact.billing_status != filters['status']:
        return False
    if filters.get('stage') and fact.stage != filters['stage']:
        return False
    counts = filters.get('counts')
    if counts == 'yes' and not (fact.counts and (options.include_not_confirmed or fact.stage != NOT_CONFIRMED)):
        return False
    if counts == 'no' and fact.counts:
        return False
    return True


def charges_table(facts, lines, options, filters=None):
    """Every charge line in the years, with its kind, type, vendor and splits."""
    filters = filters or {}
    years = set(options.years)
    mine = [line for line in lines if line.fiscal_year in years]
    if filters.get('kind'):
        mine = [line for line in mine if line.kind is not None and line.kind.name == filters['kind']]
    if filters.get('equipment_type'):
        mine = [line for line in mine if any(t is not None and t.name == filters['equipment_type']
                                             for t, _ in splits_by_type(line))]
    columns = _line_columns() + [Column('source', 'From'), Column('decided', 'Decided by'),
                                 Column('counts', 'Counts')]
    words = {'rental': 'Rental', 'oneoff': 'One-off charge', 'multibill_charge': 'Multi-bill charge',
             'rental-fee': 'Worked out'}
    decided = {'auto': 'A rule', 'hand': 'A person', 'rule, not saved': 'A rule, not saved yet', '': 'Its kind'}
    rows, hidden = [], 0
    for line in sorted(mine, key=lambda line: (line.fact.day if line.fact else datetime.date.min, line.key)):
        if line.fact is not None and options.visible is not None and line.fact.pk not in options.visible:
            hidden += 1
            continue
        row = _line_row(line, options)
        row.cells.update({'source': words.get(line.source, line.source),
                          'decided': decided.get(line.decided_by, line.decided_by),
                          'counts': 'Yes' if line.fact is not None and line.fact.counts else 'No'})
        rows.append(row)
    warnings = ["%s line%s on events you can't see by name %s left out." % (
        hidden, '' if hidden == 1 else 's', 'is' if hidden == 1 else 'are')] if hidden else []
    return Report('charges', 'Charge lines', options.period, _dates(options), options.file_part, columns,
                  [Section('Charge lines', rows, empty="No charge lines match.", find=True)], warnings=warnings)


# ---------------------------------------------------------------------------
# The Trends page: the headline and the tables under it, as one report
# ---------------------------------------------------------------------------

#: The parts of the Trends page, in order, each with the words its tables are headed with.
TREND_PARTS = (
    (headline, ''),
    (client_types, 'Client types'),
    (terms, ''),
    (price_spread, ''),
    (service_mix, 'Service mix'),
    (halves, ''),
    (billing, ''),
    (top_clients, ''),
)


def trends(facts, lines, options):
    """Every part of the Trends page as one report, so the page and its CSV hold the same tables.

    A part with a table a year (client types, service mix) puts the latest year first, open, with the chart of every
    year above it, and folds the earlier years under their headings: one year's table is what most people read."""
    parts = [(build(facts, lines, options), words) for build, words in TREND_PARTS]
    charts = {client_types: 'client-types', terms: 'terms', service_mix: 'service-mix', halves: 'halves'}
    for (report, words), (build, _) in zip(parts, TREND_PARTS):
        if words and len(report.sections) > 1:
            report.sections.reverse()
            for section in report.sections[1:]:
                section.folded = True
        if build in charts and report.sections:
            report.sections[0].chart = charts[build]
            if words and len(options.years) > 1:
                report.sections[0].note = 'The chart shows every year, %s; the table, %s only.' % (
                    options.period, options.label(options.years[-1]))
    marked = _milestone_words(options)
    sections, seen_notes = [], []
    for report, words in parts:
        for section in report.sections:
            if marked and section.chart and section.chart in MARKED_CHARTS:
                section.note = ' '.join(part for part in (section.note, marked) if part)
        for section in report.sections:
            if words:
                section.title = '%s, %s' % (words, section.title)
            sections.append(section)
        for note in report.notes:
            if note not in seen_notes:
                seen_notes.append(note)
    first = parts[0][0]
    return Report('trends', 'Trends', options.period, _dates(options), options.file_part, first.columns, sections,
                  first.stats, seen_notes, first.warnings)


#: The charts whose axis is years or terms, which draw the milestones.
MARKED_CHARTS = ('client-types', 'terms', 'service-mix', 'halves', 'worth')


def _milestones(options):
    first, last = fiscal_year_bounds(options.first_fy)[0], fiscal_year_bounds(options.last_fy)[1]
    return list(Milestone.objects.filter(day__gte=first, day__lte=last))


def _milestone_words(options):
    """The milestones in the years, in words, for the line under a chart that draws them: a chart can't be read
    aloud, and a printed one has no tooltips."""
    found = _milestones(options)
    if not found:
        return ''
    return '%s %s.' % ('The dashed line marks' if len(found) == 1 else 'The dashed lines mark', '; '.join(
        '%s (%s)' % (milestone.label, _day(milestone.day)) for milestone in found))


def _place(day, spans):
    """Where a day falls on a chart whose columns are ``spans`` (``[(first, last)]``): the column and how far through
    it, from 0 to 1. ``None`` when it is in none of them."""
    for index, (first, last) in enumerate(spans):
        if first <= day <= last:
            return index, (day - first).days / ((last - first).days + 1)
    return None


def marks(spans, options):
    """The milestones on a chart whose columns are ``spans``, for ``static/js/analytics.js`` to draw."""
    out = []
    for milestone in _milestones(options):
        found = _place(milestone.day, spans)
        if found is not None:
            out.append({'index': found[0], 'fraction': round(found[1], 3), 'label': milestone.label})
    return out


def chart(kind, labels, series, money_ticks=False, percent=False, stacked=False, horizontal=False, spans=None,
          options=None, ordered=False):
    """One chart for ``static/js/analytics.js``: bars or lines, its labels and series, how to write its figures, and
    the milestones on it.

    A series' colour comes from what it is, never its place: a series may say ``'tone': 'none'`` (grey, for what has
    no answer, such as not classified), ``'soft'`` (the series before it, lighter, for its pair) or ``'projection'``
    (purple, which means nothing else). ``ordered`` draws the series as steps of one blue, for a scale in order."""
    return {'type': kind, 'labels': labels, 'series': series, 'money': money_ticks, 'percent': percent,
            'stacked': stacked, 'horizontal': horizontal, 'ordered': ordered,
            'marks': marks(spans, options) if spans is not None and options is not None else []}


def _tone(name):
    """Not classified is drawn grey, as having no answer."""
    return {'tone': 'none'} if name == NOT_CLASSIFIED else {}


def chart_data(facts, lines, options):
    """What the Trends and Rentals charts draw, by the name of the section each sits in: ``{name: chart}``."""
    wanted = _wanted(facts, options)
    years = options.years
    labels = [options.label(year) for year in years]
    year_spans = [fiscal_year_bounds(year) for year in years]
    names = _type_order(wanted)
    by_type = [{'label': name, 'data': [sum(1 for f in wanted if f.fiscal_year == y and type_name(f) == name)
                                        for y in years], **_tone(name)} for name in names]
    categories = _categories()
    mix = []
    for name in categories:
        shares = []
        for year in years:
            shows = [f for f in wanted if f.fiscal_year == year]
            value = _sum(f.value for f in shows)
            shares.append(float(_percent(_sum(f.value_in(name) for f in shows), value)) if value else 0)
        if any(shares):
            mix.append({'label': name, 'data': shares})
    halves_data = [{'label': half, 'data': [sum(1 for f in wanted if f.fiscal_year == y and f.half == half)
                                            for y in years]} for half in ('Fall', 'Spring')]
    rented = _gear_lines(_counted_lines(lines, options, wanted), lambda k: k.purpose == RENTED_IN)
    spend = defaultdict(lambda: ZERO)
    for line in rented:
        for kind_type, amount in splits_by_type(line):
            spend[kind_type.name if kind_type is not None else 'Other'] += amount
    gear = sorted(spend.items(), key=lambda item: -item[1])[:12]

    # What the work was worth against what was charged: the Money table's main lines.
    mine = _counted_lines(lines, options, wanted)
    by_year, lines_by_year = _by_year(wanted), _by_year(mine)
    full = [_sum(f.full_price for f in by_year.get(y, [])) for y in years]
    passed = [_sum(line.amount for line in lines_by_year.get(y, []) if line.kind and line.kind.pass_through)
              for y in years]
    worth = [
        {'label': 'Full price', 'data': [float(value) for value in full]},
        {'label': 'LNL work', 'data': [float(value - through) for value, through in zip(full, passed)]},
        {'label': 'Charged to clients', 'data': [float(_sum(f.charged for f in by_year.get(y, []))) for y in years]},
        {'label': 'Covered by SGA', 'data': [float(_sum(f.covered_by_sga for f in by_year.get(y, []))) for y in years]},
    ]

    # Events by term and client type, the Terms table's columns.
    by_term = _by_year(wanted, key=lambda fact: term_for(fact.day).code)
    shown = [term for term, cut in _terms(options) if term.first <= options.today or by_term.get(term.code)]
    term_series = [{'label': name, 'data': [sum(1 for f in by_term.get(term.code, []) if type_name(f) == name)
                                            for term in shown], **_tone(name)} for name in names]
    return {
        'client-types': chart('bar', labels, by_type, stacked=True, spans=year_spans, options=options),
        'terms': chart('bar', [term.code for term in shown], term_series, stacked=True,
                       spans=[(term.first, term.last) for term in shown], options=options),
        'service-mix': chart('bar', labels, mix, stacked=True, percent=True, spans=year_spans, options=options),
        'halves': chart('bar', labels, halves_data, spans=year_spans, options=options),
        'worth': chart('line', labels, worth, money_ticks=True, spans=year_spans, options=options),
        'rented-in': chart('bar', [name for name, _ in gear],
                           [{'label': 'Hired in', 'data': [float(amount) for _, amount in gear]}],
                           money_ticks=True, horizontal=True),
    }
