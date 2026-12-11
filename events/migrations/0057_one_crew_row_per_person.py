"""One crew row per person on an event, and on a group. 0056 merged the ones that had several."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('events', '0056_crew_from_positions')]

    operations = [
        migrations.AddConstraint(
            model_name='position',
            constraint=models.UniqueConstraint(fields=('event', 'person'), name='one_crew_row_per_person_and_event'),
        ),
        migrations.AddConstraint(
            model_name='position',
            constraint=models.UniqueConstraint(fields=('group', 'person'), name='one_crew_row_per_person_and_group'),
        ),
    ]
