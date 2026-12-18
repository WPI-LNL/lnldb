"""
Give the Officer group the physical temp card permissions on a database that already has the group: seeing the cards,
adding one, and marking one returned, lost or found.

The permission rows are made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no Officer group yet, and ``fixtures/groups.json`` grants it there.
"""
from django.db import migrations

PERMISSIONS = (
    ('view_tempcard', 'Can view temp card'),
    ('add_tempcard', 'Can add temp card'),
    ('change_tempcard', 'Can change temp card'),
)


def grant_to_officers(apps, schema_editor):
    """ Give the Officer group the temp card permissions, keeping what it has. """
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='access', model='tempcard')
    Permission = apps.get_model('auth', 'Permission')
    for codename, name in PERMISSIONS:
        permission, _ = Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                                         defaults={'name': name})
        officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('access', '0007_temp_cards'),
    ]

    operations = [
        # Reversing leaves the grant alone, as 0002 does.
        migrations.RunPython(grant_to_officers, migrations.RunPython.noop),
    ]
