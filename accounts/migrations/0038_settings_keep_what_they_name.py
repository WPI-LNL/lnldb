"""A PIT level or kind of meeting that the membership settings name can't be deleted, where deleting one emptied the setting,
and empty means none is needed. Nothing in the database changes."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0037_officers_edit_mdc'),
        ('meetings', '0012_names_and_one_default_list'),
        ('projection', '0019_pit_names'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='officer',
            options={'verbose_name': 'officer position'},
        ),
        migrations.AlterField(
            model_name='membershipsettings',
            name='activation_level',
            field=models.ForeignKey(blank=True, help_text='The PIT they hold, or any above it. Blank when none is needed.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='projection.pitlevel', verbose_name='PIT to activate'),
        ),
        migrations.AlterField(
            model_name='membershipsettings',
            name='meeting_type',
            field=models.ForeignKey(blank=True, help_text='The kind of meeting that counts, which Home counts for each member too. Blank for every kind.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='meetings.meetingtype', verbose_name='Kind of meeting to stay Active'),
        ),
    ]
