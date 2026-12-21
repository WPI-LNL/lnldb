"""
Give the radio checkout its permissions on a database that already has the groups (docs/plans/radios.md, R1 and R6):
Active members, officers and alumni may take radios out of the charger and bring them back, and the Repeater Manager,
who looks after the radios, may also edit them and see the members' radio IDs. A database without a Repeater Manager
group gets one, empty, for an officer to put the right person in.

The permission rows are made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no other groups yet, and ``fixtures/groups.json`` grants them there.
Reversing leaves the grants and the group alone, as the lockbox's ``access`` 0010 does.
"""
from django.db import migrations

USE = [('radio', 'use_radio', "Take LNL's radios out of the charger and bring them back")]
MANAGE = USE + [('user', 'edit_mdc', 'Change the MDC of a user'), ('user', 'view_member', 'View LNL members')]
GRANTS = {'Active': USE, 'Officer': USE, 'Alumni': USE, 'Repeater Manager': MANAGE}


def grant(apps, schema_editor):
    """ Add the radio permissions to each group, keeping what it has; make Repeater Manager if it isn't there. """
    Group = apps.get_model('auth', 'Group')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    for name, permissions in GRANTS.items():
        group = Group.objects.filter(name=name).first()
        if group is None and name == 'Repeater Manager':
            group = Group.objects.create(name=name)
        if group is None:
            continue
        for model, codename, label in permissions:
            content_type, _ = ContentType.objects.get_or_create(app_label='accounts', model=model)
            permission, _ = Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                                             defaults={'name': label})
            group.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('accounts', '0027_radio_checkout'),
    ]

    operations = [
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
