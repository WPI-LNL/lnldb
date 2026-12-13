"""Classify the charge lines no rule has decided yet, or with ``--all`` every one a rule decided."""
from django.core.management.base import BaseCommand

from analytics.classify import Rules, ensure_classified, line_for_multibill_charge, line_for_oneoff, line_for_rental
from events.models import EventArbitrary, Rental
from finance.models import MultiBillingCharge


def stored_lines(everything=False):
    """Every rental, one-off charge and multi-bill charge as a line; without ``everything``, only those with no
    classification yet."""
    rentals = Rental.objects.select_related('event', 'vendor')
    oneoffs = EventArbitrary.objects.select_related('event')
    charges = MultiBillingCharge.objects.select_related('multibilling')
    if not everything:
        rentals = rentals.filter(classification__isnull=True)
        oneoffs = oneoffs.filter(classification__isnull=True)
        charges = charges.filter(classification__isnull=True)
    prices = {}
    lines = [line_for_rental(row) for row in rentals] + [line_for_oneoff(row) for row in oneoffs]
    return lines + [line_for_multibill_charge(row, prices) for row in charges]


def describe(decision):
    if decision is None:
        return 'nothing'
    if decision.equipment_type is not None:
        return '%s (%s)' % (decision.kind, decision.equipment_type)
    return str(decision.kind)


class Command(BaseCommand):
    help = ("Classify rentals, one-off charges and multi-bill charges by the rules. Lines a person classified or "
            "accepted are never changed.")

    def add_arguments(self, parser):
        parser.add_argument('--all', action='store_true',
                            help="Run the rules again on every line a rule decided, not only new ones.")
        parser.add_argument('--dry-run', action='store_true', help="Say what would change, and change nothing.")

    def handle(self, *args, **options):
        lines = stored_lines(options['all'])
        changed = ensure_classified(lines, Rules(), dry_run=options['dry_run'])
        verb = 'Would change' if options['dry_run'] else 'Changed'
        for line, before, decision in changed:
            was = 'new' if before is None else 'was %s' % self.was(before)
            self.stdout.write('%s %s: %s, %s -> %s' % (line.source, line.row.pk, line.item, was, describe(decision)))
        self.stdout.write('%s %s of %s line%s looked at.' % (verb, len(changed), len(lines),
                                                             '' if len(lines) == 1 else 's'))

    @staticmethod
    def was(before):
        from analytics.models import ChargeKind, EquipmentType
        kind = ChargeKind.objects.filter(pk=before[0]).first()
        kind_type = EquipmentType.objects.filter(pk=before[1]).first() if before[1] else None
        return '%s (%s)' % (kind, kind_type) if kind_type else str(kind)
