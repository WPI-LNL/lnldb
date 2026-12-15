"""Drop the marks only the Add photos page used: a file kind's "is a photo" box and a file's "may be used for
marketing". Rolling back brings them back unticked."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0067_drop_patch_and_pull_from'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='eventattachment',
            name='may_market',
        ),
        migrations.RemoveField(
            model_name='filetype',
            name='is_photo',
        ),
    ]
