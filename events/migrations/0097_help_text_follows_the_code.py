"""Help text in the admin that no longer said what the code does: the projection box on a category, the client box on a
kind and a crew row's role. Only the words change, nothing in the tables."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0096_canceled_permission_names'),
    ]

    operations = [
        migrations.AlterField(
            model_name='category',
            name='is_projection',
            field=models.BooleanField(default=False, help_text='Its services are offered as film formats. An event has the purple mark, and the Head Projectionist hears about it, because its kind is a film, not because of these.'),
        ),
        migrations.AlterField(
            model_name='eventkind',
            name='client_facing',
            field=models.BooleanField(default=True, help_text='The client gets the survey after it.'),
        ),
        migrations.AlterField(
            model_name='position',
            name='role',
            field=models.CharField(blank=True, help_text='Their job, if any, such as LD or A1.', max_length=64),
        ),
    ]
