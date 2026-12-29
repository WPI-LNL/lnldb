"""The API's endpoints, under ``/api/v1/``: officers, office hours, the weekly meetings, website notices, events and the
sitemap.

All are public and read-only (no authentication). Each viewset's docstring and ``extend_schema`` text is the public
reference at ``/api/schema/swagger/`` (which needs a login), so write them for the club's web developers. Events are only
those marked Public and not called off (``events.visibility.public``).

An answer the caller already has is not sent again (``Unchanged``).
"""

from django.db.models import Q
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.http import conditional_page
from rest_framework import viewsets, status, serializers
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, ParseError
from drf_spectacular.utils import extend_schema_view, extend_schema, OpenApiParameter, OpenApiTypes, OpenApiResponse, \
    OpenApiExample, inline_serializer

from accounts.models import Officer
from data.models import Notification, ResizedRedirect
from events import office_hours, terms
from events.models import Event2019, Location, Term
from events.states import BEFORE_REVIEW
from events.visibility import public
from helpers.challenges import Role, with_role
from meetings import terms as meeting_terms
from .serializers import OfficerSerializer, HourSerializer, MeetingSerializer, NotificationSerializer, \
    EventSerializer, RedirectSerializer
from . import examples


class Unchanged:
    # A comment and not a docstring: a docstring here would show in the API reference.
    # Every answer to a GET carries an ETag worked out from its body. A caller that sends it back (If-None-Match, which a
    # browser does by itself) gets 304 Not Modified and no body when the answer would be the same. "no-cache" has the
    # caller ask every time, so nobody is ever shown old office hours: what is saved is the body on the line, not the
    # request.

    @method_decorator(conditional_page)
    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        response.headers.setdefault('Cache-Control', 'no-cache')
        return response


def _listed(rows, serializer, nothing):
    """The rows, serialized, or 204 when there are none. ``nothing`` says why for whoever reads the code: a 204 goes out
    with no body, so no caller sees it."""
    if not rows:
        return Response({'204': nothing}, status=status.HTTP_204_NO_CONTENT)
    return Response(serializer(rows, many=True).data)


@extend_schema_view(
    list=extend_schema(
        operation_id="Officers",
        parameters=[
            OpenApiParameter('title', OpenApiTypes.STR, OpenApiParameter.QUERY, False, "The officer's title"),
            OpenApiParameter(
                'first_name', OpenApiTypes.STR, OpenApiParameter.QUERY, False, "The first name of the officer"
            ),
            OpenApiParameter(
                'last_name', OpenApiTypes.STR, OpenApiParameter.QUERY, False, "The last name of the officer"
            ),
            OpenApiParameter(
                'options', OpenApiTypes.STR, OpenApiParameter.QUERY, False,
                "Additional fields to include in response, separated by commas: img (the address of the officer's "
                "picture, or null) and class_year",
                style='simple'
            )
        ],
        responses={
            200: OpenApiResponse(OfficerSerializer, description="Ok"),
            404: OpenApiResponse(description="Not found")
        }
    )
)
class OfficerViewSet(Unchanged, viewsets.ReadOnlyModelViewSet):
    """ Use this endpoint to get a list of the club's officers """
    serializer_class = OfficerSerializer
    authentication_classes = []

    def list(self, request, *args, **kwargs):
        # A list, so finding there are none asks the database nothing more.
        officers = list(self.get_queryset())
        if not officers:
            raise NotFound(detail='Not found', code=404)
        return Response(self.get_serializer(officers, many=True).data)

    def get_queryset(self):
        queryset = Officer.objects.filter(with_role(Role.OFFICER, path='user__'), user__is_active=True) \
            .exclude(user__isnull=True).select_related('user', 'img').order_by('title')
        title = self.request.query_params.get('title', None)
        first_name = self.request.query_params.get('first_name', None)
        last_name = self.request.query_params.get('last_name', None)
        if title is not None:
            queryset = queryset.filter(title__iexact=title)
        if first_name is not None:
            queryset = queryset.filter(user__first_name__iexact=first_name)
        if last_name is not None:
            queryset = queryset.filter(user__last_name__iexact=last_name)
        return queryset


