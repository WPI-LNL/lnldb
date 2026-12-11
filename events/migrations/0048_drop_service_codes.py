"""Drops the services' old codes (L1, S2), which nothing has shown since stage 0.7. The default comes first so going back
can add the column to services that are already there. The codes themselves don't come back."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('events', '0047_drop_old_crew_chief_rows')]

    operations = [
        migrations.AlterField('service', 'shortname', models.CharField(max_length=2, default='')),
        migrations.RemoveField('service', 'shortname'),
    ]
