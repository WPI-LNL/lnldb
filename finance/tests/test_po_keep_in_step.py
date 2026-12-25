"""
Keeping purchase order encumbrances in step with later uploads of the report
(Phase 3): a line Workday changed, the ledger left short, a closed order, a
line charged in full, an order missing from the report, the check against
Workday's own figure, and the order's status on its encumbrance page.

Invented data in the shape of the real report; see test_purchase_orders.
"""
import datetime
from decimal import Decimal

from django.contrib.messages import get_messages
from django.urls import reverse

from finance.models import Encumbrance, ParsedTransaction, TransactionStatus, WorkdayTransaction
from finance.purchase_orders import CHANGED, RELEASE, apply_label
from finance.tests import test_purchase_orders as base
from finance.tests.test_purchase_orders import ROWS, PurchaseOrderTestCase, row
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund

MEMO = 'Speaker road case, Road Case, (F.27.82)'


def with_row(new_row, rows=ROWS):
    """ The report with the row for ``new_row``'s PO line replaced by it, or added. """
    out = [values for values in rows if values[1] != new_row[1]]
    out.insert(0, new_row)
    return out


def road_case(extended=1000, **kwargs):
    """ 26100001-PO line 1: a $1,000 road case with $100 freight, encumbered in full by the first upload. """
    return row('26100001-PO', 1, MEMO, extended, freight=100, **kwargs)


class KeepInStepTestCase(PurchaseOrderTestCase, FinanceViewTestCase):

    def setUp(self):
        FinanceViewTestCase.setUp(self)
        PurchaseOrderTestCase.setUp(self)
        self.grant('view_subledger', 'edit_subledger', 'import_workdaytransaction')
        self.apply()
        self.case = ParsedTransaction.objects.get(po_line__purchase_order__number='26100001-PO',
                                                  po_line__line_number=1)

    # Borrowed, not inherited, so the runner doesn't run the review page's tests twice.
    page_values = base.ReviewPageTests.page_values
    upload = base.ReviewPageTests.upload
    report_file = base.ReviewPageTests.report_file

    def review(self, rows=ROWS):
        self.upload(self.report_file(rows))
        return self.client.get(reverse('finance:po-review'))

    def apply(self, rows=ROWS):
        page = self.review(rows)
        return self.client.post(reverse('finance:po-review'), self.page_values(page), follow=True)

    def group(self, page, number='26100001-PO', line=1):
        for group in page.context['review'].groups:
            if any(po_line.purchase_order.number == number and po_line.line_number == line
                   for po_line in group.po_lines):
                return group
        return None

    def messages(self, response):
        return [str(message) for message in get_messages(response.wsgi_request)]

    def settle_ordinarily(self, reference, amount):
        """ A charge for the road case imported and settled the ordinary way, not matched. """
        txn = self.journal_line(reference, amount, MEMO)
        ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal(amount), status=TransactionStatus.SETTLED,
            effective_date=txn.accounting_date, fund_source=fund('sga_fr'), fr_line_target=self.road_case,
            lnl_spend_category=category('consumables'))
        return txn


