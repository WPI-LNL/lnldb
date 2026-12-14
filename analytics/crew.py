"""
Crew: how much work the crew did and how it was shared, who stays, who comes up, crew chiefs and their reports,
check-in, and projection.

:func:`load` reads hours, check-ins, crew chief rows, reports, trainings and PIT levels for the years asked for in a
fixed number of queries, whatever the number of people. Each report function then works from what it loaded and returns
a finance ``Report``, as :mod:`analytics.metrics` does.

**Whose hours count**: hours on an event whose kind has ``counts_for_activity`` on, the box that says its hours count
toward member activation, called off or not. **Someone worked** in a stretch of time when they have hours, or checked
in, on such an event in it. **An impossible row** is an hours row with more hours than its event lasted plus
:data:`SETUP_AND_STRIKE`; it is left out of every figure here and listed on To check, because one typed wrong can
multiply a year's hours. Who owes a crew chief report is ``events.reports.duties``, the rule the Hall of Shame reads.

**The filters** (an event's kind, building, SGA funding or program) keep only rows about events that match
(``Options.keeps``). A person's first hours, first time as crew chief and the years they worked are about the person,
over every year on file, so who stays and the pipeline's firsts don't change with them.
"""
import datetime
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Count
from django.urls import reverse
from django.utils import timezone

from analytics.facts import HELD
from analytics.metrics import (_by_year, _dates, _milestone_words, _terms, _wanted, _year_columns, _year_row, chart,
                               notes)
from data.terms import term_for
from events.models import Category, CCReport, CrewAttendanceRecord, Hours, Position
from finance.calculators import _percent
from finance.models import ZERO, fiscal_year_bounds, fiscal_year_for, started_between
from finance.reports import Column, Report, Row, Section, Stat

#: Hours allowed beyond an event's length for setting up and striking, before a row is impossible: three days. A day or
#: two of building before a show is ordinary, so only what nobody could have worked is left out.
SETUP_AND_STRIKE = 72
#: How many people "the ten with the most hours" is.
TOP_PEOPLE = 10
#: People by hours in a year: ``(label, under this many hours)``.
HOUR_BANDS = (('Under 5 hours', 5), ('5 to 20 hours', 20), ('20 to 50 hours', 50), ('50 hours or more', None))


def _day(moment):
    return timezone.localtime(moment).date()


@dataclass
class Worked:
    """One hours row: who, on which event, how many, in which category, and the event's start and end."""
    event: int
    person: int
    hours: Decimal
    category: object
    start: datetime.datetime
    end: datetime.datetime
    name: str = ''

    @property
    def day(self):
        return _day(self.start)

    @property
    def fiscal_year(self):
        return fiscal_year_for(self.day)

    @property
    def impossible(self):
        """More hours than the event lasted plus setup and strike. An event with no end after its start can't say."""
        if self.end <= self.start:
            return False
        lasted = Decimal((self.end - self.start).total_seconds()) / 3600
        return self.hours > lasted + SETUP_AND_STRIKE


@dataclass
class Crew:
    """Everything the Crew page reads for some fiscal years, loaded once."""
    worked: list = field(default_factory=list)       # Worked rows in the years, impossible ones left out
    impossible: list = field(default_factory=list)   # Worked rows left out
    checkins: list = field(default_factory=list)     # (event, person, day) in the years
    years_worked: dict = field(default_factory=dict)  # {person: {fiscal year}}, every year on file
    first_hours: dict = field(default_factory=dict)  # {person: day of their first hours}, every year on file
    first_chief: dict = field(default_factory=dict)  # {person: day they were first a crew chief}
    chiefs: list = field(default_factory=list)       # (event, person, day) of crew chiefs in the years
    duties: list = field(default_factory=list)       # events.reports.Duty rows for events in the years
    reports: dict = field(default_factory=dict)      # {(event, person): when the report was written}
    trainings: list = field(default_factory=list)    # (day, training type, people trained)
    pits: list = field(default_factory=list)         # (day, PIT level)
    # Only for the People view (load(people=True)):
    names: dict = field(default_factory=dict)        # {person: (name, username)}
    meetings: dict = field(default_factory=dict)     # {person: meetings attended in the years}
    trained: dict = field(default_factory=dict)      # {person: trainings received in the years}


