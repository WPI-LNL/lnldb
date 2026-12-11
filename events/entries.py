"""What goes on a calendar, for whoever is looking: events, their occurrences, meetings, office hours and calendar notes.
Every feed and every calendar on the site is drawn from here (``events/cal.py``), so they can't disagree about what counts.

Each entry has the ``cal_*`` methods. There are four audiences:

- ``for_everyone``: no sign-in. Public events, their shown occurrences, meetings and public notes.
- ``for_members``: every event a member finds in a list that LNL is doing, meetings and notes.
- ``for_exec``: the same with events still being decided and ones kept hidden, for who may see those.
- ``my_calls``: where one person is expected, from when to when.

Office hours are apart (``hours``): there are several every day of every week, and they would bury the rest.
"""
import datetime
from dataclasses import dataclass

from django.urls import reverse
from django.utils import timezone

from events.models import BaseEvent, CalendarNote, CrewSignup, EventOccurrence, OfficeHour, Position, get_host
from events.states import AGREED, LOCKED, OFF, State
from events.visibility import Visibility, public, visible_to

#: How far ahead a feed lists office hours, which have no end date.
OFFICE_HOURS_AHEAD = datetime.timedelta(weeks=8)
#: How far back a personal feed goes.
BACK = datetime.timedelta(days=60)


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
    css: str = 'cal-status-other'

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
    """Events and the occurrences of them that show on calendars."""
    ids = list(events.values_list('pk', flat=True))
    return [*events.select_related('location__building').prefetch_related('org', 'positions__role', 'positions__person')
            .order_by('datetime_start'),
            *EventOccurrence.objects.filter(event__in=ids, display_on_cal=True).select_related('event', 'location')
            .order_by('start')]


def meetings(first=None):
    from meetings.models import Meeting
    found = Meeting.objects.select_related('meeting_type', 'location').order_by('datetime')
    return list(found.filter(datetime__date__gte=first) if first else found)


def office_hours(first, last):
    """Each weekly slot on every day it falls between two dates."""
    found = []
    for slot in OfficeHour.objects.select_related('officer', 'location'):
        # A slot's days start from Sunday, and Python's from Monday
        day = first + datetime.timedelta(days=(slot.day - 1 - first.weekday()) % 7)
        while day <= last:
            start, end = (timezone.make_aware(datetime.datetime.combine(day, moment))
                          for moment in (slot.hour_start, slot.hour_end))
            found.append(Entry('Office hours: %s' % slot.officer.get_full_name(), start, end, str(slot.location),
                               'officehour%d-%s' % (slot.pk, day), '/'))
            day += datetime.timedelta(days=7)
    return found


def for_everyone(occurrences=True):
    events = public(BaseEvent.objects.exclude(state__in=LOCKED))
    found = with_occurrences(events) if occurrences else list(events.order_by('datetime_start'))
    return [*found, *CalendarNote.objects.filter(audience=Visibility.PUBLIC), *meetings()]


def hours(user, first=None, last=None):
    """Office hours, for anyone who can see events."""
    if not user.has_perm('events.view_events'):
        return []
    return office_hours(first or timezone.localdate(), last or timezone.localdate() + OFFICE_HOURS_AHEAD)


def _for_signed_in(user, events, first):
    first = first or timezone.localdate() - BACK
    events = visible_to(user, events).filter(datetime_end__date__gte=first)
    notes = CalendarNote.for_user(user).filter(end__gte=first)
    sees_meetings = user.has_perm('meetings.list_mtgs')
    return [*with_occurrences(events), *notes, *(meetings(first) if sees_meetings else [])]


def for_members(user, first=None):
    if not user.has_perm('events.view_events'):
        return []
    events = BaseEvent.objects.filter(state__in=AGREED, visibility__in=(Visibility.PUBLIC, Visibility.MEMBERS))
    return _for_signed_in(user, events, first)


def for_exec(user, first=None):
    if not (user.has_perm('events.view_events') and user.has_perm('events.approve_event')):
        return []
    return _for_signed_in(user, BaseEvent.objects.exclude(state__in=OFF), first)


def my_calls(user):
    """A person's positions and sign-ups on events that are going ahead."""
    going = dict(event__state__in=(State.CONFIRMED, State.HAPPENED), event__datetime_end__gte=timezone.now() - BACK)
    found, working = [], set()
    for position in Position.objects.filter(person=user, **going).select_related('event__location', 'role') \
            .prefetch_related('occurrences'):
        event, parts = position.event, list(position.occurrences.all())
        working.add(event.pk)
        start = position.call_time or min([part.start for part in parts] or [event.datetime_start])
        found.append(Entry('%s: %s' % (position.role, event.event_name), start,
                           max([part.end for part in parts] or [event.datetime_end]), str(event.location),
                           'position%d' % position.pk, reverse('events:detail', args=[event.pk]), position.note,
                           'cal-status-confirmed'))
    for signup in CrewSignup.objects.filter(person=user, **going).exclude(event__in=working) \
            .select_related('event__location').prefetch_related('occurrences'):
        event, parts = signup.event, list(signup.occurrences.all())
        found.append(Entry('Coming to %s' % event.event_name, min([part.start for part in parts] or [event.datetime_start]),
                           max([part.end for part in parts] or [event.datetime_end]), str(event.location),
                           'signup%d' % signup.pk, reverse('events:detail', args=[event.pk]), signup.note,
                           'cal-status-confirmed'))
    return found
