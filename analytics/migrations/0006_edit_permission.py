"""Give the Officer group ``analytics.edit_analytics`` ("Say what charges on events were for") and the lists in the admin.

The permission rows are made here, under the keys ``post_migrate`` looks for, because Django only creates them after
every migration has run. A new database has no Officer group yet, and ``fixtures/groups.json`` grants the first there.
The lists only matter to an officer who can open the admin. Reversing leaves the grants alone, as 0001 does.
"""
from django.db import migrations

LISTS = ('milestone', 'chargekind', 'equipmenttype', 'chargerule')
WORDS = {'milestone': 'milestone', 'chargekind': 'charge kind', 'equipmenttype': 'equipment type',
         'chargerule': 'charge rule'}


def grant(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    group = Group.objects.filter(name='Officer').first()
    if group is None:
        return
    wanted = [('analytics', 'edit_analytics', 'Say what charges on events were for')]
    wanted += [(model, '%s_%s' % (action, model), 'Can %s %s' % (action, WORDS[model]))
               for model in LISTS for action in ('add', 'change', 'delete', 'view')]
    for model, codename, name in wanted:
        content_type, _ = ContentType.objects.get_or_create(app_label='analytics', model=model)
        permission, _ = Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                                         defaults={'name': name})
        group.permissions.add(permission)


class Migration(migrations.Migration):

    dependencies = [('analytics', '0005_seed_charges')]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
