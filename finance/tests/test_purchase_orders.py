"""
Encumbrances from Workday's Purchase Order Status report.

Built on an invented report in the real one's shape: a super-header row above
the header, a line repeated once per invoice, freight spread onto lines, an
invoice credited back, a closed PO, a line already charged in full, a memo
that disagrees with Workday's Tracking, an unknown org code, and a 315-AG line.
"""
import datetime
import io
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook
from watson.search import search_context_manager

from finance.importers import JOURNAL, PURCHASE_ORDERS, export_kind
from finance.models import (Encumbrance, FiscalYearClose, FRLineItem, FundingRequest,
                            ParsedTransaction, PurchaseOrder, PurchaseOrderLine, TransactionStatus,
                            WorkdayTransaction)
from finance.purchase_orders import (ADOPT, CREDITED, NEEDS_YOU, NEW, build_review,
                                     encumbrance_date, read_purchase_orders)
from finance.tests.test_views import CSV_HEADER, CSV_ROW, FinanceViewTestCase
from finance.tests.util import category, clear_caches, encumbrance, fund

HEADER = ['Total PO Amount', 'PO Line', 'Purchase Order', 'Item Description', 'PO Status',
          'PO Line Receipt Status', 'Document Date', 'Requester', 'Supplier', 'Supplier Invoice Line',
          'Document Payment Status', 'Extended Amount', 'Freight Amount', 'Tax Amount', 'Other Charges',
          'Obligation Amount', 'Invoiced PO Amount', 'Obligation Amount Remaining', 'Line Memo',
          'Spend Category', 'Worktags']

SGA = ('Cost Center: 1125-CC Student Clubs\n\nFund: 810-FD Agency\n\n'
       'Student Organization: 226-AG Lens & Light Club\n\nTracking: SGA Funding Request')
LEGACY = SGA.replace('SGA Funding Request', 'Student Org Legacy Funds')


def row(po, line, memo, extended, freight=0, invoiced=0, remaining=None, invoices='', status='Issued',
        supplier='Acme Cases', date=datetime.datetime(2026, 10, 1), worktags=SGA, item='Thing'):
    obligation = extended + freight
    remaining = obligation - invoiced if remaining is None else remaining
    return [obligation, '%s - Line %s' % (po, line), po, item, status, 'Pending', date, 'A Requester',
            supplier, invoices, 'Paid' if invoices else None, extended, freight, 0, 0, obligation,
            invoiced, remaining, memo, 'Supplies', worktags]


ROWS = [
    # New: freight is encumbered with the goods.
    row('26100001-PO', 1, 'Speaker road case, Road Case, (F.27.82)', 1000, freight=100),
    # New, on Legacy from the memo though Workday's Tracking says SGA.
    row('26100001-PO', 2, 'Workbox, Cases, Legacy', 500, freight=50),
    # Part charged already, and repeated once per invoice; Consumables has $150 left.
    row('26100002-PO', 1, 'Lamps, Consumables, (F.27.82)', 300, invoiced=100, supplier='Bolt Supply',
        invoices='Supplier Invoice: 26100500-SINV  - 100\n\nSupplier Invoice: 26100501-SINV  - 0'),
    row('26100002-PO', 1, 'Lamps, Consumables, (F.27.82)', 300, invoiced=100, supplier='Bolt Supply',
        invoices='Supplier Invoice: 26100500-SINV  - 100\n\nSupplier Invoice: 26100501-SINV  - 0'),
    # Closed: nothing more is coming.
    row('26100003-PO', 1, 'Gaff tape, Consumables, (F.27.82)', 80, status='Closed', remaining=0),
    # Invoiced and credited back, still open in Workday.
    row('26100004-PO', 1, 'Pliers, Consumables, (F.27.82)', 40, invoiced=0, remaining=40,
        invoices='Supplier Invoice: 26100600-SINV  - 40\n\nSupplier Invoice: 26100601-SINV  - -40'),
    # Charged in full in the ledger.
    row('26100005-PO', 1, 'Solder, Consumables, (F.27.82)', 60, invoiced=60, remaining=0,
        invoices='Supplier Invoice: 26100700-SINV  - 60'),
    # An org code lnldb doesn't know.
    row('26100006-PO', 1, 'Mystery widget', 25, supplier='Gizmo Co',
        worktags='Student Organization: 999-AG Somebody Else'),
    # Hand-encumbered already: "Delta chain motor", $3,800 on Legacy.
    row('26100007-PO', 1, 'Chain motor, Capital Expense, Legacy', 3800, freight=400,
        supplier='Delta Motors', date=datetime.datetime(2026, 10, 27), worktags=LEGACY),
    # A Projection line, in 315-AG.
    row('26100008-PO', 1, 'Projector lamp', 200, supplier='Film Supply',
        worktags='Student Organization: 315-AG Projection'),
    # Four lenses: three charged and settled, then one credited back and still in the queue.
    row('26100009-PO', 1, 'Border lenses, Lenses, (F.27.82)', 400, invoiced=200, supplier='Lens Co',
        invoices='Supplier Invoice: 26100800-SINV  - 300\n\nSupplier Invoice Adjustment: 26100801-SINV  - 100'),
]


