"""
Figures and names that have to agree from one finance page to the next: who a
multi-bill is owed by, what SGA took back, the balances of a year that has not
started, and which clients keep the fund they last sent. Every name and amount
here is invented.
"""
import datetime
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from events.models import BaseEvent, ClientCategory
from events.states import State
from finance import balances
from finance.calculators import cash_flow_by_month, event_pnl_rows, revenue_by_source
from finance.kept import tables
from finance.models import (FundingKind, FundingRequest, FundTransfer, MultiBilling, ParsedTransaction, changes_client_type,
                            current_fiscal_year, deposit_source, fiscal_year_bounds)
from finance.reports import (Period, as_csv, balance_sheet, event_report, fund_balances, income_and_spending, owed_to_lnl,
                             profit_and_loss)
from finance.tests import test_reports as fixtures
from finance.tests.test_balances import account, checkpoint, filed, line, row_for
from finance.tests.test_revenue_sources import CacheResetMixin
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund, revenue_source

TODAY = datetime.date(2026, 10, 1)


class WhoOwesAMultiBillTests(CacheResetMixin, TestCase):
    """ Two shows of different clients on one bill, sent to a third. """

    def setUp(self):
        super().setUp()
        fixtures.cost('1.00', datetime.date(2025, 7, 2))
        shows = [fixtures.show('Film One', fixtures.when(2026, 9, 10), fixtures.client('Chess Club', student=True)),
                 fixtures.show('Film Two', fixtures.when(2026, 9, 12), fixtures.client('Juggling Club', student=True))]
        self.bill = MultiBilling.objects.create(name='Fall films', amount=Decimal('300.00'), date_billed=TODAY,
                                                org=fixtures.client('Film Board'))
        self.bill.events.set(shows)

    def owed_by(self):
        return [row.cells['who'] for row in fixtures.section(owed_to_lnl(today=TODAY), 'Clients: event bills').rows]

    def test_the_client_the_bill_is_to_owes_it(self):
        self.assertEqual(self.owed_by(), ['Film Board', 'Film Board'])

    def test_balances_names_the_same_client(self):
        unpaid = balances.statement(2027, today=TODAY).account('226-AG').unpaid_bills
        self.assertEqual([bill.client for bill in unpaid], self.owed_by())

    def test_a_bill_to_nobody_is_owed_by_each_shows_own_client(self):
        MultiBilling.objects.update(org=None)
        self.assertEqual(sorted(self.owed_by()), ['Chess Club', 'Juggling Club'])


class TakenBackAndReturnedTests(CacheResetMixin, TestCase):
    """ SGA deposits $1,000, takes $300 back, then returns $40 of that. """

    def setUp(self):
        super().setUp()
        budget = FundingRequest.objects.create(name='FY27 budget', kind=FundingKind.BUDGET, fiscal_year=2027)
        day = datetime.date(2026, 8, 3)
        filed(line(day, '1000.00', 'Deposit'), 'sga_budget', funding_request=budget,
              non_event_revenue_type=deposit_source())
        taken = filed(line(day, '-300.00', 'Taken back'), 'sga_budget', funding_request=budget)
        filed(line(day, '40.00', 'Returned'), 'sga_budget', refund_of=taken)

    def test_every_page_gives_the_same_income(self):
        by_source, = revenue_by_source(2027)
        self.assertEqual((by_source['amount'], by_source['taken_back']), (Decimal('740.00'), Decimal('260.00')))
        self.assertEqual(sum(month['revenue'] for month in cash_flow_by_month(2027)), Decimal('740.00'))
        report = income_and_spending(Period.for_fiscal_year(2027, TODAY))
        self.assertEqual(report.sections[0].total.cells['current'], Decimal('740.00'))

    def test_what_comes_back_a_year_later_is_said_the_right_way_round(self):
        taken = ParsedTransaction.objects.get(amount=Decimal('-300.00'))
        filed(line(datetime.date(2027, 8, 3), '60.00', 'Returned late'), 'sga_budget', refund_of=taken)
        by_source, = revenue_by_source(2028)
        self.assertEqual((by_source['amount'], by_source['taken_back']), (Decimal('60.00'), Decimal('-60.00')))
        report = income_and_spending(Period.for_fiscal_year(2028, datetime.date(2027, 10, 1)))
        self.assertEqual(report.sections[0].total.cells['current'], Decimal('60.00'))
        self.assertIn('Money in includes $60.00 SGA returned of money it had taken back.', report.notes)


