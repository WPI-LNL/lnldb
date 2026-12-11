"""Drop what the old crew shape needed: a crew row's single role, and a role's lead and active-member boxes, which
belong to the crew row's tier now (0055 to 0058 moved everything across)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('events', '0058_retire_crew_chief_role')]

    operations = [
        migrations.RemoveField(model_name='position', name='role'),
        migrations.RemoveField(model_name='crewrole', name='is_lead'),
        migrations.RemoveField(model_name='crewrole', name='requires_active'),
        migrations.AlterField(
            model_name='crewrole',
            name='category',
            field=models.ForeignKey(blank=True, help_text='The department it belongs to.', null=True,
                                    on_delete=models.deletion.SET_NULL, related_name='crew_roles', to='events.category'),
        ),
        migrations.AlterField(
            model_name='crewrole',
            name='active',
            field=models.BooleanField(default=True, help_text='Offered for new crew. Untick a role instead of deleting '
                                                              'it, so past events keep it.'),
        ),
    ]
