"""Lets exec and the assistant vice presidents see who is interested in open positions."""
from django.db import migrations


def grant(apps, schema_editor):
    """Give the Officer and AVP groups the new permission, as 0025 does. A site without one of them is left as it is."""
    groups = list(apps.get_model('auth', 'Group').objects.filter(name__in=('Officer', 'AVP')))
    if not groups:
        return
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='baseevent')
    permission, _ = apps.get_model('auth', 'Permission').objects.get_or_create(
        content_type=content_type, codename='see_crew_interest',
        defaults={'name': 'See who is interested in open positions'})
    for group in groups:
        group.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0049_position_interest'),
    ]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
