"""WPI's terms (``Term``), typed into the admin from WPI's academic calendar. Migration 0079 adds 2026 to 2027."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0077_drop_yearly_client_check'),
    ]

    operations = [
        migrations.CreateModel(
            name='Term',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('term', models.CharField(choices=[('A', 'A-Term'), ('B', 'B-Term'), ('C', 'C-Term'), ('D', 'D-Term'), ('E1', 'E-Term 1'), ('E2', 'E-Term 2')], max_length=2)),
                ('year', models.PositiveSmallIntegerField(help_text='The year its classes are in, such as 2026 for B26 or 2027 for C27.')),
                ('classes_start', models.DateField(verbose_name='first day of classes')),
                ('classes_end', models.DateField(verbose_name='last day of classes')),
                ('counts_from', models.DateField(blank=True, help_text='Leave empty for the usual rule: from its first day of classes, A from the day after the term before it ends, C from January 1. Set it only to split a break differently this year.', null=True)),
            ],
            options={
                'ordering': ['classes_start'],
                'constraints': [models.UniqueConstraint(fields=('term', 'year'), name='unique_term_per_year')],
            },
        ),
    ]
