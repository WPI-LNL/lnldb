"""A standard call question is asked about each event, which every one already is, or once in the call."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0099_crew_call_answers'),
    ]

    operations = [
        migrations.AddField(
            model_name='callquestion',
            name='per_event',
            field=models.BooleanField(default=True, help_text='A standard question: ticked, it is copied onto each event put in a call, and members see it once they tick something on that event; unticked, it is asked once in the call.', verbose_name='Ask about each event'),
        ),
    ]
