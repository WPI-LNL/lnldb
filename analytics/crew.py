"""The Crew tab: how much work the crew did, how it was shared, who stays, and crew chiefs and their reports.

It reads hours, check-ins, crew chiefs and reports, in the same number of queries however many people there are, and names
nobody. **Hours count** on an event whose kind counts toward activation (``counts_for_activity``), called off or not.
**Someone worked** when they have hours or checked in. **An impossible row** is one with more hours than its event lasted
plus ``SETUP_AND_STRIKE``: it is in no figure here, because one typed wrong can bend a whole year. **What the hours
are worth** is each row's hours at the hourly value in effect on its day (``HourValue``, typed in the admin).
**Projectionist training** is the PIT levels passed (``projection.models.PitInstance``) that still stand.
**Members** is how many people each membership group had when last counted (``MemberCount``), and **Trainings** the people
recorded in training sessions (``members.models.Trainee``). The menus at the top narrow neither, since neither is an
event's.
"""
import bisect
import datetime
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal

from django.db.models import Exists, Min, OuterRef, Q
from django.utils import timezone
from django.utils.functional import cached_property

from events.models import BaseEvent, Category, CrewAttendanceRecord, Hours, Position
from events.reports import duties
from events.states import WENT_AHEAD
from finance.models import ZERO, fiscal_year_bounds, fiscal_year_for, money, started_between
from finance.reports import percent, plural, short_year
from helpers.challenges import Role
from members.models import Trainee, Training
from projection.models import PitInstance

from .charts import (BARS, COLORS, COUNT, GRAY, HEAT, LINES, MONEY, MOST, NO_TERM, PER, SHADES, STACKED, Answer, Chart, Choice,
                     Series, columns, day_of, drop_empty_no_term, during, is_narrowed, narrowing, picked, tile, whole_hours,
                     with_other,
                     year_labels, year_spans)
from .models import HourValue, MemberCount

TITLE = 'Crew'
#: Hours allowed beyond an event's length for setting up and striking: three days. Twelve hours left out ordinary build
#: days, so only what nobody could have worked is impossible.
SETUP_AND_STRIKE = 72
#: People by their hours in a year: ``(words, under this many)``.
BANDS = (('Under 5 hours', 5), ('5 to 20', 20), ('20 to 50', 50), ('50 or more', None))
#: How many people "the ones with the most hours" is.
TOP_PEOPLE = 10
#: Who stays covers at least this many years, whatever is asked for: two or three say nothing about it.
FOLLOWED = 6
COUNTED = Choice('crew', 'Count', (('hours', 'Crew-hours'), ('people', 'People who worked'),
                                   ('worth', 'What the hours are worth')))
GENERAL, OTHER = 'General', 'Other'
#: The membership groups the Members chart draws, by role. The counts of the others are kept too.
MEMBERS = (Role.ACTIVE, Role.ASSOCIATE, Role.ALUMNI)
#: Members' own Per. Crew-hours by term has one too, and with one name in the address either menu changed both charts.
MEMBERS_PER = Choice('members-per', 'Per', PER.options)
TRAINED = Choice('trained', 'Count', (('people', 'People trained'), ('sessions', 'Sessions held'), ('revoked', 'Revoked')))
#: How the figures here and in the Crew hours and reports report are worked out.
COUNTING_NOTES = (
    "Hours count on an event whose kind counts toward activation, even one that was called off after people had worked. "
    "Someone worked when they have hours or checked in.",
    "A row of more than %d hours beyond its event's length is taken for a typing mistake and left out." % SETUP_AND_STRIKE,
    "Who owes a report is every crew chief on an event that is over and of a kind that asks for one, as on the Hall of "
    "Shame. Nobody is named here. The Secretary's pages say who is active.",
)
#: What the foot of the tab says.
NOTES = (
    *COUNTING_NOTES,
    "Someone is new in the fiscal year of their first hours on file, whatever the menus at the top leave out.",
    "What the hours are worth is the crew's hours at what an hour of a volunteer's work is valued at, a figure typed in "
    "the admin under Volunteer hour values. Nobody is paid it.",
)


@dataclass
class Worked:
    """One hours row: who, on which event and day, how many, and in which department."""
    event: int
    person: int
    day: datetime.date
    hours: Decimal
    department: str


@dataclass
class CheckedIn:
    """Someone who checked in to an event, and its day."""
    person: int
    day: datetime.date


@dataclass
class Counted:
    """How many people a membership group had on a day."""
    day: datetime.date
    role: str
    people: int


