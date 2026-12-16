"""Calendars: subscribable feeds, the JSON the site's calendar views draw, and calendar invites.

- **Feeds** (``.ics`` URLs people subscribe to in a calendar app). The public ones are ``EventFeed`` and
  ``LightEventFeed`` (no occurrences); ``FullEventFeed`` is an old address that gives the same as ``EventFeed``.
  ``PersonalFeed`` is each person's own address for their calls, the members' calendar or exec's. A calendar app can't
  sign in, so its address has a key only they have, and what it gives follows their permissions at the time. All are
  cached for 15 minutes.
- **JSON** the calendars draw: ``ListCalJsonView`` for the one beside each event list, ``EverythingCalJsonView`` for the
  Calendar page, and a public one with no login. Each entry says which of ``KINDS`` it is, and ``?show=`` picks the kinds
  a calendar sends (``offered`` and ``shown``).
- **Invites:** ``generate_ics`` writes a calendar file for given events and attendees, used by crew chief emails and
  meeting invites.

What goes on each is decided in ``events/entries.py``. Anything that goes on a calendar has the ``cal_*`` methods
(``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``, ``cal_location``, ``cal_link``, ``cal_guid``) and ``cal_kind``.
"""
import json
from urllib.parse import urlsplit

import icalendar

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.template.defaultfilters import slugify
from django.urls.base import reverse
from django.utils import timezone
import datetime
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.utils.html import conditional_escape
from django.views.generic.base import View
from django.views.decorators.cache import cache_page
from django_ical.views import ICalFeed


from accounts.models import UserPreferences
from events import entries, terms
from events.lists import LISTS
from events.models import (BaseEvent, CalendarNote, EventGroup, EventOccurrence, events_with_projection,
                           projection_filter)
from events.states import LOCKED
from events.visibility import Visibility, public, visible_to
from helpers.mixins import LoginRequiredMixin

JSON = 'application/json'

#: What can be on the site's calendars (each entry's ``cal_kind``), in the order a calendar's Show filter lists them,
#: with its words.
KINDS = {'event': 'Events', 'part': 'Event parts', 'meeting': 'Meetings', 'hours': 'Office hours',
         'academic': 'Academic dates', 'note': 'Notes'}
#: Events still being decided and ones kept hidden. Not a kind, but chosen beside them, on the Calendar page, by exec.
UNDECIDED = 'undecided'
#: Each calendar's kinds, and the ones it shows until the reader changes them. The public one keeps to what is public.
CALENDARS = {
    'everything': (tuple(KINDS), {'event', 'part', 'meeting', 'academic', 'note'}),
    'list': (tuple(KINDS), {'event', 'part', 'academic', 'note'}),
    'public': (('event', 'part', 'academic', 'note'), {'event', 'part', 'academic', 'note'}),
}


def offered(user, which):
    """A calendar's Show filter for one reader: ``(kind, words, on at first)`` for each kind they may see there."""
    kinds, first = CALENDARS[which]
    found = [(kind, KINDS[kind], kind in first) for kind in kinds
             if kind != 'meeting' or user.has_perm('meetings.list_mtgs')]
    if which == 'everything' and user.has_perm('events.approve_event'):
        found.append((UNDECIDED, 'Undecided and hidden', False))
    return found


def shown(request, which):
    """The kinds a calendar's feed sends: those in ``?show=`` (none when it is empty), or else the calendar's first
    choice with the Calendar page's old ``?hours=1`` and ``?undecided=1``. Never one this reader isn't offered."""
    offer = {kind: on for kind, _, on in offered(request.user, which)}
    if 'show' in request.GET:
        asked = set(request.GET['show'].split(','))
    else:
        asked = {kind for kind, on in offer.items() if on} | {name for name in ('hours', UNDECIDED) if request.GET.get(name)}
    return asked & offer.keys()


def chips(request, which):
    """A calendar's Show filter as its page draws it (``partials/_calendar_show.html``): ``(kind, words, ticked)``, ticked
    as the page's address asks, the same way the feed reads it."""
    show = shown(request, which)
    return [(kind, words, kind in show) for kind, words, _ in offered(request.user, which)]


