"""Analytics' reports: what LNL did, laid out to print and to download, beside finance's, which say what money moved.

Each is a pure function that returns a finance ``Report`` (``finance/reports.py``), so the page, the CSV and the printed
sheet come from the same rows. They read events, their prices, their charges and the crew's hours, never the ledger. A new
one is a function and a row in ``REPORTS``.
"""
import statistics
from collections import Counter, OrderedDict, defaultdict
from decimal import Decimal

from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from events import terms
from events.models import BaseEvent, Hours
from events.states import UNDECIDED
from events.visibility import visible_to
from finance import activity
from finance.models import ZERO, ClientType, fiscal_year_bounds, fiscal_year_for
from finance.reports import (Column, Period, Report, Row, Section, Stat, _dollars, _plural, _year_back, percent,
                             short_year)

from . import crew as crew_tab
from . import gear
from .charts import COUNTED_NOTE, SERVICE_VALUE_NOTE, client_group

CLIENT_TYPE_NOTE = ("A client counts as its category says. With no category, one whose Workday fund is 810 "
                    "is a student organization and any other fund is a department or an outside client, "
                    "billed at full rates. The fund is read from the event, or else from its client.")
EVENTS_COUNTED_NOTE = ("Every approved event that ran, up to today; canceled and test events "
                       "are left out. The Event Production / Projection switch does not apply: "
                       "films count under the Projection service.")


def _client_label(org):
    return org.name if org is not None else 'No client on file'


def _share(part, whole):
    """ ``part`` as a percentage of ``whole``, or ``None`` when there is no whole to take it of. """
    return percent(part, whole) if whole else None


def _work_groups(work):
    """
    ``(by client type, by service, by client)``: what the shows in ``work``
    come to, added up once each way.
    """
    groups = OrderedDict((kind, {'events': 0, 'value': ZERO, 'billed': ZERO})
                         for kind in activity.CLIENT_GROUPS)
    by_category = OrderedDict((name, defaultdict(lambda: ZERO))
                              for name in activity.category_names())
    clients = OrderedDict()
    for item in work:
        key = item.client.pk if item.client is not None else None
        client = clients.setdefault(key, {'client': item.client, 'type': item.client_type,
                                          'events': 0, 'value': ZERO, 'billed': ZERO})
        for entry in (groups[item.client_type], client):
            entry['events'] += 1
            entry['value'] += item.value
            entry['billed'] += item.billed or ZERO
        for line in item.lines:
            by_category.setdefault(line.category_name, defaultdict(lambda: ZERO))
            by_category[line.category_name][item.client_type] += line.net
    return groups, by_category, clients


def _services_section(groups, by_category, wear):
    """
    Each service's value by who used it. LNL's own shows and those with no
    client type get a column only when they come to something.
    """
    columns = [Column('category', 'Service'),
               Column('student', 'Student organizations', Column.MONEY),
               Column('external', 'Departments and external', Column.MONEY)]
    if groups[ClientType.INTERNAL]['value']:
        columns.append(Column('internal', "LNL's own", Column.MONEY))
    if groups[ClientType.UNKNOWN]['value']:
        columns.append(Column('unplaced', 'Not classified', Column.MONEY))
    columns += [Column('total', 'Total', Column.MONEY),
                Column('wear', 'External wear %', Column.PERCENT,
                       title="Departments and external, over student organizations and "
                             "departments together")]
    kinds = {'student': ClientType.STUDENT_ORG, 'external': ClientType.DEPARTMENT,
             'internal': ClientType.INTERNAL, 'unplaced': ClientType.UNKNOWN}
    rows, totals = [], defaultdict(lambda: ZERO)
    for name, values in by_category.items():
        cells = {key: values[kind] for key, kind in kinds.items()}
        cells['total'] = sum(cells.values(), ZERO)
        if not cells['total']:
            continue
        for key, amount in cells.items():
            totals[key] += amount
        rows.append(Row(dict(cells, category=name,
                             wear=_share(cells['external'], cells['student'] + cells['external']))))
    return Section('By service', rows, Row(dict(totals, category='All services', wear=wear)),
                   columns=columns, empty="No services booked.")


