"""The month and day of a card access reason that ends on a set day are checked, so a wrong one can't be saved. The
columns stay as they are."""
import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('access', '0021_physical_card_words'),
    ]

    operations = [
        migrations.AlterField(
            model_name='accessreason',
            name='day',
            field=models.PositiveSmallIntegerField(
                blank=True, help_text="For a set day next year: the day. 31 means the month's last.", null=True,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(31)]),
        ),
        migrations.AlterField(
            model_name='accessreason',
            name='month',
            field=models.PositiveSmallIntegerField(
                blank=True, help_text='For a set day next year: the month, 1 to 12.', null=True,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(12)]),
        ),
    ]
