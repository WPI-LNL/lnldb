"""Let officers edit client categories in the admin: their names, and what each counts as in finance's and analytics'
figures. Before, only superusers could. It only matters to an officer who can open the admin. Rolling back takes the
four permissions away from the Officer group again."""
from django.db import migrations

ACTIONS = ('add', 'change', 'delete', 'view')


def _permissions(apps):
    """Made here where missing, because Django only creates a model's permissions after every migration has run."""
    content_type, _ = apps.get_model('contenttypes', 'ContentType').objects.get_or_create(
        app_label='events', model='clientcategory')
    permission = apps.get_model('auth', 'Permission')
    return [permission.objects.get_or_create(content_type=content_type, codename='%s_clientcategory' % action,
                                             defaults={'name': 'Can %s client category' % action})[0]
            for action in ACTIONS]


def let_officers(apps, schema_editor):
    """A new database has no Officer group yet, and ``fixtures/groups.json`` gives it these."""
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.add(*_permissions(apps))


def take_back(apps, schema_editor):
    officer = apps.get_model('auth', 'Group').objects.filter(name='Officer').first()
    if officer is not None:
        officer.permissions.remove(*_permissions(apps))


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0101_lnl_itself_counts_as_lnls_own'),
    ]

    operations = [migrations.RunPython(let_officers, take_back)]
