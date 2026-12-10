"""
Give the Officer group the permissions behind the new training pages on a database that already has it: editing a
session and who is in it (``change_training``), deleting a session recorded by mistake (``delete_training``) and
changing or ending one person's expiry (``change_trainee``).

``fixtures/groups.json`` holds them too, but it is only loaded when a database is built. Django creates permissions
after all migrations have run, so on a first deploy these rows may not exist yet: they are made here under the keys
``post_migrate`` looks for. On a new database there is no Officer group yet and nothing to do.
"""
from django.db import migrations

OFFICER_PERMISSIONS = (
    ('change_training', 'training', 'Can change training'),
    ('delete_training', 'training', 'Can delete training'),
    ('change_trainee', 'trainee', 'Can change trainee'),
)


def grant_to_officers(apps, schema_editor):
    """ Add the permissions to the Officer group, keeping the ones it has. """
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is None:
        return
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    for codename, model, name in OFFICER_PERMISSIONS:
        content_type, _ = ContentType.objects.get_or_create(app_label='members', model=model)
        permission, _ = Permission.objects.get_or_create(
            content_type=content_type, codename=codename, defaults={'name': name})
        officer.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('members', '0007_copy_expiry_to_trainees'),
    ]

    operations = [
        # Reversing leaves the grants alone: taking permissions off a group could remove ones an administrator gave it
        # on purpose.
        migrations.RunPython(grant_to_officers, migrations.RunPython.noop),
    ]
