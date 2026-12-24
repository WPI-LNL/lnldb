"""The Crew tab: how much work the crew did, how it was shared, who stays, and crew chiefs and their reports.

It reads hours, check-ins, crew chiefs and reports, in the same number of queries however many people there are, and names
nobody. **Hours count** on an event whose kind counts toward activation (``counts_for_activity``), called off or not.
**Someone worked** when they have hours or checked in. **An impossible row** is one with more hours than its event lasted
plus ``SETUP_AND_STRIKE``: it is in no figure here, because one typed wrong can bend a whole year.
"""
import datetime
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Exists, OuterRef
from django.utils import timezone

from events.models import BaseEvent, Category, CrewAttendanceRecord, Hours, Position
from events.reports import duties
from events.states import WENT_AHEAD
from finance.models import ZERO, fiscal_year_bounds, fiscal_year_for, started_between
from finance.reports import Column, Stat, percent

from .charts import (COLORS, GRAY, HEAT, LINES, MOST, NO_TERM, PER, SHADES, STACKED, Answer, Chart, Choice, Series, columns,
                     during, fy, narrowing, per_select, year_labels, year_spans, years_select)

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
COUNT = Choice('crew', 'Count', (('hours', 'Crew-hours'), ('people', 'People who worked')))
GENERAL, OTHER = 'General', 'Other'
#: What the foot of the tab says.
NOTES = (
    "Hours count on an event whose kind counts toward activation, even one that was called off after people had worked. "
    "Someone worked when they have hours or checked in.",
    "A row of more than %d hours beyond its event's length is taken for a typing mistake and left out." % SETUP_AND_STRIKE,
    "Someone is new in the fiscal year of their first hours on file, whatever the menus at the top leave out.",
    "Who owes a report is every crew chief on an event that is over and of a kind that asks for one, as on the Hall of "
    "Shame. No chart here names anybody. The Secretary's pages say who is active.",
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
class Crew:
    """Everything the tab reads, loaded once."""
    worked: list = field(default_factory=list)
    impossible: int = 0
    checkins: list = field(default_factory=list)
    years: dict = field(default_factory=dict)        # {person: the fiscal years they have hours in}, every year on file
    first_chief: dict = field(default_factory=dict)  # {person: the day they were first crew chief}, every year on file
    duties: list = field(default_factory=list)       # (the day it was over, whether the report is written)
    held: list = field(default_factory=list)         # (the day of an event that needed crew, whether it had a chief)


def is_impossible(hours, start, end):
    """Whether a row has more hours than anybody could have worked. An event with no length can't say."""
    if end <= start:
        return False
    return hours > Decimal((end - start).total_seconds()) / 3600 + SETUP_AND_STRIKE


def _day(moment):
    return timezone.localtime(moment).date()


def load(ask):
    ask.term = None
    first = fiscal_year_bounds(min(*ask.years, ask.fiscal_year - 1))[0]
    in_years = started_between(first, ask.today, field='event__datetime_start')
    narrowed = narrowing(ask)
    here = {'event__in': BaseEvent.objects.filter(*narrowed).order_by().values('pk')} if narrowed else {}
    counting = Hours.objects.filter(event__kind__counts_for_activity=True, hours__gt=0).order_by()
    names = dict(Category.objects.values_list('pk', 'name'))
    crew = Crew()
    rows = list(counting.filter(in_years, **here).values_list('event', 'user', 'hours', 'category', 'service__category'))
    everyone = list(counting.values_list('user', 'event'))
    # Each event's times once: there are several rows of hours to an event, and reading a time costs more than the rest.
    # They come last, so hours put in a moment ago have theirs.
    times = {event: (start, end, _day(start)) for event, start, end in counting.values_list(
        'event', 'event__datetime_start', 'event__datetime_end').distinct()}
    for event, person, hours, own, service in rows:
        start, end, day = times[event]
        if is_impossible(hours, start, end):
            crew.impossible += 1
        else:
            crew.worked.append(Worked(event, person, day, hours, names.get(own or service, GENERAL)))
    crew.checkins = [CheckedIn(person, _day(start)) for person, start in CrewAttendanceRecord.objects.filter(
        in_years, event__kind__counts_for_activity=True, **here).order_by().values_list('user', 'event__datetime_start')]
    years = {event: fiscal_year_for(day) for event, (_, _, day) in times.items()}
    for person, event in everyone:
        crew.years.setdefault(person, set()).add(years[event])
    chiefs = Position.objects.filter(tier=Position.CHIEF, person__isnull=False, event__isnull=False,
                                     event__datetime_start__lte=timezone.now()).order_by()
    for person, start in chiefs.values_list('person', 'event__datetime_start'):
        day = _day(start)
        crew.first_chief[person] = min(day, crew.first_chief.get(person, day))
    crew.duties = [(_day(duty.ended), duty.written) for duty in duties(**dict(in_years.children), **here)]
    crew.held = [(_day(start), chief) for start, chief in BaseEvent.objects.filter(
        WENT_AHEAD, started_between(first, ask.today), *narrowed, kind__needs_crew=True, kind__counts_in_stats=True,
        datetime_start__lte=timezone.now()).order_by().annotate(chief=Exists(Position.objects.filter(
            event=OuterRef('pk'), tier=Position.CHIEF, person__isnull=False))).values_list('datetime_start', 'chief')]
    return crew


def selects(ask):
    return [years_select(ask)]


def _not_narrowed(ask):
    """What to say under a chart that follows people through every event, when the rest of the page is narrowed."""
    return ' Every event counts, whatever building, funding or partition is picked.' if narrowing(ask) else ''


def _whole(hours):
    return int(hours.quantize(Decimal('1')))


def by_term(crew, ask):
    """Crew-hours in each term or fiscal year by department, or how many people worked."""
    labels, spans, column = columns(ask)
    if COUNT.of(ask) == 'people':
        people = [set() for _ in labels]
        for each in (*crew.worked, *crew.checkins):
            if column(each) is not None:
                people[column(each)].add(each.person)
        series = [Series('People who worked', [len(found) for found in people], COLORS[0])]
        covers = ('People with hours or a check-in. Someone who worked in two %s counts in both.'
                  % ('years' if ask.per == 'year' else 'terms'))
    else:
        figures, totals = defaultdict(lambda: [ZERO] * len(labels)), Counter()
        for row in crew.worked:
            if column(row) is not None:
                figures[row.department][column(row)] += row.hours
                totals[row.department] += row.hours
        ranked = sorted((name for name in figures if name != GENERAL), key=lambda name: (-totals[name], name))
        most = MOST - (GENERAL in figures)
        kept, rest = (ranked, []) if len(ranked) <= most else (ranked[:most - 1], ranked[most - 1:])
        series = [Series(name, [_whole(hours) for hours in figures[name]], color) for name, color in zip(kept, COLORS)]
        if rest:
            series.append(Series(OTHER, [_whole(sum(column, ZERO)) for column in zip(*(figures[name] for name in rest))],
                                 COLORS[len(kept)]))
        if GENERAL in figures:
            series.append(Series(GENERAL, [_whole(hours) for hours in figures[GENERAL]], GRAY))
        covers = 'Hours worked, by department. General is hours under none.'
    if crew.impossible:
        covers += ' %d impossible %s left out.' % (crew.impossible, 'row' if crew.impossible == 1 else 'rows')
    if ask.per == 'term' and not any(each.data[-1] for each in series):
        labels = labels[:-1]
        for each in series:
            each.data = each.data[:-1]
    return Answer(labels, series, PER[ask.per], shape=STACKED, covers=covers, muted=(NO_TERM,), spans=spans,
                  title='%s by %s' % (dict(COUNT.options)[COUNT.of(ask)], PER[ask.per].lower()),
                  empty='No hours')


def _per_person(crew, ask):
    """Each person's hours in each fiscal year asked for: ``{year: {person: hours}}``."""
    found = {year: defaultdict(lambda: ZERO) for year in sorted(ask.years)}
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
    years = list(range(min(min(ask.years), ask.fiscal_year - FOLLOWED + 1), ask.fiscal_year + 1))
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
    return Answer([fy(year) for year in rows],
                  [Series(name, [share(year, after) for year in rows], COLORS[0]) for after, name in enumerate(names, 1)]
                  + [Series('New people', [len(cohorts[year]) for year in rows], GRAY, drawn=False)],
                  'First year', shape=HEAT, percent=True, missing='Not reached yet', empty='No hours',
                  covers='The share of each year\'s new people who worked again later. %s is still running.'
                         % fy(ask.fiscal_year) + _not_narrowed(ask))


def newcomers(crew, ask):
    """How many people worked, and were crew chief, for the first time each year."""
    years = sorted(ask.years)
    first = Counter(min(worked) for worked in crew.years.values())
    chiefs = Counter(fiscal_year_for(day) for day in crew.first_chief.values())
    return Answer(year_labels(ask), [Series('Worked for the first time', [first[year] for year in years], COLORS[0]),
                                     Series('Crew chief for the first time', [chiefs[year] for year in years], COLORS[1])],
                  'Fiscal year', shape=LINES, empty='Nobody new', spans=year_spans(ask),
                  covers='Their first hours, or first event as crew chief, on file.' + _not_narrowed(ask))


def _yes_or_no(rows, ask, yes, no, covers, empty):
    """A bar for each fiscal year split into the rows that are so and the ones that aren't."""
    years, counts = sorted(ask.years), Counter((fiscal_year_for(day), bool(so)) for day, so in rows)
    return Answer(year_labels(ask), [Series(yes, [counts[year, True] for year in years], COLORS[0]),
                                     Series(no, [counts[year, False] for year in years], COLORS[1])],
                  'Fiscal year', shape=STACKED, covers=covers, empty=empty, spans=year_spans(ask))


def covered(crew, ask):
    return _yes_or_no(crew.held, ask, 'Had a crew chief', 'Had none',
                      'Events held, of kinds that need crew. None is one with nobody down as crew chief.', 'No events')


def written(crew, ask):
    return _yes_or_no(crew.duties, ask, 'Written', 'Missing',
                      'Reports owed by crew chiefs, by the year the event was over.', 'No reports owed')


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('crew-hours', 'Crew-hours by term', by_term, lambda ask: [COUNT.select(ask), per_select(ask)], wide=True,
          all_years=True),
    Chart('sharing', 'How the work is shared', sharing, all_years=True),
    Chart('staying', 'Who stays', staying, all_years=True),
    Chart('newcomers', 'New people', newcomers, all_years=True),
    Chart('chiefs', 'Events with a crew chief', covered, all_years=True),
    Chart('reports', 'Crew chief reports', written, wide=True, all_years=True),
)


def tiles(crew, ask):
    """This fiscal year so far beside the same days of last year: hours, people, and reports still missing."""
    this = ask.this_year
    last = this.year_earlier()

    def hours(period):
        return _whole(sum((row.hours for row in during(crew.worked, period)), ZERO))

    def people(period):
        return len({each.person for each in during([*crew.worked, *crew.checkins], period)})

    def missing(period):
        return sum(1 for day, done in crew.duties if not done and period.first <= day <= period.last)
    return [Stat('%s, %s' % (label, this.label), count(this), '%s in %s' % (count(last), last.label), kind=Column.NUMBER)
            for label, count in (('Crew-hours', hours), ('People who worked', people), ('Reports missing', missing))]
