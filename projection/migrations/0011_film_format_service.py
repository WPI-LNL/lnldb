"""A film's format becomes one of the Projection services, so it can be booked on each showing: the new field, beside
the old typed text (``0012`` moves the rows across, ``0013`` drops the text)."""
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0090_rents_out_gear_label'),
        ('projection', '0010_film_poster_help'),
    ]

    operations = [
        migrations.RenameField('film', 'format', 'format_text'),
        migrations.AddField(
            model_name='film',
            name='format',
            field=models.ForeignKey(blank=True, help_text="How it is shown: one of the Projection services. Booked on each showing, and a film gauge (35mm) is in the showings' names.", limit_choices_to={'category__is_projection': True, 'enabled_event2019': True}, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.service'),
        ),
    ]
