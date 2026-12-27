"""
Profit and loss and the Balance sheet: that work counts in the year it belongs to, that the two agree, that a figure not
known is never a zero, and that both say everywhere they go that gear isn't depreciated.
"""
import datetime
import itertools
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from finance.models import FundTransfer, KeptReport
from finance.reports import NO_DEPRECIATION, UNKNOWN, as_csv, balance_sheet, profit_and_loss
from finance.tests.test_balances import PROJECTION, LedgerFixture, account, checkpoint, filed, line
from finance.tests.test_reports import bill, cells, client, cost, income, section, show, when
from finance.tests.test_revenue_sources import CacheResetMixin
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund, revenue_source

TODAY = datetime.date(2026, 10, 1)


def money(amount):
    return Decimal(amount).quantize(Decimal('0.01'))


def figures(table, key):
    """ ``{the row's words: its figure in one column}``, with the total line. """
    return {row.cells['line']: row.cells[key] for row in [*table.rows, table.total]}


class StatementCase(CacheResetMixin, TestCase):

    def assertAgree(self, year, profit, today=TODAY):
        """ The year's profit is ``profit`` on both statements, and neither warns that they differ. """
        made, sheet = profit_and_loss(year, today), balance_sheet(year, today)
        self.assertEqual(section(made, 'Profit or loss').total.cells['current'], money(profit))
        self.assertEqual(section(sheet, 'What is left').total.cells['change'], money(profit))
        for report in (made, sheet):
            self.assertFalse([words for words in report.warnings if "don't agree" in words])
            self.assertTrue([words for words in report.notes if 'the Balance sheet agree' in words])
        return made, sheet


class AYearTests(LedgerFixture, StatementCase):
    """ See LedgerFixture. The Projection account has a balance and no lines. """

    def setUp(self):
        super().setUp()
        self.build_year()
        checkpoint('315-AG', datetime.date(2026, 6, 30), '400.00')

    def test_every_line_of_a_year(self):
        made, sheet = self.assertAgree(2026, -200)
        self.assertEqual(figures(section(made, 'Income'), 'current'), {
            'Donations': money(1000), revenue_source('sga_baseline').name: money(5000),
            revenue_source('sga_fr_reimbursement').name: money(500),
            'Plus the change in what SGA owes on funding requests': money(300), 'Total income': money(6800)})
        self.assertEqual(section(made, 'Costs').total.cells['current'], money(-6800))
        self.assertEqual(figures(section(made, 'Profit or loss'), 'current'), {
            'Income': money(6800), 'Costs': money(-6800), 'Workday lines not settled yet': money(-200),
            'Profit or loss': money(-200)})
        self.assertEqual(figures(section(sheet, 'What LNL has'), 'closing'), {
            '226-AG cash': money(9500), '315-AG cash': money(400), 'Clients owe on bills': money(0),
            'SGA owes on funding requests': money(300), 'Total LNL has': money(10200)})
        self.assertEqual(section(sheet, 'What is left').total.cells['opening'], money(10400))
        # The budget is overspent, so none of it goes back.
        self.assertEqual(section(sheet, 'What LNL owes').total.cells['closing'], money(0))
        self.assertTrue(any('1 Workday line from these dates is not settled yet' in words for words in made.warnings))

    def test_a_year_beside_the_same_dates_of_the_last_and_all_of_it(self):
        cost('50.00', datetime.date(2026, 8, 3))
        made, _ = self.assertAgree(2027, -50)
        self.assertEqual([column.key for column in made.columns], ['line', 'current', 'earlier', 'change', 'full'])
        total = section(made, 'Profit or loss').total.cells
        # By October 1 of FY26: 6,000 in, then 6,000 and 800 out, the 800 owed back by SGA.
        self.assertEqual((total['earlier'], total['change'], total['full']), (money(0), money(-50), money(-200)))

    def test_a_write_off_is_a_loss(self):
        FundTransfer.objects.create(date=datetime.date(2026, 6, 30), account=account('226-AG'),
                                    from_fund=fund('legacy'), to_fund=fund('sga_fr'), amount=money(300),
                                    kind=FundTransfer.YEAR_END)
        self.assertAgree(2026, -500)

    def test_a_line_on_no_account_is_a_difference_and_a_warning(self):
        filed(line(datetime.date(2026, 4, 1), '-75.00', org=''), 'legacy', lnl_spend_category=category('consumables'))
        for report in (profit_and_loss(2026, TODAY), balance_sheet(2026, TODAY)):
            self.assertTrue(any("don't agree: the profit is ($275.00), and what is left changed by ($200.00)" in words
                                for words in report.warnings))
            self.assertTrue(any('1 imported line carries no account code' in words for words in report.warnings))

    def test_workdays_balance_disagreeing_is_on_both(self):
        checkpoint('226-AG', datetime.date(2026, 3, 31), '1.00')
        for report in (profit_and_loss(2026, TODAY), balance_sheet(2026, TODAY)):
            self.assertTrue(any('but the ledger makes it' in words for words in report.warnings))


