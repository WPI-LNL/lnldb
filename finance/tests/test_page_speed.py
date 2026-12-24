"""
What the finance pages ask of the database, and that what is worked out for a
whole page at once is what the slower one-at-a-time code gives.

* **The queries.** A page asks as many with five of everything as with two.
  Each page here once asked for something again for every row: a multi-bill's
  events and their prices, the emails that sent a bill, a dropdown's choices.
* **The totals.** ``billing_totals``, ``latest_bills`` and ``event_pnl_rows``
  asked for one flag skip loading the events that don't count, so they are
  held to the figures of the code that loads every one.
"""
import datetime
from decimal import Decimal

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from events.models import BaseEvent, EventArbitrary, Rental, Service, ServiceInstance
from events.tests.generators import CategoryFactory, OrgFactory
from finance.calculators import billing_totals, event_pnl_rows, latest_bill, latest_bills
from finance.models import (FRLineItem, FundingRequest, ParsedTransaction, TransactionStatus,
                            reset_finance_cache)
from finance.tests.test_bill_payments import filed, payment
from finance.tests.test_billing_page import bill, multibill, show
from finance.tests.test_revenue_sources import CacheResetMixin
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, encumbrance, fund

RAN = datetime.date(2025, 9, 10)
PAID_IN = datetime.date(2025, 10, 15)


class SeasonFixture:
    """ Shows billed every way there is, a few of each at a time. """

    def build(self):
        self.lighting = CategoryFactory.create(name='Lighting')
        self.service = Service.objects.create(longname='L1', base_cost=Decimal('100.00'), addtl_cost=0,
                                              category=self.lighting)
        self.request = FundingRequest.objects.create(name='Spring gear', fiscal_year=2026, reference='F.26.1')

    def priced(self, name, client=None):
        """ A show with a service, hired gear and a one-off charge, for a client of its own. """
        event = show(name, client or OrgFactory.create(name='Client of %s' % name), start=RAN)
        ServiceInstance.objects.create(event=event, service=self.service)
        Rental.objects.create(event=event, name='Fixture', cost=Decimal('20.00'), quantity=2)
        EventArbitrary.objects.create(event=event, key_name='Damage', key_value=Decimal('10.00'), key_quantity=1)
        return event

    def season(self, number):
        """ One more of everything. """
        ready = self.priced('Ready %s' % number)
        unpaid = self.priced('Unpaid %s' % number)
        bill(unpaid, '150.00', emailed_days_ago=5)
        paid = self.priced('Paid %s' % number)
        bill(paid, '80.00', emailed_days_ago=9, paid_days_ago=1)
        filed(paid, '80.00', PAID_IN)
        # On a multi-bill sent and partly paid, on one that is paid, and on both kinds of bill at once.
        films = [self.priced('Film %s.%s' % (number, part)) for part in range(2)]
        sent = multibill(films, OrgFactory.create(name='Films %s' % number), emailed_days_ago=4,
                         name='' if number % 2 else 'Films %s' % number)
        done = [self.priced('Done %s.%s' % (number, part)) for part in range(2)]
        multibill(done, OrgFactory.create(name='Done %s' % number), emailed_days_ago=9, paid_days_ago=2)
        ParsedTransaction.objects.create(
            parent_transaction=payment('2510000%s-ISD' % number, '100.00', PAID_IN), amount=Decimal('100.00'),
            effective_date=PAID_IN, status=TransactionStatus.SETTLED, linked_multibill=sent,
            fund_source=fund('legacy'))
        # Lost money on: hired gear charged to it and nothing received.
        self.cost(ready, 'C%s' % number, '-55.00')
        # Waiting in the queue: a cost and a payment. And something encumbered.
        self.make_txn('Q%s' % number, '-30.00', date=PAID_IN, memo='Rental for Ready %s' % number)
        payment('2520000%s-ISD' % number, '40.00', PAID_IN)
        ParsedTransaction.objects.create(
            encumbrance=encumbrance('Order %s' % number, PAID_IN), amount=Decimal('-30.00'), effective_date=PAID_IN,
            description='Order %s' % number, fund_source=fund('legacy'), lnl_spend_category=category())
        FRLineItem.objects.create(funding_request=self.request, name='Line %s' % number,
                                  amount_requested=Decimal('100.00'), amount_awarded=Decimal('100.00'))
        return ready, unpaid, paid, films, done

    def cost(self, event, op, amount):
        return ParsedTransaction.objects.create(
            parent_transaction=self.make_txn(op, amount, date=PAID_IN), amount=Decimal(amount), effective_date=PAID_IN,
            status=TransactionStatus.SETTLED, linked_event=event, fund_source=fund('legacy'),
            lnl_spend_category=category())


