"""
Purchase orders and encumbrances at their edges: a bill at the very limit of what an encumbrance stretches to, a
match undone and made again, shares that must add up to the cent, and cells of the report nobody could keep.

The data is invented.
"""
import datetime
import io
import random
import time
from decimal import Decimal

from django.db.models import QuerySet
from django.urls import reverse

from finance import suggestions
from finance.activity import _allocate
from finance.encumbrances import draw_whole_encumbrance
from finance.models import (FiscalYearClose, FRLineItem, ParsedTransaction, PurchaseOrder, PurchaseOrderLine,
                            TransactionStatus, WorkdayTransaction, fiscal_year_for, money)
from finance.purchase_orders import (PO_LINE_KEY, POLineIndex, build_review, encumbrance_date, ledger_charges,
                                     over_order_warning, read_purchase_orders, save_purchase_orders, suggest_po_refund_target,
                                     workday_status)
from finance.tests.test_po_keep_in_step import KeepInStepTestCase, with_row
from finance.tests.test_po_queue import POQueueTestCase
from finance.tests.test_purchase_orders import ROWS, PurchaseOrderTestCase, report, row
from finance.tests.util import fund


#: How far an encumbrance stretches over a larger bill, as a fraction of the bill, under either of its names.
STRETCH = getattr(suggestions, 'ENCUMBRANCE_STRETCH', suggestions.ENCUMBRANCE_CLOSE_ENOUGH)


