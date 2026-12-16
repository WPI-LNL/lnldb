"""Calendars: subscribable feeds, the JSON the site's calendar views draw, and calendar invites.

- **Feeds** (``.ics`` URLs people subscribe to in a calendar app). The public ones are ``EventFeed`` and
  ``LightEventFeed`` (no occurrences); ``FullEventFeed`` is an old address that gives the same as ``EventFeed``.
  ``PersonalFeed`` is each person's own address for their calls, the members' calendar or exec's. A calendar app can't
  sign in, so its address has a key only they have, and what it gives follows their permissions at the time. All are
  cached for 15 minutes.
- **JSON** the calendars draw: ``EverythingCalJsonView`` for the Calendar page, the members' calendar or one event list
  (``?status=``), and a public one with no login. Each entry says which of ``KINDS`` it is, and ``?show=`` picks the kinds
  a calendar sends (``offered`` and ``shown``). The calendar script asks for every kind once a month and does the
  showing and hiding itself, so each event and part also says its side of the partition and whether members see it.
- **Invites:** ``generate_ics`` writes a calendar file for given events and attendees, used by crew chief emails and
  meeting invites.

What goes on each is decided in ``events/entries.py``. Anything that goes on a calendar has the ``cal_*`` methods
(``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``, ``cal_location``, ``cal_link``, ``cal_guid``) and ``cal_kind``.
"""
import json
from collections import namedtuple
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
from events.models import BaseEvent, CalendarNote, EventGroup, EventOccurrence, events_with_projection, projection_only_events
from events.states import LOCKED
from events.visibility import LISTED, Visibility, public, visible_to
from helpers.mixins import LoginRequiredMixin

JSON = 'application/json'

#: What can be on the site's calendars (each entry's ``cal_kind``), in the order a calendar's Show filter lists them,
#: with its words. Academic dates are WPI's terms and breaks and the calendar notes officers type (a reading day, a
#: holiday): to a reader they are one thing.
KINDS = {'event': 'Events', 'part': 'Occurrences', 'meeting': 'Meetings', 'hours': 'Office hours',
         'academic': 'Academic dates'}
#: Events still being decided and ones kept hidden. Not a kind, but chosen beside them, on the members' calendar, by exec.
UNDECIDED = 'undecided'
#: Each calendar's kinds, and the ones it shows until the reader changes them: the Calendar page's members' calendar, the
#: same page showing one event list, and the public calendar, which keeps to what is public.
CALENDARS = {
    'everything': (tuple(KINDS), {'event', 'part', 'meeting', 'academic'}),
    'list': (tuple(KINDS), {'event', 'part', 'academic'}),
    'public': (('event', 'part', 'academic'), {'event', 'part', 'academic'}),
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


Chip = namedtuple('Chip', 'kind words ticked')


def chips(request, which):
    """A calendar's Show filter as its page draws it (``partials/_calendar_show.html``): a ``Chip`` for each kind, ticked
    as the page's address asks, the same way the feed reads it. Occurrences and *Undecided and hidden* go in the Events
    chip's menu. A list has the members' calendar's chips all the same, *Undecided and hidden* waiting out of sight, so
    choosing the members' calendar again needs no new page."""
    show = shown(request, which)
    return [Chip(kind, words, kind in show) for kind, words, _ in offered(request.user, 'everything' if which == 'list' else which)]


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
            _fields(_only(found, show), escaped=True) + (_note_fields(notes, first, last) if 'academic' in show else [])),
            content_type=JSON)


