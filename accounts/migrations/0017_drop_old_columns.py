"""The old tables and columns, once the rows migrations have read them."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0016_production_rows'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='userpreferences',
            name='meeting_invites',
        ),
        migrations.RemoveField(
            model_name='userpreferences',
            name='rt_token',
        ),
        migrations.RemoveField(
            model_name='userpreferences',
            name='theme',
        ),
        migrations.DeleteModel(
            name='PhoneVerificationCode',
        ),
    ]
