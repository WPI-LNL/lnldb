"""The kinds of file an event starts with. They are edited in the admin afterwards."""
from django.db import migrations

TYPES = [('Photo', 10, True), ('Stage plot', 20, False), ('Rider', 30, False), ('Floor plan', 40, False),
         ('Patch', 50, False), ('Pull list', 60, False), ('Music or video', 70, False), ('Other', 80, False)]


def seed(apps, schema_editor):
    FileType = apps.get_model('events', 'FileType')
    for name, order, is_photo in TYPES:
        FileType.objects.get_or_create(name=name, defaults={'order': order, 'is_photo': is_photo})


class Migration(migrations.Migration):

    dependencies = [('events', '0053_file_types_and_lists')]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