class EverythingCalJsonView(LoginRequiredMixin, View):
    """The Calendar page's calendar. Its events are the members' calendar, with those still being decided (for exec) if
    asked for, or with ``?status=`` the events of one event list (``events/lists.py``) that the reader may see, which takes
    that list's permission. Around them are meetings and academic dates, and office hours if asked for. Both sides of the
    partition are sent, each event marked, and the calendar script keeps to the side chosen."""
    http_method_names = ['get']

    def get(self, request):
        key = request.GET.get('status')
        which = LISTS.get(key) if key else None
        if key and which is None:
            raise Http404
        if not request.user.has_perm(which.perm if which else 'events.view_events'):
            raise PermissionDenied
        show = shown(request, 'list' if which else 'everything')
        first, last = asked_for(request)
        day, last_day = first and _day(first), last and _day(last)
        if which:
            found = entries.with_occurrences(_between(visible_to(request.user, which.events()), first, last))
            found += entries.around(request.user, day, last_day)
        else:
            found = (entries.for_exec if UNDECIDED in show else entries.for_members)(request.user, day, last_day)
        found = [entry for entry in found if last_day is None or _day(entry.cal_start()) <= last_day]
        if 'hours' in show:
            found += entries.hours(request.user, day, last_day)
        return HttpResponse(json.dumps(_fields(_only(found, show), edit_notes=request.user.has_perm('events.change_calendarnote'))),
                            content_type=JSON)


def _only(found, show):
    """The entries of the kinds asked for."""
    return [entry for entry in found if entry.cal_kind in show]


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

    Each entry says its ``kind`` and has its ``cal-kind-*`` class. An event and its parts share ``together``, their
    group's when the event is in one, so the calendar can mark them as one. A part carries its own name and its event's,
    an event how many parts it shows, and the tooltip starts with what each goes with. A meeting is named by its type.

    For the partition switch an event and its parts say ``projection``: ``only`` for nothing but projection, ``also``
    beside other services, left out for none (``projection_filter``'s two sides). One members don't see yet says
    ``undecided``."""
    safe = conditional_escape if escaped else str
    ids = [entry.pk if isinstance(entry, BaseEvent) else entry.event_id for entry in found
           if isinstance(entry, (BaseEvent, EventOccurrence))]
    films = events_with_projection(ids)
    alone = projection_only_events(films)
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
        title, classes = entry.cal_name(), 'cal-kind-' + entry.cal_kind
        if is_event:
            classes += ' ' + _cal_classes(event, films)
            together = [_occurrence_of(event.event_name, parts.get(event.pk, 0)) if entry is not event
                        else _occurrences(parts[event.pk]) if parts.get(event.pk) else '',
                        'In %s' % groups[event.group_id] if event.group_id in groups else '']
            if any(together):
                description = ' · '.join(line for line in together if line) + '\n' + description
        elif isinstance(entry, CalendarNote):
            classes += ' cal-note'
        elif entry.cal_kind == 'meeting':
            kind = entry.meeting_type.name
            title = kind if 'meeting' in kind.lower() else '%s meeting' % kind
        out.append({
            'id': entry.cal_guid(), 'title': safe(title), 'description': safe(description), 'url': url,
            'className': classes,
            'allDay': entry is event and is_event and event.time_unknown or not isinstance(
                entry.cal_start(), datetime.datetime),
            'start': _iso(entry.cal_start()), 'end': _iso(entry.cal_end()), 'kind': entry.cal_kind})
        if is_event:
            out[-1]['together'] = 'group-%d' % event.group_id if event.group_id else 'event-%d' % event.pk
            if event.pk in films:
                out[-1]['projection'] = 'only' if event.pk in alone else 'also'
            if event.visibility not in LISTED:
                out[-1]['undecided'] = True
            if event.group_id in groups:
                out[-1]['groupName'] = groups[event.group_id]
            if entry is not event:
                out[-1].update(partName=safe(entry.name), eventName=safe(event.event_name))
            elif parts.get(event.pk):
                out[-1]['parts'] = parts[event.pk]
    return out


def _occurrences(count):
    return '%d occurrence%s' % (count, '' if count == 1 else 's')


def _occurrence_of(name, count):
    return 'One of %d occurrences of %s' % (count, name) if count > 1 else 'Occurrence of %s' % name


def _note_fields(notes, first, last):
    """Calendar JSON for the public calendar's notes: all-day academic dates, in the range the calendar asked for."""
    if first:
        notes = notes.filter(end__gte=_day(first))
    if last:
        notes = notes.filter(start__lte=_day(last))
    found = []
    for note in notes:
        entry = {"id": note.cal_guid(), "title": conditional_escape(note.cal_name()), "allDay": True,
                 "className": "cal-kind-academic cal-note", "start": note.cal_start().isoformat(),
                 "end": note.cal_end().isoformat(),
                 "description": "", "kind": note.cal_kind}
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
