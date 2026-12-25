"""
The ways through two fixed rules that had none (finance.corrections).

* A Workday line imported by mistake is removed from its page, with its
  entries withdrawn as *Remove entry* would, and recorded with a reason.
* A funding request, or a budget line, with money on it is moved to the other
  side with every entry that took its side from it, in one step.

Before these, both needed a shell on the server or an evening of moving
entries by hand. Both ask why, and both go on the Overrides report.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

from finance.checks import stored_overrides
from finance.models import (FiscalYearClose, FRLineItem, FundingRequest, ParsedTransaction, RuleOverride,
                            TransactionStatus, WorkdayTransaction)
from finance.tests.test_balances import PROJECTION
from finance.tests.test_bill_payments import filed
from finance.tests.test_billing_page import bill, days_ago, show
from finance.tests.test_budgets import day, year, yy, make_budget, workday
from finance.tests.test_revenue_sources import CacheResetMixin
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, encumbrance, fund


def spend(txn, amount=None, **values):
    values.setdefault('fund_source', fund('legacy'))
    values.setdefault('lnl_spend_category', category('consumables'))
    return ParsedTransaction.objects.create(parent_transaction=txn, amount=Decimal(amount or txn.net_amount),
                                            effective_date=txn.accounting_date, **values)


class RemoveALineTests(CacheResetMixin, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger', 'import_workdaytransaction',
                   'bill_event', 'view_events')
        self.txn = workday('Imported twice', '-42.00')
        self.url = reverse('finance:txn-remove', args=[self.txn.pk])

    def remove(self, reason='The October export was imported twice'):
        return self.client.post(self.url, {'reason': reason}, follow=True)

    def test_the_line_page_offers_it(self):
        page = self.client.get(reverse('finance:txn-detail', args=[self.txn.pk]))
        self.assertContains(page, 'id="fin-remove-line"')
        self.revoke('import_workdaytransaction')
        page = self.client.get(reverse('finance:txn-detail', args=[self.txn.pk]))
        self.assertNotContains(page, 'id="fin-remove-line"')

    def test_the_way_back_says_where_it_goes(self):
        page = self.client.get(self.url)
        self.assertContains(page, '&larr; Workday line')
        self.assertNotContains(page, '&larr; Back')

    def test_removed_with_its_entries_and_recorded(self):
        spend(self.txn)
        response = self.remove()
        self.assertContains(response, 'Removed the Workday line')
        self.assertFalse(WorkdayTransaction.objects.filter(pk=self.txn.pk).exists())
        self.assertFalse(ParsedTransaction.objects.exists())
        record = RuleOverride.objects.get()
        self.assertEqual((record.rule, record.reason, record.created_by),
                         ('line-removed', 'The October export was imported twice', self.user))
        self.assertIn('$42.00', record.message)
        report = self.client.get(reverse('finance:report', args=['overrides']))
        self.assertContains(report, 'Workday lines removed')
        self.assertContains(report, 'The October export was imported twice')

    def test_it_needs_a_reason(self):
        response = self.client.post(self.url, {'reason': '  '})
        self.assertContains(response, 'Say why.')
        self.assertTrue(WorkdayTransaction.objects.filter(pk=self.txn.pk).exists())

    def test_it_needs_the_import_permission(self):
        self.revoke('import_workdaytransaction')
        response = self.remove()
        self.assertContains(response, 'needs permission to import Workday exports')
        self.assertTrue(WorkdayTransaction.objects.filter(pk=self.txn.pk).exists())

    def test_a_settled_line_needs_the_settle_permission(self):
        spend(self.txn, status=TransactionStatus.SETTLED)
        self.revoke('settle_subledger')
        self.remove()
        self.assertTrue(WorkdayTransaction.objects.filter(pk=self.txn.pk).exists())

    def test_a_refund_elsewhere_blocks_it(self):
        purchase = spend(self.txn)
        credit = workday('Credit', '10.00')
        spend(credit, '10.00', refund_of=purchase, lnl_spend_category=None)
        response = self.remove()
        self.assertContains(response, 'gives money back to a purchase on this line')
        self.assertTrue(WorkdayTransaction.objects.filter(pk=self.txn.pk).exists())

    def test_a_refund_on_the_same_line_goes_too(self):
        purchase = spend(self.txn, '-52.00')
        spend(self.txn, '10.00', refund_of=purchase, lnl_spend_category=None)
        self.remove()
        self.assertFalse(WorkdayTransaction.objects.filter(pk=self.txn.pk).exists())

    def test_an_entry_from_an_encumbrance_goes_back_on_it(self):
        header = encumbrance('Gaff order', day())
        line = ParsedTransaction.objects.create(
            encumbrance=header, amount=Decimal('-42.00'), status=TransactionStatus.PENDING,
            effective_date=day(), fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        self.client.post(reverse('finance:match-encumbrance', args=[self.txn.pk]), {'encumbrance': str(line.pk)})
        line.refresh_from_db()
        self.assertEqual(line.parent_transaction, self.txn)
        response = self.remove()
        self.assertContains(response, 'is encumbered again on “Gaff order”')
        line.refresh_from_db()
        self.assertIsNone(line.parent_transaction)
        self.assertEqual(line.status, TransactionStatus.PENDING)

    def test_a_bill_paid_from_it_is_unpaid_again(self):
        gala = show('Spring Gala', start=days_ago(40))
        made = bill(gala, '500.00', billed_days_ago=30, paid_days_ago=2)
        payment = filed(gala, '500.00', days_ago(2))
        response = self.client.post(reverse('finance:txn-remove', args=[payment.parent_transaction_id]),
                                    {'reason': 'Wrong file'}, follow=True)
        made.refresh_from_db()
        self.assertIsNone(made.date_paid)
        self.assertContains(response, 'is unpaid again')

    def test_importing_it_again_brings_it_back(self):
        fingerprint = self.txn.row_fingerprint
        self.remove()
        again = WorkdayTransaction.objects.create(
            operational_transaction=self.txn.operational_transaction, accounting_date=self.txn.accounting_date,
            net_amount=self.txn.net_amount, supplier=self.txn.supplier, memo=self.txn.memo,
            worktags_json=self.txn.worktags_json)
        self.assertEqual((again.row_fingerprint, again.fingerprint_ordinal), (fingerprint, 1))


class MoveToTheOtherSideTests(CacheResetMixin, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger', 'view_fundingrequest',
                   'manage_fundingrequest')
        self.request = FundingRequest.objects.create(name='Film fest', reference='F.%s.4' % yy(), fiscal_year=year())
        self.line = FRLineItem.objects.create(funding_request=self.request, name='License',
                                              amount_awarded=Decimal('500.00'))
        self.bought = spend(workday('License', '-200.00'), fund_source=fund('sga_fr'), fr_line_target=self.line,
                            status=TransactionStatus.SETTLED)
        self.paid_back = ParsedTransaction.objects.create(
            parent_transaction=workday('SGA reimbursement', '200.00', journal=True), amount=Decimal('200.00'),
            effective_date=day(), fund_source=fund('sga_fr'), funding_request=self.request)
        self.url = reverse('finance:fr-move-side', args=[self.request.pk])

    def move(self, url=None, reason='SGA heard it as a Projection request'):
        return self.client.post(url or self.url, {'reason': reason}, follow=True)

    def test_the_way_back_names_the_request(self):
        page = self.client.get(self.url)
        self.assertContains(page, '&larr; Film fest')
        self.assertNotContains(page, '&larr; Back')

    def test_the_refusal_says_where_to_go(self):
        self.request.is_projection = True
        with self.assertRaises(ValidationError) as caught:
            self.request.full_clean()
        self.assertIn('use “Move to Projection” on the request', str(caught.exception))

    def test_the_page_offers_it_once_money_is_on_it(self):
        page = self.client.get(self.request.get_absolute_url())
        self.assertContains(page, 'Move to Projection')

    def test_the_request_and_every_entry_move_together(self):
        response = self.move()
        self.assertContains(response, 'to Projection, with 2 entries.')
        self.request.refresh_from_db()
        self.assertTrue(self.request.is_projection)
        for item in (self.bought, self.paid_back):
            item.refresh_from_db()
            self.assertTrue(item.is_projection)
        record = stored_overrides(self.request).get()
        self.assertEqual((record.rule, record.reason), ('side-moved', 'SGA heard it as a Projection request'))
        self.assertIn('Moved from Event Production to Projection with 2 entries', record.message)
        self.assertContains(self.client.get(self.request.get_absolute_url()), 'SGA heard it as a Projection request')

    def test_it_needs_a_reason(self):
        response = self.move(reason='')
        self.assertContains(response, 'Say why.')
        self.request.refresh_from_db()
        self.assertFalse(self.request.is_projection)

    def test_settled_entries_need_the_settle_permission(self):
        self.revoke('settle_subledger')
        response = self.move()
        self.assertContains(response, "don&#x27;t have permission to change settled entries")
        self.request.refresh_from_db()
        self.assertFalse(self.request.is_projection)

    def test_money_from_the_projection_account_gets_the_reason_as_its_explanation(self):
        self.request.is_projection = True
        self.request.save()
        from_315 = spend(workday('Lamp', '-60.00', student_organization=PROJECTION), fund_source=fund('sga_fr'),
                         fr_line_target=self.line)
        page = self.client.get(self.url)
        self.assertContains(page, 'has to be explained')
        self.move(reason='SGA moved it to Event Production')
        from_315.refresh_from_db()
        self.assertFalse(from_315.is_projection)
        self.assertIn('SGA moved it to Event Production', from_315.audit_explanation)
        self.assertEqual([o.rule for o in stored_overrides(from_315)], ['partition-crossed'])
        # The entry's own page saves without asking for an explanation again.
        self.assertEqual(self.client.get(reverse('finance:entry-detail', args=[from_315.pk])).status_code, 200)

    def test_a_closed_year_is_warned_about(self):
        FiscalYearClose.objects.create(fiscal_year=self.bought.fiscal_year)
        self.assertContains(self.client.get(self.url), 'which is closed')
        response = self.move()
        self.assertContains(response, 'which is closed')

    def test_a_budget_line_moves_on_its_own(self):
        budget = make_budget()
        tape = FRLineItem.objects.create(funding_request=budget, name='Tape', number='4521',
                                         amount_awarded=Decimal('100.00'))
        used = spend(workday('Tape', '-30.00'), fund_source=fund('sga_budget'), fr_line_target=tape)
        page = self.client.get(budget.get_absolute_url())
        self.assertContains(page, 'Move this line to Projection with its money')
        self.move(url=reverse('finance:fr-line-move-side', args=[budget.pk, tape.pk]))
        tape.refresh_from_db()
        used.refresh_from_db()
        self.assertTrue(tape.is_projection and used.is_projection)
        # A whole budget has no side to move.
        response = self.client.get(reverse('finance:fr-move-side', args=[budget.pk]))
        self.assertContains(response, 'A budget has no side of its own')
