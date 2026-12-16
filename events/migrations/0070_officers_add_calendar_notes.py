"""Let officers add, change and delete calendar notes, which the Calendar page now offers. Before, only superusers could,
in the admin. Rolling back takes the three permissions away from the Officer group again."""
from django.db import migrations

CODENAMES = ('add_calendarnote', 'change_calendarnote', 'delete_calendarnote')


def _permissions(apps):
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='calendarnote')
    permission = apps.get_model('auth', 'Permission')
    return [permission.objects.get_or_create(content_type=content_type, codename=codename,
                                             defaults={'name': 'Can %s calendar note' % codename.split('_')[0]})[0]
            for codename in CODENAMES]


def let_officers(apps, schema_editor):
    """Give the Officer group the three, as 0034 does for groups."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.add(*_permissions(apps))


def take_back(apps, schema_editor):
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.remove(*_permissions(apps))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0069_drop_file_kinds'),
    ]

    operations = [
        migrations.RunPython(let_officers, take_back),
    ]
