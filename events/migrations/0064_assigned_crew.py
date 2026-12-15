"""Rename the named crew tier to assigned crew: its label, and its value from "named" to "assigned",
with crew chiefs still listed first. 0065 renames the
value on the rows; a migration of its own, because MySQL can't undo a table change if a data migration in the same file
fails halfway."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('events', '0063_drop_crew_row_note_and_trainings')]

    operations = [
        migrations.AlterModelOptions(name='position', options={'ordering': ['-tier', 'pk']}),
        migrations.AlterField(
            model_name='position',
            name='tier',
            field=models.CharField(choices=[('chief', 'Crew chief'), ('assigned', 'Assigned crew')], default='assigned',
                                   max_length=8),
        ),
    ]
