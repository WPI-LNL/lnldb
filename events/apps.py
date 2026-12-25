"""Events app setup: connects the signals, has the permission rules count saved rows (``perms.listen``), and registers
2012 events, clients and crew chief reports with django-watson.

Nothing searches through watson any more (site search is ``data/search.py``), but it still re-indexes on every
save. It goes in a later phase of ``docs/plans/dead-code-cleanup.md``.
"""
from django.apps import AppConfig

from watson import search

__author__ = 'Jake'


class EventsConfig(AppConfig):
    name = 'events'
    verbose_name = "Events Module"

    def ready(self):
        Event = self.get_model('Event')
        CCReport = self.get_model('CCReport')
        Organization = self.get_model('Organization')

        from .visibility import LISTED
        search.register(Event.objects.filter(visibility__in=LISTED),
            store=('id',
                   'datetime_nice',
                   'description',
                   'location__name',
                   'org',
                   'status',
                   'service_categories'))
        search.register(Organization)
        search.register(CCReport)
        from . import signals # NOQA
        from .perms import listen
        listen()
