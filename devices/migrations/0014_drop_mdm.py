"""From master's last migration to today's models."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('devices', '0013_alter_configurationprofile_profile'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='installationrecord',
            name='profile',
        ),
        migrations.RemoveField(
            model_name='installationrecord',
            name='app',
        ),
        migrations.RemoveField(
            model_name='installationrecord',
            name='device',
        ),
        migrations.RemoveField(
            model_name='laptoppasswordrotation',
            name='laptop',
        ),
        migrations.RemoveField(
            model_name='macosapp',
            name='installed',
        ),
        migrations.RemoveField(
            model_name='macosapp',
            name='merged_into',
        ),
        migrations.RemoveField(
            model_name='macosapp',
            name='pending_install',
        ),
        migrations.RemoveField(
            model_name='macosapp',
            name='pending_removal',
        ),
        migrations.AlterModelOptions(
            name='laptop',
            options={'permissions': (('view_laptop_history', 'View password retrieval history for a laptop'), ('retrieve_user_password', 'Retrieve the user password for a laptop'), ('retrieve_admin_password', 'Retrieve the admin password for a laptop'))},
        ),
        migrations.RemoveField(
            model_name='laptop',
            name='api_key_hash',
        ),
        migrations.RemoveField(
            model_name='laptop',
            name='asset_tag',
        ),
        migrations.RemoveField(
            model_name='laptop',
            name='last_checkin',
        ),
        migrations.RemoveField(
            model_name='laptop',
            name='last_ip',
        ),
        migrations.RemoveField(
            model_name='laptop',
            name='mdm_enrolled',
        ),
        migrations.RemoveField(
            model_name='laptop',
            name='serial',
        ),
        migrations.DeleteModel(
            name='ConfigurationProfile',
        ),
        migrations.DeleteModel(
            name='InstallationRecord',
        ),
        migrations.DeleteModel(
            name='LaptopPasswordRotation',
        ),
        migrations.DeleteModel(
            name='MacOSApp',
        ),
    ]
