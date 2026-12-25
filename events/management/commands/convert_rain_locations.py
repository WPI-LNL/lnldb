"""Turn the old made-up rain locations into rain plans.

Before events had a rain plan, people made extra locations named like "Quad (RAIN LOCATION: Alden)". This splits each
name into the two real places, gives every event that used it a main and a rain place, and takes the made-up one out of
the forms. Nothing is deleted, so it can be undone. It is optional, and runs whenever you choose::

    python manage.py convert_rain_locations --dry-run
    python manage.py convert_rain_locations
    python manage.py convert_rain_locations --undo

A name that doesn't match two real locations is listed for an officer to fix by hand, never guessed.
"""
import re

from django.core.management.base import BaseCommand
from django.db import transaction

from events.models import BaseEvent, EventLocation, Location, LocationRole

MAIN, RAIN = LocationRole.Purpose.MAIN, LocationRole.Purpose.RAIN
NAME = re.compile(r'^(?P<main>.+?)\s*\(\s*RAIN LOCATION:?\s*(?P<rain>[^)]+?)\s*\)\s*$', re.IGNORECASE)


class Command(BaseCommand):
    help = "Turn the old made-up rain locations into rain plans."

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="Say what would happen and change nothing.")
        parser.add_argument('--undo', action='store_true', help="Put the events back on the made-up locations.")

    def handle(self, *args, **options):
        with transaction.atomic():
            for made_up in Location.objects.filter(name__icontains='RAIN LOCATION').select_related('building'):
                (self.undo if options['undo'] else self.convert)(made_up)
            if options['dry_run']:
                transaction.set_rollback(True)
                self.stdout.write('Nothing was changed.')

    def find(self, name, near):
        """The one real location with this name, preferring the same building."""
        found = Location.objects.filter(name__iexact=name).exclude(name__icontains='RAIN LOCATION')
        here = found.filter(building=near)
        found = here if here.count() == 1 else found
        return found.get() if found.count() == 1 else None

    def places(self, made_up):
        """The two real locations a made-up one names, main then rain. None for one it doesn't name, or that isn't the
        only location of that name."""
        parts = NAME.match(made_up.name)
        return [self.find(parts[key], made_up.building) for key in ('main', 'rain')] if parts else [None, None]

    def convert(self, made_up):
        main, rain = self.places(made_up)
        if main is None or rain is None:
            self.stdout.write('Fix by hand: "%s" does not name two real locations.' % made_up.name)
            return
        roles = {purpose: LocationRole.objects.filter(purpose=purpose).first() for purpose in (MAIN, RAIN)}
        events = BaseEvent.objects.non_polymorphic().filter(location=made_up)
        count = events.count()
        for event in events:
            EventLocation.objects.create(event_id=event.pk, location=main, role=roles[MAIN], active=True)
            EventLocation.objects.create(event_id=event.pk, location=rain, role=roles[RAIN])
        events.update(location=main)
        made_up.show_in_wo_form = False
        made_up.save()
        self.stdout.write('"%s": %d events moved to %s, with %s for rain.' % (made_up.name, count, main, rain))

    def undo(self, made_up):
        main, rain = self.places(made_up)
        if main is None or rain is None:
            return
        events = BaseEvent.objects.non_polymorphic().filter(
            pk__in=EventLocation.objects.filter(location=main, role__purpose=MAIN).values('event')).filter(
            pk__in=EventLocation.objects.filter(location=rain, role__purpose=RAIN).values('event'))
        ids = list(events.values_list('pk', flat=True))
        BaseEvent.objects.non_polymorphic().filter(pk__in=ids).update(location=made_up)
        EventLocation.objects.filter(event__in=ids, role__purpose__in=(MAIN, RAIN)).delete()
        made_up.show_in_wo_form = True
        made_up.save()
        self.stdout.write('"%s": %d events put back.' % (made_up.name, len(ids)))
