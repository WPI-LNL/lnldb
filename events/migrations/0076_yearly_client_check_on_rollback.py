"""The rows half of dropping the yearly client check: nothing going forward, as 0077 drops the fields. Rolling back
unticks "checked every year" on External and Joke/Test again, as 0072 seeded them. When each client was last asked is
gone."""
from django.db import migrations


def restore(apps, schema_editor):
    apps.get_model('events', 'ClientCategory').objects.filter(name__in=('External', 'Joke/Test')) \
        .update(checked_yearly=False)


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0075_drop_crew_role_suggestions'),
    ]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, restore),
    ]
