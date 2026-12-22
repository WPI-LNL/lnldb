"""
Help text for the billing digest, and for funds and income types whose rules can be saved past. Text only: nothing in the
database changes.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0021_american_spelling'),
    ]

    operations = [
        migrations.AlterField(
            model_name='financesettings',
            name='digest_approval_days',
            field=models.PositiveSmallIntegerField(default=21, help_text='The weekly billing digest lists an ISD still waiting for the client to approve it this many days after it was created in Workday.', verbose_name='Billing digest: waiting on approval after (days)'),
        ),
        migrations.AlterField(
            model_name='financesettings',
            name='digest_client_days',
            field=models.PositiveSmallIntegerField(default=14, help_text='The weekly billing digest lists a bill the client has not answered this many days after it was last sent, by email or otherwise, so you can send it again.', verbose_name='Billing digest: waiting on client after (days)'),
        ),
        migrations.AlterField(
            model_name='fundsource',
            name='draws_on',
            field=models.CharField(blank=True, choices=[('', 'Nothing'), ('request', 'Funding requests'), ('budget', 'Budgets')], default='', help_text="Money SGA grants line by line has to come off one of those lines, or the balance drifts. Spending from a fund set to funding requests should name a funding request line, and from one set to budgets a budget line; from any other fund it names neither. Anything else can be saved with a reason. SGA's own payments in and out name the request or budget they're for.", max_length=16, verbose_name='Charged to lines of'),
        ),
        migrations.AlterField(
            model_name='revenuesource',
            name='credits_fund',
            field=models.ForeignKey(blank=True, help_text="The fund this kind of income normally adds to. Picking the source fills it in, and putting the money anywhere else needs a reason. When the fund draws on funding requests, the income should name the request it reimburses. Leave blank for income that is simply the account's own money.", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='revenue_sources', to='finance.fundsource', verbose_name='Goes into'),
        ),
    ]
