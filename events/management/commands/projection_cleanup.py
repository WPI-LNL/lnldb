"""Move the events that are really films to the Film kind, only the ones a person marks (docs/plans/projection-by-kind.md,
After the deploy). Some events that book a projection service are Events on purpose, such as a film on the quad, so
nothing moves by default.

Run once on production after the deploy, then delete this command and its test::

    python manage.py projection_cleanup list events.csv    # changes nothing
    (the Head Projectionist, with the VP, puts an x in the move column of each film)
    python manage.py projection_cleanup move events.csv    # shows what it will do, then asks

It changes only the kind, and takes off a sub-type that belongs to the old kind. It never changes what a kind sets on a
new event (LNL's own event, visibility, LNL Contact, price list), and each change is in the event's history. A row not
marked, or an event changed since the list was made
(its history moved on, or it isn't an Event that books projection any more), is left alone. The file holds real
event and client names: keep it off the repository and delete it when done.
"""
import csv

import reversion
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from reversion.models import Version

COLUMNS = ['id', 'date', 'name', 'kind', 'services', 'client', 'move', 'version']


def candidates():
    """Events that book a projection service but aren't films, oldest first."""
    from events.models import BOOKS_PROJECTION, HAS_PROJECTION, BaseEvent
    ids = BaseEvent.objects.filter(BOOKS_PROJECTION).exclude(HAS_PROJECTION).values('pk')
    return BaseEvent.objects.filter(pk__in=ids).select_related('kind').order_by('datetime_start', 'pk')


def version_of(event):
    """The newest history entry's id, so a move can tell the event hasn't changed since the list was made."""
    latest = Version.objects.get_for_object(event).order_by('-pk').first()
    return str(latest.pk) if latest else ''


def services_of(event):
    """What the event books, for the list: its services, or for a 2012 event the kinds of service."""
    lines = getattr(event, 'serviceinstance_set', None)
    if lines is not None:
        return ', '.join(str(line.service) for line in lines.all())
    return ', '.join(str(category) for category in event.categories)


class Command(BaseCommand):
    help = "List the events that book projection but aren't films, or move the ones marked to the Film kind."

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['list', 'move'])
        parser.add_argument('file')
        parser.add_argument('--yes', action='store_true', help="Move without asking (for tests).")

    def handle(self, *args, action, file, yes, **options):
        if action == 'list':
            return self.write_list(file)
        return self.move(file, yes)

    def write_list(self, file):
        from finance.reports import csv_cell  # finance imports the events models
        count = 0
        with open(file, 'w', newline='', encoding='utf-8-sig') as out:
            writer = csv.writer(out)
            writer.writerow(COLUMNS)
            for event in candidates():
                client = getattr(event, 'org_to_be_billed', None) or ''
                day = timezone.localtime(event.datetime_start).date() if event.datetime_start else ''
                writer.writerow([event.pk, day, csv_cell(event.event_name), event.kind, services_of(event),
                                 csv_cell(str(client)), '', version_of(event)])
                count += 1
        self.stdout.write("Listed %d events in %s. Put an x in the move column of each film, then run move." % (
            count, file))

    def move(self, file, yes):
        from events.models import EventKind
        film = EventKind.for_purpose(EventKind.Purpose.FILM)
        if film is None:
            raise CommandError("No kind is marked Film in the admin.")
        with open(file, newline='', encoding='utf-8-sig') as given:  # utf-8-sig also reads Excel's "CSV UTF-8"
            rows = list(csv.DictReader(given))
        if not rows or set(COLUMNS) - set(rows[0]):
            raise CommandError("That isn't a list this command made: it needs the columns %s." % ', '.join(COLUMNS))
        still = {event.pk: event for event in candidates()}
        moving, skipped = [], []
        for row in rows:
            if not row['move'].strip():
                continue
            event = still.get(int(row['id']))
            if event is None:
                skipped.append("%s (%s): not an Event that books projection any more" % (row['name'], row['id']))
            elif version_of(event) != row['version']:
                skipped.append("%s (%s): changed since the list was made" % (row['name'], row['id']))
            else:
                moving.append(event)
        for line in skipped:
            self.stdout.write("Left alone, " + line)
        for event in moving:
            self.stdout.write("Will move to %s: %s (%s), %s" % (film, event.event_name, event.pk, event.kind))
        if not moving:
            self.stdout.write("Nothing to move.")
            return
        if not yes and input("Move these %d events? Type yes: " % len(moving)).strip().lower() != 'yes':
            self.stdout.write("Nothing moved.")
            return
        with transaction.atomic(), reversion.create_revision():
            for event in moving:
                event.kind = film
                if event.subtype_id and event.subtype.kind_id != film.pk:
                    event.subtype = None  # a sub-type of the old kind isn't one of Film's
                event.save(update_fields=['kind', 'subtype'])
            reversion.set_comment("Kind changed to %s: it is a film (projection cleanup)" % film)
        self.stdout.write("Moved %d events to %s." % (len(moving), film))
