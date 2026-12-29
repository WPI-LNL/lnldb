"""The old tables and columns, once the rows migrations have read them."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0022_production_rows'),
        ('finance', '0003_production_rows'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='eventccinstance',
            name='category',
        ),
        migrations.RemoveField(
            model_name='eventccinstance',
            name='crew_chief',
        ),
        migrations.RemoveField(
            model_name='eventccinstance',
            name='event',
        ),
        migrations.RemoveField(
            model_name='eventccinstance',
            name='service',
        ),
        migrations.RemoveField(
            model_name='eventccinstance',
            name='setup_location',
        ),
        migrations.RemoveField(
            model_name='workshopdate',
            name='workshop',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='approved',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='approved_by',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='approved_on',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='cancelled',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='cancelled_by',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='cancelled_on',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='closed',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='closed_by',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='closed_on',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='event_status',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='reviewed',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='reviewed_by',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='reviewed_on',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='sensitive',
        ),
        migrations.RemoveField(
            model_name='baseevent',
            name='test_event',
        ),
        migrations.RemoveField(
            model_name='event',
            name='ccs_needed',
        ),
        migrations.RemoveField(
            model_name='event2019',
            name='max_crew',
        ),
        migrations.RemoveField(
            model_name='organization',
            name='personal',
        ),
        migrations.RemoveField(
            model_name='service',
            name='addtl_cost',
        ),
        migrations.RemoveField(
            model_name='service',
            name='shortname',
        ),
        migrations.AlterField(
            model_name='baseevent',
            name='kind',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='events', to='events.eventkind'),
        ),
        migrations.DeleteModel(
            name='EventCCInstance',
        ),
        migrations.DeleteModel(
            name='Workshop',
        ),
        migrations.DeleteModel(
            name='WorkshopDate',
        ),
    ]
