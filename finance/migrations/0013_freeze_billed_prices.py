"""Fixes the prices of every event that already has a bill at what they are today, so a later change to a price list can't
move them. Nothing's total changes. ``manage.py price_drift`` lists the bills whose event had already moved away from
them. It is here rather than in the events app because the bills are finance's."""
from django.db import migrations
from django.db.models import Q
from django.utils import timezone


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
        ('events', '0042_automatic_discounts_and_permission'),
        ('finance', '0012_no_bill_needed_automatic'),
    ]

    operations = [migrations.RunPython(freeze, migrations.RunPython.noop)]
