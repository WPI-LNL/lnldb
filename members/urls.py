"""Training URLs, under ``/db/members/training/``, and the authorization list."""
from django.conf.urls import include
from django.urls import re_path

from . import views

urlpatterns = [
    re_path(r'^db/members/training/', include(([
        re_path(r'^list/$', views.training_list, name="list"),
        re_path(r'^listall/$', views.training_list_all, name="listall"),
        re_path(r'^enter/$', views.enter_training, name="entry"),
        re_path(r'^sessions/$', views.session_list, name="sessions"),
        re_path(r'^sessions/(?P<pk>[0-9]+)/$', views.session_detail, name="session"),
        re_path(r'^sessions/(?P<pk>[0-9]+)/edit/$', views.session_edit, name="session-edit"),
        re_path(r'^sessions/(?P<pk>[0-9]+)/add/$', views.session_add_people, name="session-add"),
        re_path(r'^sessions/(?P<pk>[0-9]+)/delete/$', views.session_delete, name="session-delete"),
        re_path(r'^person/(?P<pk>[0-9]+)/edit/$', views.trainee_edit, name="trainee-edit"),
        re_path(r'^person/(?P<pk>[0-9]+)/expire/$', views.trainee_expire, name="trainee-expire"),
        re_path(r'^person/(?P<pk>[0-9]+)/remove/$', views.trainee_remove, name="trainee-remove"),
        re_path(r'^person/(?P<pk>[0-9]+)/revoke/$', views.revoke_training, name="revoke"),
        re_path(r'^person/(?P<pk>[0-9]+)/restore/$', views.restore_training, name="restore"),
    ], 'members'), namespace="training")),
    re_path(r'^db/members/authorization/$', views.authorization, name="authorization"),
]
