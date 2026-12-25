"""Meetings app setup: registers meetings with django-watson, which nothing searches through any more."""
from django.apps import AppConfig
from watson import search


class MeetingsConfig(AppConfig):
    name = 'meetings'
    verbose_name = "Meetings Module"

    def ready(self):
        # noinspection PyPep8Naming
        Meeting = self.get_model('Meeting')
        # Closed minutes stay in the meeting's own row, read only by the pages that check who is asking.
        search.register(Meeting, exclude=('minutes_private',))
