"""Web versions of meeting notices, under ``/email/``, linked from the emails."""
from django.urls import re_path

from . import views

app_name = 'emails'

urlpatterns = [
    re_path(r'^announce/(?P<slug>[-0-9a-f]+)/$', views.MeetingAnnounceView.as_view(),
        name="pre-meeting"),
    re_path(r'^announcecc/(?P<slug>[-0-9a-f]+)/$', views.MeetingAnnounceCCView.as_view(),
        name="post-meeting"),
]
