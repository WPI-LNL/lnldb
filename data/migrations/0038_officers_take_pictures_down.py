"""Officers can see, check and delete the pictures put in Markdown in the admin (``data.models.Picture``). Nobody adds
one there: they come only from the Markdown editor.

A new database has no Officer group yet: ``fixtures/groups.json`` gives Officer the same.

Rolling back takes away what this gave."""
from django.db import migrations

MODELS = {'data': {'picture': ('change', 'delete', 'view')}}


def _permissions(apps):
    """Made here where missing, because Django only creates a model's permissions after every migration has run."""
    types, permission = apps.get_model('contenttypes', 'ContentType').objects, apps.get_model('auth', 'Permission')
    return [permission.objects.get_or_create(
        content_type=types.get_or_create(app_label=app, model=model)[0], codename='%s_%s' % (action, model),
        defaults={'name': 'Can %s %s' % (action, apps.get_model(app, model)._meta.verbose_name)})[0]
        for app, models in MODELS.items() for model, actions in models.items() for action in actions]


def _change(apps, give):
    for group in apps.get_model('auth', 'Group').objects.filter(name='Officer'):
        (group.permissions.add if give else group.permissions.remove)(*_permissions(apps))


def give(apps, schema_editor):
    _change(apps, True)


def take_back(apps, schema_editor):
    _change(apps, False)


class Migration(migrations.Migration):

    dependencies = [
        ('data', '0037_markdown_pictures'),
    ]

    operations = [migrations.RunPython(give, take_back)]
