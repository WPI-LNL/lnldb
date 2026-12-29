"""From master's last migration to today's models."""
import django.db.models.deletion
import projection.models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0021_new_tables_and_columns'),
        ('projection', '0007_auto_20200628_2036'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='pitinstance',
            options={'verbose_name': 'PIT record'},
        ),
        migrations.AlterModelOptions(
            name='pitlevel',
            options={'verbose_name': 'PIT level'},
        ),
        migrations.AlterModelOptions(
            name='pitrequest',
            options={'verbose_name': 'PIT request'},
        ),
        migrations.AlterModelOptions(
            name='projectionist',
            options={'permissions': (('view_pits', "View a projectionist's PITs"), ('edit_pits', "Edit a projectionist's PITs"), ('add_bulk_events', "Create a semester's worth of films"))},
        ),
        migrations.AddField(
            model_name='pitlevel',
            name='purpose',
            field=models.CharField(blank=True, choices=[('license', 'License'), ('practical', 'Passed the practical')], help_text="Leave it empty for a level that is a column of the grid. A license puts whoever holds it on the licensed list instead, and either one puts an alum on the PDF's alumni list.", max_length=16),
        ),
        migrations.AlterField(
            model_name='pitlevel',
            name='name_long',
            field=models.CharField(max_length=16, verbose_name='Name'),
        ),
        migrations.AlterField(
            model_name='pitlevel',
            name='name_short',
            field=models.CharField(max_length=3, verbose_name='Short name'),
        ),
        migrations.AlterField(
            model_name='pitlevel',
            name='ordering',
            field=models.IntegerField(default=0, verbose_name='Order'),
        ),
        migrations.CreateModel(
            name='FilmShowing',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=128)),
                ('year', models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Release year')),
                ('presents', models.CharField(default='LNL Presents', help_text='Above the title on the films page. For one with a client, say who: SocComm and LNL present.', max_length=128, verbose_name='Presents line')),
                ('poster', models.ImageField(blank=True, help_text='Portrait, 11x17, at least 660×1020 px, under 25 MB. It is shown on the public films page.', upload_to='films/', validators=[projection.models.poster_size])),
                ('blurb', models.TextField(blank=True, help_text='A few sentences about the film, for the public.')),
                ('runtime', models.PositiveSmallIntegerField(blank=True, help_text='In minutes.', null=True)),
                ('rating', models.CharField(blank=True, help_text='Such as PG-13.', max_length=16)),
                ('advertised', models.BooleanField(default=True, help_text='Show it on the public films page. Only its Public nights are listed, so a members-only screening stays off either way.', verbose_name='Advertised')),
                ('format', models.ForeignKey(blank=True, help_text='Sets the services and name on each event.', limit_choices_to={'category__is_projection': True, 'enabled_event2019': True}, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.service')),
            ],
            options={
                'ordering': ('title', 'year'),
            },
        ),
        migrations.CreateModel(
            name='Night',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('mywpi_url', models.URLField(blank=True, help_text="The night's MyWPI event, where people check in.", verbose_name='MyWPI link')),
                ('event', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='night', to='events.baseevent')),
                ('film_showing', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='nights', to='projection.filmshowing')),
            ],
        ),
    ]
