"""From master's last migration to today's models."""
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0021_new_tables_and_columns'),
        ('meetings', '0002_meetingtype_archived'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='announcesend',
            options={'verbose_name': 'sent meeting notice'},
        ),
        migrations.AlterModelOptions(
            name='ccnoticesend',
            options={'verbose_name': 'crew list notice'},
        ),
        migrations.AlterModelOptions(
            name='meetingannounce',
            options={'verbose_name': 'meeting notice'},
        ),
        migrations.AlterModelOptions(
            name='meetingtype',
            options={'ordering': ['public_order', 'name']},
        ),
        migrations.AlterModelOptions(
            name='mtgattachment',
            options={'verbose_name': 'meeting file'},
        ),
        migrations.AlterModelOptions(
            name='targetemaillist',
            options={'verbose_name': 'mailing list'},
        ),
        migrations.AddField(
            model_name='ccnoticesend',
            name='send_at',
            field=models.DateTimeField(blank=True, editable=False, help_text='When it is to go out, while it waits. Empty once it is sent.', null=True),
        ),
        migrations.AddField(
            model_name='meeting',
            name='notice_nudged',
            field=models.BooleanField(default=False, editable=False, help_text='The Secretary was told this meeting had no notice (meetings/jobs.py).'),
        ),
        migrations.AddField(
            model_name='meetingannounce',
            name='send_at',
            field=models.DateTimeField(blank=True, editable=False, help_text='When it is to go out, while it waits. Empty once it is sent.', null=True),
        ),
        migrations.AddField(
            model_name='meetingtype',
            name='is_gbm',
            field=models.BooleanField(default=False, help_text='The general body meeting: a new GBM slide deck is named after the next one. Tick only one type.', verbose_name='The GBM'),
        ),
        migrations.AddField(
            model_name='meetingtype',
            name='notice_hours',
            field=models.PositiveSmallIntegerField(blank=True, help_text='How long before each of its meetings the bylaws ask for a notice. The Secretary is reminded a day before that. Blank for none.', null=True, validators=[django.core.validators.MinValueValidator(1)], verbose_name='Hours of notice'),
        ),
        migrations.AddField(
            model_name='meetingtype',
            name='public_calendar',
            field=models.BooleanField(default=True, help_text='Its meetings show on the public calendar and in the public calendar feed, with their time and room. Untick to keep them to members.', verbose_name='On the public calendar'),
        ),
        migrations.AddField(
            model_name='meetingtype',
            name='public_name',
            field=models.CharField(blank=True, help_text="What the club's website and the welcome email call it, such as General Body Meetings (GBMs). Leave it empty for a type only members need to know about.", max_length=64),
        ),
        migrations.AddField(
            model_name='meetingtype',
            name='public_order',
            field=models.PositiveSmallIntegerField(default=100, help_text='Where it comes in public lists. Lowest first.'),
        ),
        migrations.AddField(
            model_name='mtgattachment',
            name='original_name',
            field=models.CharField(blank=True, default='', editable=False, help_text="The file's name when it was uploaded. Empty on older files, which are stored under that name.", max_length=255),
        ),
        migrations.AddField(
            model_name='targetemaillist',
            name='is_default',
            field=models.BooleanField(default=False, help_text='New meeting notices and crew lists go to this list unless changed. Ticking one unticks the rest.', verbose_name='Default'),
        ),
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
        migrations.CreateModel(
            name='TermMeeting',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('day', models.IntegerField(choices=[(0, 'Sunday'), (1, 'Monday'), (2, 'Tuesday'), (3, 'Wednesday'), (4, 'Thursday'), (5, 'Friday'), (6, 'Saturday')])),
                ('start', models.TimeField()),
                ('end', models.TimeField()),
                ('location', models.ForeignKey(blank=True, help_text='Leave it empty until the room is booked.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='term_meetings', to='events.location', verbose_name='Room')),
                ('meeting_type', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='term_meetings', to='meetings.meetingtype', verbose_name='Meeting')),
                ('term', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='meetings', to='events.term')),
            ],
            options={
                'verbose_name': 'weekly meeting',
                'ordering': ['term__classes_start', 'meeting_type__public_order', 'meeting_type__name'],
            },
        ),
        migrations.AddField(
            model_name='meeting',
            name='term_meeting',
            field=models.ForeignKey(blank=True, editable=False, help_text="The term's weekly meeting this was made from, if it was made in bulk (meetings/terms.py).", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='made', to='meetings.termmeeting'),
        ),
        migrations.AddConstraint(
            model_name='termmeeting',
            constraint=models.UniqueConstraint(fields=('term', 'meeting_type'), name='one_slot_per_term_and_type'),
        ),
    ]
