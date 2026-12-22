"""
What LNL's work was worth and who it was for, read from the events app.

Three layers, tested from the bottom up:

* **Pricing.** A show's service value, worked out in bulk, has to equal what
  the events app says, ``lnl_services_subtotal``, for every pricing path: price
  lists, the original discount, the newer discounts and fees, and 2012 events.
  Shared out across the services, it has to add back up to the cent. What a
  show is charged, SGA-funded or not, has to equal ``cost_total``.
* **The reports.** Student organizations against departments with the
  external wear percentage, and activity term over term and year over year.
* **The pages.**
"""
import csv
import datetime
import io
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from events import terms
from events.models import (Category, Discount, DiscountPrice, Event, EventArbitrary, Extra,
                           ExtraInstance, ExtraPrice, Fee, FeePrice, Lighting, Pricelist, PullItem, Rental,
                           Service, ServiceInstance, ServicePrice, Sound, Term)
from events.tests.generators import CategoryFactory, Event2019Factory, EventFactory, OrgFactory
from finance import activity, reports
from finance.activity import _allocate, load_work
from finance.calculators import event_prices
from finance.models import Billing, money, reset_finance_cache
from finance.reports import Period, activity_trends, as_csv, work_split
from finance.tests.test_views import FinanceViewTestCase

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
            reset_finance_cache()
            with CaptureQueriesContext(connection) as captured:
                event_prices([event.pk for event in events])
            return len(captured)

        self.assertEqual(queries_for(2), queries_for(12))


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


# ---------------------------------------------------------------------------
# Student organizations and departments
# ---------------------------------------------------------------------------

class WorkSplitTests(Catalog, TestCase):
    """
    FY26: Masque's show with lighting and sound ($595 after the 15% discount),
    the Music Department's sound-only show ($300, billed $300), and a show with
    no client and a projector ($100).
    """

    def setUp(self):
        self.build_catalog()
        self.book(show('Masque Show', when(2026, 2, 1), self.student), self.l2, self.s2)
        concert = self.book(show('Concert', when(2026, 3, 1), self.department), self.s2)
        Billing.objects.create(event=concert, date_billed=datetime.date(2026, 3, 3),
                               amount=Decimal('300.00'))
        self.book(show('Film', when(2026, 4, 1)), self.dp)
        self.report = work_split(Period.for_fiscal_year(2026, TODAY), TODAY)

    def stats(self):
        return {stat.label: stat.value for stat in self.report.stats}

    def table(self, title):
        return [s for s in self.report.sections if s.title == title][0]

    def test_the_value_of_each_side(self):
        stats = self.stats()
        self.assertEqual(stats['Student organizations'], Decimal('595.00'))
        self.assertEqual(stats['Departments and external'], Decimal('300.00'))
        self.assertEqual(stats['Service value'], Decimal('995.00'))

    def test_the_external_wear_percentage(self):
        """ 300 / (595 + 300), over the work that can be placed. """
        self.assertEqual(self.stats()['External wear percentage'], Decimal('33.5'))

    def test_who_the_work_was_for(self):
        rows = {row.cells['group']: row.cells for row in self.table('Who the work was for').rows}
        self.assertEqual((rows['Student organizations']['events'],
                          rows['Student organizations']['billed']), (1, Decimal('0.00')))
        self.assertEqual(rows['Departments and external']['billed'], Decimal('300.00'))
        self.assertEqual(rows['Not classified']['value'], Decimal('100.00'))

    def test_service_by_service(self):
        rows = {row.cells['category']: row.cells for row in self.table('By service').rows}
        # Masque's lighting: 400 less 15% = 340; sound 300 less 15% = 255.
        self.assertEqual((rows['Lighting']['student'], rows['Lighting']['wear']),
                         (Decimal('340.00'), Decimal('0.0')))
        self.assertEqual((rows['Sound']['student'], rows['Sound']['external'],
                          rows['Sound']['wear']),
                         (Decimal('255.00'), Decimal('300.00'), Decimal('54.1')))
        self.assertEqual(rows['Projection']['unplaced'], Decimal('100.00'))
        self.assertEqual(self.table('By service').total.cells['total'], Decimal('995.00'))

    def test_clients_by_value(self):
        clients = [row.cells['client'] for row in self.table('Clients').rows]
        self.assertEqual(clients, ['Masque', 'Music Department', 'No client on file'])

    def test_unplaced_work_is_a_warning_with_the_range_it_could_make(self):
        warning = self.report.warnings[0]
        self.assertIn('1 event worth $100.00 cannot be placed', warning)
        # (300 + 100) / 995 and 300 / 995.
        self.assertIn('make it 40.2%', warning)
        self.assertIn('student organizations, 30.2%', warning)

    def test_the_csv_writes_each_table_as_a_block(self):
        rows = list(csv.reader(io.StringIO(as_csv(self.report)[1:])))
        self.assertEqual(rows[0], ['Who the work was for'])
        self.assertEqual(rows[1][:3], ['Client type', 'Events', 'Share of events'])
        self.assertIn(['By service'], rows)


