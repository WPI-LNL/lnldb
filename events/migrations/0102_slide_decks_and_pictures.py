"""Pictures on events and groups, and the GBM slide decks (docs/plans/gbm-slides.md). The card pictures move over in
0103, and the card's field goes in 0104."""

import django.db.models.deletion
import events.models
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0101_remove_call_text_box'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='event2019',
            name='picture',
            field=models.FileField(blank=True, help_text='Shown on its crew chief call card and its GBM slide. Duplicate copies it.', upload_to=events.models.picture_name),
        ),
        migrations.AddField(
            model_name='eventgroup',
            name='picture',
            field=models.FileField(blank=True, help_text='Shown on its crew chief call card and its GBM slide.', upload_to=events.models.picture_name),
        ),
        migrations.CreateModel(
            name='SlideDeck',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=128)),
                ('shared', models.BooleanField(default=False, editable=False)),
                ('made_on', models.DateTimeField(auto_now_add=True)),
                ('changed_on', models.DateTimeField(auto_now=True)),
                ('made_by', models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'GBM slide deck',
                'ordering': ['-made_on', '-pk'],
                'permissions': (('make_slide_decks', 'Make the GBM slide decks'),),
            },
        ),
        migrations.CreateModel(
            name='DeckSlide',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order', models.PositiveSmallIntegerField(default=100)),
                ('line', models.CharField(blank=True, help_text="Shown under the event's details, such as Load-in at 4 PM.", max_length=200, verbose_name='Your line')),
                ('list_parts', models.BooleanField(default=False, help_text='Each part on the calendar, or each event of a group, with its time.', verbose_name='List its parts')),
                ('title', models.CharField(blank=True, help_text="Instead of the event's name.", max_length=128)),
                ('when', models.CharField(blank=True, help_text="Instead of the event's day and time.", max_length=128)),
                ('where', models.CharField(blank=True, help_text="Instead of the event's place and client.", max_length=128)),
                ('picture', models.FileField(blank=True, help_text="Instead of the event's picture.", upload_to=events.models.slide_picture_name)),
                ('hide_picture', models.BooleanField(default=False)),
                ('hide_pitches', models.BooleanField(default=False)),
                ('hide_services', models.BooleanField(default=False)),
                ('chief_lines', models.JSONField(blank=True, default=dict)),
                ('event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='deck_slides', to='events.baseevent')),
                ('group', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='deck_slides', to='events.eventgroup')),
                ('hidden_departments', models.ManyToManyField(blank=True, related_name='+', to='events.category')),
                ('deck', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='slides', to='events.slidedeck')),
            ],
            options={
                'ordering': ['order', 'pk'],
                'constraints': [models.CheckConstraint(condition=models.Q(('event__isnull', True), ('group__isnull', True), _connector='OR'), name='deck_slide_event_or_group')],
            },
        ),
    ]
