"""A card no longer has a picture of its own: 0103 moved them to the event or group."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0103_move_call_pictures'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='calloption',
            name='picture',
        ),
    ]
