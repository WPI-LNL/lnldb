"""
Importing the books file (``finance/books/load.py``): what was exported comes back the same, into empty books only,
nothing is guessed, the figures are checked, and a file kept from each format version still loads.
"""
import csv
import datetime
import io
import json
import os
import shutil
import tempfile
import zipfile
from decimal import Decimal
from unittest import mock

import reversion
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from events.models import Event2019
from events.tests.generators import Event2019Factory, OrgFactory, UserFactory
from finance.books import format as fmt
from finance.books import load
from finance.books.export import write_books
from finance.models import (Billing, BooksTransfer, MultiBilling, MultiBillingCharge, ParsedTransaction, RuleOverride,
                            SpendCategory, SpendingTarget, WorkdayTransaction)
from finance.tests.test_books_export import BooksFixture

KEPT = os.path.join(os.path.dirname(__file__), 'books')


def exported(**options):
    out = io.BytesIO()
    write_books(out, **options)
    out.seek(0)
    return out


def edited(books, changes):
    """A copy of a books file with some of its files replaced: ``changes`` maps a name to new bytes, or to a function
    from the old rows (dicts) to new rows."""
    source, out = zipfile.ZipFile(books), io.BytesIO()
    with zipfile.ZipFile(out, 'w') as copy:
        for name in source.namelist():
            data = source.read(name)
            change = changes.get(name)
            if callable(change):
                reader = csv.DictReader(io.StringIO(data.decode('utf-8')))
                rows = change(list(reader))
                text = io.StringIO()
                writer = csv.DictWriter(text, fieldnames=list(rows[0]) if rows else reader.fieldnames,
                                        lineterminator='\r\n')
                writer.writeheader()
                writer.writerows(rows)
                data = text.getvalue().encode('utf-8')
            elif change is not None:
                data = change
            copy.writestr(name, data)
    out.seek(0)
    return out


def emptied():
    """Clear the ledger, with the overrides on it and its history, as a new production database has it."""
    from reversion.models import Version
    ledger = [ContentType.objects.get_for_model(m) for m in load.LEDGER]
    RuleOverride.objects.filter(content_type__in=ledger).delete()
    Version.objects.filter(content_type__in=ledger).delete()
    ParsedTransaction.objects.filter(refund_of__isnull=False).delete()
    for model in load.LEDGER:
        model._base_manager.all().delete()


