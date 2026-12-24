"""The Timing tab: when LNL is busy and how far ahead people ask. It counts events and never reads a price."""
from collections import Counter

from django.utils import timezone

from events import terms
from finance.models import fiscal_year_for
from finance.reports import Column, Stat, percent

from . import charts
from .charts import (COLORS, COUNTED_NOTE, GRAY, HEAT, SHADES, STACKED, Answer, Chart, Series, during, fy, years_select)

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


def load(ask):
    ask.term = None
    return charts.load(ask, recent_priced=False)


def selects(ask):
    return [years_select(ask)]


def _in_years(work, ask):
    return [item for item in work if fiscal_year_for(item.day) in ask.years]


def _year_labels(ask):
    return [fy(year) + (' so far' if year == ask.fiscal_year else '') for year in sorted(ask.years)]


def _span(ask):
    return '%s to %s' % (fy(min(ask.years)), fy(max(ask.years)))


def weeks(work, ask):
    """Events in each week of each term, a row a term, so a busy week of the year shows as a dark column."""
    find, rows = terms.finder(), {}
    for item in _in_years(work, ask):
        term = find(item.day)
        if term is not None:
            rows.setdefault(term, Counter())[terms.week_of(term, item.day)] += 1
    shown = sorted(rows, key=lambda term: term.first)
    longest = max((terms.weeks_in(term) for term in shown), default=0)

    def cell(term, step):
        """A week the term doesn't have, or hasn't come to, is no cell at all, where one with no events is a zero."""
        own = terms.weeks_in(term)
        week = own + 1 if step == longest + 1 else step
        if step != longest + 1 and step > own or term.last > ask.today and week > terms.week_of(term, ask.today):
            return None
        return rows[term][week]
    names = ['Before'] + ['Wk %d' % week for week in range(1, longest + 1)] + ['After']
    return Answer([term.code + (' so far' if term.last > ask.today else '') for term in shown],
                  [Series(name, [cell(term, step) for term in shown], COLORS[0]) for step, name in enumerate(names)],
                  'Term', shape=HEAT, missing='No such week, or not reached yet',
                  covers='Events starting in each week of the term. Before and After are the days either side of classes.')


def hours(work, ask):
    """When events start: weekday by hour, over every year asked for."""
    grid = Counter()
    for item in _in_years(work, ask):
        if not item.event.time_unknown:
            start = timezone.localtime(item.event.datetime_start)
            grid[start.hour, start.weekday()] += 1
    span = range(min(hour for hour, _ in grid), max(hour for hour, _ in grid) + 1) if grid else ()
    return Answer(['%d %s' % (hour % 12 or 12, 'am' if hour < 12 else 'pm') for hour in span],
                  [Series(name, [grid[hour, day] for hour in span], COLORS[0]) for day, name in enumerate(WEEKDAYS)],
                  'Starts', shape=HEAT, covers='Events by the hour they start, %s.' % _span(ask))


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
    """How far ahead events were asked for, each year. The bands are a scale, so they are shades of one color, the
    shortest notice the strongest."""
    years, counts = sorted(ask.years), Counter()
    for item in _in_years(work, ask):
        counts[fiscal_year_for(item.day), _notice(item.event)] += 1
    names = [(words, SHADES[-1 - index]) for index, (words, _) in enumerate(NOTICE)] + [(ENTERED_AFTER, GRAY)]
    return Answer(_year_labels(ask), [Series(name, [counts[year, name] for year in years], color) for name, color in names],
                  'Fiscal year', shape=STACKED, covers='Events held, by how long before they started they were put in.')


def at_once(work):
    """The most events running at once, and the most on each day. One ending as another starts is not at once."""
    moments = []
    for item in work:
        event = item.event
        if not event.time_unknown and event.datetime_end > event.datetime_start:
            moments += [(event.datetime_start, 1), (event.datetime_end, -1)]
    running, by_day = 0, Counter()
    for moment, step in sorted(moments):
        running += step
        if step > 0:
            day = timezone.localtime(moment).date()
            by_day[day] = max(by_day[day], running)
    return max(by_day.values(), default=0), by_day


def overlaps(work, ask):
    """How many days had two events running at once, and three or more, each year."""
    years, found = sorted(ask.years), {}
    for year in years:
        found[year] = at_once([item for item in work if fiscal_year_for(item.day) == year])
    two = [sum(1 for most in found[year][1].values() if most == 2) for year in years]
    more = [sum(1 for most in found[year][1].values() if most > 2) for year in years]
    return Answer(_year_labels(ask), [Series('Two at once', two, COLORS[0]), Series('Three or more', more, COLORS[1]),
                                      Series('Most at once', [found[year][0] for year in years], COLORS[0], drawn=False)],
                  'Fiscal year', shape=STACKED, empty='No two events at once',
                  covers='Days with events running at the same time, from each one\'s start to its end.')


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('weeks', 'Busy weeks', weeks, wide=True, all_years=True),
    Chart('hours', 'When events start', hours, all_years=True),
    Chart('notice', 'How far ahead people ask', notice, all_years=True, tall=True),
    Chart('overlaps', 'Days with events at once', overlaps, wide=True, all_years=True),
)


def tiles(work, ask):
    """This fiscal year so far beside the same days of last year: events, the share asked for at short notice, and the
    most running at once."""
    this = ask.this_year
    last = this.year_earlier()
    now, then = during(work, this), during(work, last)

    def short(items):
        known = [days for days in (days_ahead(item.event) for item in items) if days is not None]
        return percent(sum(1 for days in known if days < SHORT), len(known)) if known else None

    def earlier(figure):
        return '%s in %s' % (figure, last.label)
    before = short(then)
    return [
        Stat('Events, %s' % this.label, len(now), earlier(len(then)), kind=Column.NUMBER),
        Stat('Under two weeks ahead, %s' % this.label, short(now),
             earlier('%s%%' % before) if before is not None else '', kind=Column.PERCENT),
        Stat('Most at once, %s' % this.label, at_once(now)[0], earlier(at_once(then)[0]), kind=Column.NUMBER),
    ]