def report(rows=ROWS):
    """ The report as Workday's Excel export writes it: a super-header row, then the header. """
    book = Workbook()
    sheet = book.active
    sheet.append([''] * 9 + ['Supplier Invoice Line'] + [''] * (len(HEADER) - 10))
    sheet.append(HEADER)
    for values in rows:
        sheet.append(values)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


class PurchaseOrderTestCase(TestCase):

    def setUp(self):
        clear_caches()
        self.request = FundingRequest.objects.create(name='Compact Speakers', reference='F.27.82',
                                                     fiscal_year=2027)
        self.road_case = FRLineItem.objects.create(
            funding_request=self.request, name='Road Case', amount_awarded=Decimal('5000.00'),
            lnl_spend_category=category('consumables'))
        self.consumables = FRLineItem.objects.create(
            funding_request=self.request, name='Consumables', amount_awarded=Decimal('150.00'),
            lnl_spend_category=category('consumables'))
        # The first invoice on 26100002-PO, already imported, and the line charged in full.
        self.journal_line('Supplier Invoice: 26100500-SINV', '-100.00', 'Lamps, Consumables, (F.27.82)')
        self.journal_line('Supplier Invoice: 26100700-SINV', '-60.00', 'Solder, Consumables, (F.27.82)')
        # The lenses: $300 charged and settled to the Lenses line, a $100 credit waiting in the queue.
        self.lenses = FRLineItem.objects.create(
            funding_request=self.request, name='Lenses', amount_awarded=Decimal('400.00'),
            lnl_spend_category=category('consumables'))
        charge = self.journal_line('Supplier Invoice: 26100800-SINV', '-300.00',
                                   'Border lenses, Lenses, (F.27.82)')
        ParsedTransaction.objects.create(
            parent_transaction=charge, amount=Decimal('-300.00'), status=TransactionStatus.SETTLED,
            effective_date=charge.accounting_date, fund_source=fund('sga_fr'), fr_line_target=self.lenses,
            lnl_spend_category=category('consumables'))
        self.journal_line('Supplier Invoice Adjustment: 26100801-SINV', '100.00',
                          'Border lenses, Lenses, (F.27.82)')

    def journal_line(self, reference, amount, memo):
        return WorkdayTransaction.objects.create(
            operational_transaction=reference, accounting_date=datetime.date(2026, 10, 15),
            net_amount=Decimal(amount), supplier='Bolt Supply', memo=memo,
            worktags_json={'journal_line_memo': memo, 'student_organization': '226-AG Lens & Light Club'})

    def hand_encumbrance(self, description='Delta chain motor', amount='-3800.00', fund_slug='legacy'):
        header = encumbrance(description, datetime.date(2026, 10, 20))
        line = ParsedTransaction.objects.create(
            encumbrance=header, amount=Decimal(amount), description=description,
            effective_date=datetime.date(2026, 10, 20), fund_source=fund(fund_slug),
            lnl_spend_category=category('consumables'))
        return line

    def review(self, rows=ROWS):
        return build_review(read_purchase_orders(io.BytesIO(report(rows)), 'po.xlsx'))


