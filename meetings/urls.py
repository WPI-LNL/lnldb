"""Meeting URLs, under ``/db/meetings/``."""
from django.conf.urls import include
from django.urls import re_path

from . import views

app_name = 'meetings'

urlpatterns = [
    re_path(r'^new/$', views.newattendance, name="new"),
    re_path(r'^$', views.listattendance, name="list"),
    re_path(r'^page/(?P<page>\d+)/$', views.listattendance, name="list_bypage"),
    re_path(r'^(?P<mtg_id>\d+)/', include([
        re_path(r'^$', views.viewattendance, name="detail"),
        re_path(r'^edit/$', views.editattendance, name="edit"),
        re_path(r'^edit/autosave/$', views.autosave, name="autosave"),
        re_path(r'^notes/$', views.notes, name="notes"),
        re_path(r'^notice/new/$', views.mknotice, name="email"),
        re_path(r'^crew-list/new/$', views.mkccnotice, name="cc-email"),
        re_path(r'^notice/(?P<notice_id>\d+)/$', views.mknotice, name="email-edit"),
        re_path(r'^crew-list/(?P<notice_id>\d+)/$', views.mkccnotice, name="cc-email-edit"),
        re_path(r'^(?P<kind>notice|crew-list)/(?P<notice_id>\d+)/cancel/$', views.cancel_notice, name="email-cancel"),
        re_path(r'^invite/$', views.download_invite, name="invite"),
        re_path(r'^download/(?P<att_id>\d+)/$', views.download_att, name="att-dl"),
        re_path(r'^file/(?P<att_id>\d+)/$', views.modify_att, name="att-edit"),
        re_path(r'^file/(?P<att_id>\d+)/remove/$', views.rm_att, name="att-rm"),
        re_path(r'^delete/$', views.DeleteMeeting.as_view(), name="delete")
    ]))
]
