"""Drop a client's Personal box: migration 0072 made those clients External, whose category isn't checked every year."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0072_seed_client_categories'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='organization',
            name='personal',
        ),
    ]
