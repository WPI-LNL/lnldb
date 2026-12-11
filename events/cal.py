"""Calendars: subscribable feeds, the JSON the site's calendar views draw, and calendar invites.

- **Feeds** (``.ics`` URLs people subscribe to in a calendar app). The public ones are ``EventFeed`` and
  ``LightEventFeed`` (no occurrences); ``FullEventFeed`` is an old address that gives the same as ``EventFeed``.
  ``PersonalFeed`` is each person's own address for their calls, the members' calendar or exec's. A calendar app can't
  sign in, so its address has a key only they have, and what it gives follows their permissions at the time. All are
  cached for 15 minutes.
- **JSON** for the calendar view of each event list status (``*CalJsonView``), filtered by the person's
  permissions and the projection filter, plus a public one with no login.
- **Invites:** ``generate_ics`` writes a calendar file for given events and attendees, used by crew chief emails and
  meeting invites.

What goes on each is decided in ``events/entries.py``. Anything that goes on a calendar has the ``cal_*`` methods
(``cal_name``, ``cal_desc``, ``cal_start``, ``cal_end``, ``cal_location``, ``cal_link``, ``cal_guid``).
"""
import json
from urllib.parse import urlsplit

import icalendar

from django.conf import settings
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
from events import entries
from events.models import (BaseEvent, CalendarNote, EventOccurrence, events_with_projection, projection_filter)
from events.states import LOCKED, UNDECIDED, UNDER_WAY, State
from events.visibility import Visibility, public, visible_to
from helpers.mixins import HasPermMixin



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


class BaseCalJsonView(HasPermMixin, View):
    """Calendar JSON for an event list status. Subclasses pass the events; this removes the ones the person may not
    see, applies the projection filter (``hide``, ``only`` or ``show``) and the dates the calendar asks for, and adds
    the calendar notes."""
    perms = ['events.view_events']
    http_method_names = ['get']

    def get(self, request, queryset, *args, **kwargs):
        queryset = visible_to(request.user, queryset)
        projection = 'show'
        if request.GET.get('projection'):
            projection = request.GET.get('projection')
        elif request.COOKIES.get('projection'):
            projection = request.COOKIES.get('projection')
        queryset = projection_filter(queryset, projection)
        from_date = request.GET.get('start', False)
        to_date = request.GET.get('end', False)
        response = HttpResponse(generate_cal_json(queryset, from_date, to_date, CalendarNote.for_user(request.user)))
        if request.GET.get('projection') and request.GET['projection'] != request.COOKIES.get('projection'):
            response.set_cookie('projection', request.GET['projection'])
        return response


class PublicFacingCalJsonView(View):
    """The public calendar: Public events that haven't ended, and public calendar notes. No login, so it doesn't
    inherit ``BaseCalJsonView``."""
    http_method_names = ['get']

    def get(self, request, *args, **kwargs):
        queryset = public(BaseEvent.objects.filter(datetime_end__gte=timezone.now()).exclude(state__in=LOCKED))

        from_date = request.GET.get('start', False)
        to_date = request.GET.get('end', False)
        notes = CalendarNote.objects.filter(audience=Visibility.PUBLIC)
        return HttpResponse(generate_cal_json_publicfacing(queryset, from_date, to_date, notes))


class FindChiefCalJsonView(BaseCalJsonView):
    """Open events with fewer crew chiefs than service categories."""

    def get(self, request, *args, **kwargs):
        from events.views.list import needs_chief
        queryset = needs_chief(BaseEvent.objects.filter(UNDER_WAY))
        return super(FindChiefCalJsonView, self).get(request, queryset)


class EverythingCalJsonView(BaseCalJsonView):
    """Everything on one calendar: what LNL is doing, meetings and notes. ``?undecided=1`` adds events still being decided,
    for exec, and ``?hours=1`` adds office hours."""

    def get(self, request, *args, **kwargs):
        first, last = (timestamp_to_datetime(request.GET[name]).date() if request.GET.get(name) else None
                       for name in ('start', 'end'))
        which = entries.for_exec if request.GET.get('undecided') else entries.for_members
        found = [entry for entry in which(request.user, first) if last is None or _day(entry.cal_start()) <= last]
        if request.GET.get('hours'):
            found += entries.hours(request.user, first, last)
        return HttpResponse(json.dumps(_fields(found)), content_type='application/json')


class StateCalJsonView(BaseCalJsonView):
    """The events with one of these statuses, beside the list of the same."""
    states = ()

    def get(self, request, *args, **kwargs):
        return super().get(request, BaseEvent.objects.filter(state__in=self.states))


class NeverSettledCalJsonView(BaseCalJsonView):
    """Requests whose date passed without an answer."""
    perms = ['events.approve_event']

    def get(self, request, *args, **kwargs):
        return super().get(request, BaseEvent.objects.filter(state__in=UNDECIDED, datetime_end__lt=timezone.now()))


class OpenCalJsonView(BaseCalJsonView):
    """Approved events that aren't closed or cancelled."""

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.filter(UNDER_WAY).distinct()
        return super(OpenCalJsonView, self).get(request, queryset)


