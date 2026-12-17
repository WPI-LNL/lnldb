"""What goes on a calendar, for whoever is looking: events, their occurrences, meetings, office hours and calendar notes.
Every feed and every calendar on the site is drawn from here (``events/cal.py``), so they can't disagree about what counts.

Each entry has the ``cal_*`` methods. WPI's terms and the breaks between them (``events/terms.py``) are on every one of
them, as they are public dates. There are four audiences:

- ``for_everyone``: no sign-in. Public events, their shown occurrences, the meetings of types on the public calendar
  and public notes, a year back. An event stays
  once it has been billed and closed, so it doesn't vanish from a subscriber's calendar days after it happened.
- ``for_members``: every event shown to members, meetings and notes. That takes in one LNL isn't doing but keeps on the
  calendar, one an officer showed early, and one that was called off, marked as cancelled.
- ``for_exec``: the same with events still being decided and ones kept hidden, for who may see those.
- ``my_calls``: where one person is expected, from when to when (``events.crew.calls_of``).

Office hours are apart (``hours``): there are several every day of every week, and they would bury the rest.
"""
import datetime
from dataclasses import dataclass

from django.db.models import Q
from django.utils import timezone

from events import office_hours as officehours, terms
from events.crew import calls_of
from events.models import BaseEvent, CalendarNote, EventOccurrence, get_host, with_bills
from events.states import State
from events.visibility import LISTED, Visibility, public, visible_to

#: How far ahead a feed lists office hours, which have no end date.
OFFICE_HOURS_AHEAD = datetime.timedelta(weeks=8)
#: How far back a personal feed goes, and the public one.
BACK, PUBLIC_BACK = datetime.timedelta(days=60), datetime.timedelta(days=365)
DAY = datetime.timedelta(days=1)


@dataclass
class Entry:
    """Something on a calendar that isn't a row with ``cal_*`` methods of its own."""
    name: str
    start: datetime.datetime
    end: datetime.datetime
    place: str
    guid: str
    path: str
    about: str = ''
    cal_kind: str = ''  # which of cal.KINDS, for the site's calendars

    def cal_name(self):
        return self.name

    def cal_desc(self):
        return self.about

    def cal_location(self):
        return self.place

    def cal_start(self):
        return self.start

    def cal_end(self):
        return self.end

    def cal_link(self):
        return get_host() + self.path

    def cal_guid(self):
        return self.guid + '@lnldb'


def with_occurrences(events):
    """Events and the occurrences of them that show on calendars. Each occurrence holds the same event as the list, with
    its clients, crew and bills already fetched, so drawing it, colour and all, asks the database nothing more."""
    found = list(with_bills(events).select_related('location__building')
                 .prefetch_related('org', 'positions__areas__category', 'positions__person').order_by('datetime_start'))
    by_pk = {event.pk: event for event in found}
    parts = list(EventOccurrence.objects.filter(event__in=list(by_pk), display_on_cal=True).select_related('location')
                 .order_by('start'))
    for part in parts:
        part.event = by_pk[part.event_id]
    return [*found, *parts]


def _midnight(day):
    """The start of a day where LNL is. Comparing a time with it, rather than taking the date of every row, lets the
    database use its index."""
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time()))


def meetings(first=None, last=None, public=False):
    """Meetings from the day ``first`` to the day ``last``, either left open if None. ``public`` keeps to the types on
    the public calendar (``MeetingType.public_calendar``)."""
    from meetings.models import Meeting
    found = Meeting.objects.select_related('meeting_type', 'location').order_by('datetime')
    if public:
        found = found.filter(meeting_type__public_calendar=True)
    if first:
        found = found.filter(datetime__gte=_midnight(first))
    if last:
        found = found.filter(datetime__lt=_midnight(last + DAY))
    return list(found)


def office_hours(first, last):
    """Each weekly slot of someone on exec, on every day of its term's classes between two dates."""
    found = []
    for slot, day in officehours.between(first, last):
        start, end = (timezone.make_aware(datetime.datetime.combine(day, moment))
                      for moment in (slot.hour_start, slot.hour_end))
        found.append(Entry('Office hours: %s' % slot.officer.get_full_name(), start, end, str(slot.location),
                           'officehour%d-%s' % (slot.pk, day), '/', cal_kind='hours'))
    return found


def for_everyone(occurrences=True):
    first = timezone.localdate() - PUBLIC_BACK
    events = public(BaseEvent.objects.filter(datetime_end__date__gte=first))
    found = with_occurrences(events) if occurrences else list(events.order_by('datetime_start'))
    return [*found, *CalendarNote.objects.filter(audience=Visibility.PUBLIC, end__gte=first), *terms.calendar_entries(first),
            *meetings(first, public=True)]


def hours(user, first=None, last=None):
    """Office hours, for anyone who can see events."""
    if not user.has_perm('events.view_events'):
        return []
    return office_hours(first or timezone.localdate(), last or timezone.localdate() + OFFICE_HOURS_AHEAD)


def around(user, first=None, last=None):
    """What a signed-in reader's calendar holds besides events, from ``first`` (``BACK`` ago if None) to ``last`` (no end
    if None): their calendar notes, WPI's terms and breaks, and meetings for who can list them."""
    first = first or timezone.localdate() - BACK
    notes = CalendarNote.for_user(user).filter(end__gte=first)
    if last:
        notes = notes.filter(start__lte=last)
    sees_meetings = user.has_perm('meetings.list_mtgs')
    return [*notes, *terms.calendar_entries(first, last), *(meetings(first, last) if sees_meetings else [])]


def _for_signed_in(user, events, first, last):
    first = first or timezone.localdate() - BACK
    events = visible_to(user, events).filter(datetime_end__gte=_midnight(first))
    if last:
        events = events.filter(datetime_start__lt=_midnight(last + DAY))
    return [*with_occurrences(events), *around(user, first, last)]


def for_members(user, first=None, last=None):
    """``first`` and ``last`` are the days a calendar shows; a feed leaves them out."""
    if not user.has_perm('events.view_events'):
        return []
    return _for_signed_in(user, BaseEvent.objects.filter(visibility__in=LISTED).exclude(state=State.DECLINED), first, last)


def for_exec(user, first=None, last=None):
    if not (user.has_perm('events.view_events') and user.has_perm('events.approve_event')):
        return []
    # A request that was called off before anyone else could see it is only clutter.
    events = BaseEvent.objects.exclude(state=State.DECLINED).exclude(Q(state=State.CANCELLED) & ~Q(visibility__in=LISTED))
    return _for_signed_in(user, events, first, last)


def my_calls(user):
    """Where one person is expected (``events.crew.calls_of``), as calendar entries."""
    found = []
    for call in calls_of(user, timezone.now() - BACK):
        start, end = call.start, call.end
        if call.event.time_unknown and not call.called:
            start, end = call.event.cal_start(), call.event.cal_end()  # only the day is known
        found.append(Entry('%s %s' % ('Coming to' if call.signed_up else call.job + ':', call.event.event_name), start, end,
                           str(call.event.location), call.key, call.event.get_absolute_url(), call.note))
    return found
