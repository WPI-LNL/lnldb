"""The Timing tab: when LNL is busy and how far ahead people ask. It counts events and never reads a price."""
import datetime
from collections import Counter, defaultdict

from django.utils import timezone

from events import terms
from finance import activity
from finance.models import fiscal_year_for
from finance.reports import Column, percent

from . import charts
from .charts import (COLORS, COUNTED_NOTE, GRAY, HEAT, HOURS_NOTE, SHADES, STACKED, Answer, Chart, Choice, Series, day_of,
                     during, whole_hours,
                     in_years, span, tile, year_labels, year_spans)

TITLE = 'Timing'
#: How far ahead a request came: ``(words, under this many days)``.
NOTICE = (('Under a week', 7), ('One to two weeks', 14), ('Two to four weeks', 28), ('One to three months', 91),
          ('Longer', None))
ENTERED_AFTER = 'Entered after it started'
#: Fewer days ahead than this is short notice.
SHORT = 14
WEEKDAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
#: What the foot of the tab says.
NOTES = (
    "How far ahead is from the day an event was put in the database to its start. One put in after it started, such as "
    "one brought over from the old system, doesn't say, so it is counted apart.",
    "An event whose times aren't known is left out of the weekday grid and of how many ran at once.",
    COUNTED_NOTE,
)


#: What Busy weeks counts in each week.
WEEKS = Choice('weeks', 'Count', (('events', 'Events'), ('hours', 'Crew-hours')))


def selects(ask):
    return []


def load(ask):
    """The shows of the years asked for and the last two, with neither their prices nor who they were for."""
    work = charts.load(ask, recent_priced=False, clients=False)
    if WEEKS.of(ask) == 'hours':
        from .crew import hours_on  # crew.py is read by clients.py, which reads this file
        ask.hours = hours_on(work)
    return work


def weeks(work, ask):
    """Events in each week of each term, or the crew's hours on them, a row a term, so a busy week of the year shows as a
    dark column. The last days of an E-Term can fall in the fiscal year after, so the terms of the years asked for are
    what counts, not the days."""
    find, rows, theirs = terms.finder(), {}, set(activity.terms_in(ask.years))
    by_hours = WEEKS.of(ask) == 'hours'
    for item in work:
        term = find(item.day)
        if term in theirs:
            rows.setdefault(term, Counter())[terms.week_of(term, item.day)] += ask.hours[item.event.pk] if by_hours else 1
    shown = sorted(rows, key=lambda term: term.first)
    longest = max((terms.weeks_in(term) for term in shown), default=0)
    after = longest + 1

    def cell(term, step):
        """A week the term doesn't have, or hasn't come to, is no cell at all, where one with no events is a zero."""
        own = terms.weeks_in(term)
        week = own + 1 if step == after else step
        not_in_term = step != after and step > own
        still_to_come = term.last > ask.today and week > terms.week_of(term, ask.today)
        if not_in_term or still_to_come:
            return None
        return whole_hours(rows[term][week]) if by_hours else rows[term][week]
    names = ['Before'] + ['Wk %d' % week for week in range(1, longest + 1)] + ['After']
    return Answer([term.code + (' so far' if term.last > ask.today else '') for term in shown],
                  [Series(name, [cell(term, step) for term in shown], COLORS[0]) for step, name in enumerate(names)],
                  'Term', shape=HEAT, missing='No such week, or not reached yet',
                  covers=('Crew-hours on the events starting in each week of the term. ' + HOURS_NOTE if by_hours
                          else 'Events starting in each week of the term.')
                  + ' Before and After are the days either side of classes.')


def hours(work, ask):
    """When events start: weekday by hour, over every year asked for."""
    grid = Counter()
    for item in in_years(work, ask):
        if not item.event.time_unknown:
            start = timezone.localtime(item.event.datetime_start)
            grid[start.hour, start.weekday()] += 1
    rows = range(min(hour for hour, _ in grid), max(hour for hour, _ in grid) + 1) if grid else ()
    return Answer(['%d %s' % (hour % 12 or 12, 'AM' if hour < 12 else 'PM') for hour in rows],
                  [Series(name, [grid[hour, day] for hour in rows], COLORS[0]) for day, name in enumerate(WEEKDAYS)],
                  'Starts', shape=HEAT, covers='Events by the hour they start, %s.' % span(ask.years))


