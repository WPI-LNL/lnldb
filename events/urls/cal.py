"""Calendar URLs, under ``/list/`` (namespace ``cal``): the public event list, the ``.ics`` feed, and the JSON the
calendars draw."""
from django.urls import re_path

from .. import cal
from ..views import list as list_views

app_name = 'lnldb'

urlpatterns = [
    re_path(r'^$', list_views.public_facing, name="list"),
    re_path(r'^feed\.ics$', cal.EventFeed(), name='feed'),
    re_path(r'^json/everything/$', cal.EverythingCalJsonView.as_view(), name="api-everything"),
    re_path(r'^json/public/$', cal.PublicFacingCalJsonView.as_view(), name="api-public"),
]
