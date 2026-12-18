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
        re_path(r'^remind/mtg/$', views.mknotice, name="email"),
        re_path(r'^remind/cc/$', views.mkccnotice, name="cc-email"),
        re_path(r'^remind/mtg/(?P<notice_id>\d+)/$', views.mknotice, name="email-edit"),
        re_path(r'^remind/cc/(?P<notice_id>\d+)/$', views.mkccnotice, name="cc-email-edit"),
        re_path(r'^remind/(?P<kind>mtg|cc)/(?P<notice_id>\d+)/cancel/$', views.cancel_notice, name="email-cancel"),
        re_path(r'^invite/$', views.download_invite, name="invite"),
        re_path(r'^download/(?P<att_id>\d+)/$', views.download_att, name="att-dl"),
        re_path(r'^file/(?P<att_id>\d+)/$', views.modify_att, name="att-edit"),
        re_path(r'^rm/(?P<att_id>\d+)/$', views.rm_att, name="att-rm"),
        re_path(r'^delete/$', views.DeleteMeeting.as_view(), name="delete")
    ]))
]
