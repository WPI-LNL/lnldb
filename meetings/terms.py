"""Each term's weekly meetings: when and where the General Body Meeting, Exec and any other type are held, set on the
Secretary page (``accounts/secretary.py``) as soon as a room is booked.

Rooms are booked a term or two ahead (A and B-Term's over the summer, C and D-Term's during B-Term), so
``rooms_to_book`` warns about any A to D-Term starting within ``BOOK_AHEAD`` that has a public meeting type with no
day, time or room yet, and about terms that haven't been typed in that far ahead. A type is public when it has a public
name (``MeetingType.public_name``); the club's website and the welcome email show only those.
"""
import datetime
from dataclasses import dataclass, field

from django.db.models import Count
from django.utils import timezone

from data.dates import midnight
from events import terms

#: How far ahead a term's rooms should be booked: far enough to cover A and B-Term from the start of summer, and C and
#: D-Term from the start of B-Term.
BOOK_AHEAD = datetime.timedelta(days=183)


def public_types():
    """The meeting types the public is told about, in their public order."""
    from meetings.models import MeetingType
    return MeetingType.objects.filter(archived=False).exclude(public_name='').order_by('public_order', 'name')


@dataclass
class TermCard:
    """One term on the Secretary page: its row, its meetings, the public types with no meeting set at all (A to D-Term
    only), and the calendar notes in the days it counts."""
    term: object
    meetings: list = field(default_factory=list)
    unset: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def teaching(self):
        return self.term.term in terms.TEACHING


def year_cards(year):
    """A ``TermCard`` for each term of the academic year starting in ``year``, in order."""
    from events.models import CalendarNote
    from meetings.models import TermMeeting
    rows = list(terms.terms_of_year(year).order_by('classes_start'))
    meetings = TermMeeting.objects.filter(term__in=rows).select_related('meeting_type', 'location', 'location__building') \
        .annotate(made_count=Count('made'))
    by_pk = {term.pk: term for term in rows}
    by_term = {}
    for meeting in meetings:
        meeting.term = by_pk[meeting.term_id]  # days_of reads it: the row loaded above, not a query for each meeting
        meeting.week_count = len(days_of(meeting))
        by_term.setdefault(meeting.term_id, []).append(meeting)
    public = list(public_types())
    periods = {period.code: period for period in terms.periods()}
    spans = {}  # the days each term counts
    for term in rows:
        period = periods.get(term.code)
        spans[term.pk] = (period.first, period.last) if period else (term.classes_start, term.classes_end)
    # The year's notes in one query, in their own order, then shared out by the days each term counts
    notes = list(CalendarNote.objects.filter(start__lte=max(last for first, last in spans.values()),
                                             end__gte=min(first for first, last in spans.values()))) if rows else []
    cards = []
    for term in rows:
        mine = by_term.get(term.pk, [])
        have = {meeting.meeting_type_id for meeting in mine}
        unset = [kind for kind in public if kind.pk not in have] if term.term in terms.TEACHING else []
        first, last = spans[term.pk]
        cards.append(TermCard(term, mine, unset, [note for note in notes if note.start <= last and note.end >= first]))
    return cards


def public_meetings(term=None):
    """The weekly meetings the public is told about in ``term``, or the term now (``events.terms.term_now``): the
    rows of the public types, in their public order. The club's website (through the API) and the welcome email show
    these. Empty when there is no term or nothing is set."""
    from meetings.models import TermMeeting
    term = term or terms.term_now()
    if term is None:
        return []
    return list(TermMeeting.objects.filter(term=term, meeting_type__in=public_types())
                .select_related('term', 'meeting_type', 'location', 'location__building')
                .order_by('meeting_type__public_order', 'meeting_type__name'))


def default_year(day=None):
    """The academic year the Secretary page opens on: that of the term now, or the one the day falls in."""
    day = day or timezone.localdate()
    now = terms.term_now(day)
    if now is not None:
        return terms.academic_year(now)
    return day.year if day.month >= 7 else day.year - 1


@dataclass
class ToBook:
    """A term whose rooms need booking: the term and the public meeting types it has no room for."""
    term: object
    missing: list

    @property
    def year(self):
        """The academic year the term is in, for a link to it on the Secretary page."""
        return terms.academic_year(self.term)


def rooms_to_book(day=None):
    """``(to_book, typed_in_to)``. ``to_book`` is a ``ToBook`` for each A to D-Term with classes between ``day`` and
    ``BOOK_AHEAD`` on that has a public meeting type with no row or no room. ``typed_in_to`` is the last day of classes
    of the last term typed in, when that is before ``BOOK_AHEAD`` on, so the Secretary knows to add the next year's
    terms first; else None. With no terms at all, it is ``day`` itself."""
    from events.models import Term
    from meetings.models import TermMeeting
    day = day or timezone.localdate()
    horizon = day + BOOK_AHEAD
    public = list(public_types())
    soon = list(Term.objects.filter(term__in=terms.TEACHING, classes_end__gte=day, classes_start__lte=horizon)
                .order_by('classes_start'))
    booked = set(TermMeeting.objects.filter(term__in=soon, location__isnull=False)
                 .values_list('term_id', 'meeting_type_id'))
    to_book = []
    for term in soon:
        missing = [kind for kind in public if (term.pk, kind.pk) not in booked]
        if missing:
            to_book.append(ToBook(term, missing))
    last = Term.objects.order_by('-classes_end').values_list('classes_end', flat=True).first()
    if last is None:
        return to_book, day
    return to_book, last if last < horizon else None