class Crew:
    """Everything the tab reads, of the years asked for and the last two, narrowed as the page is. Who has worked and been
    crew chief before is read from every year and every event.

    Each part is read from the database when a chart first asks for it, and once. The page asks for them all, and one
    chart's file only for what that chart reads."""

    def __init__(self, ask):
        self.ask = ask
        self.first = fiscal_year_bounds(min(ask.years[0], ask.fiscal_year - 1))[0]
        self.in_years = started_between(self.first, ask.today, field='event__datetime_start')

    @cached_property
    def narrowed(self):
        """What narrows the page, as filters on events."""
        return narrowing(self.ask, self.first)

    @cached_property
    def here(self):
        """The same for rows that point at an event."""
        return {'event__in': BaseEvent.objects.filter(*self.narrowed).order_by().values('pk')} if self.narrowed else {}

    @cached_property
    def _hours(self):
        return _load_hours(self.in_years, self.here)

    @property
    def worked(self):
        """A ``Worked`` for each row of hours."""
        return self._hours[0]

    @property
    def impossible(self):
        """How many rows were left out as more than anybody could have worked."""
        return self._hours[1]

    @property
    def years(self):
        """``{person: the fiscal years they have hours in}``, every year on file."""
        return self._hours[2]

    @cached_property
    def checkins(self):
        """A ``CheckedIn`` for each check-in."""
        return [CheckedIn(person, day_of(start)) for person, start in CrewAttendanceRecord.objects.filter(
            self.in_years, event__kind__counts_for_activity=True, **self.here).order_by().values_list(
                'user', 'event__datetime_start')]

    @cached_property
    def first_chief(self):
        """``{person: the day they were first crew chief}``, every year on file."""
        return _first_chief()

    @cached_property
    def duties(self):
        """``(the day it was over, whether the report is written)`` for each report a crew chief owed."""
        return [(day_of(duty.ended), duty.written) for duty in duties(**dict(self.in_years.children), **self.here)]

    @cached_property
    def held(self):
        """``(its day, whether it had a crew chief, whether anybody's hours are in)`` for each event that needed crew."""
        return _needed_crew(self.first, self.ask.today, self.narrowed)

    @cached_property
    def rates(self):
        """``(the day an hourly value starts, the value)``, in order."""
        return list(HourValue.objects.values_list('day', 'hourly'))

    @cached_property
    def trained(self):
        """``(the day a PIT level was passed, the level's name, its place)``."""
        return list(PitInstance.objects.filter(valid=True, created_on__range=(self.first, self.ask.today)).order_by()
                    .values_list('created_on', 'pit_level__name_long', 'pit_level__ordering'))

    @cached_property
    def members(self):
        """A ``Counted`` for each count kept of the groups in ``MEMBERS``, oldest first, and then today's."""
        kept = [Counted(*row) for row in MemberCount.objects.filter(
            day__range=(self.first, self.ask.today), role__in=MEMBERS).order_by('day').values_list('day', 'role', 'people')]
        if not self.ask.past:
            now = MemberCount.now()
            kept += [Counted(self.ask.today, role, now.get(role, 0)) for role in MEMBERS]
        return kept

    @cached_property
    def trainees(self):
        """``(the session, its day, its type's name, when it was revoked or None)`` for each person recorded in a
        training session in these years, and each one revoked whenever the session was."""
        # The sessions are asked for by themselves: test_dates takes a field named date behind a relation for a date lookup.
        held = Training.objects.filter(date__range=(self.first, self.ask.today)).order_by()
        return list(Trainee.objects.filter(Q(training__in=held) | Q(revoked=True))
                    .order_by().values_list('training', 'training__date', 'training__training_type__name', 'revoked_on'))

    def worth(self, row):
        """What a row of hours is worth at the value in effect on its day, or the first one for a day before any."""
        at = bisect.bisect_right(self.rates, (row.day, Decimal('Infinity'))) - 1
        return row.hours * self.rates[max(at, 0)][1]


def is_impossible(hours, start, end):
    """Whether a row has more hours than anybody could have worked. An event with no length can't say."""
    if hours <= SETUP_AND_STRIKE or end <= start:
        return False
    return hours > Decimal((end - start).total_seconds()) / 3600 + SETUP_AND_STRIKE


