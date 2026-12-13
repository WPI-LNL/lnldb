"""
Finance's bulk copy of the events app's prices: what a show is charged,
``event_prices``, has to equal ``cost_total`` on every pricing path, and
discounts and fees shared out across lines have to add back up to the cent.

Event analytics prices every show with the same functions; its own tests
(``analytics.tests.test_work``) hold each show's service value to the model,
and borrow the catalogue and helpers here.
"""
import datetime
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from events.models import (Discount, DiscountPrice, EventArbitrary, Extra, ExtraInstance, ExtraPrice, Fee, FeePrice,
                           Lighting, Pricelist, Rental, Service, ServiceInstance, ServicePrice, Sound)
from events.tests.generators import CategoryFactory, Event2019Factory, EventFactory, OrgFactory
from finance.activity import PriceBook, _allocate, event_price_parts
from finance.calculators import event_prices
from finance.models import money

TODAY = datetime.date(2026, 10, 2)


def when(year, month, day):
    return datetime.datetime(year, month, day, 19, 0, tzinfo=datetime.timezone.utc)


def show(name, start, client=None, model=Event2019Factory, **fields):
    """ An approved event that ran on ``start``. """
    fields.setdefault('approved', True)
    event = model.create(event_name=name, billing_org=client, **fields)
    event.datetime_start = start
    event.datetime_end = start + datetime.timedelta(hours=3)
    event.save()
    return event


class Catalogue(object):
    """ The events app's categories and a few services, priced in round numbers. """

    def build_catalogue(self):
        self.lighting = CategoryFactory.create(name='Lighting')
        self.sound = CategoryFactory.create(name='Sound')
        self.projection = CategoryFactory.create(name='Projection', is_projection=True)
        self.power = CategoryFactory.create(name='Power')
        self.l2 = Service.objects.create(longname='L2: Basic Dynamic Lighting',
                                         base_cost=Decimal('400.00'), addtl_cost=0,
                                         category=self.lighting)
        self.s2 = Service.objects.create(longname='S2: Basic Sound Event',
                                         base_cost=Decimal('300.00'), addtl_cost=0,
                                         category=self.sound)
        self.dp = Service.objects.create(longname='Digital Projection',
                                         base_cost=Decimal('100.00'), addtl_cost=0,
                                         category=self.projection)
        self.pd = Service.objects.create(longname='Power Distribution',
                                         base_cost=Decimal('50.00'), addtl_cost=0,
                                         category=self.power)
        self.haze = Extra.objects.create(name='Hazer', cost=Decimal('25.00'), desc='Haze',
                                         category=self.lighting)
        self.student = OrgFactory.create(name='Masque', workday_fund=810)
        self.department = OrgFactory.create(name='Music Department', workday_fund=110)

    def book(self, event, *services, **extras):
        for service in services:
            ServiceInstance.objects.create(event=event, service=service)
        for extra, quantity in extras.items():
            ExtraInstance.objects.create(event=event, extra=getattr(self, extra), quant=quantity)
        return event


# ---------------------------------------------------------------------------
# Sharing out
# ---------------------------------------------------------------------------

class AllocateTests(TestCase):

    def test_parts_add_up_to_the_cent(self):
        parts = _allocate(Decimal('10.00'), [Decimal('1'), Decimal('1'), Decimal('1')])
        self.assertEqual(sum(parts), Decimal('10.00'))
        self.assertEqual(sorted(parts), [Decimal('3.33'), Decimal('3.33'), Decimal('3.34')])

    def test_in_proportion(self):
        self.assertEqual(_allocate(Decimal('60.00'), [Decimal('400'), Decimal('200')]),
                         [Decimal('40.00'), Decimal('20.00')])

    def test_nothing_to_share_by(self):
        self.assertEqual(_allocate(Decimal('5.00'), [Decimal('0')]), [Decimal('0')])