def work_split(period, today=None):
    """
    How LNL's work divides between student organizations and departments (with
    outside clients), by the value of what each used rather than by what was
    billed. From FY27 an SGA-funded show is charged only for its sub-rentals and
    one-off charges, but it wears the gear like any other.

    The *external wear percentage* is the departmental and outside share of
    that value, over the work that can be placed:
    departments and external / (student organizations + departments and
    external).
    """
    today = today or timezone.localdate()
    work = activity.load_work(period.first, period.last, today)
    groups, by_category, clients = _work_groups(work)
    student, external = groups[ClientType.STUDENT_ORG], groups[ClientType.DEPARTMENT]
    unplaced = groups[ClientType.UNKNOWN]
    events = len(work)
    value = sum((group['value'] for group in groups.values()), ZERO)
    placed = student['value'] + external['value']
    wear = _share(external['value'], placed)

    who = [Column('group', 'Client type'), Column('events', 'Events', Column.NUMBER),
           Column('events_share', 'Share of events', Column.PERCENT),
           Column('value', 'Service value', Column.MONEY),
           Column('value_share', 'Share of value', Column.PERCENT),
           Column('billed', 'Billed', Column.MONEY,
                  title="The latest bill for each event, or its share of a multi-bill")]
    who_rows = [Row({'group': label, 'events': groups[kind]['events'],
                     'events_share': _share(groups[kind]['events'], events),
                     'value': groups[kind]['value'],
                     'value_share': _share(groups[kind]['value'], value),
                     'billed': groups[kind]['billed']})
                for kind, label in activity.CLIENT_GROUPS.items()
                if groups[kind]['events'] or kind not in (ClientType.INTERNAL, ClientType.UNKNOWN)]
    who_total = Row({'group': 'All events', 'events': events, 'value': value,
                     'billed': sum((group['billed'] for group in groups.values()), ZERO)})

    client_columns = [Column('client', 'Client'), Column('type', 'Type'),
                      Column('events', 'Events', Column.NUMBER),
                      Column('value', 'Service value', Column.MONEY),
                      Column('billed', 'Billed', Column.MONEY),
                      Column('share', 'Share of value', Column.PERCENT)]
    ordered = sorted(clients.values(),
                     key=lambda c: (-c['value'], -c['events'], _client_label(c['client'])))
    client_rows = [Row({'client': _client_label(entry['client']),
                        'type': activity.CLIENT_GROUPS[entry['type']], 'events': entry['events'],
                        'value': entry['value'], 'billed': entry['billed'],
                        'share': _share(entry['value'], value)},
                       url=(reverse('orgs:detail', args=[entry['client'].pk])
                            if entry['client'] is not None else None))
                   for entry in ordered]

    sections = [Section('Who the work was for', who_rows, who_total, columns=who),
                _services_section(groups, by_category, wear),
                Section('Clients', client_rows, columns=client_columns,
                        empty="No events in this period.")]

    def described(group):
        return '%s, %s billed' % (_plural(group['events'], 'event', 'events'), _dollars(group['billed']))

    stats = [
        Stat('Service value', value, _plural(events, 'event', 'events')),
        Stat('Student organizations', student['value'], described(student)),
        Stat('Departments and external', external['value'], described(external)),
        Stat('External wear percentage', wear,
             'departments and external, over all the work that can be placed',
             kind=Column.PERCENT),
    ]

    warnings = []
    if unplaced['events']:
        count, amount = unplaced['events'], unplaced['value']
        everything = placed + amount
        warning = ("%s worth %s cannot be placed: the client has no category that says, and neither "
                   "it nor the event has a Workday fund, so %s left out of the external wear "
                   "percentage." % (_plural(count, 'event', 'events'), _dollars(amount),
                                    'it is' if count == 1 else 'they are'))
        if amount and everything:
            warning += (" Counting them all as departmental would make it %s%%; all as "
                        "student organizations, %s%%. Giving the client a category "
                        "places them."
                        % (percent(external['value'] + amount, everything),
                           percent(external['value'], everything)))
        elif not amount:
            warning += " None of them has a service booked, so the percentage is the same."
        warnings.append(warning)

    notes = [SERVICE_VALUE_NOTE, CLIENT_TYPE_NOTE,
             "Each show's discounts and fees are shared out across the services they "
             "apply to, so the services add up to the show's value to the cent.",
             "Billed is the events app's latest bill for each event. From FY27 an "
             "SGA-funded show is charged only for its sub-rentals and one-off charges.",
             EVENTS_COUNTED_NOTE]
    return Report('work-split', 'Student organizations and departments', period.label,
                  period.dates, period.file_part, who, sections, stats, notes, warnings)


