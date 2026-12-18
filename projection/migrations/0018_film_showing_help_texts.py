"""A film showing's year is called Release year, and the format and Advertise help texts are shorter (maintainer's
review of Films). Words only: no table changes."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0093_merge_films_and_help_text'),
        ('projection', '0017_films_not_movies_permission'),
    ]

    operations = [
        migrations.AlterField(
            model_name='filmshowing',
            name='advertised',
            field=models.BooleanField(default=True, help_text='Show it on the public films page. Only its Public nights are listed, so a members-only screening stays off either way.', verbose_name='Advertise'),
        ),
        migrations.AlterField(
            model_name='filmshowing',
            name='format',
            field=models.ForeignKey(blank=True, help_text='Sets the services and name on each event.', limit_choices_to={'category__is_projection': True, 'enabled_event2019': True}, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.service'),
        ),
        migrations.AlterField(
            model_name='filmshowing',
            name='year',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Release year'),
        ),
    ]
