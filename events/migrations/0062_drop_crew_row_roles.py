"""Drop the crew row's list of roles: 0061 moved them into the free-text role. Its own migration, because MySQL can't
undo a table change if a data migration in the same file fails halfway."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [('events', '0061_one_department_per_crew_row')]

    operations = [
        migrations.RemoveField(model_name='position', name='roles'),
    ]