def load(options, people=False):
    """A :class:`Crew` for the years in ``options``; with ``people``, also each person's name, meetings and
    trainings, for the People view."""
    from events.reports import duties
    from members.models import Training
    from projection.models import PitInstance
    first, last = fiscal_year_bounds(options.first_fy)[0], fiscal_year_bounds(options.last_fy)[1]
    in_years = started_between(first, last, field='event__datetime_start')
    categories = {category.pk: category for category in Category.objects.all()}
    crew = Crew()
    counting = Hours.objects.filter(event__kind__counts_for_activity=True, hours__gt=0)
    for event, person, hours, own, service, start, end, name in counting.filter(in_years).values_list(
            'event', 'user', 'hours', 'category', 'service__category', 'event__datetime_start', 'event__datetime_end',
            'event__event_name'):
        if not options.keeps(event):
            continue
        row = Worked(event, person, hours, categories.get(own or service), start, end, name)
        (crew.impossible if row.impossible else crew.worked).append(row)
    for person, start in counting.values_list('user', 'event__datetime_start'):
        day = _day(start)
        crew.years_worked.setdefault(person, set()).add(fiscal_year_for(day))
        if person not in crew.first_hours or day < crew.first_hours[person]:
            crew.first_hours[person] = day
    crew.checkins = [(event, person, _day(start)) for event, person, start in CrewAttendanceRecord.objects.filter(
        in_years, event__kind__counts_for_activity=True).values_list('event', 'user', 'event__datetime_start')
        if options.keeps(event)]
    for event, person, start in Position.objects.filter(
            tier=Position.CHIEF, person__isnull=False, event__isnull=False).values_list(
            'event', 'person', 'event__datetime_start'):
        day = _day(start)
        if person not in crew.first_chief or day < crew.first_chief[person]:
            crew.first_chief[person] = day
        if first <= day <= last and options.keeps(event):
            crew.chiefs.append((event, person, day))
    # duties() filters crew chief rows, so the limits on the event's start go through the event.
    which = {'event__' + key: value for key, value in started_between(first, last).children}
    crew.duties = [duty for duty in duties(**which) if duty.event is not None and options.keeps(duty.event.pk)]
    crew.reports = {(event, person): written for event, person, written in CCReport.objects.filter(
        in_years, draft=False).values_list('event', 'crew_chief', 'created_on') if options.keeps(event)}
    crew.trainings = list(Training.objects.filter(date__gte=first, date__lte=last).values_list(
        'date', 'training_type__name').annotate(people=Count('trainees')))
    crew.pits = list(PitInstance.objects.filter(created_on__gte=first, created_on__lte=last, valid=True)
                     .values_list('created_on', 'pit_level__name_long').order_by('pit_level__ordering'))
    if people:
        _load_people(crew, first, last)
    return crew


def _load_people(crew, first, last):
    """Names, meetings attended and trainings received, for everyone who worked in the years. Three queries."""
    from django.contrib.auth import get_user_model
    from meetings.models import Meeting
    from members.models import Trainee
    who = {row.person for row in crew.worked} | {person for event, person, day in crew.checkins}
    crew.names = {pk: (' '.join(part for part in (given, family) if part) or username, username)
                  for pk, given, family, username in get_user_model().objects.filter(pk__in=who).values_list(
                      'pk', 'first_name', 'last_name', 'username')}
    crew.meetings = dict(Meeting.attendance.through.objects.filter(
        started_between(first, last, field='meeting__datetime'), user__in=who).values_list('user').annotate(
        count=Count('meeting')).values_list('user', 'count'))
    crew.trained = dict(Trainee.objects.filter(training__date__gte=first, training__date__lte=last, person__in=who)
                        .values_list('person').annotate(count=Count('pk')).values_list('person', 'count'))


