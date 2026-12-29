"""devdata's card access (``data/devdata.py``): invented levels and reasons, who holds them, temp IDs and a temp card,
and key rings with a move. Nothing names a real door, level or WPI ID."""
from datetime import timedelta

from access import lockbox, tempids
from access.models import (Access, AccessLevel, AccessReason, BoxEvent, KeyRing, TempCard, TempIDRequest,
                           TempIDSettings)


def make(made):
    officer, active = made.people['officer'], made.people['active']
    exec_reason, _ = AccessReason.objects.get_or_create(name='Sample Current Exec', defaults={'ends': AccessReason.NEVER})
    loan_reason, _ = AccessReason.objects.get_or_create(name='Sample Temp ID', defaults={'ends': AccessReason.TYPED})
    office, _ = AccessLevel.objects.get_or_create(name='Sample Office Level', defaults={'short_name': 'Office'})
    loaner, _ = AccessLevel.objects.get_or_create(name='Sample Loaner Level', defaults={'short_name': 'Loaner'})

    settings = TempIDSettings.load()
    if settings.level_id is None:
        settings.level, settings.reason, settings.office = loaner, loan_reason, office
        settings.save()

    access, created = Access.objects.get_or_create(person=officer, level=office,
                                                   defaults={'status': Access.ACTIVE, 'in_wpi': True})
    if created:
        access.reasons.add(exec_reason)

    if not TempIDRequest.objects.filter(person=active).exists():
        TempIDRequest.objects.create(person=active, asked_by=active, starts=made.today + timedelta(days=6),
                                     ends=made.today + timedelta(days=8), why='To crew chief the sample events.')
        handed = TempIDRequest.objects.create(person=active, asked_by=officer, physical=True,
                                              starts=made.today - timedelta(days=1), ends=made.today + timedelta(days=2),
                                              why='Lost their own card.')
        card, _ = TempCard.objects.get_or_create(label='Sample Card 1')
        tempids.approve(handed, officer)
        tempids.hand_over(handed, card, officer)

    rings = [KeyRing.objects.get_or_create(label=label, defaults={'owner': officer})[0]
             for label in ('Sample Office Ring', 'Sample Storage Ring')]
    if not BoxEvent.objects.exists():
        lockbox.move(rings[0], BoxEvent.OUT, officer, in_box=lockbox.expected_in_box(rings[0]))
