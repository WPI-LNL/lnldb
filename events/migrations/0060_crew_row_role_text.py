"""The crew row's role as free text, beside the list of roles until 0061 moves them into it, and the end of the
one-row-per-person rules, since someone in two departments now has two rows (crew plan CR19 and CR20). The suggestions'
help text says what they are now. Its own migration, because MySQL can't undo a table change if a data migration in the
same file fails halfway."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('events', '0059_drop_old_crew_fields')]

    operations = [
        migrations.AddField(
            model_name='position',
            name='role',
            field=models.CharField(blank=True, max_length=64,
                                   help_text="Their job, if any, such as LD or A1. Free text; the suggestions are edited in the admin."),
        ),
        migrations.AlterField(
            model_name='crewrole', name='order',
            field=models.PositiveSmallIntegerField(default=100, help_text='Where this comes in the suggestions. Lowest first.'),
        ),
        migrations.AlterField(
            model_name='crewrole', name='category',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='crew_roles', to='events.category',
                                    help_text='The department it is suggested for. Empty: suggested for every department.'),
        ),
        migrations.AlterField(
            model_name='crewrole', name='active',
            field=models.BooleanField(default=True, help_text='Offered as a suggestion. Untick to stop suggesting it; rows '
                                                              'that already say it keep it.'),
        ),
        migrations.RemoveConstraint(model_name='position', name='one_crew_row_per_person_and_event'),
        migrations.RemoveConstraint(model_name='position', name='one_crew_row_per_person_and_group'),
    ]