# ---------------------------------------------------------------------------
# Event activity, term over term and year over year
# ---------------------------------------------------------------------------

#: How the columns are cut, and what each cell counts.
TREND_GROUPINGS = OrderedDict((('term', 'Term over term'), ('year', 'Year over year')))
TREND_MEASURES = OrderedDict((('events', 'How many'), ('value', 'Service value')))

#: How many clients are listed before the rest are rolled up.
TREND_CLIENTS = 15


def _trend_periods(fiscal_year, by, today):
    """
    The columns: the selected fiscal year and the four before it, or every term
    of the selected year and the one before, never past today.

    Terms are the ones typed in, each whole, in the fiscal year its classes
    start in (:func:`finance.activity.terms_in`).
    """
    if by == 'year':
        return [Period.for_fiscal_year(year, today)
                for year in range(fiscal_year - 4, fiscal_year + 1)
                if fiscal_year_bounds(year)[0] <= today]
    periods = []
    for term in activity.terms_in((fiscal_year - 1, fiscal_year)):
        if term.first > today:
            continue
        partial = term.last > today
        periods.append(Period(term.first, min(term.last, today), to_date=partial,
                              name=term.code + (' to date' if partial else '')))
    return periods


def _comparison(latest, by):
    """
    What the latest column is measured against: the same dates a year before,
    or the same term a year before, up to the same point in it while the
    latest term is still running. ``None`` when that term isn't typed in.
    """
    if by == 'year':
        first, last = _year_back(latest.first), _year_back(latest.last)
        return Period(first, last, name=short_year(latest.fiscal_year - 1)
                      + (', same dates' if latest.to_date else ''))
    term = terms.term_for(latest.first)
    before = terms.year_before(term) if term is not None else None
    if before is None:
        return None
    if not latest.to_date:
        return Period(before.first, before.last, name=before.code)
    return Period(before.first, terms.same_point(term, latest.last, before),
                  name='%s, same point' % before.code)


def _item_label(line):
    """ How a service or an extra reads as a row. """
    item = line.item
    if line.kind == activity.Line.EXTRA:
        return '%s (add-on)' % item.name
    return item.longname


