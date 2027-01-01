"""The Price list what-if report, on invented events and prices: what events would come to on another price list, added up each way,
what it has no price for, and which events it names."""
from decimal import Decimal

from django.urls import reverse

from analytics.tests.util import PageShows
from data.tests.util import ViewTestCase
from events.models import Event2019, EventArbitrary, Pricelist, Rental, ServicePrice
from finance.tests.test_activity import show, when


class WhatIfTests(PageShows, ViewTestCase):
    """This fiscal year's price list has lighting at $400 and sound at $300. The next has $500 and $310. Three events are on
    the first: one SGA funds, one it doesn't, and one the reader may not see."""

    def setUp(self):
        super().setUp()
        self.now = self.price_list('Example FY27', 400, 300)
        self.next = self.price_list('Example FY28', 500, 310)
        self.funded = self.on_the_list('Funded Show', self.student, self.l2, is_sga_funded=True)
        self.paying = self.on_the_list('Paying Show', self.department, self.l2, self.s2)
        self.quiet = self.on_the_list('Quiet Show', self.department, self.s2, sensitive=True)
        self.allow('view_analytics')

    def price_list(self, name, lighting, sound):
        pricelist = Pricelist.objects.create(name=name, rental_fee_percentage=10)
        for service, cost in ((self.l2, lighting), (self.s2, sound)):
            ServicePrice.objects.create(service=service, pricelist=pricelist, cost=cost)
        return pricelist

    def on_the_list(self, name, client, *services, **fields):
        return self.book(show(name, when(2026, 9, 21), client, pricelist=self.now, uses_new_discounts=True, **fields), *services)

    def get(self, **params):
        response = self.client.get(reverse('analytics:report', args=['what-if']), {'list': self.next.pk, **params})
        self.assertOk(response)
        return response

    def rows(self, title, **params):
        report = self.get(**params).context['report']
        section = next(section for section in report.sections if section.title == title)
        return {row.cells['name']: [row.cells.get(key) for key in ('events', 'now', 'then', 'change', 'clients')]
                for row in section.rows}

    def test_the_change_is_added_up_each_way_and_every_table_has_the_same_total(self):
        self.assertEqual(self.rows('By funding'), {'SGA-funded': [1, 400, 500, 100, 0],
                                                   'Not SGA-funded': [2, 1000, 1120, 120, 120]})
        self.assertEqual(self.rows('By service'), {'Lighting': [2, 800, 1000, 200, 100], 'Sound': [2, 600, 620, 20, 20]})
        report = self.get().context['report']
        self.assertEqual([stat.value for stat in report.stats], [3, 1400, 1620, 220, 120])
        for section in report.sections[:5]:
            for key in ('now', 'then', 'change', 'clients'):
                self.assertEqual(sum(row.cells[key] for row in section.rows), section.total.cells[key], (section.title, key))

    def test_nobody_pays_the_change_on_lnls_own_event(self):
        Event2019.objects.filter(pk=self.paying.pk).update(lnl_own=True)
        self.assertEqual(self.rows('By funding')['Not SGA-funded'], [2, 1000, 1120, 120, 10])
        self.assertEqual(self.rows('By service')['Lighting'], [2, 800, 1000, 200, 0])
        report = self.get().context['report']
        section = next(section for section in report.sections if section.title == 'Largest changes')
        self.assertEqual([row.cells.get('funded') for row in section.rows], ['Nobody', 'SGA', None])

    def test_the_rental_fee_follows_the_list_and_what_was_hired_is_not_compared(self):
        Rental.objects.create(event=self.paying, name='Truss', cost=Decimal('200.00'), quantity=1)
        EventArbitrary.objects.create(event=self.paying, key_name='Gels', key_value=Decimal('50'))
        Pricelist.objects.filter(pk=self.next.pk).update(rental_fee_percentage=20)
        self.assertEqual(self.rows('By service')['Rental fee'], [1, 20, 40, 20, 20])

    def test_a_percent_goes_on_top_and_a_mistyped_one_is_said(self):
        self.assertEqual(self.rows('By funding', percent='10')['SGA-funded'], [1, 400, 550, 150, 0])
        self.assertContains(self.get(percent='10'), 'On Example FY28 plus 10%')
        self.assertContains(self.get(percent='10'), 'FY27 to date on the Example FY28 price list, plus 10%')
        self.assertEqual(self.rows('By funding', percent='-10')['SGA-funded'], [1, 400, 450, 50, 0])
        for typed in ('lots', '-100', 'nan', '1e9'):
            page = self.get(percent=typed)
            self.assertContains(page, 'a percent from -99 to 1000, so nothing is added.')
            self.assertEqual(page.context['report'].stats[2].value, 1620)

    def test_it_opens_on_the_list_new_events_use(self):
        Pricelist.objects.filter(pk=self.now.pk).update(is_default_pricelist=True)
        for asked_for in ('', 'nothing'):
            report = self.get(list=asked_for).context['report']
            self.assertEqual(report.stats[2].label, 'On Example FY27')
            self.assertEqual(report.stats[3].value, 0)

    def test_the_list_and_percent_stay_when_dates_are_typed_and_the_dates_when_they_change(self):
        page = self.get(percent='5', **{'from': '2026-09-01', 'to': '2026-09-30'})
        self.assertContains(page, '<input type="hidden" name="list" value="%d">' % self.next.pk, count=2)
        self.assertContains(page, '<input type="hidden" name="percent" value="5">', count=2)
        self.assertContains(page, '<input type="hidden" name="from" value="2026-09-01">', count=1)

    def test_only_events_the_reader_may_see_are_named(self):
        largest = self.rows('Largest changes')
        self.assertEqual(list(largest), ['Paying Show', 'Funded Show', "1 event you can't see"])
        self.assertEqual(largest["1 event you can't see"][3], 10)
        self.assertNotContains(self.get(format='csv'), 'Quiet Show')
        self.allow('view_hidden_event')
        self.assertIn('Quiet Show', self.rows('Largest changes'))

    def test_how_far_events_move(self):
        self.assertEqual({name: cells[0] for name, cells in self.rows('How far each event moves').items()},
                         {'Up by $100 to $250': 2, 'Up by less than $25': 1})

    def test_prices_to_look_at(self):
        self.assertNotContains(self.get(), 'Prices to look at')
        ServicePrice.objects.filter(pricelist=self.next, service=self.l2).delete()
        ServicePrice.objects.filter(pricelist=self.next, service=self.s2).update(cost=0)
        report = self.get().context['report']
        self.assertEqual([(row.cells['name'], row.cells['why'], row.cells['events']) for row in report.sections[-1].rows],
                         [('L2: Basic Dynamic Lighting', 'Not on this list, so it keeps the price it had', 2),
                          ('S2: Basic Sound Event', '$0 on this list', 2)])

    def test_events_on_no_price_list_are_counted_and_left_out(self):
        self.assertContains(self.get(), 'on no price list, so they are left out.')
        Event2019.objects.update(pricelist=None)
        Pricelist.objects.all().delete()
        self.assertContains(self.get(), 'There is no price list yet.')
