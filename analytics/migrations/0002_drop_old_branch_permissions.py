"""
Removes the permissions an earlier analytics branch left in a database that ran it: its ``analytics.view_analytics``
sat on another model, so 0001 made a second one, and looking a permission up by app and codename then found two and
gave everyone but a superuser an error page. A database that never ran that branch has nothing to remove.

The old grants go with their permissions and are not moved to the new one: who sees analytics is the Officer group, as
0001 grants (docs/plans/event-analytics.md, D5). Reversing does nothing, since the old rows were never meant to be here.
"""
from django.db import migrations


def drop_old(apps, schema_editor):
    """ Delete every permission of the analytics app that isn't on its one model. """
    Permission = apps.get_model('auth', 'Permission')
    Permission.objects.filter(content_type__app_label='analytics').exclude(content_type__model='analytics').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('analytics', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(drop_old, migrations.RunPython.noop),
    ]
