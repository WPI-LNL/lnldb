"""Client categories (``ClientCategory``), and the category on each client. Migration 0072 seeds them."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0070_officers_add_calendar_notes'),
    ]

    operations = [
        migrations.CreateModel(
            name='ClientCategory',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=64, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=0, help_text='Where it comes in lists; lowest first.')),
                ('expects_sga_funding', models.BooleanField(default=False, help_text="Warn when an event it pays for isn't ticked SGA-funded, as SGA usually pays for these clients.", verbose_name='expects SGA funding')),
                ('checked_yearly', models.BooleanField(default=True, help_text='Ask its person in charge to check its details once a year. Untick for clients with no Workday details to keep up to date.', verbose_name='checked every year')),
            ],
            options={
                'verbose_name': 'client category',
                'verbose_name_plural': 'client categories',
                'ordering': ['order', 'name'],
            },
        ),
        migrations.AddField(
            model_name='organization',
            name='category',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='clients', to='events.clientcategory'),
        ),
    ]
