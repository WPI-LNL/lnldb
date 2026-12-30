"""
The queue, the line and entry pages and the purchase order review, given what
nobody sends on purpose or left with nothing to choose.

An altered post must end as an answer and never as a server error, a save that
fails must not be written up as if it had worked, and a report with nothing
new to encumber must still reach the books.
"""
import datetime
import io
from decimal import Decimal

from django.contrib.staticfiles import finders
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template.loader import get_template
from django.test import SimpleTestCase
from django.urls import reverse
from reversion.models import Version

from finance.encumbrances import guarding_match
from finance.models import ParsedTransaction, TransactionStatus, WorkdayTransaction
from finance.tests.test_po_keep_in_step import MEMO, KeepInStepTestCase, road_case, with_row
from finance.tests.util import FinanceViewTestCase, category, fund, revenue_source

#: Longer than any id, and longer than Python will read as a number at all.
TOO_LONG = ('9' * 26, '9' * 5000)
AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}


class TooLongIdTests(FinanceViewTestCase):
    """ A number longer than any row's id names no row. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger', 'bill_event')

    def test_the_encumbrance_picker_asks_for_one_from_the_list(self):
        txn = self.make_txn()
        for number in TOO_LONG:
            for kind in ('', 'all-', 'po-'):
                with self.subTest(kind=kind, digits=len(number)):
                    answer = self.client.post(reverse('finance:match-encumbrance', args=[txn.pk]),
                                              {'encumbrance': kind + number}, **AJAX)
                    self.assertEqual(answer.status_code, 400)
                    self.assertIn('Pick an encumbrance from the list', answer.json()['message'])
        self.assertFalse(txn.slices.exists())

    def test_match_all_has_nothing_to_match(self):
        for number in TOO_LONG:
            with self.subTest(digits=len(number)):
                page = self.client.post(reverse('finance:bulk-match-purchase-orders'), {'selected': number}, follow=True)
                self.assertContains(page, 'Nothing was listed to match.')

    def test_settling_a_payment_marks_no_bill(self):
        for index, box in enumerate(('mark_bill_paid', 'mark_multibill_paid')):
            with self.subTest(box=box):
                txn = self.make_txn(op='OT-B%s' % index, amount='50.00')
                prefix = 'txn%s-' % txn.pk
                answer = self.client.post(reverse('finance:reconcile', args=[txn.pk]), {
                    prefix + 'fund_source': str(fund('legacy').pk),
                    prefix + 'non_event_revenue_type': str(revenue_source('donations').pk),
                    box: TOO_LONG[1]}, **AJAX)
                self.assertEqual(answer.status_code, 200)
                self.assertEqual(txn.slices.get().status, TransactionStatus.SETTLED)

    def test_the_line_page_lays_out_and_offers_no_bill(self):
        txn = self.make_txn(op='OT-L', amount='50.00')
        url = reverse('finance:txn-detail', args=[txn.pk])
        self.assertEqual(self.client.get(url, {'multibill': TOO_LONG[1]}).status_code, 200)
        split = {'slices-TOTAL_FORMS': '1', 'slices-INITIAL_FORMS': '0', 'slices-MIN_NUM_FORMS': '0',
                 'slices-MAX_NUM_FORMS': '1000', 'slices-0-description': 'Donation',
                 'slices-0-fund_source': str(fund('legacy').pk),
                 'slices-0-non_event_revenue_type': str(revenue_source('donations').pk)}
        short = self.client.post(url, dict(split, **{'slices-0-amount': '40.00', 'bill_offered': TOO_LONG[1]}))
        self.assertEqual(short.status_code, 200)
        self.assertFalse(txn.slices.exists())
        saved = self.client.post(url, dict(split, **{'slices-0-amount': '50.00', 'mark_bill_paid': TOO_LONG[1]}))
        self.assertRedirects(saved, url)
        comment = Version.objects.get_for_object(txn.slices.get()).first().revision.comment
        self.assertEqual(comment, 'Split purchase across 1 entry')


class QueueTotalTests(FinanceViewTestCase):

    def test_a_year_with_nothing_waiting_anywhere_is_clear_as_before(self):
        self.grant('view_subledger')
        page = self.client.get(reverse('finance:queue'), {'fy': '2027'})
        self.assertContains(page, 'Queue is clear. Every imported Workday line is settled.')
        self.assertNotContains(page, 'other fiscal years')

    def test_the_total_and_count_take_in_every_page(self):
        self.grant('view_subledger')
        for index in range(27):
            self.make_txn(op='OT-T%s' % index, amount='-10.00' if index % 2 else '10.00')
        page = self.client.get(reverse('finance:queue'), {'fy': 'all'})
        self.assertEqual(len(page.context['rows']), 25)
        self.assertEqual((page.context['queue_count'], page.context['queue_total']), (27, Decimal('270.00')))


class OtherYearsTests(FinanceViewTestCase):
    """With a fiscal year picked, the Queue says how many lines wait in the others."""

    def setUp(self):
        super().setUp()
        self.grant('view_subledger')
        self.make_txn(op='OT-A', date=datetime.date(2024, 9, 15))  # FY25
        self.make_txn(op='OT-B', date=datetime.date(2025, 9, 15))  # FY26
        self.make_txn(op='OT-C', date=datetime.date(2025, 10, 15))

    def test_an_empty_year_says_how_many_wait_in_the_others_and_links_to_them(self):
        page = self.client.get(reverse('finance:queue'), {'fy': '2027'})
        self.assertEqual((page.context['queue_count'], page.context['other_years']), (0, 3))
        self.assertContains(page, 'Nothing to settle in this fiscal year. 3 lines wait in other fiscal years.')
        self.assertContains(page, 'href="?fy=all&amp;partition=all"')
        self.assertNotContains(page, 'Queue is clear')

    def test_a_year_with_lines_says_so_near_the_top(self):
        page = self.client.get(reverse('finance:queue'), {'fy': '2026'})
        self.assertEqual((page.context['queue_count'], page.context['other_years']), (2, 1))
        self.assertContains(page, '1 more in other fiscal years')

    def test_lines_on_the_other_side_are_not_counted(self):
        page = self.client.get(reverse('finance:queue'), {'fy': '2027', 'partition': 'projection'})
        self.assertEqual(page.context['other_years'], 0)
        self.assertContains(page, 'Queue is clear. Every imported Workday line is settled.')

    def test_all_years_says_nothing_new(self):
        page = self.client.get(reverse('finance:queue'), {'fy': 'all'})
        self.assertEqual(page.context['other_years'], 0)
        self.assertNotContains(page, 'other fiscal years')


class SavedWithoutSettlingTests(FinanceViewTestCase):
    """
    An entry saved by someone who can't settle leaves its line in the queue,
    so the row's answer must not say it settled: queue.js counts by that.
    """

    def test_the_line_is_still_counted_and_the_answer_says_so(self):
        self.grant('view_subledger', 'edit_subledger')
        txn = self.make_txn(amount='-120.00')
        prefix = 'txn%s-' % txn.pk
        answer = self.client.post(reverse('finance:reconcile', args=[txn.pk]), {
            prefix + 'fund_source': str(fund('legacy').pk),
            prefix + 'lnl_spend_category': str(category('consumables').pk)}, **AJAX).json()
        self.assertEqual((answer['ok'], answer['done'], answer['settled']), (True, True, False))
        page = self.client.get(reverse('finance:queue'), {'fy': 'all'})
        self.assertEqual((page.context['queue_count'], page.context['queue_total']), (1, Decimal('120.00')))


class FinishedLineTests(FinanceViewTestCase):
    """ What undoing and a bulk draw do with a line that already has settled entries. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger')

    def _entry(self, txn, amount, status=TransactionStatus.PENDING):
        return ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal(amount), effective_date=datetime.date(2025, 9, 15),
            description='Gaff tape', fund_source=fund('legacy'), lnl_spend_category=category('consumables'),
            status=status)

    def test_one_settled_entry_is_enough_to_need_the_permission_to_undo(self):
        txn = self.make_txn(amount='-120.00')
        self._entry(txn, '-100.00', TransactionStatus.SETTLED)
        self._entry(txn, '-20.00')
        answer = self.client.post(reverse('finance:unreconcile', args=[txn.pk]), **AJAX)
        self.assertEqual(answer.status_code, 403)
        self.assertEqual(txn.slices.count(), 2)

    def test_a_bulk_draw_takes_nothing_for_a_line_with_nothing_left(self):
        txn = self.make_txn(amount='-120.00')
        self._entry(txn, '-120.00', TransactionStatus.SETTLED)
        held = self._entry(None, '-500.00')
        page = self.client.post(reverse('finance:bulk-match-encumbrance'),
                                {'selected': str(txn.pk), 'encumbrance': str(held.pk)}, follow=True)
        self.assertContains(page, 'Nothing was left to settle on the selected lines.')
        held.refresh_from_db()
        self.assertEqual((held.amount, txn.slices.count()), (Decimal('-500.00'), 1))


