"""Adds *Every kind of meeting, new kinds too* to the calendar invite preferences, off for everyone."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0025_drop_calendar_key'),
    ]

    operations = [
        migrations.AddField(
            model_name='userpreferences',
            name='meeting_invites_all',
            field=models.BooleanField(default=False, help_text='Calendar invites for every kind of meeting, new kinds too, whatever is ticked.'),
        ),
    ]
