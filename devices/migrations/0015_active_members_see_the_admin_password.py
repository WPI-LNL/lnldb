"""
Give the Active group the permission to see a laptop's administrator password, on a database that already has the group.

The permission row is made here, under the key ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no Active group yet, and ``fixtures/groups.json`` grants it there.
"""
from django.db import migrations


def grant_to_active(apps, schema_editor):
    """ Give the Active group the permission, keeping what it has. """
    active = apps.get_model('auth', 'Group').objects.filter(name='Active').first()
    if active is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='devices', model='laptop')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='retrieve_admin_password',
        defaults={'name': 'Retrieve the admin password for a laptop'})
    active.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('devices', '0014_remove_mdm_and_rotation'),
    ]

    operations = [
        # Reversing leaves the grant alone: the group may have had it before.
        migrations.RunPython(grant_to_active, migrations.RunPython.noop),
    ]
