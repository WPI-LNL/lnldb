"""Production's bills: their four content types relabeled from events to finance, and the prices of every event that
already has a bill fixed at what they are today. A new database has no bills, so this does nothing there.

The content types are relabeled rather than left behind, so what points at them by id (the admin's change history, the
models' permissions) follows the models. Freezing the prices means a later change to a price list can't move a billed
event, and nothing's total changes; ``manage.py price_drift`` lists the bills whose event had already moved away from
them. From finance 0003 and 0013 before the collapse (``docs/plans/dev-data.md``). Going back changes no row.
"""
from django.db import migrations
from django.db.models import Q
from django.utils import timezone


#: The content types that move with the models.
BILL_MODELS = ('billing', 'multibilling', 'billingemail', 'multibillingemail')


def relabel_content_types(source, target):
    def relabel(apps, schema_editor):
        ContentType = apps.get_model('contenttypes', 'ContentType')
        types = ContentType.objects.using(schema_editor.connection.alias)
        for model in BILL_MODELS:
            # Already there if a later migrate created it: then the old row is
            # simply stale, and Django's remove_stale_contenttypes clears it.
            if not types.filter(app_label=target, model=model).exists():
                types.filter(app_label=source, model=model).update(app_label=target)
    return relabel


def freeze(apps, schema_editor):
    def model(name):
        return apps.get_model('events', name)
    Event = model('Event2019')
    prices = {}
    for name, item, value in (('ServicePrice', 'service_id', 'cost'), ('ExtraPrice', 'extra_id', 'cost'),
                              ('DiscountPrice', 'discount_id', 'percent'), ('FeePrice', 'fee_id', 'percent')):
        prices[name] = {(row[0], row[1]): row[2] for row in model(name).objects.values_list(item, 'pricelist_id', value)}
    own = {'ServicePrice': dict(model('Service').objects.values_list('pk', 'base_cost')),
           'ExtraPrice': dict(model('Extra').objects.values_list('pk', 'cost')), 'DiscountPrice': {}, 'FeePrice': {}}
    fee = dict(model('Pricelist').objects.values_list('pk', 'rental_fee_percentage'))
    billed = dict(Event.objects.filter(
        Q(pk__in=apps.get_model('finance', 'Billing').objects.values('event'))
        | Q(pk__in=apps.get_model('finance', 'MultiBilling').events.through.objects.values('baseevent')),
        prices_frozen_on=None).values_list('pk', 'pricelist_id'))
    now = timezone.now()
    for line, item, table, column in (('ServiceInstance', 'service_id', 'ServicePrice', 'frozen_unit_price'),
                                      ('ExtraInstance', 'extra_id', 'ExtraPrice', 'frozen_unit_price'),
                                      ('EventDiscount', 'discount_id', 'DiscountPrice', 'frozen_percent'),
                                      ('EventFee', 'fee_id', 'FeePrice', 'frozen_percent')):
        Line = model(line)
        changed = []
        for row in Line.objects.filter(**{column: None}).only('pk', 'event_id', item):
            if row.event_id not in billed:
                continue
            key = getattr(row, item)
            price = prices[table].get((key, billed[row.event_id]), own[table].get(key))
            if price is not None:
                setattr(row, column, price)
                changed.append(row)
        Line.objects.bulk_update(changed, [column], batch_size=500)
    for pricelist in set(billed.values()):
        on_it = [pk for pk, which in billed.items() if which == pricelist]
        for start in range(0, len(on_it), 500):
            Event.objects.filter(pk__in=on_it[start:start + 500]).update(
                frozen_rental_fee_percent=fee.get(pricelist, 15), prices_frozen_on=now)


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0021_new_tables_and_columns'),
        ('finance', '0002_new_tables_and_columns'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.RunPython(relabel_content_types('events', 'finance'), relabel_content_types('finance', 'events')),
        migrations.RunPython(freeze, migrations.RunPython.noop),
    ]