class MeetingViewSet(Unchanged, viewsets.ReadOnlyModelViewSet):
    """Use this endpoint to get the club's weekly meetings, such as the General Body Meeting: the day, times and room of
    each, for the term whose classes are on now, or between terms the next one to start. The Secretary sets them in
    LNLDB each term. A meeting whose room isn't booked yet has no location."""
    serializer_class = MeetingSerializer
    authentication_classes = []

    @extend_schema(
        operation_id="Meetings",
        parameters=[
            OpenApiParameter("term", OpenApiTypes.STR, OpenApiParameter.QUERY, False,
                             "Another term than the one now, written as LNL writes it, such as C27"),
        ],
        responses={
            200: OpenApiResponse(MeetingSerializer(many=True)),
            204: None,
            400: OpenApiResponse(description="Bad request"),
        },
        examples=[
            OpenApiExample(
                'The meetings this term',
                # One row: the reference puts an example of a list endpoint in a list itself
                {'name': 'General Body Meetings (GBMs)', 'day': 3, 'day_name': 'Wednesday', 'start': '17:00:00',
                 'end': '18:00:00', 'when': 'Wednesdays, 5 to 6 PM', 'location': 'Room 219',
                 'building': 'Example Hall', 'term': 'B26', 'term_classes_start': '2026-10-19',
                 'term_classes_end': '2026-12-11'},
                summary="/api/v1/meetings",
                response_only=True
            )
        ]
    )
    def list(self, request):
        code = request.query_params.get('term')
        term = None
        if code:
            parsed = terms.parse(code)
            if parsed is None:
                return Response({'400': 'Bad request. Write the term as LNL does, such as C27.'},
                                status=status.HTTP_400_BAD_REQUEST)
            term = Term.objects.filter(term=parsed[0], year=parsed[1]).first()
            if term is None:
                return Response({'204': 'That term is not in LNLDB yet'}, status=status.HTTP_204_NO_CONTENT)
        return _listed(meeting_terms.public_meetings(term), MeetingSerializer, 'No meetings are set for that term')

    def get_queryset(self):
        return meeting_terms.public_meetings()


class HourViewSet(Unchanged, viewsets.ReadOnlyModelViewSet):
    """Use this endpoint to get our officers' office hours: those of the officers on exec now, for the term whose classes
    are on now, or between terms the next one to start. Add ``location`` to keep only those in a room whose name contains
    it."""
    serializer_class = HourSerializer
    authentication_classes = []

    @extend_schema(
        operation_id="Office Hours",
        parameters=[
            OpenApiParameter("officer", OpenApiTypes.STR, OpenApiParameter.QUERY, False, "The officer's title"),
            OpenApiParameter(
                "day", OpenApiTypes.INT, OpenApiParameter.QUERY, False,
                "The day of the week (0 = Sunday, 1 = Monday, etc.)", list(range(7))
            ),
            OpenApiParameter("location", OpenApiTypes.STR, OpenApiParameter.QUERY, False,
                             "Where they are held, or part of its name"),
            OpenApiParameter("start", OpenApiTypes.TIME, OpenApiParameter.QUERY, False,
                             "The start time. Alone, only hours that start at exactly this time"),
            OpenApiParameter("end", OpenApiTypes.TIME, OpenApiParameter.QUERY, False,
                             "The end time. Alone, only hours that end at exactly this time")
        ],
        responses={
            200: OpenApiResponse(HourSerializer),
            204: None,
            400: OpenApiResponse(description="Bad request")
        },
        examples=[
            OpenApiExample(
                'Example with start and end time',
                {'officer': 'President', 'day': 4, 'location': 'Example Office', 'hour_start': '13:30:00', 'hour_end': '15:30:00'},
                description='If both "start" and "end" are included in the request, the response will contain entries '
                            'that overlap with that time span.',
                summary="/api/v1/office-hours?start=13:00&end=14:00",
                response_only=True
            )
        ]
    )
    def list(self, request):
        try:
            queryset = self.get_queryset()
        except (ValidationError, ValueError):
            content = {
                '400': 'Bad request. Please ensure that you have supplied valid start and end times, if applicable.'
            }
            return Response(content, status=status.HTTP_400_BAD_REQUEST)
        return _listed(queryset, HourSerializer, 'No entries were found for the specified parameters')

    def get_queryset(self):
        queryset = office_hours.showing().select_related('officer__exec_position', 'location').order_by('day', 'hour_start')
        officer = self.request.query_params.get('officer', None)
        day = self.request.query_params.get('day', None)
        location = self.request.query_params.get('location', None)
        start = self.request.query_params.get('start', None)
        end = self.request.query_params.get('end', None)
        if officer is not None:
            queryset = queryset.filter(officer__exec_position__title__iexact=officer)
        if day is not None:
            queryset = queryset.filter(day=day)
        if location is not None:
            queryset = queryset.filter(location__name__icontains=location)
        if start is not None and end is not None:
            queryset = queryset.filter(hour_start__lte=end).filter(hour_end__gte=start)
        elif start is not None:
            queryset = queryset.filter(hour_start=start)
        elif end is not None:
            queryset = queryset.filter(hour_end=end)
        return queryset


