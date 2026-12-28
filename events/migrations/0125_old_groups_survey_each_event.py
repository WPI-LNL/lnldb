"""Groups made before 0118 go on surveying each event by itself, as they did: only a new group starts with one survey for
all its events (maintainer, 2026-12-28). Going back leaves the box as it is, since 0118 ticked it on every group."""
from django.db import migrations


def untick(apps, schema_editor):
    """Untick every group whose survey hasn't gone, so one partway through its run doesn't switch over."""
    apps.get_model('events', 'EventGroup').objects.filter(survey_sent=False).update(one_survey=False)


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0124_add_to_my_calendar'),
    ]

    operations = [
        migrations.RunPython(untick, migrations.RunPython.noop),
    ]
