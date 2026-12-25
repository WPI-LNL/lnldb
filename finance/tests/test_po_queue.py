"""
Purchase order charges in the queue (Phase 2).

A bill the Purchase Order Status report puts exactly on a PO line (its
invoice listed there, the same memo) has that line's encumbrance chosen,
can be matched with every other such bill in one click, and can't be settled
the ordinary way without saying so. A supplier's credit on the line gives back
to the purchase it was charged to, and back to the encumbrance the bill came
from, so a loop of wrong shipments, bills and credits nets to nothing.

The data is invented.
"""
import datetime
import html
from decimal import Decimal
from unittest import mock

from django.db import transaction
from django.urls import reverse
from reversion.models import Version

from finance.models import (Encumbrance, FRLineItem, FundingRequest, ParsedTransaction,
                            PurchaseOrder, PurchaseOrderLine, RuleOverride, TransactionStatus,
                            WorkdayTransaction, fiscal_year_for)
from finance.purchase_orders import (POLineIndex, give_back_to_encumbrance, ledger_charges, over_order_warning,
                                     suggest_po_refund_target)
from finance.suggestions import suggest_all
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, clear_caches, fund, revenue_source

MEMO = 'Border lenses, Lenses, (F.27.82)'


def invoices(*listed):
    """ The report's invoice list for a PO line: ``('Supplier Invoice', '1-SINV', '300')`` each. """
    return [{'kind': kind, 'number': number, 'amount': amount} for kind, number, amount in listed]


class POQueueTestCase(FinanceViewTestCase):

    def setUp(self):
        super().setUp()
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

    def test_the_table_links_to_a_row_only_when_the_row_is_on_this_page(self):
        """The table lists every page's lines, so a line on another page opens its own page."""
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        self.journal_line('Expense Report: EXP-9', '-12.00', memo='Tape')
        year = fiscal_year_for(datetime.date(2026, 9, 20))
        with mock.patch('finance.views.ingest.QUEUE_PAGE', 1):
            pages = [self.client.get(reverse('finance:queue'), {'fy': year, 'page': number}) for number in (1, 2)]
        on_page = [bill in [row['txn'] for row in page.context['rows']] for page in pages]
        self.assertEqual(sorted(on_page), [False, True])
        for page, here in zip(pages, on_page):
            self.assertContains(page, 'href="#txn-%s"' % bill.pk, count=1 if here else 0)
            if not here:
                self.assertContains(page, '<a href="%s">Supplier Invoice: 2-SINV</a>'
                                    % reverse('finance:txn-detail', args=[bill.pk]))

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
        # The one the encumbrance covered is settled, and only the other warns.
        self.assertEqual(early.slices.get().status, TransactionStatus.SETTLED)
        self.assertContains(response, 'more than was encumbered', count=1)

    def test_part_of_an_encumbrance_is_drawn_when_its_line_is_pending_again(self):
        """ The money was decided about when it was encumbered, whether the bill is for all of it or part. """
        FRLineItem.objects.filter(pk=self.lenses.pk).update(amount_awarded=None)
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-30.00')
        self.assertTrue(self.match(bill).json()['ok'])
        self.assertEqual(self.encumbered(), Decimal('20.00'))


