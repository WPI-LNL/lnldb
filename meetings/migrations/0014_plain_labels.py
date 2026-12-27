"""Plain names in sentence case for a meeting's and a notice's boxes. Nothing changes in the database."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('meetings', '0013_hours_of_notice'),
    ]

    operations = [
        migrations.AlterField(
            model_name='announcesend',
            name='sent_success',
            field=models.BooleanField(default=False, verbose_name='Sent'),
        ),
        migrations.AlterField(
            model_name='ccnoticesend',
            name='addtl_message',
            field=models.TextField(blank=True, null=True, verbose_name='Additional message'),
        ),
        migrations.AlterField(
            model_name='ccnoticesend',
            name='send_at',
            field=models.DateTimeField(blank=True, editable=False, help_text='When it is to go out, while it waits. Empty once it is sent.', null=True),
        ),
        migrations.AlterField(
            model_name='ccnoticesend',
            name='sent_success',
            field=models.BooleanField(default=False, verbose_name='Sent'),
        ),
        migrations.AlterField(
            model_name='meeting',
            name='datetime',
            field=models.DateTimeField(verbose_name='Start time'),
        ),
        migrations.AlterField(
            model_name='meeting',
            name='minutes_private',
            field=models.TextField(blank=True, null=True, verbose_name='Closed minutes'),
        ),
        migrations.AlterField(
            model_name='meetingannounce',
            name='send_at',
            field=models.DateTimeField(blank=True, editable=False, help_text='When it is to go out, while it waits. Empty once it is sent.', null=True),
        ),
    ]