class ImportFixture(BooksFixture):

    def new_store(self):
        """A file store of its own, as another server has, so files saved there keep their names."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        moved = override_settings(MEDIA_ROOT=folder, PRIVATE_MEDIA_ROOT=folder)
        moved.enable()
        self.addCleanup(moved.disable)


class RoundTripTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()
        self.books = exported()

    def test_a_receipt_that_is_a_web_page_is_kept_and_said(self):
        def said(report):
            return [warning for warning in report.warnings if 'web pages' in warning]
        self.assertEqual(said(load.check(self.books, load.Options(replace=True))), [])
        self.cost.receipt_file.save('order.html', ContentFile(b'<p>order</p>'))
        name = self.cost.receipt_file.name
        books = exported()
        emptied()
        self.new_store()
        [warning] = said(load.check(books, load.Options()))
        self.assertIn(name, warning)
        report, log = load.load(books, load.Options())
        self.assertIsNotNone(log, report.as_json())
        self.assertEqual(said(report), [warning])
        with ParsedTransaction.objects.get(pk=self.cost.pk).receipt_file.open('rb') as receipt:
            self.assertEqual(receipt.read(), b'<p>order</p>')
        # So is one the zip leaves out and the store here already has.
        books = exported(with_files=False)
        emptied()
        self.assertEqual(said(load.check(books, load.Options())), [warning])

    def test_what_comes_back_exports_the_same_file(self):
        emptied()
        self.new_store()
        with mock.patch('finance.books.load.lock_books') as lock:
            report, log = load.load(self.books, load.Options(), file_name='lnl-books.zip')
        lock.assert_called_once_with()  # nobody changes the books while they are read in
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(log.direction, BooksTransfer.IMPORT)
        again = zipfile.ZipFile(exported())
        first = zipfile.ZipFile(self.books)
        history = ('revisions.csv', 'history.csv')
        for name in first.namelist():
            if name not in (fmt.MANIFEST, fmt.TOTALS) + history:
                self.assertEqual(first.read(name), again.read(name), name)

        def totals(books):
            return [r for r in csv.reader(io.StringIO(books.read(fmt.TOTALS).decode())) if r[1] not in history]
        self.assertEqual(totals(first), totals(again))
        # The history comes back as it was, and the import adds one revision of its own.
        before = csv.DictReader(io.StringIO(first.read('history.csv').decode()))
        after = list(csv.DictReader(io.StringIO(again.read('history.csv').decode())))
        self.assertEqual([(r['record_file'], r['record_id'], r['data']) for r in before],
                         [(r['record_file'], r['record_id'], r['data']) for r in after][:1])
        comments = [r['comment'] for r in csv.DictReader(io.StringIO(again.read('revisions.csv').decode()))]
        self.assertEqual(comments, ['Tape settled', 'Imported from lnl-books.zip'])

    def test_an_override_whose_line_was_removed_is_left_out_and_said(self):
        """ Removing a Workday line keeps an override on a line that is gone. It used to stop the whole import. """
        RuleOverride.objects.create(content_type=ContentType.objects.get_for_model(WorkdayTransaction), object_id=987654,
                                    rule='line-removed', message='Sep 1, $1.00, Gone', reason='Imported twice')
        books = exported()
        emptied()
        RuleOverride.objects.all().delete()
        self.new_store()
        report, log = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertIsNotNone(log)
        self.assertFalse(RuleOverride.objects.filter(rule='line-removed').exists())
        self.assertTrue(any('Gone (Imported twice)' in w for w in report.warnings), report.warnings)

    def test_ids_timestamps_links_and_receipts_are_kept(self):
        created = self.entry.created_on
        emptied()
        self.new_store()
        report, _ = load.load(self.books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        entry = ParsedTransaction.objects.get(pk=self.entry.pk)
        self.assertEqual((entry.created_on, entry.linked_event_id, entry.created_by, entry.fund_source.slug),
                         (created, self.event.pk, self.treasurer, 'legacy'))
        self.assertEqual(ParsedTransaction.objects.get(pk=self.refund.pk).refund_of_id, self.cost.pk)
        cost = ParsedTransaction.objects.get(pk=self.cost.pk)
        with cost.receipt_file.open('rb') as receipt:
            self.assertEqual(receipt.read(), b'%PDF receipt')
        self.assertEqual(RuleOverride.objects.get(rule='partition-crossed').object_id, self.cost.pk)

    def test_a_check_changes_nothing(self):
        emptied()
        report = load.check(self.books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(report.counts['entries.csv'], 3)
        self.assertFalse(ParsedTransaction.objects.exists())
        self.assertFalse(BooksTransfer.objects.filter(direction=BooksTransfer.IMPORT).exists())


class HistoryTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()

    def test_each_record_has_its_history_and_the_day_it_arrived(self):
        from reversion.models import Version
        old_user = self.treasurer.pk
        books = exported()
        emptied()
        Version.objects.all().delete()
        self.new_store()
        report, _ = load.load(books, load.Options(), by=self.treasurer, file_name='lnl-books.zip')
        self.assertTrue(report.ok, report.as_json())
        versions = list(Version.objects.get_for_object_reference(ParsedTransaction, self.cost.pk).order_by('pk'))
        self.assertEqual([v.revision.comment for v in versions], ['Tape settled', 'Imported from lnl-books.zip'])
        self.assertEqual(versions[0].revision.user_id, old_user)
        self.assertEqual(versions[1].revision.user, self.treasurer)
        self.assertEqual(versions[0].field_dict['description'], 'Gaffer tape')

    def test_row_numbers_inside_a_stored_row_are_pointed_here(self):
        """Exported where the category was number 999: the stored row says 999, and comes back saying its number here."""
        from reversion.models import Version
        here = self.cost.lnl_spend_category_id

        def elsewhere(rows):
            return [dict(r, id='999') if r['slug'] == 'consumables' else r for r in rows]

        def stored_as_999(rows):
            return [dict(r, data=r['data'].replace('"lnl_spend_category": %s' % here, '"lnl_spend_category": 999'))
                    for r in rows]
        books = edited(exported(), {'spend_categories.csv': elsewhere, 'history.csv': stored_as_999})
        stored = list(csv.DictReader(io.StringIO(zipfile.ZipFile(books).read('history.csv').decode())))
        self.assertIn('"lnl_spend_category": 999', stored[0]['data'])
        emptied()
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        old = Version.objects.get_for_object_reference(ParsedTransaction, self.cost.pk).get(revision__comment='Tape settled')
        self.assertEqual(old.field_dict['lnl_spend_category_id'], here)

    def test_history_left_out_is_fine(self):
        books = exported(with_history=False)
        emptied()
        self.new_store()
        self.assertTrue(load.load(books, load.Options())[0].ok)


class EmptyBooksTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()
        self.books = exported()

    def test_books_that_are_not_empty_stop_it(self):
        report, log = load.load(self.books, load.Options())
        self.assertIsNone(log)
        self.assertIn('not empty', report.problems[0])
        self.assertEqual(ParsedTransaction.objects.count(), 3)

    def test_replacing_clears_them_first_and_a_check_of_it_changes_nothing(self):
        WorkdayTransaction.objects.create(operational_transaction='Extra', accounting_date=datetime.date(2026, 11, 1),
                                          net_amount=Decimal('-1.00'), memo='Only here')
        self.assertTrue(load.check(self.books, load.Options(replace=True)).ok)
        self.assertEqual(WorkdayTransaction.objects.count(), 4)
        self.new_store()
        report, log = load.load(self.books, load.Options(replace=True))
        self.assertTrue(report.ok, report.as_json())
        self.assertFalse(WorkdayTransaction.objects.filter(memo='Only here').exists())
        self.assertEqual(ParsedTransaction.objects.count(), 3)
        self.assertEqual(log.decisions['replace'], True)


class MatchingTests(ImportFixture, TestCase):
    """Nothing is guessed: what cannot be found stops the import, with a list, and the file says the way through."""

    def setUp(self):
        self.build()

    def test_an_event_that_is_not_here_stops_it_until_its_target_is_written_in(self):
        books = edited(exported(), {'events.csv': lambda rows: [dict(r, name='A Different Gala') for r in rows]})
        emptied()
        report, log = load.load(books, load.Options())
        self.assertIsNone(log)
        self.assertEqual([e['name'] for e in report.events], ['A Different Gala'])
        elsewhere = Event2019Factory.create(event_name='Somewhere else')
        books = edited(books, {'events.csv': lambda rows: [dict(r, target_id=str(elsewhere.pk)) for r in rows]})
        self.new_store()
        report, log = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(ParsedTransaction.objects.get(pk=self.entry.pk).linked_event_id, elsewhere.pk)

    def test_an_event_with_another_number_is_found_by_its_name_and_start(self):
        def renumber(rows):
            return [dict(r, event='99999') if r.get('event') == str(self.event.pk) else r for r in rows]
        books = edited(exported(), {'events.csv': lambda rows: [dict(r, id='99999') for r in rows],
                                    'entries.csv': renumber})
        emptied()
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(ParsedTransaction.objects.get(pk=self.entry.pk).linked_event_id, self.event.pk)

    def test_a_cell_a_spreadsheet_rewrote_stops_it_and_is_named(self):
        books = edited(exported(), {
            'workday_lines.csv': lambda rows: [dict(r, accounting_date='9/2/2026', net_amount='$5') for r in rows],
            'events.csv': lambda rows: [dict(r, target_id='the gala') for r in rows]})
        emptied()
        report, log = load.load(books, load.Options())
        self.assertIsNone(log)
        told = '\n'.join(report.problems)
        for words in ("workday_lines.csv: '9/2/2026' under accounting_date on row 2 can't be read",
                      "workday_lines.csv: '$5' under net_amount", "events.csv: 'the gala' under target_id on row 2"):
            self.assertIn(words, told)

    def test_a_sheet_saved_in_another_encoding_is_named(self):
        books = edited(exported(), {'events.csv': 'id,name\r\n1,Soirée\r\n'.encode('cp1252')})
        report, log = load.load(books, load.Options())
        self.assertIsNone(log)
        self.assertIn('events.csv could not be read', report.problems[0])

    def test_an_import_that_fails_part_way_leaves_no_receipts(self):
        books = exported()
        emptied()
        self.new_store()
        saved = []

        def fail(loader):
            saved.extend(loader.saved_files)
            raise RuntimeError('part way')
        with mock.patch.object(load.Loader, 'load_history', fail), self.assertRaises(RuntimeError):
            load.load(books, load.Options())
        self.assertTrue(saved)
        self.assertFalse([name for storage, name in saved if storage.exists(name)])

    def test_people_not_here_stop_it_or_are_left_blank_or_credited(self):
        books = edited(exported(), {'people.csv': lambda rows: rows + [{'username': 'nobodyhere'}],
                                    'entries.csv': lambda rows: [dict(r, created_by='nobodyhere') for r in rows]})
        emptied()
        report = load.check(books, load.Options())
        self.assertEqual(report.people, ['nobodyhere'])
        self.assertTrue(load.check(books, load.Options(people='blank')).ok)
        self.new_store()
        report, _ = load.load(books, load.Options(people='credit', credit_to='ttreasurer'))
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(ParsedTransaction.objects.get(pk=self.entry.pk).created_by, self.treasurer)

    def test_a_multibill_not_here_stops_it(self):
        books = exported()
        self.entry.linked_event = None
        self.entry.linked_multibill = self.multibill
        self.entry.save()
        books = exported()
        emptied()
        MultiBilling.objects.filter(pk=self.multibill.pk).update(name='Another name')
        report = load.check(books, load.Options())
        self.assertEqual(report.multibills, [{'id': self.multibill.pk, 'name': 'Fall films'}])


class FileTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()
        self.books = exported()
        emptied()

    def test_a_file_from_a_newer_lnldb_is_refused(self):
        manifest = json.loads(zipfile.ZipFile(self.books).read(fmt.MANIFEST))
        manifest['format_version'] = fmt.VERSION + 1
        report = load.check(edited(self.books, {fmt.MANIFEST: json.dumps(manifest).encode()}), load.Options())
        self.assertIn('newer lnldb', report.problems[0])

    def test_something_else_is_refused(self):
        self.assertIn('not a books file', load.check(io.BytesIO(b'not a zip'), load.Options()).problems[0])

    def test_a_changed_csv_is_named_and_unknown_columns_are_reported(self):
        books = edited(self.books, {'workday_lines.csv': lambda rows: [dict(r, color='blue') for r in rows]})
        report = load.check(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertTrue(any('workday_lines.csv was changed' in w for w in report.warnings))
        self.assertTrue(any('color' in w for w in report.warnings))

    def test_a_missing_column_takes_the_fields_default(self):
        books = edited(self.books, {'workday_lines.csv': lambda rows: [
            {k: v for k, v in r.items() if k != 'employee'} for r in rows]})
        report = load.check(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertTrue(any('no employee column' in n for n in report.notes))

    def test_figures_that_do_not_match_roll_everything_back(self):
        books = edited(self.books, {fmt.TOTALS: lambda rows: [
            dict(r, value='1.00') if (r['figure'], r['of']) == ('sum of amount', 'entries.csv') else r
            for r in rows]})
        self.new_store()
        report, log = load.load(books, load.Options())
        self.assertIsNone(log)
        self.assertEqual(report.figures[0]['figure'], 'sum of amount')
        self.assertFalse(ParsedTransaction.objects.exists())
        from django.conf import settings
        self.assertEqual([f for _r, _d, files in os.walk(settings.PRIVATE_MEDIA_ROOT) for f in files], [],
                         'the receipt it saved is deleted again')

    def test_reference_data_takes_the_files_values_and_missing_rows_are_made(self):
        SpendCategory.objects.filter(slug='consumables').update(description='Changed here')
        books = edited(self.books, {'spend_categories.csv': lambda rows: rows + [dict(rows[0], slug='new-one',
                                                                                     name='A new category')]})
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertNotEqual(SpendCategory.objects.get(slug='consumables').description, 'Changed here')
        self.assertTrue(SpendCategory.objects.filter(slug='new-one').exists())

    def test_a_target_is_matched_by_its_year_and_category(self):
        consumables = SpendCategory.objects.get(slug='consumables')
        SpendingTarget.objects.create(fiscal_year=2027, spend_category=consumables, amount=Decimal('500.00'), note='Tape')
        books = exported()
        SpendingTarget.objects.update(amount=Decimal('1.00'))
        SpendingTarget.objects.create(fiscal_year=2028, spend_category=consumables, amount=Decimal('7.00'))
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(list(SpendingTarget.objects.values_list('fiscal_year', 'amount', 'note')),
                         [(2028, Decimal('7.00'), ''), (2027, Decimal('500.00'), 'Tape')])

    def test_a_row_whose_number_is_taken_gets_another(self):
        bill = Billing.objects.first()
        RuleOverride.objects.create(content_type=ContentType.objects.get_for_model(Billing), object_id=bill.pk,
                                    rule='x', message='m', reason='r', pk=self.override.pk)
        self.new_store()
        report, _ = load.load(self.books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(report.renumbered, {'overrides.csv': 1})
        self.assertEqual(RuleOverride.objects.exclude(pk=self.override.pk).get().object_id, self.cost.pk)

    def test_an_override_the_file_lost_still_stops_the_import(self):
        books = edited(self.books, {'overrides.csv': lambda rows: rows[:-1]})
        self.new_store()
        report, log = load.load(books, load.Options())
        self.assertIsNone(log)
        self.assertEqual(report.figures[0]['of'], 'overrides.csv')

    def test_without_files_the_receipt_is_left_off_and_said(self):
        source = zipfile.ZipFile(self.books)
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as copy:
            for name in source.namelist():
                if not name.startswith(fmt.FILES):
                    copy.writestr(name, source.read(name))
        out.seek(0)
        self.new_store()
        report, _ = load.load(out, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertTrue(any('not in the file' in w for w in report.warnings))
        self.assertFalse(ParsedTransaction.objects.get(pk=self.cost.pk).receipt_file)


class RefundOrderTests(TestCase):

    def test_a_refund_comes_after_what_it_refunds(self):
        first, refund = ParsedTransaction(pk=5), ParsedTransaction(pk=2, refund_of_id=5)
        objs, stamps = load._refunded_first([refund, first], ['r', 'f'])
        self.assertEqual([o.pk for o in objs], [5, 2])
        self.assertEqual(stamps, ['f', 'r'])


class KeptFileTests(TestCase):
    """
    The promise: a books file of every format version, kept in ``finance/tests/books/v<n>/``, still imports. Never edit
    one; add a new one when ``format.VERSION`` goes up.
    """

    def kept(self, version):
        folder = os.path.join(KEPT, 'v%s' % version)
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as books:
            for root, _dirs, files in os.walk(folder):
                for name in files:
                    path = os.path.join(root, name)
                    books.write(path, os.path.relpath(path, folder).replace(os.sep, '/'))
        out.seek(0)
        return out

    def test_every_kept_version_still_imports(self):
        versions = sorted(int(name[1:]) for name in os.listdir(KEPT) if name.startswith('v'))
        self.assertEqual(versions[-1], fmt.VERSION, 'keep a file of the current version in finance/tests/books/')
        for version in versions:
            with self.subTest(version=version):
                books = self.kept(version)
                files = zipfile.ZipFile(books)
                for row in csv.DictReader(io.StringIO(files.read('people.csv').decode())):
                    UserFactory.create(username=row['username'])
                clients = {}
                for row in csv.DictReader(io.StringIO(files.read('clients.csv').decode())):
                    clients[row['id']] = OrgFactory.create(name=row['name'], pk=int(row['id']))
                for row in csv.DictReader(io.StringIO(files.read('events.csv').decode())):
                    start = datetime.datetime.fromisoformat(row['start'].replace('Z', '+00:00'))
                    Event2019Factory.create(pk=int(row['id']), event_name=row['name'], datetime_start=start,
                                            datetime_end=start + datetime.timedelta(hours=2),
                                            billing_org=clients.get(row['payer']))
                for row in csv.DictReader(io.StringIO(files.read('multibills.csv').decode())):
                    MultiBilling.objects.create(pk=int(row['id']), name=row['name'], amount=Decimal(row['amount']),
                                                date_billed=datetime.date.fromisoformat(row['date_billed']))
                folder = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, folder, True)
                with override_settings(MEDIA_ROOT=folder, PRIVATE_MEDIA_ROOT=folder):
                    report, log = load.load(books, load.Options())
                self.assertTrue(report.ok, report.as_json())
                self.assertEqual(report.counts['entries.csv'], ParsedTransaction.objects.count())
                self.assertEqual(log.format_version, version)


class AdminImportTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()
        self.books = exported().read()
        self.url = reverse('admin:finance_bookstransfer_import')
        self.root = UserFactory.create(username='root', is_staff=True, is_superuser=True)

    def upload(self, **extra):
        return self.client.post(self.url, {'books': SimpleUploadedFile('lnl-books.zip', self.books), **extra})

    def test_only_a_superuser_with_the_permission_may_import(self):
        officer = UserFactory.create(username='officer', is_staff=True, is_superuser=False)
        officer.user_permissions.add(*Permission.objects.filter(codename__in=('view_subledger', 'transfer_books')))
        self.client.force_login(officer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.upload().status_code, 403)

    def test_upload_check_then_import(self):
        emptied()
        self.new_store()
        self.client.force_login(self.root)
        self.assertContains(self.client.get(reverse('admin:finance_bookstransfer_changelist')), self.url)
        page = self.upload()
        self.assertContains(page, 'Nothing stops this import')
        self.assertFalse(ParsedTransaction.objects.exists())
        token = page.context['token']
        done = self.client.post(self.url, {'token': token, 'name': 'lnl-books.zip', 'people': 'stop',
                                           'action': 'import'})
        self.assertContains(done, 'was imported')
        self.assertEqual(ParsedTransaction.objects.count(), 3)
        self.assertEqual(BooksTransfer.objects.get(direction='import').by, self.root)
        self.assertIsNone(load.staged(token))

    def test_replacing_needs_the_words_typed(self):
        self.new_store()
        self.client.force_login(self.root)
        page = self.upload()
        self.assertContains(page, 'not empty')
        token = page.context['token']
        form = {'token': token, 'name': 'lnl-books.zip', 'people': 'stop', 'replace': 'on'}
        checked = self.client.post(self.url, dict(form, action='check'))
        self.assertContains(checked, 'Nothing stops this import')
        refused = self.client.post(self.url, dict(form, action='import'))
        self.assertContains(refused, 'to replace the books')
        self.assertFalse(BooksTransfer.objects.filter(direction='import').exists())
        done = self.client.post(self.url, dict(form, action='import', confirm=load.REPLACE_WORDS))
        self.assertContains(done, 'was imported')

    def test_a_token_that_is_not_an_upload_is_refused(self):
        self.client.force_login(self.root)
        page = self.client.post(self.url, {'token': 'finance/receipts/../../secret', 'action': 'check'})
        self.assertContains(page, 'no longer waiting')


class CommandTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.file = os.path.join(self.folder, 'books.zip')
        call_command('finance_books', 'export', '--output', self.file, stdout=io.StringIO())

    def test_check_then_import(self):
        out = io.StringIO()
        with self.assertRaises(CommandError):
            call_command('finance_books', 'check', self.file, stdout=out)
        self.assertIn('not empty', out.getvalue())
        out = io.StringIO()
        call_command('finance_books', 'check', self.file, '--replace', stdout=out)
        self.assertIn('Nothing stops this import', out.getvalue())
        self.new_store()
        out = io.StringIO()
        call_command('finance_books', 'import', self.file, '--replace', '--as', 'ttreasurer', stdout=out)
        self.assertIn('Imported', out.getvalue())
        self.assertEqual(BooksTransfer.objects.get(direction='import').by, self.treasurer)


class TakeBillingTests(ImportFixture, TestCase):
    """The move off the Treasurer's laptop: production is a copy of it from before, and the laptop's billing wins."""

    def setUp(self):
        from events.models import EventFee, Fee
        from finance.models import NoBillNeeded
        self.build()
        self.free = Event2019Factory.create(event_name='Free Talk', state='reviewed')
        NoBillNeeded.objects.create(event=self.free, reason='free', decided_by=self.treasurer)
        self.fee = EventFee.objects.create(event=self.event, fee=Fee.objects.create(name='Late'),
                                           frozen_percent=Decimal('10.00'))
        Event2019.objects.filter(pk=self.event.pk).update(prices_frozen_on=timezone.now(), entered_into_workday=True)
        with reversion.create_revision():
            reversion.set_comment('Paid')
            self.bill.save()
        self.books = exported()
        # Production, as it was before the laptop went on: the bill not paid yet, the event only reviewed, its
        # Workday fields not filled in, no No bill needed, a charge since dropped, and its own history of the bill.
        Billing.objects.filter(pk=self.bill.pk).update(date_paid=None, amount=Decimal('100.00'))
        Event2019.objects.filter(pk=self.event.pk).update(state='reviewed', worktag='', entered_into_workday=False)
        EventFee.objects.filter(pk=self.fee.pk).update(frozen_percent=Decimal('5.00'))
        NoBillNeeded.objects.all().delete()
        self.dropped = MultiBillingCharge.objects.create(multibilling=self.multibill, kind='flat', description='Old',
                                                        quantity=1, unit_price=Decimal('5.00'))
        self.only_here = Billing.objects.create(event=Event2019Factory.create(event_name='Late Show'),
                                                amount=Decimal('80.00'), date_billed=datetime.date(2026, 12, 1))
        emptied()
        self.new_store()

    def take(self, **options):
        report, log = load.load(self.books, load.Options(take_billing=True, **options))
        self.assertTrue(report.ok, report.as_json())
        return report, log

    def test_the_files_billing_is_written_over_this(self):
        from events.models import EventFee
        from finance.models import NoBillNeeded
        report, log = self.take()
        bill = Billing.objects.get(pk=self.bill.pk)
        self.assertEqual((bill.amount, bill.date_paid), (Decimal('120.00'), datetime.date(2026, 10, 20)))
        event = Event2019.objects.get(pk=self.event.pk)
        self.assertEqual((event.state, event.worktag, event.entered_into_workday), ('closed', '1234-GF', True))
        from events.models import StatusChange
        first, last = StatusChange.objects.filter(event=self.event).order_by('pk')
        self.assertEqual((last.to_state, last.at, last.by), ('closed', first.at, self.treasurer))
        self.assertEqual(EventFee.objects.get(pk=self.fee.pk).frozen_percent, Decimal('10.00'))
        self.assertEqual(NoBillNeeded.objects.get().event_id, self.free.pk)
        self.assertFalse(MultiBillingCharge.objects.filter(pk=self.dropped.pk).exists())
        self.assertTrue(log.decisions['take_billing'])
        # What production made since the copy is kept, and said.
        self.assertTrue(Billing.objects.filter(pk=self.only_here.pk).exists())
        self.assertTrue(any('not in the file' in w for w in report.warnings), report.warnings)
        self.assertFalse(any('are left out' in n for n in report.notes), report.notes)

    def test_the_categories_frozen_with_a_price_come_too(self):
        from events.models import Category, EventFee, ServiceInstance
        from events.tests.generators import ServiceFactory
        lights, power = Category.objects.create(name='Lanterns'), Category.objects.create(name='Hoists')
        line = ServiceInstance.objects.create(event=self.event, service=ServiceFactory.create(category=power),
                                              frozen_unit_price=Decimal('40.00'), frozen_category=lights)
        covers = {str(lights.pk): 'Lanterns'}
        lines, fees = ServiceInstance.objects.filter(pk=line.pk), EventFee.objects.filter(pk=self.fee.pk)
        fees.update(frozen_categories=covers)
        self.books = exported()

        def here():
            return lines.get().frozen_category, fees.get().frozen_categories
        lines.update(frozen_category=None)
        fees.update(frozen_categories=None)
        self.take()
        self.assertEqual(here(), (lights, covers))
        # A file from before categories were frozen says nothing about them.
        emptied()
        name = 'event_frozen_prices.csv'
        self.books = edited(self.books, {name: lambda rows: [
            {key: value for key, value in row.items() if key != 'categories'} for row in rows]})
        self.take()
        self.assertEqual(here(), (lights, covers))

    def test_a_bills_history_is_the_files_and_not_doubled(self):
        from reversion.models import Version
        self.take()
        versions = Version.objects.get_for_object(Billing.objects.get(pk=self.bill.pk))
        self.assertEqual([v.revision.comment for v in versions], ['Imported from books.zip', 'Paid'])

    def test_a_bill_for_another_event_here_stops_it(self):
        Billing.objects.filter(pk=self.bill.pk).update(event=Event2019Factory.create(event_name='Other'))
        report, log = load.load(self.books, load.Options(take_billing=True))
        self.assertIsNone(log)
        self.assertIn('another event', ' '.join(report.problems))
        self.assertIsNone(Billing.objects.get(pk=self.bill.pk).date_paid)

    def test_without_it_billing_here_is_left_alone(self):
        report, _ = load.load(self.books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertIsNone(Billing.objects.get(pk=self.bill.pk).date_paid)
        self.assertEqual(Event2019.objects.get(pk=self.event.pk).state, 'reviewed')

    def test_the_command_takes_it(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, 'books.zip')
        with open(path, 'wb') as out:
            out.write(self.books.getvalue())
        call_command('finance_books', 'import', path, '--take-billing', stdout=io.StringIO())
        self.assertEqual(Billing.objects.get(pk=self.bill.pk).amount, Decimal('120.00'))


class StagingTests(TestCase):

    def test_an_upload_left_a_day_is_cleared(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        with override_settings(MEDIA_ROOT=folder, PRIVATE_MEDIA_ROOT=folder):
            token = load.stage(io.BytesIO(b'books'))
            self.assertEqual(load.staged(token).read(), b'books')
            load.purge_staged(now=timezone.now() + datetime.timedelta(hours=25))
            self.assertIsNone(load.staged(token))