class _Trends:
    """
    What LNL did in each stretch of days, counted or added up by the row it
    goes on, and the rows drawn from that.

    A row's key is ``('all',)``, ``('group', client type)``, ``('category',
    name)``, ``('item', kind, pk)`` for one service or extra, ``('rentals',)``
    or ``('client', pk)``. ``columns`` is a list of shows for each column. The
    change column sets the ``latest`` of them against the shows in
    ``compared``, when that isn't ``None``.
    """

    def __init__(self, columns, latest, compared, counting):
        self.counting = counting
        self.zero = 0 if counting else ZERO
        self.categories = activity.category_names()
        #: What each service or extra is called, and where it sorts, by its key.
        self.labels, self.order = {}, {}
        self.clients = {}
        self.columns = [self._tally(shows) for shows in columns]
        self.latest = latest
        self.compared = self._tally(compared) if compared is not None else None

    def _tally(self, shows):
        out = defaultdict(lambda: self.zero)
        for show in shows:
            weight = 1 if self.counting else show.value
            out[('all',)] += weight
            out[('group', show.client_type)] += weight
            client = show.client.pk if show.client is not None else None
            self.clients[client] = show.client
            out[('client', client)] += weight
            for line in show.lines:
                self._name(line)
                out[('item',) + line.key] += line.quantity if self.counting else line.net
                if not self.counting:
                    out[('category', line.category_name)] += line.net
            if self.counting:
                # A service counts the shows that used it, however much of it each did.
                for name in {line.category_name for line in show.lines}:
                    out[('category', name)] += 1
            out[('rentals',)] += show.rental_items if self.counting else show.rental_cost
        return out

    def _name(self, line):
        label, category = _item_label(line), line.category_name
        rank = self.categories.index(category) if category in self.categories else len(self.categories)
        self.labels[line.key] = label
        self.order[line.key] = (rank, line.kind != activity.Line.SERVICE, label)

    def row(self, label, key, url=None, note=''):
        """ One line of a table: ``key``'s figure in each column, and the change. """
        cells = {'line': label}
        for index, counts in enumerate(self.columns):
            cells['p%s' % index] = counts.get(key, self.zero)
        if self.compared is not None:
            cells['change'] = cells['p%s' % self.latest] - self.compared.get(key, self.zero)
        return Row(cells, url=url, note=note)

    def total(self):
        return self.row('All events', ('all',))

    @staticmethod
    def busy(rows):
        """ The rows with a figure in any column. """
        return [row for row in rows if any(value for key, value in row.cells.items() if key != 'line')]

    def sections(self):
        """ The report's tables: who it was for, services, their tiers and add-ons, and clients. """
        who = [self.row(label, ('group', kind)) for kind, label in activity.CLIENT_GROUPS.items()]
        busy = self.busy(who)
        who = [row for row in who if row in busy or row.cells['line'] != 'Not classified']

        names = self.categories + sorted({key[1] for counts in self.columns for key in counts
                                          if key[0] == 'category' and key[1] not in self.categories})
        services = [self.row(name, ('category', name)) for name in names]

        tiers = [self.row(self.labels[key], ('item',) + key)
                 for key in sorted(self.order, key=self.order.get)]
        tiers.append(self.row('Hired-in gear' + (' (items)' if self.counting else ', at cost'), ('rentals',),
                              note='' if self.counting else 'not part of service value'))
        return [
            Section('Who it was for', who, self.total(), empty="No events in these periods."),
            Section('Services', self.busy(services), self.total(), empty="No services booked."),
            Section('Service tiers and add-ons', self.busy(tiers),
                    empty="Nothing was booked in these periods."),
            Section('Clients', self._client_rows(), self.total(), empty="No events in these periods."),
        ]

    def _client_rows(self):
        """ The busiest clients across every column, and the rest of them on one line. """
        ranked = sorted(self.clients, key=lambda client: (
            -sum(counts.get(('client', client), 0) for counts in self.columns),
            _client_label(self.clients[client])))
        shown = self.busy(
            self.row(_client_label(self.clients[client]), ('client', client),
                     url=reverse('orgs:detail', args=[client]) if client is not None else None)
            for client in ranked[:TREND_CLIENTS])
        rest = [self.row('', ('client', client)) for client in ranked[TREND_CLIENTS:]]
        if rest:
            cells = {key: sum((row.cells[key] for row in rest), self.zero)
                     for key in rest[0].cells if key != 'line'}
            shown.append(Row(dict(cells, line='%s other clients' % len(rest))))
        return shown


def _trend_stats(latest, compared, shows, before):
    """ The headline figures for the latest column, beside the same stretch a year before. """
    def earlier(text):
        return '%s in %s' % (text, compared.label) if compared is not None else ''

    def value_of(items):
        return sum((item.value for item in items), ZERO)

    placed = [item for item in shows if item.client_type not in (ClientType.UNKNOWN, ClientType.INTERNAL)]
    external = [item for item in placed if item.client_type == ClientType.DEPARTMENT]
    return [
        Stat('Events, %s' % latest.label, len(shows), earlier(len(before)), kind=Column.NUMBER),
        Stat('Service value, %s' % latest.label, value_of(shows), earlier(_dollars(value_of(before)))),
        Stat('External wear percentage, %s' % latest.label,
             _share(value_of(external), value_of(placed)),
             'departments and external, over work that can be placed', kind=Column.PERCENT),
    ]