class ChangedInWorkdayTests(KeepInStepTestCase):

    def test_the_first_upload_encumbered_the_road_case(self):
        self.assertEqual(self.case.amount, Decimal('-1100.00'))

    def test_an_order_workday_raised_is_proposed_ticked_and_applied(self):
        page = self.review(with_row(road_case(1200)))
        group = self.group(page)
        self.assertEqual(group.kind, CHANGED)
        self.assertTrue(group.ticked)
        self.assertEqual([(a.old, a.new) for a in group.adjustments],
                         [(Decimal('1100.00'), Decimal('1300.00'))])
        self.assertContains(page, 'Changed in Workday')
        self.assertContains(page, 'Workday changed the line from $1,100.00 to $1,300.00')
        self.assertContains(page, 'Apply 1 change')

        response = self.client.post(reverse('finance:po-review'), self.page_values(page), follow=True)
        self.case.refresh_from_db()
        self.assertEqual(self.case.amount, Decimal('-1300.00'))
        self.assertIn("Changed 1 encumbered line to Workday's figures: $200.00 more encumbered.",
                      self.messages(response))

    def test_a_hand_edit_stands_and_moves_by_the_same_amount(self):
        self.case.amount = Decimal('-1500.00')
        self.case.save()
        self.assertIsNone(self.group(self.review()))
        group = self.group(self.review(with_row(road_case(900))))
        self.assertEqual(group.adjustments[0].new, Decimal('1400.00'))

    def test_a_cut_to_below_what_is_charged_releases_it(self):
        self.settle_ordinarily('Supplier Invoice: 26100900-SINV', '-500.00')
        rows = with_row(road_case(300, invoiced=500, invoices='Supplier Invoice: 26100900-SINV  - 500'))
        group = self.group(self.review(rows))
        self.assertEqual(group.kind, RELEASE)
        self.assertIn('which leaves nothing to encumber', group.notes[0])

    def test_a_shortfall_the_ledger_left_is_topped_up(self):
        """ A credit settled without going back on the encumbrance leaves it short. """
        self.case.amount = Decimal('-900.00')
        self.case.save()
        group = self.group(self.review())
        self.assertEqual(group.kind, CHANGED)
        self.assertEqual(group.adjustments[0].new, Decimal('1100.00'))
        self.assertIn('lnldb holds $900.00 for it, but $1,100.00 is still to be charged', group.notes[0])

    def test_a_split_line_changes_in_proportion(self):
        self.case.amount = Decimal('-733.33')
        self.case.save()
        legacy = ParsedTransaction.objects.create(
            encumbrance=self.case.encumbrance, po_line=self.case.po_line, amount=Decimal('-366.67'),
            description='Road case, Legacy share', effective_date=self.case.effective_date,
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        group = self.group(self.review(with_row(road_case(1300))))
        self.assertEqual([(a.entry.pk, a.new) for a in group.adjustments],
                         [(self.case.pk, Decimal('933.33')), (legacy.pk, Decimal('466.67'))])

    def test_a_line_changed_elsewhere_since_the_page_was_drawn_is_skipped(self):
        page = self.review(with_row(road_case(1200)))
        ParsedTransaction.objects.filter(pk=self.case.pk).update(amount=Decimal('-1000.00'))
        response = self.client.post(reverse('finance:po-review'), self.page_values(page), follow=True)
        self.case.refresh_from_db()
        self.assertEqual(self.case.amount, Decimal('-1000.00'))
        self.assertTrue(any('26100001-PO · line 1' in message and 'left alone' in message
                            for message in self.messages(response)))


class FinishedTests(KeepInStepTestCase):

    def test_a_closed_order_releases_what_is_left(self):
        header = self.case.encumbrance
        page = self.review(with_row(road_case(status='Closed', remaining=0)))
        group = self.group(page)
        self.assertEqual(group.kind, RELEASE)
        self.assertTrue(group.ticked)
        self.assertIn('26100001-PO is Closed in Workday', group.notes[0])

        response = self.client.post(reverse('finance:po-review'), self.page_values(page), follow=True)
        self.assertFalse(ParsedTransaction.objects.filter(pk=self.case.pk).exists())
        # It was the encumbrance's only line, so the encumbrance goes too.
        self.assertFalse(Encumbrance.objects.filter(pk=header.pk).exists())
        self.assertIn('Released the $1,100.00 still encumbered on 1 finished line.', self.messages(response))

    def test_a_line_settled_the_ordinary_way_in_full_is_released(self):
        """ The double count: charged in the ledger, and still encumbered. """
        self.settle_ordinarily('Supplier Invoice: 26100900-SINV', '-1100.00')
        rows = with_row(road_case(invoiced=1100, remaining=0,
                                  invoices='Supplier Invoice: 26100900-SINV  - 1100'))
        group = self.group(self.review(rows))
        self.assertEqual(group.kind, RELEASE)
        self.assertTrue(group.ticked)
        self.assertIn('The ledger has charged the line in full ($1,100.00)', group.notes[0])

    def test_one_workday_still_expects_a_charge_on_is_not_ticked(self):
        self.settle_ordinarily('Supplier Invoice: 26100900-SINV', '-1100.00')
        rows = with_row(road_case(invoiced=1000, remaining=100,
                                  invoices='Supplier Invoice: 26100900-SINV  - 1100'))
        group = self.group(self.review(rows))
        self.assertEqual(group.kind, RELEASE)
        self.assertFalse(group.ticked)
        self.assertIn('Workday still shows $100.00 to be charged on it', group.warnings[0])

    def test_a_charge_waiting_in_the_queue_is_left_to_draw_on_it(self):
        """ Imported but not matched yet: matching it will draw on the encumbrance, so nothing is released. """
        self.journal_line('Supplier Invoice: 26100900-SINV', '-1100.00', MEMO)
        rows = with_row(road_case(invoiced=1100, remaining=0,
                                  invoices='Supplier Invoice: 26100900-SINV  - 1100'))
        page = self.review(rows)
        self.assertIsNone(self.group(page))
        closed = self.review(with_row(road_case(invoiced=1100, remaining=0, status='Closed',
                                                invoices='Supplier Invoice: 26100900-SINV  - 1100')))
        self.assertIsNone(self.group(closed))
        self.assertEqual(closed.context['review'].waiting_to_match, 1)


class ChargedAlreadyTests(KeepInStepTestCase):
    """
    A hand-made encumbrance for 26100005-PO's solder, whose $60 charge the
    ledger has: the double count settling the charge the ordinary way leaves.
    """

    def solder_encumbrance(self, logged=datetime.date(2026, 10, 10)):
        header = Encumbrance.objects.create(description='Solder spools')
        return ParsedTransaction.objects.create(
            encumbrance=header, amount=Decimal('-60.00'), description='Solder spools', effective_date=logged,
            fund_source=fund('sga_fr'), fr_line_target=self.consumables, lnl_spend_category=category('consumables'))

    def settle_solder(self):
        txn = WorkdayTransaction.objects.get(
            operational_transaction='Supplier Invoice: 26100700-SINV')
        ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal('-60.00'), status=TransactionStatus.SETTLED,
            effective_date=txn.accounting_date, fund_source=fund('sga_fr'), fr_line_target=self.consumables,
            lnl_spend_category=category('consumables'))

    def test_it_is_offered_for_release_unticked(self):
        hand = self.solder_encumbrance()
        self.settle_solder()
        page = self.review()
        group = self.group(page, '26100005-PO')
        self.assertEqual(group.kind, RELEASE)
        self.assertFalse(group.ticked)
        self.assertEqual([a.entry for a in group.adjustments], [hand])
        self.assertIn('looks like this order line, which the ledger has charged $60.00', group.notes[0])

        data = self.page_values(page)
        data[group.tick_name] = '1'
        self.client.post(reverse('finance:po-review'), data)
        self.assertFalse(ParsedTransaction.objects.filter(pk=hand.pk).exists())
        self.assertFalse(Encumbrance.objects.filter(pk=hand.encumbrance_id).exists())

    def test_not_while_the_charge_is_still_in_the_queue(self):
        self.solder_encumbrance()
        self.assertIsNone(self.group(self.review(), '26100005-PO'))

    def test_not_one_logged_after_the_charge(self):
        self.solder_encumbrance(logged=datetime.date(2026, 11, 1))
        self.settle_solder()
        self.assertIsNone(self.group(self.review(), '26100005-PO'))


