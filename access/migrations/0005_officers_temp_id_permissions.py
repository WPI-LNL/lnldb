"""
Give the Officer group the temp ID permissions on a database that already has the group: approving or declining a
request, and marking one put into WPI's system. Anyone on exec may approve, and any officer may mark one put in; who is
told of each is set by position in the admin (``TempIDSettings``).

The permission rows are made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no Officer group yet, and ``fixtures/groups.json`` grants it there.
"""
from django.db import migrations

PERMISSIONS = (
    ('approve_tempidrequest', 'Approve or decline temp ID requests'),
    ('put_in_tempidrequest', "Mark temp IDs put into WPI's system"),
)


def grant_to_officers(apps, schema_editor):
    """ Give the Officer group the temp ID permissions, keeping what it has. """
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='access', model='tempidrequest')
    Permission = apps.get_model('auth', 'Permission')
    for codename, name in PERMISSIONS:
        permission, _ = Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                                         defaults={'name': name})
        officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('access', '0004_temp_ids'),
    ]

    operations = [
        # Reversing leaves the grant alone, as 0002 does.
        migrations.RunPython(grant_to_officers, migrations.RunPython.noop),
    ]
