"""Room to freeze what an event's discounts and fees cover, beside its frozen prices: which categories each covers, and
each line's own (``events/pricing.py``). Nothing is filled in. What a discount covered when an event was quoted or billed
before this was never written down, so those events and their bills stay as they are, and get theirs when they are quoted
or billed again. Rolling back drops what was frozen since."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0102_officers_edit_client_categories'),
    ]

    operations = [
        migrations.AddField(
            model_name='eventdiscount',
            name='frozen_categories',
            field=models.JSONField(blank=True, editable=False, help_text='The categories it covered then, their names by their ids.', null=True),
        ),
        migrations.AddField(
            model_name='eventfee',
            name='frozen_categories',
            field=models.JSONField(blank=True, editable=False, help_text='The categories it covered then, their names by their ids.', null=True),
        ),
        migrations.AddField(
            model_name='extrainstance',
            name='frozen_category',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.category'),
        ),
        migrations.AddField(
            model_name='serviceinstance',
            name='frozen_category',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.category'),
        ),
    ]
