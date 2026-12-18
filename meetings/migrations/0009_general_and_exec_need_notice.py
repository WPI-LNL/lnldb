"""General and Exec meetings need a meeting notice 24 hours before, as the bylaws ask (meetings.MeetingType.notice_required).
Other types can be ticked in the admin."""
from django.db import migrations


def need_notice(apps, schema_editor):
    apps.get_model('meetings', 'MeetingType').objects.filter(name__in=('General', 'Exec')).update(notice_required=True)


class Migration(migrations.Migration):

    dependencies = [
        ('meetings', '0008_notices_sent_later'),
    ]

    operations = [
        migrations.RunPython(need_notice, migrations.RunPython.noop),
    ]