class UnreviewedCalJsonView(BaseCalJsonView):
    """Finished events waiting for review."""
    perms = ['events.review_event']

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.filter(state__in=(State.CONFIRMED, State.HAPPENED)) \
            .filter(datetime_end__lte=timezone.now()) \
            .distinct()
        return super(UnreviewedCalJsonView, self).get(request, queryset)


class ClosedCalJsonView(BaseCalJsonView):
    """Closed events."""

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.filter(state__in=LOCKED)
        return super(ClosedCalJsonView, self).get(request, queryset)


class AllCalJsonView(BaseCalJsonView):
    """Every event the person can see."""

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.distinct()
        return super(AllCalJsonView, self).get(request, queryset)
    
class AllFutureCalJsonView(BaseCalJsonView):
    """Every event the person can see that hasn't ended."""

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.distinct().filter(datetime_end__gte=timezone.now())
        return super(AllFutureCalJsonView, self).get(request, queryset)


def _cal_classes(event, films):
    """The CSS classes that colour a calendar event: its status, and the purple bar if its id is in ``films``."""
    return 'cal-status-' + slugify(event.status) + (' cal-projection' if event.pk in films else '')


def _iso(moment):
    """A time as the calendar script wants it, in local time with no zone. A plain date stays a date."""
    return timezone.make_naive(moment).isoformat() if isinstance(moment, datetime.datetime) else moment.isoformat()


def _day(moment):
    return timezone.localtime(moment).date() if isinstance(moment, datetime.datetime) else moment


def _fields(found, escaped=False):
    """What the calendar script draws, for anything with the ``cal_*`` methods. ``escaped`` is for the public calendar."""
    safe = conditional_escape if escaped else str
    films = events_with_projection([entry.pk if isinstance(entry, BaseEvent) else entry.event_id for entry in found
                                    if isinstance(entry, (BaseEvent, EventOccurrence))])
    out = []
    for entry in found:
        event = entry.event if isinstance(entry, EventOccurrence) else entry
        is_event, description = isinstance(event, BaseEvent), entry.cal_desc() or ''
        if entry is event and is_event:
            description = '%s (%s). %s' % (event.location.name, event.location.building.shortname, description)
        out.append({
            'id': entry.cal_guid(), 'title': safe(entry.cal_name()), 'description': safe(description),
            'url': reverse('events:detail', args=[event.pk]) if is_event else urlsplit(entry.cal_link() or '').path,
            'className': _cal_classes(event, films) if is_event else getattr(entry, 'css', 'cal-status-other'),
            'allDay': entry is event and is_event and event.time_unknown or not isinstance(
                entry.cal_start(), datetime.datetime),
            'start': _iso(entry.cal_start()), 'end': _iso(entry.cal_end())})
    return out


def _note_fields(notes, from_date, to_date):
    """Calendar JSON for calendar notes: all-day entries, in the range the calendar asked for."""
    start = timestamp_to_datetime(from_date) if from_date else None
    end = timestamp_to_datetime(to_date) if to_date else None
    if start:
        notes = notes.filter(end__gte=start.date())
    if end:
        notes = notes.filter(start__lte=end.date())
    return [{"id": note.cal_guid(), "title": conditional_escape(note.cal_name()), "allDay": True,
             "className": "cal-note", "start": note.cal_start().isoformat(), "end": note.cal_end().isoformat(),
             "description": ""} for note in notes]


def _between(events, from_date, to_date):
    """The events in the range the calendar asked for. It starts 30 days early so events already under way show."""
    if from_date:
        early = datetime.timedelta(days=30 if to_date else 0)
        events = events.filter(datetime_start__gte=timestamp_to_datetime(from_date) - early)
    if to_date:
        events = events.filter(datetime_start__lte=timestamp_to_datetime(to_date))
    return events


def generate_cal_json_publicfacing(queryset, from_date=None, to_date=None, notes=None):
    """Calendar JSON for the public calendar: names and descriptions escaped, no occurrences."""
    found = _fields(_between(queryset, from_date, to_date), escaped=True)
    return json.dumps(found + (_note_fields(notes, from_date, to_date) if notes is not None else []))


def generate_cal_json(queryset, from_date=None, to_date=None, notes=None):
    """Calendar JSON for the calendar beside a list: each event and its shown occurrences, coloured by status."""
    found = _fields(entries.with_occurrences(_between(queryset, from_date, to_date)))
    return json.dumps(found + (_note_fields(notes, from_date, to_date) if notes is not None else []))


def timestamp_to_datetime(timestamp):
    """
    A calendar's start or end parameter as a datetime: seconds or milliseconds since 1970, or an ISO date.
    Anything that isn't a string gives "".
    """
    if isinstance(timestamp, str):

        if len(timestamp) == 13:
            timestamp = int(timestamp) / 1000

        try:
            return timezone.make_aware(timezone.datetime.fromtimestamp(float(timestamp)))
        except ValueError:
            return datetime.datetime.fromisoformat(timestamp)
    else:
        return ""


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