class FailedEntrySaveTests(FinanceViewTestCase):
    """ When an entry doesn't save, its boxes keep what was typed and the page around them says what is on file. """

    def test_the_page_states_what_is_saved(self):
        self.grant('view_subledger', 'edit_subledger', 'view_subledger_receipts')
        txn = self.make_txn(amount='-120.00')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal('-120.00'), effective_date=datetime.date(2025, 9, 15),
            description='Gaff tape', fund_source=fund('legacy'), lnl_spend_category=category('consumables'),
            status=TransactionStatus.SETTLED)
        page = self.client.post(reverse('finance:entry-detail', args=[entry.pk]), {
            'amount': '100.00', 'effective_date': '2025-09-15', 'description': 'Lamps',
            'fund_source': str(fund('legacy').pk), 'lnl_spend_category': str(category('consumables').pk),
            'receipt_file': SimpleUploadedFile('lamps.pdf', b'%PDF-1.4\n%%EOF\n')})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['form']['description'].value(), 'Lamps')
        self.assertEqual(page.context['form']['amount'].value(), '100.00')
        shown = page.context['entry']
        self.assertEqual((shown.description, shown.amount), ('Gaff tape', Decimal('-120.00')))
        # The file came with a save that didn't happen, so nothing is attached and there is no link to it.
        self.assertNotContains(page, 'lnl-file-kept')