# ---------------------------------------------------------------------------
# Activity, term over term and year over year
# ---------------------------------------------------------------------------

#: Invented days of classes for 2025 to 2026. Migration 0079 seeds A26 on, so
#: with these every day from A25 has a term.
TERMS_2025 = (('A', 2025, (8, 21), (10, 10)), ('B', 2025, (10, 20), (12, 12)),
              ('C', 2026, (1, 14), (3, 6)), ('D', 2026, (3, 16), (5, 6)),
              ('E1', 2026, (5, 21), (6, 26)), ('E2', 2026, (7, 7), (8, 10)))


def type_in_terms():
    """ The 2025 to 2026 terms, as the Secretary would type them in. """
    for term, year, start, end in TERMS_2025:
        Term.objects.create(term=term, year=year, classes_start=datetime.date(year, *start),
                            classes_end=datetime.date(year, *end))


class ActivityTrendTests(Catalog, TestCase):
    """
    A25 (Sep 2025): Masque with L2 and S2, and two hazers.
    C26 (Feb 2026): the Music Department with S2, and a hired line array.
    A26 (Sep 2026): Masque with L2.
    """

    def setUp(self):
        type_in_terms()
        self.addCleanup(terms.forget)
        self.build_catalog()
        self.book(show('Fall Show', when(2025, 9, 10), self.student), self.l2, self.s2, haze=2)
        concert = self.book(show('Concert', when(2026, 2, 10), self.department), self.s2)
        Rental.objects.create(event=concert, name='Line array', cost=Decimal('500.00'),
                              quantity=3)
        self.book(show('Fall Show 2', when(2026, 9, 10), self.student), self.l2)

    def section(self, report, title):
        return [s for s in report.sections if s.title == title][0]

    def cells(self, report, title, line):
        for row in self.section(report, title).rows:
            if row.cells['line'] == line:
                return [row.cells[c.key] for c in report.columns[1:]]
        raise AssertionError('No %r under %s' % (line, title))

    def test_the_columns_are_the_terms_since_the_first_show(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual([c.label for c in report.columns],
                         ['Line', 'A25', 'B25', 'C26', 'D26', 'E1-26', 'E2-26', 'A26 to date',
                          'Change from A25, same point'])

    def test_a_fiscal_year_holds_whole_terms_by_when_classes_start(self):
        # E2-26's classes start in July, so it opens FY27, and E1-27 closes it though it counts into July.
        self.assertEqual([term.code for term in activity.terms_in((2027,))],
                         ['E2-26', 'A26', 'B26', 'C27', 'D27', 'E1-27'])
        self.assertEqual([term.code for term in activity.terms_in((2026,))], ['A25', 'B25', 'C26', 'D26', 'E1-26'])

    def test_who_it_was_for_by_term(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [1, 0, 0, 0, 0, 0, 1, 0])
        self.assertEqual(self.cells(report, 'Who it was for', 'Departments and external'),
                         [0, 0, 1, 0, 0, 0, 0, 0])

    def test_a_term_half_over_is_compared_up_to_the_same_point(self):
        """
        TODAY is 43 days after A26's classes began, so A25 counts up to 43 days
        after its own: Oct 3, 2025. A show on Oct 5, 2025 is after that point.
        """
        show('Late Show', when(2025, 10, 5), self.student)
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [2, 0, 0, 0, 0, 0, 1, 0])

    def test_days_with_no_term_have_a_column_of_their_own(self):
        """ July 2025 is before A25, and no E-Term 2 of 2025 is typed in. """
        show('Summer Show', when(2025, 7, 15), self.student)
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual([c.label for c in report.columns][-2:], ['No term', 'Change from A25, same point'])
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [1, 0, 0, 0, 0, 0, 1, 1, 0])
        self.assertIn('No term counts 1 event on days no term is typed in for', ' '.join(report.notes))

    def test_services_count_the_events_that_used_them(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Services', 'Sound'), [1, 0, 1, 0, 0, 0, 0, -1])

    def test_tiers_and_add_ons_count_what_was_booked(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Service tiers and add-ons', 'Hazer (add-on)'),
                         [2, 0, 0, 0, 0, 0, 0, -2])
        self.assertEqual(self.cells(report, 'Service tiers and add-ons', 'Hired-in gear (items)'),
                         [0, 0, 3, 0, 0, 0, 0, 0])

    def test_service_value_year_over_year(self):
        report = activity_trends(2027, 'year', 'value', TODAY)
        self.assertEqual([c.label for c in report.columns],
                         ['Line', 'FY26', 'FY27 to date', 'Change from FY26, same dates'])
        # FY26: (400 + 300 + 50) less 15% = 637.50, and 300. FY27: 400.
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [Decimal('637.50'), Decimal('400.00'), Decimal('-237.50')])
        self.assertEqual(self.cells(report, 'Services', 'Lighting'),
                         [Decimal('382.50'), Decimal('400.00'), Decimal('17.50')])

    def test_clients_beyond_the_top_are_rolled_up(self):
        original = reports.TREND_CLIENTS
        reports.TREND_CLIENTS = 1
        self.addCleanup(setattr, reports, 'TREND_CLIENTS', original)
        report = activity_trends(2027, 'term', 'events', TODAY)
        lines = [row.cells['line'] for row in self.section(report, 'Clients').rows]
        self.assertEqual(lines, ['Masque', '1 other clients'])

    def test_the_headlines_are_the_latest_column(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        stats = {stat.label: (stat.value, stat.sub) for stat in report.stats}
        self.assertEqual(stats['Events, A26 to date'], (1, '1 in A25, same point'))
        self.assertEqual(stats['External wear percentage, A26 to date'][0], Decimal('0.0'))


# ---------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------

class ActivityPageTests(Catalog, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.build_catalog()
        self.grant('view_subledger')
        self.book(show('Fall Show', when(2025, 9, 10), self.student), self.l2)

    def test_both_reports_draw_and_download(self):
        for slug, params in (('work-split', {'fy': '2026'}),
                             ('activity', {'fy': '2026', 'by': 'year', 'measure': 'value'}),
                             ('activity', {'fy': '2026'})):
            url = reverse('finance:report', args=[slug])
            self.assertOk(self.client.get(url, params))
            response = self.client.get(url, dict(params, format='csv'))
            self.assertIn('attachment; filename="lnl-%s-' % slug,
                          response['Content-Disposition'])

    def test_the_external_wear_percentage_is_on_the_page(self):
        response = self.client.get(reverse('finance:report', args=['work-split']), {'fy': '2026'})
        self.assertContains(response, 'External wear percentage')

    def test_an_unknown_grouping_falls_back_to_terms(self):
        response = self.client.get(reverse('finance:report', args=['activity']),
                                   {'fy': '2026', 'by': 'decade', 'measure': 'vibes'})
        self.assertContains(response, 'Term over term')

    def test_they_are_on_the_reports_tab(self):
        response = self.client.get(reverse('finance:reports'))
        self.assertContains(response, 'Student organizations and departments')
        self.assertContains(response, 'Event activity')

    def test_the_grouping_names_the_file(self):
        response = self.client.get(reverse('finance:report', args=['activity']),
                                   {'fy': '2026', 'by': 'year', 'measure': 'value',
                                    'format': 'csv'})
        self.assertIn('lnl-activity-year-value-fy26.csv', response['Content-Disposition'])
        self.assertTrue(activity.CLIENT_GROUPS)
