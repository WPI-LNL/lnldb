"""
What finance takes from a file someone hands it, and what it leaves out: a Workday workbook is read only up to the size
of a real export, a staged upload is only ever a file in the staging folder, a books file brings in nothing but the
books, a receipt is judged by the name it will be kept under, and a dump of events brings a development database only
the events anyone may see. Also here: a receipt's file name is for whoever may view receipts, and a reason written on an
encumbrance is on the Overrides report once its charge is matched.
"""
import csv
import datetime
import io
import json
import os
import shutil
import struct
import tempfile
import tracemalloc
import zipfile
import zlib
from decimal import Decimal
from unittest import mock

import openpyxl
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from reversion.models import Version

from data.storage import private_storage
from events.models import BaseEvent, EventKind
from events.tests.generators import UserFactory
from finance import importers
from finance.books import format as fmt
from finance.books import load
from finance.importers import ImportError_
from finance.encumbrances import draw_from_encumbrance
from finance.models import (RECEIPT_REFUSED_EXTENSIONS, MultiBillingEmail, ParsedTransaction, RuleOverride,
                            TransactionStatus)
from finance.reports import budget_report_form, fr_report_form
from finance.tests import test_brf
from finance.tests.test_books_import import ImportFixture, edited, emptied, exported
from finance.tests.test_checks import workday
from finance.tests.test_frrf import FormMixin
from finance.tests.test_revenue_sources import CacheResetMixin
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, encumbrance, fund


