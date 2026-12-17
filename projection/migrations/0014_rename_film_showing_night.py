"""A Film becomes a FilmShowing (one run of a film) and a Showing a Night (one event of that run), in the code and the
database, so *film* is free for the movie itself (``docs/plans/films.md``, F30), and their help texts say *nights*.
Tables are renamed, no rows change; ``0015`` renames the permissions."""
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0090_rents_out_gear_label'),
        ('projection', '0013_remove_film_format_text'),
    ]

    operations = [
        migrations.RenameModel('Film', 'FilmShowing'),
        migrations.RenameModel('Showing', 'Night'),
        migrations.RenameField('night', 'film', 'film_showing'),
        migrations.AlterField(
            model_name='night',
            name='film_showing',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='nights', to='projection.filmshowing'),
        ),
        migrations.AlterField(
            model_name='night',
            name='event',
            field=models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='night', to='events.baseevent'),
        ),
        migrations.AlterField(
            model_name='filmshowing',
            name='advertised',
            field=models.BooleanField(default=True, help_text="Show it on the public movies page. Only its Public nights are listed, so a members-only screening stays off either way. Untick it for a film whose licence doesn't allow advertising.", verbose_name='Advertise'),
        ),
        migrations.AlterField(
            model_name='filmshowing',
            name='format',
            field=models.ForeignKey(blank=True, help_text="How it is shown: one of the Projection services. Booked on each night, and a film gauge (35mm) is in the nights' names.", limit_choices_to={'category__is_projection': True, 'enabled_event2019': True}, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.service'),
        ),
        migrations.AlterField(
            model_name='filmshowing',
            name='presents',
            field=models.CharField(default='LNL Presents', help_text='Above the title on the movies page. For one with a client, say who: SocComm and LNL present.', max_length=128, verbose_name='Presents line'),
        ),
        migrations.AlterField(
            model_name='night',
            name='mywpi_url',
            field=models.URLField(blank=True, help_text="The night's MyWPI event, where people check in.", verbose_name='MyWPI link'),
        ),
    ]