class EventPriceTests(Catalogue, TestCase):
    """
    ``event_prices`` (what a multi-bill is shared out by) is the events
    app's ``cost_total`` on every pricing path, quirks included, and costs the
    same few queries however many events it prices.
    """

    def setUp(self):
        self.build_catalogue()

    def assertPricedLikeTheModel(self, *events):
        prices = event_prices([event.pk for event in events])
        for event in events:
            model = type(event).objects.get(pk=event.pk)
            self.assertEqual(prices[event.pk], money(model.cost_total), event.event_name)
            full = event_price_parts(model, PriceBook()).full
            self.assertEqual(money(full), money(getattr(model, 'cost_total_pre_sga', model.cost_total)),
                             event.event_name)
        return prices

    def extras(self, event):
        """ Hired gear, part of it under the rental fee, and a one-off charge. """
        Rental.objects.create(event=event, name='Truss', cost=Decimal('300.00'), quantity=2)
        Rental.objects.create(event=event, name='Van', cost=Decimal('150.00'),
                              rental_fee_applied=False)
        EventArbitrary.objects.create(event=event, key_name='Gels', key_value=Decimal('20.00'),
                                      key_quantity=3)
        return event

    def test_every_2019_path(self):
        pricelist = Pricelist.objects.create(name='2027', rental_fee_percentage=Decimal('10'))
        ServicePrice.objects.create(service=self.l2, pricelist=pricelist, cost=Decimal('333.33'))
        ExtraPrice.objects.create(extra=self.haze, pricelist=pricelist, cost=Decimal('19.99'))
        package = Discount.objects.create(name='Package')
        package.categories.set([self.lighting, self.sound])
        DiscountPrice.objects.create(discount=package, pricelist=pricelist, percent=Decimal('10'))
        late = Fee.objects.create(name='Late booking')
        late.categories.set([self.sound, self.power])
        FeePrice.objects.create(fee=late, pricelist=pricelist, percent=Decimal('7.5'))
        events = []
        for new in (False, True):
            for sga_funded in (False, True):
                event = self.extras(self.book(
                    show('Show %s %s' % (new, sga_funded), when(2026, 9, 1), pricelist=pricelist,
                         uses_new_discounts=new, is_sga_funded=sga_funded),
                    self.l2, self.s2, self.dp, self.pd, haze=3))
                event.applied_discounts.set([package])
                event.applied_fees.set([late])
                events.append(event)
        events.append(self.book(show('No price list', when(2026, 9, 1)), self.s2, haze=1))
        prices = self.assertPricedLikeTheModel(*events)
        # The original discount leaves hired gear out, fee and all, so an
        # SGA-funded show on it comes to its one-offs: 3 at $20.
        self.assertEqual(prices[events[1].pk], Decimal('60.00'))

    def test_a_2012_event(self):
        legacy_l = Lighting.objects.create(longname='L2', base_cost=Decimal('200.03'),
                                           addtl_cost=0, category=self.lighting)
        legacy_s = Sound.objects.create(longname='S2', base_cost=Decimal('100'),
                                        addtl_cost=0, category=self.sound)
        event = show('Old Gala', when(2026, 3, 1), model=EventFactory, lighting=legacy_l,
                     sound=legacy_s)
        event.otherservices.set([self.dp])
        ExtraInstance.objects.create(event=event, extra=self.haze, quant=2)
        uncounted = Extra.objects.create(name='Cable', cost=Decimal('9.00'), desc='',
                                             category=self.power)
        ExtraInstance.objects.create(event=event, extra=uncounted, quant=1)
        EventArbitrary.objects.create(event=event, key_name='Damage', key_value=Decimal('80.00'),
                                      key_quantity=1)
        self.assertPricedLikeTheModel(event)

    def test_a_price_already_known_is_not_worked_out_again(self):
        event = self.book(show('Gala', when(2026, 3, 1)), self.s2)
        with self.assertNumQueries(0):
            self.assertEqual(event_prices([event.pk], {event.pk: Decimal('1.00')}),
                             {event.pk: Decimal('1.00')})

    def test_the_queries_do_not_grow_with_the_events(self):
        def queries_for(count):
            events = [self.book(show('Show %d' % index, when(2026, 3, 1)), self.l2, self.s2,
                                haze=1)
                      for index in range(count)]
            with CaptureQueriesContext(connection) as captured:
                event_prices([event.pk for event in events])
            return len(captured)

        self.assertEqual(queries_for(2), queries_for(12))
