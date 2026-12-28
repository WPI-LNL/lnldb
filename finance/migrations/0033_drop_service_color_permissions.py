"""
The service colors' permissions go before their table (``0034``), and with them every grant to a group or person, so a
database built by the migrations matches ``fixtures/groups.json``.

Reversing does nothing: who had them isn't known, and code that still has the model makes them again, ungranted.
"""
from django.db import migrations


def drop_permissions(apps, schema_editor):
    permissions = apps.get_model('auth', 'Permission').objects.using(schema_editor.connection.alias)
    permissions.filter(content_type__app_label='finance', content_type__model='servicecolor').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('finance', '0032_officer_spending_targets'),
    ]

    operations = [
        migrations.RunPython(drop_permissions, migrations.RunPython.noop),
    ]
