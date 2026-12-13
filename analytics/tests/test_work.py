"""
Every show in a stretch of time, priced, with who it was for.

* **Pricing.** A show's service value, worked out in bulk, has to equal what
  the events app says, ``lnl_services_subtotal``, for every pricing path: price
  lists, the original discount, the newer discounts and fees, and 2012 events.
  Shared out across the services, it has to add back up to the cent. What a
  show is charged, SGA-funded or not, has to equal ``cost_total``.
* **Which shows count.**
"""
import datetime
from decimal import Decimal

from django.test import TestCase

from analytics.work import load_work
from events.models import (Discount, DiscountPrice, Event, EventArbitrary, ExtraInstance, ExtraPrice, Fee, FeePrice,
                           Lighting, Pricelist, Rental, ServicePrice, Sound)
from events.tests.generators import EventFactory
from finance.models import Billing
from finance.tests.test_activity import TODAY, Catalogue, show, when


def priced(event):
    """ The one show, as load_work prices it. """
    return [work for work in load_work(today=TODAY) if work.event.pk == event.pk][0]


class PricingTests(Catalogue, TestCase):
    """ Every pricing path agrees with the events app's own arithmetic. """

    def setUp(self):
        self.build_catalogue()

    def assertAgrees(self, event):
        """ The bulk figure is the model's, and its lines add up to it exactly. """
        work = priced(event)
        model = type(event).objects.get(pk=event.pk)
        self.assertEqual(work.value, model.lnl_services_subtotal)
        self.assertEqual(sum(line.net for line in work.lines), work.value)
        return work

    def test_list_prices_and_the_original_discount(self):
        """ Lighting and sound together: 15% off them, power and every extra; not projection. """
        event = self.book(show('Gala', when(2026, 3, 1)), self.l2, self.s2, self.dp, self.pd,
                          haze=2)
        work = self.assertAgrees(event)
        # 900 in all; (400 + 300 + 50 + 2 x 25) x 15% = 120 off, projection's 100 untouched.
        self.assertEqual(work.value, Decimal('780.00'))
        self.assertEqual(work.value_in('Projection'), Decimal('100.00'))
        self.assertEqual(work.value_in('Lighting'), Decimal('382.50'))

    def test_no_discount_without_both_lighting_and_sound(self):
        work = self.assertAgrees(self.book(show('Talk', when(2026, 3, 1)), self.s2, haze=1))
        self.assertEqual(work.value, Decimal('325.00'))

    def test_a_price_list_overrides_the_list_price(self):
        pricelist = Pricelist.objects.create(name='2026')
        ServicePrice.objects.create(service=self.l2, pricelist=pricelist, cost=Decimal('333.33'))
        ExtraPrice.objects.create(extra=self.haze, pricelist=pricelist, cost=Decimal('19.99'))
        event = show('Recital', when(2026, 3, 1), pricelist=pricelist)
        work = self.assertAgrees(self.book(event, self.l2, self.s2, haze=3))
        self.assertEqual(sum(line.amount for line in work.lines),
                         Decimal('333.33') + Decimal('300.00') + 3 * Decimal('19.99'))

    def test_the_newer_discounts_and_fees(self):
        pricelist = Pricelist.objects.create(name='2027')
        package = Discount.objects.create(name='Package')
        package.categories.set([self.lighting, self.sound])
        DiscountPrice.objects.create(discount=package, pricelist=pricelist, percent=Decimal('10'))
        late = Fee.objects.create(name='Late booking')
        late.categories.set([self.sound, self.power])
        FeePrice.objects.create(fee=late, pricelist=pricelist, percent=Decimal('7.5'))
        unpriced = Discount.objects.create(name='Not on this price list')
        unpriced.categories.set([self.projection])
        event = show('Formal', when(2026, 3, 1), pricelist=pricelist, uses_new_discounts=True)
        event.applied_discounts.set([package, unpriced])
        event.applied_fees.set([late])
        work = self.assertAgrees(self.book(event, self.l2, self.s2, self.dp, self.pd, haze=1))
        # Discount: 10% of 400 + 300 + 25 = 72.50. Fee: 7.5% of 300 + 50 = 26.25.
        self.assertEqual(work.value, Decimal('875.00') - Decimal('72.50') + Decimal('26.25'))

    def test_a_category_split_that_needs_rounding_still_adds_up(self):
        pricelist = Pricelist.objects.create(name='Odd')
        ServicePrice.objects.create(service=self.l2, pricelist=pricelist, cost=Decimal('333.33'))
        ServicePrice.objects.create(service=self.s2, pricelist=pricelist, cost=Decimal('333.33'))
        ServicePrice.objects.create(service=self.pd, pricelist=pricelist, cost=Decimal('333.34'))
        event = show('Odd', when(2026, 3, 1), pricelist=pricelist)
        work = self.assertAgrees(self.book(event, self.l2, self.s2, self.pd))
        self.assertEqual(sum(work.value_in(name) for name in ('Lighting', 'Sound', 'Power')),
                         work.value)

    def test_a_2012_event(self):
        legacy_l = Lighting.objects.create(longname='L2', base_cost=Decimal('200'),
                                           addtl_cost=0, category=self.lighting)
        legacy_s = Sound.objects.create(longname='S2', base_cost=Decimal('100'),
                                        addtl_cost=0, category=self.sound)
        event = show('Old Gala', when(2026, 3, 1), model=EventFactory, lighting=legacy_l,
                     sound=legacy_s)
        event.otherservices.set([self.dp])
        ExtraInstance.objects.create(event=event, extra=self.haze, quant=2)
        work = priced(event)
        model = Event.objects.get(pk=event.pk)
        self.assertEqual(work.value, model.cost_total - model.oneoff_total)
        self.assertEqual(work.value, Decimal('200') + 100 + 100 + 50 - 45)

    def test_hired_in_gear_and_one_off_charges_are_not_service_value(self):
        event = self.book(show('Concert', when(2026, 3, 1)), self.s2)
        Rental.objects.create(event=event, name='Line array', cost=Decimal('2000.00'), quantity=2)
        EventArbitrary.objects.create(event=event, key_name='Damage', key_value=Decimal('80.00'),
                                      key_quantity=1)
        work = priced(event)
        self.assertEqual(work.value, Decimal('300.00'))
        self.assertEqual((work.rental_items, work.rental_cost), (2, Decimal('4000.00')))

    def test_what_a_show_is_charged_is_the_events_apps_price(self):
        """ In full, or, SGA-funded, only its hired gear at cost and its one-off charges. """
        pricelist = Pricelist.objects.create(name='2027', rental_fee_percentage=Decimal('10'))
        for sga_funded in (False, True):
            event = self.book(show('Formal %s' % sga_funded, when(2026, 9, 1),
                                   pricelist=pricelist, uses_new_discounts=True,
                                   is_sga_funded=sga_funded), self.l2, self.s2)
            Rental.objects.create(event=event, name='Truss', cost=Decimal('300.00'), quantity=2)
            Rental.objects.create(event=event, name='Van', cost=Decimal('150.00'),
                                  rental_fee_applied=False)
            EventArbitrary.objects.create(event=event, key_name='Gels', key_value=Decimal('20.00'),
                                          key_quantity=3)
            work = priced(event)
            model = type(event).objects.get(pk=event.pk)
            self.assertEqual(work.rental_fee, model.rental_fee_total)
            self.assertEqual(work.full_price, model.cost_total_pre_sga)
            self.assertEqual(work.charged, model.cost_total)
            # 700 of services, 60 of one-offs, 750 of gear and 10% of the 600 the fee applies to.
            self.assertEqual((work.full_price, work.charged),
                             (Decimal('1570.00'), Decimal('810.00') if sga_funded
                              else Decimal('1570.00')))


