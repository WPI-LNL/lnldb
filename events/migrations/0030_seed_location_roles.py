"""Seed what a place can be to an event, start movies as LNL's own, and let officers call the rain plan.

No existing event is changed: none is ticked as LNL's own, none gets a rain plan, and an empty payer stays empty.
"""
from django.db import migrations

ROLES = (('Main', 10, 'main'), ('Rain', 20, 'rain'), ('Alternate', 30, ''), ('Load-in', 40, ''), ('Storage', 50, ''))


def seed(apps, schema_editor):
    LocationRole = apps.get_model('events', 'LocationRole')
    for name, order, purpose in ROLES:
        LocationRole.objects.get_or_create(name=name, defaults={'order': order, 'purpose': purpose})
    apps.get_model('events', 'EventKind').objects.filter(purpose='movie').update(default_lnl_own=True)


def let_officers_call_it(apps, schema_editor):
    """Give the Officer group the new permission, as 0025 does."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='baseevent')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='call_rain_plan',
        defaults={'name': 'Move an event to its rain location, and back'})
    officer.permissions.add(permission)


def fill_setup(apps, schema_editor):
    """Going back, the setup deadline is required again: an event with none takes its start."""
    from django.db.models import F
    apps.get_model('events', 'BaseEvent')._base_manager.filter(datetime_setup_complete__isnull=True) \
        .update(datetime_setup_complete=F('datetime_start'))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0029_event_fields'),
    ]

    operations = [
        migrations.RunPython(seed, fill_setup),
        migrations.RunPython(let_officers_call_it, migrations.RunPython.noop),
    ]
