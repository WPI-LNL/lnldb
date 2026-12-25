"""
Figures that have to add up, and which day finance calls today.

* The dashboard's Revenue and Expenses tiles and its cash flow chart agree
  with the Income and Spending report when SGA took money back.
* A payment shared across a multi-bill's events, and a new figure spread
  across a PO line's encumbrance lines, add up to the cent and give a zero
  weight nothing.
* Today is the site's day (``timezone.localdate``), not the machine's.
"""
import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone

from finance.calculators import cash_flow_by_month, days_owed, split_by_price
from finance.models import ZERO
from finance.purchase_orders import _spread
from finance.reports import Period, income_and_spending
from finance.tests.test_billing_page import TODAY, bill, show
from finance.tests.test_revenue_sources import (CacheResetMixin, make_request, reimburse, spend,
                                                take_back)
from finance.tests.test_views import FinanceViewTestCase
from events.tests.generators import OrgFactory

#: A day well after the machine's, at noon so it is that day in any zone.
LATER = timezone.now().replace(hour=17, minute=0) + datetime.timedelta(days=400)


class TakenBackBySGATests(CacheResetMixin, FinanceViewTestCase):
    """ $100 spent on a request, paid back twice by mistake, and SGA takes $100 back. """

    def setUp(self):
        super().setUp()
        request = make_request()
        spend(request, '100.00', datetime.date(2025, 9, 1))
        reimburse(request, '100.00', date=datetime.date(2025, 12, 1))
        reimburse(request, '100.00', date=datetime.date(2025, 12, 2))
        take_back(request, '100.00', date=datetime.date(2026, 3, 1))

    def test_the_tiles_are_the_reports_money_in_and_out(self):
        self.grant('view_subledger')
        context = self.client.get(reverse('finance:dashboard'), {'fy': 2026}).context
        self.assertEqual((context['total_revenue'], context['total_expense']),
                         (Decimal('100.00'), Decimal('100.00')))
        self.assertEqual(context['net_position'], ZERO)
        report = income_and_spending(Period.for_fiscal_year(2026, datetime.date(2026, 10, 1)))
        totals = [abs(section.total.cells['current']) for section in report.sections[:2]]
        self.assertEqual(totals, [context['total_revenue'], context['total_expense']])

    def test_the_chart_takes_it_off_both_in_the_month_it_left(self):
        rows = {row['label']: row for row in cash_flow_by_month(fiscal_year=2026)}
        self.assertEqual((rows['Mar 26']['revenue'], rows['Mar 26']['expense']),
                         (Decimal('-100.00'), ZERO))
        self.assertEqual(sum(row['revenue'] for row in rows.values()), Decimal('100.00'))
        self.assertEqual(sum(row['expense'] for row in rows.values()), Decimal('100.00'))


def a_bill(*pks):
    """ Something with a multi-bill's events, for :func:`split_by_price` handed their prices. """
    events = [SimpleNamespace(pk=pk) for pk in pks]
    return SimpleNamespace(events=SimpleNamespace(all=lambda: events))


class SplitByPriceTests(SimpleTestCase):

    def test_a_free_event_last_on_the_bill_gets_nothing(self):
        prices = {1: Decimal('100.00'), 2: Decimal('100.00'), 3: ZERO}
        self.assertEqual(split_by_price(a_bill(1, 2, 3), Decimal('100.01'), prices),
                         {1: Decimal('50.01'), 2: Decimal('50.00'), 3: ZERO})
        prices[4] = ZERO
        prices[3] = Decimal('100.00')
        shares = split_by_price(a_bill(1, 2, 3, 4), Decimal('250.00'), prices)
        self.assertEqual(shares[4], ZERO)
        self.assertEqual(sum(shares.values()), Decimal('250.00'))

    def test_money_going_back_is_shared_the_same_way(self):
        prices = {1: Decimal('100.00'), 2: Decimal('100.00'), 3: ZERO}
        self.assertEqual(split_by_price(a_bill(1, 2, 3), Decimal('-100.01'), prices),
                         {1: Decimal('-50.01'), 2: Decimal('-50.00'), 3: ZERO})

    def test_no_prices_is_an_even_split(self):
        prices = {1: ZERO, 2: ZERO, 3: ZERO}
        self.assertEqual(split_by_price(a_bill(1, 2, 3), Decimal('100.00'), prices),
                         {1: Decimal('33.34'), 2: Decimal('33.33'), 3: Decimal('33.33')})


class SpreadTests(SimpleTestCase):

    def spread(self, total, *held):
        entries = [SimpleNamespace(amount=-Decimal(amount)) for amount in held]
        return [step.new for step in _spread(entries, Decimal(total))]

    def test_it_never_encumbers_more_than_the_figure(self):
        shares = self.spread('0.02', '10.00', '10.00', '10.00', '10.00')
        self.assertEqual(sum(shares), Decimal('0.02'))
        self.assertTrue(all(share >= 0 for share in shares))

    def test_it_stays_in_proportion(self):
        self.assertEqual(self.spread('300.00', '400.00', '200.00'), [Decimal('200.00'), Decimal('100.00')])
        self.assertEqual(self.spread('0.00', '400.00', '200.00'), [ZERO, ZERO])

    def test_lines_holding_nothing_give_it_to_the_last(self):
        self.assertEqual(self.spread('30.00', '0.00', '0.00'), [ZERO, Decimal('30.00')])


@mock.patch('django.utils.timezone.now', return_value=LATER)
class SiteTodayTests(FinanceViewTestCase):
    """ The site's clock reads 400 days on from the machine's. """

    def test_days_owed_counts_to_the_sites_today(self, now):
        owed_since = SimpleNamespace(date_billed=timezone.localdate() - datetime.timedelta(days=14))
        self.assertEqual(days_owed(owed_since, Decimal('5.00')), 14)

    def test_the_rolling_cash_flow_ends_this_month(self, now):
        self.assertEqual(cash_flow_by_month(months=3)[-1]['label'], timezone.localdate().strftime('%b %y'))

    def test_an_isd_dated_before_the_sites_today_is_not_after_today(self, now):
        self.grant('bill_event', 'view_events', 'view_subledger')
        gala = show('Gala', OrgFactory.create(name='Admissions'))
        made = bill(gala, '250.00', emailed_days_ago=4)
        entered_on = TODAY + datetime.timedelta(days=30)
        self.client.post(reverse('finance:bill-isd', args=[gala.pk, made.pk]), {
            'worktag': '1234-CC', 'fund': '110', 'confirmed': 'on', 'amount': '250.00', 'isd_number': '25000001-ISD',
            'entered_on': entered_on.isoformat()})
        made.refresh_from_db()
        self.assertEqual(made.isd_entered_on, entered_on)
