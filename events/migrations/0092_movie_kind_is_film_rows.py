"""Movies are called films (``docs/plans/films.md``, F31): the Movie kind is renamed Film, and its purpose ``movie``
becomes ``film``. A kind renamed by hand keeps its name; only one still called Movie is renamed, and only if no kind is
called Film already."""
from django.db import migrations


def rename(apps, old_purpose, new_purpose, old_name, new_name):
    EventKind = apps.get_model('events', 'EventKind')
    EventKind.objects.filter(purpose=old_purpose).update(purpose=new_purpose)
    if not EventKind.objects.filter(name=new_name).exists():
        EventKind.objects.filter(name=old_name, purpose=new_purpose).update(name=new_name)


def forward(apps, schema_editor):
    rename(apps, 'movie', 'film', 'Movie', 'Film')


def backward(apps, schema_editor):
    rename(apps, 'film', 'movie', 'Film', 'Movie')


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0091_movie_kind_is_film'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
