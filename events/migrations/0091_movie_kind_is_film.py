"""Movies are called films (``docs/plans/films.md``, F31): the kind's purpose ``movie`` becomes ``film`` in its choices;
``0092`` changes the rows."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0090_rents_out_gear_label'),
    ]

    operations = [
        migrations.AlterField(
            model_name='eventkind',
            name='purpose',
            field=models.CharField(blank=True, choices=[('default', 'New events start as this kind'), ('film', 'The bulk film form makes these, and they count as films shown'), ('not-ours', 'Events LNL turned out not to be doing become this kind'), ('test', 'Tests and jokes. Editing one notifies nobody')], help_text='What the site itself uses this kind for, if anything. One kind for each.', max_length=16),
        ),
    ]