# ---------------------------------------------------------------------------
# Crew-hours and people, term by term
# ---------------------------------------------------------------------------

def _people(crew, test):
    """Everyone who worked where ``test(day)`` holds: hours or a check-in."""
    return ({row.person for row in crew.worked if test(row.day)}
            | {person for event, person, day in crew.checkins if test(day)})


def _median(values):
    """The middle value, to a tenth, or ``None`` for nothing."""
    return _tidy(statistics.median(values)) if values else None


def _tidy(value):
    """A figure to a tenth, written without ``.0`` when it is whole."""
    value = Decimal(str(value)).quantize(Decimal('0.1'))
    return int(value) if value == value.to_integral_value() else value


def _hours(rows):
    """The hours on some rows, to a tenth."""
    return sum((row.hours for row in rows), ZERO).quantize(Decimal('0.1'))


def _event_hours(rows):
    totals = defaultdict(lambda: ZERO)
    for row in rows:
        totals[row.event] += row.hours
    return totals


def crew_hours(crew, facts, options):
    """Crew-hours, people who worked and the median hours an event took, for every term in the years."""
    columns = [Column('term', 'Term'), Column('hours', 'Crew-hours', Column.NUMBER),
               Column('people', 'People who worked', Column.NUMBER),
               Column('events', 'Events with hours', Column.NUMBER),
               Column('median', 'Median hours an event', Column.NUMBER)]
    by_term = _by_year(crew.worked, key=lambda row: term_for(row.day).code)
    rows = []
    for term, cut in _terms(options):
        mine = by_term.get(term.code, [])
        if term.first > options.today and not mine:
            continue
        per_event = _event_hours(mine)
        rows.append(Row({'term': term.code, 'hours': _hours(mine),
                         'people': len(_people(crew, lambda day, t=term: t.first <= day <= t.last)),
                         'events': len(per_event), 'median': _median(list(per_event.values()))},
                        note='Part of the term' if cut else 'Still running' if term.last >= options.today
                        and term.first <= options.today else ''))
    return Report('crew-hours', 'Crew-hours', options.period, _dates(options), options.file_part, columns,
                  [Section('Crew-hours by term', rows, chart='crew-hours', empty="No hours in these years.")])


# ---------------------------------------------------------------------------
# How the work is shared
# ---------------------------------------------------------------------------

def sharing(crew, facts, options):
    by_year = _by_year(crew.worked)
    columns = [Column('line', 'People')] + _year_columns(options, Column.NUMBER)
    per_person = {year: defaultdict(lambda: ZERO) for year in options.years}
    for row in crew.worked:
        if row.fiscal_year in per_person:
            per_person[row.fiscal_year][row.person] += row.hours
    rows = [_year_row('People who worked', {year: len(_people(crew, lambda day, y=year: fiscal_year_for(day) == y))
                                            for year in options.years}, options,
                      note='Hours or a check-in'),
            _year_row('People with hours', {year: len(per_person[year]) for year in options.years}, options)]
    lower = 0
    for label, under in HOUR_BANDS:
        rows.append(_year_row(label, {year: sum(1 for hours in per_person[year].values()
                                                if hours >= lower and (under is None or hours < under))
                                      for year in options.years}, options))
        lower = under or lower
    share_columns = [Column('line', 'Share')] + _year_columns(options, Column.PERCENT, change=False)
    top = Row({'line': 'Share of hours by the %s with the most' % TOP_PEOPLE, **{
        'y%s' % year: _percent(sum(sorted(per_person[year].values(), reverse=True)[:TOP_PEOPLE], ZERO),
                               sum(per_person[year].values(), ZERO)) if per_person[year] else None
        for year in options.years}})
    hours = _year_row('Crew-hours', {year: _hours(by_year.get(year, [])) for year in options.years}, options)
    return Report('sharing', 'How the work is shared', options.period, _dates(options), options.file_part, columns, [
        Section('How the work is shared', [hours] + rows),
        Section('How much rests on a few', [top], columns=share_columns,
                note='A high share means a few people carry the work.'),
    ])


