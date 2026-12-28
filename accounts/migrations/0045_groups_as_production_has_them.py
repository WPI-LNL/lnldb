"""
Three groups lose a permission that production never gave them and ``fixtures/groups.json`` did, so a database built
from the fixture matches production (the maintainer, 2026-12-28). ATD and Away members keep the laptop pages through
Active, which they stay in; Inactive members don't see the events.

Reversing leaves them off: whether a group had one before isn't known.
"""
from django.db import migrations

#: (group, app, codename)
TAKEN = [
    ('ATD', 'devices', 'retrieve_user_password'),
    ('Away', 'devices', 'view_laptop'),
    ('Inactive', 'events', 'view_events'),
]


def take(apps, schema_editor):
    groups = apps.get_model('auth', 'Group').objects.using(schema_editor.connection.alias)
    for name, app, codename in TAKEN:
        group = groups.filter(name=name).first()
        if group is not None:
            group.permissions.remove(*group.permissions.filter(content_type__app_label=app, codename=codename))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('accounts', '0044_join_groups_and_invites'),
    ]

    operations = [
        migrations.RunPython(take, migrations.RunPython.noop),
    ]