class ReadingTests(PurchaseOrderTestCase):

    def test_the_report_is_told_from_a_journal_export(self):
        self.assertEqual(export_kind(io.BytesIO(report()), 'po.xlsx'), PURCHASE_ORDERS)
        csv = io.BytesIO((CSV_HEADER + '\n' + CSV_ROW + '\n').encode('utf-8'))
        self.assertEqual(export_kind(csv, 'journal.csv'), JOURNAL)

    def test_a_line_repeated_once_per_invoice_is_read_once(self):
        po_file = read_purchase_orders(io.BytesIO(report()), 'po.xlsx')
        self.assertEqual(po_file.row_count, len(ROWS))
        self.assertEqual(len(po_file), len(ROWS) - 1)
        line = po_file.lines[('26100002-PO', 1)]
        self.assertEqual([invoice['number'] for invoice in line.invoices], ['26100500-SINV', '26100501-SINV'])

    def test_money_and_worktags(self):
        line = read_purchase_orders(io.BytesIO(report()), 'po.xlsx').lines[('26100001-PO', 1)]
        self.assertEqual(line.obligation, Decimal('1100.00'))
        self.assertEqual(line.freight, Decimal('100.00'))
        self.assertEqual(line.worktag('tracking'), 'SGA Funding Request')
        self.assertEqual(line.partition_code_label, '226-AG')
        self.assertEqual(line.net_amount, Decimal('-1100.00'))

    def test_a_po_number_too_long_to_keep_is_refused_not_cut_short(self):
        """ Cut short, the next upload would look for the full number, not find it, and insert it again. """
        long_number = '2610000100000000000000000000001-PO'
        po_file = read_purchase_orders(io.BytesIO(report([row(long_number, 1, 'Thing', 10)] + ROWS)),
                                       'po.xlsx')
        self.assertNotIn(long_number, po_file.orders)
        self.assertNotIn(long_number[:32], po_file.orders)
        self.assertEqual(len(po_file.errors), 1)
        self.assertIn('longer than 32 characters', po_file.errors[0][1])


