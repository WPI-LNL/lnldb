"""Keeps the end date WPI's system has apart from the date LNL asks for (docs/plans/access.md). Access that is active or
on its way out is in WPI's system until its end date; access waiting to be sent for the first time, or removed, isn't.
Rows already waiting with a new end date can't be told from new ones, so they start as not in WPI's system."""
from django.db import migrations, models


def fill(apps, schema_editor):
    Access = apps.get_model('access', 'Access')
    Access.objects.filter(status__in=('active', 'to-remove', 'removal-requested')).update(
        in_wpi=True, wpi_ends=models.F('ends'))


def empty(apps, schema_editor):
    apps.get_model('access', 'Access').objects.update(in_wpi=False, wpi_ends=None)


class Migration(migrations.Migration):

    dependencies = [
        ('access', '0018_wpi_end_date'),
    ]

    operations = [
        migrations.RunPython(fill, empty),
    ]
