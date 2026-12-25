"""WPI's terms: which term any day counts in, and the terms and breaks the calendars draw.

The terms are ``Term`` rows, typed in from WPI's academic calendar each year on the Terms and meetings page or in the
admin, or loaded from a file with ``load_terms``: A to D, and E-Term 1 and 2 over the summer. Every day counts in
exactly one term, so a report by term adds up to the whole year. A break stays with the term that just ended, with two
exceptions: the days before A count as A, from the day after E-Term 2 ends, so orientation is A; and C counts from
January 1, so December after B is B (holiday socials) and early January is C. A term's ``counts_from`` overrides that
for one year.

A day no row covers, such as one in a year nobody has typed in, has no term: nothing is guessed. So a term whose next
term hasn't been typed in yet ends on its last day of classes until it is, and A, with no E-Term 2 before it, counts
from its first day of classes unless ``counts_from`` says otherwise.

Analytics' Event activity report reads its terms from here, and finance's memo matching reads a term code's days from
here where that term is typed in. The analytics charts place every event by these terms too, and count the weeks of
one with ``weeks_in`` and ``week_of``.
"""
import datetime
import re
from dataclasses import dataclass

from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

#: The term after each, so a row can tell whether the next one is missing.
NEXT = {'A': 'B', 'B': 'C', 'C': 'D', 'D': 'E1', 'E1': 'E2', 'E2': 'A'}
LABELS = {'A': 'A-Term', 'B': 'B-Term', 'C': 'C-Term', 'D': 'D-Term', 'E1': 'E-Term 1', 'E2': 'E-Term 2'}
#: The breaks the calendars name, by the terms on either side.
BREAKS = {('A', 'B'): 'Fall break', ('B', 'C'): 'Winter break', ('C', 'D'): 'Spring break',
          ('D', 'E1'): 'Break before E-Term', ('E1', 'E2'): 'Break between E-Terms', ('E2', 'A'): 'Break before A-Term'}
#: A gap longer than this between two rows is a missing row, not a break.
LONGEST_BREAK = datetime.timedelta(days=60)

DAY = datetime.timedelta(days=1)
CACHE_KEY, CACHE_SECONDS = 'events-terms', 60
_CODE = re.compile(r'^(A|B|C|D|E1|E2)-?(\d\d)$')


def code_of(term, year):
    """How LNL writes a term: B26, C27, E1-27."""
    return '%s%s%02d' % (term, '-' if len(term) > 1 else '', year % 100)


@dataclass(frozen=True)
class Period:
    """The days one term counts, from ``first`` to ``last``, and its days of classes if a row gives them."""
    term: str
    year: int
    first: datetime.date
    last: datetime.date
    classes_start: datetime.date = None
    classes_end: datetime.date = None

    @property
    def code(self):
        return code_of(self.term, self.year)

    def __str__(self):
        return self.code

    @property
    def label(self):
        return LABELS[self.term]

    def in_classes(self, day):
        """Whether ``day`` is between the first and last day of classes. None if the dates aren't known."""
        if self.classes_start is None:
            return None
        return self.classes_start <= day <= self.classes_end

    def break_label(self, day):
        """Words for a day outside classes, "before classes" or "after classes", or '' in classes or when the dates aren't
        known."""
        if self.in_classes(day) is not False:
            return ''
        return 'before classes' if day < self.classes_start else 'after classes'


def forget():
    """Drop the cached rows, after a term is saved or deleted (``events/signals.py``)."""
    cache.delete(CACHE_KEY)


def _rows():
    rows = cache.get(CACHE_KEY)
    if rows is None:
        from events.models import Term
        rows = list(Term.objects.order_by('classes_start').values_list(
            'term', 'year', 'classes_start', 'classes_end', 'counts_from'))
        cache.set(CACHE_KEY, rows, CACHE_SECONDS)
    return rows


def _usual_start(row, before):
    term, year, start, _, _ = row
    if term == 'C':
        return min(datetime.date(year, 1, 1), start)
    if term == 'A' and _follows(before, row):
        return before[3] + DAY
    return start


def _follows(before, row):
    """Whether ``row`` is the term straight after ``before``: B26 after A26, C27 after B26."""
    if before is None or row is None or NEXT[before[0]] != row[0]:
        return False
    return row[1] == before[1] + (1 if before[0] == 'B' else 0)


#: The rows the periods were last worked out from, and those periods: a list of events asks for each row's term.
_worked_out = (None, ())


def periods():
    """Every term with a row, as ``Period`` rows in order. Each runs until the term after it starts, or, while that one
    hasn't been typed in, to its own last day of classes. Worked out again only when the rows have changed."""
    global _worked_out
    rows = _rows()
    if rows != _worked_out[0]:
        _worked_out = (rows, tuple(_periods(rows)))
    return list(_worked_out[1])


def _periods(rows):
    starts = [row[4] or _usual_start(row, rows[i - 1] if i else None) for i, row in enumerate(rows)]
    for i in range(1, len(rows)):
        # Classes win: a term never counts from inside the classes of the one before, whatever its counts_from says,
        # so no day is in two terms.
        starts[i] = max(starts[i], rows[i - 1][3] + DAY)
    found = []
    for i, (row, first) in enumerate(zip(rows, starts)):
        term, year, start, end, _ = row
        after = rows[i + 1] if i + 1 < len(rows) else None
        last = starts[i + 1] - DAY if _follows(row, after) else end
        found.append(Period(term, year, first, last, start, end))
    return found


