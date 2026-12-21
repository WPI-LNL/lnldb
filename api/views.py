# -*- coding: utf-8 -*-
"""The API's endpoints, under ``/api/v1/``: officers, office hours, the weekly meetings, website notices, events and the
sitemap.

All are public and read-only (no authentication). Each viewset's docstring and ``extend_schema`` text is the public
reference at ``/api/schema/swagger/``, so write them for the club's web developers. Events leave out sensitive, test
and unapproved events.
"""
from __future__ import unicode_literals

from django.db.models import Q
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.utils import timezone
from rest_framework import viewsets, status, serializers
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, ParseError
from drf_spectacular.utils import extend_schema_view, extend_schema, OpenApiParameter, OpenApiTypes, OpenApiResponse, \
    OpenApiExample, inline_serializer

from accounts.models import Officer
from events import office_hours, terms
from events.models import Term
from meetings import terms as meeting_terms
from events.models import Event2019, Location
from events.visibility import public
from events.states import BEFORE_REVIEW
from data.models import Notification, ResizedRedirect
from .serializers import OfficerSerializer, HourSerializer, MeetingSerializer, NotificationSerializer, \
    EventSerializer, RedirectSerializer
from . import examples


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
                'options', OpenApiTypes.STR, OpenApiParameter.QUERY, False, "Additional fields to include in response",
                style='simple'
            )
        ],
        responses={
            200: OpenApiResponse(OfficerSerializer, description="Ok"),
            404: OpenApiResponse(description="Not found")
        }
    )
)
class OfficerViewSet(viewsets.ReadOnlyModelViewSet):
    """ Use this endpoint to get a list of the club's officers """
    serializer_class = OfficerSerializer
    authentication_classes = []
    lookup_field = 'title'

    def get_queryset(self):
        queryset = Officer.objects.filter(user__groups__name="Officer").exclude(user__isnull=True) \
            .select_related('user', 'img').order_by('title')
        title = self.request.query_params.get('title', None)
        first_name = self.request.query_params.get('first_name', None)
        last_name = self.request.query_params.get('last_name', None)
        if title is not None:
            queryset = queryset.filter(title__iexact=title)
        if first_name is not None:
            queryset = queryset.filter(user__first_name__iexact=first_name)
        if last_name is not None:
            queryset = queryset.filter(user__last_name__iexact=last_name)
        if queryset.count() == 0:
            raise NotFound(detail='Not found', code=404)
        return queryset


class MeetingViewSet(viewsets.ReadOnlyModelViewSet):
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
                [{'name': 'General Body Meetings (GBMs)', 'day': 3, 'day_name': 'Wednesday', 'start': '17:00:00',
                  'end': '18:00:00', 'when': 'Wednesdays, 5 to 6 PM', 'location': 'Room 219',
                  'building': 'Example Hall', 'term': 'B26', 'term_classes_start': '2026-10-19',
                  'term_classes_end': '2026-12-11'}],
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
        rows = meeting_terms.public_meetings(term)
        if not rows:
            return Response({'204': 'No meetings are set for that term'}, status=status.HTTP_204_NO_CONTENT)
        return Response(MeetingSerializer(rows, many=True).data)

    def get_queryset(self):
        return meeting_terms.public_meetings()


