"""
What LNL's work was worth and who it was for, read from the events app.

A show's service value, worked out in bulk, has to equal what
the events app says, ``lnl_services_subtotal``, for every pricing path: price
lists, the original discount, the newer discounts and fees, and 2012 events.
Shared out across the services, it has to add back up to the cent. What a
show is charged, SGA-funded or not, has to equal ``cost_total``.
The reports made of it are analytics' (``analytics/tests/test_reports.py``).
"""
import datetime
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from events import pricing, terms
from events.models import (BaseEvent, Category, ClientCategory, Discount, DiscountPrice, Event, Event2019, EventArbitrary, EventDiscount,
                           EventFee, Extra, ExtraInstance, ExtraPrice, Fee, FeePrice, Lighting, Pricelist, PullItem, Rental,
                           Service, ServiceInstance, ServicePrice, Sound, Term)
from events.tests.generators import CategoryFactory, Event2019Factory, EventFactory, OrgFactory
from finance import activity
from finance.activity import _allocate, load_work
from finance.calculators import event_prices
from finance.models import Billing, client_of, money, reset_finance_cache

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


class Catalog:
    """ The events app's categories and a few services, priced in round numbers. """

    def build_catalog(self):
        self.lighting = CategoryFactory.create(name='Lighting')
        self.sound = CategoryFactory.create(name='Sound')
        self.projection = CategoryFactory.create(name='Projection', is_projection=True)
        self.power = CategoryFactory.create(name='Power')
        self.l2 = Service.objects.create(longname='L2: Basic Dynamic Lighting',
                                         base_cost=Decimal('400.00'),
                                         category=self.lighting)
        self.s2 = Service.objects.create(longname='S2: Basic Sound Event',
                                         base_cost=Decimal('300.00'),
                                         category=self.sound)
        self.dp = Service.objects.create(longname='Digital Projection',
                                         base_cost=Decimal('100.00'),
                                         category=self.projection)
        self.pd = Service.objects.create(longname='Power Distribution',
                                         base_cost=Decimal('50.00'),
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


def priced(event):
    """ The one show, as load_work prices it. """
    return [work for work in load_work(today=TODAY) if work.event.pk == event.pk][0]


# ---------------------------------------------------------------------------
# Pricing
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


class PricingTests(Catalog, TestCase):
    """ Every pricing path agrees with the events app's own arithmetic. """

    def setUp(self):
        self.build_catalog()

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

    def test_a_category_changed_after_the_bill_moves_a_row_and_no_total(self):
        pricelist = Pricelist.objects.create(name='2027')
        package = Discount.objects.create(name='Package')
        package.categories.set([self.lighting, self.sound])
        DiscountPrice.objects.create(discount=package, pricelist=pricelist, percent=Decimal('10'))
        event = show('Formal', when(2026, 3, 1), pricelist=pricelist, uses_new_discounts=True)
        event.applied_discounts.set([package])
        pricing.freeze(self.book(event, self.l2, self.s2, self.pd))
        package.categories.set([self.power])
        Service.objects.filter(pk=self.s2.pk).update(category=self.projection)
        work = self.assertAgrees(event)
        self.assertEqual(work.value, Decimal('680.00'))
        self.assertEqual([work.value_in(name) for name in ('Lighting', 'Sound', 'Projection', 'Power')],
                         [Decimal('360.00'), Decimal('0.00'), Decimal('270.00'), Decimal('50.00')])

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
                                           category=self.lighting)
        legacy_s = Sound.objects.create(longname='S2', base_cost=Decimal('100'),
                                        category=self.sound)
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
            PullItem.objects.create(event=event, item='Uplight', quantity=4, unit_price=Decimal('10.00'),
                                    periods=2)
            PullItem.objects.create(event=event, item='Cable', quantity=9)
            work = priced(event)
            model = type(event).objects.get(pk=event.pk)
            self.assertEqual(work.rental_fee, model.rental_fee_total)
            self.assertEqual(work.full_price, model.cost_total_pre_sga)
            self.assertEqual(work.charged, model.cost_total)
            # 700 of services, 60 of one-offs, 80 of LNL's gear rented out (4 for 2 weeks at 10, the
            # unpriced cable free), 750 of hired gear and 10% of the 600 the fee applies to.
            self.assertEqual(work.gear_cost, Decimal('80.00'))
            self.assertEqual((work.full_price, work.charged),
                             (Decimal('1650.00'), Decimal('810.00') if sga_funded
                              else Decimal('1650.00')))

    def test_the_original_discount_system_charges_neither_hired_gear_nor_a_fee_on_it(self):
        for sga_funded in (False, True):
            event = self.book(show('Formal %s' % sga_funded, when(2026, 9, 1), uses_new_discounts=False,
                                   is_sga_funded=sga_funded), self.l2)
            Rental.objects.create(event=event, name='Truss', cost=Decimal('300.00'), quantity=2)
            EventArbitrary.objects.create(event=event, key_name='Gels', key_value=Decimal('20.00'), key_quantity=1)
            work = priced(event)
            model = type(event).objects.get(pk=event.pk)
            self.assertEqual((work.full_price, work.charged), (model.cost_total_pre_sga, model.cost_total))
            self.assertEqual(work.rental_fee, 0)
            self.assertEqual((work.full_price, work.charged), (420, 20 if sga_funded else 420))


