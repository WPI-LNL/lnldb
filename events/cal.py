"""Calendars: subscribable feeds, the JSON the site's calendar views draw, and calendar invites.

- **Feeds** (``.ics`` URLs people subscribe to in a calendar app): ``EventFeed`` (approved events, their shown
  occurrences, and meetings), ``FullEventFeed`` (unapproved events too) and ``LightEventFeed`` (no occurrences). Each leaves out
  closed, cancelled, test and sensitive events, and is cached for 15 minutes.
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


from events.models import BaseEvent, Category, EventOccurrence, events_with_projection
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
    """Approved events, their occurrences, and all meetings."""

    def items(self):
        return list(BaseEvent.objects.filter(approved=True)\
            .exclude(
                Q(closed=True) |
                Q(cancelled=True) |
                Q(test_event=True) |
                Q(sensitive=True)
            ).order_by('datetime_start').all()) + \
            list(EventOccurrence.objects.filter(display_on_cal=True, event__approved=True)\
            .exclude(
                Q(event__closed=True) |
                Q(event__cancelled=True) |
                Q(event__test_event=True) |
                Q(event__sensitive=True)
            ).order_by('start').all()) + \
            list(Meeting.objects.order_by('datetime').all())


class FullEventFeed(BaseFeed):
    """Every event, approved or not, with occurrences and meetings."""

    def items(self):
        return list(BaseEvent.objects.exclude(
                Q(closed=True) |
                Q(cancelled=True) |
                Q(test_event=True) |
                Q(sensitive=True)
            ).order_by('datetime_start').all()) + \
            list(EventOccurrence.objects.filter(display_on_cal=True).exclude(\
                Q(event__closed=True) |
                Q(event__cancelled=True) |
                Q(event__test_event=True) |
                Q(event__sensitive=True)
            ).order_by('start').all()) + \
            list(Meeting.objects.order_by('datetime').all())


class LightEventFeed(BaseFeed):
    """Approved events and meetings, without occurrences."""

    def items(self):
        return list(BaseEvent.objects.filter(approved=True)\
            .exclude(
                Q(closed=True) |
                Q(cancelled=True) |
                Q(test_event=True) |
                Q(sensitive=True)
            ).order_by('datetime_start').all()) + \
            list(Meeting.objects.order_by('datetime').all())


class BaseCalJsonView(HasPermMixin, View):
    """Calendar JSON for an event list status. Subclasses pass the events; this removes sensitive and test events
    the person may not see, applies the projection filter (``hide``, ``only`` or ``show``), and the dates the
    calendar asks for."""
    perms = ['events.view_events']
    http_method_names = ['get']

    def get(self, request, queryset, *args, **kwargs):
        # Imported here: events.views imports this module (flow uses generate_ics).
        from events.views.list import visible_events
        # Hidden events need view_hidden_event, as on the lists. This used to ask for
        # event_view_sensitive, which is about internal notes, not about hidden events.
        queryset = visible_events(request.user, queryset)
        projection = 'show'
        if request.GET.get('projection'):
            projection = request.GET.get('projection')
        elif request.COOKIES.get('projection'):
            projection = request.COOKIES.get('projection')
        if projection == 'hide':
            queryset = queryset.exclude(
                (Q(Event___projection__isnull=False, Event___lighting__isnull=True, Event___sound__isnull=True) \
                | Q(serviceinstance__service__category__name='Projection')) \
                & ~Q(serviceinstance__service__category__name__in=Category.objects.exclude(name='Projection')
                     .values_list('name', flat=True)))
        elif projection == 'only':
            queryset = queryset.filter(Q(Event___projection__isnull=False)
                                       | Q(serviceinstance__service__category__name='Projection'))
        from_date = request.GET.get('start', False)
        to_date = request.GET.get('end', False)
        response = HttpResponse(generate_cal_json(queryset, from_date, to_date))
        if request.GET.get('projection') and request.GET['projection'] != request.COOKIES.get('projection'):
            response.set_cookie('projection', request.GET['projection'])
        return response


class PublicFacingCalJsonView(View):
    """The public calendar: approved, upcoming events that aren't sensitive or tests. No login, so it doesn't
    inherit ``BaseCalJsonView``."""
    http_method_names = ['get']

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.filter(approved=True, closed=False, cancelled=False, test_event=False,
                                            sensitive=False).filter(datetime_end__gte=datetime.datetime.now(datetime.timezone.utc))

        from_date = request.GET.get('start', False)
        to_date = request.GET.get('end', False)
        return HttpResponse(generate_cal_json_publicfacing(queryset, from_date, to_date))


class FindChiefCalJsonView(BaseCalJsonView):
    """Open events with fewer crew chiefs than service categories."""

    def get(self, request, *args, **kwargs):
        from events.views.list import needs_chief
        queryset = needs_chief(BaseEvent.objects.filter(Q(approved=True) & Q(closed=False) & Q(cancelled=False)))
        return super(FindChiefCalJsonView, self).get(request, queryset)


class IncomingCalJsonView(BaseCalJsonView):
    """Events waiting for approval."""
    perms = ['events.approve_event']

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.filter(approved=False).exclude(Q(closed=True) | Q(cancelled=True)).distinct()
        return super(IncomingCalJsonView, self).get(request, queryset)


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
    """Every event (unapproved ones only for people who approve)."""

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.distinct()
        if not request.user.has_perm('events.approve_event'):
            queryset = queryset.exclude(approved=False)
        return super(AllCalJsonView, self).get(request, queryset)
    
class AllFutureCalJsonView(BaseCalJsonView):
    """Every event that hasn't ended (unapproved ones only for people who approve)."""

    def get(self, request, *args, **kwargs):
        queryset = BaseEvent.objects.distinct().filter(datetime_end__gte=timezone.now())
        if not request.user.has_perm('events.approve_event'):
            queryset = queryset.exclude(approved=False)
        return super(AllFutureCalJsonView, self).get(request, queryset)


def _cal_classes(event, films):
    """The CSS classes that colour a calendar event: its status, and the purple bar if its id is in ``films``."""
    return 'cal-status-' + slugify(event.status) + (' cal-projection' if event.pk in films else '')


def generate_cal_json_publicfacing(queryset, from_date=None, to_date=None):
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
                "start": timezone.make_naive(event.cal_start()).isoformat(),
                "end": timezone.make_naive(event.cal_end()).isoformat(),
                "description": event.location.name + " (" + event.location.building.shortname + "). " + conditional_escape(event.cal_desc()),
            }
            objects_body.append(field)

        return json.dumps(objects_body)


def generate_cal_json(queryset, from_date=None, to_date=None):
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
                "start": timezone.make_naive(event.cal_start()).isoformat(),
                "end": timezone.make_naive(event.cal_end()).isoformat(),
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