class WhichYearTests(StatementCase):
    """ The books start in FY26 with $10,000, and each test adds something that crosses into FY27. """

    def setUp(self):
        super().setUp()
        cost('100.00', datetime.date(2025, 7, 5))
        checkpoint('226-AG', datetime.date(2025, 6, 30), '10000.00')
        checkpoint('315-AG', datetime.date(2025, 6, 30), '0.00')

    def test_a_bill_counts_in_the_year_of_the_bill(self):
        event = show('Spring Gala', when(2026, 5, 9), client('Alumni Office'))
        made = bill(event, '700.00', datetime.date(2026, 5, 20))
        self.assertAgree(2026, 600)
        income(event, '700.00', datetime.date(2026, 9, 2))
        made.date_paid = datetime.date(2026, 9, 2)
        made.save()
        _, sheet = self.assertAgree(2026, 600)
        self.assertEqual(cells(section(sheet, 'What LNL has'), 'Clients owe on bills')['closing'], money(700))
        later, sheet = self.assertAgree(2027, 0)
        self.assertEqual(cells(section(later, 'Income'), 'Plus the change in what clients owe on bills')['current'], money(-700))
        self.assertEqual(cells(section(sheet, 'What LNL has'), 'Clients owe on bills')['closing'], money(0))

    def test_budget_money_counts_as_it_is_spent_and_the_rest_goes_back(self):
        filed(line(datetime.date(2025, 8, 1), '5000.00'), 'sga_budget', non_event_revenue_type=revenue_source('sga_baseline'))
        cost('3000.00', datetime.date(2025, 9, 1), 'sga_budget')
        made, sheet = self.assertAgree(2026, -100)
        self.assertEqual(cells(section(made, 'Income'), 'Less the change in SGA budget not spent')['current'], money(-2000))
        self.assertEqual(section(sheet, 'What LNL owes').total.cells['closing'], money(-2000))
        self.assertEqual(section(sheet, 'What is left').total.cells['closing'], money(9900))

    def test_a_request_paid_from_one_account_and_back_into_the_other_is_owed_nothing(self):
        cost('800.00', datetime.date(2025, 9, 1), 'sga_fr')
        filed(line(datetime.date(2025, 10, 1), '800.00', org=PROJECTION), 'sga_fr',
              non_event_revenue_type=revenue_source('sga_fr_reimbursement'))
        _, sheet = self.assertAgree(2026, -100)
        self.assertEqual(cells(section(sheet, 'What LNL has'), 'SGA owes on funding requests')['closing'], money(0))
        self.assertEqual([row.cells['line'] for row in section(sheet, 'What LNL owes').rows], ['SGA budget not spent, which goes back'])

    def test_sga_paying_back_too_much_is_owed_to_it(self):
        cost('800.00', datetime.date(2025, 9, 1), 'sga_fr')
        filed(line(datetime.date(2025, 10, 1), '850.00'), 'sga_fr', non_event_revenue_type=revenue_source('sga_fr_reimbursement'))
        made, sheet = self.assertAgree(2026, -100)
        # 50 came in beyond the 800 spent, and isn't income.
        self.assertEqual(cells(section(made, 'Income'), 'Plus the change in what SGA owes on funding requests')['current'], money(-50))
        self.assertEqual(cells(section(sheet, 'What LNL owes'), 'Paid back by SGA beyond what was spent')['closing'], money(-50))


class NotKnownTests(StatementCase):

    def test_cash_with_no_workday_balance_leaves_every_total_not_known(self):
        cost('100.00', datetime.date(2025, 7, 5))
        checkpoint('315-AG', datetime.date(2025, 6, 30), '0.00')
        sheet = balance_sheet(2026, TODAY)
        for title in ('What LNL has', 'What is left'):
            self.assertEqual([section(sheet, title).total.cells[key] for key in ('closing', 'opening', 'change')], [UNKNOWN] * 3)
        self.assertEqual(cells(section(sheet, 'What LNL has'), '315-AG cash')['closing'], money(0))
        self.assertTrue(any('No Workday balance has been entered for 226-AG' in words for words in sheet.warnings))
        # The profit needs no cash, only the check does.
        made = profit_and_loss(2026, TODAY)
        self.assertEqual(section(made, 'Profit or loss').total.cells['current'], money(-100))
        self.assertTrue(any("can't be checked against the Balance sheet" in words for words in made.notes))

    def test_a_year_before_the_books_and_books_with_nothing_in_them(self):
        for make in (profit_and_loss, balance_sheet):
            self.assertEqual(make(2026, TODAY).sections, [])
        cost('100.00', datetime.date(2025, 7, 5))
        for make in (profit_and_loss, balance_sheet):
            report = make(2025, TODAY)
            self.assertEqual((report.sections, report.warnings),
                             ([], ['FY25 is before the books start, so there is nothing to report.']))


class StatementPageTests(FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.grant('view_subledger')
        cost('100.00', datetime.date(2025, 7, 5))

    def test_the_notice_is_on_the_page_in_the_download_and_in_a_kept_copy(self):
        for slug, make in (('profit-and-loss', profit_and_loss), ('balance-sheet', balance_sheet)):
            with self.subTest(slug):
                address = reverse('finance:report', args=[slug]) + '?fy=2026'
                self.assertContains(self.client.get(address), 'Without depreciation. Gear counts as a cost')
                self.assertTrue(as_csv(make(2026, TODAY)).startswith('\ufeff"%s"\r\n\r\n' % NO_DEPRECIATION))
                self.assertIn(NO_DEPRECIATION, self.client.get(address + '&format=csv').content.decode())
                self.client.post(reverse('finance:keep', args=[slug]) + '?fy=2026')
                copy = KeptReport.objects.get(slug=slug)
                self.assertEqual((copy.notice(), len(copy.tables())), (NO_DEPRECIATION, 3))
                self.assertContains(self.client.get(reverse('finance:kept', args=[copy.pk])), 'Without depreciation. Gear counts as a cost')

    def test_the_queries_hold_as_bills_go_unpaid(self):
        names = map('Client {}'.format, itertools.count())

        def add(n):
            for _ in range(n):
                bill(show('Show', when(2025, 9, 1), client(next(names))), '100.00', datetime.date(2025, 10, 1))
        for slug in ('profit-and-loss', 'balance-sheet'):
            self.assertQueriesHold(reverse('finance:report', args=[slug]) + '?fy=2026', add)
