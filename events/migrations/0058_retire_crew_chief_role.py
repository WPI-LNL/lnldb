"""Crew chief is a tier now, not a role. Retire the "Crew chief" role: untick it, so it is offered for nothing and a
rollback still has it. 0059 then drops what the old shape needed."""
from django.db import migrations


def retire(apps, schema_editor):
    apps.get_model('events', 'CrewRole').objects.filter(is_lead=True).update(active=False)


def bring_back(apps, schema_editor):
    """0059 going back brings the boxes back unticked, so the lead role is found again by its seeded name."""
    CrewRole = apps.get_model('events', 'CrewRole')
    CrewRole.objects.filter(name='Crew chief').update(is_lead=True, requires_active=True, active=True)


class Migration(migrations.Migration):

    dependencies = [('events', '0057_one_crew_row_per_person')]

    operations = [migrations.RunPython(retire, bring_back)]
