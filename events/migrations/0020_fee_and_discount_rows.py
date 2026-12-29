"""The fees and discounts on an event get a model of their own, so each can hold its percentage. Django can't give an
existing many-to-many a model, so only its picture of the tables changes here: the models take over the two tables that
are already there, and the next migration adds the new columns to them."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('events', '0019_move_bills_to_finance')]

    operations = [
        migrations.SeparateDatabaseAndState(state_operations=[
                migrations.CreateModel(
                    name='EventDiscount',
                    fields=[
                        ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('discount', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='events.discount')),
                        ('event', models.ForeignKey(db_column='event2019_id', on_delete=django.db.models.deletion.CASCADE, related_name='discount_rows', to='events.event2019')),
                    ],
                    options={
                        'db_table': 'events_event2019_applied_discounts',
                        'unique_together': {('event', 'discount')},
                    },
                ),
                migrations.AlterField(
                    model_name='event2019',
                    name='applied_discounts',
                    field=models.ManyToManyField(blank=True, help_text='Which discounts will be applied to this event.', through='events.EventDiscount', to='events.discount'),
                ),
                migrations.CreateModel(
                    name='EventFee',
                    fields=[
                        ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                        ('event', models.ForeignKey(db_column='event2019_id', on_delete=django.db.models.deletion.CASCADE, related_name='fee_rows', to='events.event2019')),
                        ('fee', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='events.fee')),
                    ],
                    options={
                        'db_table': 'events_event2019_applied_fees',
                        'unique_together': {('event', 'fee')},
                    },
                ),
                migrations.AlterField(
                    model_name='event2019',
                    name='applied_fees',
                    field=models.ManyToManyField(blank=True, help_text='Which fees will be applied to this event.', through='events.EventFee', to='events.fee'),
                ),
        ]),
    ]