def days_ahead(event):
    """Whole days from the event being put in to its start, or None when that was after it started."""
    days = (event.datetime_start - event.submitted_on).days
    return days if days >= 0 else None


def _notice(event):
    days = days_ahead(event)
    if days is None:
        return ENTERED_AFTER
    return next(words for words, under in NOTICE if under is None or days < under)


def notice(work, ask):
    """How far ahead events were asked for, each year. The bands are in order, so they are one color getting stronger
    with more notice, as a scale reads. The hairline between the parts of a bar keeps two shades apart in dark mode."""
    counts = Counter()
    for item in in_years(work, ask):
        counts[fiscal_year_for(item.day), _notice(item.event)] += 1
    names = [(words, SHADES[index + 1]) for index, (words, _) in enumerate(NOTICE)] + [(ENTERED_AFTER, GRAY)]
    return Answer(year_labels(ask), [Series(name, [counts[year, name] for year in ask.years], color) for name, color in names],
                  'Fiscal year', shape=STACKED, spans=year_spans(ask),
                  covers='Events held, by how long before they started they were put in.')


def at_once(work):
    """The most events running at once, and the most on each day. One ending as another starts is not at once."""
    moments = []
    for item in work:
        event = item.event
        if not event.time_unknown and event.datetime_end > event.datetime_start:
            moments += [(event.datetime_start, 1), (event.datetime_end, -1)]
    running, since, by_day = 0, None, Counter()
    for moment, step in sorted(moments):
        if running:
            # On every day from the last start or end to this one, which is not itself part of it.
            day, last = day_of(since), day_of(moment - datetime.timedelta(microseconds=1))
            while day <= last:
                by_day[day] = max(by_day[day], running)
                day += datetime.timedelta(days=1)
        running, since = running + step, moment
    return max(by_day.values(), default=0), by_day


def overlaps(work, ask):
    """How many days had two events running at once, and three or more, each year."""
    by_year = defaultdict(list)
    for item in work:
        by_year[fiscal_year_for(item.day)].append(item)
    found = [at_once(by_year[year]) for year in ask.years]
    two = [sum(1 for running in by_day.values() if running == 2) for _, by_day in found]
    more = [sum(1 for running in by_day.values() if running > 2) for _, by_day in found]
    return Answer(year_labels(ask), [Series('Two at once', two, COLORS[0]), Series('Three or more', more, COLORS[1]),
                                     Series('Most at once', [most for most, _ in found], COLORS[0], drawn=False)],
                  'Fiscal year', shape=STACKED, spans=year_spans(ask), empty='No two events at once',
                  covers='Days with events running at the same time, from each one\'s start to its end.')


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('weeks', 'Busy weeks', weeks, lambda ask: [WEEKS.select(ask)], wide=True, all_years=True),
    Chart('hours', 'When events start', hours, all_years=True),
    Chart('notice', 'How far ahead people ask', notice, all_years=True, tall=True),
    Chart('overlaps', 'Days with events at once', overlaps, wide=True, all_years=True),
)


def tiles(work, ask):
    """This fiscal year so far beside the same days of last year: events, the share asked for at short notice, and the
    most running at once."""
    now, then = during(work, ask.this_year), during(work, ask.last_year)

    def short(items):
        known = [days for days in (days_ahead(item.event) for item in items) if days is not None]
        return percent(sum(1 for days in known if days < SHORT), len(known)) if known else None
    before = short(then)
    return [
        tile(ask, 'Events', len(now), len(then), leads=charts.EVENTS),
        tile(ask, 'Under two weeks ahead', short(now), '%s%%' % before if before is not None else None, kind=Column.PERCENT,
             leads='#notice'),
        tile(ask, 'Most at once', at_once(now)[0], at_once(then)[0], leads='#overlaps'),
    ]
