"""Lists the billed events whose price no longer matches their bill, for the Treasurer to look at.

Before prices were frozen, a change to a price list changed events that had already been billed. Freezing them kept the
totals as they were that day, so one that had moved stays moved, and this is the list of those. Changes nothing.
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from events.models import Event2019
from finance.models import dollars, money


class Command(BaseCommand):
    help = "List billed events whose price differs from their latest bill."

    def handle(self, *args, **options):
        drifted = []
        for event in Event2019.objects.filter(billings__isnull=False).distinct().order_by('datetime_start'):
            bill = event.billings.order_by('-date_billed', '-pk').first()
            if money(event.cost_total) != money(bill.amount):
                drifted.append((event, bill))
        for event, bill in drifted:
            self.stdout.write('%-8d %s  %-44s billed %12s  now %12s  %s' % (
                event.pk, timezone.localtime(event.datetime_start).date(), event.event_name[:44], dollars(bill.amount),
                dollars(event.cost_total), 'paid' if bill.date_paid else 'unpaid'))
        self.stdout.write('%d billed events differ from their latest bill.' % len(drifted))
