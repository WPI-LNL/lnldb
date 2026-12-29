"""devdata's analytics (``data/devdata.py``): a milestone, what an hour of volunteer work is valued at, a count of
members, and what a person said one hired-in charge was for, split across two sorts of gear. Every figure is invented."""
from datetime import timedelta
from decimal import Decimal

from analytics.models import ChargeChoice, ChargeKind, ChargeSplit, EquipmentType, HourValue, MemberCount, Milestone
from events.models import Rental


def make(made):
    Milestone.objects.get_or_create(label='Sample price list', defaults={
        'day': made.today - timedelta(days=200), 'notes': 'Invented for development.'})
    HourValue.objects.get_or_create(source='Invented for development.', defaults={
        'hourly': Decimal('15.00'), 'day': made.today.replace(month=1, day=1)})
    if not MemberCount.objects.exists():  # no name to find them by, and a later day's run must add none
        for role, people in (('active', 24), ('associate', 31), ('alumni', 112)):
            MemberCount.objects.create(day=made.today - timedelta(days=120), role=role, people=people)
    rental = Rental.objects.filter(event=made.events['Sample Charity Gala']).order_by('pk').first()
    kind = ChargeKind.objects.filter(takes_equipment=True, purpose='hired').first()
    gear = list(EquipmentType.objects.order_by('order', 'pk')[:2])
    if rental and kind and len(gear) == 2 and not ChargeChoice.objects.filter(rental=rental).exists():
        choice = ChargeChoice.objects.create(rental=rental, kind=kind, chosen_by=made.people['officer'])
        half = (rental.cost / 2).quantize(Decimal('0.01'))
        ChargeSplit.objects.create(choice=choice, equipment=gear[0], amount=half)
        ChargeSplit.objects.create(choice=choice, equipment=gear[1], amount=rental.cost - half)
