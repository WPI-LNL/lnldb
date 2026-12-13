"""A list of client types, edited in the admin, and a type on each client that beats its Workday fund."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0059_drop_old_crew_fields'),
    ]

    operations = [
        migrations.CreateModel(
            name='ClientType',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=48, unique=True)),
                ('order', models.PositiveSmallIntegerField(default=100, help_text='Where this comes in lists. Lowest first.')),
                ('active', models.BooleanField(default=True, help_text="Offered when setting a client's type. Untick instead of deleting.")),
                ('group', models.CharField(choices=[('student_org', 'Student Organization'), ('department', 'Department'), ('internal', "LNL's own"), ('unknown', 'Unknown')], help_text='What finance counts clients of this type as.', max_length=16)),
                ('purpose', models.CharField(blank=True, choices=[('student_org', 'Clients placed as student organizations by their fund'), ('department', 'Clients placed as departments by their fund'), ('internal', "Events ticked LNL's own")], help_text='What the site itself uses this type for, if anything. One type for each.', max_length=16)),
                ('notes', models.TextField(blank=True)),
            ],
            options={
                'ordering': ['order', 'name'],
            },
        ),
        migrations.AddField(
            model_name='organization',
            name='client_type_source',
            field=models.CharField(blank=True, choices=[('hand', 'Set by hand'), ('loaded', 'Loaded, not looked at yet')], editable=False, max_length=8),
        ),
        migrations.AddField(
            model_name='organization',
            name='client_type',
            field=models.ForeignKey(blank=True, help_text="Leave empty to go by the client's Workday fund.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='clients', to='events.clienttype'),
        ),
    ]
