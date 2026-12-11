"""Calendars: subscribable feeds, the JSON the site's calendar views draw, and calendar invites.

- **Feeds** (``.ics`` URLs people subscribe to in a calendar app): ``EventFeed`` (Public events, their shown
  occurrences, meetings and calendar notes) and ``LightEventFeed`` (no occurrences). ``FullEventFeed`` is an old
  address that now gives the same as ``EventFeed``. Nobody signs in to a feed, so only Public events are in them.
  Each leaves out closed and cancelled events, and is cached for 15 minutes.
- **JSON** for the calendar view of each event list status (``*CalJsonView``), filtered by the person's
  permissions and the projection filter, plus a public one with no login.
- **Invites:** ``generate_ics`` writes a calendar file for given events and attendees, used by crew chief emails and
  meeting invites.

Anything that goes on a calendar has the ``cal_*`` methods (``cal_name``, ``cal_desc``, ``cal_start``,
``cal_end``, ``cal_location``, ``cal_link``, ``cal_guid``): events, crew chief setups, occurrences and meetings.
"""
import json
import icalendar

from django.conf import settings
from django.db.models import Q
from django.http import HttpResponse
from django.template.defaultfilters import slugify
from django.urls.base import reverse
from django.utils import timezone
import datetime
from django.utils.decorators import method_decorator
from django.utils.html import conditional_escape
from django.views.generic.base import View
from django.views.decorators.cache import cache_page
from django_ical.views import ICalFeed


from events.models import (BaseEvent, CalendarNote, EventOccurrence, events_with_projection, projection_filter)
from events.states import UNDECIDED
from events.visibility import Visibility, public, visible_to
from meetings.models import Meeting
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
    """Public events, their occurrences, public calendar notes, and all meetings."""
    occurrences = True

    def items(self):
        items = list(public(BaseEvent.objects.filter(closed=False)).order_by('datetime_start'))
        if self.occurrences:
            items += public(EventOccurrence.objects.filter(display_on_cal=True, event__closed=False),
                            'event__').order_by('start')
        items += CalendarNote.objects.filter(audience=Visibility.PUBLIC)
        items += Meeting.objects.order_by('datetime')
        return items


class FullEventFeed(EventFeed):
    """An old address people are still subscribed to. It used to carry events nobody had approved yet, without asking
    who was reading; those are for officers only now, and officers see them on the site's calendars."""


class LightEventFeed(EventFeed):
    """The same without occurrences."""
    occurrences = False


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
        queryset = public(BaseEvent.objects.filter(closed=False, datetime_end__gte=timezone.now()))

        from_date = request.GET.get('start', False)
        to_date = request.GET.get('end', False)
        notes = CalendarNote.objects.filter(audience=Visibility.PUBLIC)
        return HttpResponse(generate_cal_json_publicfacing(queryset, from_date, to_date, notes))


class FindChiefCalJsonView(BaseCalJsonView):
    """Open events with fewer crew chiefs than service categories."""

    def get(self, request, *args, **kwargs):
        from events.views.list import needs_chief
        queryset = needs_chief(BaseEvent.objects.filter(Q(approved=True) & Q(closed=False) & Q(cancelled=False)))
        return super(FindChiefCalJsonView, self).get(request, queryset)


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
        queryset = BaseEvent.objects.filter(approved=True, closed=False, cancelled=False).distinct()
        return super(OpenCalJsonView, self).get(request, queryset)


class UnreviewedCalJsonView(BaseCalJsonView):
    """Finished events waiting for review."""
    perms = ['events.review_event']

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.filter(approved=True, closed=False, cancelled=False) \
            .filter(reviewed=False) \
            .filter(datetime_end__lte=timezone.now()) \
            .distinct()
        return super(UnreviewedCalJsonView, self).get(request, queryset)


class ClosedCalJsonView(BaseCalJsonView):
    """Closed events."""

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.filter(closed=True)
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


def generate_cal_json_publicfacing(queryset, from_date=None, to_date=None, notes=None):
        """Calendar JSON for the public calendar: names and descriptions escaped, no occurrences. A range starts 30
        days early so events already under way show."""
        if from_date and to_date:
            queryset = queryset.filter(
                datetime_start__range=(
                    timestamp_to_datetime(from_date) + timezone.timedelta(-30),
                    timestamp_to_datetime(to_date)
                )
            )
        elif from_date:
            queryset = queryset.filter(
                datetime_start__gte=timestamp_to_datetime(from_date)
            )
        elif to_date:
            queryset = queryset.filter(
                datetime_end__lte=timestamp_to_datetime(to_date)
            )
        films = events_with_projection([event.pk for event in queryset])
        objects_body = []
        for event in queryset:
            field = {
                "title": conditional_escape(event.cal_name()),
                "url": reverse('events:detail', args=[event.id]),
                "className": _cal_classes(event, films),
                "allDay": event.time_unknown,
                "start": _iso(event.cal_start()),
                "end": _iso(event.cal_end()),
                "description": event.location.name + " (" + event.location.building.shortname + "). " + conditional_escape(event.cal_desc()),
            }
            objects_body.append(field)
        if notes is not None:
            objects_body += _note_fields(notes, from_date, to_date)

        return json.dumps(objects_body)


def generate_cal_json(queryset, from_date=None, to_date=None, notes=None):
        """Calendar JSON for the members' calendars: each event and its shown occurrences, coloured by status. A
        range starts 30 days early so events already under way show."""
        if from_date and to_date:
            queryset = queryset.filter(
                datetime_start__range=(
                    timestamp_to_datetime(from_date) + timezone.timedelta(-30),
                    timestamp_to_datetime(to_date)
                )
            )
        elif from_date:
            queryset = queryset.filter(
                datetime_start__gte=timestamp_to_datetime(from_date)
            )
        elif to_date:
            queryset = queryset.filter(
                datetime_end__lte=timestamp_to_datetime(to_date)
            )
        films = events_with_projection([event.pk for event in queryset])
        objects_body = []
        for event in queryset:
            field = {
                "id": event.cal_guid(),
                "title": event.cal_name(),
                "url": reverse('events:detail', args=[event.id]),
                "className": _cal_classes(event, films),
                "allDay": event.time_unknown,
                "start": _iso(event.cal_start()),
                "end": _iso(event.cal_end()),
                "description": event.location.name + " (" + event.location.building.shortname + "). " + event.cal_desc(),
            }
            objects_body.append(field)

            for occurrence in event.occurrences.all():
                if occurrence.display_on_cal:
                    field = {
                        "id": occurrence.cal_guid(),
                        "title": occurrence.cal_name(),
                        "url": reverse('events:detail', args=[occurrence.event.id]),
                        "className": _cal_classes(event, films),
                        "start": timezone.make_naive(occurrence.cal_start()).isoformat(),
                        "end": timezone.make_naive(occurrence.cal_end()).isoformat(),
                        "description": occurrence.cal_desc(),
                    }
                    objects_body.append(field)
        if notes is not None:
            objects_body += _note_fields(notes, from_date, to_date)

        return json.dumps(objects_body)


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
