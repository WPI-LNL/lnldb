"""Store the assigned crew tier as "assigned" on every crew row that said "named" (see 0064)."""
from django.db import migrations


def rename(old, new):
    def run(apps, schema_editor):
        apps.get_model('events', 'Position').objects.filter(tier=old).update(tier=new)
    return run


class Migration(migrations.Migration):

    dependencies = [('events', '0064_assigned_crew')]

    operations = [
        migrations.RunPython(rename('named', 'assigned'), rename('assigned', 'named')),
    ]
