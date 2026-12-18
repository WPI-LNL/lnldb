"""Key rings belong to a person now (``0013`` copied the owner), so the officer position goes."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('access', '0013_key_ring_owner_from_officer'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='keyring',
            name='officer',
        ),
    ]
