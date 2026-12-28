"""An event can be posted for stagehands on Crew wanted, with how many if wanted (docs/plans/crew-posting.md, P7)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0120_internal_needs_a_subtype'),
    ]

    operations = [
        migrations.AddField(
            model_name='baseevent',
            name='stagehands_wanted',
            field=models.PositiveSmallIntegerField(blank=True, help_text='It comes off Crew wanted once this many have signed up. Leave it empty for any number.', null=True, verbose_name='how many'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='wants_stagehands',
            field=models.BooleanField(default=False, help_text='Lists the event under Stagehands wanted on Crew wanted.', verbose_name='post for stagehands'),
        ),
    ]
