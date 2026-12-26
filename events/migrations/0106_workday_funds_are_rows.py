"""
An event's and a client's Workday fund stays a number, but the numbers it can be are finance's rows now
(``finance.WorkdayFund``) instead of a list in the code. Nothing in the database changes.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('events', '0105_category_purpose')]

    operations = [
        migrations.AlterField('event2019', 'workday_fund', models.IntegerField(blank=True, null=True)),
        migrations.AlterField('organization', 'workday_fund', models.IntegerField(blank=True, null=True)),
    ]
