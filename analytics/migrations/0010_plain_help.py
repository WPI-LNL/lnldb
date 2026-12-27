"""Plain help on a kept report. Nothing changes in the database."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('analytics', '0009_officer_lists'),
    ]

    operations = [
        migrations.AlterField(
            model_name='keptreport',
            name='slug',
            field=models.SlugField(help_text='Which report it is.', max_length=40),
        ),
    ]
