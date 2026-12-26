"""
Let officers change a member's radio ID (MDC) on a database that already has the Officer group, as a new one's
``fixtures/groups.json`` does.

The permission row is made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no groups yet. Reversing leaves the grant alone: the group may have
had it before.
"""
from django.db import migrations


def grant(apps, schema_editor):
    """ Add the permission to the Officer group, if there is one, keeping what it has. """
    group = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if group is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='accounts', model='user')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='edit_mdc', defaults={'name': 'Change the MDC of a user'})
    group.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('accounts', '0036_membership_settings_row'),
    ]

    operations = [
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