# ---------------------------------------------------------------------------
# Who stays
# ---------------------------------------------------------------------------

def retention(crew, facts, options):
    """For each year's newcomers, the share who worked again in each year after."""
    years = options.years
    cohorts = defaultdict(set)
    for person, first in crew.first_hours.items():
        cohorts[fiscal_year_for(first)].add(person)
    columns = ([Column('line', 'First year'), Column('people', 'Newcomers', Column.NUMBER, shaded=False)]
               + [Column('a%s' % after, 'A year later' if after == 1 else '%s years later' % after, Column.PERCENT)
                  for after in range(1, len(years))])
    rows = []
    for year in years:
        people = cohorts.get(year, set())
        cells = {'line': options.label(year), 'people': len(people)}
        for after in range(1, len(years)):
            later = year + after
            if later in years and people and (options.complete(later) or later == years[-1]):
                cells['a%s' % after] = _percent(sum(1 for person in people if later in crew.years_worked[person]),
                                                len(people))
        rows.append(Row(cells))
    return Report('retention', 'Who stays', options.period, _dates(options), options.file_part, columns,
                  [Section('Who stays: newcomers still working in later years', rows, heat=True,
                           empty="No hours in these years.",
                           note='A newcomer is someone whose first hours on file are in that year. Pick earlier years '
                                'to follow more of them.')],
                  notes=["A year still running counts only who has worked in it so far."])


# ---------------------------------------------------------------------------
# The pipeline
# ---------------------------------------------------------------------------

def pipeline(crew, facts, options):
    columns = [Column('line', 'Line')] + _year_columns(options, Column.NUMBER)
    first_crew = {year: sum(1 for day in crew.first_hours.values() if fiscal_year_for(day) == year)
                  for year in options.years}
    first_chief = {year: sum(1 for day in crew.first_chief.values() if fiscal_year_for(day) == year)
                   for year in options.years}
    waits = defaultdict(list)
    for person, day in crew.first_chief.items():
        started = crew.first_hours.get(person)
        if started is not None and started <= day:
            waits[fiscal_year_for(day)].append((day - started).days)
    rows = [_year_row('Working for the first time', first_crew, options, note='First hours on file'),
            _year_row('Crew chief for the first time', first_chief, options),
            _year_row('Median days from first hours to first time as crew chief',
                      {year: _median(waits.get(year, [])) for year in options.years}, options, change=False)]
    by_type = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for day, kind, people in crew.trainings:
        mine = by_type[kind][fiscal_year_for(day)]
        mine[0] += 1
        mine[1] += people
    training_columns = [Column('line', 'Training')] + [
        Column('y%s' % year, '%s trained' % options.label(year), Column.NUMBER) for year in options.years]
    training_rows = [Row({'line': kind, **{'y%s' % year: by_type[kind][year][1] for year in options.years}},
                         note=_sessions(sum(by_type[kind][year][0] for year in options.years)))
                     for kind in sorted(by_type)]
    return Report('pipeline', 'The pipeline', options.period, _dates(options), options.file_part, columns, [
        Section('Who is coming up', rows),
        Section('People trained, by training', training_rows, columns=training_columns,
                empty="No trainings recorded in these years."),
    ])


# ---------------------------------------------------------------------------
# Crew chiefs and their reports
# ---------------------------------------------------------------------------

def _sessions(count):
    return '1 session' if count == 1 else '%s sessions' % count


