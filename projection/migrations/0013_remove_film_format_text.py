"""Drops a film's old typed format, read across to a service by ``0012``."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('projection', '0012_film_format_rows'),
    ]

    operations = [
        migrations.RemoveField('film', 'format_text'),
    ]
