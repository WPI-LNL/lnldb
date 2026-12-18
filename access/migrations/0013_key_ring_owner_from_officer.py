"""A key ring's owner starts as whoever holds the officer position it belonged to (``0012`` adds the owner, ``0014``
drops the position)."""
from django.db import migrations


def officer_to_owner(apps, schema_editor):
    """ A ring's owner starts as whoever holds the officer position it belonged to. """
    rings = apps.get_model('access', 'KeyRing').objects.filter(officer__user__isnull=False).select_related('officer')
    for ring in rings:
        ring.owner_id = ring.officer.user_id
        ring.save(update_fields=['owner'])


def owner_to_officer(apps, schema_editor):
    """ Back: the position the owner holds, if any. """
    Officer = apps.get_model('accounts', 'Officer')
    for ring in apps.get_model('access', 'KeyRing').objects.filter(owner__isnull=False):
        ring.officer = Officer.objects.filter(user_id=ring.owner_id).first()
        ring.save(update_fields=['officer'])


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0023_tidy_phone_numbers'),
        ('access', '0012_key_rings_owner_order_no_readers_keys_seals'),
    ]

    operations = [
        migrations.RunPython(officer_to_owner, owner_to_officer),
    ]
