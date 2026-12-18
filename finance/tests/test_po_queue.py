"""
Purchase order charges in the queue (Phase 2).

A bill the Purchase Order Status report puts exactly on a PO line (its
invoice listed there, the same memo) has that line's encumbrance chosen,
can be matched with every other such bill in one click, and can't be settled
the ordinary way without saying so. A supplier's credit on the line gives back
to the purchase it was charged to, and back to the encumbrance the bill came
from, so a loop of wrong shipments, bills and credits nets to nothing.

The data is invented, in the shape of the Color Force border lenses.
"""
import datetime
from decimal import Decimal

from django.urls import reverse
from reversion.models import Version

from finance.models import (Encumbrance, FRLineItem, FundingRequest, ParsedTransaction,
                            PurchaseOrder, PurchaseOrderLine, TransactionStatus, WorkdayTransaction,
                            fiscal_year_for)
from finance.purchase_orders import POLineIndex, give_back_to_encumbrance, suggest_po_refund_target
from finance.suggestions import suggest_all
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, clear_caches, fund

MEMO = 'Border lenses, Lenses, (F.27.82)'


def invoices(*listed):
    """ The report's invoice list for a PO line: ``('Supplier Invoice', '1-SINV', '300')`` each. """
    return [{'kind': kind, 'number': number, 'amount': amount} for kind, number, amount in listed]


