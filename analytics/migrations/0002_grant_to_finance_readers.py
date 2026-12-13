"""
Give the analytics permissions to every group that can read finance's books (``finance.view_subledger``).

Finance's two reports about events, which those groups can read today, moved to event analytics, so without this they
would lose them on deploy. Editing goes to the same groups for now; who should edit is an open question in the plan.

Django creates permissions after all the migrations have run, so on a first deploy these rows may not exist yet. They are
made here under the keys ``post_migrate`` looks for, and it leaves rows it finds alone. Reversing leaves the grants:
taking permissions off a group could remove ones an administrator gave it on purpose.
"""
from django.db import migrations

PERMISSIONS = (
    ('view_analytics', 'See event analytics'),
    ('edit_analytics', 'Classify clients, charges and rental equipment'),
)


def grant(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    readers = Group.objects.filter(permissions__codename='view_subledger',
                                   permissions__content_type__app_label='finance').distinct()
    if not readers.exists():
        return
    content_type, _ = ContentType.objects.get_or_create(app_label='analytics', model='access')
    rows = [Permission.objects.get_or_create(content_type=content_type, codename=codename, defaults={'name': name})[0]
            for codename, name in PERMISSIONS]
    for group in readers:
        group.permissions.add(*rows)


class Migration(migrations.Migration):

    dependencies = [
        ('analytics', '0001_access'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('finance', '0006_officer_finance_permissions'),
    ]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
