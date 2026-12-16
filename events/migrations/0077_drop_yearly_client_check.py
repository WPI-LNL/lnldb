"""Drop the yearly client check's fields: a category's "checked every year" and when a client was last asked.
Rolling back adds them again, and 0076 sets the categories."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0076_yearly_client_check_on_rollback'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='clientcategory',
            name='checked_yearly',
        ),
        migrations.RemoveField(
            model_name='organization',
            name='asked_to_check_on',
        ),
    ]