class ReportCheckTests(KeepInStepTestCase):

    def test_an_order_missing_from_the_report_is_named(self):
        page = self.review([values for values in ROWS if values[2] != '26100001-PO'])
        missing = page.context['review'].missing
        self.assertEqual([(order.number, held) for order, held, header in missing],
                         [('26100001-PO', Decimal('1100.00'))])
        self.assertContains(page, "1 purchase order or order line with money encumbered isn&#x27;t in this report")

    def test_applying_compares_with_workday(self):
        response = self.apply()
        sentences = self.messages(response)
        self.assertIn('315-AG: Workday holds $200.00 open on the purchase orders in this report, and '
                      'lnldb has $200.00 encumbered for them, the same.', sentences)
        self.assertTrue(any(sentence.startswith('226-AG: Workday holds') and 'nothing encumbered' in sentence
                            for sentence in sentences), sentences)

    def test_the_button_says_what_it_will_do(self):
        self.assertEqual(apply_label(Decimal('1100'), 0), 'Encumber $1,100.00')
        self.assertEqual(apply_label(Decimal('0'), 2), 'Apply 2 changes')
        self.assertEqual(apply_label(Decimal('50'), 1), 'Encumber $50.00 and apply 1 change')
        self.assertEqual(apply_label(Decimal('0'), 0), 'Encumber $0')


class StatusPageTests(KeepInStepTestCase):

    def test_the_encumbrance_page_shows_the_order_in_workday(self):
        page = self.client.get(reverse('finance:encumbrance-edit', args=[self.case.encumbrance_id]))
        self.assertContains(page, 'In Workday')
        self.assertContains(page, '26100001-PO, Issued, raised Oct 1, 2026')
        self.assertContains(page, '26100001-PO · line 1')
        self.assertNotContains(page, 'will never be charged')

    def test_a_closed_order_with_money_encumbered_says_so(self):
        self.case.po_line.purchase_order.status = 'Closed'
        self.case.po_line.purchase_order.save()
        page = self.client.get(reverse('finance:encumbrance-edit', args=[self.case.encumbrance_id]))
        self.assertContains(page, 'Workday has closed this order, so the $1,100.00 still encumbered will '
                                  'never be charged.')

    def test_the_ledger_names_the_order_line(self):
        page = self.client.get(reverse('finance:ledger'), {'fy': 2027})
        self.assertContains(page, '26100001-PO · line 1')

    def test_an_encumbrance_not_on_an_order_has_no_workday_panel(self):
        header = Encumbrance.objects.create(description='Spring gear')
        ParsedTransaction.objects.create(encumbrance=header, amount=Decimal('-10.00'), description='Gear',
                                         effective_date=datetime.date(2026, 10, 1),
                                         fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        page = self.client.get(reverse('finance:encumbrance-edit', args=[header.pk]))
        self.assertNotContains(page, 'In Workday')