class ReviewTests(PurchaseOrderTestCase):

    def group(self, review, number, line=1):
        for group in review.groups:
            if any(po_line.purchase_order.number == number and po_line.line_number == line
                   for po_line in group.po_lines):
                return group
        return None

    def test_freight_is_encumbered_with_the_goods(self):
        group = self.group(self.review(), '26100001-PO')
        self.assertEqual(group.kind, NEW)
        self.assertTrue(group.ticked)
        self.assertEqual(group.total, Decimal('1100.00'))
        self.assertEqual(group.rows[0].suggestions['fr_line_target'].value, self.road_case.pk)

    def test_past_what_the_sga_line_has_left_it_stays_on_the_line_and_warns(self):
        """
        Consumables has $150 left, the $100 invoice still in the queue will take
        $100 of it, and $200 is still to come: $150 over, and nothing moves to Legacy.
        """
        group = self.group(self.review(), '26100002-PO')
        self.assertEqual(group.total, Decimal('200.00'))
        self.assertEqual(len(group.rows), 1)
        self.assertEqual(group.rows[0].suggestions['fr_line_target'].value, self.consumables.pk)
        self.assertEqual(group.rows[0].suggestions['fund_source'].value, fund('sga_fr').pk)
        self.assertTrue(group.ticked)
        self.assertTrue(any('goes $150.00 over it' in warning for warning in group.warnings),
                        group.warnings)

    def test_a_credit_waiting_in_the_queue_is_not_a_shortfall(self):
        """
        $400 for four lenses, $300 charged and settled, $100 credited and not
        settled yet: $200 is still to come, and once the credit is settled the
        Lenses line has $200 for it.
        """
        group = self.group(self.review(), '26100009-PO')
        self.assertEqual(group.kind, NEW)
        self.assertEqual(group.total, Decimal('200.00'))
        self.assertEqual(group.warnings, [])

    def lenses_rebilled(self, *invoices):
        """ The lens line, with more invoices and credits listed after the first two. """
        listed = ['Supplier Invoice: 26100800-SINV  - 300', 'Supplier Invoice Adjustment: 26100801-SINV  - 100']
        listed += ['%s: %s  - 100' % pair for pair in invoices]
        rows = [values for values in ROWS if values[2] != '26100009-PO']
        rows.append(row('26100009-PO', 1, 'Border lenses, Lenses, (F.27.82)', 400, invoiced=300,
                        supplier='Lens Co', invoices='\n\n'.join(listed)))
        return rows

    def test_invoices_workday_lists_but_never_posted_change_nothing(self):
        """
        The supplier keeps shipping the wrong lenses, billing for them, and
        crediting the bill. The report lists every one of those documents, but
        only what reached the ledger counts.
        """
        rows = self.lenses_rebilled(('Supplier Invoice', '26100802-SINV'),
                                    ('Supplier Invoice', '26100803-SINV'),
                                    ('Supplier Invoice Adjustment', '26100804-SINV'))
        group = self.group(self.review(rows), '26100009-PO')
        self.assertEqual(group.total, Decimal('200.00'))
        self.assertEqual(group.warnings, [])

    def test_each_rebill_and_its_credit_cancel_out(self):
        memo = 'Border lenses, Lenses, (F.27.82)'
        invoices = []
        for bill, credit in (('26100802', '26100803'), ('26100805', '26100806')):
            self.journal_line('Supplier Invoice: %s-SINV' % bill, '-100.00', memo)
            self.journal_line('Supplier Invoice Adjustment: %s-SINV' % credit, '100.00', memo)
            invoices += [('Supplier Invoice', bill + '-SINV'), ('Supplier Invoice Adjustment', credit + '-SINV')]
        group = self.group(self.review(self.lenses_rebilled(*invoices)), '26100009-PO')
        self.assertEqual(group.total, Decimal('200.00'))
        self.assertEqual(group.warnings, [])

    def test_a_line_charged_past_its_order_is_not_encumbered_and_is_pointed_out(self):
        """ Billed again before the credit for the last wrong shipment arrived: $100 too much. """
        memo = 'Border lenses, Lenses, (F.27.82)'
        invoices = []
        for bill in ('26100802', '26100803', '26100804'):
            self.journal_line('Supplier Invoice: %s-SINV' % bill, '-100.00', memo)
            invoices.append(('Supplier Invoice', bill + '-SINV'))
        review = self.review(self.lenses_rebilled(*invoices))
        self.assertIsNone(self.group(review, '26100009-PO'))
        self.assertEqual(len(review.over_charged), 1)
        self.assertIn('26100009-PO · line 1 (Lens Co) is charged $100.00 more than ordered',
                      review.over_charged_warnings[0])

    def test_two_lines_on_one_sga_line_add_up(self):
        rows = ROWS + [row('26100010-PO', 1, 'More lamps, Consumables, (F.27.82)', 10, supplier='Bolt Supply')]
        group = self.group(self.review(rows), '26100010-PO')
        self.assertTrue(any('nothing left' in warning for warning in group.warnings))

    def test_closed_charged_and_cancelled_lines(self):
        review = self.review()
        self.assertIsNone(self.group(review, '26100003-PO'))
        self.assertIsNone(self.group(review, '26100005-PO'))
        self.assertEqual(review.on_finished_orders, 1)
        self.assertEqual(review.charged_in_full, 1)
        credited = self.group(review, '26100004-PO')
        self.assertEqual(credited.kind, CREDITED)
        self.assertFalse(credited.ticked)
        self.assertEqual(review.credited_orders, ['26100004-PO'])

    def test_an_unknown_org_code_needs_you(self):
        group = self.group(self.review(), '26100006-PO')
        self.assertEqual(group.kind, NEEDS_YOU)
        self.assertFalse(group.ticked)

    def test_a_memo_naming_another_fund_than_tracking_needs_you(self):
        """
        Only a request number decides the fund from a memo, so Tracking fills in
        SGA Funding Request; with no SGA line that can't be saved, and the memo's
        "Legacy" is pointed out rather than silently overruled.
        """
        group = self.group(self.review(), '26100001-PO', 2)
        self.assertEqual(group.kind, NEEDS_YOU)
        self.assertFalse(group.ticked)
        self.assertEqual(group.rows[0].suggestions['fund_source'].value, fund('sga_fr').pk)
        self.assertTrue(any('The memo says Legacy' in warning for warning in group.warnings))

    def test_a_315_line_starts_on_its_own_fund(self):
        group = self.group(self.review(), '26100008-PO')
        self.assertEqual(group.kind, NEW)
        self.assertEqual(group.rows[0].suggestions['fund_source'].value, fund('sga_mandatory').pk)

    def test_a_hand_made_encumbrance_is_proposed_for_replacement_and_keeps_its_routing(self):
        hand = self.hand_encumbrance()
        group = self.group(self.review(), '26100007-PO')
        self.assertEqual(group.kind, ADOPT)
        self.assertEqual(group.replaces, hand)
        self.assertTrue(group.ticked)
        self.assertEqual(group.total, Decimal('4200.00'))
        self.assertEqual(group.rows[0].suggestions['fund_source'].source, 'kept')

    def test_an_encumbrance_that_does_not_name_the_order_is_left_alone(self):
        self.hand_encumbrance(description='Spring gear')
        self.assertEqual(self.group(self.review(), '26100007-PO').kind, NEW)

    def test_an_encumbrance_far_off_the_amount_is_left_alone(self):
        self.hand_encumbrance(amount='-900.00')
        self.assertEqual(self.group(self.review(), '26100007-PO').kind, NEW)

    def test_a_supplier_named_with_a_common_first_word_is_known_by_its_next(self):
        """ "The" of "The Home Depot" is in nearly every description; "Home" names the order. """
        rows = ROWS + [row('26100011-PO', 1, 'Drill bits, Tools, Legacy', 100, supplier='The Home Depot',
                           item='Drill', worktags=LEGACY)]
        self.hand_encumbrance(description='Gels for the spring show', amount='-95.00')
        self.assertNotEqual(self.group(self.review(rows), '26100011-PO').kind, ADOPT)

        ParsedTransaction.objects.filter(encumbrance__isnull=False).delete()
        hand = self.hand_encumbrance(description='Home Depot run', amount='-95.00')
        group = self.group(self.review(rows), '26100011-PO')
        self.assertEqual((group.kind, group.replaces), (ADOPT, hand))

    def test_an_sga_line_the_form_cannot_offer_needs_you(self):
        """
        FY27 closed: the PO is dated into FY28, whose form doesn't offer the
        FY27 line the memo names, so ticked it would save with the box empty.
        """
        FiscalYearClose.objects.create(fiscal_year=2027)
        group = self.group(self.review(), '26100001-PO')
        self.assertEqual(group.kind, NEEDS_YOU)
        self.assertFalse(group.ticked)
        self.assertTrue(any('an FY27 line, but the encumbrance is in FY28' in warning
                            for warning in group.warnings), group.warnings)

    def test_a_po_from_a_closed_year_is_dated_into_the_next_open_one(self):
        order = PurchaseOrder(number='1-PO', document_date=datetime.date(2026, 6, 1))
        self.assertEqual(encumbrance_date(order), datetime.date(2026, 6, 1))
        FiscalYearClose.objects.create(fiscal_year=2026)
        self.assertEqual(encumbrance_date(order), datetime.date(2026, 7, 1))


