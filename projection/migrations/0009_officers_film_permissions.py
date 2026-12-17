"""
Give the Officer group the Film permissions (add, change, delete and view) on a database that already has the group.

The permission rows are made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no Officer group yet, and ``fixtures/groups.json`` grants it there.
Other groups, such as AHP, are given them by hand in the admin (``docs/plans/films.md``, F11).
"""
from django.db import migrations

PERMISSIONS = (('add_film', 'Can add film'), ('change_film', 'Can change film'),
               ('delete_film', 'Can delete film'), ('view_film', 'Can view film'))


def grant_to_officers(apps, schema_editor):
    """ Give the Officer group the Film permissions, keeping what it has. """
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='projection', model='film')
    Permission = apps.get_model('auth', 'Permission')
    for codename, name in PERMISSIONS:
        permission, _ = Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                                         defaults={'name': name})
        officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('projection', '0008_film_showing'),
    ]

    operations = [
        # Reversing leaves the grant alone, as finance's 0017 does: taking a permission off a group could remove one
        # given on purpose.
        migrations.RunPython(grant_to_officers, migrations.RunPython.noop),
    ]
