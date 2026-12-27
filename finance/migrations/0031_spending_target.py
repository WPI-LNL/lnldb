"""Adds the table of what exec means to spend on each category in a year (``SpendingTarget``)."""

import django.core.validators
import django.db.models.deletion
import finance.models
from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0030_officer_kept_reports'),
    ]

    operations = [
        migrations.CreateModel(
            name='SpendingTarget',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('fiscal_year', models.PositiveIntegerField(default=finance.models.current_fiscal_year, help_text='Four digits, by the year it ends in: 2027 for FY27.', validators=[django.core.validators.MinValueValidator(2000), django.core.validators.MaxValueValidator(2100)])),
                ('amount', models.DecimalField(decimal_places=2, max_digits=10, validators=[django.core.validators.MinValueValidator(Decimal('0.00'))])),
                ('note', models.CharField(blank=True, max_length=200)),
                ('spend_category', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='targets', to='finance.spendcategory')),
            ],
            options={
                'ordering': ('-fiscal_year', 'spend_category'),
                'constraints': [models.UniqueConstraint(fields=('fiscal_year', 'spend_category'), name='one_target_a_year', violation_error_message='That category has a target for that year already.')],
            },
        ),
    ]
