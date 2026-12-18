"""LNL General Body (lnl-news@wpi.edu) is where new meeting notices and crew lists go unless changed. Until now the crew
list's default was made by code, at a wrong address with no dash (lnlnews@wpi.edu). That list is left as it is, since
notices were sent to it."""
from django.db import migrations


def tick(apps, schema_editor):
    lists = apps.get_model('meetings', 'TargetEmailList').objects
    first = lists.filter(email__iexact='lnl-news@wpi.edu').order_by('pk').first()
    if first:
        lists.filter(pk=first.pk).update(is_default=True)


class Migration(migrations.Migration):

    dependencies = [
        ('meetings', '0010_default_mailing_list'),
    ]

    operations = [
        migrations.RunPython(tick, migrations.RunPython.noop),
    ]
