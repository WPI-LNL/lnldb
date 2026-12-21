"""Under ``/email/``: the web versions of meeting notices, which the emails link to, the preview of every email, and the
letters' editor."""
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
    path('preview/<slug:key>/edit/', views.letter_edit, name="letter-edit"),
    path('preview/<slug:key>/draft/', views.letter_draft, name="letter-draft"),
]