class YearEndTests(CacheResetMixin, TestCase):
    """ $500 on the day the books start, $25 spent on June 30 and $60 on July 1. """

    def test_a_year_is_over_the_day_after_its_last(self):
        checkpoint('226-AG', datetime.date(2026, 7, 1), '500.00')
        for amount, day in (('1.00', (2026, 7, 2)), ('25.00', (2027, 6, 30)), ('60.00', (2027, 7, 1))):
            fixtures.cost(amount, datetime.date(*day))
        june, july = datetime.date(2027, 6, 30), datetime.date(2027, 7, 1)
        for year, today, over, last, opening, closing in (
                (2027, june, False, june, None, '474.00'), (2027, july, True, june, None, '474.00'),
                (2028, july, False, july, '474.00', '414.00')):
            shown = balances.statement(year, today=today)
            account = shown.account('226-AG')
            self.assertEqual((shown.year_over, shown.last, account.closing_cash), (over, last, Decimal(closing)))
            if opening is not None:
                self.assertEqual((account.opening_cash, account.own_row.opening), (Decimal(opening),) * 2)


class OwedAtYearEndTests(CacheResetMixin, TestCase):
    """ A payment in July leaves the bill owed on June 30, whether it is one event's bill or a multi-bill. """

    def test_only_what_had_arrived_by_then_is_taken_off(self):
        fixtures.cost('1.00', datetime.date(2026, 7, 2))
        june, july = datetime.date(2027, 6, 20), datetime.date(2027, 7, 5)
        club = fixtures.client('Chess Club', student=True)
        own, shared = (fixtures.show(name, fixtures.when(2027, 5, day), club) for name, day in (('Own', 1), ('Shared', 2)))
        fixtures.bill(own, '100.00', datetime.date(2027, 6, 1))
        fixtures.income(own, '40.00', june)
        fixtures.income(own, '60.00', july)
        multibill = MultiBilling.objects.create(name='Films', amount=Decimal('300.00'), org=club,
                                                date_billed=datetime.date(2027, 6, 2))
        multibill.events.add(shared)
        filed(line(june, '120.00', 'Films'), 'legacy', linked_multibill=multibill)
        filed(line(july, '180.00', 'Films'), 'legacy', linked_multibill=multibill)

        def owed(year):
            account = balances.statement(year, today=datetime.date(2027, 9, 1)).account('226-AG')
            return [(bill.event.event_name, bill.owed) for bill in account.unpaid_bills]
        self.assertEqual(owed(2027), [('Own', Decimal('60.00')), ('Shared', Decimal('180.00'))])
        self.assertEqual(owed(2028), [])


class AYearNotStartedTests(CacheResetMixin, TestCase):
    """ The year picker offers next year. Its balances are today's, and its dates run forwards. """

    def test_the_last_day_is_never_before_the_first(self):
        fixtures.cost('25.00', datetime.date(2026, 8, 1))
        checkpoint('226-AG', datetime.date(2026, 7, 1), '500.00')
        year = balances.statement(2028, today=TODAY)
        self.assertEqual((year.first, year.last), (datetime.date(2027, 7, 1), datetime.date(2027, 7, 1)))
        account = year.account('226-AG')
        self.assertEqual((account.opening_cash, account.closing_cash, account.spent),
                         (Decimal('475.00'), Decimal('475.00'), Decimal('0.00')))
        self.assertEqual(fund_balances(2028, today=TODAY).dates, 'Jul 1, 2027 – Jul 1, 2027')


