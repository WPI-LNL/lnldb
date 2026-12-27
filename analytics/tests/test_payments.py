"""The Money tab's charts of the ledger: who is shown them, that each figure is finance's own, and whose names are left out."""
import datetime
from decimal import Decimal

from django.urls import reverse

from analytics import money, payments
from analytics.tests.util import PageShows, new_client
from data.tests.util import ViewTestCase
from events.models import BaseEvent
from events.tests.generators import BuildingFactory, LocationFactory
from finance.calculators import revenue_by_source
from finance.models import ParsedTransaction, RevenueSource, WorkdayTransaction
from finance.tests.test_activity import show, when
from finance.tests.util import revenue_source

KEYS = ['income', 'paid-type', 'paid-service', 'paid-client']


def paid(amount, day, **fields):
    """A payment that reached Workday on ``day``, settled whole."""
    line = WorkdayTransaction.objects.create(
        operational_transaction='Example %d' % WorkdayTransaction.objects.count(), accounting_date=day,
        net_amount=Decimal(amount), supplier='', worktags_json={'ledger_account': '71100:Supplies'})
    return ParsedTransaction.objects.create(parent_transaction=line, amount=Decimal(amount), effective_date=day, **fields)


class PaymentTests(PageShows, ViewTestCase):
    tab = money

    def setUp(self):
        super().setUp()
        self.allow('view_analytics', payments.BOOKS.split('.')[1])
        self.address = reverse('analytics:money')
        concert = BaseEvent.objects.get(event_name='Concert')
        fall = BaseEvent.objects.get(event_name='Fall Show')
        paid('300.00', datetime.date(2026, 3, 1), linked_event=concert)
        # Held in FY26 and paid for in FY27, where it counts. L2 is $400 and S2 $300, so it is shared 4 to 3.
        paid('700.00', datetime.date(2026, 7, 15), linked_event=fall)
        paid('90.00', datetime.date(2026, 9, 20), linked_event=self.hidden)
        paid('1000.00', datetime.date(2026, 8, 1), non_event_revenue_type=revenue_source('sga_baseline'))

    def cards(self, **params):
        return {card['chart'].key: card['answer'] for card in self.client.get(self.address, params).context['cards']
                if card['chart'].key in KEYS}

    def test_only_someone_who_can_see_the_books_has_them(self):
        self.assertEqual(list(self.cards()), KEYS)
        self.assertContains(self.client.get(self.address), reverse('finance:dashboard'))
        self.user.user_permissions.clear()
        self.allow('view_analytics')
        self.assertEqual(self.cards(), {})
        self.assertNotContains(self.client.get(self.address), 'Income by source')
        for key in KEYS:
            self.assertEqual(self.client.get(self.address, {'csv': key}).status_code, 404)

    def test_a_payment_counts_in_the_year_it_came_in_and_each_chart_has_all_of_them(self):
        found = self.cards()
        # The first line imported is in FY26, so what came in before then isn't known.
        self.assertEqual(self.figures(found['paid-type']), {'Student organizations': [None, 0, 700],
                                                            'Departments and outside clients': [None, 300, 90]})
        self.assertEqual(self.figures(found['paid-service']), {'Lighting': [None, 0, 400], 'Sound': [None, 300, 390]})
        self.assertEqual(self.figures(found['income']), {'SGA Budget': [None, 0, 1000], 'Event billing': [None, 300, 790]})
        for answer in found.values():
            self.assertIn('The books start in FY26.', answer.covers)
        self.assertEqual({row['label']: row['amount'] for row in revenue_by_source(2027)},
                         {name: figures[-1] for name, figures in self.figures(found['income']).items()})

    def test_a_source_called_other_isnt_the_smallest_ones_added_up(self):
        other = RevenueSource.objects.get(name='Other')
        for number in range(5):
            source = RevenueSource.objects.create(name='Example source %d' % number, slug='example-%d' % number)
            paid('10.00', datetime.date(2026, 8, 2), non_event_revenue_type=source)
        paid('500.00', datetime.date(2026, 8, 2), non_event_revenue_type=other)
        figures = self.figures(self.cards()['income'])
        self.assertEqual((len(figures), figures['Other source'][-1], figures['Other'][-1]), (6, 500, 30))

    def test_a_client_is_named_only_with_what_was_paid_for_events_the_reader_may_see(self):
        answer = self.cards()['paid-client']
        self.assertEqual(dict(zip(answer.labels, self.figures(answer)['FY27 so far'])),
                         {self.student.name: 700, self.department.name: 0})
        self.assertIn("1 event you can't see left out.", answer.covers)
        self.allow('view_hidden_event')
        answer = self.cards()['paid-client']
        self.assertEqual(dict(zip(answer.labels, self.figures(answer)['All of them'])),
                         {self.student.name: 700, self.department.name: 390})
        self.assertNotIn('left out', answer.covers)

    def test_the_menus_at_the_top_narrow_what_was_paid_for_events_and_income_says_they_dont_narrow_it(self):
        hall = LocationFactory.create(building=BuildingFactory.create(name='Example Hall'))
        BaseEvent.objects.filter(event_name='Fall Show').update(location=hall)
        for params in ({'building': hall.building.pk}, {'type': 'student_org'}, {'service': self.lighting.pk}):
            found = self.cards(**params)
            self.assertEqual(self.figures(found['paid-type']), {'Student organizations': [None, 0, 700]}, params)
            self.assertEqual(self.figures(found['income'])['SGA Budget'], [None, 0, 1000])
            self.assertIn('only the partition switch', found['income'].covers)
        found = self.cards(projection='only')
        self.assertTrue(all(answer.is_empty for answer in found.values()))
        self.assertNotIn('only the partition switch', found['income'].covers)

    def test_it_asks_no_more_as_payments_are_added(self):
        def add(count):
            for number in range(count):
                event = self.book(show('More', when(2026, 9, 4), new_client()), self.l2, self.s2)
                paid('50.00', datetime.date(2026, 9, 5), linked_event=event)
        self.assertQueriesHold(self.address, add)
