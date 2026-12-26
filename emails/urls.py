"""Under ``/email/``: the web versions of meeting notices, which the emails link to, the preview of every email, and the
letters' editor."""
from django.urls import path

from . import views

app_name = 'emails'

urlpatterns = [
    path('announce/<uuid:slug>/', views.MeetingAnnounceView.as_view(), name="pre-meeting"),
    path('announce/<uuid:slug>/calendar/', views.meeting_calendar, name="pre-meeting-calendar"),
    path('announcecc/<uuid:slug>/', views.MeetingAnnounceCCView.as_view(), name="post-meeting"),
    path('preview/', views.preview_list, name="preview-list"),
    path('preview/<slug:key>/', views.preview, name="preview"),
    path('preview/<slug:key>/html/', views.preview_html, name="preview-html"),
    path('preview/<slug:key>/edit/', views.letter_edit, name="letter-edit"),
    path('preview/<slug:key>/draft/', views.letter_draft, name="letter-draft"),
]
