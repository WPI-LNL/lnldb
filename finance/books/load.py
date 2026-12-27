"""
Reading a books file back in: check it, then load it into empty books, in one transaction.

``check`` and ``load`` run the same code; a check rolls everything back and only reports. Nothing is guessed: a link
the import cannot follow (an event, a client, a person, a multi-bill) stops it, with a list, before anything is kept.
The counts and sums in ``totals.csv`` must come out the same, or the import rolls back; its Balances are only compared
and listed. The plan is
``docs/plans/finance-books-transfer.md``; how it works is in ``docs/reference/finance.rst``, "The books file".

It loads settings, reference data, projects, funding requests and budgets, the ledger, overrides and their history.
Bills, multi-bills and what billing wrote on events are left out and the target keeps its own, with an entry's
multi-bill one the target already has, unless ``Options.take_billing`` writes the file's over them: the cut-over of the
one move off the Treasurer's laptop, whose database is a copy of production.
"""
import csv
import datetime
import hashlib
import io
import json
import logging
import zipfile
import zlib
from collections import Counter, defaultdict
from decimal import Decimal

from django.apps import apps
from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import FieldDoesNotExist
from django.core.files.base import ContentFile
from django.db import DataError, IntegrityError, transaction
from django.db.models import ForeignKey, Sum
from django.utils import timezone
from django.utils.crypto import get_random_string

from accounts.models import User
from data.storage import private_storage
from events.models import (BaseEvent, Category, Event2019, EventDiscount, EventFee, ExtraInstance, Organization,
                           ServiceInstance, StatusChange)
from finance import balances
from finance import models as finance
from finance.books import format as fmt
from finance.books.upgrades import upgrade
from finance.locks import lock_books
from finance.management.commands.import_real_events import imported_as
from finance.models import BooksTransfer, ReceiptFileField, fiscal_year_for, is_web_page

#: What has to be empty before an import, unless the books are replaced. Reference data and bills may be there: a new
#: install seeds the first, and production has the second.
LEDGER = [finance.ParsedTransaction, finance.Encumbrance, finance.PurchaseOrderLine, finance.PurchaseOrder,
          finance.WorkdayTransaction, finance.FRLineItem, finance.BudgetCategory, finance.FundingRequest,
          finance.FundTransfer, finance.FiscalYearClose, finance.BalanceCheckpoint]

#: The sheets loaded with their ids: everything after the reference data, up to and including the overrides, that is
#: not billing. Reference data (``REFERENCE``) is matched by slug or code instead.
LOADED = ['projects.csv', 'funding_requests.csv', 'budget_categories.csv', 'funding_request_lines.csv',
          'workday_lines.csv', 'purchase_orders.csv', 'purchase_order_lines.csv', 'encumbrances.csv', 'entries.csv',
          'checkpoints.csv', 'year_closes.csv', 'transfers.csv', 'overrides.csv']
REFERENCE = ['settings.csv', 'workday_funds.csv', 'accounts.csv', 'spend_categories.csv', 'funds.csv', 'revenue_sources.csv',
             'service_colours.csv', 'column_aliases.csv', 'suggestion_rules.csv', 'spending_targets.csv']
#: Reference data with no slug or code: the fields that say a row here is the one in the file.
MATCHED = {'suggestion_rules.csv': ('match_field', 'match_mode', 'pattern', 'spend_category_id'),
           'spending_targets.csv': ('fiscal_year', 'spend_category_id')}
#: Read, so a file that has them is a whole file, and left alone unless ``Options.take_billing``.
BILLING = ['bills.csv', 'multibills.csv', 'multibill_events.csv', 'multibill_charges.csv', 'bill_emails.csv',
           'bill_email_people.csv', 'bill_email_clients.csv', 'multibill_emails.csv', 'multibill_email_people.csv',
           'multibill_email_clients.csv', 'no_bill_needed.csv', 'event_billing.csv', 'event_frozen_prices.csv']

#: Billing written over the target's with ``Options.take_billing``, in this order, before the ledger: entries link to
#: multi-bills, and MySQL checks each link as it is written.
TAKEN = ['multibills.csv', 'multibill_charges.csv', 'bills.csv', 'bill_emails.csv', 'multibill_emails.csv',
         'no_bill_needed.csv']
TAKEN_LINKS = {'multibill_events.csv': ('multibill', 'multibills.csv'),
               'bill_email_people.csv': ('bill_email', 'bill_emails.csv'),
               'bill_email_clients.csv': ('bill_email', 'bill_emails.csv'),
               'multibill_email_people.csv': ('multibill_email', 'multibill_emails.csv'),
               'multibill_email_clients.csv': ('multibill_email', 'multibill_emails.csv')}

#: The history of these comes in only with ``Options.take_billing``.
BILLING_HISTORY = ['bills.csv', 'multibills.csv', 'multibill_charges.csv', 'no_bill_needed.csv']

#: The words that must be typed to replace books that are not empty.
REPLACE_WORDS = 'replace the books'

#: Where an upload waits between the check and the import, and for how long.
STAGING_DIR = 'finance/books_staged'
STAGING_HOURS = 24

#: The most a books file is read: its sheets, manifest and totals together once unpacked, and any one stored file.
#: Real books are a small part of this.
MAX_SHEETS_BYTES = 200 * 1024 * 1024
MAX_STORED_BYTES = 200 * 1024 * 1024

#: Where finance keeps its files in the private store. A stored file named anywhere else is not one of the books'.
OWN_FILES = 'finance/'

#: What ``Loader.rewrite`` says of a past version that is not a row of its own record, which is left out.
NOT_ITS_OWN = 'not its own'

#: What reading one file out of a zip raises when the zip is damaged, or packed in a way this Python cannot unpack.
DAMAGED = (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError)


class Options:
    """
    The choices on the check page. ``people`` is what to do with a username the target does not have: ``stop``,
    ``blank`` (leave those rows with no one) or ``credit`` (give them to ``credit_to``). ``replace`` clears the
    target's ledger first. ``take_billing`` writes the file's billing over the target's: the cut-over of the one move
    off the Treasurer's laptop, a copy of production, so the ids are the same (see ``take_billing``).
    """

    def __init__(self, people='stop', credit_to='', replace=False, take_billing=False):
        self.people = people
        self.credit_to = credit_to
        self.replace = replace
        self.take_billing = take_billing

    def as_json(self):
        return {'people': self.people, 'credit_to': self.credit_to, 'replace': self.replace,
                'take_billing': self.take_billing}


class Report:
    """What a check or an import found. ``problems`` stop it; everything else is for reading."""

    def __init__(self):
        self.problems, self.warnings, self.notes = [], [], []
        self.events, self.clients, self.people, self.multibills = [], [], [], []
        self.counts, self.renumbered = {}, {}
        self.figures, self.balances = [], []
        self.manifest = {}

    @property
    def ok(self):
        return not (self.problems or self.events or self.clients or self.people or self.multibills)

    def as_json(self):
        return {name: getattr(self, name) for name in (
            'problems', 'warnings', 'notes', 'events', 'clients', 'people', 'multibills', 'counts', 'renumbered',
            'figures', 'balances')}