class NotificationViewSet(Unchanged, viewsets.ReadOnlyModelViewSet):
    """ Use this endpoint to fetch notifications for the website """
    authentication_classes = []

    @extend_schema(
        operation_id="Site Notifications",
        parameters=[
            OpenApiParameter(
                'project_id', OpenApiTypes.STR, OpenApiParameter.QUERY, True,
                'Unique identifier for the application accessing the endpoint. Only "LNL" is accepted'
            ),
            OpenApiParameter(
                'page_id', OpenApiTypes.STR, OpenApiParameter.QUERY, True,
                "Identifies the calling view: its path, such as /events/index.html, which is what a notification for "
                "one page is addressed to"
            ),
            OpenApiParameter(
                'directory', OpenApiTypes.STR, OpenApiParameter.QUERY, False,
                "Parent directory of the calling view (if applicable). Subscribes the page to directory notifications."
            ),
        ],
        responses={
            200: inline_serializer(
                'Notification',
                fields={
                    'id': serializers.CharField(),
                    'class': serializers.IntegerField(),
                    'format': serializers.CharField(),
                    'type': serializers.CharField(),
                    'expires': serializers.DateTimeField(),
                    'title': serializers.CharField(),
                    'message': serializers.CharField()
                }
            ),
            204: None,
            400: OpenApiResponse(description="Bad request: no page_id"),
            404: OpenApiResponse(description="Not found: no project_id, or one that is not LNL")
        },
        examples=[
            OpenApiExample(
                'Notification', examples.notification_response,
                description=render_to_string('api/notification_response.html').strip(),
                response_only=True
            )
        ]
    )
    def list(self, request):
        return _listed(self.get_queryset(), NotificationSerializer, 'No alerts were found for the specified parameters')

    def get_queryset(self):
        queryset = Notification.objects.filter(target__iexact='all')
        project = self.request.query_params.get('project_id', None)
        page = self.request.query_params.get('page_id', None)
        dirs = self.request.query_params.get('directory', None)
        if project != "LNL":
            raise NotFound(detail='Invalid project id', code=404)
        if page is None:
            raise ParseError(detail='Page ID is required', code=400)
        queryset |= Notification.objects.filter(target=page)
        if dirs:
            queryset |= Notification.objects.filter(target__in=dirs.split('/'))
        return queryset.filter(expires__gt=timezone.now())


#: The most events one answer holds, the first by id: narrow by name, place or time for the rest.
MOST_EVENTS = 200