def activity_trends(fiscal_year, by='term', measure='events', today=None):
    """
    What LNL has been doing more or less of, term over term or year over year:
    who it worked for, which services, which service tiers and add-ons, which
    clients. ``measure`` is ``'events'`` to count (events, bookings, items)
    or ``'value'`` for the service value of each.
    """
    today = today or timezone.localdate()
    counting = measure != 'value'
    periods = _trend_periods(fiscal_year, by, today)
    started = activity.earliest_event_date()
    if started is not None:
        kept = [p for p in periods if p.last >= started]
        periods = kept or periods[-1:]
    latest = periods[-1] if periods else None
    compared = _comparison(latest, by) if latest is not None else None
    if compared is not None and (started is None or compared.last < started):
        compared = None
    # By term, the events of the two years on days no term is typed in for get a
    # column of their own, so none goes missing.
    span = None
    if by == 'term':
        span = Period(fiscal_year_bounds(fiscal_year - 1)[0],
                      min(fiscal_year_bounds(fiscal_year)[1], today))

    stretches = periods + [p for p in (compared, span) if p is not None]
    work = (activity.load_work(min(p.first for p in stretches), max(p.last for p in stretches),
                               today) if stretches else [])

    def during(stretch):
        return [item for item in work if stretch.first <= item.day <= stretch.last]

    untermed = ([item for item in during(span) if terms.term_for(item.day) is None]
                if span is not None else [])
    before = during(compared) if compared is not None else None
    trends = _Trends([during(p) for p in periods] + ([untermed] if untermed else []),
                     latest=len(periods) - 1, compared=before, counting=counting)

    kind = Column.NUMBER if counting else Column.MONEY
    columns = [Column('line', 'Line')]
    columns += [Column('p%s' % index, period.label, kind) for index, period in enumerate(periods)]
    if untermed:
        columns.append(Column('p%s' % len(periods), 'No term', kind,
                              title="Days no term is typed in for"))
    if compared is not None:
        columns.append(Column('change', 'Change from %s' % compared.label, kind, signed=True,
                              title="The latest column less the same stretch a year before"))

    counted = ("Each cell counts events; under Services, the events that used it; under "
               "service tiers and add-ons, how many were booked; for hired-in gear, how many "
               "items were hired." if counting else
               "Each cell is service value, except hired-in gear, which is what it cost.")
    notes = [counted, SERVICE_VALUE_NOTE, CLIENT_TYPE_NOTE, EVENTS_COUNTED_NOTE]
    if by == 'term':
        notes.append("Terms are WPI's own dates, typed in under Terms and meetings on the "
                     "Secretary tab. Each counts from its first day of classes until the next "
                     "begins, so a break goes with the term before it; A counts from the day "
                     "after E-Term 2 ends, so orientation is A, and C from January 1. Each term "
                     "is in the fiscal year its classes start in.")
        if untermed:
            notes.append("No term counts %s on days no term is typed in for."
                         % _plural(len(untermed), 'event', 'events'))
    if compared is not None:
        notes.append("The change compares %s with %s." % (latest.label, compared.label))
    return Report('activity', 'Event activity', TREND_GROUPINGS.get(by, ''),
                  '%s to %s' % (periods[0].label, periods[-1].label) if periods else '',
                  '%s-%s-%s' % (by, 'count' if counting else 'value', short_year(fiscal_year).lower()),
                  columns, trends.sections(),
                  _trend_stats(latest, compared, during(latest), before or []) if latest is not None else [],
                  notes)


# ---------------------------------------------------------------------------
# Clients, crew and charges, a column for each fiscal year
# ---------------------------------------------------------------------------

def _years(ask):
    return sorted(ask.years)