def hours_on(work):
    """The crew-hours typed in for each of these shows, by the event's id. A row far longer than its event is left out,
    as everywhere here (``is_impossible``)."""
    times = {item.event.pk: (item.event.datetime_start, item.event.datetime_end) for item in work}
    found = Counter()
    rows = Hours.objects.filter(event__in=times, hours__gt=0, event__kind__counts_for_activity=True).order_by()
    for event, hours in rows.values_list('event', 'hours'):
        if not is_impossible(hours, *times[event]):
            found[event] += hours
    return found


def selects(ask):
    return []


def load(ask):
    """What the tab reads (``Crew``). Nothing is read until a chart asks."""
    return Crew(ask)


def _load_hours(in_years, here):
    """The hours in the years asked for, how many of their rows are impossible, and which years each person has any in:
    ``(a Worked for each row, the impossible ones, {person: years})``."""
    worked, impossible, people = [], 0, {}
    counting = Hours.objects.filter(event__kind__counts_for_activity=True, hours__gt=0).order_by()
    names = dict(Category.objects.values_list('pk', 'name'))
    rows = list(counting.filter(in_years, **here).values_list('event', 'user', 'hours', 'category', 'service__category'))
    everyone = list(counting.values_list('user', 'event', 'hours'))
    # Each event's times once: there are several rows of hours to an event, and reading a time costs more than the rest.
    # They come last, so hours put in a moment ago have theirs.
    times = {event: (start, end, day_of(start)) for event, start, end in counting.values_list(
        'event', 'event__datetime_start', 'event__datetime_end').distinct()}
    for event, person, hours, own, service in rows:
        start, end, day = times[event]
        if is_impossible(hours, start, end):
            impossible += 1
        else:
            worked.append(Worked(event, person, day, hours, names.get(own or service, GENERAL)))
    years = {event: fiscal_year_for(day) for event, (_, _, day) in times.items()}
    for person, event, hours in everyone:
        if not is_impossible(hours, *times[event][:2]):
            people.setdefault(person, set()).add(years[event])
    return worked, impossible, people


def _first_chief():
    """The day each person was first crew chief: ``{person: day}``."""
    chiefs = Position.objects.filter(tier=Position.CHIEF, person__isnull=False, event__isnull=False,
                                     event__datetime_start__lte=timezone.now()).order_by()
    return {person: day_of(first) for person, first in
            chiefs.values_list('person').annotate(Min('event__datetime_start'))}


def _needed_crew(first, last, narrowed):
    """Every event held that needed crew: ``(its day, whether it had a crew chief, whether anybody's hours are in)``."""
    chief = Position.objects.filter(event=OuterRef('pk'), tier=Position.CHIEF, person__isnull=False)
    hours = Hours.objects.filter(event=OuterRef('pk'), hours__gt=0)
    held = BaseEvent.objects.filter(WENT_AHEAD, started_between(first, last), *narrowed, kind__needs_crew=True,
                                    kind__counts_in_stats=True, datetime_start__lte=timezone.now()).order_by()
    return [(day_of(start), had_one, has_hours) for start, had_one, has_hours in
            held.annotate(chief=Exists(chief), worked=Exists(hours)).values_list('datetime_start', 'chief', 'worked')]


def no_hours(crew, ask):
    """How many of this fiscal year's events that needed crew have nobody's hours in, as a sentence, or ''. Crew-hours
    are a floor until they are."""
    this = [worked for day, _, worked in crew.held if ask.this_year.first <= day <= ask.this_year.last]
    missing = this.count(False)
    if not missing:
        return ''
    return ' %d of %s in %s %s no hours in yet.' % (missing, plural(len(this), 'event', 'events'),
                                                    short_year(ask.fiscal_year), 'has' if len(this) == 1 else 'have')


def _not_narrowed(ask):
    """What to say under a chart that follows people through every event, when the rest of the page is narrowed."""
    return ' Every event counts, whatever the menus at the top leave out.' if is_narrowed(ask) else ''


