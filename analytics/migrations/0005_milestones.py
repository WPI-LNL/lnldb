"""The days marked on analytics' charts (``Milestone``). Nothing is seeded: the list is the club's to keep."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('analytics', '0004_seed_charge_lists'),
    ]

    operations = [
        migrations.CreateModel(
            name='Milestone',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('day', models.DateField()),
                ('label', models.CharField(help_text='A few words, shown on the chart beside the line.', max_length=48)),
                ('notes', models.TextField(blank=True, help_text='What happened, for whoever reads the list later.')),
            ],
            options={
                'ordering': ['day', 'pk'],
            },
        ),
    ]
