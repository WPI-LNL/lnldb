"""Let officers make programs and groups. No existing event is put in one."""
from django.db import migrations


def let_officers_edit(apps, schema_editor):
    """Give the Officer group the new permission, as 0025 does."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='baseevent')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='edit_event_groups',
        defaults={'name': 'Make programs and groups, and put events in them'})
    officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0033_programs_and_groups'),
    ]

    operations = [
        migrations.RunPython(let_officers_edit, migrations.RunPython.noop),
    ]
