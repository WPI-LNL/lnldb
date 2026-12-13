"""Event analytics URLs, under ``/db/analytics/``."""
from django.urls import re_path

from analytics import views

urlpatterns = [
    re_path(r'^$', views.trends, name="trends"),
    re_path(r'^rentals/$', views.rentals, name="rentals"),
    re_path(r'^events/$', views.events, name="events"),
    re_path(r'^charges/$', views.charges, name="charges"),
    re_path(r'^work-split/$', views.work_split, name="work-split"),
    re_path(r'^activity/$', views.activity, name="activity"),
]
