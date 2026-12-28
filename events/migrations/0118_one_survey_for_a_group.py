"""A group can send one survey for all its events (``one_survey``, on for every group, ``survey_sent``), and an answer can say it was about its group. Nothing is filled in: going back loses only those marks."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0117_files_and_gear_on_a_group'),
    ]

    operations = [
        migrations.AddField(
            model_name='eventgroup',
            name='one_survey',
            field=models.BooleanField(default=True, help_text='Each requester gets one survey about all its events, once the last is over, instead of one for each.', verbose_name='One survey for the whole group'),
        ),
        migrations.AddField(
            model_name='eventgroup',
            name='survey_sent',
            field=models.BooleanField(default=False, editable=False, help_text="The group's one survey has been sent (events.surveys)."),
        ),
        migrations.AddField(
            model_name='surveyresponse',
            name='group',
            field=models.ForeignKey(blank=True, help_text='Answered for the whole group, on its one survey.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='survey_responses', to='events.eventgroup'),
        ),
    ]
