"""
The permissions ``event_images`` and ``create_org_event``, which nothing checked, go (the maintainer, 2026-12-28), and
with them every grant to a group or person. ``0128`` takes them out of the models.

Reversing does nothing, since who had them isn't known. Code that still names them makes them again, ungranted, after
the next migrate.
"""
from django.db import migrations

UNUSED = ['event_images', 'create_org_event']


def drop_permissions(apps, schema_editor):
    permissions = apps.get_model('auth', 'Permission').objects.using(schema_editor.connection.alias)
    permissions.filter(content_type__app_label='events', codename__in=UNUSED).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0126_avp_leaves_billing_to_the_treasurer'),
    ]

    operations = [
        migrations.RunPython(drop_permissions, migrations.RunPython.noop),
    ]
