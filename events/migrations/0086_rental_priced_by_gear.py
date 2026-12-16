"""Ticks "Priced item by item" on the seeded Rental kind, so a rental is quoted from its pull list. A database without a
kind of that name is left alone. Going back unticks it."""
from django.db import migrations


def tick(apps, schema_editor):
    apps.get_model('events', 'EventKind').objects.filter(name='Rental').update(priced_by_gear=True)


def untick(apps, schema_editor):
    apps.get_model('events', 'EventKind').objects.filter(name='Rental').update(priced_by_gear=False)


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0085_priced_gear'),
    ]

    operations = [
        migrations.RunPython(tick, untick),
    ]
