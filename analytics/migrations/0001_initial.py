"""
The analytics app's one permission, ``analytics.view_analytics`` ("See analytics"), given to the Officer group on a
database that already has it (docs/plans/event-analytics.md, D5). The model has no table, so nothing is created in the
database but the permission.

The permission row is made here, under the keys ``post_migrate`` looks for, because Django only creates permissions
after every migration has run. A new database has no Officer group yet, and ``fixtures/groups.json`` grants it there.
Reversing leaves the grant alone, as ``accounts`` 0028 does.
"""
from django.db import migrations, models


def grant(apps, schema_editor):
    """ Add the permission to the Officer group, keeping what it has. """
    Group = apps.get_model('auth', 'Group')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    Permission = apps.get_model('auth', 'Permission')
    group = Group.objects.filter(name='Officer').first()
    if group is None:
        return
    content_type, _ = ContentType.objects.get_or_create(app_label='analytics', model='analytics')
    permission, _ = Permission.objects.get_or_create(content_type=content_type, codename='view_analytics',
                                                     defaults={'name': 'See analytics'})
    group.permissions.add(permission)


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.CreateModel(
            name='Analytics',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ],
            options={
                'permissions': (('view_analytics', 'See analytics'),),
                'managed': False,
                'default_permissions': (),
            },
        ),
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
