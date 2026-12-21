"""Members' answers to calls for crew chief interest: one per member and call, a reply per question, and what they
ticked on each card (docs/plans/cc-interest.md, Phase 2)."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0098_crew_call_questions'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CallAnswer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('answered_on', models.DateTimeField(auto_now_add=True)),
                ('changed_on', models.DateTimeField(auto_now=True)),
                ('call', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='answers', to='events.crewcall')),
                ('person', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='call_answers', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['answered_on'],
            },
        ),
        migrations.CreateModel(
            name='CallReply',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.TextField(blank=True)),
                ('answer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='replies', to='events.callanswer')),
                ('question', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='replies', to='events.callquestion')),
            ],
        ),
        migrations.CreateModel(
            name='OptionAnswer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('note', models.TextField(blank=True)),
                ('answer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='options', to='events.callanswer')),
                ('choices', models.ManyToManyField(blank=True, related_name='answers', to='events.callchoice')),
                ('option', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='answers', to='events.calloption')),
            ],
        ),
        migrations.AddConstraint(
            model_name='callanswer',
            constraint=models.UniqueConstraint(fields=('call', 'person'), name='call_answer_once'),
        ),
        migrations.AddConstraint(
            model_name='callreply',
            constraint=models.UniqueConstraint(fields=('answer', 'question'), name='call_reply_once'),
        ),
        migrations.AddConstraint(
            model_name='optionanswer',
            constraint=models.UniqueConstraint(fields=('answer', 'option'), name='option_answer_once'),
        ),
    ]
