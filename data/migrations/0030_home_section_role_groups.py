"""Home sections can belong to a group as a role, in a block of their own at the top of Home (Repeater Manager). 0031
moves the Radios section there."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('data', '0029_radios_section_group'),
    ]

    operations = [
        migrations.AddField(
            model_name='homesection',
            name='role_groups',
            field=models.ManyToManyField(blank=True, help_text="Makes it these groups' own, for a role that is a group and not an officer position: only their members see it, in a block at the top of Home headed with the group's name. Leave empty for everyone.", related_name='home_role_sections', to='auth.group'),
        ),
    ]
