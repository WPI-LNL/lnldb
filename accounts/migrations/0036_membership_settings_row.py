"""
Make the one row of membership settings, asking for the PIT level "P1" and counting the "General" kind of meeting, the
two that were found by name before they were settings. Either is left blank where there is none.

A new database has neither yet, and ``fixtures/projection.json`` sets them there.
"""
from django.db import migrations


def make_the_row(apps, schema_editor):
    """ The settings as they were in code. A row already there is kept. """
    level = apps.get_model('projection', 'PITLevel').objects.filter(name_short='P1').order_by('ordering').first()
    kind = apps.get_model('meetings', 'MeetingType').objects.filter(name='General').first()
    apps.get_model('accounts', 'MembershipSettings').objects.get_or_create(
        pk=1, defaults={'activation_level': level, 'meeting_type': kind})


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0035_membership_settings_and_revoked'),
    ]

    operations = [
        # Reversing 0035 drops the table with the row.
        migrations.RunPython(make_the_row, migrations.RunPython.noop),
    ]
