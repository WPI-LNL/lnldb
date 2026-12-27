"""An event's schedule is made of occurrences, never parts, in the words beside its boxes. Nothing changes in the database."""
import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0111_file_permission_name'),
    ]

    operations = [
        migrations.AlterField(
            model_name='eventrules',
            name='check_in_hours',
            field=models.PositiveSmallIntegerField(default=5, help_text="How long after an event's last occurrence ends crew can still check in or out. The event can't close before then.", validators=[django.core.validators.MaxValueValidator(168)], verbose_name='Check-in stays open (hours)'),
        ),
        migrations.AlterField(
            model_name='position',
            name='occurrences',
            field=models.ManyToManyField(blank=True, help_text='The occurrences they are called for. None means the whole event.', related_name='positions', to='events.eventoccurrence'),
        ),
    ]
