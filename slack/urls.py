"""Slack URLs, under ``/slack/``: the events endpoint Slack calls."""
from django.urls import re_path
from . import api


app_name = "Slack"

urlpatterns = [
    re_path(r'^events/$', api.handle_event, name="event-endpoint"),
]
