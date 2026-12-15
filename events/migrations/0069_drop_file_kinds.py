"""Drop the kinds of file (stage plot, rider and the rest) and each file's kind. Rolling back brings the table back
empty and every file with no kind."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0068_drop_photo_marks'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='eventattachment',
            name='type',
        ),
        migrations.DeleteModel(
            name='FileType',
        ),
    ]
