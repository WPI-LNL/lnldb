"""The personal calendar addresses are gone (docs/plans/calendar-feed.md, C1), and their key with them. Rolling back
brings the column back empty."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0024_link_stand_ins'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='userpreferences',
            name='calendar_key',
        ),
    ]
