"""Calendar URLs, under ``/list/`` (namespace ``cal``): the public event list, the ``.ics`` feeds, and the JSON the
calendars draw."""
from django.urls import re_path

from .. import cal
from ..views import list as list_views

app_name = 'lnldb'

urlpatterns = [
    re_path(r'^$', list_views.public_facing, name="list"),
    re_path(r'^feed.ics$', cal.EventFeed(), name='feed'),
    re_path(r'^feed_full.ics$', cal.FullEventFeed(), name='feed-full'),
    re_path(r'^feed_light.ics$', cal.LightEventFeed(), name='feed-light'),
    re_path(r'^my/(?P<user_id>[0-9]+)/(?P<key>[\w-]+)/(?P<which>calls|members|exec|hours)\.ics$', cal.PersonalFeed(),
            name='feed-personal'),
    re_path(r'^json/everything/$', cal.EverythingCalJsonView.as_view(), name="api-everything"),
    re_path(r'^json/public/$', cal.PublicFacingCalJsonView.as_view(), name="api-public"),
    re_path(r'^json/(?P<status>[a-z-]+)/$', cal.ListCalJsonView.as_view(), name="api-list"),
]
