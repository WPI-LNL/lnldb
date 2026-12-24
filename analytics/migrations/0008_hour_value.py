"""Adds the list of what an hour of a volunteer's work is worth (``HourValue``)."""
# Generated 2026-12-24 17:51

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('analytics', '0007_kept_report'),
    ]

    operations = [
        migrations.CreateModel(
            name='HourValue',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('day', models.DateField(help_text='The first day it applies to. It holds until the next one, and hours from before the first one take the first.', unique=True)),
                ('hourly', models.DecimalField(decimal_places=2, help_text='Dollars for one hour.', max_digits=7)),
                ('source', models.CharField(blank=True, help_text='Where the figure is from. Shown only here.', max_length=120)),
            ],
            options={
                'verbose_name': 'volunteer hour value',
                'ordering': ('day',),
            },
        ),
    ]
