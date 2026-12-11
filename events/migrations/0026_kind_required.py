"""Every event has a kind, now that 0025 has given each one."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0025_seed_event_kinds'),
    ]

    operations = [
        migrations.AlterField(
            model_name='baseevent',
            name='kind',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='events', to='events.eventkind'),
        ),
    ]
