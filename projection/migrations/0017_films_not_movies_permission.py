"""Movies are called films (``docs/plans/films.md``, F31): the bulk permission's row is renamed to say films."""
from django.db import migrations


def rename_permission(apps, old, new):
    apps.get_model('auth', 'Permission').objects.filter(
        content_type__app_label='projection', codename='add_bulk_events', name=old).update(name=new)


def forward(apps, schema_editor):
    rename_permission(apps, "Create a semester's worth of movies", "Create a semester's worth of films")


def backward(apps, schema_editor):
    rename_permission(apps, "Create a semester's worth of films", "Create a semester's worth of movies")


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('projection', '0016_films_not_movies'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
