"""A person's own pages, under ``/my/``: calls, requests, events, crew chief reports, hours, clients, office hours
and the post-event survey."""
from django.views.generic import RedirectView
from django.conf.urls import include
from django.urls import re_path

from .. import views

app_name = 'lnldb'

# prefix: /my/
urlpatterns = [
    re_path(r'^calls/$', views.crew.my_calls, name="calls"),
    re_path(r'^requests/$', views.my.my_requests, name="requests"),
    re_path(r'^workorders/$', RedirectView.as_view(pattern_name='my:requests', permanent=True, query_string=True)),  # its address until 2026-12-27
    re_path(r'^requests/attach/(?P<id>[0-9]+)/$', views.flow.assignattach_external, name="event-attach"),

    re_path(r'^office-hours/$', views.my.office_hours, name="office-hours"),

    re_path(r'^orgs/', include([
        re_path(r'^$', views.my.myorgs, name="orgs"),
        re_path(r'^form/$', views.my.myorgform, name="org-request"),
        re_path(r'^(?P<id>[0-9]+)/$', views.orgs.orgedit, name="org-edit"),
        re_path(r'^transfer/(?P<id>[0-9]+)/$', views.orgs.org_mkxfer, name="org-transfer"),
        re_path(r'^transfer/(?P<idstr>[0-9a-f]+)/accept/$', views.orgs.org_acceptxfer,
            name="org-accept"),
    ])),

    re_path(r'^events/', include([
        re_path(r'^$', views.my.myevents, name="events"),

        # A crew chief's pages for one event, some of which also exist under /db/events/ and could be merged with
        # those. A person's own hours on it (share-hours) and the client's survey are here too.
        re_path(r'^(?P<eventid>[0-9]+)/files/$', views.my.eventfiles, name="event-files"),
        re_path(r'^(?P<eventid>[0-9]+)/report/$', views.reports.my_report, name="report"),
        re_path(r'^group/(?P<group_id>[0-9]+)/report/$', views.reports.my_group_report, name="group-report"),
        re_path(r'^(?P<eventid>[0-9]+)/hours/$', views.my.hours_list, name="hours-list"),
        re_path(r'^(?P<id>[0-9]+)/hours/mine/$', views.crew.share_hours, name="share-hours"),
        re_path(r'^(?P<eventid>[0-9]+)/hours/bulk/$', views.my.hours_bulk,
            name="hours-bulk"),
        re_path(r'^(?P<eventid>[0-9]+)/hours/new/$', views.my.hours_mk, name="hours-new"),
        re_path(r'^(?P<eventid>[0-9]+)/hours/mk/$', RedirectView.as_view(pattern_name='my:hours-new', permanent=True, query_string=True)),  # until 2026-12-17
        re_path(r'^(?P<eventid>[0-9]+)/hours/(?P<userid>[0-9]+)$', views.my.hours_edit,
            name="hours-edit"),
        re_path(r'^(?P<eventid>[0-9]+)/survey/$', views.my.survey,
            name="post-event-survey"),
        re_path(r'^survey/success/$', views.my.survey_success, name="survey-success"),
        re_path(r'^group/(?P<group_id>[0-9]+)/survey/$', views.my.group_survey, name="group-survey"),
    ])),

]