class POQueueTestCase(FinanceViewTestCase):

    def setUp(self):
        super(POQueueTestCase, self).setUp()
        clear_caches()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger')
        self.request = FundingRequest.objects.create(name='Lens kit', reference='F.27.82', fiscal_year=2027)
        self.lenses = FRLineItem.objects.create(funding_request=self.request, name='Lenses',
                                                amount_awarded=Decimal('2000.00'),
                                                lnl_spend_category=category('consumables'))
        self.order = PurchaseOrder.objects.create(number='26100009-PO', supplier='Lens Co', status='Issued',
                                                  document_date=datetime.date(2026, 9, 11))
        # 16 lenses at $25: 14 billed and settled, the last 2 ($50) encumbered.
        # The supplier then keeps sending the wrong lenses, billing and crediting.
        self.po_line = PurchaseOrderLine.objects.create(
            purchase_order=self.order, line_number=1, memo=MEMO, item='Border lens',
            extended=Decimal('400.00'), obligation=Decimal('400.00'),
            invoices=invoices(('Supplier Invoice', '1-SINV', '350'),
                              ('Supplier Invoice', '2-SINV', '50'),
                              ('Supplier Invoice Adjustment', '3-SINV', '50'),
                              ('Supplier Invoice', '4-SINV', '50'),
                              ('Supplier Invoice Adjustment', '5-SINV', '50')),
            worktags={'student_organization': '226-AG Lens & Light Club', 'tracking': 'SGA Funding Request'})
        first = self.journal_line('Supplier Invoice: 1-SINV', '-350.00', date=datetime.date(2026, 9, 20))
        self.first_entry = ParsedTransaction.objects.create(
            parent_transaction=first, amount=Decimal('-350.00'), status=TransactionStatus.SETTLED,
            effective_date=first.accounting_date, description='Border lenses',
            **self.routing())
        self.header = Encumbrance.objects.create(description='Lens Co 26100009-PO', purchase_order=self.order)
        self.open = self.encumber('-50.00')

    def routing(self, slug='sga_fr'):
        out = {'fund_source': fund(slug), 'lnl_spend_category': category('consumables')}
        if slug == 'sga_fr':
            out['fr_line_target'] = self.lenses
        return out

    def encumber(self, amount, slug='sga_fr'):
        return ParsedTransaction.objects.create(
            encumbrance=self.header, po_line=self.po_line, amount=Decimal(amount),
            status=TransactionStatus.PENDING, effective_date=datetime.date(2026, 9, 11),
            description='Border lens', **self.routing(slug))

    def journal_line(self, reference, amount, memo=MEMO, supplier='Lens Co', date=None):
        return WorkdayTransaction.objects.create(
            operational_transaction=reference, accounting_date=date or datetime.date(2026, 10, 8),
            net_amount=Decimal(amount), supplier=supplier, memo=memo,
            worktags_json={'journal_line_memo': memo, 'student_organization': '226-AG Lens & Light Club'})

    def encumbered(self):
        """ What is still encumbered for the PO line. """
        return -sum((line.amount for line in ParsedTransaction.objects.filter(
            po_line=self.po_line, parent_transaction__isnull=True)), Decimal('0.00'))

    def match(self, txn, value=None):
        return self.client.post(reverse('finance:match-encumbrance', args=[txn.pk]),
                                {'encumbrance': value or 'po-%s' % self.po_line.pk},
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def reconcile(self, txn, **fields):
        data = {'txn%s-%s' % (txn.pk, name): value for name, value in fields.items()}
        return self.client.post(reverse('finance:reconcile', args=[txn.pk]), data,
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def settle_as_refund(self, credit, of):
        return self.reconcile(credit, refund_of=of.pk)


class MatchingTests(POQueueTestCase):

    def test_a_bill_listed_on_the_po_line_with_its_memo_is_an_exact_match(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        match = POLineIndex().match(bill)
        self.assertEqual(match.po_line, self.po_line)
        self.assertTrue(match.exact)
        self.assertTrue(match.guards)
        self.assertEqual(match.encumbered, Decimal('50.00'))
        self.assertEqual(POLineIndex.for_transaction(bill).match(bill).po_line, self.po_line)

    def test_another_memo_on_the_same_invoice_is_not_the_line(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00', memo='Cyc lenses, Lenses, (F.27.82)')
        self.assertIsNone(POLineIndex().match(bill))

    def test_an_invoice_the_report_does_not_list_yet_is_only_a_near_match(self):
        bill = self.journal_line('Supplier Invoice: 9-SINV', '-50.00')
        match = POLineIndex().match(bill)
        self.assertFalse(match.exact)
        self.assertFalse(match.guards)
        self.assertIn("doesn't list invoice 9-SINV", match.caption)

    def test_a_near_match_needs_the_same_supplier(self):
        bill = self.journal_line('Supplier Invoice: 9-SINV', '-50.00', supplier='Someone Else')
        self.assertIsNone(POLineIndex().match(bill))

    def test_the_same_memo_twice_on_one_invoice_is_told_apart_by_amount(self):
        second = PurchaseOrderLine.objects.create(
            purchase_order=self.order, line_number=2, memo=MEMO, obligation=Decimal('80.00'),
            invoices=invoices(('Supplier Invoice', '2-SINV', '80')))
        self.assertEqual(POLineIndex().match(self.journal_line('Supplier Invoice: 2-SINV', '-80.00')).po_line,
                         second)
        self.assertIsNone(POLineIndex().match(self.journal_line('Supplier Invoice: 2-SINV', '-65.00')))

    def test_a_journal_line_that_is_not_a_supplier_invoice_matches_nothing(self):
        self.assertIsNone(POLineIndex().match(self.journal_line('Expense Report: EXP-1', '-50.00')))


class QueuePageTests(POQueueTestCase):

    def test_the_row_names_its_po_line_and_chooses_its_encumbrance(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        page = self.client.get(reverse('finance:queue'), {'fy': fiscal_year_for(datetime.date(2026, 9, 20))})
        row = [row for row in page.context['rows'] if row['txn'] == bill][0]
        self.assertTrue(row['guarded'])
        first = row['encumbrances'][0]
        self.assertEqual((first['value'], first['selected']), ('po-%s' % self.po_line.pk, True))
        # The open line itself isn't offered a second time.
        self.assertNotIn(str(self.open.pk), [option['value'] for option in row['encumbrances']])
        self.assertContains(page, 'On 26100009-PO · line 1')
        self.assertContains(page, 'value="po-%s" selected' % self.po_line.pk)
        self.assertContains(page, 'Invoice 2-SINV is on 26100009-PO · line 1')
        self.assertContains(page, 'name="txn%s-settle_anyway"' % bill.pk)
        self.assertContains(page, 'Match &amp; settle all')
        self.assertEqual([txn for txn, _ in page.context['po_ready']], [bill])

    def test_a_near_match_is_offered_first_and_not_chosen(self):
        bill = self.journal_line('Supplier Invoice: 9-SINV', '-50.00')
        page = self.client.get(reverse('finance:queue'), {'fy': fiscal_year_for(datetime.date(2026, 9, 20))})
        row = [row for row in page.context['rows'] if row['txn'] == bill][0]
        self.assertFalse(row['guarded'])
        self.assertEqual(row['encumbrances'][0]['value'], 'po-%s' % self.po_line.pk)
        self.assertFalse(row['encumbrances'][0]['selected'])
        self.assertEqual(page.context['po_ready'], [])
        self.assertNotContains(page, 'name="txn%s-settle_anyway"' % bill.pk)


class DrawTests(POQueueTestCase):

    def test_matching_a_bill_draws_on_its_po_line(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-30.00')
        response = self.match(bill)
        self.assertTrue(response.json()['ok'], response.json())
        self.assertIn('26100009-PO · line 1', response.json()['message'])
        self.assertEqual(self.encumbered(), Decimal('20.00'))
        entry = bill.slices.get()
        self.assertEqual((entry.amount, entry.po_line, entry.encumbrance),
                         (Decimal('-30.00'), self.po_line, self.header))
        self.assertEqual(entry.status, TransactionStatus.SETTLED)

    def test_a_po_line_split_between_funds_divides_each_bill_the_same_way(self):
        """ Two thirds SGA, a third Legacy: a $30 bill is $20 and $10. """
        self.open.amount = Decimal('-40.00')
        self.open.save()
        self.encumber('-20.00', slug='legacy')
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-30.00')
        self.match(bill)
        shares = {entry.fund_source.slug: entry.amount for entry in bill.slices.all()}
        self.assertEqual(shares, {'sga_fr': Decimal('-20.00'), 'legacy': Decimal('-10.00')})
        self.assertEqual(self.encumbered(), Decimal('30.00'))

    def test_a_bill_a_little_over_stretches_every_share(self):
        self.open.amount = Decimal('-40.00')
        self.open.save()
        self.encumber('-20.00', slug='legacy')
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-66.00')
        response = self.match(bill).json()
        shares = {entry.fund_source.slug: entry.amount for entry in bill.slices.all()}
        self.assertEqual(shares, {'sga_fr': Decimal('-44.00'), 'legacy': Decimal('-22.00')})
        self.assertEqual(self.encumbered(), Decimal('0.00'))
        self.assertTrue(response['warning'])

    def test_a_bill_far_over_takes_each_line_and_leaves_the_rest(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-200.00')
        response = self.match(bill).json()
        self.assertEqual(bill.slices.get().amount, Decimal('-50.00'))
        self.assertEqual(response['unallocated'], '-150.00')
        # $350 + $200 against a $400 order.
        self.assertIn('charged $150.00 more than ordered', response['message'])

    def test_undoing_a_match_puts_the_line_back_on_the_po_date(self):
        """
        Not on the day the encumbrance was logged (today here), which can be in
        another fiscal year: the PO was raised Sep 11, and the line was dated then.
        """
        for amount in ('-50.00', '-20.00'):     # the whole line, then a slice off it
            self.open.amount = Decimal('-50.00')
            self.open.parent_transaction = None
            self.open.status = TransactionStatus.PENDING
            self.open.effective_date = datetime.date(2026, 9, 11)
            self.open.save()
            ParsedTransaction.objects.filter(encumbrance=self.header).exclude(pk=self.open.pk).delete()
            bill = self.journal_line('Supplier Invoice: 2-SINV', amount)
            self.match(bill)
            if amount == '-20.00':
                # The slice has nowhere to go back to.
                self.open.delete()
            self.client.post(reverse('finance:unreconcile', args=[bill.pk]),
                             HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            back = ParsedTransaction.objects.get(po_line=self.po_line, parent_transaction__isnull=True)
            self.assertEqual(back.effective_date, datetime.date(2026, 9, 11), amount)
            self.assertEqual(back.po_line, self.po_line)

    def test_match_and_settle_all_draws_every_listed_bill_oldest_first(self):
        early = self.journal_line('Supplier Invoice: 2-SINV', '-30.00', date=datetime.date(2026, 10, 1))
        late = self.journal_line('Supplier Invoice: 4-SINV', '-30.00', date=datetime.date(2026, 10, 9))
        stray = self.journal_line('Supplier Invoice: 9-SINV', '-30.00')
        response = self.client.post(reverse('finance:bulk-match-purchase-orders'),
                                    {'selected': '%s,%s,%s' % (late.pk, early.pk, stray.pk)}, follow=True)
        self.assertContains(response, 'Matched 2 lines to their purchase orders')
        self.assertContains(response, '1 listed line no longer matched exactly')
        self.assertEqual(early.slices.get().amount, Decimal('-30.00'))
        # The later one got what was left, and the rest of it stays in the queue.
        self.assertEqual(late.slices.get().amount, Decimal('-20.00'))
        self.assertFalse(stray.slices.exists())
        self.assertEqual(self.encumbered(), Decimal('0.00'))


class GuardTests(POQueueTestCase):

    def setUp(self):
        super(GuardTests, self).setUp()
        self.bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        self.fields = {'fund_source': fund('legacy').pk, 'lnl_spend_category': category('consumables').pk}

    def test_settling_a_guarded_bill_the_ordinary_way_is_refused(self):
        response = self.reconcile(self.bill, **self.fields)
        self.assertEqual(response.status_code, 400)
        self.assertIn('counts the purchase twice', response.json()['errors']['settle_anyway'][0])
        self.assertFalse(self.bill.slices.exists())

    def test_settle_anyway_goes_ahead_and_says_so_in_the_history(self):
        response = self.reconcile(self.bill, settle_anyway='1', **self.fields)
        self.assertTrue(response.json()['ok'])
        entry = self.bill.slices.get()
        comment = Version.objects.get_for_object(entry).first().revision.get_comment()
        self.assertEqual(comment, 'Settled despite open encumbrance on 26100009-PO · line 1')
        # The encumbrance stays open: it isn't this charge.
        self.assertEqual(self.encumbered(), Decimal('50.00'))

    def test_settle_anyway_is_recorded_as_an_override(self):
        """ On the entry's page and the Overrides report, as any check saved past (finance.checks). """
        from finance.models import RuleOverride

        self.reconcile(self.bill, settle_anyway='1', **self.fields)
        override = RuleOverride.objects.get()
        self.assertEqual((override.record, override.rule), (self.bill.slices.get(), 'po-double-count'))
        self.assertIn('Settle anyway', override.reason)
        self.assertIn('counts the purchase twice', override.message)

    def test_bulk_settle_skips_guarded_bills_and_names_them(self):
        other = self.journal_line('Expense Report: EXP-1', '-12.00', memo='Tape')
        response = self.client.post(reverse('finance:bulk-reconcile'), {
            'selected': '%s,%s' % (self.bill.pk, other.pk), 'fund_source': fund('legacy').pk,
            'lnl_spend_category': category('consumables').pk}, follow=True)
        self.assertContains(response, 'One line skipped')
        self.assertContains(response, '2-SINV on 26100009-PO · line 1')
        self.assertFalse(self.bill.slices.exists())
        self.assertTrue(other.slices.exists())

    def test_the_split_page_refuses_new_entries_without_settle_anyway(self):
        url = reverse('finance:txn-detail', args=[self.bill.pk])
        data = {'slices-TOTAL_FORMS': '1', 'slices-INITIAL_FORMS': '0', 'slices-MIN_NUM_FORMS': '0',
                'slices-MAX_NUM_FORMS': '1000', 'slices-0-amount': '50.00',
                'slices-0-description': 'Lens', 'slices-0-fund_source': fund('legacy').pk,
                'slices-0-lnl_spend_category': category('consumables').pk}
        page = self.client.get(url)
        self.assertContains(page, 'name="settle_anyway"')
        refused = self.client.post(url, data, follow=True)
        self.assertContains(refused, 'counts the purchase twice')
        self.assertFalse(self.bill.slices.exists())
        data['settle_anyway'] = '1'
        self.client.post(url, data)
        self.assertTrue(self.bill.slices.exists())

    def test_a_credit_is_never_guarded(self):
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        response = self.settle_as_refund(credit, self.first_entry)
        self.assertTrue(response.json()['ok'], response.json())


class CreditTests(POQueueTestCase):

    def test_a_credit_on_the_po_line_gives_back_to_what_the_line_was_charged(self):
        """ $50 credited against a $350 bill: no line-for-line reversal, but the same PO line. """
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        suggestion = suggest_po_refund_target(credit)
        self.assertEqual(suggestion.value, self.first_entry.pk)
        self.assertEqual(suggest_all(credit)['refund_of'].value, self.first_entry.pk)

    def test_the_color_force_loop_nets_to_nothing(self):
        """
        Each wrong shipment is billed, matched to the encumbrance, then
        credited. However many rounds, the encumbrance still holds the $50 for
        the last two lenses and the SGA line has been charged $350.
        """
        for bill_number, credit_number in (('2-SINV', '3-SINV'), ('4-SINV', '5-SINV')):
            bill = self.journal_line('Supplier Invoice: %s' % bill_number, '-50.00')
            self.match(bill)
            self.assertEqual(self.encumbered(), Decimal('0.00'))
            credit = self.journal_line('Supplier Invoice Adjustment: %s' % credit_number, '50.00')
            drawn = bill.slices.get()
            self.assertEqual(suggest_po_refund_target(credit).value, drawn.pk)
            response = self.settle_as_refund(credit, drawn).json()
            self.assertTrue(response['ok'], response)
            self.assertTrue(response['warning'])
            self.assertIn('$50.00 is encumbered again', response['message'])
            self.assertEqual(self.encumbered(), Decimal('50.00'))

        spent = -sum((entry.amount for entry in ParsedTransaction.objects.filter(
            fr_line_target=self.lenses, parent_transaction__isnull=False)), Decimal('0.00'))
        self.assertEqual(spent, Decimal('350.00'))

    def test_undoing_the_credit_takes_it_off_the_encumbrance_again(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        self.match(bill)
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        self.settle_as_refund(credit, bill.slices.get())
        self.assertEqual(self.encumbered(), Decimal('50.00'))
        response = self.client.post(reverse('finance:unreconcile', args=[credit.pk]),
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()
        self.assertIn('no longer encumbered', response['message'])
        self.assertEqual(self.encumbered(), Decimal('0.00'))

    def test_a_credit_on_a_bill_that_never_drew_on_the_encumbrance_gives_nothing_back(self):
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        response = self.settle_as_refund(credit, self.first_entry).json()
        self.assertFalse(response['warning'])
        self.assertEqual(self.encumbered(), Decimal('50.00'))

    def test_a_credit_on_a_closed_order_gives_nothing_back(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        self.match(bill)
        self.order.status = 'Closed'
        self.order.save()
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        self.settle_as_refund(credit, bill.slices.get())
        self.assertEqual(self.encumbered(), Decimal('0.00'))

    def test_a_credit_gives_back_no_more_than_its_bill_drew(self):
        """ A $60 bill on $50 encumbered stretches; only the $50 came from the encumbrance. """
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-60.00')
        self.match(bill)
        drawn = bill.slices.get()
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '60.00')
        refund = ParsedTransaction.objects.create(
            parent_transaction=credit, amount=Decimal('60.00'), refund_of=drawn,
            effective_date=credit.accounting_date, fund_source=drawn.fund_source,
            fr_line_target=drawn.fr_line_target, lnl_spend_category=drawn.lnl_spend_category)
        amount, header = give_back_to_encumbrance(refund)
        self.assertEqual((amount, header), (Decimal('50.00'), self.header))
        self.assertEqual(self.encumbered(), Decimal('50.00'))
