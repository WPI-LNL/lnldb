"""Give the permission to add files to an event the name the code has now. Django names a permission only when it makes it."""
from django.db import migrations

OLD, NEW = 'Upload attachments to an event', 'Add files to an event'


def rename(old, new):
    """Names it ``new`` where it still has the name ``old``. A new database has no permissions yet."""
    def run(apps, schema_editor):
        permissions = apps.get_model('auth', 'Permission').objects.using(schema_editor.connection.alias)
        permissions.filter(content_type__app_label='events', codename='event_attachments', name=old).update(name=new)
    return run


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0110_plain_labels'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [migrations.RunPython(rename(OLD, NEW), rename(NEW, OLD))]
