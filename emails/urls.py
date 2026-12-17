"""Web versions of meeting notices, under ``/email/``, linked from the emails, and the preview of every email."""
from django.urls import path, re_path

from . import views

app_name = 'emails'

urlpatterns = [
    re_path(r'^announce/(?P<slug>[-0-9a-f]+)/$', views.MeetingAnnounceView.as_view(),
        name="pre-meeting"),
    re_path(r'^announcecc/(?P<slug>[-0-9a-f]+)/$', views.MeetingAnnounceCCView.as_view(),
        name="post-meeting"),
    path('preview/', views.preview_list, name="preview-list"),
    path('preview/<slug:key>/', views.preview, name="preview"),
    path('preview/<slug:key>/html/', views.preview_html, name="preview-html"),
]
