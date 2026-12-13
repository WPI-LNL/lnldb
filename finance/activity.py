"""
What LNL's work was worth, read from the events app, priced in bulk.

**Service value** is what the events app would charge for LNL's own services
and extras, after its discounts and fees: ``Event2019.lnl_services_subtotal``.
It leaves out two things the client may also be charged for, because neither is
LNL's work or LNL's gear: hired-in gear (passed through at cost, plus a fee)
and one-off charges. :func:`event_price` is what a show is charged,
``cost_total``.

Pricing one show through the model costs a query for every service on it, and
a page prices hundreds. :class:`PriceBook` loads every price once and the
functions here work the same figures out in memory, line by line, with the
discounts and fees shared out across the lines they apply to so that each
service, each category and each show add up to the cent. The arithmetic
mirrors the events app's; ``finance.tests.test_activity`` holds the two
together. :func:`finance.calculators.event_prices` prices multi-bills with it,
and event analytics (``analytics/work.py``) prices every show in a stretch of
time with it.
"""
import decimal
from collections import namedtuple

from finance.models import ZERO, money


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------

CENT = decimal.Decimal('0.01')

#: The categories the events app's original discount covers: 15% off these
#: services, and every extra, on a show that has both lighting and sound.
OLD_DISCOUNT_CATEGORIES = ('Lighting', 'Sound', 'Rigging', 'Power')
OLD_DISCOUNT_RATE = decimal.Decimal('.15')


class PriceBook(object):
    """ Every price-list price, discount and fee rate, loaded once. """

    def __init__(self):
        from events.models import DiscountPrice, ExtraPrice, FeePrice, ServicePrice

        self.services = {(row.service_id, row.pricelist_id): row.cost
                         for row in ServicePrice.objects.all()}
        self.extras = {(row.extra_id, row.pricelist_id): row.cost
                       for row in ExtraPrice.objects.all()}
        self.discounts = {(row.discount_id, row.pricelist_id): row.percent
                          for row in DiscountPrice.objects.all()}
        self.fees = {(row.fee_id, row.pricelist_id): row.percent
                     for row in FeePrice.objects.all()}


class Line(object):
    """
    One priced thing on a show: a service, or an extra and how many of it.

    ``amount`` is its price; ``net`` is its price after its share of the
    show's discounts and fees, so the lines of a show add up to its value.
    """

    SERVICE, EXTRA = 'service', 'extra'

    def __init__(self, kind, item, category, quantity, amount):
        self.kind = kind
        self.item = item
        self.category = category
        self.quantity = quantity
        self.amount = amount
        self.net = amount

    @property
    def key(self):
        """ What the line is, across shows: ``('service', pk)`` or ``('extra', pk)``. """
        return (self.kind, self.item.pk)

    @property
    def category_name(self):
        return self.category.name if self.category is not None else 'Other'


def _allocate(amount, weights):
    """
    ``amount`` split across ``weights`` in proportion, to the cent, adding up
    to ``amount`` exactly: each part is rounded down and the cents left over
    go to the parts that lost the most to rounding.
    """
    total = sum(weights, ZERO)
    if not total:
        return [ZERO for _ in weights]
    cents = int((amount / CENT).to_integral_value())
    raw = [decimal.Decimal(cents) * weight / total for weight in weights]
    parts = [int(share) for share in raw]
    left = cents - sum(parts)
    for index in sorted(range(len(raw)), key=lambda i: parts[i] - raw[i])[:left]:
        parts[index] += 1
    return [decimal.Decimal(part) * CENT for part in parts]


def _share_out(lines, amount, sign):
    """ Take ``amount`` off (``sign`` -1) or add it to (+1) ``lines``, by price. """
    for line, part in zip(lines, _allocate(amount, [line.amount for line in lines])):
        line.net += sign * part


def _percent_of(total, percent):
    """ A discount or fee, as the events app works it out: rounded down to the cent. """
    value = total * decimal.Decimal(percent) / decimal.Decimal('100')
    return value.quantize(CENT, rounding=decimal.ROUND_DOWN)


def lines_2019(event, book):
    """ A 2019 event's services and extras, priced and with discounts and fees shared out. A frozen price wins. """
    pricelist = event.pricelist_id
    lines = []
    for instance in event.serviceinstance_set.all():
        service = instance.service
        cost = instance.frozen_unit_price
        if cost is None and pricelist:
            cost = book.services.get((service.pk, pricelist))
        lines.append(Line(Line.SERVICE, service, service.category, 1,
                          service.base_cost if cost is None else cost))
    for instance in event.extrainstance_set.all():
        extra = instance.extra
        cost = instance.frozen_unit_price
        if cost is None and pricelist:
            cost = book.extras.get((extra.pk, pricelist))
        cost = extra.cost if cost is None else cost
        lines.append(Line(Line.EXTRA, extra, extra.category, instance.quant,
                          instance.quant * cost))

    if not event.uses_new_discounts:
        # Event2019.discount_applied and discount_value.
        names = {line.category_name for line in lines if line.kind == Line.SERVICE}
        if 'Lighting' in names and 'Sound' in names:
            covered = [line for line in lines
                       if line.kind == Line.EXTRA or line.category_name in OLD_DISCOUNT_CATEGORIES]
            total = sum((line.amount for line in covered), ZERO)
            discount = (total * OLD_DISCOUNT_RATE).quantize(CENT, rounding=decimal.ROUND_DOWN)
            _share_out(covered, discount, -1)
        return lines

    # Event2019.get_discount_values and get_fee_values: each one only with a
    # frozen rate or a price list that gives it one, over the categories it names.
    for rows, rates, sign in ((event.discount_rows.all(), book.discounts, -1),
                              (event.fee_rows.all(), book.fees, 1)):
        for row in rows:
            adjustment, percent = row.item, row.frozen_percent
            if percent is None and pricelist:
                percent = rates.get((adjustment.pk, pricelist))
            if percent is None:
                continue
            categories = {category.pk for category in adjustment.categories.all()}
            covered = [line for line in lines if line.category is not None and
                       line.category.pk in categories]
            total = sum((line.amount for line in covered), ZERO)
            if total:
                _share_out(covered, _percent_of(total, percent), sign)
    return lines


