"""The two permission names 0095 changed, renamed in the database too: Django only writes a permission's name when it
first makes it. Going back puts the old names back."""
from django.db import migrations

#: Codename, old name, new name.
RENAMED = [
    ('cancel_event', 'Declare an event to be cancelled', 'Declare an event to be canceled'),
    ('reopen_event', 'Reopen a closed, declined, or cancelled event', 'Reopen a closed, declined, or canceled event'),
]


def rename(apps, old, new):
    Permission = apps.get_model('auth', 'Permission')
    for codename, *names in RENAMED:
        Permission.objects.filter(content_type__app_label='events', codename=codename,
                                  name=names[old]).update(name=names[new])


def forwards(apps, schema_editor):
    rename(apps, 0, 1)


def backwards(apps, schema_editor):
    rename(apps, 1, 0)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('events', '0095_american_spelling'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