class EditingTests(POQueueTestCase):

    def test_a_line_belongs_to_the_year_of_its_order_and_not_of_the_upload(self):
        old = FundingRequest.objects.create(name='Old kit', reference='F.26.82', fiscal_year=2026)
        line = FRLineItem.objects.create(funding_request=old, name='Lenses', amount_awarded=Decimal('500.00'))
        ParsedTransaction.objects.filter(pk=self.open.pk).update(
            fr_line_target=line, effective_date=datetime.date(2026, 6, 15))
        url = reverse('finance:encumbrance-edit', args=[self.header.pk])
        form = self.client.get(url).context['formset'].forms[0]
        self.assertFalse(form.initial.get('allow_cross_year_fr'))
        response = self.client.post(url, {
            'description': self.header.description, 'lines-TOTAL_FORMS': '1', 'lines-INITIAL_FORMS': '1',
            'lines-MIN_NUM_FORMS': '0', 'lines-MAX_NUM_FORMS': '1000', 'lines-0-id': self.open.pk,
            'lines-0-amount': '45.00', 'lines-0-fund_source': fund('sga_fr').pk, 'lines-0-fr_request': old.pk,
            'lines-0-fr_line_target': line.pk, 'lines-0-lnl_spend_category': category('consumables').pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.encumbered(), Decimal('45.00'))
        self.assertFalse(RuleOverride.objects.exists())


class TwinLineTests(POQueueTestCase):
    """ Two lines of one order with the same memo at the same price, billed on one invoice. """

    def setUp(self):
        super().setUp()
        self.twins = [PurchaseOrderLine.objects.create(
            purchase_order=self.order, line_number=number, memo='Clamps', obligation=Decimal('80.00'),
            invoices=invoices(('Supplier Invoice', '7-SINV', '80'))) for number in (2, 3)]
        self.bills = [self.journal_line('Supplier Invoice: 7-SINV', '-80.00', memo='Clamps') for _ in range(2)]

    def test_each_is_charged_once(self):
        charges = ledger_charges({line.pk: line for line in self.twins})
        self.assertEqual([charges[line.pk] for line in self.twins], [[bill] for bill in self.bills])

    def test_neither_is_charged_more_than_ordered(self):
        self.assertEqual([over_order_warning(line) for line in self.twins], ['', ''])

    def test_a_credit_is_offered_its_own_lines_purchase(self):
        """ The other line's bill is charged to another fund, so counting both would offer neither. """
        entries = [ParsedTransaction.objects.create(
            parent_transaction=bill, amount=Decimal('-80.00'), status=TransactionStatus.SETTLED,
            effective_date=bill.accounting_date, description='Clamps', **self.routing(slug))
            for bill, slug in zip(self.bills, ('legacy', 'sga_fr'))]
        self.twins[1].invoices += invoices(('Supplier Invoice Adjustment', '8-SINV', '80'))
        self.twins[1].save()
        credit = self.journal_line('Supplier Invoice Adjustment: 8-SINV', '80.00', memo='Clamps')
        self.assertEqual(suggest_po_refund_target(credit).value, entries[1].pk)


class GuardTests(POQueueTestCase):

    def setUp(self):
        super().setUp()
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

    def test_undoing_a_credit_a_later_bill_has_drawn_says_what_to_put_right(self):
        """ None of it is there to come off, and undoing the later bill puts it back. """
        ajax = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        _, refund = self.refunded()
        later = self.journal_line('Supplier Invoice: 4-SINV', '-50.00')
        self.match(later)
        self.assertEqual(self.encumbered(), Decimal('0.00'))
        said = "$50.00 that the credit had put on “%s” has been used" % self.header.description
        pages = {
            'finance:unreconcile': lambda url: self.client.post(url, **ajax).json()['message'],
            'finance:entry-delete': lambda url: html.unescape(self.client.post(url, follow=True).content.decode()),
        }
        for name, send in pages.items():
            with self.subTest(name), transaction.atomic():
                pk = refund.pk if name == 'finance:entry-delete' else refund.parent_transaction_id
                self.assertIn(said, send(reverse(name, args=[pk])))
                self.assertFalse(ParsedTransaction.objects.filter(pk=refund.pk).exists())
                transaction.set_rollback(True)

    def refunded(self):
        """ A $50 bill matched and credited in full: the bill's entry, and the refund's. """
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        self.match(bill)
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        self.settle_as_refund(credit, bill.slices.get())
        self.assertEqual(self.encumbered(), Decimal('50.00'))
        return bill.slices.get(), credit.slices.get()

    def edit(self, entry, **changes):
        data = {'amount': entry.amount, 'effective_date': entry.effective_date.isoformat(),
                'description': entry.description, 'refund_of': entry.refund_of_id or ''}
        data.update(changes)
        return self.client.post(reverse('finance:entry-detail', args=[entry.pk]), data, follow=True)

    def test_pointing_a_refund_at_another_purchase_moves_the_money(self):
        drawn, refund = self.refunded()
        response = self.edit(refund, refund_of=self.first_entry.pk)
        self.assertContains(response, '$50.00 no longer encumbered')
        self.assertEqual(self.encumbered(), Decimal('0.00'))
        refund.refresh_from_db()
        self.assertIsNone(refund.returned_to_encumbrance)

        response = self.edit(refund, refund_of=drawn.pk)
        self.assertContains(response, '$50.00 encumbered again')
        self.assertEqual(self.encumbered(), Decimal('50.00'))

    def test_an_edit_that_leaves_the_refund_alone_leaves_the_encumbrance_alone(self):
        _, refund = self.refunded()
        line = ParsedTransaction.objects.get(po_line=self.po_line, parent_transaction__isnull=True)
        self.edit(refund, description='Wrong lenses')
        line.refresh_from_db()
        self.assertEqual(line.amount, Decimal('-50.00'))

    def test_a_smaller_refund_leaves_a_later_bill_as_it_was(self):
        """ What the credit put back was drawn by the next bill, so none of it is there to encumber twice. """
        _, refund = self.refunded()
        self.match(self.journal_line('Supplier Invoice: 4-SINV', '-50.00'))
        self.assertEqual(self.encumbered(), Decimal('0.00'))
        self.client.post(reverse('finance:txn-detail', args=[refund.parent_transaction_id]), {
            'slices-TOTAL_FORMS': '2', 'slices-INITIAL_FORMS': '1', 'slices-MIN_NUM_FORMS': '0',
            'slices-MAX_NUM_FORMS': '1000', 'slices-0-id': refund.pk, 'slices-0-amount': '40.00',
            'slices-0-description': refund.description, 'slices-0-fund_source': refund.fund_source_id,
            'slices-1-amount': '10.00', 'slices-1-description': 'Goodwill', 'slices-1-fund_source': fund('legacy').pk,
            'slices-1-non_event_revenue_type': revenue_source('donations').pk})
        self.assertEqual(self.encumbered(), Decimal('0.00'))
        refund.refresh_from_db()
        self.assertEqual((refund.amount, refund.returned_to_encumbrance), (Decimal('40.00'), Decimal('40.00')))

    def test_a_refund_made_income_leaves_the_encumbrance(self):
        _, refund = self.refunded()
        first = self.edit(refund, refund_of='')
        self.assertIn('non_event_revenue_type', first.context['form'].fields)
        self.edit(refund, refund_of='', fund_source=fund('legacy').pk,
                  non_event_revenue_type=revenue_source('donations').pk)
        refund.refresh_from_db()
        self.assertEqual((refund.entry_type, refund.fund_source, refund.lnl_spend_category),
                         (ParsedTransaction.REVENUE, fund('legacy'), None))
        self.assertEqual(self.encumbered(), Decimal('0.00'))

    def test_a_credit_goes_back_on_a_line_that_is_pending_or_denied(self):
        for awarded in (None, Decimal('0.00')):
            with self.subTest(awarded=awarded):
                bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
                self.match(bill)
                FRLineItem.objects.filter(pk=self.lenses.pk).update(amount_awarded=awarded)
                credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
                self.assertTrue(self.settle_as_refund(credit, bill.slices.get()).json()['ok'])
                self.assertEqual(self.encumbered(), Decimal('50.00'))

    def test_what_the_purchase_was_saved_past_goes_back_with_it(self):
        ParsedTransaction.objects.filter(pk=self.open.pk).update(fr_line_target=None)
        RuleOverride.objects.create(record=self.open, rule='sga-spending-no-line', message='No line',
                                    fingerprint=fund('sga_fr').pk, reason='SGA will name it', created_by=self.user)
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        self.match(bill)
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        first = self.settle_as_refund(credit, bill.slices.get()).json()
        box = first['checks']
        name = 'txn%s-' % credit.pk
        self.assertTrue(box['prefix'].startswith(name))
        override = box['prefix'][len(name):]
        done = self.reconcile(credit, refund_of=bill.slices.get().pk, **{
            override + '-tokens': box['tokens'], override + '-confirm': 'on', override + '-reason': 'As the bill'})
        self.assertTrue(done.json()['ok'])
        line = ParsedTransaction.objects.get(po_line=self.po_line, parent_transaction__isnull=True)
        self.assertEqual(RuleOverride.objects.get(object_id=line.pk).reason, 'SGA will name it')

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
