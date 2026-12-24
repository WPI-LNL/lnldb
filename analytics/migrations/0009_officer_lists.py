"""Let the Officer group edit the volunteer hour values in the admin, and rename or delete kept reports there.

The permission rows are made here, as 0006 makes its own, because Django only creates them after every migration has
run. A database with no Officer group is left alone. Reversing leaves the grants alone, as 0006 does.
"""
from django.db import migrations

#: Each list, its name in a permission's words, and what an officer may do to it. A kept report is made on a report's page.
LISTS = (('hourvalue', 'volunteer hour value', ('add', 'change', 'delete', 'view')),
         ('keptreport', 'kept report', ('change', 'delete', 'view')))


def grant(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    group = Group.objects.filter(name='Officer').first()
    if group is None:
        return
    for model, words, actions in LISTS:
        content_type, _ = ContentType.objects.get_or_create(app_label='analytics', model=model)
        for action in actions:
            permission, _ = Permission.objects.get_or_create(
                content_type=content_type, codename='%s_%s' % (action, model),
                defaults={'name': 'Can %s %s' % (action, words)})
            group.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [('analytics', '0008_hour_value')]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