def _year_columns(ask, kind=Column.NUMBER):
    return [Column('y%d' % year, short_year(year) + (' to date' if year == ask.fiscal_year else ''), kind)
            for year in _years(ask)]


def _year_row(label, figures, ask, **about):
    nothing = 0 if isinstance(figures, Counter) else None  # a count of none, where any other figure isn't known
    return Row({'line': label, **{'y%d' % year: figures.get(year, nothing) for year in _years(ask)}}, **about)


def _report(slug, ask, columns, sections, **more):
    years = _years(ask)
    span = '%s to %s' % (short_year(years[0]), short_year(years[-1]))
    return Report(slug, REPORTS[slug].title, span, '', span.lower().replace(' ', '-'), columns, sections, **more)


def clients(ask, user):
    """Every client LNL worked for, with its events and their service value each year. Only events whose client the reader
    may see, and the rest on one line without a name."""
    first, last = fiscal_year_bounds(min(ask.years))[0], ask.today
    work = activity.load_work(first, last, ask.today, billed=False, costs=False)
    seen = None if user.has_perm('events.view_hidden_event') else set(visible_to(user, BaseEvent.objects.filter(
        pk__in=[item.event.pk for item in work])).values_list('pk', flat=True))
    counts, values, about = defaultdict(Counter), defaultdict(Counter), {}
    for item in work:
        shown = seen is None or item.event.pk in seen
        key = (item.client.pk if item.client is not None else None) if shown else 'hidden'
        counts[key][fiscal_year_for(item.day)] += 1
        values[key][fiscal_year_for(item.day)] += item.value
        about.setdefault(key, item)

    def row(key, figures):
        if key == 'hidden':
            return _year_row("Events you can't see", figures[key], ask)
        item = about[key]
        if item.client is None:
            return _year_row('No client on file', figures[key], ask)
        return _year_row(item.client.name, figures[key], ask, note=client_group(item),
                         url=reverse('orgs:detail', args=[item.client.pk]))

    def table(title, figures, kind):
        order = sorted(figures, key=lambda key: (key == 'hidden', -sum(figures[key].values()),
                                                 about[key].client.name if about[key].client else ''))
        total = Counter()
        for each in figures.values():
            total.update(each)
        return Section(title, [row(key, figures) for key in order], _year_row('All clients', total, ask),
                       columns=[Column('line', 'Client')] + _year_columns(ask, kind), empty='No events')
    sections = [table('Events', counts, Column.NUMBER), table('Service value', values, Column.MONEY)]
    return _report('clients', ask, sections[0].columns, sections, notes=[SERVICE_VALUE_NOTE, CLIENT_TYPE_NOTE, COUNTED_NOTE])


