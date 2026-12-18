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
    re_path(r'^temp-ids/$', views.temp_id_list, name='temp-ids'),
    re_path(r'^temp-ids/new/$', views.temp_id_new, name='temp-id-new'),
    re_path(r'^temp-ids/(?P<pk>[0-9]+)/$', views.temp_id_detail, name='temp-id'),
    re_path(r'^temp-ids/(?P<pk>[0-9]+)/decline/$', views.temp_id_decline, name='temp-id-decline'),
    re_path(r'^temp-ids/(?P<pk>[0-9]+)/(?P<step>approve|put-in|withdraw)/$', views.temp_id_step, name='temp-id-step'),
    re_path(r'^temp-ids/(?P<pk>[0-9]+)/hand-over/$', views.temp_id_hand_over, name='temp-id-hand-over'),
    re_path(r'^temp-cards/$', views.temp_cards, name='temp-cards'),
    re_path(r'^temp-cards/(?P<pk>[0-9]+)/(?P<change>returned|lost|found)/$', views.temp_card_change,
            name='temp-card-change'),
    re_path(r'^keys/$', views.keys, name='keys'),
    re_path(r'^keys/(?P<pk>[0-9]+)/(?P<kind>out|in|hand-off)/$', views.key_move, name='key-move'),
    re_path(r'^keys/(?P<pk>[0-9]+)/remind/$', views.key_remind, name='key-remind'),
    re_path(r'^readers/$', views.reader_list, name='readers'),
    re_path(r'^readers/new/$', views.reader_edit, name='reader-new'),
    re_path(r'^readers/(?P<pk>[0-9]+)/$', views.reader_edit, name='reader-edit'),
]
