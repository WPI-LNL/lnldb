"""
Give the Officer group the card access permissions on a database that already has the group: seeing, adding and
changing access, and seeing and changing readers. Levels and reasons are set up in the admin, so their permissions
stay with superusers.

The permission rows are made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no Officer group yet, and ``fixtures/groups.json`` grants it there.
"""
from django.db import migrations

PERMISSIONS = (
    ('view_access', 'access', 'Can view access'),
    ('add_access', 'access', 'Can add access'),
    ('change_access', 'access', 'Can change access'),
    ('view_reader', 'reader', 'Can view reader'),
    ('change_reader', 'reader', 'Can change reader'),
)


def grant_to_officers(apps, schema_editor):
    """ Give the Officer group the card access permissions, keeping what it has. """
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    for codename, model, name in PERMISSIONS:
        content_type, _ = ContentType.objects.get_or_create(app_label='access', model=model)
        permission, _ = Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                                         defaults={'name': name})
        officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('access', '0001_card_access'),
    ]

    operations = [
        # Reversing leaves the grant alone, as projection's 0009 does: the permissions go with the tables anyway.
        migrations.RunPython(grant_to_officers, migrations.RunPython.noop),
    ]
