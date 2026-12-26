"""A reason that ends at graduation uses its own month and day, set here to May 31, the day the code had for every one.
What such a reason held before was never read, so it is written over and no suggested date changes."""
import django.core.validators
from django.db import migrations, models


def may_31(apps, schema_editor):
    apps.get_model('access', 'AccessReason').objects.filter(ends='graduation').update(month=5, day=31)


class Migration(migrations.Migration):

    dependencies = [
        ('access', '0022_reason_month_and_day_limits'),
    ]

    operations = [
        migrations.AlterField(
            model_name='accessreason',
            name='day',
            field=models.PositiveSmallIntegerField(
                blank=True, help_text="For a set day: the day. 31 means the month's last.", null=True,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(31)]),
        ),
        migrations.AlterField(
            model_name='accessreason',
            name='month',
            field=models.PositiveSmallIntegerField(
                blank=True, help_text='For a set day: the month, 1 to 12.', null=True,
                validators=[django.core.validators.MinValueValidator(1), django.core.validators.MaxValueValidator(12)]),
        ),
        migrations.AlterField(
            model_name='accessreason',
            name='ends',
            field=models.CharField(choices=[('graduation', 'A set day in their graduation year'), ('next-year', 'A set day next year'), ('never', 'Never (no end date)'), ('typed', 'Typed in each time')], default='graduation', help_text='How the end date is suggested. It can always be changed.', max_length=12),
        ),
        # Rolled back, the code reads May 31 again and passes over these.
        migrations.RunPython(may_31, migrations.RunPython.noop),
    ]
