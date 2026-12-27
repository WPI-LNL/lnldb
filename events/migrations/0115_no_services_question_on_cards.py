"""The standard question "Which services are you interested in being crew chief for?" asks what a card's own tick boxes
already ask, since the standard questions moved onto each card (``docs/plans/cc-interest.md``, C29 and C31). This
switches the standard one off, so new cards don't get it, and deletes its copies on cards that nobody has answered.

Rolling back switches the standard one on again. The deleted copies held no answers and are not put back."""
from django.db import migrations

TEXT = "Which services are you interested in being crew chief for?"


def remove(apps, schema_editor):
    question = apps.get_model('events', 'CallQuestion')
    question.objects.filter(text=TEXT, kind='departments', call__isnull=True, option__isnull=True).update(active=False)
    question.objects.filter(text=TEXT, kind='departments', option__isnull=False, replies__isnull=True).delete()


def put_back(apps, schema_editor):
    apps.get_model('events', 'CallQuestion').objects.filter(
        text=TEXT, kind='departments', call__isnull=True, option__isnull=True).update(active=True)


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0114_officers_edit_call_questions'),
    ]

    operations = [migrations.RunPython(remove, put_back)]
