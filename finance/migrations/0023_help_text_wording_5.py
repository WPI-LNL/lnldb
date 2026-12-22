"""
Help texts that said something that is not so (the importer field of a column alias, what closing a request does), and
"fund" and "entry" where three said bucket, pot and slice. Text only: nothing in the database changes.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0022_help_text_wording_4'),
    ]

    operations = [
        migrations.AlterField(
            model_name='columnalias',
            name='canonical',
            field=models.CharField(help_text='The name the importer knows the column by. Pick one.', max_length=64, verbose_name='Importer field'),
        ),
        migrations.AlterField(
            model_name='fundingrequest',
            name='closed',
            field=models.BooleanField(default=False, help_text='A closed request leaves the dashboard burndown and is no longer offered for new spending.'),
        ),
        migrations.AlterField(
            model_name='fundsource',
            name='workday_fund_codes',
            field=models.CharField(blank=True, help_text="Comma-separated Fund codes from the export that mean this fund and only this fund. A line whose Fund matches is filled in automatically, so only list a code that names this fund alone. 810-FD is on all of LNL's spending and says nothing about whose money it was. Leave blank and this fund is never chosen for you.", max_length=192, verbose_name='Workday fund codes'),
        ),
        migrations.AlterField(
            model_name='parsedtransaction',
            name='fund_source',
            field=models.ForeignKey(blank=True, help_text='The fund this money came out of, or, for money coming in, the fund it adds to.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='entries', to='finance.fundsource'),
        ),
        migrations.AlterField(
            model_name='parsedtransaction',
            name='parent_transaction',
            field=models.ForeignKey(blank=True, help_text='The Workday line this entry belongs to. Blank while this is a pending encumbrance.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='slices', to='finance.workdaytransaction'),
        ),
    ]