def events_without_chief(crew, facts, options, with_chief=None):
    """Held events that count and need crew, with no crew chief: the facts, so pages can name them. ``with_chief`` is
    the events that have one (:func:`chief_events`) when there is no :class:`Crew` loaded."""
    if with_chief is None:
        with_chief = {event for event, person, day in crew.chiefs}
    return [fact for fact in _wanted(facts, options)
            if fact.stage == HELD and fact.event.kind.needs_crew and fact.pk not in with_chief]


def chiefs(crew, facts, options):
    columns = [Column('line', 'Line')] + _year_columns(options, Column.NUMBER)
    by_year = defaultdict(list)
    for event, person, day in crew.chiefs:
        by_year[fiscal_year_for(day)].append((event, person))
    per_chief = {year: defaultdict(set) for year in options.years}
    for year, pairs in by_year.items():
        if year in per_chief:
            for event, person in pairs:
                per_chief[year][person].add(event)
    missing = _by_year(events_without_chief(crew, facts, options))
    rows = [_year_row('Crew chiefs', {year: len(per_chief[year]) for year in options.years}, options,
                      note='People who were crew chief at least once'),
            _year_row('Events with a crew chief', {year: len({event for event, person in by_year.get(year, [])})
                                                   for year in options.years}, options),
            _year_row('Median events a crew chief', {year: _median([len(events) for events in
                                                                    per_chief[year].values()])
                                                     for year in options.years}, options, change=False),
            _year_row('Held with no crew chief', {year: len(missing.get(year, [])) for year in options.years},
                      options, note="Events that need crew, held, with nobody as crew chief")]
    duties = defaultdict(list)
    for duty in crew.duties:
        duties[fiscal_year_for(_day(duty.event.datetime_start))].append(duty)
    days = defaultdict(list)
    for duty in crew.duties:
        written = crew.reports.get((duty.event.pk, duty.person.pk))
        if written is not None:
            days[fiscal_year_for(_day(duty.event.datetime_start))].append(
                max(0, (written - duty.event.datetime_end).days))
    report_rows = [
        _year_row('Reports owed', {year: len(duties.get(year, [])) for year in options.years}, options,
                  note="Each crew chief on an event that is over and asks for one"),
        _year_row('Written', {year: sum(1 for duty in duties.get(year, []) if duty.written)
                              for year in options.years}, options),
        _year_row('Still missing', {year: sum(1 for duty in duties.get(year, []) if not duty.written)
                                    for year in options.years}, options),
        _year_row('Median days to write one', {year: _median(days.get(year, [])) for year in options.years},
                  options, change=False, note='From the end of the event to when the report was first saved'),
    ]
    share_columns = [Column('line', 'Share')] + _year_columns(options, Column.PERCENT, change=False)
    share = Row({'line': 'Reports written', **{
        'y%s' % year: _percent(sum(1 for duty in duties[year] if duty.written), len(duties[year]))
        if duties.get(year) else None for year in options.years}})
    return Report('chiefs', 'Crew chiefs', options.period, _dates(options), options.file_part, columns, [
        Section('Crew chiefs', rows),
        Section('Crew chief reports', report_rows, chart='reports'),
        Section('Reports written', [share], columns=share_columns),
    ], notes=["Who owes a report is the rule the Hall of Shame reads: every crew chief on an event that is over, of a "
              "kind that asks for one. A report written for a whole group counts on the Hall of Shame, not here."])


# ---------------------------------------------------------------------------
# Check-in, and projection
# ---------------------------------------------------------------------------