class ReviewPageTests(PurchaseOrderTestCase, FinanceViewTestCase):

    def setUp(self):
        FinanceViewTestCase.setUp(self)
        PurchaseOrderTestCase.setUp(self)
        self.grant('view_subledger', 'edit_subledger', 'import_workdaytransaction')

    def upload(self, *files):
        return self.client.post(reverse('finance:upload'), {'csv_file': list(files)})

    def report_file(self, rows=ROWS):
        return SimpleUploadedFile('po.xlsx', report(rows))

    def page_values(self, response):
        """ Everything the page shows, posted back as it is: what a click on Encumber sends. """
        data = {}
        for group in response.context['review'].groups:
            if group.ticked:
                data[group.tick_name] = '1'
            if group.keeps_in_step:
                data['held-%s' % group.key] = str(group.held)
            for row in group.rows:
                for name in row.form.fields:
                    value = row.form[name].value()
                    if value in (None, '', False):
                        continue
                    data[row.form.add_prefix(name)] = 'on' if value is True else value
        return data

    def test_a_report_goes_straight_to_its_review_and_nothing_is_written(self):
        response = self.upload(self.report_file())
        self.assertRedirects(response, reverse('finance:po-review'))
        page = self.client.get(reverse('finance:po-review'))
        self.assertContains(page, 'Charged, then credited back')
        self.assertContains(page, '26100004-PO')
        self.assertFalse(PurchaseOrder.objects.exists())
        self.assertFalse(Encumbrance.objects.exists())

    def test_applying_writes_the_ticked_lines_and_records_the_report(self):
        hand = self.hand_encumbrance()
        self.upload(self.report_file())
        page = self.client.get(reverse('finance:po-review'))
        response = self.client.post(reverse('finance:po-review'), self.page_values(page))
        self.assertRedirects(response, reverse('finance:queue'), fetch_redirect_response=False)

        self.assertEqual(PurchaseOrder.objects.count(), 9)
        self.assertEqual(PurchaseOrderLine.objects.count(), 10)
        line = PurchaseOrderLine.objects.get(purchase_order__number='26100001-PO', line_number=1)
        entry = ParsedTransaction.objects.get(po_line=line)
        self.assertEqual(entry.amount, Decimal('-1100.00'))
        self.assertIsNone(entry.parent_transaction)
        self.assertEqual(entry.effective_date, datetime.date(2026, 10, 1))
        self.assertEqual(entry.fr_line_target, self.road_case)
        self.assertEqual(entry.encumbrance.purchase_order, line.purchase_order)
        self.assertEqual(entry.encumbrance.description, 'Acme Cases 26100001-PO')
        self.assertEqual(entry.encumbrance.created_by, self.user)
        # Past what Consumables has left, still all on Consumables.
        lamps = ParsedTransaction.objects.get(po_line__purchase_order__number='26100002-PO')
        self.assertEqual((lamps.amount, lamps.fr_line_target), (Decimal('-200.00'), self.consumables))
        # The hand-made line is replaced inside its own encumbrance, at the PO's amount.
        self.assertFalse(ParsedTransaction.objects.filter(pk=hand.pk).exists())
        motor = ParsedTransaction.objects.get(po_line__purchase_order__number='26100007-PO')
        self.assertEqual(motor.encumbrance, hand.encumbrance)
        self.assertEqual(motor.amount, Decimal('-4200.00'))
        self.assertEqual(motor.fund_source, fund('legacy'))
        # The 315-AG line starts on the Projection side.
        projection = ParsedTransaction.objects.get(po_line__purchase_order__number='26100008-PO')
        self.assertTrue(projection.is_projection)
        # Unticked groups were not written.
        self.assertFalse(ParsedTransaction.objects.filter(
            po_line__purchase_order__number__in=['26100004-PO', '26100006-PO']).exists())

    def test_uploading_the_report_again_proposes_nothing_twice(self):
        self.upload(self.report_file())
        page = self.client.get(reverse('finance:po-review'))
        self.client.post(reverse('finance:po-review'), self.page_values(page))
        written = ParsedTransaction.objects.count()

        self.upload(self.report_file())
        review = self.client.get(reverse('finance:po-review')).context['review']
        self.assertEqual([group.kind for group in review.groups if group.ticked], [])
        self.assertEqual(review.already_encumbered, 5)
        self.assertEqual(ParsedTransaction.objects.count(), written)
        self.assertEqual(PurchaseOrder.objects.count(), 9)

    def test_a_ticked_line_that_does_not_validate_writes_nothing_at_all(self):
        self.upload(self.report_file())
        page = self.client.get(reverse('finance:po-review'))
        data = self.page_values(page)
        data['apply-l-26100006-po-1'] = '1'      # Needs you, with its fund box left empty
        data.pop('l-26100006-po-1-0-fund_source', None)
        response = self.client.post(reverse('finance:po-review'), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Fix the lines marked below')
        self.assertFalse(Encumbrance.objects.exists())
        self.assertFalse(PurchaseOrder.objects.exists())

    def test_only_ticked_lines_show_their_errors(self):
        """ 26100001-PO line 2 needs you and is left unticked: its empty SGA line isn't an error. """
        self.upload(self.report_file())
        data = self.page_values(self.client.get(reverse('finance:po-review')))
        data['apply-l-26100006-po-1'] = '1'
        data.pop('l-26100006-po-1-0-fund_source', None)
        self.assertNotIn('apply-l-26100001-po-2', data)
        response = self.client.post(reverse('finance:po-review'), data)
        self.assertContains(response, 'lnl-row-errors', count=1)

    def test_applying_the_same_page_twice_writes_it_once(self):
        """
        A double click: both requests work the page out before either writes.
        The second finds the lines encumbered and leaves them alone.
        """
        from finance.purchase_orders import apply_review
        from finance.views.ingest import _po_row_form
        self.upload(self.report_file())
        data = self.page_values(self.client.get(reverse('finance:po-review')))

        def ready():
            review = self.review()
            for group in review.groups:
                group.ticked = bool(data.get(group.tick_name))
                for proposal in group.rows:
                    proposal.form = _po_row_form(proposal, data, {})
            chosen = [group for group in review.groups if group.ticked]
            self.assertTrue(all(proposal.form.is_valid() for group in chosen for proposal in group.rows))
            return review, chosen

        first, second = ready(), ready()
        done = apply_review(first[0], first[1], self.user)
        written = ParsedTransaction.objects.filter(po_line__isnull=False).count()
        self.assertEqual(written, done.lines)
        again = apply_review(second[0], second[1], self.user)
        self.assertEqual(again.lines, 0)
        self.assertEqual(len(again.skipped), done.lines)
        self.assertEqual(ParsedTransaction.objects.filter(po_line__isnull=False).count(), written)

    def test_a_second_click_waits_for_the_first_then_adds_nothing(self):
        self.upload(self.report_file())
        url = reverse('finance:po-review')
        data = self.page_values(self.client.get(url))

        def first_click():
            # The search index keeps one list of what to index per thread, so a request inside another needs its own.
            with mock.patch('finance.views.ingest.lock_books'), mock.patch.object(search_context_manager, '_stack', []):
                self.client.post(url, data)
            self.written = ParsedTransaction.objects.count()

        with mock.patch('finance.views.ingest.lock_books', side_effect=first_click):
            response = self.client.post(url, data, follow=True)
        self.assertGreater(self.written, 0)
        self.assertEqual(ParsedTransaction.objects.count(), self.written)
        self.assertContains(response, 'left alone: ')

    def test_a_line_gone_since_the_page_was_drawn_is_named_as_it_showed(self):
        self.upload(self.report_file())
        data = self.page_values(self.client.get(reverse('finance:po-review')))
        data['apply-l-26100099-po-1'] = '1'
        data['label-l-26100099-po-1'] = '26100099-PO · line 1'
        response = self.client.post(reverse('finance:po-review'), data, follow=True)
        self.assertContains(response, 'left alone: 26100099-PO · line 1.')
        self.assertNotContains(response, 'apply-l-')

    def test_a_report_needs_permission_to_encumber_at_upload_too(self):
        """ Rather than a 403 on the review page it would be sent to. """
        self.revoke('edit_subledger')
        response = self.upload(self.report_file())
        self.assertRedirects(response, reverse('finance:queue'), fetch_redirect_response=False)
        page = self.client.get(reverse('finance:queue'))
        self.assertContains(page, 'needs permission to edit the ledger')

    def test_a_file_neither_export_is_named_when_chosen_with_another(self):
        journal = SimpleUploadedFile('journal.csv', (CSV_HEADER + '\n' + CSV_ROW + '\n').encode('utf-8'),
                                     content_type='text/csv')
        other = SimpleUploadedFile('budget.csv', b'Name,Amount\nLamps,10\n', content_type='text/csv')
        self.upload(journal, other)
        page = self.client.get(reverse('finance:queue'))
        self.assertContains(page, 'budget.csv is neither a journal export nor a purchase order report.')
        self.assertNotContains(page, 'two journal exports')

    def test_cancelling_writes_nothing(self):
        self.upload(self.report_file())
        response = self.client.post(reverse('finance:po-review'), {'cancel': '1'}, follow=True)
        self.assertContains(response, 'Nothing was encumbered')
        self.assertFalse(PurchaseOrder.objects.exists())
        missing = self.client.get(reverse('finance:po-review'), follow=True)
        self.assertContains(missing, 'no longer waiting')

    def test_a_journal_export_and_the_report_together(self):
        journal = SimpleUploadedFile('journal.csv', (CSV_HEADER + '\n' + CSV_ROW + '\n').encode('utf-8'),
                                     content_type='text/csv')
        response = self.upload(journal, self.report_file())
        self.assertContains(response, 'to review on the next page')
        confirmed = self.client.post(reverse('finance:upload-confirm'), {})
        self.assertRedirects(confirmed, reverse('finance:po-review'), fetch_redirect_response=False)
        self.assertTrue(WorkdayTransaction.objects.filter(operational_transaction='OT-9001').exists())

    def test_two_reports_at_once_are_refused(self):
        response = self.upload(self.report_file(), self.report_file())
        self.assertRedirects(response, reverse('finance:queue'), fetch_redirect_response=False)
        page = self.client.get(reverse('finance:queue'))
        self.assertContains(page, 'two purchase order reports')

    def test_the_page_needs_permission_to_encumber(self):
        self.revoke('edit_subledger')
        self.assertEqual(self.client.get(reverse('finance:po-review')).status_code, 403)