class EventPriceTests(Catalog, TestCase):
    """
    ``event_prices`` (what a multi-bill is shared out by) is the events
    app's ``cost_total`` on every pricing path, quirks included, and costs the
    same few queries however many events it prices.
    """

    def setUp(self):
        self.build_catalog()

    def assertPricedLikeTheModel(self, *events):
        prices = event_prices([event.pk for event in events])
        for event in events:
            model = type(event).objects.get(pk=event.pk)
            self.assertEqual(prices[event.pk], money(model.cost_total), event.event_name)
        return prices

    def extras(self, event):
        """ Hired gear, part of it under the rental fee, a one-off charge and LNL's own gear rented out. """
        Rental.objects.create(event=event, name='Truss', cost=Decimal('300.00'), quantity=2)
        Rental.objects.create(event=event, name='Van', cost=Decimal('150.00'),
                              rental_fee_applied=False)
        EventArbitrary.objects.create(event=event, key_name='Gels', key_value=Decimal('20.00'),
                                      key_quantity=3)
        PullItem.objects.create(event=event, item='Uplight', quantity=4, unit_price=Decimal('10.00'),
                                per=PullItem.RENTAL)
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
        # SGA-funded show on it comes to its one-offs, 3 at $20: not LNL's
        # gear rented out either.
        self.assertEqual(prices[events[1].pk], Decimal('60.00'))

    def test_a_2012_event(self):
        legacy_l = Lighting.objects.create(longname='L2', base_cost=Decimal('200.03'),
                                           category=self.lighting)
        legacy_s = Sound.objects.create(longname='S2', base_cost=Decimal('100'),
                                        category=self.sound)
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
            reset_finance_cache()
            with CaptureQueriesContext(connection) as captured:
                event_prices([event.pk for event in events])
            return len(captured)

        self.assertEqual(queries_for(2), queries_for(12))


class OtherListTests(Catalog, TestCase):
    """
    An event priced again on another price list comes to what the events app
    would charge with that list picked on it, on every pricing path.
    """

    def setUp(self):
        self.build_catalog()
        self.package = Discount.objects.create(name='Package')
        self.package.categories.set([self.lighting, self.sound])
        self.late = Fee.objects.create(name='Late booking')
        self.late.categories.set([self.sound, self.power])
        self.old = self.price_list('Old', '333.33', '19.99', 10, '7.5', 15)
        self.new = self.price_list('New', '410.05', '22.22', 12, '5', 20)
        self.events = []
        for new in (False, True):
            for sga_funded in (False, True):
                event = self.book(show('Show %s %s' % (new, sga_funded), when(2026, 9, 1), pricelist=self.old,
                                       uses_new_discounts=new, is_sga_funded=sga_funded), self.l2, self.s2, self.pd, haze=3)
                Rental.objects.create(event=event, name='Truss', cost=Decimal('301.00'), quantity=1)
                event.applied_discounts.set([self.package])
                event.applied_fees.set([self.late])
                self.events.append(event)

    def price_list(self, name, lighting, haze, discount, fee, rental_fee):
        pricelist = Pricelist.objects.create(name=name, rental_fee_percentage=rental_fee)
        for service, cost in ((self.l2, lighting), (self.s2, 200), (self.pd, 45)):
            ServicePrice.objects.create(service=service, pricelist=pricelist, cost=cost)
        ExtraPrice.objects.create(extra=self.haze, pricelist=pricelist, cost=haze)
        DiscountPrice.objects.create(discount=self.package, pricelist=pricelist, percent=discount)
        FeePrice.objects.create(fee=self.late, pricelist=pricelist, percent=fee)
        return pricelist

    def figures(self, work):
        return work.value, work.rental_fee, work.charged, work.adjustments, [line.net for line in work.lines]

    def test_on_its_own_list_nothing_changes(self):
        other = activity.OtherList(self.old)
        for work in load_work(today=TODAY, billed=False):
            self.assertEqual(self.figures(other.priced(work)), self.figures(work), work.event.event_name)
        self.assertFalse(other.missing)

    def test_on_another_it_comes_to_what_the_events_app_charges_there(self):
        for event in self.events[::2]:
            pricing.freeze(event)  # what an event was quoted doesn't hold on a list it was never quoted on
        other = activity.OtherList(self.new)
        there = {work.event.pk: other.priced(work) for work in load_work(today=TODAY, billed=False)}
        Event2019.objects.update(pricelist=self.new, frozen_rental_fee_percent=None, prices_frozen_on=None)
        for rows, frozen in ((ServiceInstance, 'frozen_unit_price'), (ExtraInstance, 'frozen_unit_price'),
                             (EventDiscount, 'frozen_percent'), (EventFee, 'frozen_percent')):
            rows.objects.update(**{frozen: None})
        for event in Event2019.objects.all():
            self.assertEqual((there[event.pk].value, there[event.pk].charged), (event.lnl_services_subtotal, event.cost_total),
                             event.event_name)

    def test_a_percent_on_top_goes_on_every_price_and_no_rate(self):
        work = next(work for work in load_work(today=TODAY, billed=False) if work.event.pk == self.events[2].pk)
        more = activity.OtherList(self.old, 10).priced(work)
        self.assertEqual([line.amount for line in more.lines],
                         [Decimal('366.66'), Decimal('220.00'), Decimal('49.50'), 3 * Decimal('21.99')])
        self.assertEqual(more.rental_fee, work.rental_fee)

    def test_what_the_list_has_no_price_for_keeps_the_one_it_had(self):
        ServicePrice.objects.filter(service=self.l2, pricelist=self.new).delete()
        DiscountPrice.objects.filter(pricelist=self.new).delete()
        other = activity.OtherList(self.new, 50)
        work = next(work for work in load_work(today=TODAY, billed=False) if work.event.pk == self.events[2].pk)
        there = other.priced(work)
        self.assertEqual([line.amount for line in there.lines][:2], [Decimal('333.33'), Decimal('300.00')])
        self.assertEqual(there.adjustments[0].key, ('discount', self.package.pk))
        self.assertEqual(other.missing, {('service', self.l2.pk): 1, ('discount', self.package.pk): 1})


