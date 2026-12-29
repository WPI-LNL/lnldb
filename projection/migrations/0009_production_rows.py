"""Say which PIT levels are the license and the passed practical, so code no longer finds them by their short names
(``L`` and ``PP``). From projection 0020 before the collapse (``docs/plans/dev-data.md``). Going back changes no row.
"""
from django.db import migrations


def fill(apps, schema_editor):
    levels = apps.get_model('projection', 'PITLevel').objects
    levels.filter(name_short='L').update(purpose='license')
    levels.filter(name_short='PP').update(purpose='practical')


class Migration(migrations.Migration):

    dependencies = [
        ('projection', '0008_new_tables_and_columns'),
    ]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