class LoadWorkTests(Catalogue, TestCase):
    """ Which shows count. """

    def setUp(self):
        self.build_catalogue()
        self.ran = show('Ran', when(2026, 3, 1), self.student)

    def names(self, **kwargs):
        return [work.event.event_name for work in load_work(today=TODAY, **kwargs)]

    def test_only_approved_shows_that_ran(self):
        show('Cancelled', when(2026, 3, 2), cancelled=True)
        show('Test', when(2026, 3, 3), test_event=True)
        show('Not approved', when(2026, 3, 4), approved=False)
        show('Still to come', when(2026, 11, 1))
        self.assertEqual(self.names(), ['Ran'])

    def test_between_dates(self):
        show('Earlier', when(2025, 9, 1))
        self.assertEqual(self.names(first=datetime.date(2026, 1, 1)), ['Ran'])
        self.assertEqual(self.names(last=datetime.date(2025, 12, 31)), ['Earlier'])

    def test_who_it_was_for_and_what_was_billed(self):
        Billing.objects.create(event=self.ran, date_billed=datetime.date(2026, 3, 5),
                               amount=Decimal('450.00'))
        work = load_work(today=TODAY)[0]
        self.assertEqual((work.client, work.client_type, work.billed),
                         (self.student, 'student_org', Decimal('450.00')))