class StretchLimitTests(POQueueTestCase):
    """
    A $100.00 bill for a PO line encumbered at exactly the least that stretches to it, split $25.01 and the rest.
    """

    def setUp(self):
        super().setUp()
        self.held = Decimal('100.00') * (1 - STRETCH)
        self.open.amount = Decimal('-25.01')
        self.open.save()
        self.encumber(Decimal('25.01') - self.held, slug='legacy')

    def shares(self, bill):
        return {entry.fund_source.slug: entry.amount for entry in bill.slices.all()}

    def test_a_bill_at_the_limit_is_divided_whole_between_a_split_line(self):
        """ Each line takes its share, rounded to the cent, and none of the bill is left in the queue. """
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-100.00')
        response = self.match(bill).json()
        first = money(Decimal('100.00') * Decimal('25.01') / self.held)
        self.assertEqual(self.shares(bill), {'sga_fr': -first, 'legacy': first - Decimal('100.00')})
        self.assertEqual(response['unallocated'], '0.00')
        self.assertEqual(self.encumbered(), Decimal('0.00'))
        self.assertTrue(response['warning'])

    def test_past_the_limit_each_line_is_taken_and_the_rest_is_left(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-100.05')
        response = self.match(bill).json()
        self.assertEqual(self.shares(bill), {'sga_fr': Decimal('-25.01'), 'legacy': Decimal('25.01') - self.held})
        self.assertEqual(response['unallocated'], str(money(self.held - Decimal('100.05'))))


class ThirdsTests(POQueueTestCase):

    def test_the_shares_of_a_bill_always_add_up_to_it(self):
        """ Thirds of a cent: three lines of $10.00 and a $20.00 bill come to $20.00, not $19.99 or $20.01. """
        self.open.amount = Decimal('-10.00')
        self.open.save()
        self.encumber('-10.00', slug='legacy')
        self.encumber('-10.00', slug='legacy')
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-20.00')
        self.match(bill)
        drawn = [entry.amount for entry in bill.slices.order_by('pk')]
        self.assertEqual(sum(drawn), Decimal('-20.00'))
        self.assertEqual(self.encumbered(), Decimal('10.00'))


class UndoAndAgainTests(POQueueTestCase):

    def undo(self, txn):
        return self.client.post(reverse('finance:unreconcile', args=[txn.pk]),
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()

    def test_a_stretched_match_undone_and_made_again_holds_what_was_encumbered(self):
        """ $50.00 encumbered, a $55.00 bill: undone, $50.00 is encumbered again, however many times. """
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-55.00')
        for _ in range(3):
            self.assertTrue(self.match(bill).json()['ok'])
            entry = bill.slices.get()
            self.assertEqual((entry.amount, entry.held_before_match), (Decimal('-55.00'), Decimal('-50.00')))
            self.assertEqual(self.encumbered(), Decimal('0.00'))
            self.undo(bill)
            self.assertEqual(self.encumbered(), Decimal('50.00'))
            self.assertFalse(bill.slices.exists())
        back = ParsedTransaction.objects.get(po_line=self.po_line, parent_transaction__isnull=True)
        self.assertEqual((back.pk, back.status, back.held_before_match),
                         (self.open.pk, TransactionStatus.PENDING, None))

    def test_undoing_twice_changes_nothing_the_second_time(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-30.00')
        self.match(bill)
        self.undo(bill)
        again = self.undo(bill)
        self.assertIn('had no entries', again['message'])
        self.assertEqual(self.encumbered(), Decimal('50.00'))
        self.assertEqual(ParsedTransaction.objects.filter(po_line=self.po_line,
                                                          parent_transaction__isnull=True).count(), 1)

    def test_a_part_drawn_and_undone_goes_back_on_its_line(self):
        """ $30.00 of $50.00, then $20.00 that finishes it; undone in the other order, one line holds $50.00. """
        first = self.journal_line('Supplier Invoice: 2-SINV', '-30.00')
        second = self.journal_line('Supplier Invoice: 4-SINV', '-20.00')
        self.match(first)
        self.match(second)
        self.assertEqual(self.encumbered(), Decimal('0.00'))
        self.undo(second)
        self.assertEqual(self.encumbered(), Decimal('20.00'))
        self.undo(first)
        self.assertEqual(self.encumbered(), Decimal('50.00'))
        self.assertEqual(ParsedTransaction.objects.filter(po_line=self.po_line,
                                                          parent_transaction__isnull=True).count(), 1)


    def test_two_credits_on_one_bill_give_back_no_more_than_it_drew(self):
        """ A $60.00 bill stretched over $50.00: credits of $40.00 and $20.00 put $50.00 back, not $60.00. """
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-60.00')
        self.match(bill)
        for reference, amount, held in (('3-SINV', '40.00', '40.00'), ('5-SINV', '20.00', '50.00')):
            credit = self.journal_line('Supplier Invoice Adjustment: ' + reference, amount)
            self.assertTrue(self.settle_as_refund(credit, bill.slices.get()).json()['ok'])
            self.assertEqual(self.encumbered(), Decimal(held))

    def test_a_credit_undone_comes_off_its_line_charged_elsewhere_since(self):
        bill, credit = (self.journal_line('Supplier Invoice: 2-SINV', '-50.00'),
                        self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00'))
        self.match(bill)
        self.settle_as_refund(credit, bill.slices.get())
        self.assertEqual(self.encumbered(), Decimal('50.00'))
        line = self.header.open_lines().get()
        line.fund_source, line.fr_line_target = fund('legacy'), None
        line.save()
        self.undo(credit)
        self.assertEqual(self.encumbered(), Decimal('0.00'))

    def test_a_credit_is_offered_the_purchase_of_exactly_its_amount(self):
        """ Not the newer, larger one it would fit in too. """
        bills = [self.journal_line('Supplier Invoice: 2-SINV', '-50.00'),
                 self.journal_line('Supplier Invoice: 4-SINV', '-90.00', date=datetime.date(2026, 10, 9))]
        entries = [ParsedTransaction.objects.create(
            parent_transaction=bill, amount=bill.net_amount, effective_date=bill.accounting_date, **self.routing())
            for bill in bills]
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00', date=datetime.date(2026, 10, 12))
        self.assertEqual(suggest_po_refund_target(credit).value, entries[0].pk)

    def test_an_encumbrance_on_two_funds_pays_each_its_own_part(self):
        """ $480.00 and $20.00 against one $500.00 charge: the first doesn't stretch over the second's. """
        lines = [self.open, self.encumber('-20.00', slug='legacy')]
        ParsedTransaction.objects.filter(pk=self.open.pk).update(amount=Decimal('-480.00'))
        self.open.refresh_from_db()
        drawn = draw_whole_encumbrance(lines, self.journal_line('Supplier Invoice: 2-SINV', '-500.00'), self.user)
        self.assertEqual([(amount, closed) for _, amount, closed in drawn],
                         [(Decimal('-480.00'), True), (Decimal('-20.00'), True)])

    def test_money_put_back_goes_to_the_line_of_its_own_sga_line(self):
        """ An order split between two SGA lines on one fund: undone, each has what it had. """
        frames = FRLineItem.objects.create(funding_request=self.request, name='Frames', amount_awarded=Decimal('500.00'))
        self.open.delete()
        for line, amount in ((frames, '-30.00'), (self.lenses, '-20.00')):
            entry = self.encumber(amount)
            entry.fr_line_target = line
            entry.save()
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-10.00')
        self.match(bill)
        self.undo(bill)
        self.assertEqual({entry.fr_line_target: entry.amount for entry in self.header.open_lines()},
                         {frames: Decimal('-30.00'), self.lenses: Decimal('-20.00')})


class SharesTests(PurchaseOrderTestCase):

    def test_shares_add_up_to_the_cent_whatever_the_sizes(self):
        """ What a change in Workday gives a split line, and a bill its lines: never a cent made or lost. """
        chooser = random.Random(6)
        for _ in range(500):
            weights = [Decimal(chooser.randint(0, 500000)) / 100 for _ in range(chooser.randint(1, 6))]
            total = Decimal(chooser.randint(0, 900000)) / 100
            parts = _allocate(total, weights)
            if any(weights):
                self.assertEqual(sum(parts), total, (total, weights))
            self.assertTrue(all(part >= 0 for part in parts), (total, weights))
            self.assertTrue(all(part == part.quantize(Decimal('0.01')) for part in parts))


class UnreadableCellTests(PurchaseOrderTestCase):

    def read(self, rows):
        return read_purchase_orders(io.BytesIO(report(rows)), 'po.xlsx')

    def test_a_very_long_po_line_cell_is_refused_at_once(self):
        """ A pasted paragraph where the PO Line goes: said to be unreadable, without the page hanging on it. """
        cell = 'a' + ' ' * 50000 + 'b'
        started = time.perf_counter()
        self.assertIsNone(PO_LINE_KEY.match(cell))
        self.assertLess(time.perf_counter() - started, 2)

    def test_the_po_line_is_read_as_before(self):
        for cell, expected in (('26100578-PO - Line 2', ('26100578-PO', '2')),
                               ('  26100578-PO-line 12 ', ('26100578-PO', '12')),
                               ('A - B - LINE  3', ('A - B', '3')),
                               ('X - line 1 - line 2', ('X - line 1', '2')),
                               ('- line 1', None), ('26100578-PO', None), ('PO - Line', None), ('', None)):
            found = PO_LINE_KEY.match(cell)
            self.assertEqual(found and (found.group('po'), found.group('line')), expected, cell)

    def test_a_line_number_or_amount_too_large_to_keep_is_an_error_row(self):
        good = row('26100001-PO', 1, 'Speaker road case, Road Case, (F.27.82)', 1000)
        huge_line = row('26100001-PO', 2, 'Workbox, Cases, Legacy', 500)
        huge_line[1] = '26100001-PO - Line 99999999999999999999'
        huge_money = row('26100001-PO', 3, 'Workbox, Cases, Legacy', 500)
        huge_money[15] = 123456789012345
        long_digits = row('26100001-PO', 4, 'Workbox, Cases, Legacy', 500)
        long_digits[11] = '9' * 40
        huge_total = row('26100001-PO', 5, 'Workbox, Cases, Legacy', 500)
        huge_total[0] = 123456789012345
        po_file = self.read([good, huge_line, huge_money, long_digits, huge_total])
        # Forty digits where the goods go are no figure at all, and the line is read by its obligation, as one
        # with that cell blank is.
        self.assertEqual(list(po_file.lines), [('26100001-PO', 1), ('26100001-PO', 4)])
        self.assertEqual([message[:24] for _, message in po_file.errors],
                         ['Could not read the PO Li', '26100001-PO - Line 3 has', '26100001-PO - Line 5 has'])
        # What is left is proposed and can be kept.
        self.assertEqual([group.total for group in build_review(po_file).groups],
                         [Decimal('1000.00'), Decimal('500.00')])
        saved = save_purchase_orders(po_file)
        for line in saved.values():
            line.refresh_from_db()
        self.assertEqual([line.obligation for line in saved.values()], [Decimal('1000.00'), Decimal('500.00')])


class DatedAtTheYearEndTests(PurchaseOrderTestCase):

    def test_june_30_and_july_1_orders_are_encumbered_in_their_own_years(self):
        rows = [row('26100001-PO', 1, 'Speaker road case, Road Case, (F.27.82)', 1000,
                    date=datetime.datetime(2026, 6, 30)),
                row('26100002-PO', 1, 'Speaker road case, Road Case, (F.27.82)', 1000,
                    date=datetime.datetime(2026, 7, 1))]
        po_file = self.read(rows)
        days = [encumbrance_date(order) for order in po_file.orders.values()]
        self.assertEqual(days, [datetime.date(2026, 6, 30), datetime.date(2026, 7, 1)])
        self.assertEqual([fiscal_year_for(day) for day in days], [2026, 2027])

    def test_an_order_from_two_closed_years_ago_is_dated_in_the_first_open_one(self):
        for year in (2026, 2027):
            FiscalYearClose.objects.create(fiscal_year=year)
        order = PurchaseOrder(number='26100001-PO', document_date=datetime.date(2026, 6, 30))
        self.assertEqual(encumbrance_date(order), datetime.date(2027, 7, 1))

    def read(self, rows):
        return read_purchase_orders(io.BytesIO(report(rows)), 'po.xlsx')


class OneInvoiceOnTwoAlikeLinesTests(PurchaseOrderTestCase):

    def test_a_charge_goes_to_the_line_billed_nearest_its_amount(self):
        """ Two lines with one memo, $100.00 and $300.00 of one invoice, and the $300.00 posted first. """
        memo, invoice = 'Cable, Consumables, (F.27.82)', 'Supplier Invoice: 26101000-SINV'
        large, small = self.journal_line(invoice, '-300.00', memo), self.journal_line(invoice, '-100.00', memo)
        rows = [row('26100020-PO', number, memo, billed, invoiced=billed, invoices='%s  - %s' % (invoice, billed))
                for number, billed in ((1, 100), (2, 300))]
        po_file = read_purchase_orders(io.BytesIO(report(rows)), 'po.xlsx')
        self.assertEqual(ledger_charges(po_file.lines),
                         {('26100020-PO', 1): [small], ('26100020-PO', 2): [large]})


class LineGoneFromTheReportTests(KeepInStepTestCase):

    def test_an_encumbered_line_gone_from_an_order_still_listed_is_named(self):
        """ Workday drops line 1 and keeps line 2: line 1's money is as stranded as a missing order's. """
        rest = [values for values in ROWS if values[1] != '26100001-PO - Line 1']
        self.assertEqual(len(rest), len(ROWS) - 1)
        page = self.review(rest)
        self.assertEqual([(str(order), held) for order, held, header in page.context['review'].missing],
                         [('26100001-PO \u00b7 line 1', Decimal('1100.00'))])
        self.assertContains(page, '26100001-PO \u00b7 line 1')


class UntickedChangeTests(KeepInStepTestCase):
    """ $1,100.00 encumbered, and Workday cuts the line to $900.00. """

    MEMO = 'Speaker road case, Road Case, (F.27.82)'

    def rows(self, extended=800, **values):
        return with_row(row('26100001-PO', 1, self.MEMO, extended, freight=100, **values))

    def save(self, page, tick):
        data = self.page_values(page)
        data.pop(self.group(page).tick_name, None)
        if tick:
            data[self.group(page).tick_name] = '1'
        self.client.post(reverse('finance:po-review'), data)
        self.case.refresh_from_db()
        self.case.po_line.refresh_from_db()

    def leave_the_cut(self):
        page = self.review(self.rows())
        self.assertTrue(self.group(page).ticked)
        self.save(page, tick=False)

    def hold(self, amount):
        self.case.amount = -Decimal(amount)
        self.case.save()

    def test_a_cut_left_unticked_is_offered_again_and_not_ticked(self):
        """ Saved without it, the change isn't lost; and pressing the button again doesn't undo the answer. """
        self.leave_the_cut()
        for _ in range(2):
            page = self.review(self.rows())
            self.assertEqual((self.group(page).becomes, self.group(page).ticked), (Decimal('900.00'), False))
            self.save(page, tick=False)
        self.assertEqual(self.case.amount, Decimal('-1100.00'))
        self.save(self.review(self.rows()), tick=True)
        self.assertEqual(self.case.amount, Decimal('-900.00'))
        self.assertIsNone(self.group(self.review(self.rows())))

    def test_the_encumbrance_page_shows_what_workday_says_meanwhile(self):
        self.leave_the_cut()
        status = workday_status(self.case.encumbrance)
        self.assertEqual((status['ordered'], status['held']), (Decimal('900.00'), Decimal('1100.00')))
        self.journal_line('Supplier Invoice: 26100900-SINV', '-950.00', self.MEMO)
        self.apply(self.rows(invoiced=950, invoices='Supplier Invoice: 26100900-SINV  - 950'))
        self.assertIn('is now charged $50.00 more than ordered',
                      over_order_warning(PurchaseOrderLine.objects.get(pk=self.case.po_line_id)))

    def test_an_amount_set_by_hand_after_it_stands(self):
        """ $950.00, on purpose: the cut to $900.00 is still offered, but nothing takes it by itself. """
        self.leave_the_cut()
        self.hold('950.00')
        page = self.review(self.rows())
        self.assertEqual((self.group(page).becomes, self.group(page).ticked), (Decimal('900.00'), False))

    def test_a_cut_made_by_hand_is_not_taken_twice(self):
        """ Set to $900.00 by hand, with a $300.00 bill in the queue still to be drawn from it. """
        self.leave_the_cut()
        self.hold('900.00')
        self.journal_line('Supplier Invoice: 26100900-SINV', '-300.00', self.MEMO)
        billed = self.rows(invoiced=300, invoices='Supplier Invoice: 26100900-SINV  - 300')
        self.assertIsNone(self.group(self.review(billed)))
        self.apply(billed)
        self.case.refresh_from_db()
        self.assertEqual(self.case.amount, Decimal('-900.00'))

    def test_a_cut_workday_takes_back_changes_nothing(self):
        self.leave_the_cut()
        self.assertIsNone(self.group(self.review(self.rows(extended=1000))))

    def test_once_charged_in_full_it_is_released_only_if_workday_agrees(self):
        """ Workday still shows $50.00 to come, so releasing it is the Treasurer's to tick, as without the cut. """
        self.leave_the_cut()
        bill = self.journal_line('Supplier Invoice: 26100900-SINV', '-900.00', self.MEMO)
        ParsedTransaction.objects.create(
            parent_transaction=bill, amount=bill.net_amount, effective_date=bill.accounting_date,
            fund_source=self.case.fund_source, fr_line_target=self.case.fr_line_target,
            lnl_spend_category=self.case.lnl_spend_category)
        group = self.group(self.review(self.rows(invoiced=900, remaining=50,
                                                 invoices='Supplier Invoice: 26100900-SINV  - 900')))
        self.assertEqual((group.becomes, group.ticked), (Decimal('0.00'), False))

    def test_one_set_too_low_by_hand_is_topped_up_as_any_other(self):
        self.leave_the_cut()
        self.hold('850.00')
        group = self.group(self.review(self.rows()))
        self.assertEqual((group.becomes, group.ticked), (Decimal('900.00'), True))


class LeftOutThenCutTests(KeepInStepTestCase):

    def test_a_bill_left_out_of_the_encumbrance_still_is_after_a_cut_nobody_made(self):
        """ $200.00 encumbered beside a $100.00 bill, and a cut from $300.00 to $250.00 left unticked. """
        memo = 'Lamps, Consumables, (F.27.82)'
        rows = with_row(row('26100002-PO', 1, memo, 250, invoiced=100, supplier='Bolt Supply',
                            invoices='Supplier Invoice: 26100500-SINV  - 100'))
        page = self.review(rows)
        data = self.page_values(page)
        del data[self.group(page, '26100002-PO').tick_name]
        self.client.post(reverse('finance:po-review'), data)
        first = WorkdayTransaction.objects.get(operational_transaction='Supplier Invoice: 26100500-SINV')
        self.assertTrue(POLineIndex.for_transaction(first).match(first).left_out)


class ImpossibleOrderDateTests(PurchaseOrderTestCase):

    def test_an_order_dated_in_no_real_year_is_an_error_row(self):
        """ Kept, no fiscal year could be worked out for its encumbrance, and the page would be a server error. """
        rows = [row('26100001-PO', 1, 'Speaker road case, Road Case, (F.27.82)', 1000, date=day)
                for day in ('01/01/0001', '12/31/9999')]
        rows.append(row('26100002-PO', 1, 'Speaker road case, Road Case, (F.27.82)', 1000, date='10/01/2026'))
        po_file = read_purchase_orders(io.BytesIO(report(rows)), 'po.xlsx')
        self.assertEqual([message for _, message in po_file.errors],
                         ['26100001-PO - Line 1 has a Document Date in the year 1.',
                          '26100001-PO - Line 1 has a Document Date in the year 9999.'])
        self.assertEqual([group.order.number for group in build_review(po_file).groups], ['26100002-PO'])


class ImportedBeforeItWasEncumberedTests(KeepInStepTestCase):
    """
    A $300.00 order line with a $100.00 bill already imported, not settled, when the report was applied: only the
    $200.00 still to come is encumbered, so that bill must not be drawn from it.
    """

    MEMO = 'Lamps, Consumables, (F.27.82)'

    def setUp(self):
        super().setUp()
        self.grant('settle_subledger')
        self.first = WorkdayTransaction.objects.get(operational_transaction='Supplier Invoice: 26100500-SINV')

    def lamps(self):
        return -sum(entry.amount for entry in ParsedTransaction.objects.filter(
            po_line__purchase_order__number='26100002-PO', parent_transaction__isnull=True))

    def second_bill(self):
        """ The next bill, listed on the line by a newer report. """
        bill = self.journal_line('Supplier Invoice: 26100502-SINV', '-200.00', self.MEMO)
        self.apply(with_row(row('26100002-PO', 1, self.MEMO, 300, invoiced=300, supplier='Bolt Supply', remaining=0,
                                invoices='Supplier Invoice: 26100500-SINV  - 100\n\n'
                                         'Supplier Invoice: 26100502-SINV  - 200')))
        return bill

    def queue(self):
        page = self.client.get(reverse('finance:queue') + '?fy=2027')
        return page, {line['txn'].pk: line for line in page.context['rows']}

    def match_all(self, *bills):
        self.client.post(reverse('finance:bulk-match-purchase-orders'), {'selected': ','.join(str(bill.pk) for bill in bills)})

    def test_the_queue_does_not_choose_the_encumbrance_for_it(self):
        self.assertEqual(self.lamps(), Decimal('200.00'))
        page, rows = self.queue()
        shown = rows[self.first.pk]
        self.assertFalse(shown['guarded'])
        self.assertFalse(any(option.get('selected') or option['close'] for option in shown['encumbrances']))
        self.assertIn('Settle it below', shown['po_match'].caption)
        self.assertNotIn(self.first, [txn for txn, _ in page.context['po_ready']])

    def test_matching_everything_leaves_what_is_still_to_come_encumbered(self):
        self.match_all(self.first)
        self.assertEqual(self.lamps(), Decimal('200.00'))
        self.assertFalse(self.first.slices.exists())

    def test_a_bill_that_arrives_later_is_drawn_from_it(self):
        second = self.second_bill()
        page, rows = self.queue()
        self.assertEqual((rows[self.first.pk]['guarded'], rows[second.pk]['guarded']), (False, True))
        self.match_all(self.first, second)
        self.assertEqual(self.lamps(), Decimal('0.00'))
        self.assertEqual([entry.amount for entry in second.slices.all()], [Decimal('-200.00')])

    def test_undone_after_being_matched_by_hand_it_is_still_left_out(self):
        """ Chosen in the picker all the same, then undone: back to $200.00 encumbered and nothing chosen. """
        entry = ParsedTransaction.objects.get(po_line__purchase_order__number='26100002-PO')
        self.client.post(reverse('finance:match-encumbrance', args=[self.first.pk]),
                         {'encumbrance': 'po-%s' % entry.po_line_id})
        self.assertEqual(self.lamps(), Decimal('100.00'))
        self.client.post(reverse('finance:unreconcile', args=[self.first.pk]))
        self.assertEqual(self.lamps(), Decimal('200.00'))
        self.assertFalse(self.queue()[1][self.first.pk]['guarded'])

    def test_a_bill_the_report_had_not_listed_yet_is_drawn_from_it(self):
        """ Imported first too, but the $1,100.00 encumbered was for all of the line, this bill included. """
        bill = self.journal_line('Supplier Invoice: 26100900-SINV', '-400.00',
                                 'Speaker road case, Road Case, (F.27.82)')
        QuerySet(WorkdayTransaction).filter(pk=bill.pk).update(imported_on=self.first.imported_on)
        self.apply(with_row(row('26100001-PO', 1, 'Speaker road case, Road Case, (F.27.82)', 1000, freight=100,
                                invoiced=400, invoices='Supplier Invoice: 26100900-SINV  - 400')))
        page, rows = self.queue()
        self.assertTrue(rows[bill.pk]['guarded'])

    def road_case_bills(self, *amounts):
        """ Bills for the $1,100.00 road case, encumbered in full before any was imported, all listed by the report. """
        memo, bills, listed = 'Speaker road case, Road Case, (F.27.82)', [], []
        for number, amount in enumerate(amounts, start=26100901):
            kind = 'Supplier Invoice' if amount > 0 else 'Supplier Invoice Adjustment'
            bills.append(self.journal_line('%s: %s-SINV' % (kind, number), -amount, memo))
            listed.append('%s: %s-SINV  - %s' % (kind, number, amount))
        self.apply(with_row(row('26100001-PO', 1, memo, 1000, freight=100, invoiced=sum(amounts),
                                invoices='\n\n'.join(listed))))
        return bills

    def road_case_lines(self):
        return ParsedTransaction.objects.filter(po_line__purchase_order__number='26100001-PO',
                                                parent_transaction__isnull=True)

    def test_a_match_undone_after_the_rest_was_released_is_chosen_again(self):
        """ The $400.00 goes back as a line of its own, for money encumbered before the bill was imported. """
        bill, = self.road_case_bills(400)
        self.match_all(bill)
        self.road_case_lines().get().delete()
        self.client.post(reverse('finance:unreconcile', args=[bill.pk]))
        self.assertEqual(self.road_case_lines().get().amount, Decimal('-400.00'))
        self.assertTrue(self.queue()[1][bill.pk]['guarded'])

    def test_a_bill_imported_with_the_credit_that_put_the_money_back_is_chosen(self):
        """ Lowered by hand to $500.00, billed, credited, and billed again for less, all in one import. """
        self.road_case_lines().update(amount=Decimal('-500.00'))
        wrong, credit, again = self.road_case_bills(500, -500, 300)
        self.match_all(wrong)
        self.client.post(reverse('finance:reconcile', args=[credit.pk]),
                         {'txn%s-refund_of' % credit.pk: wrong.slices.get().pk})
        self.assertEqual(self.road_case_lines().get().amount, Decimal('-500.00'))
        self.assertTrue(self.queue()[1][again.pk]['guarded'])

    def test_undoing_a_later_bill_does_not_choose_the_one_left_out(self):
        """ $80.00 and $120.00 used up the $200.00 encumbered; the $80.00 put back is still not for the first bill. """
        later = [self.journal_line('Supplier Invoice: 2610050%s-SINV' % number, amount, self.MEMO)
                 for number, amount in ((2, '-80.00'), (3, '-120.00'))]
        self.apply(with_row(row('26100002-PO', 1, self.MEMO, 300, invoiced=300, supplier='Bolt Supply', remaining=0,
                                invoices='Supplier Invoice: 26100500-SINV  - 100\n\n'
                                         'Supplier Invoice: 26100502-SINV  - 80\n\n'
                                         'Supplier Invoice: 26100503-SINV  - 120')))
        self.match_all(*later)
        self.assertEqual(self.lamps(), Decimal('0.00'))
        self.client.post(reverse('finance:unreconcile', args=[later[0].pk]))
        self.assertEqual(self.lamps(), Decimal('80.00'))
        rows = self.queue()[1]
        self.assertEqual((rows[self.first.pk]['guarded'], rows[later[0].pk]['guarded']), (False, True))


class DividedByHandTests(KeepInStepTestCase):
    """ The $1,100.00 road case's encumbrance divided between funds on its own page. """

    def divide(self, kept, *added, **changes):
        """ The page saved with ``kept`` on the road case's line and a new line of each amount ``added``. """
        data = {'description': self.case.encumbrance.description, 'lines-INITIAL_FORMS': '0'}
        lines = list(self.case.encumbrance.open_lines())
        for index, line in enumerate(lines):
            data.update({'lines-%d-id' % index: line.pk, 'lines-%d-amount' % index: abs(line.amount),
                         'lines-%d-fund_source' % index: line.fund_source_id,
                         'lines-%d-fr_line_target' % index: line.fr_line_target_id or '',
                         'lines-%d-lnl_spend_category' % index: line.lnl_spend_category_id})
            if line.pk == self.case.pk:
                data['lines-%d-amount' % index] = kept
        for index, amount in enumerate(added, len(lines)):
            data.update({'lines-%d-amount' % index: amount, 'lines-%d-fund_source' % index: fund('legacy').pk,
                         'lines-%d-lnl_spend_category' % index: self.case.lnl_spend_category_id})
        data.update({'lines-INITIAL_FORMS': len(lines), 'lines-TOTAL_FORMS': len(lines) + len(added)}, **changes)
        response = self.client.post(reverse('finance:encumbrance-edit', args=[self.case.encumbrance_id]), data)
        self.assertEqual(response.status_code, 302)

    def held(self):
        return sorted(-line.amount for line in ParsedTransaction.objects.filter(
            po_line=self.case.po_line, parent_transaction__isnull=True))

    def test_the_parts_are_all_the_orders(self):
        self.divide('700.00', '400.00')
        self.assertEqual(self.held(), [Decimal('400.00'), Decimal('700.00')])
        # The next upload finds the whole order encumbered, so proposes nothing.
        self.assertIsNone(self.group(self.review()))

    def test_a_charge_is_divided_the_same_way(self):
        self.divide('660.00', '440.00')
        bill = self.journal_line('Supplier Invoice: 26100701-SINV', '-550.00', self.case.po_line.memo)
        self.client.post(reverse('finance:match-encumbrance', args=[bill.pk]),
                         {'encumbrance': 'po-%d' % self.case.po_line_id})
        self.assertEqual(sorted(-entry.amount for entry in bill.slices.all()), [Decimal('220.00'), Decimal('330.00')])
        self.assertEqual(self.held(), [Decimal('220.00'), Decimal('330.00')])

    def test_a_line_added_for_something_else_is_not(self):
        self.divide('1100.00', '50.00')
        self.assertEqual(self.held(), [Decimal('1100.00')])
        self.divide('1000.00', '150.00')
        self.assertEqual(self.held(), [Decimal('1000.00')])