class LoadWorkTests(Catalog, TestCase):
    """ Which shows count. """

    def setUp(self):
        self.build_catalog()
        self.ran = show('Ran', when(2026, 3, 1), self.student)

    def names(self, **kwargs):
        return [work.event.event_name for work in load_work(today=TODAY, **kwargs)]

    def test_only_approved_shows_that_ran(self):
        show('Canceled', when(2026, 3, 2), cancelled=True)
        show('Test', when(2026, 3, 3), test_event=True)
        show('Not approved', when(2026, 3, 4), approved=False)
        show('Still to come', when(2026, 11, 1))
        self.assertEqual(self.names(), ['Ran'])

    def test_a_show_says_which_client_category_answered_for_it(self):
        reset_finance_cache('client_categories')
        self.addCleanup(reset_finance_cache, 'client_categories')
        category = ClientCategory.objects.filter(counts_as='department').first()
        self.department.category = category
        self.department.save()
        show('For a department', when(2026, 3, 5), self.department)
        # The student organization is placed by its Workday fund, so no category answered.
        self.assertEqual([(work.event.event_name, work.category) for work in load_work(today=TODAY)],
                         [('Ran', None), ('For a department', category.pk)])

    def test_a_show_still_to_come_has_its_charges_only_when_asked(self):
        coming = show('Still to come', when(2026, 11, 1), self.student)
        EventArbitrary.objects.create(event=coming, key_name='Tape', key_value=Decimal('30.00'))
        state = BaseEvent.objects.get(pk=coming.pk).state
        self.assertEqual(activity.load_coming([state], TODAY, costs=True)[0].full_price, Decimal('30.00'))
        with self.assertRaises(AttributeError):
            activity.load_coming([state], TODAY)[0].full_price

    def test_a_show_later_today_is_still_to_come(self):
        now = timezone.now()
        show('Just started', now - datetime.timedelta(minutes=1))
        show('Tonight', now + datetime.timedelta(minutes=1))
        names = [work.event.event_name for work in load_work()]
        self.assertIn('Just started', names)
        self.assertNotIn('Tonight', names)

    def test_categories_come_in_the_order_set_in_the_admin(self):
        Category.objects.filter(pk=self.sound.pk).update(order=1)
        self.assertEqual(activity.category_names()[0], 'Sound')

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

    def _of_both_models(self):
        """ A 2019 event and a 2012 one, each with services and extras, and with a client but nobody to bill. """
        self.book(self.ran, self.l2, self.s2, haze=1)
        booked = self.book(show('Nobody To Bill', when(2026, 3, 2), None), self.dp, haze=2)
        level = Lighting.objects.create(longname='L2', base_cost=Decimal('200.03'), category=self.lighting)
        old = show('Old Gala', when(2026, 3, 3), None, model=EventFactory, lighting=level)
        old.otherservices.set([self.dp])
        uncounted = Extra.objects.create(name='Cable', cost=Decimal('9.00'), desc='', category=self.power)
        ExtraInstance.objects.create(event=old, extra=uncounted, quant=1)
        for event in (booked, old):
            event.org.set([self.department])

    def test_what_a_show_booked_is_the_same_with_its_prices_or_without(self):
        self._of_both_models()
        expected = [{'Lighting', 'Sound'}, {'Projection', 'Lighting'}, {'Lighting', 'Projection'}]
        self.assertEqual([{line.category_name for line in work.lines} for work in load_work(today=TODAY)], expected)
        for priced in (True, False):
            self.assertEqual([work.booked for work in load_work(today=TODAY, priced=priced, booked=True)], expected)

    def test_a_show_says_which_services_and_extras_it_booked_as_its_lines_are_keyed(self):
        self._of_both_models()
        for priced in (True, False):
            for work in load_work(today=TODAY, priced=priced, booked=True):
                if priced:
                    self.assertEqual(work.items, {line.key for line in work.lines})
                self.assertTrue(work.items)

    def test_everything_a_chart_reads_is_loaded_with_the_shows(self):
        """ Only some of an event's columns are loaded, and reading any other would be a query for each event. """
        self._of_both_models()
        self.assertTrue(priced(self.ran).client_type)  # finance's own settings are read once and kept
        loaded = load_work(today=TODAY, billed=False, related=('kind', 'location__building'))
        with self.assertNumQueries(0):
            for work in loaded:
                self.assertIsNotNone(work.client)
                self.assertFalse(work.is_external)
                self.assertTrue(work.booked)
                self.assertEqual(work.charged, work.full_price)
                event = work.event
                (event.pk, event.event_name, event.kind.name, event.location.building, event.submitted_on, event.state,
                 event.datetime_start, event.datetime_end, event.time_unknown)


