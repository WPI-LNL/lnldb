"""Terms read from a file or from pasted text, for the admin's *Import terms* page (``TermAdmin.import_view``).

WPI publishes no calendar file, only a web page a year (``wpi.edu/academics/calendar/26-27``), so the text of that page,
copied and pasted, is read as well as three kinds of file:

- iCal (``.ics``): a term's first and last day as two events, or one event over the whole term.
- JSON: a list of rows with the columns of ``events/data/wpi_terms.csv`` (``term``, ``year``, ``classes_start``,
  ``classes_end``).
- CSV with those columns.

Nothing is saved here. The command ``load_terms`` reads the repository's own file and doesn't use this.
"""
import csv
import datetime
import json
import re
from collections import namedtuple

from django.utils import timezone

#: One term as it was read.
Row = namedtuple('Row', 'term year start end')
COLUMNS = ('term', 'year', 'classes_start', 'classes_end')

#: A term by any of its names. WPI calls the E-Terms Summer Session I and II.
_TERM = r'(?:(?P<letter>[a-d])[- ]?term|e(?:[- ]?term)?[- ]?(?P<e>[12])(?:[- ]?term)?|summer session (?P<session>ii?|[12]))'
_ALSO = r'(?: and full summer)?(?: (?:classes|courses))?'
#: The whole of a line, so "Last day of Add/Drop for A-Term" isn't one.
_FIRST = re.compile(r'(?:first day of (?:classes (?:for|of|in) )?%s%s)' % (_TERM, _ALSO))
_BEGINS = re.compile(r'%s%s (?:begins?|starts?)' % (_TERM, _ALSO))
_LAST = re.compile(r'(?:last day of (?:classes (?:for|of|in) )?%s%s)' % (_TERM, _ALSO))
_ENDS = re.compile(r'%s%s ends?' % (_TERM, _ALSO))
_WHOLE = re.compile(_TERM)
_SEASON = re.compile(r'(?:fall|spring|summer|winter) (\d{4})', re.I)
_DAY = re.compile(r'(\d{1,2})(?:\s+(.*))?')
_MONTHS = {datetime.date(2000, month, 1).strftime('%B').lower(): month for month in range(1, 13)}
#: A last day further off than this belongs to another year's term.
_LONGEST = datetime.timedelta(days=120)


class CannotRead(ValueError):
    """What was given can't be read as terms. Its words are for the person who gave it."""


def _term_of(match):
    if match['letter']:
        return match['letter'].upper()
    return 'E%d' % {'i': 1, 'ii': 2, '1': 1, '2': 2}[match['e'] or match['session']]


def _side(words):
    """``(term, 'start' or 'end')`` for a line that says a term's classes start or end, else None."""
    words = ' '.join(re.sub(r'\([^)]*\)|[\[\]]', ' ', words).lower().split()).rstrip('.')
    for side, patterns in (('start', (_FIRST, _BEGINS)), ('end', (_LAST, _ENDS))):
        for pattern in patterns:
            match = pattern.fullmatch(words)
            if match:
                return _term_of(match), side
    return None


def _pair(found):
    """The rows for a list of ``(term, side, day)``: each first day with the next last day of the same term."""
    rows = []
    for term, start in sorted({(term, day) for term, side, day in found if side == 'start'}, key=lambda each: each[1]):
        ends = [day for other, side, day in found if (other, side) == (term, 'end') and start <= day <= start + _LONGEST]
        if not ends:
            raise CannotRead("%s-Term starts on %s, but its last day isn't there." % (term, start))
        rows.append(Row(term, start.year, start, min(ends)))
    return rows


def _from_page(text):
    """The text of WPI's calendar page: a season and year, a month, then the days, each with its lines after it."""
    year = month = day = None
    found = []
    for line in map(str.strip, text.splitlines()):
        season = _SEASON.fullmatch(line)
        numbered = _DAY.fullmatch(line)
        if season:
            year, month, day = int(season[1]), None, None
        elif line.lower() in _MONTHS:
            month, day = _MONTHS[line.lower()], None
        else:
            if numbered:
                day, line = int(numbered[1]), numbered[2] or ''
            what = _side(line)
            if what and year and month and day:
                try:
                    found.append((*what, datetime.date(year, month, day)))
                except ValueError:
                    raise CannotRead("%d/%d/%d isn't a date." % (month, day, year))
    return _pair(found)


def _from_ical(text):
    import icalendar
    try:
        events = icalendar.Calendar.from_ical(text).walk('VEVENT')
        found, rows = [], []
        for event in events:
            if 'SUMMARY' not in event or 'DTSTART' not in event:
                continue
            words = str(event['SUMMARY'])
            first = event.decoded('DTSTART')
            last = event.decoded('DTEND', first)
            if isinstance(first, datetime.datetime):
                first, last = (timezone.localtime(day).date() if timezone.is_aware(day) else day.date()
                               for day in (first, last))
            elif last > first:
                last -= datetime.timedelta(days=1)  # an all-day event ends the day after its last
            what, whole = _side(words), _WHOLE.fullmatch(words.strip().lower())
            if what:
                found.append((*what, first))
            elif whole and last > first:
                rows.append(Row(_term_of(whole), first.year, first, last))
    except CannotRead:
        raise
    except (ValueError, TypeError, AttributeError, IndexError, KeyError):
        raise CannotRead("That iCal file can't be read.")
    return rows + _pair(found)


def _from_columns(rows):
    """Rows with the four columns, from JSON or CSV."""
    from .models import Term
    read = []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or any(not row.get(name) for name in COLUMNS):
            raise CannotRead("Row %d needs %s." % (number, ', '.join(COLUMNS)))
        term = str(row['term']).strip().upper()
        if term not in dict(Term.LETTERS):
            raise CannotRead("Row %d: the term is one of %s." % (number, ', '.join(dict(Term.LETTERS))))
        try:
            read.append(Row(term, int(str(row['year'])), *(datetime.date.fromisoformat(str(row[name]).strip())
                                                    for name in COLUMNS[2:])))
        except ValueError:
            raise CannotRead("Row %d: write the year as 2027 and dates as 2027-01-13." % number)
    return read


def read(text):
    """The terms in ``text``, in order of their dates. Raises ``CannotRead`` when there are none, or one is in it twice."""
    text = text.lstrip('\ufeff').strip()
    if text.startswith('BEGIN:VCALENDAR'):
        rows = _from_ical(text)
    elif text[:1] in ('[', '{'):
        try:
            rows = json.loads(text)
        except ValueError:
            raise CannotRead("That JSON can't be read.")
        rows = _from_columns(rows if isinstance(rows, list) else [rows])
    elif 'classes_start' in text.partition('\n')[0]:
        rows = _from_columns(csv.DictReader(text.splitlines()))
    else:
        rows = _from_page(text)
    if not rows:
        raise CannotRead("No terms were found in that.")
    if len({row[:2] for row in rows}) != len(rows):
        raise CannotRead("A term is in there twice.")
    return sorted(rows, key=lambda row: row.start)


def as_json(rows):
    """The rows as text that ``read`` reads back."""
    return json.dumps([dict(zip(COLUMNS, (row.term, row.year, str(row.start), str(row.end)))) for row in rows])
