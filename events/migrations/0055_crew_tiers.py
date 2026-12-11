"""Give crew rows a tier (crew chief or named crew), several roles, and the departments they cover, each with a lead tick.

Only adds: 0056 moves the positions into the new shape, 0057 keeps one row per person, and 0058 drops what is left of
the old one. ``role`` becomes optional here so the rows 0056 makes need none.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('events', '0054_seed_file_types')]

    operations = [
        migrations.AddField(
            model_name='position',
            name='tier',
            field=models.CharField(choices=[('chief', 'Crew chief'), ('named', 'Named crew')], default='named',
                                   max_length=8),
        ),
        migrations.AddField(
            model_name='position',
            name='roles',
            field=models.ManyToManyField(blank=True, help_text='Their jobs, if any, such as LD or A1. Each belongs to a '
                                                               'department.', related_name='holders',
                                         to='events.crewrole'),
        ),
        migrations.AlterField(
            model_name='position',
            name='role',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='positions', to='events.crewrole'),
        ),
        migrations.AlterField(
            model_name='position',
            name='person',
            field=models.ForeignKey(blank=True, help_text='Leave empty while somebody is still wanted.', null=True,
                                    on_delete=django.db.models.deletion.CASCADE, related_name='positions',
                                    to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterField(
            model_name='position',
            name='call_time',
            field=models.DateTimeField(blank=True, help_text="When to arrive, if they were given a time. Hours don't "
                                                             "depend on it.", null=True),
        ),
        migrations.AlterField(
            model_name='position',
            name='override_reason',
            field=models.CharField(blank=True, help_text='Why this person, when the job asks for someone else.',
                                   max_length=255),
        ),
        migrations.AlterModelOptions(name='position', options={'ordering': ['tier', 'pk']}),
        migrations.CreateModel(
            name='PositionArea',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('is_lead', models.BooleanField(default=False, help_text='In charge of this department. A label only.',
                                                verbose_name='Lead')),
                ('category', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='crew_areas',
                                               to='events.category')),
                ('position', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='areas',
                                               to='events.position')),
            ],
            options={'ordering': ['category__order', 'category__name']},
        ),
        migrations.AddConstraint(
            model_name='positionarea',
            constraint=models.UniqueConstraint(fields=('position', 'category'), name='one_area_per_crew_row_and_category'),
        ),
    ]