def term_for(day):
    """The ``Period`` a day counts in, or None when no term row covers it. A ``datetime`` counts by its local date."""
    if isinstance(day, datetime.datetime):
        day = timezone.localtime(day).date()
    return finder()(day)


def finder():
    """A function giving the ``Period`` a date counts in, or None, for placing many days at once: it works the terms
    out once and each day once."""
    terms, found = periods(), {}

    def find(day):
        if day not in found:
            found[day] = next((period for period in terms if period.first <= day <= period.last), None)
        return found[day]
    return find


#: The terms with classes through the academic year: office hours and the weekly meetings are kept for these, not
#: the E-Terms.
TEACHING = ('A', 'B', 'C', 'D')


def term_now(day=None):
    """The ``Term`` row that office hours and the club's meeting times are shown for on a day: the A to D-Term whose
    classes are on, or else the next to start, so over the summer it is A-Term and in winter break C-Term. None if
    neither is typed in."""
    from events.models import Term
    day = day or timezone.localdate()
    terms = Term.objects.filter(term__in=TEACHING).order_by('classes_start')
    return (terms.filter(classes_start__lte=day, classes_end__gte=day).first()
            or terms.filter(classes_start__gt=day).first())


def academic_year(term):
    """The year an academic year starts in, for a ``Term`` row or a ``Period``: 2026 for A26 to E2-27."""
    return term.year if term.term in ('A', 'B') else term.year - 1


def terms_of_year(year):
    """The ``Term`` rows of the academic year starting in ``year``: A and B of that year, C to E-Term 2 of the next."""
    from events.models import Term
    return Term.objects.filter(Q(term__in=('A', 'B'), year=year) | Q(term__in=('C', 'D', 'E1', 'E2'), year=year + 1))


def parse(code):
    """``(term, year)`` from a code such as B26 or E1-27, or None."""
    found = _CODE.match((code or '').strip().upper())
    return (found.group(1), 2000 + int(found.group(2))) if found else None


def days_of(code):
    """The first and last day a term counts, from its code, or None if it isn't one with a row."""
    parsed = parse(code)
    if parsed is None:
        return None
    for period in periods():
        if (period.term, period.year) == parsed:
            return period.first, period.last
    return None


def year_before(period):
    """The same term a year earlier, as a ``Period``, or None if it isn't typed in: A25 for A26, E1-26 for E1-27."""
    for found in periods():
        if (found.term, found.year) == (period.term, period.year - 1):
            return found
    return None


def same_point(period, day, other):
    """The day of ``other`` as far into it as ``day`` is into ``period``, counted from each one's first day of classes,
    so a term half over is compared with the same part of another, even when the two began on different days. Kept
    within ``other``'s days."""
    moved = other.classes_start + (day - period.classes_start)
    return min(max(moved, other.first), other.last)


def _monday(day):
    return day - datetime.timedelta(days=day.weekday())


def weeks_in(period):
    """How many weeks a term's classes run over, Monday to Sunday, the week they start in and the week they end in
    both counted."""
    return (_monday(period.classes_end) - _monday(period.classes_start)).days // 7 + 1


def week_of(period, day):
    """The week of its term a day is in. Weeks run Monday to Sunday, and the week classes start in is week 1. Every day
    before that week is 0 ("before classes"), and every day after the week classes end in is one more than
    ``weeks_in`` ("after classes"), so orientation or a winter break is one step, however long it runs."""
    week = (day - _monday(period.classes_start)).days // 7 + 1
    return min(max(week, 0), weeks_in(period) + 1)


def all_terms():
    """Every term with a row, newest first, for picking one."""
    return periods()[::-1]


def calendar_entries(first=None, last=None):
    """What the calendars draw for the terms with a row: each one's first and last day of classes, and the breaks
    between them, as all-day entries (``events.entries.Entry``). ``first`` and ``last`` are days to keep to."""
    rows = periods()
    found = []
    for i, period in enumerate(rows):
        found.append(_entry('%s begins' % period.label, period.classes_start, period.classes_start,
                            'term-%s-begins' % period.code, period.code))
        found.append(_entry('%s ends' % period.label, period.classes_end, period.classes_end,
                            'term-%s-ends' % period.code, period.code))
        after = rows[i + 1] if i + 1 < len(rows) else None
        if after is None:
            continue
        gap_first, gap_last = period.classes_end + DAY, after.classes_start - DAY
        name = BREAKS.get((period.term, after.term)) if _follows((period.term, period.year), (after.term, after.year)) else None
        if name and gap_first <= gap_last and gap_last - gap_first < LONGEST_BREAK:
            found.append(_entry(name, gap_first, gap_last, 'term-%s-break' % period.code, ''))
    return [entry for entry in found if (first is None or entry.end > _date(first))
            and (last is None or entry.start <= _date(last))]


def _date(moment):
    if isinstance(moment, datetime.datetime):
        return timezone.localtime(moment).date()
    return moment


def _entry(name, first, last, guid, about):
    """An all-day calendar entry. Like a calendar note, its end is the day after its last day."""
    from events.entries import Entry
    return Entry(name, first, last + DAY, '', guid, '', about=about, cal_kind='academic')
