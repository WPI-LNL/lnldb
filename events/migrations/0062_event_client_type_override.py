"""An event's own client type, over its client's, with the reason (the event analytics plan, A10). Every event
starts with none, so nothing is counted differently until someone sets one."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0061_seed_client_types'),
    ]

    operations = [
        migrations.AddField(
            model_name='baseevent',
            name='client_type_override',
            field=models.ForeignKey(blank=True, editable=False, help_text="This event's own client type, over its client's.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='events', to='events.clienttype', verbose_name='counts as'),
        ),
        migrations.AddField(
            model_name='baseevent',
            name='client_type_reason',
            field=models.CharField(blank=True, editable=False, help_text="Why this event isn't counted as its client is.", max_length=200, verbose_name='why it counts as that'),
        ),
    ]
