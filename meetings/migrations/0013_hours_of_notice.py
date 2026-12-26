"""How much notice a type of meeting needs becomes a number of hours in place of a tick: 24 where it was ticked, as the
code had it, and blank where it wasn't."""
import django.core.validators
from django.db import migrations, models


def to_hours(apps, schema_editor):
    apps.get_model('meetings', 'MeetingType').objects.filter(notice_required=True).update(notice_hours=24)


def to_tick(apps, schema_editor):
    apps.get_model('meetings', 'MeetingType').objects.filter(notice_hours__isnull=False).update(notice_required=True)


class Migration(migrations.Migration):

    dependencies = [
        ('meetings', '0012_names_and_one_default_list'),
    ]

    operations = [
        migrations.AddField(
            model_name='meetingtype',
            name='notice_hours',
            field=models.PositiveSmallIntegerField(blank=True, help_text='How long before each of its meetings the bylaws ask for a notice. The Secretary is reminded a day before that. Blank for none.', null=True, validators=[django.core.validators.MinValueValidator(1)], verbose_name='Hours of notice'),
        ),
        migrations.RunPython(to_hours, to_tick),
        migrations.RemoveField(
            model_name='meetingtype',
            name='notice_required',
        ),
        migrations.AlterField(
            model_name='meeting',
            name='notice_nudged',
            field=models.BooleanField(default=False, editable=False, help_text='The Secretary was told this meeting had no notice (meetings/jobs.py).'),
        ),
    ]