def by_term(crew, ask):
    """Crew-hours in each term or fiscal year by department, how many people worked, or what the hours are worth."""
    labels, spans, column = columns(ask)
    unit, parts = COUNT, ()
    if COUNTED.of(ask) == 'worth':
        if not crew.rates:
            return Answer([], [], PER.words(ask), empty='No hourly value typed in yet. An officer adds one in the admin.')
        (series, parts), unit = _department_series(ask, crew, column, len(labels), crew.worth, money), MONEY
        covers = "The crew's hours at what an hour of a volunteer's work is valued at, by department. Nobody is paid it."
    elif COUNTED.of(ask) == 'people':
        series = _people_series(crew, column, len(labels))
        covers = ('People with hours or a check-in. Someone who worked in two %s counts in both.'
                  % {'year': 'years', 'month': 'months'}.get(PER.of(ask), 'terms'))
    else:
        series, parts = _department_series(ask, crew, column, len(labels))
        covers = 'Hours worked, by department. General is hours under none.' + no_hours(crew, ask)
    if crew.impossible:
        covers += ' %s left out.' % plural(crew.impossible, 'impossible row', 'impossible rows')
    labels = drop_empty_no_term(ask, labels, series)
    return Answer(labels, series, PER.words(ask), unit, STACKED, covers=covers, muted=(NO_TERM,), spans=spans,
                  title='%s by %s' % (COUNTED.words(ask), PER.words(ask).lower()), empty='No hours', parts=parts)


def _people_series(crew, column, width):
    """How many people worked in each of ``width`` columns."""
    people = [set() for _ in range(width)]
    for each in (*crew.worked, *crew.checkins):
        if column(each) is not None:
            people[column(each)].add(each.person)
    return [Series('People who worked', [len(found) for found in people], COLORS[0])]


def _department_series(ask, crew, column, width, of=lambda row: row.hours, shown=None):
    """Hours in each of ``width`` columns: the departments with the most, the rest as one, and those under none. ``of``
    is a row's figure where it isn't its hours, and ``shown`` how a sum of them is rounded. Returns the series and the
    chart's ``Answer.parts``."""
    shown = shown or whole_hours
    figures, totals = defaultdict(lambda: [ZERO] * width), Counter()
    for row in crew.worked:
        if column(row) is not None:
            figures[row.department][column(row)] += of(row)
            totals[row.department] += of(row)
    ranked = sorted((name for name in figures if name != GENERAL), key=lambda name: (-totals[name], name))
    most = MOST - (GENERAL in figures)
    kept, rest, colors = picked(ask, 'crew-hours', ranked, most)
    series = [Series(name, [shown(hours) for hours in figures[name]], colors[name]) for name in kept]
    if rest:
        series.append(Series(OTHER, [shown(sum(hours, ZERO)) for hours in zip(*(figures[name] for name in rest))],
                             colors[OTHER]))
    if GENERAL in figures:
        series.append(Series(GENERAL, [shown(hours) for hours in figures[GENERAL]], GRAY))
    return series, (('Department', with_other(ranked, most) + ([GENERAL] if GENERAL in figures else [])),)


def _per_person(crew, ask):
    """Each person's hours in each fiscal year asked for: ``{year: {person: hours}}``."""
    found = {year: defaultdict(lambda: ZERO) for year in ask.years}
    for row in crew.worked:
        if fiscal_year_for(row.day) in found:
            found[fiscal_year_for(row.day)][row.person] += row.hours
    return found


def sharing(crew, ask):
    """How many people did a little and how many did a lot, and how much of it the busiest did."""
    years, lower, series = _per_person(crew, ask), 0, []
    for (words, under), color in zip(BANDS, SHADES[2:]):
        series.append(Series(words, [sum(1 for hours in people.values() if hours >= lower and (under is None or hours < under))
                                     for people in years.values()], color))
        lower = under
    busiest = [percent(sum(sorted(people.values(), reverse=True)[:TOP_PEOPLE], ZERO), sum(people.values(), ZERO))
               if people else None for people in years.values()]
    series.append(Series('% of hours by the busiest ten', busiest, GRAY, drawn=False))
    covers = 'People by how many hours they worked that year.'
    if busiest[-1] is not None:
        covers += ' The ten with the most did %s%% of the hours in %s.' % (busiest[-1], year_labels(ask)[-1])
    return Answer(year_labels(ask), series, 'Fiscal year', shape=STACKED, covers=covers, empty='No hours',
                  spans=year_spans(ask))


def staying(crew, ask):
    """Of the people who first worked in each year, how many worked again in each year after."""
    years = list(range(min(ask.years[0], ask.fiscal_year - FOLLOWED + 1), ask.fiscal_year + 1))
    cohorts = defaultdict(list)
    for person, worked in crew.years.items():
        cohorts[min(worked)].append(person)

    def share(year, after):
        if year + after > ask.fiscal_year or not cohorts[year]:
            return None
        back = sum(1 for person in cohorts[year] if year + after in crew.years[person])
        return round(100 * back / len(cohorts[year]))
    names = ['1 year on'] + ['%d years on' % after for after in range(2, len(years))]
    rows = [year for year in years[:-1] if cohorts[year]]
    return Answer([short_year(year) for year in rows],
                  [Series(name, [share(year, after) for year in rows], COLORS[0]) for after, name in enumerate(names, 1)]
                  + [Series('New people', [len(cohorts[year]) for year in rows], GRAY, unit=COUNT, drawn=False)],
                  'First year', shape=HEAT, percent=True, missing='Not reached yet', empty='No hours',
                  covers='The share of each year\'s new people who worked again later. %s is still running.'
                         % short_year(ask.fiscal_year) + _not_narrowed(ask))


