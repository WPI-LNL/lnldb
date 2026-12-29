"""From master's last migration to today's models."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0007_fix_tokenrequest_code'),
    ]

    operations = [
        migrations.DeleteModel(
            name='TokenRequest',
        ),
    ]