class BaseFeed(ICalFeed):
    """A calendar feed of anything with the ``cal_*`` methods. Subclasses choose the items."""
    product_id = '-//' + settings.ALLOWED_HOSTS[0] + ' //LNLDB//EN'
    timezone = 'UTC'
    file_name = "event.ics"

    @method_decorator(cache_page(15 * 60))
    def __call__(self, *args, **kwargs):
        return super(BaseFeed, self).__call__(*args, **kwargs)

    def item_title(self, item):
        return item.cal_name()

    def item_description(self, item):
        if item.cal_desc():
            return item.cal_desc()
        else:
            return ""

    def item_location(self, item):
        return item.cal_location()

    def item_guid(self, item):
        return item.cal_guid()

    def item_link(self, item):
        return item.cal_link()

    def item_start_datetime(self, item):
        return item.cal_start()

    def item_end_datetime(self, item):
        return item.cal_end()


class EventFeed(BaseFeed):
    """What anyone may see (``entries.for_everyone``)."""
    occurrences = True

    def items(self):
        return entries.for_everyone(self.occurrences)


class FullEventFeed(EventFeed):
    """An old address people are still subscribed to. It used to carry events nobody had approved yet, without asking
    who was reading; those are for officers only now, and officers see them on the site's calendars."""


class LightEventFeed(EventFeed):
    """The same without occurrences."""
    occurrences = False


class PersonalFeed(BaseFeed):
    """One person's own feed: ``calls``, ``members``, ``exec`` or ``hours``. A wrong key looks like an address that isn't there."""
    WHICH = {'calls': entries.my_calls, 'members': entries.for_members, 'exec': entries.for_exec,
             'hours': entries.hours}

    def get_object(self, request, user_id, key, which):
        prefs = UserPreferences.objects.filter(user=user_id, user__is_active=True).select_related('user').first()
        if prefs is None or not prefs.calendar_key or not constant_time_compare(key, prefs.calendar_key):
            raise Http404
        return prefs.user, which

    def items(self, found):
        user, which = found
        return self.WHICH[which](user)


class ListCalJsonView(LoginRequiredMixin, View):
    """The calendar beside one of the event lists (``events/lists.py``): the same events the list holds that the person may
    see, and their parts, with the projection choice (``hide``, ``only`` or ``show``), in the dates the calendar asks for;
    then the calendar notes, academic dates, and meetings and office hours if asked for."""
    http_method_names = ['get']

    def get(self, request, status):
        which = LISTS.get(status)
        if which is None:
            raise Http404
        if not request.user.has_perm(which.perm):
            raise PermissionDenied
        show = shown(request, 'list')
        events = projection_filter(visible_to(request.user, which.events()),
                                   request.GET.get('projection') or request.COOKIES.get('projection'))
        first, last = asked_for(request)
        found = entries.with_occurrences(_between(events, first, last)) + terms.calendar_entries(first, last)
        if 'meeting' in show:
            found += [meeting for meeting in entries.meetings(first and _day(first))
                      if last is None or meeting.cal_start() <= last]
        if 'hours' in show:
            found += entries.hours(request.user, first and _day(first), last and _day(last))
        notes = _note_fields(CalendarNote.for_user(request.user), first, last,
                             editable=request.user.has_perm('events.change_calendarnote')) if 'note' in show else []
        response = HttpResponse(json.dumps(_fields(_only(found, show)) + notes), content_type=JSON)
        if request.GET.get('projection') and request.GET['projection'] != request.COOKIES.get('projection'):
            response.set_cookie('projection', request.GET['projection'])
        return response


class PublicFacingCalJsonView(View):
    """The public calendar: Public events that haven't ended and their parts shown on calendars, academic dates and public
    calendar notes. No login."""
    http_method_names = ['get']

    def get(self, request, *args, **kwargs):
        show = shown(request, 'public')
        events = public(BaseEvent.objects.filter(datetime_end__gte=timezone.now()).exclude(state__in=LOCKED))
        first, last = asked_for(request)
        found = entries.with_occurrences(_between(events, first, last)) + terms.calendar_entries(first, last)
        notes = CalendarNote.objects.filter(audience=Visibility.PUBLIC)
        return HttpResponse(json.dumps(
            _fields(_only(found, show), escaped=True) + (_note_fields(notes, first, last) if 'note' in show else [])),
            content_type=JSON)


