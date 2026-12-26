"""Programs are called event programs in the admin, beside event groups. Nothing changes in the database."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0108_plain_names_and_kept_fees'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='program',
            options={'ordering': ['-created_on', 'name'], 'verbose_name': 'event program'},
        ),
    ]