class NextYearsPageTests(FinanceViewTestCase):

    def test_it_opens(self):
        self.grant('view_subledger')
        line(timezone.localdate(), '-5.00', 'Spending')
        year = current_fiscal_year() + 1
        shown = self.client.get(reverse('finance:balances'), {'fy': year}).context['year']
        self.assertEqual((shown.first, shown.last), (fiscal_year_bounds(year)[0],) * 2)


class FundOnFileTests(CacheResetMixin, TestCase):
    """ A fund of the other kind is kept off a client only when the fund is what says which kind it is. """

    def test_only_a_client_whose_category_does_not_say(self):
        org = fixtures.client('Chess Club', student=True)
        self.assertTrue(changes_client_type(org, 110))
        org.category = ClientCategory.objects.create(name='Says nothing', counts_as='')
        self.assertTrue(changes_client_type(org, 110))
        org.category = ClientCategory.objects.create(name='Says so', counts_as=ClientCategory.CountsAs.STUDENT_ORG)
        self.assertFalse(changes_client_type(org, 110))


class TwoYearsByHandTests(CacheResetMixin, FinanceViewTestCase):
    """
    One of everything around a year's end, added up by hand. The account holds $5,000 on June 30, 2026. Then:

    =======  ========  ==============================================================
    Sep 21    -400.00  a hire for the Gala, from Legacy
    Sep 25   1,000.00  the Gala's bill, paid whole
    Oct 1      -90.00  split: $60 from Legacy, $30 from the SGA budget
    Oct 2      -40.00  settled and then undone, so in the queue
    Jun 1                $25 moved from Legacy to the SGA budget
    Jun 20     100.00  part of a $300.01 multi-bill for two films
    Jun 30      50.00  a donation on the year's last day
    Jul 1       70.00  a donation on the next year's first day
    Jul 3      100.00  a refund of the hire
    Jul 5      200.01  the rest of the multi-bill
    =======  ========  ==============================================================
    """
    TODAY = datetime.date(2027, 9, 1)

    def setUp(self):
        self.enterContext(mock.patch('django.utils.timezone.now', lambda: fixtures.when(2027, 9, 1)))
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger', 'bill_event', 'view_event_billing',
                   'view_events', 'close_event')
        checkpoint('226-AG', datetime.date(2026, 6, 30), '5000.00')
        gala = fixtures.show('Gala', fixtures.when(2026, 9, 20), fixtures.client('Admissions'))
        fixtures.bill(gala, '1000.00', datetime.date(2026, 9, 22))
        gala.billings.update(date_paid=datetime.date(2026, 9, 25))
        hire = fixtures.cost('400.00', datetime.date(2026, 9, 21), 'legacy', 'event_subrental', linked_event=gala)
        fixtures.income(gala, '1000.00', datetime.date(2026, 9, 25))
        split = line(datetime.date(2026, 10, 1), '-90.00', 'Tape')
        filed(split, 'legacy', '-60.00', lnl_spend_category=category('consumables'))
        filed(split, 'sga_budget', '-30.00', lnl_spend_category=category('consumables'))
        self.batteries = line(datetime.date(2026, 10, 2), '-40.00', 'Batteries')
        filed(self.batteries, 'legacy', lnl_spend_category=category('consumables'))
        self.undo(self.batteries)
        FundTransfer.objects.create(account=account('226-AG'), date=datetime.date(2027, 6, 1), amount=Decimal('25.00'),
                                    from_fund=fund('legacy'), to_fund=fund('sga_budget'), description='Tape')
        board = fixtures.client('Film Board')
        films = [fixtures.show(name, fixtures.when(2027, 5, day), board)
                 for name, day in (('Film One', 1), ('Film Two', 2))]
        self.shared = MultiBilling.objects.create(name='Films', amount=Decimal('300.01'), org=board,
                                                  date_billed=datetime.date(2027, 6, 2),
                                                  sent_on=datetime.date(2027, 6, 3),
                                                  date_paid=datetime.date(2027, 7, 5))
        self.shared.events.set(films)
        BaseEvent.objects.update(state=State.REVIEWED)
        filed(line(datetime.date(2027, 6, 20), '100.00', 'Films'), 'legacy', linked_multibill=self.shared)
        self.rest = line(datetime.date(2027, 7, 5), '200.01', 'Films')
        filed(self.rest, 'legacy', linked_multibill=self.shared)
        for day, amount in ((datetime.date(2027, 6, 30), '50.00'), (datetime.date(2027, 7, 1), '70.00')):
            filed(line(day, amount, 'Gift'), 'legacy', non_event_revenue_type=revenue_source('donations'))
        filed(line(datetime.date(2027, 7, 3), '100.00', 'Refund'), 'legacy', linked_event=gala, refund_of=hire,
              lnl_spend_category=category('event_subrental'))

    def undo(self, txn):
        """ Take a settled line back as the page does. """
        response = self.client.post(reverse('finance:unreconcile', args=(txn.pk,)))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(txn.slices.exists())

    def billing(self, stage, year=2027):
        """ ``({what is billed: (amount, received, still owed)}, {stage: how many})`` on the Billing page. """
        context = self.client.get(reverse('finance:billing'), {'stage': stage, 'fy': year}).context
        return ({item.name: (item.amount, item.received, item.owed) for item in context['rows']},
                {tab['stage']: tab['count'] for tab in context['tabs'] if tab['count']})

    def dashboard(self, year):
        return self.client.get(reverse('finance:dashboard'), {'fy': year, 'partition': 'all'}).context

    def test_the_dashboard_says_the_same(self):
        for year, came, went, net, billed, hired, waiting in (
                (2027, '1150.00', '490.00', '660.00', '1100.00', '400.00', (1, Decimal('40.00'))),
                (2028, '270.01', '-100.00', '370.01', '200.01', '-100.00', (0, Decimal('0.00')))):
            with self.subTest(year):
                shown = self.dashboard(year)
                self.assertEqual((shown['total_revenue'], shown['total_expense'], shown['net_position']),
                                 (Decimal(came), Decimal(went), Decimal(net)))
                self.assertEqual(sum(row['amount'] for row in shown['revenue_sources']), Decimal(came))
                # A category that got back more than it spent has no slice of the chart.
                self.assertEqual(shown['category_total'], max(Decimal(went), 0))
                chart = shown['chart_data']['cash_flow']
                self.assertAlmostEqual(sum(chart['revenue']) - sum(chart['expense']), float(net))
                self.assertEqual((shown['billing_kept']['gross'], shown['billing_kept']['passthrough']),
                                 (Decimal(billed), Decimal(hired)))
                self.assertEqual((shown['unreconciled_count'], shown['unreconciled_total']), waiting)
                self.assertEqual((shown['owed_by_clients'], shown['event_losses']), (0, []))
                self.assertEqual(shown['funds_now'].account('226-AG').closing_cash, Decimal('5990.01'))

    def test_undoing_a_payment_puts_the_bill_back_on_every_page(self):
        """ $300.01 less the $200.01 leaves $100.00 received, so the bill stops being paid. """
        paid = {'Gala': (Decimal('1000.00'), Decimal('1000.00'), 0),
                'Films': (Decimal('300.01'), Decimal('300.01'), 0)}
        self.assertEqual(self.billing('paid'), (paid, {'paid': 2}))
        self.undo(self.rest)
        self.shared.refresh_from_db()
        self.assertIsNone(self.shared.date_paid)
        counts = {'paid': 1, 'waiting-on-client': 1}
        self.assertEqual(self.billing('paid'), ({'Gala': paid['Gala']}, counts))
        self.assertEqual(self.billing('waiting-on-client'), (
            {'Films': (Decimal('300.01'), Decimal('100.00'), Decimal('200.01'))}, counts))
        page = self.client.get(reverse('finance:multibill-detail', args=(self.shared.pk,))).context
        self.assertEqual((page['received'], page['saved_total']), (Decimal('100.00'), Decimal('300.01')))
        shown = self.dashboard(2028)
        self.assertEqual((shown['owed_by_clients'], shown['total_revenue']), (Decimal('200.01'), Decimal('70.00')))
        self.assertEqual((shown['unreconciled_count'], shown['unreconciled_total']), (1, Decimal('200.01')))
        # The money is still in the bank, only in no fund.
        self.assertEqual(shown['funds_now'].account('226-AG').closing_cash, Decimal('5990.01'))
        self.assertEqual(shown['funds_now'].account('226-AG').unfiled_closing, Decimal('160.01'))

    def test_the_funds_add_up_to_the_cash(self):
        """ The hire waits for the Gala's payment, so Legacy pays it as a transfer, with the $25. """
        for year, legacy, cash, owed in (
                (2027, ('5000.00', '1150.00', '60.00', '-425.00', '5665.00'), '5620.00', '200.01'),
                (2028, ('5665.00', '270.01', '-100.00', '0.00', '6035.01'), '5990.01', '0.00')):
            with self.subTest(year):
                statement = balances.statement(year, today=self.TODAY)
                row = row_for(statement, '226-AG', 'legacy')
                self.assertEqual((row.opening, row.received, row.spent, row.transferred, row.closing),
                                 tuple(map(Decimal, legacy)))
                self.assertEqual(row_for(statement, '226-AG', 'sga_budget').closing, Decimal('-5.00'))
                held = statement.account('226-AG')
                self.assertEqual((held.closing_cash, held.unfiled_closing, held.out_of_balance),
                                 (Decimal(cash), Decimal('-40.00'), Decimal('0.00')))
                self.assertEqual(sum(bill.owed for bill in held.unpaid_bills), Decimal(owed))

    def test_income_and_spending_agrees_on_the_page_in_the_file_and_in_a_kept_copy(self):
        for year, came, went, net in ((2027, '1,150.00', '(490.00)', '660.00'), (2028, '270.01', '100.00', '370.01')):
            with self.subTest(year):
                report = income_and_spending(Period.for_fiscal_year(year, self.TODAY))
                kept = tables(as_csv(report))
                self.assertEqual([table.rows[-1][1][0] for table in kept], [came, went, net])
                self.assertEqual([part.total.cells['current'] for part in report.sections],
                                 [Decimal(words.strip('()').replace(',', '')) * (-1 if '(' in words else 1)
                                  for words in (came, went, net)])

    def test_the_statements_count_the_multi_bill_in_the_year_of_the_bill(self):
        checkpoint('315-AG', datetime.date(2026, 6, 30), '0.00')
        for year, income, costs, profit, left in ((2027, '1350.01', '-490.00', '820.01', '5820.01'),
                                                  (2028, '70.00', '100.00', '170.00', '5990.01')):
            with self.subTest(year):
                made = profit_and_loss(year, self.TODAY)
                self.assertEqual([part.total.cells['current'] for part in made.sections],
                                 [Decimal(income), Decimal(costs), Decimal(profit)])
                last = balance_sheet(year, self.TODAY).sections[-1].total.cells
                self.assertEqual((last['closing'], last['change']), (Decimal(left), Decimal(profit)))

    def test_an_event_has_all_its_money_whichever_year_it_moved_in(self):
        rows = {row['event'].event_name: row for row in event_pnl_rows(2027, include_unlinked=True)}
        gala = rows.pop('Gala')
        self.assertEqual((gala['received'], gala['costs'], gala['margin']), (Decimal('1000'), Decimal('300'), Decimal('700')))
        for key in ('billed', 'received'):
            self.assertEqual(sum(row[key] for row in rows.values()), Decimal('300.01'))
        self.assertEqual(sum(row['owed'] for row in rows.values()), 0)
        report = event_report(Period.for_fiscal_year(2027, self.TODAY), today=self.TODAY)
        self.assertEqual(sum(part.total.cells['received'] for part in report.sections), Decimal('1300.01'))
        self.assertEqual(owed_to_lnl(today=self.TODAY).sections[1].rows, [])