class EverythingCalJsonView(LoginRequiredMixin, View):
    """Everything on one calendar: what LNL is doing, meetings, academic dates and notes, and office hours and events still
    being decided (for exec) if asked for. The partition switch (``?projection=`` or the remembered choice) narrows the
    events and their parts and leaves the rest."""
    http_method_names = ['get']

    def get(self, request):
        if not request.user.has_perm('events.view_events'):
            raise PermissionDenied
        show = shown(request, 'everything')
        first, last = (moment and _day(moment) for moment in asked_for(request))
        which = entries.for_exec if UNDECIDED in show else entries.for_members
        found = [entry for entry in which(request.user, first) if last is None or _day(entry.cal_start()) <= last]
        if 'hours' in show:
            found += entries.hours(request.user, first, last)
        found = _side(_only(found, show), request.GET.get('projection') or request.COOKIES.get('projection'))
        return HttpResponse(json.dumps(_fields(found, edit_notes=request.user.has_perm('events.change_calendarnote'))),
                            content_type=JSON)


def _only(found, show):
    """The entries of the kinds asked for."""
    return [entry for entry in found if entry.cal_kind in show]


def _event_of(entry):
    """The id of the event an entry is or is a part of, or None."""
    return entry.pk if isinstance(entry, BaseEvent) else entry.event_id if isinstance(entry, EventOccurrence) else None


def _side(found, choice):
    """The entries left by the partition switch (``projection_filter``): events and parts only on the chosen side."""
    ids = {_event_of(entry) for entry in found} - {None}
    if choice not in ('only', 'hide') or not ids:
        return found
    kept = set(projection_filter(BaseEvent.objects.filter(pk__in=ids), choice).values_list('pk', flat=True))
    return [entry for entry in found if _event_of(entry) is None or _event_of(entry) in kept]


def _cal_classes(event, films):
    """The CSS classes that colour a calendar event: its status, and the purple bar if its id is in ``films``. One LNL isn't
    doing isn't waiting for anything, whatever status it was left at."""
    return 'cal-status-' + ('other' if event.not_ours else slugify(event.status)) + (' cal-projection' if event.pk in films else '')


def _iso(moment):
    """A time as the calendar script wants it, in local time with no zone. A plain date stays a date."""
    return timezone.make_naive(moment).isoformat() if isinstance(moment, datetime.datetime) else moment.isoformat()


def _day(moment):
    return timezone.localtime(moment).date() if isinstance(moment, datetime.datetime) else moment


def _fields(found, escaped=False, edit_notes=False):
    """What the calendar script draws, for anything with the ``cal_*`` methods. ``escaped`` is for the public calendar,
    which also leaves out group names. With ``edit_notes``, clicking a calendar note opens its edit page.

    Each entry says its ``kind``. An event and its parts share ``together``, their group's when the event is in one, so
    the calendar can mark them as one. A part carries its own name and its event's, an event how many parts it shows."""
    safe = conditional_escape if escaped else str
    ids = [entry.pk if isinstance(entry, BaseEvent) else entry.event_id for entry in found
           if isinstance(entry, (BaseEvent, EventOccurrence))]
    films = events_with_projection(ids)
    parts = dict(EventOccurrence.objects.filter(event__in=ids, display_on_cal=True).order_by()
                 .values_list('event').annotate(Count('pk')))
    groups = {} if escaped else dict(EventGroup.objects.filter(events__in=ids).values_list('pk', 'name').distinct())
    out = []
    for entry in found:
        event = entry.event if isinstance(entry, EventOccurrence) else entry
        is_event, description = isinstance(event, BaseEvent), entry.cal_desc() or ''
        if entry is event and is_event:
            description = '%s (%s). %s' % (event.location.name, event.location.building.shortname, description)
        if is_event:
            url = reverse('events:detail', args=[event.pk])
        elif isinstance(entry, CalendarNote):
            url = reverse('events:calendar-note', args=[entry.pk]) if edit_notes else ''
        else:
            url = urlsplit(entry.cal_link() or '').path
        out.append({
            'id': entry.cal_guid(), 'title': safe(entry.cal_name()), 'description': safe(description), 'url': url,
            'className': _cal_classes(event, films) if is_event else (
                'cal-note' if isinstance(entry, CalendarNote) else getattr(entry, 'css', 'cal-status-other')),
            'allDay': entry is event and is_event and event.time_unknown or not isinstance(
                entry.cal_start(), datetime.datetime),
            'start': _iso(entry.cal_start()), 'end': _iso(entry.cal_end()), 'kind': entry.cal_kind})
        if is_event:
            out[-1]['together'] = 'group-%d' % event.group_id if event.group_id else 'event-%d' % event.pk
            if event.group_id in groups:
                out[-1]['groupName'] = groups[event.group_id]
            if entry is not event:
                out[-1].update(partName=safe(entry.name), eventName=safe(event.event_name))
            elif parts.get(event.pk):
                out[-1]['parts'] = parts[event.pk]
    return out


