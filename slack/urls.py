from django.urls import re_path
from . import api


app_name = "Slack"

urlpatterns = [
    re_path(r'^interactive-endpoint/$', api.handle_interaction, name="interactive-endpoint"),
    re_path(r'^events/$', api.handle_event, name="event-endpoint"),
]
