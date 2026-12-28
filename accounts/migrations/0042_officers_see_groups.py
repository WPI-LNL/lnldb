"""
Let officers look at the groups in the admin, and take deleting accounts from them, as ``fixtures/groups.json`` does for
a new database. Only a superuser changes a group.

The permission row is made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no groups yet. Reversing leaves both alone: which of them a group had
before isn't known.
"""
from django.db import migrations


def settle(apps, schema_editor):
    """ Add the one and take the other from the Officer group, if there is one, keeping the rest of what it has. """
    group = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if group is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(app_label='auth', model='group')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='change_group', defaults={'name': 'Can change group'})
    group.permissions.add(permission)
    group.permissions.remove(*group.permissions.filter(
        codename='delete_user', content_type__app_label='accounts', content_type__model='user'))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('accounts', '0041_plain_labels'),
    ]

    operations = [
        migrations.RunPython(settle, migrations.RunPython.noop),
    ]
