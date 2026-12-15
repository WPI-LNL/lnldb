"""Drop the crew row's note and override reason, and the training a suggested role asked for. Roles are free text now,
so nothing checks a training, and a crew chief who isn't an active member, alumni or an officer is refused outright
rather than let through with a reason. Existing notes and reasons are not kept."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [('events', '0062_drop_crew_row_roles')]

    operations = [
        migrations.RemoveField(model_name='position', name='note'),
        migrations.RemoveField(model_name='position', name='override_reason'),
        migrations.RemoveField(model_name='crewrole', name='required_training'),
    ]