class LoadAnyTests(Catalog, TestCase):
    """ Every event and who it was for, for the menus analytics narrows a page by. """

    def setUp(self):
        self.build_catalog()
        self.billed = show('Billed', when(2026, 3, 1), self.department)
        self.attached = show('Attached', when(2026, 3, 2))
        self.attached.org.add(self.student)
        self.nobody = show('Nobody', when(2026, 3, 3))

    def test_a_long_list_says_who_each_event_was_for_as_one_event_does(self):
        """ The clients are read from what was loaded with the list, and the answer is the one ``client_of`` gives an
        event loaded alone. """
        work = activity.load_any()
        with self.assertNumQueries(0):
            found = {item.event.event_name: item.client for item in work}
        self.assertEqual(found, {'Billed': self.department, 'Attached': self.student, 'Nobody': None})
        for event in (self.billed, self.attached, self.nobody):
            self.assertEqual(client_of(Event2019.objects.get(pk=event.pk)), found[event.event_name])

    def test_without_clients_it_asks_for_none(self):
        with CaptureQueriesContext(connection) as asked:
            activity.load_any(clients=False)
        self.assertFalse([query['sql'] for query in asked if 'organization' in query['sql'].lower()])


# ---------------------------------------------------------------------------
# The terms of 2025 to 2026, for whoever tests by term
# ---------------------------------------------------------------------------

#: Invented days of classes for 2025 to 2026. The test database has A26 on
#: (data/test_runner.py), so with these every day from A25 has a term.
TERMS_2025 = (('A', 2025, (8, 21), (10, 10)), ('B', 2025, (10, 20), (12, 12)),
              ('C', 2026, (1, 14), (3, 6)), ('D', 2026, (3, 16), (5, 6)),
              ('E1', 2026, (5, 21), (6, 26)), ('E2', 2026, (7, 7), (8, 10)))


def type_in_terms():
    """ The 2025 to 2026 terms, as the Secretary would type them in. """
    for term, year, start, end in TERMS_2025:
        Term.objects.create(term=term, year=year, classes_start=datetime.date(year, *start),
                            classes_end=datetime.date(year, *end))


class TermsInTests(TestCase):

    def setUp(self):
        type_in_terms()
        self.addCleanup(terms.forget)

    def test_a_fiscal_year_holds_whole_terms_by_when_classes_start(self):
        # E2-26's classes start in July, so it opens FY27, and E1-27 closes it though it counts into July.
        self.assertEqual([term.code for term in activity.terms_in((2027,))],
                         ['E2-26', 'A26', 'B26', 'C27', 'D27', 'E1-27'])
        self.assertEqual([term.code for term in activity.terms_in((2026,))], ['A25', 'B25', 'C26', 'D26', 'E1-26'])
