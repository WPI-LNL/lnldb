"""Client URLs, under ``/db/clients/``."""
from django.conf.urls import include
from django.urls import re_path
from django.views.generic import RedirectView

from .. import views

app_name = 'lnldb'

urlpatterns = [
    re_path(r'^$', views.orgs.vieworgs, name="list"),
    re_path(r'^add/$', views.orgs.addeditorgs, name="add"),
    re_path(r'^(?P<org_id>[0-9]+)/', include([
        re_path(r'^$', views.orgs.orgdetail, name="detail"),
        re_path(r'^edit/$', views.orgs.addeditorgs, name="edit"),
        re_path(r'^check/$', views.orgs.check_details, name="check"),
        re_path(r'^type/$', views.orgs.set_client_type, name="client-type"),
        re_path(r'^verify/$', views.orgs.OrgVerificationCreate.as_view(), name="verify"),
    ])),

    # Old addresses. Each redirects permanently and has no name, so nothing new links to it. Each batch has its
    # date, so it can be removed a few years later.

    # Oct 2016
    re_path(r'^edit/(\d+)/$', RedirectView.as_view(pattern_name="orgs:edit", permanent=True))

]
