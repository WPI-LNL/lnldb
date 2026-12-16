"""Puts a line on the Rental kind's estimates, quotes and bills saying the renter answers for lost or damaged gear. It
is edited in the admin. A database without a kind of that name is left alone, and a Rental kind that already has terms
keeps them. Going back empties the terms only if they are still these."""
from django.db import migrations

TERMS = ("The renter is responsible for all equipment from pick-up until it is returned to Lens and Lights, and will be "
         "charged to repair or replace anything lost, stolen or damaged in that time.")


def fill(apps, schema_editor):
    apps.get_model('events', 'EventKind').objects.filter(name='Rental', quote_terms='').update(quote_terms=TERMS)


def empty(apps, schema_editor):
    apps.get_model('events', 'EventKind').objects.filter(name='Rental', quote_terms=TERMS).update(quote_terms='')


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0087_kind_quote_terms'),
    ]

    operations = [
        migrations.RunPython(fill, empty),
    ]
