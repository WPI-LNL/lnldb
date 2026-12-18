"""
Let Alumni take key rings out of the lockbox, bring them back and hand them off, as Active members and officers do
(``access.use_keyring``), on a database that already has the group. A new database has no groups yet, and
``fixtures/groups.json`` grants it there.
"""
from django.db import migrations


def grant_to_alumni(apps, schema_editor):
    """ Give the Alumni group the lockbox permission, keeping what it has. """
    alumni = apps.get_model('auth', 'Group').objects.filter(name='Alumni').first()
    if alumni is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='access', model='keyring')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='use_keyring',
        defaults={'name': 'Take key rings out of the lockbox and bring them back'})
    alumni.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('access', '0014_remove_keyring_officer'),
    ]

    operations = [
        # Reversing leaves the grant alone, as 0002 does.
        migrations.RunPython(grant_to_alumni, migrations.RunPython.noop),
    ]