def checkin(crew, facts, options):
    """The share of crew-hours that came with a check-in, from the first year anyone checked in."""
    checked = {(event, person) for event, person, day in crew.checkins}
    started = min((day for event, person, day in crew.checkins), default=None)
    by_year = _by_year(crew.worked)
    columns = [Column('line', 'Line')] + _year_columns(options, Column.NUMBER, change=False)
    hours, backed = {}, {}
    for year in options.years:
        mine = by_year.get(year, [])
        hours[year] = _hours(mine)
        backed[year] = (_hours([row for row in mine if (row.event, row.person) in checked])
                        if started is not None and fiscal_year_for(started) <= year else None)
    share_columns = [Column('line', 'Share')] + _year_columns(options, Column.PERCENT, change=False)
    share = Row({'line': 'Crew-hours with a check-in', **{
        'y%s' % year: _percent(backed[year], hours[year]) if backed[year] is not None and hours[year] else None
        for year in options.years}})
    return Report('checkin', 'Check-in', options.period, _dates(options), options.file_part, columns, [
        Section('Hours and check-in', [_year_row('Crew-hours', hours, options, change=False),
                                       _year_row('With a check-in', backed, options, change=False,
                                                 note='The person checked in to that event')]),
        Section('Hours with a check-in', [share], columns=share_columns,
                note="Hours typed in for someone who never checked in still count; this says how many were."),
    ])


def projection(crew, facts, options):
    by_year = _by_year([row for row in crew.worked if row.category is not None and row.category.is_projection])
    columns = [Column('line', 'Line')] + _year_columns(options, Column.NUMBER)
    rows = [_year_row('Projection crew-hours', {year: _hours(by_year.get(year, [])) for year in options.years},
                      options),
            _year_row('Projectionists who worked', {year: len({row.person for row in by_year.get(year, [])})
                                                    for year in options.years}, options)]
    levels = []
    for day, level in crew.pits:
        if level not in levels:
            levels.append(level)
    pit_rows = [_year_row(level, {year: sum(1 for day, name in crew.pits if name == level
                                            and fiscal_year_for(day) == year) for year in options.years}, options)
                for level in levels]
    return Report('projection', 'Projection', options.period, _dates(options), options.file_part, columns, [
        Section('Projection', rows),
        Section('PIT levels passed', pit_rows, empty="No PIT levels passed in these years."),
    ], notes=["Projection hours are hours in a category marked as projection."])


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------

def people(crew, facts, options):
    """One row per person who worked in the years: their hours, events, times as crew chief, reports, meetings and
    trainings, their first year and last day of work, and the last year against the one before. Needs
    ``load(people=True)``."""
    last, before = options.years[-1], (options.years[-2] if len(options.years) > 1 else None)
    hours, events, days = defaultdict(lambda: ZERO), defaultdict(set), defaultdict(set)
    by_year = defaultdict(lambda: defaultdict(lambda: ZERO))
    for row in crew.worked:
        hours[row.person] += row.hours
        events[row.person].add(row.event)
        days[row.person].add(row.day)
        by_year[row.person][row.fiscal_year] += row.hours
    for event, person, day in crew.checkins:
        events[person].add(event)
        days[person].add(day)
    chief = defaultdict(int)
    for event, person, day in crew.chiefs:
        chief[person] += 1
    written = defaultdict(int)
    for event, person in crew.reports:
        written[person] += 1
    columns = [Column('person', 'Person'), Column('hours', 'Hours', Column.NUMBER),
               Column('events', 'Events', Column.NUMBER), Column('chief', 'Crew chief', Column.NUMBER),
               Column('reports', 'Reports', Column.NUMBER), Column('meetings', 'Meetings', Column.NUMBER),
               Column('trained', 'Trainings', Column.NUMBER), Column('first', 'First year'),
               Column('last_day', 'Last worked', Column.DATE),
               Column('last', 'Hours, %s' % options.label(last), Column.NUMBER)]
    if before is not None:
        columns.append(Column('before', 'Hours, %s' % options.label(before), Column.NUMBER))
    rows = []
    for person in sorted(days, key=lambda pk: (-hours[pk], crew.names.get(pk, ('', ''))[0])):
        name, username = crew.names.get(person, ('', ''))
        first = crew.first_hours.get(person)
        cells = {'person': name or username, 'hours': hours[person].quantize(Decimal('0.1')),
                 'events': len(events[person]), 'chief': chief[person], 'reports': written[person],
                 'meetings': crew.meetings.get(person, 0), 'trained': crew.trained.get(person, 0),
                 'first': options.label(fiscal_year_for(first)) if first else None,
                 'last_day': max(days[person]), 'last': by_year[person][last].quantize(Decimal('0.1'))}
        if before is not None:
            cells['before'] = by_year[person][before].quantize(Decimal('0.1'))
        rows.append(Row(cells, url=reverse('accounts:detail', args=[person])))
    return Report('people', 'People', options.period, _dates(options), options.file_part, columns,
                  [Section('Everyone who worked', rows, find=True, empty="Nobody worked in these years.",
                           note='Most hours first. Hours and events are in every year asked for; a check-in with '
                                'no hours still counts as an event worked.')],
                  notes=["Meetings are every meeting attended in the years; trainings are the trainings a person "
                         "received in them. Reports are crew chief reports handed in for events in the years."])


