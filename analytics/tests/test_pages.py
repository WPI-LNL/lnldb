"""The report pages: who may open them, what the address changes, what they name, and how many queries they cost."""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.models import Rental
from finance.tests.test_activity import Catalogue, show, when

PAGES = ('trends', 'rentals', 'events', 'charges')
TODAY = datetime.date(2026, 12, 8)


@mock.patch('django.utils.timezone.localdate', lambda *args: TODAY)
class PageTests(Catalogue, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        self.build_catalogue()

    def get(self, name, **params):
        return self.client.get(reverse('analytics:%s' % name), params)

    def test_they_need_the_permission(self):
        self.user.user_permissions.clear()
        for name in PAGES:
            self.assertEqual(self.get(name).status_code, 403, name)

    def test_they_draw_with_nothing_on_file(self):
        for name in PAGES:
            self.assertOk(self.get(name))

    def test_they_draw_and_download(self):
        event = self.book(show('Spring Gala', when(2026, 3, 1), self.student), self.l2, self.dp)
        Rental.objects.create(event=event, name='Line array', cost=Decimal('500.00'))
        for name in PAGES:
            response = self.get(name)
            self.assertOk(response)
            csv = self.get(name, format='csv')
            self.assertIn('attachment; filename="lnl-%s-' % name, csv['Content-Disposition'])
        self.assertContains(self.get('charges'), 'Line array')
        self.assertContains(self.get('trends'), 'chart-client-types')

    def test_the_address_changes_the_figures(self):
        self.book(show('Last year', when(2025, 10, 1), self.student), self.l2)
        self.book(show('Ours', when(2026, 10, 1), self.student, lnl_own=True), self.l2)
        self.book(show('Asked', when(2026, 12, 20), self.student, approved=False), self.l2)
        page = self.get('events', **{'from': 2027, 'to': 2027})
        self.assertNotContains(page, 'Last year')
        self.assertContains(page, 'Ours')
        events = self.get('trends', **{'from': 2027, 'to': 2027})
        both = self.get('trends', **{'from': 2027, 'to': 2027, 'not_confirmed': '1'})
        without = self.get('trends', **{'from': 2027, 'to': 2027, 'lnl_own': '0'})
        self.assertEqual(self.first_stat(events), '1')
        self.assertEqual(self.first_stat(both), '2')
        self.assertEqual(self.first_stat(without), '0')

    def first_stat(self, response):
        return [stat.value for stat in response.context['report'].stats][0].__str__()

    def test_a_hidden_event_counts_but_isnt_named(self):
        self.book(show('Secret Concert', when(2026, 3, 1), self.student, sensitive=True), self.l2)
        self.book(show('Open Concert', when(2026, 3, 2), self.student), self.l2)
        page = self.get('events')
        self.assertNotContains(page, 'Secret Concert')
        self.assertContains(page, "1 event you can&#x27;t see by name is left out")
        self.assertEqual(self.first_stat(self.get('trends', **{'from': 2026, 'to': 2026})), '2')

    def test_a_film_carries_the_purple_bar(self):
        self.book(show('Movie Night', when(2026, 3, 1), self.student), self.dp)
        self.assertContains(self.get('events'), 'lnl-row-projection')

    def test_the_queries_do_not_grow_with_the_events(self):
        def queries_for(count):
            for index in range(count):
                event = self.book(show('Show %s' % index, when(2026, 2, 1 + index), self.student), self.l2)
                Rental.objects.create(event=event, name='Speakers', cost=Decimal('100.00'))
            with CaptureQueriesContext(connection) as captured:
                self.get('trends')
            return len(captured)

        self.assertEqual(queries_for(2), queries_for(10))

    def test_they_are_in_the_analytics_tabs(self):
        page = self.get('trends')
        for name in PAGES:
            self.assertContains(page, reverse('analytics:%s' % name))