def _note_fields(notes, first, last, editable=False):
    """Calendar JSON for calendar notes: all-day entries, in the range the calendar asked for. With ``editable``, a
    click opens the note's edit page."""
    if first:
        notes = notes.filter(end__gte=_day(first))
    if last:
        notes = notes.filter(start__lte=_day(last))
    found = []
    for note in notes:
        entry = {"id": note.cal_guid(), "title": conditional_escape(note.cal_name()), "allDay": True,
                 "className": "cal-note", "start": note.cal_start().isoformat(), "end": note.cal_end().isoformat(),
                 "description": "", "kind": note.cal_kind}
        if editable:
            entry["url"] = reverse('events:calendar-note', args=[note.pk])
        found.append(entry)
    return found


def _between(events, first, last):
    """The events in the range the calendar asked for. It starts 30 days early so events already under way show."""
    if first:
        early = datetime.timedelta(days=30 if last else 0)
        events = events.filter(datetime_start__gte=first - early)
    if last:
        events = events.filter(datetime_start__lte=last)
    return events


def asked_for(request):
    """The first and last moment a calendar asks for (``start`` and ``end``), each None if it is missing or makes no
    sense."""
    return [moment_from(request.GET.get(name)) for name in ('start', 'end')]


def moment_from(text):
    """A calendar's start or end as a time: seconds or milliseconds since 1970, or an ISO date. None for anything else."""
    try:
        if text and text.lstrip('-').replace('.', '', 1).isdigit():
            seconds = float(text) / (1000 if len(text) == 13 else 1)
            return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)
        moment = datetime.datetime.fromisoformat(text) if text else None
        return timezone.make_aware(moment) if moment and timezone.is_naive(moment) else moment
    except (ValueError, OverflowError, OSError):
        return None


class EventAttendee(object):
    """
    Used when generating an iCalendar event. The 'attendee' field should be an instance of the default User class.
    Set 'required' to False to list the attendee as an optional participant.
    """
    def __init__(self, event, attendee, required=True):
        self.event = event
        self.attendee = attendee
        self.required = required

    @property
    def email(self):
        """ Email address of the user """
        return self.attendee.email

    @property
    def cn(self):
        """ Common name of the user """
        return self.attendee.name

    @property
    def role(self):
        """ iCalendar ROLE parameter """
        if self.required:
            return "REQ-PARTICIPANT"
        else:
            return "OPT-PARTICIPANT"


def generate_ics(events, attendees, request=False, cancel=False):
    """
    Generate an iCalendar file (ics) - AKA calendar invite

    Event objects must support the following methods: cal_name(), cal_desc(), cal_guid(), cal_start(), cal_end(),
    cal_location(), cal_link()

    :param events: List of compatible event objects (i.e. BaseEvent, Meeting, etc.)
    :param attendees: List of EventAttendee objects
    :param request: If True, will prompt user to accept invite (replies are not sent back)
    :param cancel: If True, the resulting file will indicate that the event has been cancelled
    :return: byte string containing file contents
    """
    if not attendees:
        attendees = []

    cal = icalendar.Calendar()
    if request or cancel:
        cal['method'] = 'REQUEST'
    else:
        cal['method'] = 'PUBLISH'
    cal['prodid'] = '-//WPI Lens and Lights//LNLDB//EN'
    cal['version'] = '2.0'

    for event in events:
        vevent = icalendar.Event()
        vevent['summary'] = event.cal_name()
        # Most calendars hide the URL field, so the link to the page goes in the description too (#602).
        description, link = event.cal_desc() or '', event.cal_link()
        if link and link not in description:
            description = (description.rstrip() + "\n\n" if description.strip() else "") + link
        vevent['description'] = description
        vevent['uid'] = event.cal_guid()
        vevent.add('dtstart', event.cal_start())
        vevent.add('dtend', event.cal_end())
        vevent.add('dtstamp', timezone.now())
        vevent['location'] = event.cal_location()
        if cancel:
            vevent['status'] = "CANCELLED"
        else:
            vevent['url'] = event.cal_link()
        for attendee in attendees:
            if attendee.event == event:
                vevent.add(
                    'attendee', 'MAILTO:%s' % attendee.email,
                    parameters={'RSVP': 'FALSE', 'CN': attendee.cn, 'ROLE': attendee.role}
                )
        cal.add_component(vevent)

    return cal.to_ical()