def newcomers(crew, ask):
    """How many people worked, and were crew chief, for the first time each year."""
    first = Counter(min(worked) for worked in crew.years.values())
    chiefs = Counter(fiscal_year_for(day) for day in crew.first_chief.values())
    return Answer(year_labels(ask), [Series('Worked for the first time', [first[year] for year in ask.years], COLORS[0]),
                                     Series('Crew chief for the first time', [chiefs[year] for year in ask.years], COLORS[1])],
                  'Fiscal year', shape=LINES, empty='Nobody new', spans=year_spans(ask),
                  covers='Their first hours, or first event as crew chief, on file.' + _not_narrowed(ask))


def _yes_or_no(rows, ask, yes, no, covers, empty):
    """A bar for each fiscal year split into the rows that are so and the ones that aren't."""
    counts = Counter((fiscal_year_for(day), bool(so)) for day, so in rows)
    return Answer(year_labels(ask), [Series(yes, [counts[year, True] for year in ask.years], COLORS[0]),
                                     Series(no, [counts[year, False] for year in ask.years], COLORS[1])],
                  'Fiscal year', shape=STACKED, covers=covers, empty=empty, spans=year_spans(ask))


def covered(crew, ask):
    """How many events that needed crew had a crew chief."""
    return _yes_or_no([(day, had_one) for day, had_one, _ in crew.held], ask, 'Had a crew chief', 'Had none',
                      'Events held, of kinds that need crew. None is one with nobody down as crew chief.', 'No events')


def hours_in(crew, ask):
    """How many events that needed crew have anybody's hours in: how far the crew-hours here can be trusted."""
    return _yes_or_no([(day, worked) for day, _, worked in crew.held], ask, 'Hours in', 'No hours in',
                      'Events held, of kinds that need crew. Hours in is at least one person with hours typed in.',
                      'No events')


def written(crew, ask):
    """How many of the reports crew chiefs owed are written."""
    return _yes_or_no(crew.duties, ask, 'Written', 'Missing',
                      'Reports owed by crew chiefs, by the year the event was over.', 'No reports owed')


def training(crew, ask):
    """Projectionist training: the PIT levels passed each fiscal year, by level, in the levels' own order."""
    passed = Counter((fiscal_year_for(day), name) for day, name, _ in crew.trained)
    place = {name: order for _, name, order in crew.trained}
    ranked = sorted(place, key=lambda name: (place[name], name))
    kept, rest, colors = picked(ask, 'training', ranked)
    series = [Series(name, [passed[year, name] for year in ask.years], colors[name]) for name in kept]
    if rest:
        series.append(Series(OTHER, [sum(passed[year, name] for name in rest) for year in ask.years], GRAY))
    return Answer(year_labels(ask), series, 'Fiscal year', shape=STACKED, empty='No training on file',
                  parts=(('Level', with_other(ranked)),),
                  spans=year_spans(ask),
                  covers='Projectionist in Training levels passed, by level. One taken away since is left out.'
                         + _not_narrowed(ask))


def members(crew, ask):
    """How many people each membership group had in each term, fiscal year or month: the last count in it. Its Per is its own
    (``MEMBERS_PER``), read here as the one every chart of terms reads. Nothing was counted before the first count kept,
    so the chart starts there, and with one count it is a bar for each group: a line of one point at the far end of a run
    of empty columns reads as a chart that failed to load."""
    ask = replace(ask, picks={**dict(ask.picks.items()), PER.name: MEMBERS_PER.of(ask)})
    labels, spans, column = columns(ask)
    found = {role: [None] * len(labels) for role in MEMBERS}
    for each in crew.members:  # oldest first, so the last count of a term is the one left
        if column(each) is not None:
            found[each.role][column(each)] = each.people
    series = [Series(role.label, found[role], color) for role, color in zip(MEMBERS, COLORS)]
    labels = drop_empty_no_term(ask, labels, series)
    covers = ('People in each group at the last count in the %s, and today. Counted each Monday; older ones are typed in '
              'the admin under Member counts. Someone in two groups counts in both.' % PER.words(ask).lower())
    counted = [index for index in range(len(labels)) if any(each.data[index] is not None for each in series)]
    start = counted[0] if counted else 0
    if start:
        covers += ' Nothing was counted before %s.' % labels[start]
    if len(counted) == 1:
        return Answer([each.label for each in series], [Series(labels[start], [each.data[start] for each in series], COLORS[0])],
                      'Group', shape=BARS, empty='No counts', covers=covers)
    for each in series:
        each.data = each.data[start:]
    return Answer(labels[start:], series, PER.words(ask), shape=LINES, muted=(NO_TERM,), spans=spans[start:], empty='No counts',
                  missing='Not counted', covers=covers)


