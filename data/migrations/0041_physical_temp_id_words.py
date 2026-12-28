"""The President's email help says physical temp IDs instead of temp cards: help text only."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0040_no_calls_section'),
    ]

    operations = [
        migrations.AlterField(
            model_name='clubdetails',
            name='president_email',
            field=models.EmailField(default='lnl-p@wpi.edu', help_text='Told about keys and physical temp IDs.', max_length=254, verbose_name='President'),
        ),
    ]
