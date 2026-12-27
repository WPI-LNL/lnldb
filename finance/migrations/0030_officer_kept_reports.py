"""Let the Officer group give finance's kept reports a note in the admin, and delete any of them, as with analytics'.

The permission rows are made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no Officer group yet, and ``fixtures/groups.json`` grants them there.
"""
from django.db import migrations


def grant_to_officers(apps, schema_editor):
    """Give the Officer group the three permissions, keeping what it has."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='finance', model='keptreport')
    for action in ('change', 'delete', 'view'):
        permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
            content_type=content_type, codename='%s_keptreport' % action,
            defaults={'name': 'Can %s kept report' % action})
        officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('finance', '0029_kept_report'),
    ]

    operations = [
        # Reversing leaves the grant alone, as in 0006: taking a permission off a group could remove one given on purpose.
        migrations.RunPython(grant_to_officers, migrations.RunPython.noop),
    ]