class EventViewSet(Unchanged, viewsets.ReadOnlyModelViewSet):
    """ Use this endpoint to retrieve event objects. One answer holds at most 200, the first by id. """
    serializer_class = EventSerializer
    authentication_classes = []

    # Read-only: events are made on the site, never through the API.
    @extend_schema(
        operation_id="Events",
        parameters=[
            OpenApiParameter('id', OpenApiTypes.INT, OpenApiParameter.QUERY, False,
                             "Retrieve an event by its pk value. Every other filter is then ignored"),
            OpenApiParameter('name', OpenApiTypes.STR, OpenApiParameter.QUERY, False, "Filter by event name"),
            OpenApiParameter('location', OpenApiTypes.STR, OpenApiParameter.QUERY, False, "Filter by location"),
            OpenApiParameter('start', OpenApiTypes.DATETIME, OpenApiParameter.QUERY, False,
                             "Filter by start time. Alone, only events that start at exactly this time"),
            OpenApiParameter('end', OpenApiTypes.DATETIME, OpenApiParameter.QUERY, False,
                             "Filter by end time. Alone, only events that end at exactly this time"),
        ],
        responses={
            200: EventSerializer,
            204: None,
            400: OpenApiResponse(description="Bad request")
        },
        examples=[
            OpenApiExample(
                'Event',
                {"id": 21, "event_name": "Test Event", "description": "A test event", "location": "Library",
                 "datetime_start": "2021-01-01T04:00:00-0500", "datetime_end": "2021-01-01T06:00:00-0500",
                 "time_unknown": False},
                description='If both "start" and "end" are provided, every event that overlaps with that time span is '
                            'returned. With no filter at all, only events that are not over yet are. At most 200 come back, '
                            'the first by id.',
                response_only=True
            )
        ]
    )
    def list(self, request):
        try:
            events = list(self.get_queryset()[:MOST_EVENTS])
        except (ValidationError, ValueError, OverflowError):  # OverflowError: an id too large for the database
            content = {'400': 'Bad request. Please ensure that the id is a number and that start and end are valid times.'}
            return Response(content, status=status.HTTP_400_BAD_REQUEST)
        return _listed(events, EventSerializer, 'No events could be found with the specified parameters')

    def get_queryset(self):
        queryset = public(Event2019.objects.select_related('location')).order_by('id')
        event_id = self.request.query_params.get('id', None)
        name = self.request.query_params.get('name', None)
        location_slug = self.request.query_params.get('location', None)
        start = self.request.query_params.get('start', None)
        end = self.request.query_params.get('end', None)
        if event_id:
            # An id bigger than the column holds is a bad request: SQLite overflows on it, but MySQL would find nothing.
            if int(event_id) >= 2 ** 31:
                raise OverflowError(event_id)
            return queryset.filter(pk=event_id)
        if not (name or location_slug or start or end):
            # With no filter at all, only the events that are not over yet.
            return queryset.filter(datetime_end__gt=timezone.now(), state__in=BEFORE_REVIEW)
        if name:
            queryset = queryset.filter(event_name__icontains=name)
        if location_slug:
            # A word that matches no place finds nothing, whatever else is asked.
            queryset = queryset.filter(location__in=Location.objects.filter(
                Q(name__icontains=location_slug) | Q(building__name__icontains=location_slug)))
        if start and end:
            queryset = queryset.filter(datetime_start__lte=end, datetime_end__gte=start)
        elif start:
            queryset = queryset.filter(datetime_start=start)
        elif end:
            queryset = queryset.filter(datetime_end=end)
        return queryset


class SitemapViewSet(Unchanged, viewsets.ReadOnlyModelViewSet):
    """ Use this endpoint to retrieve the redirect links to display in our sitemap """
    # The static website's sitemap reads this for its "Redirects" links. The custom pages are on that website, not here,
    # so asking for pages (type=page, or any category) finds nothing.
    authentication_classes = []

    @extend_schema(
        operation_id="Sitemap",
        parameters=[
            OpenApiParameter('type', OpenApiTypes.STR, OpenApiParameter.QUERY, False,
                             'Filter by link type. Only redirects are left, so "page" finds nothing.',
                             ['page', 'redirect']),
            OpenApiParameter('category', OpenApiTypes.STR, OpenApiParameter.QUERY, False,
                             'Filter by sitemap category. Only pages had one to filter by, so any category finds '
                             'nothing, "Redirects" included.')
        ],
        responses={
            # Written out: the serializer's own fields are the model's, and not the three it answers with.
            200: OpenApiResponse(inline_serializer('SitemapLink', fields={
                'title': serializers.CharField(allow_null=True),
                'path': serializers.CharField(),
                'category': serializers.CharField()
            }), description="Ok"),
            204: None
        },
        examples=[
            OpenApiExample(
                'Redirect', {"title": "Sharepoint", "path": "drive/", "category": "Redirects"}, response_only=True
            ),
        ]
    )
    def list(self, request):
        return _listed(self.get_queryset(), RedirectSerializer, 'No data was found for the specified parameters')

    def get_queryset(self):
        if self.request.query_params.get('type') == 'page' or self.request.query_params.get('category'):
            return ResizedRedirect.objects.none()
        return ResizedRedirect.objects.filter(sitemap=True)
