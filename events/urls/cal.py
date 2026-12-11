"""Calendar URLs, under ``/list/`` (namespace ``cal``): the public event list, the ``.ics`` feeds, and the JSON each list's calendar
view reads."""
from django.urls import re_path

from .. import cal
from ..states import State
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
    re_path(r'^json/public(/*?.*)*$', cal.PublicFacingCalJsonView.as_view(), name="api-public"),
    re_path(r'^json/findchief(/*?.*)*$', cal.FindChiefCalJsonView.as_view(), name="api-findchief"),
    re_path(r'^json/prerequest(/*?.*)*$', cal.StateCalJsonView.as_view(states=(State.EXPECTED,), perms=['events.approve_event']), name="api-prerequest"),
    re_path(r'^json/prospective(/*?.*)*$', cal.StateCalJsonView.as_view(states=(State.REQUESTED,), perms=['events.approve_event']), name="api-prospective"),
    re_path(r'^json/incoming(/*?.*)*$', cal.StateCalJsonView.as_view(states=(State.ACCEPTED,)), name="api-incoming"),
    re_path(r'^json/never-settled(/*?.*)*$', cal.NeverSettledCalJsonView.as_view(), name="api-never-settled"),
    re_path(r'^json/confirmed(/*?.*)*$', cal.StateCalJsonView.as_view(states=(State.CONFIRMED,)), name="api-confirmed"),
    re_path(r'^json/open(/*?.*)*$', cal.OpenCalJsonView.as_view(), name="api-open"),
    re_path(r'^json/unreviewed(/*?.*)*$', cal.UnreviewedCalJsonView.as_view(), name="api-unreviewed"),
    re_path(r'^json/closed(/*?.*)*$', cal.ClosedCalJsonView.as_view(), name="api-closed"),
    re_path(r'^json/allfuture(/*?.*)*$', cal.AllFutureCalJsonView.as_view(), name="api-all-future"),
    re_path(r'^json/all(/*?.*)*$', cal.AllCalJsonView.as_view(), name="api-all"),
    
]