def crew(ask, user):
    """The crew's hours, people and reports each year, by department and by term. Nobody is named."""
    loaded = crew_tab.load(ask)
    hours, people, events, chiefless = Counter(), defaultdict(set), defaultdict(Counter), Counter()
    departments, by_term = defaultdict(Counter), defaultdict(lambda: [ZERO, set(), set()])
    find = terms.finder()
    for row in loaded.worked:
        year = fiscal_year_for(row.day)
        hours[year] += row.hours
        people[year].add(row.person)
        events[year][row.event] += row.hours
        departments[row.department][year] += row.hours
        term = find(row.day)
        if term is not None:
            by_term[term][0] += row.hours
            by_term[term][1].add(row.person)
            by_term[term][2].add(row.event)
    for each in loaded.checkins:
        people[fiscal_year_for(each.day)].add(each.person)
        if find(each.day) is not None:
            by_term[find(each.day)][1].add(each.person)
    for day, had_one in loaded.held:
        chiefless[fiscal_year_for(day)] += not had_one
    owed, missing = Counter(), Counter()
    for day, written in loaded.duties:
        owed[fiscal_year_for(day)] += 1
        missing[fiscal_year_for(day)] += not written

    def tenth(value):
        return Decimal(value).quantize(Decimal('0.1'))
    years = _years(ask)
    rows = [_year_row('Crew-hours', {year: tenth(hours[year]) for year in years}, ask),
            _year_row('People who worked', {year: len(people[year]) for year in years}, ask, note='Hours or a check-in'),
            _year_row('Events with hours', {year: len(events[year]) for year in years}, ask),
            _year_row('Median hours an event', {year: tenth(statistics.median(events[year].values()))
                                                for year in years if events[year]}, ask),
            _year_row('Events with no crew chief', {year: chiefless[year] for year in years}, ask),
            _year_row('Crew chief reports owed', {year: owed[year] for year in years}, ask),
            _year_row('Crew chief reports missing', {year: missing[year] for year in years}, ask)]
    term_columns = [Column('term', 'Term'), Column('hours', 'Crew-hours', Column.NUMBER),
                    Column('people', 'People', Column.NUMBER), Column('events', 'Events', Column.NUMBER)]
    in_years = [term for term in sorted(by_term, key=lambda term: term.first)
                if fiscal_year_for(term.classes_start) in ask.years]
    warnings = []
    if loaded.impossible:
        warnings.append(format_html(
            '{} left out, with far more hours than the event lasted. <a href="{}?years={}">To check</a> lists them.',
            _plural(loaded.impossible, 'row of hours is', 'rows of hours are'),
            reverse('analytics:report', args=['checks']), len(ask.years)))
    return _report('crew', ask, [Column('line', 'Crew')] + _year_columns(ask), [
        Section('Each year', rows),
        Section('Hours by department', [_year_row(name, {year: tenth(departments[name][year]) for year in years}, ask)
                                        for name in sorted(departments)],
                columns=[Column('line', 'Department')] + _year_columns(ask), empty='No hours'),
        Section('Each term', [Row({'term': term.code, 'hours': tenth(by_term[term][0]), 'people': len(by_term[term][1]),
                                   'events': len(by_term[term][2])}) for term in in_years],
                columns=term_columns, empty='No hours'),
    ], notes=crew_tab.NOTES, warnings=warnings)


def charges(ask, user):
    """What charges besides services came to each year: by what they were for, and gear hired in by its type."""
    found = gear.for_page(ask)
    kinds, types = defaultdict(Counter), defaultdict(Counter)
    for charge in found:
        if charge.kind is None:
            continue
        kinds[charge.kind][charge.year] += charge.amount
        if charge.kind.purpose == charge.kind.Purpose.HIRED:
            for equipment, amount in charge.parts:
                types[str(equipment or 'No type')][charge.year] += amount
    total = Counter()
    for figures in types.values():
        total.update(figures)
    unsure = sum(1 for charge in found if charge.unsure)
    warnings = []
    if unsure:
        words = '%s to be sorted by a person.' % _plural(unsure, 'charge needs', 'charges need')
        if user.has_perm('analytics.edit_analytics'):
            words = format_html('{} <a href="{}?years={}">Sort the charges</a>', words, reverse('analytics:charges'),
                                len(ask.years))
        warnings.append(words)
    return _report('charges', ask, [Column('line', 'Charge')] + _year_columns(ask, Column.MONEY), [
        Section('What it was for', [_year_row(kind.name, kinds[kind], ask)
                                    for kind in sorted(kinds, key=lambda kind: (kind.order, kind.name))], empty='No charges'),
        Section('Gear hired in', [_year_row(name, types[name], ask)
                                  for name in sorted(types, key=lambda name: (-sum(types[name].values()), name))],
                _year_row('All gear hired in', total, ask), empty='No gear hired in'),
    ], warnings=warnings, notes=["LNL's fee on gear hired in for an event is worked out with the event's price and isn't "
                                 "a charge of its own, so it is here only where somebody typed it as one.",
                                 "A multi-bill's own charges count once, in the year of its first event."])


# ---------------------------------------------------------------------------
# What to check
# ---------------------------------------------------------------------------

