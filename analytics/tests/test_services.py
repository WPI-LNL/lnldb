"""The Services tab's charts, on invented events and prices: what the work was made of, what was booked, what fees and
discounts came to, and each service's price on the newest price lists."""
from decimal import Decimal

from django.test import TestCase

from analytics import money, services
from analytics.tests.util import Shows
from events.models import (BaseEvent, Category, Discount, DiscountPrice, EventDiscount, EventFee, Fee, FeePrice, Pricelist,
                           Rental, Service, ServicePrice)
from finance.tests.test_activity import show, when


class ServicesTests(Shows, TestCase):
    tab = services

    def test_services_booked_counts_a_categorys_extras_when_asked(self):
        lighting = str(self.lighting.pk)
        self.book(BaseEvent.objects.get(event_name='Fall Show 2'), haze=2)
        services_only = self.answer('booked', booked=lighting, per='year')
        self.assertNotIn('Hazer', self.figures(services_only))
        answer = self.answer('booked', booked=lighting, per='year', **{'booked-of': 'extras'})
        self.assertEqual(self.figures(answer), {'Hazer': [0, 0, 1]})
        self.assertIn('extra', answer.covers)
        self.assertEqual(answer.parts[0][0], 'Extra')

    def setUp(self):
        super().setUp()
        self.before = Pricelist.objects.create(name='Example FY26')
        self.list = Pricelist.objects.create(name='Example FY27', rental_fee_percentage=15)
        for service, old, new in ((self.l2, 380, 500), (self.s2, 300, 350)):
            ServicePrice.objects.create(service=service, pricelist=self.before, cost=old)
            ServicePrice.objects.create(service=service, pricelist=self.list, cost=new)

    def on_the_list(self, *booked, discount=None, fee=None, **extras):
        """An event of this fiscal year on the new price list, with 10% off sound or 20% on lighting."""
        event = self.book(show('Listed', when(2026, 9, 21), self.student, pricelist=self.list, uses_new_discounts=True),
                          *booked, **extras)
        if discount:
            EventDiscount.objects.create(event=event, discount=discount)
        if fee:
            EventFee.objects.create(event=event, fee=fee)
        return event

    def percentages(self):
        discount, fee = Discount.objects.create(name='Example discount'), Fee.objects.create(name='Example fee')
        discount.categories.add(self.sound)
        fee.categories.add(self.lighting)
        DiscountPrice.objects.create(discount=discount, pricelist=self.list, percent=10)
        FeePrice.objects.create(fee=fee, pricelist=self.list, percent=20)
        return discount, fee

    def test_the_parts_of_a_year_add_up_to_what_the_work_was_worth(self):
        event = self.on_the_list(self.l2, haze=2)
        Rental.objects.create(event=event, name='Truss', cost=Decimal('200.00'), quantity=1)
        parts = {label: data[-1] for label, data in self.figures(self.answer('made-of')).items()}
        # A26: lighting 400, a film 100 and sound 300. The new one: lighting 500, two hazers, and 15% of its truss.
        self.assertEqual(parts, {'Lighting': 900, 'Sound': 300, 'Projection': 100, 'Extras': 50, 'Rental fee': 30})
        ask = self.ask()
        self.assertEqual(sum(parts.values()), money.tiles(money.load(ask), ask)[0].value)
        self.assertNotIn('Rental fee', self.figures(self.answer('made-of', fee='without')))

    def test_an_event_counts_once_under_each_service_of_the_category_picked(self):
        other = Service.objects.create(longname='S9: Example Sound', base_cost=10, category=self.sound)
        self.on_the_list(self.s2, self.s2, other)
        answer = self.answer('booked', picks={'booked': str(self.sound.pk), 'per': 'year'})
        self.assertEqual(self.figures(answer), {'S2: Basic Sound Event': [0, 2, 2], 'S9: Example Sound': [0, 0, 1]})
        self.assertEqual(answer.whole('', 'FY27 so far'), 2)
        self.assertEqual(self.figures(self.answer('booked', picks={'per': 'year'})), {'L2: Basic Dynamic Lighting': [0, 1, 1]})

    def test_by_term_an_event_is_in_the_term_of_its_day(self):
        answer = self.answer('booked')
        self.assertEqual({label: values[0][0] for label, values in answer.rows() if values[0][0]}, {'A25': 1, 'A26 so far': 1})

    def test_the_smallest_services_are_added_up_without_counting_an_event_twice(self):
        many = [Service.objects.create(longname='Example %d' % number, base_cost=1, category=self.sound)
                for number in range(7)]
        self.on_the_list(*many)
        answer = self.answer('booked', picks={'booked': str(self.sound.pk), 'per': 'year'})
        self.assertEqual(len(answer.series), 6)
        self.assertEqual(self.figures(answer)['Other'], [0, 0, 1])

    def test_fees_and_discounts_are_counted_and_added_up_as_the_price_has_them(self):
        discount, fee = self.percentages()
        event = self.on_the_list(self.l2, self.s2, discount=discount, fee=fee)
        self.on_the_list(self.l2, discount=discount)  # nothing the discount covers, so it did nothing
        answer = self.answer('adjusted')
        # The show of A25 with lighting and sound had the original 15% off its 700.
        self.assertEqual({label: [value for value, _ in cells] for label, cells in answer.rows()},
                         {'Original 15% discount': [0, 1, 0], 'Example discount': [0, 0, 1], 'Example fee': [0, 0, 1]})
        self.assertEqual(answer.labels[-1], 'Example fee')
        self.assertIn('The first with one off a price list is in FY27.', answer.covers)
        dollars = self.answer('adjusted', picks={'changed': 'dollars'})
        self.assertEqual({label: cells[-1][0] or cells[1][0] for label, cells in dollars.rows()},
                         {'Original 15% discount': 105, 'Example discount': 35, 'Example fee': 100})
        self.assertEqual(event.cost_total, 500 + 350 - 35 + 100)

    def test_each_service_has_its_price_on_every_list_that_has_it(self):
        new = Service.objects.create(longname='Example Uplight', base_cost=1, category=self.lighting)
        ServicePrice.objects.create(service=new, pricelist=self.list, cost=0)
        answer = self.answer('prices')
        self.assertEqual(answer.labels, ['Example Uplight', 'L2: Basic Dynamic Lighting'])
        self.assertEqual(self.figures(answer), {'Example FY27': [0, 500], 'Example FY26': [None, 380]})
        self.assertEqual(self.figures(self.answer('prices', picks={'prices': str(self.sound.pk)})),
                         {'Example FY27': [350], 'Example FY26': [300]})
        self.assertTrue(self.answer('prices', picks={'prices': str(self.power.pk)}).is_empty)

    def test_the_tiles_are_this_year_beside_the_same_days_of_last_year(self):
        discount, fee = self.percentages()
        self.on_the_list(self.l2, self.s2, discount=discount, fee=fee, haze=3)
        tiles = services.tiles(*self.loaded())
        self.assertEqual([tile.value for tile in tiles], [5, 3, 35, 115])
        self.assertEqual([tile.sub.split()[0] for tile in tiles], ['2', '0', '$105.00', '$0'])

    def test_with_nothing_on_file_every_chart_is_empty(self):
        BaseEvent.objects.all().delete()
        ServicePrice.objects.all().delete()
        Service.objects.all().delete()
        self.haze.delete()
        Category.objects.all().delete()
        ask = self.ask()
        loaded = services.load(ask)
        for chart in services.CHARTS:
            self.assertTrue(chart.answer(loaded, ask).is_empty, chart.key)
            chart.selects(ask)