def holding_more(raw, name, more=48 * 1024 * 1024):
    """The zip ``raw`` with ``more`` bytes packed after one file's own, and that file still giving its own size."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as old, zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as new:
        for info in old.infolist():
            data = old.read(info.filename)
            if info.filename == name:
                size, crc = len(data), zlib.crc32(data)
                data += b' ' * more
            new.writestr(info.filename, data)
    packed, at = bytearray(out.getvalue()), 0
    while (at := packed.find(b'PK\x01\x02', at + 1)) != -1:  # each entry of the zip's list of what it holds
        if packed[at + 46:at + 46 + struct.unpack_from('<H', packed, at + 28)[0]] == name.encode():
            for header, crc_at in ((at, 16), (struct.unpack_from('<I', packed, at + 42)[0], 14)):
                struct.pack_into('<I', packed, header + crc_at, crc)
                struct.pack_into('<I', packed, header + crc_at + 8, size)
    return bytes(packed)


def most_memory(read):
    """What ``read()`` gives, and the most memory it held at once, in megabytes."""
    tracemalloc.start()
    try:
        return read(), tracemalloc.get_traced_memory()[1] / 1024 / 1024
    finally:
        tracemalloc.stop()


# -- Workday workbooks ---------------------------------------------------------------------------------------------------

def workbook(rows=(('2026-07-01', '-5.00', 'Supplier Invoice: 1'),)):
    """An .xlsx with the journal export's three required columns and these rows, as bytes."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(['Accounting Date', 'Credit Minus Debit', 'Operational Transaction'])
    for row in rows:
        sheet.append(list(row))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def with_sheet(raw, change):
    """A workbook with its first sheet's XML passed through ``change``."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as old, zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as new:
        for info in old.infolist():
            data = old.read(info.filename)
            new.writestr(info.filename, change(data) if info.filename == 'xl/worksheets/sheet1.xml' else data)
    return out.getvalue()


class WorkbookSizeTests(TestCase):
    """A workbook is read up to the size of a real export, and no further."""

    def test_an_ordinary_workbook_is_read(self):
        self.assertEqual(len(importers._read_xlsx(workbook())), 2)

    def test_a_workbook_with_more_cells_than_an_export_is_not_read(self):
        """An empty row counts as a cell, so the count holds however the rows are numbered."""
        far_down = with_sheet(workbook(), lambda xml: xml.replace(b'<row r="2"', b'<row r="5000"'))
        with mock.patch.object(importers, 'XLSX_MAX_CELLS', 500):
            with self.assertRaisesMessage(ImportError_, 'far more than a Workday export'):
                importers._read_xlsx(far_down)
            self.assertEqual(len(importers._read_xlsx(workbook())), 2)

    def test_the_cells_of_every_sheet_are_counted_together(self):
        book = openpyxl.load_workbook(io.BytesIO(workbook()))
        book.create_sheet('Notes', 0).append(['kept', 'from', 'last', 'term'])
        out = io.BytesIO()
        book.save(out)
        with mock.patch.object(importers, 'XLSX_MAX_CELLS', 9):  # each sheet is under it, and the two are not
            with self.assertRaisesMessage(ImportError_, 'far more than a Workday export'):
                importers._read_xlsx(out.getvalue())
        with mock.patch.object(importers, 'XLSX_MAX_CELLS', 10):
            self.assertEqual(len(importers._read_xlsx(out.getvalue())), 2)

    def test_a_workbook_that_unpacks_past_the_limit_is_not_read(self):
        raw = workbook()
        with zipfile.ZipFile(io.BytesIO(raw)) as packed:
            unpacked = sum(info.file_size for info in packed.infolist())
        with mock.patch.object(importers, 'XLSX_MAX_UNPACKED', unpacked - 1):
            with self.assertRaisesMessage(ImportError_, 'far more than a Workday export'):
                importers._read_xlsx(raw)
        with mock.patch.object(importers, 'XLSX_MAX_UNPACKED', unpacked):
            self.assertEqual(len(importers._read_xlsx(raw)), 2)

    def test_a_file_in_the_workbook_is_read_no_further_than_the_size_it_gives(self):
        for name in ('[Content_Types].xml', 'xl/workbook.xml', 'xl/worksheets/sheet1.xml'):
            with self.subTest(name):
                raw = holding_more(workbook(), name)
                rows, held = most_memory(lambda: importers._read_xlsx(raw))
                self.assertEqual(len(rows), 2)
                self.assertLess(held, 16)

    def test_a_sheet_damaged_part_way_down_says_so(self):
        """The message the Treasurer can act on, whichever row the damage is in."""
        damaged = with_sheet(workbook(), lambda xml: xml[:xml.index(b'<row r="2"') + 20])
        with self.assertRaises(ImportError_):
            importers._read_xlsx(damaged)

    def test_a_workbook_is_parsed_by_the_guarded_xml_reader(self):
        """openpyxl uses defusedxml when it is installed, and only then."""
        self.assertTrue(openpyxl.DEFUSEDXML)


class OwnStore:
    """A private file store of the test's own."""

    def own_store(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        moved = override_settings(MEDIA_ROOT=folder, PRIVATE_MEDIA_ROOT=folder)
        moved.enable()
        self.addCleanup(moved.disable)


class StagedUploadTests(OwnStore, SimpleTestCase):
    """A staged upload is a file in the staging folder, and nothing else in the store."""

    def setUp(self):
        self.own_store()

    def test_what_was_staged_reads_back(self):
        token = importers.stage_upload(io.BytesIO(b'a,b\n1,2\n'))
        self.assertEqual(importers.read_staged(token).read(), b'a,b\n1,2\n')
        importers.discard_staged(token)
        self.assertIsNone(importers.read_staged(token))

    def test_only_a_name_in_the_staging_folder_is_a_staged_upload(self):
        kept = private_storage().save('finance/receipts/kept.csv', ContentFile(b'a,b\n1,2\n'))
        inside = private_storage().save(importers.STAGING_DIR + '/deeper/kept.csv', ContentFile(b'a,b\n'))
        long_ago = timezone.now() + importers.STAGING_MAX_AGE * 2
        for name in (kept, importers.STAGING_DIR + '/../receipts/kept.csv', inside,
                     importers.STAGING_DIR + '/..', importers.STAGING_DIR + '/'):
            self.assertIsNone(importers.read_staged(name), name)
            self.assertIsNone(importers.read_staged(name, now=long_ago), name)
            importers.discard_staged(name)
        self.assertTrue(private_storage().exists(kept))
        self.assertTrue(private_storage().exists(inside))


# -- the books file ------------------------------------------------------------------------------------------------------

def sheet_rows(books, name):
    return list(csv.DictReader(io.StringIO(zipfile.ZipFile(books).read(name).decode('utf-8'))))


class BooksFileBringsOnlyTheBooksTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()
        self.books = exported()

    def load(self, changes):
        books = edited(self.books, changes)
        emptied()
        Version.objects.all().delete()
        self.new_store()
        return load.load(books, load.Options())

    def test_a_records_history_holds_only_that_record(self):
        """A past version filed under an entry is a row of an entry, or it is left out and said."""
        person = json.dumps([{'model': 'accounts.user', 'pk': self.treasurer.pk, 'fields': {'first_name': 'Other'}}])

        def with_another(rows):
            own = json.loads(rows[0]['data'])
            return rows + [dict(rows[0], data=json.dumps(json.loads(person) + own)),
                           dict(rows[0], data=person), dict(rows[0], format='xml'), dict(rows[0], data='{"a": 1}'),
                           dict(rows[0], data='[]')]
        report, log = self.load({'history.csv': with_another})
        self.assertTrue(report.ok, report.as_json())
        self.assertTrue(any('5 past versions hold something other' in w for w in report.warnings), report.warnings)
        versions = Version.objects.get_for_object_reference(ParsedTransaction, self.cost.pk)
        self.assertEqual([v.revision.comment for v in versions.order_by('pk')],
                         ['Tape settled', 'Imported from books.zip'])
        for version in versions:
            self.assertIsInstance(version._object_version.object, ParsedTransaction)

    def test_a_stored_file_is_one_of_finances_own(self):
        """A row can only name a file in finance's folder of the store, in the zip or already here."""
        def elsewhere(rows):
            return [dict(r, receipt_file='eventuploads/contract.pdf') if r['receipt_file'] else r for r in rows]
        books = edited(self.books, {'entries.csv': elsewhere})
        emptied()
        self.new_store()
        private_storage().save('eventuploads/contract.pdf', ContentFile(b'%PDF somebody else'))
        report, log = load.load(books, load.Options())
        self.assertIsNone(log)
        self.assertTrue(any("not the name of one of finance's stored files" in p for p in report.problems),
                        report.as_json())
        self.assertFalse(ParsedTransaction.objects.exists())
        self.assertTrue(private_storage().exists('eventuploads/contract.pdf'))

    def test_a_stored_file_outside_the_store_stops_the_import_with_a_message(self):
        def outside(rows):
            return [dict(r, receipt_file='finance/../../outside.pdf') if r['receipt_file'] else r for r in rows]
        report, log = self.load({'entries.csv': outside})
        self.assertIsNone(log)
        self.assertTrue(any("not the name of one of finance's stored files" in p for p in report.problems))

    def test_a_file_named_with_two_dots_together_is_still_one_of_finances(self):
        def typed(rows):
            return [dict(r, receipt_file='finance/receipts/2026/10/order..pdf') if r['receipt_file'] else r for r in rows]
        report, log = self.load({'entries.csv': typed})
        self.assertFalse(any("not the name of one of finance's stored files" in p for p in report.problems),
                         report.as_json())
        self.assertIsNotNone(log)

    def test_sheets_past_the_size_of_the_books_are_not_read(self):
        with mock.patch.object(load, 'MAX_SHEETS_BYTES', 1000):
            report = load.check(self.books, load.Options())
        self.assertTrue(any('far more than the books hold' in p for p in report.problems), report.as_json())
        emptied()
        self.assertTrue(load.check(self.books, load.Options()).ok)

    def test_a_file_in_the_zip_is_read_no_further_than_the_size_it_gives(self):
        emptied()
        for name in ('entries.csv', fmt.MANIFEST, fmt.TOTALS, fmt.FILES + self.cost.receipt_file.name):
            with self.subTest(name):
                books = io.BytesIO(holding_more(self.books.getvalue(), name))
                report, held = most_memory(lambda: load.check(books, load.Options()))
                self.assertTrue(report.ok, report.as_json())
                self.assertLess(held, 16)

    def test_a_stored_file_past_the_limit_is_not_read(self):
        emptied()
        self.new_store()
        with mock.patch.object(load, 'MAX_STORED_BYTES', 5):
            report, log = load.load(self.books, load.Options())
        self.assertIsNone(log)
        self.assertTrue(any('so it was not read' in p for p in report.problems), report.as_json())

    def test_a_manifest_that_is_not_one_is_refused(self):
        for manifest in (b'[]', b'"lnl-books"', json.dumps({'format': 'lnl-books', 'format_version': 0}).encode()):
            report = load.check(edited(self.books, {fmt.MANIFEST: manifest}), load.Options())
            self.assertFalse(report.ok)
            self.assertTrue(any('not a books file' in p for p in report.problems), report.problems)

    def test_totals_with_nothing_in_them_are_said(self):
        report, log = self.load({fmt.TOTALS: b'figure,of,value\r\n'})
        self.assertIsNotNone(log)
        self.assertTrue(any('cannot check its figures' in w for w in report.warnings), report.warnings)

    def test_a_sheet_totals_do_not_count_is_said(self):
        def without_entries(rows):
            return [r for r in rows if (r['figure'], r['of']) != ('rows', 'entries.csv')]
        report, log = self.load({fmt.TOTALS: without_entries})
        self.assertIsNotNone(log)
        self.assertTrue(any('no count of rows for entries.csv' in w for w in report.warnings), report.warnings)

    def test_whole_totals_give_no_such_warning(self):
        emptied()
        self.new_store()
        report, log = load.load(self.books, load.Options())
        self.assertIsNotNone(log)
        self.assertFalse(any('totals.csv' in w for w in report.warnings), report.warnings)


class KeptInvoiceLeftOutTests(ImportFixture, TestCase):

    def test_taking_billing_from_a_file_without_its_kept_invoices_says_so(self):
        """As a receipt left out is said: the email comes in with no invoice, and the report lists it."""
        self.build()
        sent = MultiBillingEmail.objects.create(multibilling=self.multibill, subject='Bill', message='Your bill')
        sent.invoice.save('bill.pdf', ContentFile(b'%PDF invoice'))
        books = exported(with_files=False)
        emptied()
        self.new_store()
        report, log = load.load(books, load.Options(take_billing=True))
        self.assertIsNotNone(log, report.as_json())
        self.assertTrue(any('not in the file' in w and sent.invoice.name in w for w in report.warnings), report.warnings)
        self.assertFalse(MultiBillingEmail.objects.get(pk=sent.pk).invoice)


# -- events for a development database -------------------------------------------------------------------------------------

@override_settings(DEBUG=True)  # it refuses to run on a server
class DumpOfTodaysEventsTests(TestCase):
    """From a dump, only events anyone may see come in: Public ones that are not tests."""

    def setUp(self):
        UserFactory.create(username='treasurer', is_superuser=True)

    def dump(self, **fields):
        start = timezone.now() - datetime.timedelta(days=30)
        return [
            {'model': 'events.eventkind', 'pk': 1, 'fields': {'name': 'Event', 'purpose': 'default'}},
            {'model': 'events.eventkind', 'pk': 9, 'fields': {'name': 'Test / Joke', 'purpose': EventKind.Purpose.TEST}},
            {'model': 'events.location', 'pk': 7, 'fields': {'name': 'Invented Hall', 'building': 3}},
            {'model': 'events.organization', 'pk': 4, 'fields': {'name': 'Invented Society', 'workday_fund': 810}},
            {'model': 'events.baseevent', 'pk': 21, 'fields': dict({
                'event_name': 'Invented Fall Show', 'description': 'Public blurb.', 'internal_notes': 'Not for clients.',
                'location': 7, 'billing_org': 4, 'kind': 1, 'visibility': 'public', 'state': 'closed',
                'costs_billed': False, 'datetime_setup_complete': start.isoformat(),
                'datetime_start': start.isoformat(),
                'datetime_end': (start + datetime.timedelta(hours=4)).isoformat()}, **fields)},
            {'model': 'events.event2019', 'pk': 21, 'fields': {'workday_fund': 810}},
        ]

    def run_dump(self, rows):
        handle = tempfile.NamedTemporaryFile(suffix='.json', delete=False, mode='w')
        json.dump(rows, handle)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        call_command('import_real_events', file=handle.name, verbosity=0)

    def test_a_public_event_comes_in(self):
        self.run_dump(self.dump())
        event = BaseEvent.objects.get(event_name='Invented Fall Show')
        self.assertEqual((event.state, event.billing_org.name), ('closed', 'Invented Society'))
        self.assertNotIn('Not for clients', event.internal_notes)

    def test_an_event_not_everyone_may_see_stays_out(self):
        for visibility in ('officers', 'involved', 'members', ''):
            self.run_dump(self.dump(visibility=visibility))
            self.assertFalse(BaseEvent.objects.exists(), visibility)

    def test_a_test_stays_out_even_when_public(self):
        self.run_dump(self.dump(kind=9))
        self.assertFalse(BaseEvent.objects.exists())

    def test_an_event_called_off_comes_in_called_off(self):
        for source, fields in enumerate(({'state': 'cancelled'}, {'state': 'declined'}, {'costs_billed': True}), 1):
            rows = self.dump(**fields)
            rows[4]['pk'] = rows[5]['pk'] = source
            self.run_dump(rows)
        self.assertEqual(set(BaseEvent.objects.values_list('state', flat=True)), {'cancelled'})
        self.assertEqual(BaseEvent.objects.count(), 3)

    def test_an_older_dump_brings_only_what_became_public(self):
        """Before events had a visibility: approved, and neither sensitive nor a test."""
        def older(**flags):
            rows = self.dump()
            for name in ('visibility', 'kind', 'state', 'costs_billed'):
                del rows[4]['fields'][name]
            rows[4]['fields'].update(flags)
            return rows
        for flags in ({}, {'sensitive': True, 'test_event': False}, {'sensitive': False, 'test_event': True},
                      {'sensitive': False, 'test_event': False, 'approved': False}):
            self.run_dump(older(**flags))
            self.assertFalse(BaseEvent.objects.exists(), flags)
        self.run_dump(older(sensitive=False, test_event=False, approved=True, cancelled=True))
        self.assertEqual(BaseEvent.objects.get().state, 'cancelled')


# -- a receipt's own name -----------------------------------------------------------------------------------------------

class ReceiptNameTests(FormMixin, CacheResetMixin, TestCase):
    """A receipt's file name is for whoever may view uploaded receipts. Anyone else is told its number."""

    def test_the_fr_report_form_names_the_file_only_when_told_the_reader_may_see_it(self):
        self.buy(self.posters, '120.00', 10, receipt=('IMG_1234.HEIC', b'not a jpeg'))
        self.assertIn("Receipt 1 (IMG_1234.HEIC) can't go into the PDF", ' '.join(fr_report_form(self.fr).warnings))
        without = ' '.join(fr_report_form(self.fr, name_files=False).warnings)
        self.assertIn("Receipt 1 can't go into the PDF", without)
        self.assertNotIn('IMG_1234', without)


class ReceiptNameOnThePageTests(FormMixin, CacheResetMixin, FinanceViewTestCase):

    def test_the_page_names_the_file_only_to_whoever_may_view_receipts(self):
        self.buy(self.posters, '120.00', 10, receipt=('IMG_1234.HEIC', b'not a jpeg'))
        self.grant('view_subledger')
        url = reverse('finance:report', args=['fr-report-form'])
        response = self.client.get(url, {'fy': '2027'})
        self.assertContains(response, 'Receipt 1 can')
        self.assertNotContains(response, 'IMG_1234')
        self.grant('view_subledger_receipts')
        self.assertContains(self.client.get(url, {'fy': '2027'}), 'Receipt 1 (IMG_1234.HEIC)')


class BudgetReceiptNameTests(test_brf.BudgetFormMixin, TestCase):

    def test_the_budget_report_form_names_the_file_only_when_told_the_reader_may_see_it(self):
        entry = self.spend(self.gaff, '40.00', test_brf.workday('Supplier Invoice: 26100010-SIN', '-40.00', 2))
        entry.receipt_file.name = 'finance/receipts/tape.docx'
        entry.save()
        self.assertIn('receipt 1 (tape.docx)', ' '.join(budget_report_form(self.budget).warnings))
        without = ' '.join(budget_report_form(self.budget, name_files=False).warnings)
        self.assertIn("4521 Gaff tape: receipt 1 can't go into the PDF", without)
        self.assertNotIn('tape.docx', without)


class BudgetReceiptNameOnThePageTests(test_brf.BudgetFormMixin, FinanceViewTestCase):

    def test_the_page_names_the_file_only_to_whoever_may_view_receipts(self):
        entry = self.spend(self.gaff, '40.00', test_brf.workday('Supplier Invoice: 26100010-SIN', '-40.00', 2))
        entry.receipt_file.name = 'finance/receipts/tape.docx'
        entry.save()
        self.grant('view_subledger')
        url = reverse('finance:report', args=['budget-report-form']) + '?budget=%s' % self.budget.pk
        response = self.client.get(url)
        self.assertContains(response, 'receipt 1 can')
        self.assertNotContains(response, 'tape.docx')
        self.assertNotContains(self.client.get(url + '&format=csv'), 'tape.docx')
        self.grant('view_subledger_receipts')
        self.assertContains(self.client.get(url), 'receipt 1 (tape.docx)')


class ReceiptNameInTheAdminTests(test_brf.BudgetFormMixin, FinanceViewTestCase):

    def test_the_admin_names_the_file_only_to_whoever_may_view_receipts(self):
        entry = self.spend(self.gaff, '40.00', test_brf.workday('Supplier Invoice: 26100010-SIN', '-40.00', 2))
        entry.receipt_file.name = 'finance/receipts/tape.docx'
        entry.save()
        self.user.is_staff = True
        self.user.save()
        self.grant('change_parsedtransaction', 'view_hidden_event', 'event_view_sensitive', 'view_event_billing')
        page = reverse('admin:finance_parsedtransaction_change', args=[entry.pk])
        entries = reverse('admin:finance_parsedtransaction_changelist')
        self.assertNotContains(self.client.get(page), 'tape.docx')
        self.assertEqual(self.client.get(entries, {'receipt_file__contains': 'tape'}).status_code, 400)
        self.grant('view_subledger_receipts')
        self.assertContains(self.client.get(page), 'tape.docx')
        self.assertEqual(self.client.get(entries, {'receipt_file__contains': 'tape'}).status_code, 200)


# -- the books file, written by the command -------------------------------------------------------------------------------

class BooksFileOnDiskTests(TestCase):

    def test_only_the_account_that_made_the_file_can_read_it(self):
        """Where the system has such a thing: Windows keeps no group and other bits."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        target = os.path.join(folder, 'books.zip')
        call_command('finance_books', 'export', '--output', target, '--without-files', stdout=io.StringIO())
        self.assertTrue(zipfile.is_zipfile(target))
        if os.name == 'posix':
            self.assertEqual(os.stat(target).st_mode & 0o077, 0)


# -- a reason given on an encumbrance ------------------------------------------------------------------------------------

class CrossingReasonOnAMatchTests(TestCase):
    """
    Money counted on the other side from its account, for a reason written on the encumbrance, is on the Overrides
    report once the charge is matched: whether the charge takes the whole line or part of it.
    """

    def setUp(self):
        self.user = UserFactory.create(username='ttreasurer')
        header = encumbrance('Lamps', datetime.date(2026, 7, 1))
        self.line = ParsedTransaction.objects.create(
            encumbrance=header, amount=Decimal('-80.00'), status=TransactionStatus.PENDING,
            effective_date=header.logged_on, description='Lamps', fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), is_projection=False,
            audit_explanation='Recharged to Event Production per SGA.')

    def matched(self, amount):
        charge = workday('Lamp', amount, student_organization='315-AG')
        draw_from_encumbrance(self.line, charge, self.user)
        return [(o.rule, o.reason, o.record.parent_transaction_id == charge.pk)
                for o in RuleOverride.objects.order_by('pk')]

    def test_a_charge_for_the_whole_line(self):
        self.assertEqual(self.matched('-80.00'), [('partition-crossed', 'Recharged to Event Production per SGA.', True)])

    def test_a_charge_for_part_of_the_line(self):
        self.assertEqual(self.matched('-30.00'), [('partition-crossed', 'Recharged to Event Production per SGA.', True)])


# -- what a receipt may be -----------------------------------------------------------------------------------------------

class ReceiptKeptNameTests(OwnStore, TestCase):
    """What a receipt may be goes by the name it will be kept under, which the file store tidies first."""

    def setUp(self):
        self.own_store()
        charge = workday('Tape', '-40.00')
        self.entry = ParsedTransaction.objects.create(
            parent_transaction=charge, amount=Decimal('-40.00'), effective_date=charge.accounting_date,
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))

    def attach(self, name):
        """Check and keep an upload as a page's form does, and return the name it is kept under."""
        self.entry.receipt_file = SimpleUploadedFile(name, b'<p>order</p>')
        self.entry.full_clean()
        self.entry.save()
        return os.path.basename(self.entry.receipt_file.name)

    def test_a_web_page_is_refused_however_its_name_ends(self):
        for name in ('order.html', 'order.html!', 'order.htm;', 'order.SVG)', 'order.js~ ', 'order.html.', 'order.xml,.'):
            with self.subTest(name):
                with self.assertRaises(ValidationError) as refused:
                    self.attach(name)
                self.assertIn('receipt_file', refused.exception.message_dict)

    def test_a_document_or_a_picture_is_still_taken(self):
        for name in ('order.pdf', 'order (2).pdf', 'scan!.jpeg', 'html notes.txt', 'page.html.pdf'):
            kept = self.attach(name)
            self.assertFalse(kept.lower().endswith(RECEIPT_REFUSED_EXTENSIONS), kept)
            self.assertTrue(private_storage().exists(self.entry.receipt_file.name))

    def test_a_name_nothing_is_left_of_is_refused_with_a_message(self):
        with self.assertRaises(ValidationError) as refused:
            self.attach('!!!')
        self.assertIn('receipt_file', refused.exception.message_dict)
