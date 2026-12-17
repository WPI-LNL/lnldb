"""Renames the Film and Showing permissions to the FilmShowing and Night ones ``0014``'s models expect, keeping every
group and person that has them. ``0014`` already moved their content types; without this, Django would make new,
ungranted ``add_filmshowing`` permissions and leave the old ones behind, and the Officer group would lose the pages."""
from django.db import migrations

RENAMES = (('filmshowing', 'film', 'film showing'), ('night', 'showing', 'night'))
ACTIONS = ('add', 'change', 'delete', 'view')


def rename(apps, forward):
    Permission = apps.get_model('auth', 'Permission')
    for model, old, words in RENAMES:
        for action in ACTIONS:
            new_code, old_code = '%s_%s' % (action, model), '%s_%s' % (action, old)
            source, target = (old_code, new_code) if forward else (new_code, old_code)
            name = 'Can %s %s' % (action, words if forward else old)
            Permission.objects.filter(content_type__app_label='projection', codename=source).update(
                codename=target, name=name)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('projection', '0014_rename_film_showing_night'),
    ]

    operations = [
        migrations.RunPython(lambda apps, schema: rename(apps, True), lambda apps, schema: rename(apps, False)),
    ]
