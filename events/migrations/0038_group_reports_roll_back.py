"""Nothing to change going forward. Rolling back, a report on a group goes to the first of its events, since reports could
only be on events before, and reminders about a group are dropped."""
from django.db import migrations


def onto_events(apps, schema_editor):
    CCReport = apps.get_model('events', 'CCReport')
    BaseEvent = apps.get_model('events', 'BaseEvent')
    for report in CCReport.objects.filter(event=None):
        first = BaseEvent.objects.filter(group=report.group_id).order_by('datetime_start').values_list('pk', flat=True).first()
        if first is None:
            report.delete()
        else:
            CCReport.objects.filter(pk=report.pk).update(event=first, group=None)
    apps.get_model('events', 'ReportReminder').objects.filter(event=None).delete()


class Migration(migrations.Migration):

    dependencies = [('events', '0037_reports_for_groups_and_notes')]

    operations = [migrations.RunPython(migrations.RunPython.noop, onto_events)]
