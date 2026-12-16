"""Each term's weekly meetings: when and where the General Body Meeting, Exec and any other type are held, set on the
Secretary page (``accounts/secretary.py``) as soon as a room is booked.

Rooms are booked a term or two ahead (A and B-Term's over the summer, C and D-Term's during B-Term), so
``rooms_to_book`` warns about any A to D-Term starting within ``BOOK_AHEAD`` that has a public meeting type with no
day, time or room yet, and about terms that haven't been typed in that far ahead. A type is public when it has a public
name (``MeetingType.public_name``); the club's website and the welcome email show only those.
"""
import datetime
from dataclasses import dataclass, field

from django.utils import timezone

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
    meetings = TermMeeting.objects.filter(term__in=rows).select_related('meeting_type', 'location', 'location__building')
    by_term = {}
    for meeting in meetings:
        by_term.setdefault(meeting.term_id, []).append(meeting)
    public = list(public_types())
    periods = {period.code: period for period in terms.periods()}
    cards = []
    for term in rows:
        mine = by_term.get(term.pk, [])
        have = {meeting.meeting_type_id for meeting in mine}
        unset = [kind for kind in public if kind.pk not in have] if term.term in terms.TEACHING else []
        period = periods.get(term.code)
        first, last = (period.first, period.last) if period else (term.classes_start, term.classes_end)
        notes = CalendarNote.objects.filter(start__lte=last, end__gte=first)
        cards.append(TermCard(term, mine, unset, list(notes)))
    return cards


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
