"""The plural of user preferences. Nothing changes in the database."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0039_group_roles'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='userpreferences',
            options={'verbose_name_plural': 'user preferences'},
        ),
    ]
