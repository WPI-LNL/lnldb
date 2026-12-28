"""A kind can need a sub-type (``EventKind.subtype_required``), so a film shown for members isn't saved as Internal.
0120 ticks it for Internal. Going back drops the box."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0118_one_survey_for_a_group'),
    ]

    operations = [
        migrations.AddField(
            model_name='eventkind',
            name='subtype_required',
            field=models.BooleanField(default=False, help_text='A new event of this kind, or one changed to it, must choose one of its sub-types, so something that fits none of them (a film shown for members) goes under another kind. Events saved before keep saving without one.', verbose_name='Needs a sub-type'),
        ),
    ]