class ImportBannerTests(FinanceViewTestCase):

    def test_workday_categories_past_the_eighth_are_counted(self):
        """ The banner named eight and said nothing of the rest, as if those were all. """
        self.grant('view_subledger', 'import_workdaytransaction')
        rows = ['Accounting Date,Credit Minus Debit,Operational Transaction,Spend Category']
        rows += ['09/15/2025,-5.00,OT-U%s,Oddments %s' % (n, n) for n in range(10)]
        self.client.post(reverse('finance:upload'),
                         {'csv_file': SimpleUploadedFile('export.csv', '\n'.join(rows).encode())})
        page = self.client.post(reverse('finance:upload-confirm'), follow=True)
        said = [str(message) for message in page.context['messages'] if 'No spend category rule' in str(message)]
        self.assertEqual(len(said), 1, page.context['messages'])
        self.assertIn('under Spend category suggestion rules in the admin', said[0])  # the name the admin shows
        self.assertEqual(said[0].count('(1 line)'), 8)
        self.assertTrue(said[0].endswith('and 2 more'), said[0])


class NothingToEncumberTests(KeepInStepTestCase):
    """
    A later report whose lines are all encumbered has nothing to tick, but its
    invoice numbers are what match the bills in the queue, so it can be saved.
    """

    def test_the_report_is_saved_and_its_bill_is_matched(self):
        bill = self.journal_line('Supplier Invoice: 26100900-SINV', '-1100.00', MEMO)
        self.assertIsNone(guarding_match(bill))
        page = self.review(with_row(road_case(invoiced=1100, remaining=0,
                                              invoices='Supplier Invoice: 26100900-SINV  - 1100')))
        self.assertEqual([group for group in page.context['review'].groups if group.ticked], [])
        self.assertContains(page, '<span id="fin-po-label">Save the purchase orders</span>', html=True)
        self.assertNotContains(page, 'Encumber $0')

        self.client.post(reverse('finance:po-review'), self.page_values(page))
        match = guarding_match(WorkdayTransaction.objects.get(pk=bill.pk))
        self.assertEqual((match.po_line, match.encumbered), (self.case.po_line, Decimal('1100.00')))

    def test_a_report_with_lines_ticked_still_says_how_much(self):
        page = self.review(with_row(road_case(1200)))
        self.assertContains(page, '<span id="fin-po-label">Apply 1 change</span>', html=True)


class ScriptTests(SimpleTestCase):
    """ What the pages' scripts must keep doing, read from their source: no test here runs a browser. """

    def script(self, name):
        with io.open(finders.find('js/' + name), encoding='utf-8') as source:
            return source.read()

    def test_the_review_button_is_never_switched_off(self):
        """ Switched off with nothing ticked, a report of lines already encumbered could not be saved. """
        text = self.script('po_review.js')
        self.assertIn("if (!sum && !changes) { return 'Save the purchase orders'; }", text)
        self.assertNotIn("prop('disabled', !sum", text)

    def test_a_source_with_no_fund_of_its_own_gives_the_filled_in_fund_back(self):
        """ Picking Donations after SGA Budget puts the account's own fund back in the box, not an empty one. """
        text = self.script('routing.js')
        self.assertIn("attr('data-credits-fund') || f.fund.data('fin-own-fund') || ''", text)
        # Kept only when the fund didn't come from a source filled in beside it.
        kept = text.index("f.fund.data('fin-own-fund', f.fund.attr('data-fin-inherited'))")
        self.assertIn("if (!$source.find('option:selected').attr('data-credits-fund')) {", text[kept - 120:kept])

    def test_settling_a_row_takes_it_off_the_total_too(self):
        text = self.script('queue.js')
        # Only a settled line leaves the queue: see SavedWithoutSettlingTests.
        self.assertIn('if (data.settled) { updateCounts($row, -1); }', text)
        self.assertIn('if (settled) { updateCounts($row, 1); }', text)
        self.assertIn('id="fin-queue-total"', get_template('finance/queue.html').template.source)
        self.assertIn("$('#fin-queue-total')", text)

    def test_a_row_partly_matched_says_what_its_button_would_settle(self):
        """ The button named the whole line after an encumbrance had covered part of it. """
        text = self.script('queue.js')
        self.assertIn('setLeft($row, data.unallocated);', text)
        self.assertIn("setLeft($row, $row.find('.fin-queue-amount').text());", text)  # Undo takes every entry off
        # The tag from when the page was drawn goes, or it says another figure beside the button.
        self.assertIn("$row.find('.fin-queue-left').remove();", text)
        self.assertIn('fin-queue-left', get_template('finance/queue.html').template.source)