def headline(options):
    """Crew-hours and people who worked in the last year asked for, with the same stretch of the year before while it
    runs, for Trends' tiles: ``[Stat]``. Two queries."""
    year = options.years[-1]
    first = fiscal_year_bounds(year - 1)[0]
    last = fiscal_year_bounds(year)[1]
    span = started_between(first, last, field='event__datetime_start')
    rows = [Worked(event, person, hours, None, start, end) for event, person, hours, start, end in Hours.objects.filter(
        span, event__kind__counts_for_activity=True, hours__gt=0).values_list(
        'event', 'user', 'hours', 'event__datetime_start', 'event__datetime_end')]
    rows = [row for row in rows if not row.impossible and options.keeps(row.event)]
    checkins = [(person, _day(start)) for event, person, start in CrewAttendanceRecord.objects.filter(
        span, event__kind__counts_for_activity=True).values_list('event', 'user', 'event__datetime_start')
        if options.keeps(event)]

    def by_day(fiscal_year, cutoff=None):
        def wanted(day):
            return fiscal_year_for(day) == fiscal_year and (
                cutoff is None or (day - fiscal_year_bounds(fiscal_year)[0]).days <= cutoff)
        mine = [row for row in rows if wanted(row.day)]
        who = {row.person for row in mine} | {person for person, day in checkins if wanted(day)}
        return _hours(mine), len(who)

    hours, who = by_day(year)
    label = options.label(year)
    sub_hours = sub_people = ''
    if not options.complete(year):
        now_hours, now_who = by_day(year, options.cutoff)
        then_hours, then_who = by_day(year - 1, options.cutoff)
        sub_hours = 'By day %s: %s, against %s in FY%02d' % (options.cutoff, _tidy(now_hours), _tidy(then_hours),
                                                             (year - 1) % 100)
        sub_people = 'By day %s: %s, against %s in FY%02d' % (options.cutoff, now_who, then_who, (year - 1) % 100)
    return [Stat('Crew-hours, %s' % label, _tidy(hours), kind=Column.NUMBER, sub=sub_hours),
            Stat('People who worked, %s' % label, who, kind=Column.NUMBER, sub=sub_people)]


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------

PARTS = (crew_hours, sharing, retention, pipeline, chiefs, checkin, projection)
#: The Crew charts whose columns are years or terms, which draw the milestones.
MARKED_CHARTS = ('crew-hours', 'reports')


