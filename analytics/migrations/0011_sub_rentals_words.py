"""Sub-rentals, as an event's page calls them, in the words of the admin. Nothing changes in the database."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('analytics', '0010_plain_help'),
    ]

    operations = [
        migrations.AlterField(
            model_name='chargekind',
            name='purpose',
            field=models.CharField(blank=True, choices=[('hired', 'Sub-rentals, which buy or rent weighs'), ('own-gear', "LNL's own gear rented out"), ('rental-fee', "LNL's fee on sub-rentals"), ('unknown', 'Charges no rule places')], help_text='What the site itself uses it for, if anything. One kind for each.', max_length=12),
        ),
        migrations.AlterField(
            model_name='equipmenttype',
            name='replace_percent',
            field=models.PositiveSmallIntegerField(default=100, help_text='How much of the renting a purchase would replace, in percent.'),
        ),
    ]
