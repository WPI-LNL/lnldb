"""Event analytics URLs, under ``/db/analytics/``."""
from django.urls import re_path
from django.views.generic import RedirectView

from analytics import views

urlpatterns = [
    re_path(r'^$', RedirectView.as_view(pattern_name='analytics:work-split'), name="home"),
    re_path(r'^work-split/$', views.work_split, name="work-split"),
    re_path(r'^activity/$', views.activity, name="activity"),
]