class HourViewSet(viewsets.ReadOnlyModelViewSet):
    """Use this endpoint to get our officers' office hours: those of the officers on exec now, for the term whose classes
    are on now, or between terms the next one to start."""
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
            OpenApiParameter("start", OpenApiTypes.TIME, OpenApiParameter.QUERY, False, "The start time"),
            OpenApiParameter("end", OpenApiTypes.TIME, OpenApiParameter.QUERY, False, "The end time")
        ],
        responses={
            200: OpenApiResponse(HourSerializer),
            204: None,
            400: OpenApiResponse(description="Bad request")
        },
        examples=[
            OpenApiExample(
                'Example with start and end time',
                [{'officer': 'President', 'day': 4, 'hour_start': '13:30:00', 'hour_end': '15:30:00'}],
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
        if queryset.count() == 0:
            content = {'204': 'No entries were found for the specified parameters'}
            return Response(content, status=status.HTTP_204_NO_CONTENT)
        serializer = HourSerializer(queryset, many=True)
        return Response(serializer.data)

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
        if start is not None and end is None:
            queryset = queryset.filter(hour_start=start)
        if end is not None and start is None:
            queryset = queryset.filter(hour_end=end)
        return queryset


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    """ Use this endpoint to fetch notifications for the website """
    authentication_classes = []

    @extend_schema(
        operation_id="Site Notifications",
        parameters=[
            OpenApiParameter(
                'project_id', OpenApiTypes.STR, OpenApiParameter.QUERY, True,
                "Unique identifier for the application accessing the endpoint"
            ),
            OpenApiParameter(
                'page_id', OpenApiTypes.STR, OpenApiParameter.QUERY, True,
                "Unique identifier assigned to the calling view"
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
            204: None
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
        queryset = self.get_queryset()
        if queryset.count() == 0:
            content = {'204': 'No alerts were found for the specified parameters'}
            return Response(content, status=status.HTTP_204_NO_CONTENT)
        serializer = NotificationSerializer(queryset, many=True)
        return Response(serializer.data)

    def get_queryset(self):
        queryset = Notification.objects.filter(target__iexact='all')
        project = self.request.query_params.get('project_id', None)
        page = self.request.query_params.get('page_id', None)
        dirs = self.request.query_params.get('directory', None)
        if project is None or project != "LNL":
            raise NotFound(detail='Invalid project id', code=404)
        if page is None:
            raise ParseError(detail='Page ID is required', code=400)
        queryset |= Notification.objects.filter(target=page)
        if dirs not in [None, '']:
            directories = dirs.split('/')
            queryset |= Notification.objects.filter(target__in=directories)
        return queryset.filter(expires__gt=timezone.now())


class EventViewSet(viewsets.ReadOnlyModelViewSet):
    """ Use this endpoint to retrieve event objects """
    serializer_class = EventSerializer
    authentication_classes = []

    # Read-only: new events come through the workorder, not the API.
    @extend_schema(
        operation_id="Events",
        parameters=[
            OpenApiParameter('id', OpenApiTypes.INT, OpenApiParameter.QUERY, False, "Retrieve an event by its pk value"),
            OpenApiParameter('name', OpenApiTypes.STR, OpenApiParameter.QUERY, False, "Filter by event name"),
            OpenApiParameter('location', OpenApiTypes.STR, OpenApiParameter.QUERY, False, "Filter by location"),
            OpenApiParameter('start', OpenApiTypes.DATETIME, OpenApiParameter.QUERY, False, "Filter by start time"),
            OpenApiParameter('end', OpenApiTypes.DATETIME, OpenApiParameter.QUERY, False, "Filter by end time"),
        ],
        responses={
            200: EventSerializer,
            204: None,
            400: OpenApiResponse(description="Bad request")
        },
        examples=[
            OpenApiExample(
                'Event',
                [{"id": 21, "event_name": "Test Event", "description": "A test event", "location": "Library",
                  "datetime_start": "2021-01-01T04:00:00.000Z", "datetime_end": "2021-01-01T06:00:00.000Z",
                  "time_unknown": False}],
                description='If both "start" and "end" are provided, only events that fall fully within the specified '
                            'time span will be returned.',
                response_only=True
            )
        ]
    )
    def list(self, request):
        try:
            queryset = self.get_queryset()
        except (ValidationError, ValueError):
            content = {'400': 'Bad request. Please ensure that the id is a number and that start and end are valid times.'}
            return Response(content, status=status.HTTP_400_BAD_REQUEST)
        if queryset.count() == 0:
            content = {'204': 'No events could be found with the specified parameters'}
            return Response(content, status=status.HTTP_204_NO_CONTENT)
        serializer = EventSerializer(queryset, many=True)
        return Response(serializer.data)

    def get_queryset(self):
        queryset = public(Event2019.objects.select_related('location')).order_by('id')
        event_id = self.request.query_params.get('id', None)
        name = self.request.query_params.get('name', None)
        location_slug = self.request.query_params.get('location', None)
        start = self.request.query_params.get('start', None)
        end = self.request.query_params.get('end', None)
        default = True
        if event_id:
            return queryset.filter(pk=event_id)
        if name:
            default = False
            queryset = queryset.filter(event_name__icontains=name)
        if location_slug:
            search = Event2019.objects.none()
            for location in Location.objects.filter(Q(name__icontains=location_slug) |
                                                    Q(building__name__icontains=location_slug)):
                default = False
                search |= queryset.filter(location=location)
            queryset = search
        if start and end:
            default = False
            queryset = queryset.filter(datetime_start__lte=end, datetime_end__gte=start)
        elif start:
            default = False
            queryset = queryset.filter(datetime_start=start)
        elif end:
            default = False
            queryset = queryset.filter(datetime_end=end)

        if default is True:
            queryset = queryset.filter(datetime_end__gt=timezone.now(), state__in=BEFORE_REVIEW)
        return queryset


class SitemapViewSet(viewsets.ReadOnlyModelViewSet):
    """ Use this endpoint to retrieve the redirect links to display in our sitemap """
    # The static website's sitemap reads this for its "Redirects" links. It once listed custom pages too; those moved
    # to the static website, so asking for pages (type=page, or any category) finds nothing.
    authentication_classes = []

    @extend_schema(
        operation_id="Sitemap",
        parameters=[
            OpenApiParameter('type', OpenApiTypes.STR, OpenApiParameter.QUERY, False,
                             'Filter by link type. Only redirects are left, so "page" finds nothing.',
                             ['page', 'redirect']),
            OpenApiParameter('category', OpenApiTypes.STR, OpenApiParameter.QUERY, False,
                             'Filter by sitemap category. Redirects have none, so any category finds nothing.')
        ],
        responses={
            200: OpenApiResponse(RedirectSerializer, description="Ok"),
            204: None
        },
        examples=[
            OpenApiExample(
                'Redirect', [{"title": "Sharepoint", "path": "drive/", "category": "Redirects"}], response_only=True
            ),
        ]
    )
    def list(self, request):
        redirects = self.get_queryset()
        if not redirects.exists():
            content = {'204': 'No data was found for the specified parameters'}
            return Response(content, status=status.HTTP_204_NO_CONTENT)
        return Response(RedirectSerializer(redirects, many=True).data)

    def get_queryset(self):
        if self.request.query_params.get('type') == 'page' or self.request.query_params.get('category'):
            return ResizedRedirect.objects.none()
        return ResizedRedirect.objects.filter(sitemap=True)
