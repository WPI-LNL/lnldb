"""Odd values typed into an address: every page still answers, and falls back to what it opens on."""
import io
from decimal import Decimal

from django.urls import reverse
from openpyxl import load_workbook

from analytics.reports import REPORTS
from analytics.tests.util import PageShows
from analytics.views import TABS
from data.tests.util import ViewTestCase
from events.models import EventArbitrary, Hours
from events.tests.generators import UserFactory


class OddAddressTests(PageShows, ViewTestCase):

    def setUp(self):
        super().setUp()
        self.allow('view_analytics', 'view_people')

    def pages(self):
        yield from (reverse('analytics:charts' if key == 'overview' else 'analytics:%s' % key) for key in TABS)
        yield from (reverse('analytics:report', args=[slug]) for slug in REPORTS)

    def test_a_digit_that_is_no_number_is_not_a_year_or_a_client(self):
        # A superscript two is a digit to str.isdigit and not a number to int().
        for page in self.pages():
            for name in ('upto', 'since', 'client', 'kind', 'service', 'building', 'fy', 'years'):
                self.assertOk(self.client.get(page, {name: '\u00b2'}))
        self.assertEqual(self.client.get(reverse('analytics:workbook'), {'upto': '\u00b2'}).status_code, 200)

    def test_a_year_from_before_the_first_event_is_drawn_empty(self):
        for page in self.pages():
            self.assertOk(self.client.get(page, {'upto': '1995'}))
            self.assertOk(self.client.get(page, {'since': '1995'}))
        response = self.client.get(reverse('analytics:charts'), {'upto': '1995'})
        upto = response.context['years'][1]
        self.assertEqual(upto.chosen, '1995')
        self.assertIn(('1995', 'FY95'), upto.options)
        self.assertEqual(response.context['tiles'][0].value, 0)
        # Nothing is wrong with the address, so nothing is said about it.
        self.assertFalse([warning for warning in response.context['warnings'] if 'not a choice' in warning])

    def test_a_page_without_the_menus_is_not_narrowed_by_an_address_that_names_one(self):
        # Neither event is SGA-funded, so narrowed to those the charge and the hours would be gone, and nothing would say so.
        EventArbitrary.objects.create(event=self.film, key_name='Popcorn', key_value=Decimal('25'))
        Hours.objects.create(event=self.film, user=UserFactory.create(), hours=Decimal('2.5'))
        for slug in ('charges', 'crew'):
            page = reverse('analytics:report', args=[slug])
            whole = self.client.get(page, {'format': 'csv'}).content
            self.assertIn(b'25.00' if slug == 'charges' else b'2.5', whole)
            for narrowed in ({'funding': 'funded'}, {'type': 'department'}):
                self.assertEqual(self.client.get(page, {'format': 'csv', **narrowed}).content, whole, (slug, narrowed))
        book = load_workbook(io.BytesIO(self.client.get(reverse('analytics:workbook'), {'funding': 'funded'}).content))
        self.assertEqual([row[6] for row in list(book['Charges'].values)[1:]], [25])
