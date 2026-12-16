# -*- coding: utf-8 -*-
"""The API's endpoints, under ``/api/v1/``: officers, office hours, website notices, events and the sitemap.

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
from events import office_hours
from events.models import Event2019, Location
from events.visibility import public
from events.states import BEFORE_REVIEW
from data.models import Notification, ResizedRedirect
from pages.models import Page
from .serializers import OfficerSerializer, HourSerializer, NotificationSerializer, EventSerializer, \
    RedirectSerializer, CustomPageSerializer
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
        queryset = Officer.objects.filter(user__groups__name="Officer").exclude(user__isnull=True).order_by('title')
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
        except ValidationError:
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
        queryset = office_hours.showing().order_by('day', 'hour_start')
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
        return queryset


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
            204: None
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
        queryset = self.get_queryset()
        if queryset.count() == 0:
            content = {'204': 'No events could be found with the specified parameters'}
            return Response(content, status=status.HTTP_204_NO_CONTENT)
        serializer = EventSerializer(queryset, many=True)
        return Response(serializer.data)

    def get_queryset(self):
        queryset = public(Event2019.objects.all()).order_by('id')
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
    """ Use this endpoint to retrieve a list of custom pages and redirect links to display in our sitemap """
    authentication_classes = []

    @extend_schema(
        operation_id="Sitemap",
        parameters=[
            OpenApiParameter('type', OpenApiTypes.STR, OpenApiParameter.QUERY, False, 'Filter by link type',
                             ['page', 'redirect']),
            OpenApiParameter('category', OpenApiTypes.STR, OpenApiParameter.QUERY, False, 'Filter by sitemap category')
        ],
        responses={
            200: OpenApiResponse([CustomPageSerializer, RedirectSerializer], description="Ok"),
            204: None
        },
        examples=[
            OpenApiExample(
                'Page', [{"title": "Example Page", "path": "example", "category": "Support"}], response_only=True
            ),
            OpenApiExample(
                'Redirect', [{"title": "Sharepoint", "path": "drive/", "category": "Redirects"}], response_only=True,
                description='**Note:** Redirects cannot be filtered by category. If "category" is set, the value of '
                            '"type" will be ignored and pages will be returned instead.'
            ),
            OpenApiExample(
                'Both',
                [{"title": "Example Page", "path": "example", "category": "Support"},
                 {"title": "Sharepoint", "path": "sharepoint/", "category": "Redirects"}],
                description='**Note:** Redirects cannot be filtered by category. If "category" is set, the value of '
                            '"type" will be ignored and only pages will be returned.'
            )
        ]
    )
    def list(self, request):
        (pages, redirects) = self.get_queryset()
        if pages.count() == 0 and redirects.count() == 0:
            content = {'204': 'No data was found for the specified parameters'}
            return Response(content, status=status.HTTP_204_NO_CONTENT)
        page_serializer = CustomPageSerializer(pages, many=True)
        redirect_serializer = RedirectSerializer(redirects, many=True)

        data = page_serializer.data + redirect_serializer.data
        return Response(data)

    def get_queryset(self):
        pages = Page.objects.filter(sitemap=True)
        redirects = ResizedRedirect.objects.filter(sitemap=True)

        link_type = self.request.query_params.get('type', None)
        category = self.request.query_params.get('category', None)

        if category not in [None, '']:
            pages = pages.filter(sitemap_category__icontains=category)
            redirects = ResizedRedirect.objects.none()
            link_type = 'page'
        if link_type == 'page':
            return pages, ResizedRedirect.objects.none()
        elif link_type == 'redirect':
            return Page.objects.none(), redirects
        return pages, redirects
