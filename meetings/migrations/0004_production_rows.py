"""Production's meeting types and mailing lists given what the new columns say, by name. A new database has none,
so this does nothing there. Each step is from the migration that first did it before the collapse
(``docs/plans/dev-data.md``):

- General and Exec get the public names the club's website and welcome email use (0005);
- they need a notice 24 hours before, as the bylaws ask (0009, 0013);
- General is the GBM (0015);
- LNL General Body (lnl-news@wpi.edu) is the default list, the first one if several have the address (0011, 0012).

Going back changes no row.
"""
from django.db import migrations

PUBLIC = (
    ('General', 'General Body Meetings (GBMs)', 1),
    ('Exec', 'Open Executive Board Meetings (Exec)', 2),
)


def fill(apps, schema_editor):
    MeetingType = apps.get_model('meetings', 'MeetingType')
    for type_name, public_name, order in PUBLIC:
        MeetingType.objects.filter(name=type_name, public_name='').update(public_name=public_name, public_order=order)
    MeetingType.objects.filter(name__in=('General', 'Exec')).update(notice_hours=24)
    MeetingType.objects.filter(name='General').update(is_gbm=True)
    lists = apps.get_model('meetings', 'TargetEmailList').objects
    first = lists.filter(email__iexact='lnl-news@wpi.edu').order_by('pk').first()
    if first:
        lists.filter(pk=first.pk).update(is_default=True)


class Migration(migrations.Migration):

    dependencies = [
        ('meetings', '0003_new_tables_and_columns'),
    ]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
