"""What goes on a calendar, for whoever is looking: events, their occurrences, meetings, office hours and calendar notes.
Every feed and every calendar on the site is drawn from here (``events/cal.py``), so they can't disagree about what counts.

Each entry has the ``cal_*`` methods. WPI's terms and the breaks between them (``events/terms.py``) are on the site's
calendars, as they are public dates. There are three audiences:

- ``for_feed``: the one ``.ics`` feed (``cal.EventFeed``), which has no sign-in, as on production: confirmed events
  members can see, their shown occurrences and every meeting, a year back, and nothing else (``docs/plans/
  calendar-feed.md``). An event stays once it has been billed and closed, so it doesn't vanish from a subscriber's
  calendar days after it happened; one called off leaves it.
- ``for_members``: every event shown to members, meetings and notes. That takes in one LNL isn't doing but keeps on the
  calendar, one an officer showed early, and one that was canceled, marked as canceled. A declined one is left out.
- ``for_exec``: the same with events still being decided and ones kept hidden, for who may see those.

Office hours are apart (``hours``): there are several every day of every week, and they would bury the rest.
"""
import datetime
from dataclasses import dataclass

from django.db.models import Q
from django.utils import timezone

from data.dates import day_end, midnight
from events import office_hours as officehours, terms
from events.models import BaseEvent, CalendarNote, EventKind, EventOccurrence, get_host, with_bills
from events.states import OFF, UNDECIDED, State
from events.visibility import LISTED, visible_to

#: How far ahead office hours are drawn when no last day is asked for, as they have no end date.
OFFICE_HOURS_AHEAD = datetime.timedelta(weeks=8)
#: How far back a signed-in calendar goes, and the feed.
BACK, FEED_BACK = datetime.timedelta(days=60), datetime.timedelta(days=365)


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
    its clients, crew and bills already fetched, so drawing it, color and all, asks the database nothing more. Each event
    says how many of its occurrences show (``parts_shown``)."""
    found = list(with_bills(events).select_related('location__building')
                 .prefetch_related('org', 'positions__areas__category', 'positions__person').order_by('datetime_start'))
    by_pk = {event.pk: event for event in found}
    parts = list(EventOccurrence.objects.filter(event__in=list(by_pk), display_on_cal=True).select_related('location')
                 .order_by('start'))
    for event in found:
        event.parts_shown = 0
    for part in parts:
        part.event = by_pk[part.event_id]
        part.event.parts_shown += 1
    return [*found, *parts]


def meetings(first=None, last=None, public=False):
    """Meetings from the day ``first`` to the day ``last``, either left open if None. ``public`` keeps to the types on
    the public calendar (``MeetingType.public_calendar``)."""
    from meetings.models import Meeting
    found = Meeting.objects.select_related('meeting_type', 'location').order_by('datetime')
    if public:
        found = found.filter(meeting_type__public_calendar=True)
    if first:
        found = found.filter(datetime__gte=midnight(first))
    if last:
        found = found.filter(datetime__lt=day_end(last))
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


def for_feed():
    """The feed anyone can subscribe to: the events and meetings from ``FEED_BACK`` ago on, without what isn't settled
    yet, was called off, is a test or was only billed for being canceled."""
    first = timezone.localdate() - FEED_BACK
    events = (BaseEvent.objects.filter(visibility__in=LISTED, datetime_end__gte=midnight(first), costs_billed=False)
              .exclude(state__in=(*UNDECIDED, *OFF)).exclude(kind__purpose=EventKind.Purpose.TEST))
    return [*with_occurrences(events), *meetings(first)]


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
    on = Q(datetime_end__gte=midnight(first))
    parts = EventOccurrence.objects.filter(display_on_cal=True, end__gte=midnight(first))
    if last:
        on &= Q(datetime_start__lt=day_end(last))
        parts = parts.filter(start__lt=day_end(last))
    # A setup or strike in another month than its event brings the event with it
    events = visible_to(user, events).filter(on | Q(pk__in=parts.values('event')))
    return [*with_occurrences(events), *around(user, first, last)]


def for_members(user, first=None, last=None):
    """``first`` and ``last`` are the days a calendar shows: ``BACK`` ago, and no end, if left out."""
    if not user.has_perm('events.view_events'):
        return []
    return _for_signed_in(user, BaseEvent.objects.filter(visibility__in=LISTED).exclude(state=State.DECLINED), first, last)


def for_exec(user, first=None, last=None):
    """``for_members`` with the events still being decided too, for those who confirm them."""
    if not (user.has_perm('events.view_events') and user.has_perm('events.approve_event')):
        return []
    # A request that was called off before anyone else could see it is only clutter.
    events = BaseEvent.objects.exclude(state=State.DECLINED).exclude(Q(state=State.CANCELLED) & ~Q(visibility__in=LISTED))
    return _for_signed_in(user, events, first, last)

