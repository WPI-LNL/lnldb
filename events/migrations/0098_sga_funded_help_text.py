"""The admin's help text for SGA-funded said the client is charged $0. The client still pays sub-rentals and one-offs.
Only the words change, nothing in the tables."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0097_help_text_follows_the_code'),
    ]

    operations = [
        migrations.AlterField(
            model_name='event2019',
            name='is_sga_funded',
            field=models.BooleanField(default=False, help_text="SGA pays for LNL's services and gear. The client still pays sub-rentals, without the fee, and one-off charges.", verbose_name='Is SGA-funded'),
        ),
    ]
