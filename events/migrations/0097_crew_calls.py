"""Calls for crew chief interest: a call, its events and groups as options, what members tick on each, and the
questions (docs/plans/cc-interest.md). 0098 seeds the standard questions."""

import django.db.models.deletion
import events.models
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0096_canceled_permission_names'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CallOption',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where it comes in the call. Lowest first.')),
                ('picture', models.FileField(blank=True, upload_to=events.models.call_picture_name)),
                ('note_label', models.CharField(default='Why do you want to CC this, and which would you prefer?', help_text='The question above the one text box members fill in for this event.', max_length=255, verbose_name='Text box')),
                ('added_on', models.DateTimeField(auto_now_add=True)),
                ('event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='call_options', to='events.baseevent')),
                ('group', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='call_options', to='events.eventgroup')),
                ('services', models.ManyToManyField(blank=True, help_text='The services the card shows.', related_name='+', to='events.service')),
            ],
            options={
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='CallChoice',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(blank=True, help_text="Splits a department, such as FOH or Monitors. It fills in the crew chief's role.", max_length=64)),
                ('pitch', models.TextField(blank=True)),
                ('order', models.PositiveSmallIntegerField(default=100)),
                ('department', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.category')),
                ('option', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='choices', to='events.calloption')),
            ],
            options={
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='CrewCall',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=128)),
                ('intro', models.TextField(blank=True, help_text='Shown above the events, for members.', verbose_name='Introduction')),
                ('status', models.CharField(choices=[('draft', 'Draft'), ('published', 'Published'), ('open', 'Open'), ('closed', 'Closed')], default='draft', editable=False, max_length=16)),
                ('closes', models.DateTimeField(blank=True, help_text='Answers stop at this time. Leave it empty to close it by hand.', null=True)),
                ('made_on', models.DateTimeField(auto_now_add=True)),
                ('made_by', models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-made_on'],
                'permissions': (('make_crew_calls', 'Make calls for crew chief interest'),),
            },
        ),
        migrations.CreateModel(
            name='CallQuestion',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.CharField(max_length=255)),
                ('kind', models.CharField(choices=[('short', 'Short answer'), ('long', 'Long answer'), ('ticks', 'Tick boxes'), ('departments', 'Tick boxes of the departments')], default='short', max_length=16)),
                ('choices', models.TextField(blank=True, help_text='For tick boxes: one per line.')),
                ('required', models.BooleanField(default=False)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Lowest first.')),
                ('active', models.BooleanField(default=True, help_text='A standard question that is ticked is copied into new calls.')),
                ('option', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='questions', to='events.calloption')),
                ('call', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='questions', to='events.crewcall')),
            ],
            options={
                'verbose_name': 'crew chief call question',
                'ordering': ['order', 'pk'],
            },
        ),
        migrations.AddField(
            model_name='calloption',
            name='call',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='options', to='events.crewcall'),
        ),
        migrations.AddConstraint(
            model_name='calloption',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('event__isnull', True), ('group__isnull', False)), models.Q(('event__isnull', False), ('group__isnull', True)), _connector='OR'), name='call_option_event_or_group'),
        ),
        migrations.AddConstraint(
            model_name='calloption',
            constraint=models.UniqueConstraint(fields=('call', 'event'), name='call_option_event_once'),
        ),
        migrations.AddConstraint(
            model_name='calloption',
            constraint=models.UniqueConstraint(fields=('call', 'group'), name='call_option_group_once'),
        ),
    ]