class PageQueryTests(SeasonFixture, CacheResetMixin, FinanceViewTestCase):
    def setUp(self):
        super().setUp()
        self.build()
        self.user.is_superuser = True
        self.user.save()

    def queries(self, url):
        reset_finance_cache()
        with CaptureQueriesContext(connection) as captured:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        return len(captured)

    def test_more_rows_take_no_more_queries(self):
        for number in range(2):
            self.season(number)
        report = [reverse('finance:report', args=[slug]) + '?fy=2026' for slug in (
            'events', 'owed-to-lnl', 'fund-balances', 'income-and-spending')]
        pages = report + [reverse('finance:%s' % name) + '?fy=2026' for name in (
            'dashboard', 'balances', 'events', 'ledger', 'fr-list', 'multibill-list')]
        pages += [reverse('finance:billing') + '?fy=2026&stage=%s' % stage for stage in ('ready', 'unpaid', 'paid')]
        pages.append(reverse('finance:fr-edit', args=[self.request.pk]))
        few = {page: self.queries(page) for page in pages}
        for number in range(2, 5):
            self.season(number)
        for page in pages:
            with self.subTest(page=page):
                self.assertLessEqual(self.queries(page), few[page])

    def test_a_longer_queue_reads_its_dropdowns_once(self):
        """
        What is left for each row is its own: a payment asks after its ISD
        number, its show and its amount (5 queries), a rental its shows (4).
        """
        for number in range(2):
            self.season(number)
        few = self.queries(reverse('finance:queue') + '?fy=2026')
        for number in range(2, 5):
            self.season(number)
        self.assertLessEqual(self.queries(reverse('finance:queue') + '?fy=2026'), few + 3 * 9)

    def test_a_multibill_loads_its_events_once(self):
        shows = [self.priced('Film %s' % number) for number in range(5)]
        two, five = multibill(shows[:2]), multibill(shows)
        for name in ('multibill-detail', 'multibill-email'):
            with self.subTest(page=name):
                few, many = [self.queries(reverse('finance:%s' % name, args=[made.pk])) for made in (two, five)]
                self.assertLessEqual(many, few)

    def test_a_request_and_an_encumbrance_read_their_lines_once(self):
        held = encumbrance('A big order', PAID_IN)
        pages = [reverse('finance:fr-detail', args=[self.request.pk]), reverse('finance:encumbrance-edit', args=[held.pk])]
        counts = []
        for more in (2, 3):
            for number in range(more):
                line = FRLineItem.objects.create(
                    funding_request=self.request, name='Line %s.%s' % (more, number),
                    amount_requested=Decimal('100.00'), amount_awarded=Decimal('100.00'))
                ParsedTransaction.objects.create(
                    parent_transaction=self.make_txn('LINE-%s-%s' % (more, number), '-5.00', date=PAID_IN),
                    amount=Decimal('-5.00'), effective_date=PAID_IN, status=TransactionStatus.SETTLED,
                    fr_line_target=line, fund_source=fund('legacy'), lnl_spend_category=category())
                ParsedTransaction.objects.create(
                    encumbrance=held, amount=Decimal('-30.00'), effective_date=PAID_IN, description='Part %s' % number,
                    fund_source=fund('legacy'), lnl_spend_category=category())
            for page in pages:
                self.queries(page)
            counts.append([self.queries(page) for page in pages])
        self.assertEqual(*counts)

    def test_a_split_reads_its_dropdowns_once(self):
        lines = []
        for op, parts in (('SPLIT-2', 2), ('SPLIT-5', 5)):
            line = self.make_txn(op, '-100.00', date=PAID_IN)
            for _ in range(parts):
                ParsedTransaction.objects.create(
                    parent_transaction=line, amount=line.net_amount / parts, effective_date=PAID_IN,
                    fund_source=fund('legacy'), lnl_spend_category=category())
            lines.append(line)
        few, many = [self.queries(reverse('finance:txn-detail', args=[line.pk])) for line in lines]
        self.assertLessEqual(many, few)


class WorkedOutAtOnceTests(SeasonFixture, CacheResetMixin, FinanceViewTestCase):
    def setUp(self):
        super().setUp()
        self.build()
        for number in range(2):
            self.season(number)
        # A bill of its own beats a multi-bill, whichever is later, and the later of two bills stands.
        both = self.priced('Both')
        bill(both, '10.00', billed_days_ago=30)
        bill(both, '12.00', billed_days_ago=25)
        multibill([both, self.priced('Other')], name='Overlap')

    def test_the_bill_that_stands_is_the_same_one(self):
        events = list(BaseEvent.objects.all())
        found = latest_bills([event.pk for event in events])
        for event in events:
            stands = latest_bill(event)
            row = found.get(event.pk)
            self.assertEqual(row and (row.model, row.pk, row.amount, row.date_paid),
                             stands and (type(stands), stands.pk, stands.amount, stands.date_paid), event)

    def test_the_totals_are_the_rows_added_up(self):
        rows = event_pnl_rows(2026, include_unlinked=True)
        owed = [row for row in rows if row['owed'] > 0]
        self.assertTrue(owed)
        self.assertEqual(billing_totals(2026), {
            'billed': sum(row['billed'] for row in rows if row['billed'] is not None),
            'owed': sum(row['owed'] for row in owed), 'unpaid': len(owed),
            'oldest': max(row['days_owed'] for row in owed)})

    def test_one_flag_gives_the_rows_with_it(self):
        rows = event_pnl_rows(2026, include_unlinked=True)
        for flag in ('loss', 'billed_not_received'):
            wanted = [(row['event'].pk, row['margin'], row['owed']) for row in rows if flag in row['flag_keys']]
            self.assertTrue(wanted, flag)
            self.assertEqual([(row['event'].pk, row['margin'], row['owed'])
                              for row in event_pnl_rows(2026, include_unlinked=True, flag=flag)], wanted)
