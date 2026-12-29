"""From master's last migration to today's models."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('spotify', '0001_initial'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='songrequest',
            name='session',
        ),
        migrations.RemoveField(
            model_name='spotifyuser',
            name='user',
        ),
        migrations.DeleteModel(
            name='Session',
        ),
        migrations.DeleteModel(
            name='SongRequest',
        ),
        migrations.DeleteModel(
            name='SpotifyUser',
        ),
    ]
