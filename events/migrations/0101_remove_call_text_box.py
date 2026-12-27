"""A card's one text box goes, since the questions asked about each event take its place. Going back brings the columns
back with the default question and empty answers."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0100_call_questions_per_event'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='calloption',
            name='note_label',
        ),
        migrations.RemoveField(
            model_name='optionanswer',
            name='note',
        ),
    ]
