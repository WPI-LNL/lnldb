"""From master's last migration to today's models."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('slack', '0002_reportedmessage'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='slackmessage',
            name='parent',
        ),
        migrations.DeleteModel(
            name='ReportedMessage',
        ),
        migrations.DeleteModel(
            name='SlackMessage',
        ),
    ]