def trainings(crew, ask):
    """Training by type each fiscal year: the people recorded in sessions, the sessions, or the trainings revoked."""
    what = TRAINED.of(ask)
    people, sessions, revoked, held = Counter(), Counter(), Counter(), set()
    for session, day, name, revoked_on in crew.trainees:
        people[fiscal_year_for(day), name] += 1
        if session not in held:
            held.add(session)
            sessions[fiscal_year_for(day), name] += 1
        if revoked_on:
            revoked[fiscal_year_for(day_of(revoked_on)), name] += 1
    counts = {'people': people, 'sessions': sessions, 'revoked': revoked}[what]
    totals = Counter()
    for (year, name), number in counts.items():
        if year in ask.years:
            totals[name] += number
    ranked = sorted(totals, key=lambda name: (-totals[name], name))
    kept, rest, colors = picked(ask, 'trainings', ranked)
    series = [Series(name, [counts[year, name] for year in ask.years], colors[name]) for name in kept]
    if rest:
        series.append(Series(OTHER, [sum(counts[year, name] for name in rest) for year in ask.years], colors[OTHER]))
    if what == 'people':
        in_year = [(sum(people[year, name] for name in ranked), sum(sessions[year, name] for name in ranked))
                   for year in ask.years]
        series.append(Series('People a session', [round(came / ran, 1) if ran else None for came, ran in in_year], GRAY,
                             drawn=False))
    covers = {
        'people': 'People recorded in a training session, by type and the year of the session. One revoked since still '
                  'counts.',
        'sessions': 'Training sessions with anyone recorded in them, by type.',
        'revoked': 'Trainings revoked, by type and the year they were revoked. One restored since, or revoked with no '
                   'date, is left out.',
    }[what]
    return Answer(year_labels(ask), series, 'Fiscal year', shape=STACKED, empty='No training on file', missing='No sessions',
                  title='Trainings: %s' % TRAINED.words(ask).lower(), parts=(('Type', with_other(ranked)),), spans=year_spans(ask),
                  covers=covers + _not_narrowed(ask))


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('crew-hours', 'Crew-hours by term', by_term, lambda ask: [COUNTED.select(ask), PER.select(ask)], wide=True,
          all_years=True),
    Chart('sharing', 'How the work is shared', sharing, all_years=True),
    Chart('staying', 'Who stays', staying, all_years=True, events=False),
    Chart('newcomers', 'New people', newcomers, all_years=True, events=False),
    Chart('members', 'Members', members, lambda ask: [MEMBERS_PER.select(ask)], all_years=True, events=False),
    Chart('chiefs', 'Events with a crew chief', covered, all_years=True),
    Chart('hours-in', 'Events with hours in', hours_in, all_years=True),
    Chart('trainings', 'Trainings', trainings, lambda ask: [TRAINED.select(ask)], all_years=True, events=False),
    Chart('training', 'Projectionist training', training, all_years=True, events=False),
    Chart('reports', 'Crew chief reports', written, all_years=True),
)


def tiles(crew, ask):
    """This fiscal year so far beside the same days of last year: hours, people, and reports still missing."""
    def hours(period):
        return whole_hours(sum((row.hours for row in during(crew.worked, period)), ZERO))

    def people(period):
        return len({each.person for each in during([*crew.worked, *crew.checkins], period)})

    def missing(period):
        return sum(1 for day, done in crew.duties if not done and period.first <= day <= period.last)
    return [tile(ask, label, count(ask.this_year), count(ask.last_year), leads=leads)
            for label, count, leads in (('Crew-hours', hours, 'report:crew'), ('People who worked', people, 'report:people'),
                                        ('Reports missing', missing, '#reports'))]
