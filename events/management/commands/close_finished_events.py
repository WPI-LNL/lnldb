"""Close the current events that were reviewed long ago and have nothing left to bill or collect, but were never closed.

Run once, by hand, after the migration that gave events their statuses. It closes an event only when finance shows its
bill paid, or No bill needed, and the Billing page's own Close would agree (a bill marked paid whose money hasn't
arrived stays open). The rest stay Reviewed for the Billing page::

    python manage.py close_finished_events --dry-run
    python manage.py close_finished_events
"""
import reversion
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Close reviewed events that are paid or need no bill."

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="List them and change nothing.")

    def handle(self, *args, **options):
        from finance.billing import closable_items, close_item, close_refusal, closing_events

        closed = 0
        for item in closable_items():
            names = ', '.join('%s (%s)' % (event.event_name, event.pk) for event in item.events)
            refusal = close_refusal(item)
            if refusal:
                self.stdout.write('Left open, %s: %s' % (refusal, names))
                continue
            if options['dry_run']:
                closing = closing_events(item)
                if closing:
                    self.stdout.write('Would close: %s' % ', '.join(
                        '%s (%s)' % (event.event_name, event.pk) for event in closing))
                closed += len(closing)
                continue
            with reversion.create_revision():
                closed += len(close_item(item, None))
                reversion.set_comment('Closed')
        self.stdout.write('%s %d events.' % ('Would close' if options['dry_run'] else 'Closed', closed))
