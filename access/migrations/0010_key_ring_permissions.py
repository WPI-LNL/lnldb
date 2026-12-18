"""
Give the lockbox permissions on a database that already has the groups: Active members and officers may take key rings
out and bring them back (A11), and officers may also add and change rings and their keys in the admin.

The permission rows are made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no groups yet, and ``fixtures/groups.json`` grants them there.
"""
from django.db import migrations

USE = [('keyring', 'use_keyring', 'Take key rings out of the lockbox and bring them back')]
EDIT = [
    ('keyring', 'view_keyring', 'Can view key ring'),
    ('keyring', 'add_keyring', 'Can add key ring'),
    ('keyring', 'change_keyring', 'Can change key ring'),
    ('key', 'view_key', 'Can view key'),
    ('key', 'add_key', 'Can add key'),
    ('key', 'change_key', 'Can change key'),
    ('key', 'delete_key', 'Can delete key'),
]
GRANTS = {'Active': USE, 'Officer': USE + EDIT}


def grant(apps, schema_editor):
    """ Add the lockbox permissions to Active and Officer, keeping what they have. """
    Group = apps.get_model('auth', 'Group')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    for name, permissions in GRANTS.items():
        group = Group.objects.filter(name=name).first()
        if group is None:
            continue
        for model, codename, label in permissions:
            content_type, _ = ContentType.objects.get_or_create(app_label='access', model=model)
            permission, _ = Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                                             defaults={'name': label})
            group.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('access', '0009_key_rings'),
    ]

    operations = [
        # Reversing leaves the grant alone, as 0002 does.
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
