"""Card access URLs, under ``/db/members/access/``."""
from django.urls import re_path

from . import views

app_name = 'access'

urlpatterns = [
    re_path(r'^$', views.access_list, name='list'),
    re_path(r'^new/$', views.access_new, name='new'),
    re_path(r'^(?P<pk>[0-9]+)/edit/$', views.access_edit, name='edit'),
    re_path(r'^requests/$', views.request_list, name='requests'),
    re_path(r'^requests/(?P<pk>[0-9]+)/$', views.request_detail, name='request'),
    re_path(r'^requests/(?P<pk>[0-9]+)/file/$', views.request_file, name='request-file'),
    re_path(r'^readers/$', views.reader_list, name='readers'),
    re_path(r'^readers/upload/$', views.reader_upload, name='reader-upload'),
]
