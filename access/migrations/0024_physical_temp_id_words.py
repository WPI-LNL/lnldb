"""Temp cards and physical cards are called physical temp IDs: labels and help text only, no change to any table."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('access', '0023_graduation_month_and_day'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='tempcard',
            options={'ordering': ('label',), 'verbose_name': 'physical temp ID'},
        ),
        migrations.AlterField(
            model_name='tempidrequest',
            name='card',
            field=models.ForeignKey(blank=True, help_text='The physical temp ID handed over for it.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='loans', to='access.tempcard'),
        ),
        migrations.AlterField(
            model_name='tempidrequest',
            name='physical',
            field=models.BooleanField(default=False, help_text='For alumni without WPI IDs only.', verbose_name='I need a physical temp ID'),
        ),
        migrations.AlterField(
            model_name='tempidsettings',
            name='card_reminder_days',
            field=models.PositiveSmallIntegerField(blank=True, help_text="Whoever has a physical temp ID is reminded this many days after their request's end date, and again every this many days until it's back. Blank for never.", null=True, verbose_name='Remind about physical temp IDs after (days)'),
        ),
    ]
