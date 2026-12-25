"""
Figures and names that have to agree from one finance page to the next: who a
multi-bill is owed by, what SGA took back, the balances of a year that has not
started, and which clients keep the fund they last sent. Every name and amount
here is invented.
"""
import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from events.models import ClientCategory
from finance import balances
from finance.calculators import cash_flow_by_month, revenue_by_source
from finance.models import (FundingKind, FundingRequest, MultiBilling, ParsedTransaction, changes_client_type,
                            current_fiscal_year, deposit_source, fiscal_year_bounds)
from finance.reports import Period, fund_balances, income_and_spending, owed_to_lnl
from finance.tests import test_reports as fixtures
from finance.tests.test_balances import checkpoint, filed, line
from finance.tests.test_revenue_sources import CacheResetMixin
from finance.tests.test_views import FinanceViewTestCase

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