def checks(ask, user):
    """Records that are probably wrong and bend a figure, each with a link to where it is put right."""
    from finance.models import Billing
    first = fiscal_year_bounds(min(ask.years))[0]
    events = visible_to(user, BaseEvent.objects.all())

    def linked(pk, name, start, note='', address='events:detail'):
        return Row({'event': name, 'day': timezone.localtime(start).date()}, url=reverse(address, args=[pk]), note=note,
                   event_id=pk)
    about = [Column('event', 'Event'), Column('day', 'Date', Column.DATE)]
    late = events.filter(state__in=UNDECIDED, datetime_end__lt=timezone.now(), datetime_start__gte=first,
                         kind__counts_in_stats=True).order_by('datetime_start')
    impossible = Hours.objects.filter(event__in=events.filter(datetime_start__gte=first),
                                      event__kind__counts_for_activity=True, hours__gt=0).order_by('event__datetime_start')
    unplaced = [item for item in activity.load_work(first, ask.today, ask.today, billed=False, priced=False, costs=False)
                if item.client_type == ClientType.UNKNOWN]
    seen = set(events.filter(pk__in=[item.event.pk for item in unplaced]).values_list('pk', flat=True))
    sections = [
        Section('Over, and nobody confirmed them', [
            linked(pk, name, start) for pk, name, start in late.values_list('pk', 'event_name', 'datetime_start')],
            columns=about, empty='None'),
        Section('No client type', [linked(item.event.pk, item.event.event_name, item.event.datetime_start,
                                          item.client.name if item.client is not None else 'No client on file')
                                   for item in unplaced if item.event.pk in seen], columns=about, empty='None'),
        Section('Far more hours than the event lasted', [
            linked(pk, name, start, '%s hours on one row' % floatformat(hours, '-2g'), 'events:add-bulk-crew')
            for pk, name, start, end, hours in impossible.values_list(
                'event', 'event__event_name', 'event__datetime_start', 'event__datetime_end', 'hours')
            if crew_tab.is_impossible(hours, start, end)], columns=about, empty='None'),
    ]
    if user.has_perm('events.view_event_billing'):
        below = Billing.objects.filter(amount__lt=0, event__in=events.filter(datetime_start__gte=first)).order_by('pk')
        sections.append(Section('A bill below zero', [
            linked(pk, name, start) for pk, name, start in below.values_list(
                'event', 'event__event_name', 'event__datetime_start')], columns=about, empty='None'))
    return _report('checks', ask, about, sections)


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------

class Listed:
    """A report on the Reports tab: its title, what it answers, and what it covers. ``build`` takes the ``Ask`` and the
    reader, for one of the last few ``years``; the others are asked for in ``report_views``. ``books`` lets in whoever
    may read finance's reports, for the two that were among them."""

    def __init__(self, title, summary, covers, build=None, books=False):
        self.title, self.summary, self.covers, self.build, self.books = title, summary, covers, build, books


#: Every report, in the order the tab lists them.
REPORTS = OrderedDict((
    ('activity', Listed('Event activity', 'What LNL did more or less of: who for, which services and which clients.',
                        'Terms or years, up to a fiscal year', books=True)),
    ('work-split', Listed('Student organizations and departments',
                          "LNL's work for each side at full rates, billed or not: the external wear percentage.",
                          'Fiscal year or any dates', books=True)),
    ('clients', Listed('Clients', 'Every client, with its events and what they were worth each year.',
                       'The last 3, 5 or 10 fiscal years', clients)),
    ('charges', Listed('Charges', 'Hired-in gear by type, and every other charge by what it was for.',
                       'The last 3, 5 or 10 fiscal years', charges)),
    ('crew', Listed('Crew', 'Hours, people and crew chief reports each year and term.',
                    'The last 3, 5 or 10 fiscal years', crew)),
    ('checks', Listed('To check', 'Records that are probably wrong and bend a figure, with a link to each.',
                      'The last 3, 5 or 10 fiscal years', checks)),
))
#: The workbook is a file and not a page, so it is listed after the reports and has an address of its own.
WORKBOOK = Listed('Yearly workbook', 'Every event, charge, service and client as an Excel file, with summaries that follow what '
                  'you change in it.', 'The last 3, 5 or 10 fiscal years')
