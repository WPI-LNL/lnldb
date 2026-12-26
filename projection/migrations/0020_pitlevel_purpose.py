"""Say which PIT levels are the license and the passed practical, so code no longer finds them by their short names
(``L`` and ``PP``)."""
from django.db import migrations, models


def fill(apps, schema_editor):
    levels = apps.get_model('projection', 'PITLevel').objects
    levels.filter(name_short='L').update(purpose='license')
    levels.filter(name_short='PP').update(purpose='practical')


class Migration(migrations.Migration):

    dependencies = [
        ('projection', '0019_pit_names'),
    ]

    operations = [
        migrations.AddField(
            model_name='pitlevel',
            name='purpose',
            field=models.CharField(blank=True, choices=[('license', 'License'), ('practical', 'Passed the practical')], help_text="Leave it empty for a level that is a column of the grid. A license puts whoever holds it on the licensed list instead, and either one puts an alum on the PDF's alumni list.", max_length=16),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
