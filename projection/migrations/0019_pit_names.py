"""Names in the admin. Nothing in the database changes."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('projection', '0018_film_showing_help_texts'),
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
    ]