def crew_page(facts, lines, options, crew=None):
    """The Crew page as one report, so the page and its CSV hold the same tables."""
    crew = crew or load(options)
    parts = [build(crew, facts, options) for build in PARTS]
    marked = _milestone_words(options)
    sections, seen = [], []
    for report in parts:
        for section in report.sections:
            if marked and section.chart in MARKED_CHARTS:
                section.note = ' '.join(part for part in (section.note, marked) if part)
            sections.append(section)
        for note in report.notes:
            if note not in seen:
                seen.append(note)
    year = options.years[-1]
    label = options.label(year)
    mine = [row for row in crew.worked if row.fiscal_year == year]
    duties = [duty for duty in crew.duties if fiscal_year_for(_day(duty.event.datetime_start)) == year]
    stats = [
        Stat('Crew-hours, %s' % label, _hours(mine), kind=Column.NUMBER),
        Stat('People who worked, %s' % label, len(_people(crew, lambda day: fiscal_year_for(day) == year)),
             kind=Column.NUMBER, sub='Hours or a check-in'),
        Stat('Reports written, %s' % label,
             _percent(sum(1 for duty in duties if duty.written), len(duties)) if duties else None,
             kind=Column.PERCENT, sub='%s still missing' % sum(1 for duty in duties if not duty.written)),
    ]
    warnings = []
    if crew.impossible:
        warnings.append('%s left out: more hours than the event lasted, plus %s hours for setup and strike. To '
                        'check lists %s.' % ('1 hours row is' if len(crew.impossible) == 1 else '%s hours rows are'
                                 % len(crew.impossible), SETUP_AND_STRIKE,
                                 'it' if len(crew.impossible) == 1 else 'them'))
    return Report('crew', 'Crew', options.period, _dates(options), options.file_part, parts[0].columns, sections,
                  stats, notes=seen + [
                      "Hours count on an event whose kind counts toward member activation, called off or not. "
                      "Someone worked when they have hours or checked in.", notes(options)[0]],
                  warnings=warnings)


def chart_data(crew, facts, options):
    """What the Crew charts draw, by the name of the section each sits in."""
    term_rows = crew_hours(crew, facts, options).sections[0].rows
    shown = {term.code: term for term, cut in _terms(options)}
    spans = [(shown[row.cells['term']].first, shown[row.cells['term']].last) for row in term_rows]
    years = options.years
    report_rows = chiefs(crew, facts, options).sections[1].rows
    written = [row.cells for row in report_rows if row.cells['line'] in ('Written', 'Still missing')]
    return {
        'crew-hours': chart('bar', [row.cells['term'] for row in term_rows], [
            {'label': 'Crew-hours', 'data': [float(row.cells['hours']) for row in term_rows]},
            {'label': 'People who worked', 'data': [row.cells['people'] for row in term_rows], 'type': 'line',
             'axis': 'right'},
        ], spans=spans, options=options),
        'reports': chart('bar', [options.label(year) for year in years], [
            {'label': cells['line'], 'data': [cells.get('y%s' % year) or 0 for year in years]} for cells in written
        ], stacked=True, spans=[fiscal_year_bounds(year) for year in years], options=options),
    }


def hours_url(event_pk):
    """Where an event's hours are corrected."""
    return reverse('events:add-bulk-crew', args=[event_pk])


def impossible_hours(options):
    """``[(row, the person's name)]`` for the impossible hours rows in the years, for To check. One query."""
    first, last = fiscal_year_bounds(options.first_fy)[0], fiscal_year_bounds(options.last_fy)[1]
    found = []
    for event, person, hours, start, end, name, given, family in Hours.objects.filter(
            started_between(first, last, field='event__datetime_start'), event__kind__counts_for_activity=True,
            hours__gt=0).values_list('event', 'user', 'hours', 'event__datetime_start', 'event__datetime_end',
                                     'event__event_name', 'user__first_name', 'user__last_name'):
        row = Worked(event, person, hours, None, start, end, name)
        if row.impossible and options.keeps(event):
            found.append((row, ' '.join(part for part in (given, family) if part)))
    return found


def chief_events(options):
    """The pks of events in the years with a crew chief. One query."""
    first, last = fiscal_year_bounds(options.first_fy)[0], fiscal_year_bounds(options.last_fy)[1]
    return set(Position.objects.filter(started_between(first, last, field='event__datetime_start'),
                                       tier=Position.CHIEF, person__isnull=False).values_list('event', flat=True))
