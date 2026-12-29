"""Frozen prices, and the checks and repairs around them.

An event is priced from its price list until a quote for it is made or it is billed. Then ``freeze`` copies each price and
percentage onto the event, and which categories each discount and fee covers, with each line's own. So the client pays
what they agreed to, and a price list or a discount can change without touching it. A line
added or changed afterwards is priced from the list until the next freeze: a revised quote or a correction bill.
``reprice`` undoes it all on purpose.

Migration ``finance`` 0003_production_rows froze the prices of events billed before the deploy, but not their
categories. Such an event has none, and a discount on it still covers what the discount covers today, until the event is
quoted or billed again.

The sums themselves are ``Event2019.cost_total`` and its parts, which read a frozen price when there is one. Finance works
the same sums out in bulk in ``finance/activity.py``, so a change to one is a change to both.
"""
from django.db import transaction
from django.db.models import Prefetch, prefetch_related_objects
from django.utils import timezone

from events.models import (Discount, Event2019, EventDiscount, EventFee, ExtraInstance, PullItem, ServiceInstance,
                           rows_of)


def priced(event):
    """Whether this kind of event has prices to freeze. 2012 events are history and never change."""
    return isinstance(event, Event2019)


def load(events):
    """Load at once what these events' prices are worked out from, so ``cost_total``, its parts and each line's ``cost``
    ask for nothing more. For a page that only shows them: what is loaded stays as it was, so nothing that then changes
    an event's lines or price list may call it first."""
    prefetch_related_objects(
        [event for event in events if priced(event)],
        'pricelist__serviceprice_set', 'pricelist__extraprice_set', 'pricelist__discountprice_set',
        'pricelist__feeprice_set',
        Prefetch('serviceinstance_set', ServiceInstance.objects.select_related('service__category')),
        Prefetch('extrainstance_set', ExtraInstance.objects.select_related('extra__category')),
        Prefetch('discount_rows', EventDiscount.objects.select_related('discount')), 'discount_rows__discount__categories',
        Prefetch('fee_rows', EventFee.objects.select_related('fee')), 'fee_rows__fee__categories',
        'rentals', 'arbitraryfees', 'pull_list')


def _lines(event):
    return [*rows_of(event.serviceinstance_set, 'service'), *rows_of(event.extrainstance_set, 'extra')]


def _percent_rows(event):
    return [*rows_of(event.discount_rows, 'discount'), *rows_of(event.fee_rows, 'fee')]


def freeze(event):
    """Fix every price on the event that isn't fixed yet, and what its discounts and fees cover."""
    if not priced(event):
        return
    with transaction.atomic():
        for line in _lines(event):
            if line.frozen_unit_price is None:
                type(line).objects.filter(pk=line.pk).update(frozen_unit_price=line.cost)
            if line.frozen_category_id is None:
                type(line).objects.filter(pk=line.pk).update(frozen_category=line.priced_category)
        for row in _percent_rows(event):
            if row.frozen_percent is None and row.percent is not None:
                type(row).objects.filter(pk=row.pk).update(frozen_percent=row.percent)
            if row.frozen_categories is None and row.percent is not None:
                type(row).objects.filter(pk=row.pk).update(frozen_categories=row.covers)
        # A gear line's typed price is already fixed; fix how many weeks or days too, so moving the dates later
        # doesn't change a quote that was made
        for line in event.pull_list.filter(unit_price__isnull=False, periods=None).exclude(per=PullItem.RENTAL):
            PullItem.objects.filter(pk=line.pk).update(periods=line.period_count)
        event.frozen_rental_fee_percent = event.rental_fee_percent
        event.prices_frozen_on = timezone.now()
        Event2019.objects.filter(pk=event.pk).update(
            frozen_rental_fee_percent=event.frozen_rental_fee_percent, prices_frozen_on=event.prices_frozen_on)


def reprice(event):
    """Let go of every frozen price, so the event is priced from its price list again, and its gear by the weeks or days
    between its dates."""
    with transaction.atomic():
        event.serviceinstance_set.update(frozen_unit_price=None, frozen_category=None)
        event.extrainstance_set.update(frozen_unit_price=None, frozen_category=None)
        event.discount_rows.update(frozen_percent=None, frozen_categories=None)
        event.fee_rows.update(frozen_percent=None, frozen_categories=None)
        # A number of weeks someone typed can't be told from a fixed one, so it goes too; the reprice page says so
        event.pull_list.filter(unit_price__isnull=False).exclude(per=PullItem.RENTAL).update(periods=None)
        event.frozen_rental_fee_percent = event.prices_frozen_on = None
        Event2019.objects.filter(pk=event.pk).update(frozen_rental_fee_percent=None, prices_frozen_on=None)


def price_after_repricing(event):
    """What the event would come to if it were repriced now. Repriced for real and rolled back, so the two can't
    disagree."""
    with transaction.atomic():
        reprice(event)
        repriced = Event2019.objects.get(pk=event.pk)
        load([repriced])
        total = repriced.cost_total
        transaction.set_rollback(True)
    event.refresh_from_db(fields=['frozen_rental_fee_percent', 'prices_frozen_on'])
    return total


def loose_lines(event):
    """What was added or changed since the event's prices were frozen, so it is at today's price: the names."""
    if not priced(event) or event.prices_frozen_on is None:
        return []
    return [str(getattr(line, 'service', None) or line.extra) for line in _lines(event)
            if line.frozen_unit_price is None] \
        + [str(row.item) for row in _percent_rows(event) if row.frozen_percent is None]


def problems(event):
    """What stops the event's price from being right, as sentences: services or extras booked with no price list and
    not frozen yet, which are at their base prices, and a fee or discount with no percentage, which the total leaves
    out. Making a quote or reviewing the event with one of these takes a reason. Only for an event on the new
    discounts."""
    if not priced(event) or not event.uses_new_discounts:
        return []
    found = []
    if event.pricelist_id is None and (event.serviceinstance_set.exists() or event.extrainstance_set.exists()) \
            and event.prices_frozen_on is None:
        found.append('It has no price list, so its services are at their old base prices.')
    for row in _percent_rows(event):
        if row.percent is None:
            found.append('The price list %s has no percentage for "%s", so it counts for nothing.' % (
                event.pricelist or '(none)', row.item))
    return found


def apply_automatic_discounts(event):
    """Give the event each discount that what is booked earns it, and take back the ones it no longer does. One an officer
    ticked by hand stays."""
    if not priced(event) or not event.uses_new_discounts:
        return
    booked = {line.priced_category.pk for line in rows_of(event.serviceinstance_set, 'service__category')}
    for discount in Discount.objects.prefetch_related('required_categories'):
        needs = {category.pk for category in discount.required_categories.all()}
        if needs and needs <= booked:
            EventDiscount.objects.get_or_create(event=event, discount=discount, defaults={'automatic': True})
        elif needs:
            event.discount_rows.filter(discount=discount, automatic=True).delete()
