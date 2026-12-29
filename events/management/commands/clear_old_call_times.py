"""Clear the call times on crew rows of events still to come, and of groups with an event still to come.

Run once, by hand, at the deploy (``docs/plans/crew-invites.md``, Phase 1). Migration ``events`` 0022_production_rows
copies the old crew chief "setup" time into ``Position.call_time``. That box was required, so it holds whatever got past
the form and says nothing about when to arrive, and calendar invites would start at it. Past events keep theirs as history. Each row is saved with
a history entry, and nobody is told, since nobody changes::

    python manage.py clear_old_call_times --dry-run
    python manage.py clear_old_call_times
"""
import reversion
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from events.models import Position


def old_call_times(now):
    """The crew rows to clear: on an event that hasn't started, or on a group with an event that hasn't."""
    return Position.objects.filter(call_time__isnull=False).filter(
        Q(event__datetime_start__gt=now) | Q(event__isnull=True, group__events__datetime_start__gt=now)).distinct()


class Command(BaseCommand):
    help = "Clear the old call times on crew rows of events and groups still to come."

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="Count them and change nothing.")

    def handle(self, *args, **options):
        rows = list(old_call_times(timezone.now()))
        if options['dry_run']:
            self.stdout.write('Would clear %d call times.' % len(rows))
            return
        with transaction.atomic(), reversion.create_revision():
            reversion.set_comment('Cleared an old call time')
            for position in rows:
                position.call_time = None
                position.save(update_fields=['call_time'])
        self.stdout.write('Cleared %d call times.' % len(rows))