def lines_legacy(event):
    """
    A 2012 event's services and extras, as ``Event.cost_total`` prices them:
    list prices, extras only in the four categories it counts, and 15% off the
    lighting and sound services when the show has both.
    """
    lines = [Line(Line.SERVICE, service, service.category, 1, service.base_cost)
             for service in (event.lighting, event.sound, event.projection)
             if service is not None]
    lines += [Line(Line.SERVICE, service, service.category, 1, service.base_cost)
              for service in event.otherservices.all()]
    lines += [Line(Line.EXTRA, instance.extra, instance.extra.category, instance.quant,
                   instance.quant * instance.extra.cost)
              for instance in event.extrainstance_set.all()
              if instance.extra.category.name in ('Lighting', 'Sound', 'Projection', 'Misc')]
    if event.lighting is not None and event.sound is not None:
        pair = [line for line in lines[:2]]
        discount = money((event.lighting.base_cost + event.sound.base_cost) * OLD_DISCOUNT_RATE)
        _share_out(pair, discount, -1)
    return lines


def event_price(event, book):
    """
    What the events app charges for a show, ``cost_total``, worked out in
    memory from ``book`` and the show's prefetched services, extras, discounts,
    fees, rentals and one-off charges (see
    :func:`finance.calculators.event_prices`, which loads them).

    It follows the model step for step, quirks included, because a multi-bill
    is shared out by it and the share has to be what the model would give: a
    2019 show on the original discount leaves its hired gear out, fee and all,
    so an SGA-funded one of those comes to its one-off charges alone; a 2012
    show's discount is not rounded. ``finance.tests.test_activity``
    holds it to the model.
    """
    return event_price_parts(event, book).charged


#: A show's full price before the SGA-funded rule (``cost_total_pre_sga``) and
#: what it is charged (``cost_total``).
Price = namedtuple('Price', 'full charged')


def event_price_parts(event, book, lines=None):
    """
    :func:`event_price`, with the full price beside it: a :data:`Price`.
    ``lines`` are the show's priced lines when the caller already has them.
    A 2012 show has no SGA-funded rule, so the two are the same.
    """
    from events.models import Event, Event2019

    oneoffs = sum((fee.totalcost for fee in event.arbitraryfees.all()), ZERO)
    if isinstance(event, Event2019):
        lines = lines_2019(event, book) if lines is None else lines
        services = sum((line.net for line in lines), ZERO)
        rentals = list(event.rentals.all())
        # The original discount never charged for hired gear, so there is no fee to take back off.
        rental_fee = rental_fee_of(event, rentals) if event.uses_new_discounts else ZERO
        if event.uses_new_discounts:
            before_sga = (services + oneoffs + sum((rental.totalcost for rental in rentals), ZERO)
                          + rental_fee)
        else:
            before_sga = services + oneoffs
        if event.is_sga_funded:
            return Price(before_sga, before_sga - services - rental_fee)
        return Price(before_sga, before_sga)
    if isinstance(event, Event):
        total = sum((service.base_cost for service in (event.lighting, event.sound, event.projection)
                     if service is not None), ZERO)
        total += sum((service.base_cost for service in event.otherservices.all()), ZERO)
        total += sum((instance.quant * instance.extra.cost for instance in event.extrainstance_set.all()
                      if instance.extra.category is not None and
                      instance.extra.category.name in ('Lighting', 'Sound', 'Projection', 'Misc')),
                     ZERO)
        if event.lighting is not None and event.sound is not None:
            total -= (decimal.Decimal(event.sound.base_cost + event.lighting.base_cost)
                      * OLD_DISCOUNT_RATE)
        return Price(total + oneoffs, total + oneoffs)
    total = getattr(event, 'cost_total', ZERO)
    return Price(total, total)


def rental_fee_of(event, rentals):
    """
    LNL's fee on a 2019 event's hired gear, as ``Event2019.rental_fee_total``
    works it out. A 2012 event charged none.
    """
    if not hasattr(event, 'pricelist_id'):
        return ZERO
    percent = event.rental_fee_percent
    applicable = sum((decimal.Decimal(rental.totalcost) for rental in rentals
                      if rental.rental_fee_applied), ZERO)
    return (applicable * decimal.Decimal(percent) / 100).quantize(CENT, rounding=decimal.ROUND_DOWN)
