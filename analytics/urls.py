"""Event analytics URLs, under ``/db/analytics/``."""
from django.urls import re_path

from analytics import editing, views

urlpatterns = [
    re_path(r'^$', views.trends, name="trends"),
    re_path(r'^demand/$', views.demand, name="demand"),
    re_path(r'^crew/$', views.crew, name="crew"),
    re_path(r'^crew/people/$', views.people, name="people"),
    re_path(r'^rentals/$', views.rentals, name="rentals"),
    re_path(r'^events/$', views.events, name="events"),
    re_path(r'^charges/$', views.charges, name="charges"),
    re_path(r'^charges/review/$', editing.review, name="review"),
    re_path(r'^charges/(?P<source>rental|oneoff|multibill_charge)/(?P<pk>\d+)/$', editing.charge_edit,
            name="charge-edit"),
    re_path(r'^charges/(?P<source>rental|oneoff|multibill_charge)/(?P<pk>\d+)/split/$', editing.split, name="split"),
    re_path(r'^clients/$', editing.clients, name="clients"),
    re_path(r'^rules/$', editing.rules, name="rules"),
    re_path(r'^rules/new/$', editing.rule_edit, name="rule-new"),
    re_path(r'^rules/(?P<pk>\d+)/$', editing.rule_edit, name="rule-edit"),
    re_path(r'^rules/(?P<pk>\d+)/switch/$', editing.rule_switch, name="rule-switch"),
    re_path(r'^equipment/$', editing.equipment, name="equipment"),
    re_path(r'^events/(?P<pk>\d+)/exclude/$', editing.exclude, name="exclude"),
    re_path(r'^quality/$', editing.to_check, name="quality"),
    re_path(r'^workbook/$', views.workbook, name="workbook"),
    re_path(r'^work-split/$', views.work_split, name="work-split"),
    re_path(r'^activity/$', views.activity, name="activity"),
]