class BooksFile:
    """A books file opened and read: its manifest, its sheets as lists of row dicts, and its stored files."""

    def __init__(self, fileobj, report):
        self.report = report
        self.sheets, self.headers = {}, {}
        self.sha256 = fmt.file_sha256(fileobj)
        try:
            self.zip = zipfile.ZipFile(fileobj)
            if sum(info.file_size for info in self.zip.infolist()
                   if not info.filename.startswith(fmt.FILES)) > MAX_SHEETS_BYTES:
                self.manifest = None
                report.problems.append("This file's sheets unpack to more than %s MB, far more than the books hold, so "
                                       "it was not read." % (MAX_SHEETS_BYTES // (1024 * 1024)))
                return
            self.manifest = json.loads(self.member(fmt.MANIFEST))
            if not isinstance(self.manifest, dict):
                raise ValueError
        except (KeyError, ValueError) + DAMAGED:
            self.manifest = None
            report.problems.append("This is not a books file: it is not a zip with a manifest.json in it.")
            return
        report.manifest = {k: self.manifest.get(k) for k in (
            'format_version', 'lnldb_release', 'exported_at', 'exported_by', 'with_files', 'missing_files')}
        if self.manifest.get('format') != 'lnl-books':
            report.problems.append("This is not a books file: its manifest does not say lnl-books.")
            self.manifest = None
            return
        version = self.manifest.get('format_version')
        if isinstance(version, int) and version < 1:
            report.problems.append("This is not a books file: its manifest gives no format version this lnldb knows.")
            self.manifest = None
            return
        if not isinstance(version, int) or version > fmt.VERSION:
            report.problems.append(
                "This file was made by a newer lnldb (books format %s). This one reads up to format %s: update it "
                "first." % (version, fmt.VERSION))
            self.manifest = None
            return
        listed = self.manifest.get('files')
        # A manifest written by something else may list its files another way; only what reads as ours is gone by.
        listed = {name: about for name, about in listed.items() if isinstance(about, dict)} \
            if isinstance(listed, dict) else {}
        names = set(self.zip.namelist())
        for sheet in fmt.SHEETS:
            if sheet.name not in names:
                if sheet.name in listed:
                    report.problems.append("%s is listed in the manifest but missing from the zip." % sheet.name)
                self.sheets[sheet.name], self.headers[sheet.name] = [], sheet.columns
                continue
            data = self.unpacked(sheet.name)
            if data is not None:
                self.read_sheet(sheet, data, listed)
        if len(self.sheets) < len(fmt.SHEETS):
            self.manifest = None  # one could not be read, so there is nothing to check the rest against
            return
        self.sheets = upgrade(self.sheets, version, fmt.VERSION)
        self.totals = []
        if fmt.TOTALS in names:
            try:
                self.totals = list(csv.DictReader(io.StringIO((self.unpacked(fmt.TOTALS) or b'').decode('utf-8-sig'))))
            except (UnicodeDecodeError, csv.Error) as error:
                report.problems.append("%s could not be read (%s). Save it as a UTF-8 CSV." % (fmt.TOTALS, error))
        if not self.totals:
            report.warnings.append("The file has no totals.csv, or it is empty, so the import cannot check its "
                                   "figures.")

    def member(self, name):
        """One file of the zip, read a piece at a time, so that no more of it is unpacked than the size it gives for
        itself: the size the limits above go by."""
        with self.zip.open(name) as packed:
            return b''.join(iter(lambda: packed.read(1024 * 1024), b''))

    def unpacked(self, name):
        """One file of the zip, or None, with a problem reported, when the zip is damaged there."""
        try:
            return self.member(name)
        except DAMAGED as error:
            self.report.problems.append("%s could not be unpacked (%s): the zip is damaged. Download or copy the "
                                        "books file again." % (name, error))
            return None

    def read_sheet(self, sheet, data, listed):
        """One sheet's rows and column names, from its bytes, with what is odd about it reported: changed since the
        export (``listed`` is the manifest's list of files), not readable, or with columns that differ from this
        lnldb's. A sheet that can't be read is left out of ``sheets``."""
        report = self.report
        if sheet.name in listed and hashlib.sha256(data).hexdigest() != listed[sheet.name].get('sha256'):
            report.warnings.append("%s was changed after it was exported." % sheet.name)
        try:
            reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig')))
            self.headers[sheet.name] = reader.fieldnames or []
            self.sheets[sheet.name] = list(reader)
        except (UnicodeDecodeError, csv.Error) as error:
            report.problems.append("%s could not be read (%s). Save it as a UTF-8 CSV." % (sheet.name, error))
            return
        unknown = [c for c in self.headers[sheet.name] if c not in sheet.columns and c not in sheet.retired]
        if unknown:
            report.warnings.append("%s has columns this lnldb does not know, which were left out: %s." % (
                sheet.name, ', '.join(unknown)))
        absent = [c for c in sheet.columns if c not in self.headers[sheet.name]]
        if self.sheets[sheet.name] and sheet.columns[0] in absent:
            # The column its rows are told apart by. A spreadsheet that lost it has lost which row is which.
            report.problems.append("%s has no %s column." % (sheet.name, sheet.columns[0]))
        if absent and sheet.model is not None:
            report.notes.append("%s has no %s column; those fields take their defaults." % (
                sheet.name, ', '.join(absent)))

    def stored(self, name):
        """A stored file's bytes, or None if the zip does not have it. Checked against the manifest's SHA-256."""
        path = fmt.FILES + name
        try:
            if self.zip.getinfo(path).file_size > MAX_STORED_BYTES:
                self.report.problems.append("%s is larger than %s MB, so it was not read." % (
                    path, MAX_STORED_BYTES // (1024 * 1024)))
                return None
        except KeyError:
            return None
        data = self.unpacked(path)
        if data is None:
            return None
        hashes = self.manifest.get('stored_files')
        expected = hashes.get(path) if isinstance(hashes, dict) else None
        if expected and hashlib.sha256(data).hexdigest() != expected:
            self.report.warnings.append("%s was changed after it was exported." % path)
        return data


class RolledBack(Exception):
    """Raised inside the transaction to undo a check, or an import that found a problem after it started."""


class Loader:
    """One check or import under way."""

    def __init__(self, books, options, report):
        self.books, self.options, self.report = books, options, report
        self.ids = defaultdict(dict)     # sheet name -> {file id: target id}
        self.keys = defaultdict(dict)    # sheet name -> {slug or code: target id}
        self.users, self.events, self.clients, self.multibills = {}, {}, {}, {}
        self.saved_files = []
        # Named by a row and not in the zip. Billing's kept invoices are read before the rows are.
        self.missing_files = []
        self.web_pages = []
        self.write_files = False
        self.keep = None
        self.loaded = LOADED + (TAKEN if options.take_billing else [])

    # -- before anything is written -----------------------------------------------------------------------------------
    def check_cells(self):
        """Every cell that holds more than text (a number, an amount, a date, true or false) must read as one: a file
        saved again by a spreadsheet can have them written another way. One problem for each column, naming the first."""
        for name, column, field in _typed_columns():
            if name in BILLING and not self.options.take_billing:
                continue
            bad = self.unreadable(name, column, field)
            if bad:
                self.report.problems.append("%s: %r under %s on row %s can't be read%s." % (
                    name, bad[0][1], column, bad[0][0],
                    ", nor can %s more in that column" % (len(bad) - 1) if len(bad) > 1 else ''))

    def unreadable(self, name, column, field):
        """``[(row number, text)]`` for the cells of one column that don't read as ``field`` holds them. An empty cell
        reads, but not as the id of a row that is linked to by its id, which has to be a number above zero."""
        bad = []
        numbered = column == 'id' and fmt.BY_NAME[name].key is None and column in self.books.headers[name]
        for number, row in enumerate(self.books.sheets[name], start=2):
            text = row.get(column)
            if not text:
                if numbered:
                    bad.append((number, text or ''))
                continue
            try:
                value = fmt.decode(field, text)
                if numbered and value < 1:
                    raise ValueError(text)
            except (ValueError, KeyError, ArithmeticError):
                bad.append((number, text))
        return bad

    def check_empty(self):
        """The ledger must be empty, unless the books are being replaced; then it is cleared here."""
        found = [(model, model._base_manager.count()) for model in LEDGER]
        found = [(model, n) for model, n in found if n]
        if not found:
            return
        listed = ', '.join('%s %s' % (n, model._meta.verbose_name_plural) for model, n in found)
        if not self.options.replace:
            self.report.problems.append(
                "The books here are not empty (%s). An import only goes into empty books; a superuser can replace "
                "them." % listed)
            return
        self.report.notes.append("The books that were here are replaced: %s." % listed)
        ledger_types = [ContentType.objects.get_for_model(m, for_concrete_model=False) for m in LEDGER]
        finance.RuleOverride.objects.filter(content_type__in=ledger_types).delete()
        # Their history goes with them: the imported rows take the same ids, and would show it as their own.
        from reversion.models import Version
        Version.objects.filter(content_type__in=ledger_types).delete()
        entries = finance.ParsedTransaction._base_manager
        while entries.filter(refund_of__isnull=False).exists():
            # A refund cannot be left without what it refunds, so refunds go first, the last in a chain before the rest.
            refunded = entries.filter(refund_of__isnull=False).values_list('refund_of_id', flat=True)
            if not entries.filter(refund_of__isnull=False).exclude(pk__in=list(refunded)).delete()[0]:
                # A loop of refunds has no last one, and this went round for good.
                self.report.problems.append(
                    "Entries here refund each other in a loop (%s), so the books cannot be cleared. Take the refund "
                    "off one of them first." % ', '.join(str(pk) for pk in sorted(set(refunded))))
                return
        for model in LEDGER:
            model._base_manager.all().delete()

    def match_people(self):
        """Usernames in people.csv, found in the target, or handled as the options say."""
        names = [row['username'] for row in self.books.sheets['people.csv'] if row.get('username')]
        found = dict(User.objects.filter(username__in=names).values_list('username', 'pk'))
        credit = None
        if self.options.people == 'credit':
            credit = User.objects.filter(username=self.options.credit_to).first()
            if credit is None:
                self.report.problems.append("There is no one here with the username %r to credit those rows to." %
                                            self.options.credit_to)
        for name in names:
            if name in found:
                self.users[name] = found[name]
            elif self.options.people == 'blank':
                self.users[name] = None
            elif self.options.people == 'credit' and credit is not None:
                self.users[name] = credit.pk
            elif self.options.people == 'stop':
                self.report.people.append(name)

    def match_events(self):
        """
        Each event in events.csv, found in the target: by the target id typed into the file, else by the same id with
        the same name and start, else by the marker ``import_real_events`` writes, else by exactly one event with that
        name and start.
        """
        rows = self.books.sheets['events.csv']
        targets = {e.pk: e for e in BaseEvent.objects.non_polymorphic().filter(
            pk__in=[_int(r.get('target_id')) or _int(r['id']) for r in rows])}
        for row in rows:
            old, start = _int(row['id']), row.get('start', '')
            chosen = _int(row.get('target_id'))
            if chosen:
                if chosen in targets:
                    self.events[old] = chosen
                else:
                    self.report.problems.append("events.csv names event %s for event %s, and there is no event %s "
                                                "here." % (chosen, old, chosen))
                continue
            same = targets.get(old)
            if same is not None and same.event_name == row.get('name') and fmt.encode(None, same.datetime_start) == start:
                self.events[old] = old
                continue
            marked = imported_as(old)
            if len(marked) == 1:
                self.events[old] = marked[0]
                continue
            named = [e.pk for e in BaseEvent.objects.non_polymorphic().filter(event_name=row.get('name'))
                     if fmt.encode(None, e.datetime_start) == start][:2]
            if len(named) == 1:
                self.events[old] = named[0]
                continue
            self.report.events.append({'id': old, 'name': row.get('name', ''), 'start': start})

    def match_clients(self):
        """Each client in clients.csv: the target id typed in, else the same id and name, else exactly one by name."""
        for row in self.books.sheets['clients.csv']:
            old, chosen = _int(row['id']), _int(row.get('target_id'))
            if chosen:
                if Organization.objects.filter(pk=chosen).exists():
                    self.clients[old] = chosen
                else:
                    self.report.problems.append("clients.csv names client %s for client %s, and there is no client "
                                                "%s here." % (chosen, old, chosen))
                continue
            if Organization.objects.filter(pk=old, name=row.get('name')).exists():
                self.clients[old] = old
                continue
            named = list(Organization.objects.filter(name=row.get('name')).values_list('pk', flat=True)[:2])
            if len(named) == 1:
                self.clients[old] = named[0]
            else:
                self.report.clients.append({'id': old, 'name': row.get('name', '')})

    def match_multibills(self):
        """
        The multi-bills entries link to, found among the target's own (unless the file's billing is taken): the same
        id with the same name, date and amount.
        """
        wanted = {_int(r['multibill']) for r in self.books.sheets['entries.csv'] if r.get('multibill')}
        rows = {_int(r['id']): r for r in self.books.sheets['multibills.csv']}
        for old in sorted(wanted):
            row = rows.get(old)
            here = finance.MultiBilling._base_manager.filter(pk=old).first()
            if row and here and here.name == row['name'] and fmt.encode(None, here.date_billed) == row['date_billed'] \
                    and fmt.encode(here._meta.get_field('amount'), here.amount) == row['amount']:
                self.multibills[old] = old
            else:
                self.report.multibills.append({'id': old, 'name': row['name'] if row else ''})

    # -- reference data -------------------------------------------------------------------------------------------------
    def load_reference(self):
        """Settings, and reference data matched by slug or code: the file's values are taken, missing rows made."""
        rows = self.books.sheets['settings.csv']
        if rows:
            settings = finance.FinanceSettings._base_manager.first() or finance.FinanceSettings()
            self.fill(settings, fmt.BY_NAME['settings.csv'], rows[0], skip=('id',))
            settings.save()
            if not self.books.sheets['workday_funds.csv']:
                self.mark_student_fund(_int(rows[0].get('student_org_workday_fund')))
        for name in REFERENCE[1:]:
            if name in MATCHED:
                self.load_matched(name)
                continue
            sheet = fmt.BY_NAME[name]
            made = taken = 0
            for row in self.books.sheets[name]:
                key = row.get(sheet.key, '')
                obj = self.reference_row(sheet, row, key)
                if obj is None:
                    continue
                made += obj.pk is None
                taken += obj.pk is not None
                try:
                    with transaction.atomic():
                        obj.save()
                except IntegrityError as error:
                    self.report.problems.append("%s: %r could not be saved here (%s)." % (name, key, error))
                    continue
                self.keys[name][key] = obj.pk
                if _int(row.get('id')):
                    self.ids[name][_int(row['id'])] = obj.pk
            self.report.counts[name] = made + taken
            if made:
                self.report.notes.append("%s: %s made here, %s matched." % (name, made, taken))

    @staticmethod
    def mark_student_fund(number):
        """A file from before the funds were rows says which one marks a student organization in its settings."""
        if number is None:
            return
        finance.WorkdayFund.objects.exclude(number=number).filter(is_student_org=True).update(is_student_org=False)
        finance.WorkdayFund.objects.update_or_create(number=number, defaults={'is_student_org': True}, create_defaults={
            'is_student_org': True, 'name': 'Student Organization'})
        finance.reset_finance_cache('workday_funds')

    def reference_row(self, sheet, row, key):
        """The row here that one row of reference data is for, with the file's values and not yet saved: the one with
        its slug or code, or a new one. None, with a warning, for a service color whose category is not here."""
        if sheet.key != 'category':
            obj = sheet.model._base_manager.filter(**{sheet.key: key}).first() or sheet.model()
            self.fill(obj, sheet, row, skip=('id',))
            return obj
        category = Category.objects.filter(name=key).first()
        if category is None:
            self.report.warnings.append("No service category here is called %r, so its color was "
                                        "left out." % key)
            return None
        obj = sheet.model._base_manager.filter(category=category).first() or sheet.model(category=category)
        self.fill(obj, sheet, row, skip=('category', 'id'))
        return obj

    def load_matched(self, name):
        """Suggestion rules and spending targets: each written over the row here with the same ``MATCHED`` fields, or made."""
        sheet = fmt.BY_NAME[name]
        for row in self.books.sheets[sheet.name]:
            obj = sheet.model()
            self.fill(obj, sheet, row, skip=('id',))
            same = sheet.model._base_manager.filter(**{field: getattr(obj, field) for field in MATCHED[name]}).first()
            if same is not None:
                obj.pk = same.pk
            obj.save()
        self.report.counts[sheet.name] = len(self.books.sheets[sheet.name])

    # -- the rows ---------------------------------------------------------------------------------------------------------
    def fill(self, obj, sheet, row, skip=()):
        """Set ``obj``'s fields from one row. A column the file does not have leaves the field as it is."""
        for col in sheet.cols:
            if col.name in skip or col.name not in row or row[col.name] is None:
                continue
            field = sheet.model._meta.get_field(col.field)
            setattr(obj, field.attname, self.value(sheet, col, field, row[col.name]))

    def value(self, sheet, col, field, text):
        """One cell, as the target has it: a value decoded, or a link followed to the target's row."""
        if col.how == 'value':
            if col.name == 'id':
                return self.ids[sheet.name][_int(text)]
            return fmt.decode(field, text)
        if text == '':
            return None if col.how != 'file' else ''
        if col.how == 'row':
            if col.to == 'multibills.csv':
                return self.mentioned(sheet, self.multibills, _int(text), 'multi-bill %s' % text, 'multibills.csv')
            found = self.ids[col.to].get(_int(text))
            if found is None:
                self.report.problems.append("%s points at %s row %s, which is not in the file." % (
                    sheet.name, col.to, text))
            return found
        if col.how == 'key':
            if text not in self.keys[col.to]:
                self.report.problems.append("%s names %r, which is not in %s." % (sheet.name, text, col.to))
            return self.keys[col.to].get(text)
        if col.how == 'event':
            return self.mentioned(sheet, self.events, _int(text), 'event %s' % text, 'events.csv')
        if col.how == 'client':
            return self.mentioned(sheet, self.clients, _int(text), 'client %s' % text, 'clients.csv')
        if col.how == 'user':
            return self.mentioned(sheet, self.users, text, repr(text), 'people.csv')
        if col.how == 'file':
            return self.file(field, text)
        if col.how == 'record':
            target = fmt.BY_NAME.get(text)
            if target is None or target.model is None:
                return None
            return ContentType.objects.get_for_model(target.model, for_concrete_model=False).pk
        raise ValueError('Unknown column kind %r' % col.how)

    def mentioned(self, sheet, found, key, words, listed_in):
        """Where an event, a client or a person that a row names is here (``found``, from the file's own list of them).
        One that list does not have stops the import, said once for each sheet: a link is never dropped quietly. The
        lists are filled in by hand when the import cannot find something, and a row is easily deleted there."""
        if key not in found:
            problem = "%s names %s, which is not in %s." % (sheet.name, words, listed_in)
            if problem not in self.report.problems:
                self.report.problems.append(problem)
        return found.get(key)

    def person(self, name, username):
        """The account here of the person a cell of the sheet ``name`` gives, or None for an empty cell."""
        if not username:
            return None
        return self.mentioned(fmt.BY_NAME[name], self.users, username, repr(username), 'people.csv')

    def file(self, field, name):
        """A stored file from the zip, saved into the target's storage, and the name it was saved under. A check saves
        nothing and gives the name back. A file the zip does not have keeps its name if the target's storage already
        has it and the books are not being replaced; otherwise the row has none, and the file is noted as missing.
        A receipt that is a web page is kept, and noted.
        Only a name inside finance's own folder is one of the books' files: any other stops the import."""
        if not name.startswith(OWN_FILES) or '..' in name.split('/') or '\\' in name:
            self.report.problems.append("%r is not the name of one of finance's stored files, which are all under "
                                        "%s." % (name, OWN_FILES))
            return ''
        data = self.books.stored(name)
        if data is None and (self.options.replace or not field.storage.exists(name)):
            self.missing_files.append(name)
            return ''
        if isinstance(field, ReceiptFileField) and is_web_page(name):
            self.web_pages.append(name)
        if data is None or not self.write_files:
            return name
        saved = field.storage.save(name, ContentFile(data))
        self.saved_files.append((field.storage, saved))
        return saved

    def number(self, sheet):
        """Give each of a sheet's rows its id here: its own where that is free, else the next free one."""
        taken = set(sheet.model._base_manager.values_list('pk', flat=True))
        rows = self.books.sheets[sheet.name]
        olds = [_int(row['id']) for row in rows]
        following = max(taken | set(olds) | {0}) + 1
        renumbered = 0
        for old in olds:
            if old not in taken:
                self.ids[sheet.name][old] = old
            else:
                self.ids[sheet.name][old] = following
                following += 1
                renumbered += 1
        if renumbered:
            self.report.renumbered[sheet.name] = renumbered

    def load_rows(self):
        """Every row sheet, in order, written as it is: no form's checks, and timestamps kept."""
        for name in LOADED:
            sheet = fmt.BY_NAME[name]
            if name == 'projects.csv':
                self.load_projects(sheet)
            else:
                self.load_sheet(sheet)
        if self.fingerprints:
            self.report.warnings.append(
                "%s Workday lines have a different fingerprint under this lnldb's rules than they had when exported, "
                "so uploading a Workday export with them again would not skip them." % self.fingerprints)
        if self.missing_files:
            self.report.warnings.append("%s receipts or kept invoices are not in the file, so their rows have none: "
                                        "%s." % (len(self.missing_files), ', '.join(self.missing_files)))
        if self.web_pages:
            self.report.warnings.append("Receipts that are web pages: %s. They are kept. Save each as a PDF and attach "
                                        "that in its place." % ', '.join(self.web_pages))

    def load_sheet(self, sheet):
        """One sheet's rows, each with its id here (``number``), written in one go, then given the file's timestamps."""
        name = sheet.name
        self.number(sheet)
        objs, stamps = [], []
        stamped = [f for f in sheet.model._meta.concrete_fields
                   if getattr(f, 'auto_now', False) or getattr(f, 'auto_now_add', False)]
        for row in self.books.sheets[name]:
            if name == 'overrides.csv':
                row = self.override_row(sheet, row)
                if row is None:
                    continue
            obj = sheet.model()
            self.fill(obj, sheet, row)
            objs.append(obj)
            stamps.append({f.attname: getattr(obj, f.attname) for f in stamped
                           if stamped and row.get(_column(sheet, f))})
        if name == 'entries.csv':
            objs, stamps = _refunded_first(objs, stamps)
        for obj in objs:
            if name == 'workday_lines.csv' and obj.compute_fingerprint() != obj.row_fingerprint:
                self.fingerprints += 1
        sheet.model._base_manager.bulk_create(objs, batch_size=500)
        for obj, stamp in zip(objs, stamps):
            if stamp:
                sheet.model._base_manager.filter(pk=obj.pk).update(**stamp)
        self.report.counts[name] = len(objs)

    def override_row(self, sheet, row):
        """An override's row, pointed at the id its record has here. None, with a warning, for one left out: its
        record is not imported yet, or is not in the file."""
        record = fmt.BY_NAME.get(row.get('record_file', ''))
        if record is None or record.name not in self.ids:
            self.report.warnings.append("An override on %s %s was left out: that record is not "
                                        "imported yet." % (row.get('record_file'), row.get('record_id')))
            self.leave_out(sheet, row)
            return None
        target = self.ids[record.name].get(_int(row['record_id']))
        if target is None:
            # As a removed Workday line leaves one: the line is gone, and this says what it was and why.
            self.report.warnings.append("An override on %s %s was left out: that row is not in the "
                                        "file. It said: %s (%s)." % (record.name, row.get('record_id'),
                                                                     row.get('message'), row.get('reason')))
            self.leave_out(sheet, row)
            return None
        return dict(row, record_id=str(target))

    def leave_out(self, sheet, row):
        """Note a row left out on purpose, with a warning: ``check_figures`` doesn't miss it, and its history isn't kept."""
        self.left_out[sheet.name] += 1
        del self.ids[sheet.name][_int(row['id'])]

    def load_projects(self, sheet):
        """Projects, parents first: one here with the same name under the same parent is used, the rest are made
        (with their own id where it is free), and the tree is rebuilt."""
        taken = set(finance.ProjectTag._base_manager.values_list('pk', flat=True))
        rows = self.books.sheets[sheet.name]
        following = max(taken | {_int(r['id']) or 0 for r in rows} | {0}) + 1
        made = []
        for row in rows:
            old = _int(row['id'])
            parent = self.ids[sheet.name].get(_int(row['parent'])) if row.get('parent') else None
            same = finance.ProjectTag._base_manager.filter(name=row['name'], parent_id=parent).first()
            if same is not None:
                self.ids[sheet.name][old] = same.pk
                continue
            if old in taken:
                self.ids[sheet.name][old], following = following, following + 1
                self.report.renumbered[sheet.name] = self.report.renumbered.get(sheet.name, 0) + 1
            else:
                self.ids[sheet.name][old] = old
            obj = finance.ProjectTag(pk=self.ids[sheet.name][old], lft=0, rght=0, tree_id=0, level=0, parent_id=parent)
            self.fill(obj, sheet, row, skip=('id', 'parent'))
            stamp = obj.created_on
            finance.ProjectTag._base_manager.bulk_create([obj])
            if stamp:
                finance.ProjectTag._base_manager.filter(pk=obj.pk).update(created_on=stamp)
            made.append(obj)
        if made:
            finance.ProjectTag.objects.rebuild()
        self.report.counts[sheet.name] = len(rows)

    # -- the cut-over: the file's billing over the target's ---------------------------------------------------------------
    def take_billing(self):
        """
        Write the file's bills, multi-bills, their charges and emails, No bill needed, what billing wrote on events and
        frozen prices over the target's. For the one move off the Treasurer's laptop: its database is a copy of
        production, so a bill has the same id on both, and billing is frozen in production for the move, so the file is
        right. Bills and multi-bills the target has and the file does not (made in production since the copy) are kept,
        and counted in a warning; a charge only the target has on one of the file's multi-bills is removed, and the
        links of the file's multi-bills and emails (events, people, clients) are replaced by the file's. Written with
        ``update`` and ``bulk_create``, so no signal freezes prices or sends anything; the frozen prices come from the
        file.
        """
        for name in TAKEN:
            if name == 'no_bill_needed.csv':
                self.take_no_bill_needed()
            else:
                self.upsert(name)
        for name, (column, parent) in TAKEN_LINKS.items():
            sheet = fmt.BY_NAME[name]
            parents = list(self.ids[parent].values())
            owner = sheet.model._meta.get_field(next(c.field for c in sheet.cols if c.name == column)).attname
            sheet.model._base_manager.filter(**{owner + '__in': parents}).delete()
            objs = []
            for row in self.books.sheets[name]:
                obj = sheet.model()
                self.fill(obj, sheet, row)
                if all(getattr(obj, f.attname) is not None for f in sheet.model._meta.concrete_fields if not f.primary_key):
                    objs.append(obj)
            sheet.model._base_manager.bulk_create(objs, batch_size=500)
            self.report.counts[name] = len(objs)
        charges = fmt.BY_NAME['multibill_charges.csv']
        gone = finance.MultiBillingCharge._base_manager.filter(
            multibilling_id__in=list(self.ids['multibills.csv'].values())).exclude(
            pk__in=list(self.ids[charges.name].values()))
        if gone.exists():
            self.report.notes.append("%s charges on those multi-bills were only here, and were removed." % gone.count())
            gone.delete()
        self.take_event_billing()
        self.take_frozen_prices()
        if self.books.sheets['history.csv']:
            # The file's history of these records is the whole of it (the laptop's copy started as production's), so
            # what the target has of them goes, or each version from before the copy would be there twice.
            from reversion.models import Version
            for name in TAKEN:
                model = fmt.BY_NAME[name].model
                Version.objects.filter(content_type=ContentType.objects.get_for_model(model, for_concrete_model=False),
                                       object_id__in=[str(pk) for pk in self.ids[name].values()]).delete()

    def upsert(self, name):
        """A sheet's rows written over the target's rows with the same id, and made where there is none."""
        sheet = fmt.BY_NAME[name]
        rows = self.books.sheets[name]
        for row in rows:
            self.ids[name][_int(row['id'])] = _int(row['id'])
        here = {obj.pk: obj for obj in sheet.model._base_manager.filter(pk__in=list(self.ids[name]))}
        fields = [f for f in sheet.model._meta.concrete_fields if not f.primary_key]
        made, changed = [], 0
        for row in rows:
            obj = sheet.model()
            self.fill(obj, sheet, row)
            same = here.get(obj.pk)
            if name == 'bills.csv' and same is not None and same.event_id != obj.event_id:
                self.report.problems.append("Bill %s is for another event here than in the file, so this database is "
                                            "not a copy of the one exported." % obj.pk)
                continue
            if same is None:
                made.append(obj)
                continue
            values = {f.attname: getattr(obj, f.attname) for f in fields}
            if any(getattr(same, k) != v for k, v in values.items()):
                sheet.model._base_manager.filter(pk=obj.pk).update(**values)
                changed += 1
        sheet.model._base_manager.bulk_create(made, batch_size=500)
        self.report.counts[name] = len(rows)
        only_here = sheet.model._base_manager.exclude(pk__in=list(self.ids[name])).count()
        if made or changed:
            self.report.notes.append("%s: %s made, %s changed to the file's." % (name, len(made), changed))
        if only_here and name in ('bills.csv', 'multibills.csv'):
            self.report.warnings.append("%s %s here are not in the file (made here since the copy?), and were kept: "
                                        "check them." % (only_here, sheet.model._meta.verbose_name_plural))

    def take_no_bill_needed(self):
        """No bill needed, one per event: the target's row for an event takes the file's values."""
        sheet = fmt.BY_NAME['no_bill_needed.csv']
        rows = self.books.sheets[sheet.name]
        taken = set(finance.NoBillNeeded._base_manager.values_list('pk', flat=True))
        following = max(taken | {_int(r['id']) or 0 for r in rows} | {0}) + 1
        fields = [f for f in finance.NoBillNeeded._meta.concrete_fields if not f.primary_key]
        for row in rows:
            event = self.events.get(_int(row['event']))
            same = finance.NoBillNeeded._base_manager.filter(event_id=event).first()
            old = _int(row['id'])
            if same is not None:
                self.ids[sheet.name][old] = same.pk
            elif old in taken:
                self.ids[sheet.name][old], following = following, following + 1
            else:
                self.ids[sheet.name][old] = old
            obj = finance.NoBillNeeded()
            self.fill(obj, sheet, row)
            if same is None:
                finance.NoBillNeeded._base_manager.bulk_create([obj])
            else:
                finance.NoBillNeeded._base_manager.filter(pk=same.pk).update(
                    **{f.attname: getattr(obj, f.attname) for f in fields})
        self.report.counts[sheet.name] = len(rows)

    def take_event_billing(self):
        """
        What billing wrote on each event: its Workday fields, *LNL's own event*, SGA-funded and when its prices froze,
        as the file has them; and closed or reopened as the file has it, through ``events.workflow.move``, telling
        nobody. Any other difference of status is the events app's, and only listed.
        """
        changed, moved, other = 0, 0, []
        for row in self.books.sheets['event_billing.csv']:
            pk = self.events.get(_int(row['event']))
            event = BaseEvent.objects.filter(pk=pk).first()
            if event is None:
                continue
            changed += self.set_billing_fields(event, row)
            wanted, now = row.get('status'), event.state
            if wanted == now or not wanted:
                continue
            event.refresh_from_db()
            refused = self.close_or_reopen(event, row, now, wanted)
            if refused is not None:
                other.append('%s (%s)' % (pk, refused))
            else:
                moved += 1
        if changed or moved:
            self.report.notes.append("Events: %s had billing's fields set to the file's, %s were closed or reopened as "
                                     "the file has them." % (changed, moved))
        if other:
            self.report.warnings.append("These events' status differs from the file's in a way that is not billing's, "
                                        "and was left: %s." % ', '.join(other))

    def set_billing_fields(self, event, row):
        """Set billing's fields on one event to what its row of the file has. Says whether any of them differed."""
        fields = ['worktag', 'workday_fund', 'workday_form_comments', 'entered_into_workday', 'is_sga_funded',
                  'prices_frozen_on', 'frozen_rental_fee_percent']
        values = {}
        if isinstance(event, Event2019):
            for name in fields:
                if name in row:
                    values[name] = fmt.decode(Event2019._meta.get_field(name), row[name])
            if 'workday_entered_by' in row:
                values['workday_entered_by_id'] = self.person('event_billing.csv', row['workday_entered_by'])
        if 'lnl_own' in row:
            values['lnl_own'] = fmt.decode(BaseEvent._meta.get_field('lnl_own'), row['lnl_own'])
        values = {k: v for k, v in values.items() if not (v in ('', None) and getattr(event, k) in ('', None))}
        if not any(getattr(event, k) != v for k, v in values.items()):
            return False
        own = {'lnl_own': values.pop('lnl_own')} if 'lnl_own' in values else {}
        if values:
            Event2019._base_manager.filter(pk=event.pk).update(**values)
        if own:
            BaseEvent._base_manager.filter(pk=event.pk).update(**own)
        return True

    def close_or_reopen(self, event, row, now, wanted):
        """Move an event from the status it has (``now``) to the file's (``wanted``) when that is closing or reopening
        it, on the day the file says it closed. Returns why not, in words, when it was left as it is, and None when
        it moved."""
        from events.states import State
        from events.workflow import Refused, move
        to = {(State.REVIEWED, State.CLOSED): State.CLOSED, (State.CLOSED, State.REVIEWED): State.REVIEWED}.get(
            (now, wanted))
        if to is None:
            return '%s here, %s in the file' % (now, wanted)
        by = User.objects.filter(pk=self.person('event_billing.csv', row.get('closed_by'))).first()
        try:
            move(event, to, user=by, note="As on the Treasurer's books, moved here with them.", quiet=True)
        except Refused as error:
            return str(error)
        if to == State.CLOSED and row.get('closed_on'):
            last = StatusChange.objects.filter(event_id=event.pk).order_by('-pk').first()
            StatusChange.objects.filter(pk=last.pk).update(
                at=fmt.decode(StatusChange._meta.get_field('at'), row['closed_on']))
        return None

    def take_frozen_prices(self):
        """
        Each frozen line's price or percentage, and its categories, as the file has them, on the same line here. A file
        from before categories were frozen leaves them as they are.
        """
        kinds = {'service': (ServiceInstance, 'frozen_unit_price'), 'extra': (ExtraInstance, 'frozen_unit_price'),
                 'fee': (EventFee, 'frozen_percent'), 'discount': (EventDiscount, 'frozen_percent')}
        has_categories = 'categories' in self.books.headers['event_frozen_prices.csv']
        here, missing = set(Category.objects.values_list('pk', flat=True)), 0
        for row in self.books.sheets['event_frozen_prices.csv']:
            model, field = kinds.get(row.get('kind'), (None, None))
            event = self.events.get(_int(row['event']))
            if model is None or event is None:
                missing += 1
                continue
            values = {field: fmt.decode(model._meta.get_field(field), row.get('frozen', ''))}
            if has_categories:
                categories = fmt.decode(EventFee._meta.get_field('frozen_categories'), row['categories'] or '')
                numbers = [_int(pk) for pk in categories] if isinstance(categories, dict) else []
                if categories is not None and (not isinstance(categories, dict) or not here.issuperset(numbers)):
                    missing += 1
                    continue
                if field == 'frozen_percent':
                    values['frozen_categories'] = categories
                else:
                    values['frozen_category'] = numbers[0] if numbers else None
            if not model._base_manager.filter(pk=_int(row['line_id']), event_id=event).update(**values):
                missing += 1
        if missing:
            self.report.warnings.append("%s frozen prices are for lines or categories that are not here, and were "
                                        "left out: those events' bills stand as what was charged." % missing)

    # -- history --------------------------------------------------------------------------------------------------------
    def load_history(self):
        """
        Each loaded record's past versions, attached to its id here, in revisions of their own with their dates, people
        and comments. The row numbers inside a stored row are pointed at the rows here where the field still exists
        (``rewrite``). A link that cannot be pointed here keeps the number it had, and the version is counted in a note.
        """
        from reversion.models import Revision, Version
        rows = self.books.sheets['revisions.csv']
        history = self.books.sheets['history.csv']
        if not history:
            return
        people = {_int(r.get('id')): self.users.get(r['username']) for r in self.books.sheets['people.csv']
                  if _int(r.get('id'))}
        if self.options.replace:
            # A project that was here is kept when the books are replaced, so the file's history of it takes the place
            # of what is here, as ``take_billing`` does for a bill. Added to it, every version was there twice after a
            # second import. A project the file has no history of keeps its own.
            told = {self.ids['projects.csv'].get(_int(v['record_id'])) for v in history
                    if v['record_file'] == 'projects.csv'}
            Version.objects.filter(
                content_type=ContentType.objects.get_for_model(finance.ProjectTag, for_concrete_model=False),
                object_id__in=[str(pk) for pk in told if pk is not None]).delete()
        waiting = sum(1 for v in history if v['record_file'] in BILLING_HISTORY and v['record_file'] not in self.loaded)
        if waiting:
            self.report.notes.append("%s past versions of bills and multi-bills are left out with them." % waiting)
        wanted = [v for v in history if v['record_file'] in self.loaded and
                  self.ids[v['record_file']].get(_int(v['record_id'])) is not None]
        used = {_int(v['revision']) for v in wanted}
        following = (Revision.objects.order_by('-pk').values_list('pk', flat=True).first() or 0) + 1
        made = {}
        revisions = []
        for row in rows:
            old = _int(row['id'])
            if old not in used:
                continue
            made[old] = following
            revisions.append(Revision(pk=following, date_created=fmt.decode(Revision._meta.get_field('date_created'), row['at']),
                                      user_id=self.person('revisions.csv', row.get('by')),
                                      comment=row.get('comment', '')))
            following += 1
        lost = sum(1 for v in wanted if _int(v['revision']) not in made)
        if lost:
            self.report.warnings.append("%s past versions are of a change that is not in revisions.csv, and were left "
                                        "out." % lost)
        Revision.objects.bulk_create(revisions, batch_size=500)
        versions, kept_as_it_was, older_names, not_their_own = [], 0, 0, 0
        types = {}
        for v in wanted:
            sheet = fmt.BY_NAME[v['record_file']]
            if sheet.model is None:
                continue
            if sheet.name not in types:
                types[sheet.name] = ContentType.objects.get_for_model(sheet.model, for_concrete_model=False)
            new_id = self.ids[sheet.name][_int(v['record_id'])]
            data, rewritten = self.rewrite(v['data'], v['format'], people, sheet.model)
            if rewritten == NOT_ITS_OWN:
                not_their_own += 1
                continue
            older_names += rewritten is None
            kept_as_it_was += rewritten is False
            if _int(v['revision']) not in made:
                continue
            versions.append(Version(revision_id=made[_int(v['revision'])], object_id=str(new_id),
                                    content_type=types[sheet.name], db='default', format=v['format'],
                                    serialized_data=data, object_repr=v.get('read_as', '')))
        Version.objects.bulk_create(versions, batch_size=500)
        self.report.counts['history.csv'] = len(versions)
        self.report.counts['revisions.csv'] = len(revisions)
        if older_names:
            self.report.notes.append("%s past versions were saved under an older name of their model (bills, from when "
                                     "they were the events app's), and are kept as they were, as history pages read "
                                     "them now." % older_names)
        if kept_as_it_was:
            self.report.notes.append("%s past versions have a row number that could not be pointed at a row here, "
                                     "which keeps the number it had." % kept_as_it_was)
        if not_their_own:
            self.report.warnings.append("%s past versions hold something other than a row of their own record, and "
                                        "were left out." % not_their_own)

    def rewrite(self, text, form, people, own):
        """A stored row with its own id and its links pointed at the rows here. Returns the text and True if every link
        was pointed here; False if one could not be, which keeps the number it had while the rest are still pointed
        here (a row that does not read as JSON is kept as it is); None if it is of a model that no longer goes by that
        name, which is kept as it is; or ``NOT_ITS_OWN`` if it is not a row of ``own``, the model of the record it is
        filed under, and nothing else: a record's history holds only that record."""
        if form != 'json':
            return text, NOT_ITS_OWN
        try:
            data = json.loads(text)
        except ValueError:
            return text, False
        if not isinstance(data, list) or not data or not all(isinstance(obj, dict) for obj in data):
            return text, NOT_ITS_OWN
        named = []
        for obj in data:
            try:
                named.append(apps.get_model(obj['model']))
            except (LookupError, KeyError, ValueError, AttributeError, TypeError):
                named.append(None)
        if any(model is not None and model is not own for model in named):
            return text, NOT_ITS_OWN
        if None in named:
            return text, None
        whole = True
        for obj in data:
            model = own
            sheet = fmt.BY_MODEL.get(model)
            if sheet is None or sheet.name not in self.ids:
                return text, False
            obj['pk'] = self.ids[sheet.name].get(obj.get('pk'), obj.get('pk'))
            for name, value in list(obj.get('fields', {}).items()):
                try:
                    field = model._meta.get_field(name)
                except FieldDoesNotExist:
                    continue
                if not isinstance(field, ForeignKey) or value is None:
                    continue
                found = self.link(field.related_model, value, people)
                if found is None and not (field.related_model is User and value in people):
                    whole = False
                else:
                    # None for a person the import was told to leave blank: their number is someone else's here.
                    obj['fields'][name] = found
        return json.dumps(data), whole

    def link(self, model, old, people):
        """Where a stored row's link to ``model`` row ``old`` points here, or None if that is not known."""
        if model is User:
            return people.get(old)
        if issubclass(model, BaseEvent):
            return self.events.get(old)
        if model is Organization:
            return self.clients.get(old)
        if model is finance.MultiBilling:
            return self.multibills.get(old)
        sheet = fmt.BY_MODEL.get(model)
        if sheet is not None and sheet.name in self.ids:
            return self.ids[sheet.name].get(old)
        return None

    def import_revision(self):
        """Everything the import wrote, saved as one revision, so each record's history says the day it arrived."""
        import reversion
        with reversion.create_revision():
            reversion.set_comment("Imported from %s" % self.keep['file_name'])
            if self.keep.get('by') is not None:
                reversion.set_user(self.keep['by'])
            for name in self.loaded:
                model = fmt.BY_NAME[name].model
                if not reversion.is_registered(model):
                    continue
                for obj in model._base_manager.filter(pk__in=list(self.ids[name].values())).iterator():
                    reversion.add_to_revision(obj)

    # -- after ----------------------------------------------------------------------------------------------------------
    def check_figures(self):
        """The figures in totals.csv against what was loaded. Counts and sums must match; Balances are reported."""
        # A row cut short reads as None, which does not sort beside text.
        wanted = {(r.get('figure') or '', r.get('of') or ''): r.get('value') or '' for r in self.books.totals}
        if not wanted:
            return
        uncounted = [name for name in self.loaded if ('rows', name) not in wanted]
        if uncounted:
            self.report.warnings.append("totals.csv has no count of rows for %s, so those could not be checked." %
                                        ', '.join(uncounted))
        back = {new: old for old, new in self.ids['funding_request_lines.csv'].items()}
        now = {}
        for name in self.loaded:
            # Only the rows this import wrote: the target may have rows of its own, such as overrides on its bills.
            sheet = fmt.BY_NAME[name]
            rows = sheet.model._base_manager.filter(pk__in=list(self.ids[name].values()))
            now[('rows', name)] = str(rows.count() + self.left_out[name])
            for column in sheet.sums:
                field = sheet.model._meta.get_field(next(c.field for c in sheet.cols if c.name == column))
                total = rows.aggregate(total=Sum(field.attname))['total'] or Decimal(0)
                now[('sum of %s' % column, name)] = fmt.encode(field, Decimal(total))
        by_fund, by_line, by_year = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
        for amount, slug, line, day in finance.ParsedTransaction._base_manager.filter(
                pk__in=list(self.ids['entries.csv'].values())).values_list(
                'amount', 'fund_source__slug', 'fr_line_target_id', 'effective_date'):
            by_fund[slug or ''] += amount
            if line:
                by_line[back.get(line, line)] += amount
            by_year[fiscal_year_for(day)] += amount
        now.update({(figure, of): value for figure, of, value in fmt.entry_figures(by_fund, by_line, by_year)})
        for key, value in sorted(wanted.items()):
            figure, of = key
            gated = (figure in ('rows',) or figure.startswith('sum of ')) and of in self.loaded or \
                figure.startswith('entries by ')
            if gated and not _same_figure(now.get(key, '0'), value):
                self.report.figures.append({'figure': figure, 'of': of, 'file': value, 'here': now.get(key, '')})
        for key in sorted(set(now) - set(wanted)):
            if key[0].startswith('entries by') and not _same_figure(now[key], '0'):
                self.report.figures.append({'figure': key[0], 'of': key[1], 'file': '', 'here': now[key]})
        if self.report.figures:
            self.report.problems.append("The figures loaded differ from the file's totals.csv (listed below), so "
                                        "nothing was kept.")
        self.compare_balances(wanted)

    def compare_balances(self, wanted):
        """The Balances of the year the file was exported in, as the file had them, against what they come to here.
        Reported, never a stop: they depend on which events are paid, and the bills are the target's own."""
        years = {figure for figure, _ in wanted if figure.startswith(fmt.BALANCES)}
        for label in sorted(years):
            try:
                snapshot = balances.snapshot(balances.statement(int(label[len(fmt.BALANCES):])))
            except Exception as error:  # Reported, not raised: the figures are for reading.
                self.report.balances.append({'what': label, 'file': '', 'here': 'could not be worked out (%s)' % error})
                continue
            here = dict(fmt.balance_figures(snapshot))
            for (figure, of), value in sorted(wanted.items()):
                if figure == label and here.get(of, '') != value:
                    self.report.balances.append({'what': '%s, %s' % (label, of), 'file': value,
                                                 'here': here.get(of, '')})

    def run(self):
        self.fingerprints, self.left_out = 0, Counter()
        self.check_cells()
        if not self.report.ok:
            return
        self.check_empty()
        self.match_people()
        self.match_events()
        self.match_clients()
        if self.options.take_billing:
            self.multibills = {_int(r['id']): _int(r['id']) for r in self.books.sheets['multibills.csv']}
        else:
            self.match_multibills()
        if not self.report.ok:
            return
        self.load_reference()
        if not self.report.ok:
            return
        if self.options.take_billing:
            self.take_billing()
            if not self.report.ok:
                return
        self.load_rows()
        if not self.report.ok:
            return
        self.load_history()
        self.check_figures()
        if self.keep is not None and self.report.ok:
            self.import_revision()
        if not self.options.take_billing and any(self.books.sheets[name] for name in BILLING):
            self.report.notes.append("Bills, multi-bills and what billing wrote on events are left out; the ones "
                                     "here are kept as they are. Take the file's billing to write them over these.")


def _typed_columns():
    """``(sheet, column, model field)`` for every column the import decodes into something other than text."""
    from reversion.models import Revision
    for sheet in fmt.SHEETS:
        if sheet.model is not None:
            yield from ((sheet.name, col.name, sheet.model._meta.get_field(col.field))
                        for col in sheet.cols if col.how == 'value')
    for col in fmt.BY_NAME['event_billing.csv'].cols:
        if col.how == 'value' and col.name not in ('status', 'closed_on'):
            yield 'event_billing.csv', col.name, Event2019._meta.get_field(col.name)
    yield 'event_billing.csv', 'closed_on', StatusChange._meta.get_field('at')
    yield 'event_frozen_prices.csv', 'frozen', EventFee._meta.get_field('frozen_percent')
    yield 'event_frozen_prices.csv', 'categories', EventFee._meta.get_field('frozen_categories')
    yield 'revisions.csv', 'at', Revision._meta.get_field('date_created')
    for name in ('events.csv', 'clients.csv'):
        for column in ('id', 'target_id'):
            yield name, column, BaseEvent._meta.pk


def _int(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def _refunded_first(objs, stamps):
    """Entries in an order where each refund comes after the entry it refunds, which MySQL checks row by row."""
    pairs = list(zip(objs, stamps))
    placed, ordered = set(), []
    while pairs:
        left = {p[0].pk for p in pairs}  # worked out once a pass, not once for each entry
        ready = [p for p in pairs if p[0].refund_of_id is None or p[0].refund_of_id in placed
                 or p[0].refund_of_id not in left]
        if not ready:  # A loop of refunds cannot be saved anywhere; let the database say so.
            ready = pairs
        ordered += ready
        placed |= {p[0].pk for p in ready}
        done = {id(p) for p in ready}
        pairs = [p for p in pairs if id(p) not in done]
    return [p[0] for p in ordered], [p[1] for p in ordered]


def _same_figure(here, there):
    """Whether two figures are the same number, however each is written (``0`` and ``0.00`` are)."""
    try:
        return Decimal(here or '0') == Decimal(there or '0')
    except ArithmeticError:
        return here == there


def _column(sheet, field):
    """The column a model field is written in, or None."""
    return next((c.name for c in sheet.cols if c.field in (field.name, field.attname)), None)


def check(fileobj, options):
    """Everything an import would do, rolled back: the report says what it found."""
    return _run(fileobj, options)[0]


def load(fileobj, options, by=None, file_name=''):
    """
    Import the books file, if the check finds nothing that stops it. Returns the report and the log row, which is None
    when nothing was kept.
    """
    return _run(fileobj, options, keep={'by': by, 'file_name': file_name or 'books.zip'})


def _run(fileobj, options, keep=None):
    """Run the loader in one transaction. Without ``keep`` it is a check, and always rolled back; with it, an import
    that keeps everything and logs itself, unless it found a problem."""
    report = Report()
    books = BooksFile(fileobj, report)
    if books.manifest is None:
        return report, None
    loader = Loader(books, options, report)
    loader.write_files = keep is not None
    loader.keep = keep
    log = None
    try:
        with transaction.atomic():
            lock_books()
            loader.run()
            if keep is None or not report.ok:
                raise RolledBack()
            log = BooksTransfer.objects.create(
                direction=BooksTransfer.IMPORT, sha256=books.sha256, format_version=books.manifest['format_version'],
                release=settings.GIT_RELEASE[:64], with_files=bool(books.manifest.get('with_files')),
                counts=report.counts, report=report.as_json(), decisions=options.as_json(), **keep)
    except Exception as error:
        # Nothing else was kept, so neither are the receipts it had copied.
        for storage, name in loader.saved_files:
            storage.delete(name)
        if isinstance(error, (IntegrityError, DataError)):
            # Rows the database will not keep: an id used twice, a cell left empty that must have a value, a loop of
            # refunds on MySQL. Everything is rolled back, and the report says why.
            report.problems.append("The database refused the file's rows (%s), so nothing was kept." % error)
            log = None
        elif isinstance(error, (LookupError, TypeError, ValueError, ArithmeticError)):
            # A column or a value the checks above don't ask about: an amount with too many digits, a list where a name
            # should be. Logged as well, since it could be a fault of ours.
            logging.getLogger(__name__).exception('The books file could not be imported')
            report.problems.append("The import met something in the file it can't use (%s: %s), so nothing was kept." % (
                type(error).__name__, error))
            log = None
        elif not isinstance(error, RolledBack):
            raise
    return report, log


# -- the upload, between the check page and the import ----------------------------------------------------------------

def stage(upload):
    """Keep an upload in private storage under an unguessable name, and return that name. Older ones are cleared."""
    purge_staged()
    name = '%s/%s-%s.zip' % (STAGING_DIR, timezone.now().astimezone(datetime.timezone.utc).strftime('%Y%m%d%H%M%S'),
                             get_random_string(24))
    upload.seek(0)
    return private_storage().save(name, ContentFile(upload.read()))


def staged(token):
    """The staged upload as a file, or None if it is not one of ours or has gone."""
    if not token or not token.startswith(STAGING_DIR + '/') or '..' in token or not private_storage().exists(token):
        return None
    if _staged_too_long(token[len(STAGING_DIR) + 1:], timezone.now()):
        # purge_staged runs only at the next upload, so one left longer was still read here.
        discard(token)
        return None
    with private_storage().open(token, 'rb') as f:
        return io.BytesIO(f.read())


def discard(token):
    if token and token.startswith(STAGING_DIR + '/') and '..' not in token:
        try:
            private_storage().delete(token)
        except (OSError, NotImplementedError):
            pass


def purge_staged(now=None):
    """Delete uploads left more than a day."""
    now = now or timezone.now()
    try:
        _dirs, files = private_storage().listdir(STAGING_DIR)
    except (OSError, NotImplementedError, FileNotFoundError):
        return
    for name in files:
        if _staged_too_long(name, now):
            discard('%s/%s' % (STAGING_DIR, name))


def _staged_too_long(name, now):
    """Whether a staged upload, by the time at the start of its name, has waited more than a day. Not one whose name
    gives no time: that is not an upload of ours."""
    try:
        made = datetime.datetime.strptime(name[:14], '%Y%m%d%H%M%S').replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return False
    return (now - made).total_seconds() > STAGING_HOURS * 3600