def earlier_with_meetings(term):
    """The most recent term before ``term`` with any weekly meetings set, to copy them from, or None."""
    from events.models import Term
    return Term.objects.filter(classes_start__lt=term.classes_start, meetings__isnull=False) \
        .order_by('-classes_start').distinct().first()


# Making a term's weekly meetings in bulk, and moving them when the row changes.

def days_of(row, first=None, last=None):
    """Every date of the row's weekday from its term's first day of classes to its last, or between ``first`` and
    ``last`` within them."""
    first = max(first or row.term.classes_start, row.term.classes_start)
    last = min(last or row.term.classes_end, row.term.classes_end)
    # A row's days start from Sunday, and Python's from Monday
    day = first + datetime.timedelta(days=(row.day - 1 - first.weekday()) % 7)
    out = []
    while day <= last:
        out.append(day)
        day += datetime.timedelta(days=7)
    return out


@dataclass
class Week:
    """One date a term's weekly meeting would be made on, for the preview: the calendar notes on that day, the meeting
    of that type already on it (left alone), and whether it is past."""
    day: datetime.date
    notes: list
    already: object = None
    past: bool = False

    @property
    def ticked(self):
        """Ticked to start with: not past and not already there. A day with a note stays ticked: the Secretary decides."""
        return not self.past and self.already is None


def weeks(row, today=None):
    """A ``Week`` for each date of the row's term on its weekday."""
    from events.models import CalendarNote
    from meetings.models import Meeting
    today = today or timezone.localdate()
    days = days_of(row)
    if not days:
        return []
    notes = list(CalendarNote.objects.filter(start__lte=days[-1], end__gte=days[0]))
    existing = {}
    for meeting in Meeting.objects.filter(meeting_type=row.meeting_type, datetime__gte=midnight(days[0]),
                                          datetime__lt=midnight(days[-1] + datetime.timedelta(days=1))):
        existing.setdefault(timezone.localtime(meeting.datetime).date(), meeting)
    return [Week(day, [note for note in notes if note.start <= day <= note.end], existing.get(day), day < today)
            for day in days]


def start_of(row, day):
    """The aware start of the row's meeting on ``day``."""
    return timezone.make_aware(datetime.datetime.combine(day, row.start))


def length_of(row):
    """How long the row's meeting is."""
    return datetime.datetime.combine(datetime.date.min, row.end) - datetime.datetime.combine(datetime.date.min, row.start)


def make(row, days):
    """Make the row's meeting on each of ``days``, all in one transaction, and return them in order. A day that already
    has a meeting of that type is skipped, so sending the page twice makes nothing twice."""
    from django.db import transaction

    from meetings.models import Meeting, TermMeeting
    made = []
    with transaction.atomic():
        TermMeeting.objects.select_for_update().get(pk=row.pk)  # a second click waits here, then finds them made
        taken = {week.day for week in weeks(row, today=datetime.date.min) if week.already is not None}
        for day in sorted(set(days) - taken):
            made.append(Meeting.objects.create(
                meeting_type=row.meeting_type, location=row.location, datetime=start_of(row, day),
                duration=length_of(row), term_meeting=row))
    return made


def snapshot(row):
    """What a change to the row is compared against: its day, times and room, as plain values a session can keep."""
    return {'day': row.day, 'start': row.start.strftime('%H:%M'), 'end': row.end.strftime('%H:%M'),
            'location': row.location_id}


def moved(before, row):
    """Whether the row's day, times or room differ from ``before`` (a ``snapshot``)."""
    return before != snapshot(row)


@dataclass
class Moves:
    """What changing a row does to the meetings made from it: those still as the row was (``to_move``, each with its new
    start), and those that stay (``left``): changed by hand, or whose new start is past or outside the term. Only
    meetings yet to start are counted."""
    row: object
    to_move: list
    left: list


def moves(row, before, now=None):
    """The ``Moves`` for changing ``row`` from ``before`` (a ``snapshot``) to how it is now. A meeting is still as the
    row was when its weekday, start, length and room all match ``before``; it moves to the same week's new weekday at
    the new times and room, unless that is already past or a new day outside the term's days of classes."""
    now = now or timezone.now()
    old_start = datetime.datetime.strptime(before['start'], '%H:%M').time()
    old_end = datetime.datetime.strptime(before['end'], '%H:%M').time()
    old_length = datetime.datetime.combine(datetime.date.min, old_end) - \
        datetime.datetime.combine(datetime.date.min, old_start)
    to_move, left = [], []
    for meeting in row.made.filter(datetime__gte=now).select_related('location').order_by('datetime'):
        local = timezone.localtime(meeting.datetime)
        as_was = ((local.weekday() + 1) % 7 == before['day'] and local.time().replace(second=0, microsecond=0) ==
                  old_start and meeting.duration == old_length and meeting.location_id == before['location'])
        day = local.date() + datetime.timedelta(days=row.day - before['day'])
        in_term = day == local.date() or row.term.classes_start <= day <= row.term.classes_end
        if as_was and start_of(row, day) >= now and in_term:
            to_move.append((meeting, start_of(row, day)))
        else:
            left.append(meeting)
    return Moves(row, to_move, left)


def move(found):
    """Move the meetings in ``found.to_move`` (a ``Moves``) to the row's new day, times and room. Returns them."""
    from django.db import transaction

    from meetings.notices import nudge_again
    row, done = found.row, []
    with transaction.atomic():
        for meeting, start in found.to_move:
            meeting.datetime, meeting.duration, meeting.location = start, length_of(row), row.location
            nudge_again(meeting)
            meeting.save()
            done.append(meeting)
    return done
