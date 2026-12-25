"""
The books file's export (``finance/books/``): nothing in finance is left out by accident, the file holds what it says,
the same books make the same CSVs, and only those with ``transfer_books`` and ``view_subledger`` can take a copy.
"""
import csv
import datetime
import hashlib
import io
import json
import os
import shutil
import tempfile
import zipfile
from decimal import Decimal

import reversion

from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.db import models
from django.test import TestCase, override_settings
from django.urls import reverse

from events.models import StatusChange
from events.tests.generators import Event2019Factory, OrgFactory, UserFactory
from finance.books import format as fmt
from finance.books.export import write_books
from finance.models import (Billing, BillingEmail, BooksTransfer, MultiBilling, ParsedTransaction, RuleOverride,
                            TransactionStatus, WorkdayTransaction)
from finance.tests.util import category, fund


class FormatTests(TestCase):
    """The format covers every field of every finance model, and names only fields that exist."""

    def test_every_finance_field_is_a_column_or_left_out_with_a_reason(self):
        found = []
        for model in apps.get_app_config('finance').get_models():
            if (model.__name__, '*') in fmt.LEFT_OUT:
                continue
            sheet = fmt.BY_MODEL.get(model)
            if sheet is None:
                found.append('%s has no sheet' % model.__name__)
                continue
            used = {col.field for col in sheet.cols}
            for field in model._meta.get_fields():
                if field.many_to_many and field.concrete:
                    if field.remote_field.through not in fmt.BY_MODEL:
                        found.append('%s.%s has no sheet for its links' % (model.__name__, field.name))
                elif field.concrete and field.name not in used and (model.__name__, field.name) not in fmt.LEFT_OUT:
                    found.append('%s.%s' % (model.__name__, field.name))
        self.assertEqual(found, [], 'add a column to finance/books/format.py, or put it in LEFT_OUT with why')

    def test_every_column_names_a_field_that_exists(self):
        found = []
        for sheet in fmt.SHEETS:
            if sheet.model is None:
                continue
            for col in sheet.cols:
                try:
                    sheet.model._meta.get_field(col.field)
                except Exception:
                    found.append('%s %s' % (sheet.name, col.name))
        self.assertEqual(found, [])

    def test_links_point_at_sheets_that_exist_and_come_first(self):
        """A sheet links only to one before it (or itself), so an import can load them in order. An entry's multi-bill
        is the one link forward: the import finds it among the target's own, or takes billing first."""
        order = [sheet.name for sheet in fmt.SHEETS]
        found = [(sheet.name, col.name) for sheet in fmt.SHEETS for col in sheet.cols if col.how in ('row', 'key')
                 and (col.to not in order or order.index(col.to) > order.index(sheet.name))
                 and not (sheet.name == 'entries.csv' and col.to == 'multibills.csv')]
        self.assertEqual(found, [])
        for sheet in fmt.SHEETS:
            self.assertEqual(len(sheet.columns), len(set(sheet.columns)), sheet.name)

    def test_values_read_back_as_they_were_written(self):
        cases = [
            (models.DecimalField(max_digits=10, decimal_places=2), Decimal('-25.5'), '-25.50'),
            (models.DateField(), datetime.date(2026, 12, 11), '2026-12-11'),
            (models.DateTimeField(), datetime.datetime(2026, 12, 11, 14, 3, tzinfo=datetime.timezone.utc),
             '2026-12-11T14:03:00Z'),
            (models.BooleanField(), False, 'false'),
            (models.JSONField(), {'b': 1, 'a': ['x']}, '{"a":["x"],"b":1}'),
            (models.IntegerField(), 810, '810'),
            (models.CharField(), '=SUM(A1)', '=SUM(A1)'),
            (models.CharField(), '', ''),
            (models.DateField(null=True), None, ''),
        ]
        for field, value, text in cases:
            self.assertEqual(fmt.encode(field, value), text)
            self.assertEqual(fmt.decode(field, text), value)


