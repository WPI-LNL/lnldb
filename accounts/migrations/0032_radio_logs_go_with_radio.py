"""A radio deleted in the admin takes its logs with it, after the confirmation page lists them. Edit radios still won't
delete a radio with a log, and the logs can't be deleted on their own."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0031_members_radios'),
    ]

    operations = [
        migrations.AlterField(
            model_name='radiochange',
            name='radio',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='changes', to='accounts.radio'),
        ),
        migrations.AlterField(
            model_name='radiomove',
            name='radio',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='moves', to='accounts.radio'),
        ),
    ]
