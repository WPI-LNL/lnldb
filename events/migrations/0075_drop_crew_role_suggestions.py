"""Drop the crew role suggestions (``CrewRole``). Rolling back makes the table again, and 0074 fills it."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0074_crew_role_suggestions_on_rollback'),
    ]

    operations = [
        migrations.DeleteModel(
            name='CrewRole',
        ),
    ]