class BooksFixture:
    """Invented books: a settled payment for a billed event, a receipt, a multi-bill and an emailed bill."""

    def build(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        moved = override_settings(MEDIA_ROOT=folder, PRIVATE_MEDIA_ROOT=folder)
        moved.enable()
        self.addCleanup(moved.disable)

        self.treasurer = UserFactory.create(username='ttreasurer')
        self.client_org = OrgFactory.create(name='Invented Society')
        self.event = Event2019Factory.create(event_name='Spring Gala', billing_org=self.client_org,
                                             state='closed', worktag='1234-GF', workday_fund=810)
        StatusChange.objects.create(event=self.event, to_state='closed', by=self.treasurer)
        self.bill = Billing.objects.create(event=self.event, amount=Decimal('120.00'),
                                           date_billed=datetime.date(2026, 10, 1), date_paid=datetime.date(2026, 10, 20))
        email = BillingEmail.objects.create(billing=self.bill, subject='Bill', message='Your bill')
        email.email_to_users.add(self.treasurer)
        email.email_to_orgs.add(self.client_org)
        self.multibill = MultiBilling.objects.create(name='Fall films', amount=Decimal('300.00'),
                                                     date_billed=datetime.date(2026, 9, 20), org=self.client_org)
        self.multibill.events.add(self.event)
        line = WorkdayTransaction.objects.create(
            operational_transaction='Internal Service Delivery: 1', accounting_date=datetime.date(2026, 10, 20),
            net_amount=Decimal('120.00'), memo='Lens and Lights services', imported_by=self.treasurer)
        self.entry = ParsedTransaction.objects.create(
            parent_transaction=line, amount=Decimal('120.00'), effective_date=datetime.date(2026, 10, 20),
            status=TransactionStatus.SETTLED, linked_event=self.event, fund_source=fund('legacy'),
            created_by=self.treasurer)
        spend = WorkdayTransaction.objects.create(
            operational_transaction='Supplier Invoice: 2', accounting_date=datetime.date(2026, 10, 2),
            net_amount=Decimal('-40.00'), memo='Gaffer tape, consumables')
        self.cost = ParsedTransaction.objects.create(
            parent_transaction=spend, amount=Decimal('-40.00'), effective_date=datetime.date(2026, 10, 2),
            status=TransactionStatus.SETTLED, fund_source=fund('legacy'), lnl_spend_category=category())
        self.cost.receipt_file.save('tape.pdf', ContentFile(b'%PDF receipt'))
        with reversion.create_revision():
            reversion.set_user(self.treasurer)
            reversion.set_comment('Tape settled')
            self.cost.description = 'Gaffer tape'
            self.cost.save()
        credit = WorkdayTransaction.objects.create(
            operational_transaction='Supplier Invoice: 3', accounting_date=datetime.date(2026, 10, 9),
            net_amount=Decimal('10.00'), memo='Gaffer tape returned')
        self.refund = ParsedTransaction.objects.create(
            parent_transaction=credit, amount=Decimal('10.00'), effective_date=datetime.date(2026, 10, 9),
            status=TransactionStatus.SETTLED, fund_source=fund('legacy'), lnl_spend_category=category(),
            refund_of=self.cost)
        self.override = RuleOverride.objects.create(
            content_type=ContentType.objects.get_for_model(ParsedTransaction), object_id=self.cost.pk,
            rule='partition-crossed', message='Money on the other side', reason='Paid back later',
            created_by=self.treasurer)

    def export(self, **options):
        out = io.BytesIO()
        log = write_books(out, **options)
        return zipfile.ZipFile(out), log


def rows(books, name):
    return list(csv.DictReader(io.StringIO(books.read(name).decode('utf-8'))))


class ExportTests(BooksFixture, TestCase):

    def setUp(self):
        self.build()

    def test_the_file_has_every_sheet_a_readme_a_manifest_and_totals(self):
        books, log = self.export(by=self.treasurer)
        names = set(books.namelist())
        self.assertTrue({sheet.name for sheet in fmt.SHEETS} <= names)
        self.assertTrue({fmt.README, fmt.MANIFEST, fmt.TOTALS} <= names)
        self.assertTrue(books.read(fmt.README).startswith(b'PRIVATE.'))
        manifest = json.loads(books.read(fmt.MANIFEST))
        self.assertEqual(manifest['format_version'], fmt.VERSION)
        self.assertEqual(manifest['exported_by'], 'ttreasurer')
        for name, info in manifest['files'].items():
            self.assertEqual(hashlib.sha256(books.read(name)).hexdigest(), info['sha256'], name)
        self.assertEqual(log.direction, BooksTransfer.EXPORT)
        self.assertEqual(log.by, self.treasurer)
        self.assertEqual(log.counts['entries.csv'], 3)

    def test_links_are_written_as_the_format_says(self):
        books, _ = self.export()
        entry = next(r for r in rows(books, 'entries.csv') if r['id'] == str(self.entry.pk))
        self.assertEqual(entry['fund'], 'legacy')
        self.assertEqual(entry['event'], str(self.event.pk))
        self.assertEqual(entry['created_by'], 'ttreasurer')
        self.assertEqual(entry['workday_line'], str(self.entry.parent_transaction_id))
        self.assertEqual(entry['amount'], '120.00')
        cost = next(r for r in rows(books, 'entries.csv') if r['id'] == str(self.cost.pk))
        self.assertEqual(cost['spend_category'], 'consumables')
        self.assertEqual(rows(books, 'events.csv'), [{
            'id': str(self.event.pk), 'name': 'Spring Gala', 'start': fmt.encode(None, self.event.datetime_start),
            'payer': str(self.client_org.pk), 'target_id': ''}])
        self.assertEqual([r['name'] for r in rows(books, 'clients.csv')], ['Invented Society'])
        self.assertIn({'username': 'ttreasurer', 'id': str(self.treasurer.pk)}, rows(books, 'people.csv'))
        self.assertEqual(rows(books, 'multibill_events.csv'),
                         [{'multibill': str(self.multibill.pk), 'event': str(self.event.pk)}])
        self.assertEqual(rows(books, 'bill_email_people.csv')[0]['person'], 'ttreasurer')

    def test_what_billing_wrote_on_the_event_comes_with_it(self):
        books, _ = self.export()
        billing = rows(books, 'event_billing.csv')[0]
        self.assertEqual((billing['status'], billing['closed_by'], billing['worktag'], billing['workday_fund']),
                         ('closed', 'ttreasurer', '1234-GF', '810'))

    def test_receipts_are_in_the_file_unless_left_out(self):
        books, log = self.export()
        path = self.cost.receipt_file.name
        self.assertEqual(books.read(fmt.FILES + path), b'%PDF receipt')
        self.assertTrue(log.with_files)
        books, log = self.export(with_files=False)
        self.assertFalse([n for n in books.namelist() if n.startswith(fmt.FILES)])
        self.assertFalse(log.with_files)
        self.assertIn(b'left out', books.read(fmt.README))

    def test_a_receipt_missing_from_storage_is_listed_not_fatal(self):
        self.cost.receipt_file.storage.delete(self.cost.receipt_file.name)
        books, log = self.export()
        self.assertEqual(log.report['missing_files'], [self.cost.receipt_file.name])
        self.assertEqual(json.loads(books.read(fmt.MANIFEST))['missing_files'], [self.cost.receipt_file.name])

    def test_frozen_prices_are_read_once_for_every_event(self):
        """ Each event's frozen lines were four queries of its own. """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from django.utils import timezone
        from events.models import Event2019, EventFee, Fee

        def frozen(name, percent):
            event = Event2019Factory.create(event_name=name, billing_org=self.client_org)
            Billing.objects.create(event=event, amount=Decimal('50.00'), date_billed=datetime.date(2026, 10, 1))
            EventFee.objects.create(event=event, fee=self.late, frozen_percent=Decimal(percent))
            Event2019.objects.filter(pk=event.pk).update(prices_frozen_on=timezone.now())
            return event

        def asked():
            with CaptureQueriesContext(connection) as queries:
                books, _ = self.export(with_files=False)
            return len(queries), rows(books, 'event_frozen_prices.csv')

        self.late = Fee.objects.create(name='Late')
        first = frozen('Fall Ball', '10.00')
        few, _ = asked()
        second, third = frozen('Winter Ball', '5.00'), frozen('Spring Ball', '7.50')
        many, written = asked()
        self.assertEqual(many, few)
        self.assertEqual([(row['event'], row['kind'], row['what'], row['frozen']) for row in written],
                         [(str(event.pk), 'fee', 'Late', percent) for event, percent in
                          ((first, '10.00'), (second, '5.00'), (third, '7.50'))])

    def test_the_same_books_make_the_same_csvs(self):
        first, _ = self.export()
        second, _ = self.export()
        for name in first.namelist():
            if name != fmt.MANIFEST:
                self.assertEqual(first.read(name), second.read(name), name)

    def test_totals_add_up_what_was_written(self):
        books, _ = self.export()
        totals = {(r['figure'], r['of']): r['value'] for r in rows(books, fmt.TOTALS)}
        self.assertEqual(totals[('rows', 'entries.csv')], '3')
        self.assertEqual(totals[('sum of amount', 'entries.csv')], '90.00')
        self.assertEqual(totals[('entries by fund', 'legacy')], '90.00')
        self.assertEqual(totals[('entries by fiscal year', '2027')], '90.00')
        self.assertTrue(any(figure.startswith('balances FY') for figure, _ in totals))

    def test_the_history_comes_with_it_unless_left_out(self):
        books, log = self.export()
        history = rows(books, 'history.csv')
        self.assertEqual([(h['record_file'], h['record_id']) for h in history], [('entries.csv', str(self.cost.pk))])
        self.assertIn('"description": "Gaffer tape"', history[0]['data'])
        revision = rows(books, 'revisions.csv')[0]
        self.assertEqual((revision['id'], revision['by'], revision['comment']),
                         (history[0]['revision'], 'ttreasurer', 'Tape settled'))
        books, log = self.export(with_history=False)
        self.assertEqual(rows(books, 'history.csv'), [])
        self.assertFalse(log.report['with_history'])

    def test_exporting_changes_nothing_but_the_log(self):
        before = (ParsedTransaction.objects.count(), Billing.objects.count(), WorkdayTransaction.objects.count())
        self.export()
        self.assertEqual(before, (ParsedTransaction.objects.count(), Billing.objects.count(),
                                  WorkdayTransaction.objects.count()))
        self.assertEqual(BooksTransfer.objects.count(), 1)


class AdminExportTests(BooksFixture, TestCase):

    def setUp(self):
        self.build()
        self.officer = UserFactory.create(username='officer', is_staff=True, is_superuser=False)
        self.officer.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_subledger', 'transfer_books', 'view_subledger_receipts')))
        self.url = reverse('admin:finance_bookstransfer_export')

    def test_someone_without_the_permission_cannot_export(self):
        staff = UserFactory.create(username='staff', is_staff=True, is_superuser=False)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'with_files': '1'}).status_code, 403)
        self.assertFalse(BooksTransfer.objects.exists())

    def test_it_needs_the_ledger_permission_too(self):
        staff = UserFactory.create(username='staff', is_staff=True, is_superuser=False)
        staff.user_permissions.add(Permission.objects.get(codename='transfer_books'))
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertFalse(BooksTransfer.objects.exists())

    def test_the_permission_exports_and_logs_who(self):
        self.client.force_login(self.officer)
        page = self.client.get(reverse('admin:finance_bookstransfer_changelist'))
        self.assertContains(page, self.url)
        self.assertContains(self.client.get(self.url), 'Export the books')
        response = self.client.post(self.url, {'with_files': '1', 'with_history': '1'})
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertIn('lnl-books-', response['Content-Disposition'])
        books = zipfile.ZipFile(io.BytesIO(b''.join(response.streaming_content)))
        self.assertIn('entries.csv', books.namelist())
        log = BooksTransfer.objects.get()
        self.assertEqual((log.by, log.with_files, log.report['with_history']), (self.officer, True, True))

    def test_the_receipts_need_the_permission_to_view_them(self):
        self.officer.user_permissions.remove(Permission.objects.get(codename='view_subledger_receipts'))
        self.client.force_login(self.officer)
        self.assertNotContains(self.client.get(self.url), 'name="with_files"')
        response = self.client.post(self.url, {'with_files': '1'})
        books = zipfile.ZipFile(io.BytesIO(b''.join(response.streaming_content)))
        self.assertEqual([name for name in books.namelist() if name.startswith('files/')], [])
        self.assertFalse(BooksTransfer.objects.get().with_files)

    def test_officers_hold_the_permission(self):
        call_command('loaddata', 'fixtures/groups.json', verbosity=0)
        self.assertTrue(Group.objects.get(name='Officer').permissions.filter(codename='transfer_books').exists())

    def test_the_migration_gives_officers_the_permission_and_keeps_what_they_had(self):
        import importlib
        from django.apps import apps as live
        migration = importlib.import_module('finance.migrations.0017_officers_transfer_books')
        officer = Group.objects.create(name='Officer')
        officer.permissions.add(Permission.objects.get(codename='view_subledger'))
        Permission.objects.filter(codename='transfer_books').delete()
        migration.grant_to_officers(live, None)
        self.assertEqual(set(officer.permissions.values_list('codename', flat=True)),
                         {'view_subledger', 'transfer_books'})


class CommandTests(BooksFixture, TestCase):

    def setUp(self):
        self.build()
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)

    def test_the_command_writes_the_file_and_refuses_to_overwrite_one(self):
        target = os.path.join(self.folder, 'books.zip')
        out = io.StringIO()
        call_command('finance_books', 'export', '--output', target, '--as', 'ttreasurer', stdout=out)
        self.assertIn('entries.csv', zipfile.ZipFile(target).namelist())
        self.assertEqual(BooksTransfer.objects.get().by, self.treasurer)
        with self.assertRaises(CommandError):
            call_command('finance_books', 'export', '--output', target, stdout=io.StringIO())
