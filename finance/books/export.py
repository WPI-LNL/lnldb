"""
Writing the books file: every sheet in ``format.SHEETS``, the stored files, the control figures, a manifest and a README,
as one zip.

The export reads and never writes, except the one ``BooksTransfer`` row that logs it. The same CSVs come out of the
same database every time (rows in a fixed order, a fixed date inside the zip), so two exports can be compared file by
file; only the manifest, which says who exported and when, differs.
"""
import csv
import hashlib
import io
import json
import logging
import zipfile
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone

from accounts.models import User
from events.models import (BaseEvent, Category, EventDiscount, EventFee, ExtraInstance, Organization, ServiceInstance,
                           StatusChange)
from events.states import State
from finance.books import format as fmt
from finance.models import BooksTransfer, current_fiscal_year, fiscal_year_for

log = logging.getLogger(__name__)

#: The date every entry in the zip carries, so the same rows make the same zip entries.
ZIP_DATE = (2000, 1, 1, 0, 0, 0)


def file_name(day=None):
    """What a books file is called: ``lnl-books-2026-12-11.zip``."""
    return 'lnl-books-%s.zip' % (day or timezone.localdate()).isoformat()


class Writer:
    """One export under way: the links it has met, and the figures it is adding up as it writes."""

    def __init__(self, with_files, with_history=True):
        self.with_files = with_files
        self.with_history = with_history
        self.events, self.clients, self.users, self.files = set(), set(), set(), []
        self.usernames = dict(User.objects.values_list('pk', 'username'))
        self.categories = dict(Category.objects.values_list('pk', 'name'))
        self.keys = {}
        for sheet in fmt.SHEETS:
            if sheet.key and sheet.model is not None:
                field = sheet.model._meta.get_field(sheet.key)
                if sheet.key == 'category':
                    self.keys[sheet.name] = {pk: self.categories.get(cat) for pk, cat in
                                             sheet.model._base_manager.values_list('pk', 'category_id')}
                else:
                    self.keys[sheet.name] = dict(sheet.model._base_manager.values_list('pk', field.attname))
        self.records = {ct.pk: (fmt.BY_MODEL[ct.model_class()].name if ct.model_class() in fmt.BY_MODEL
                                else '%s.%s' % (ct.app_label, ct.model))
                        for ct in ContentType.objects.all()}
        self.csvs, self.counts = {}, {}
        self.totals = []

    # -- cells ------------------------------------------------------------------------------------------------------
    def cell(self, sheet, col, obj):
        """One column of one row, as text."""
        field = sheet.model._meta.get_field(col.field)
        value = getattr(obj, field.attname)
        if col.how == 'value':
            return fmt.encode(field, value)
        if value in (None, ''):
            return ''
        if col.how == 'row':
            return str(value)
        if col.how == 'key':
            return self.keys[col.to][value]
        if col.how == 'event':
            self.events.add(value)
            return str(value)
        if col.how == 'client':
            self.clients.add(value)
            return str(value)
        if col.how == 'user':
            self.users.add(value)
            return self.usernames[value]
        if col.how == 'category':
            return self.categories[value]
        if col.how == 'record':
            return self.records[value]
        if col.how == 'file':
            self.files.append((field, str(value)))
            return str(value)
        raise ValueError('Unknown column kind %r' % col.how)

    def write(self, sheet, rows):
        """Write one sheet's rows (lists of text) as a CSV, and count them."""
        out = io.StringIO()
        writer = csv.writer(out, lineterminator='\r\n')
        writer.writerow(sheet.columns)
        count = 0
        for row in rows:
            writer.writerow(row)
            count += 1
        self.csvs[sheet.name] = out.getvalue().encode('utf-8')
        self.counts[sheet.name] = count
        self.totals.append(('rows', sheet.name, str(count)))

    # -- the sheets ---------------------------------------------------------------------------------------------------
    def model_sheet(self, sheet):
        """A sheet of one model's rows, every one of them (the base manager, so no default filter hides any)."""
        sums = {name: Decimal(0) for name in sheet.sums}
        by_name = {col.name: col for col in sheet.cols}
        rows = []
        for obj in sheet.model._base_manager.order_by(*sheet.order).iterator():
            rows.append([self.cell(sheet, col, obj) for col in sheet.cols])
            for name in sums:
                value = getattr(obj, sheet.model._meta.get_field(by_name[name].field).attname)
                sums[name] += value or 0
            if sheet.name == 'entries.csv':
                self.entry_totals(obj)
        self.write(sheet, rows)
        for name, total in sums.items():
            self.totals.append(('sum of %s' % name, sheet.name, fmt.encode(None, total)))

    def entry_totals(self, entry):
        """Add one entry to the figures by fund, by funding request line and by fiscal year."""
        self.by_fund[self.keys['funds.csv'].get(entry.fund_source_id, '')] += entry.amount
        if entry.fr_line_target_id:
            self.by_line[entry.fr_line_target_id] += entry.amount
        self.by_year[fiscal_year_for(entry.effective_date)] += entry.amount

    def event_billing(self):
        """What billing reads and writes on each event the books mention, and the frozen prices of those it froze."""
        events = {e.pk: e for e in BaseEvent.objects.filter(pk__in=self.events).order_by('pk')}
        closes = {}
        for change in StatusChange.objects.filter(event_id__in=events, to_state=State.CLOSED).order_by('at', 'pk'):
            closes[change.event_id] = change
        rows = []
        for pk, event in events.items():
            close = closes.get(pk) if event.state == State.CLOSED else None
            by = close.by_id if close else None
            entered_by = getattr(event, 'workday_entered_by_id', None)
            self.users.update(u for u in (by, entered_by) if u)
            frozen_on = getattr(event, 'prices_frozen_on', None)
            rows.append([str(pk), event.state, fmt.encode(None, close.at if close else None),
                         self.usernames.get(by, ''), event_value(event, 'worktag'),
                         event_value(event, 'workday_fund'), event_value(event, 'workday_form_comments'),
                         self.usernames.get(entered_by, ''), event_value(event, 'entered_into_workday'),
                         fmt.encode(None, event.lnl_own), event_value(event, 'is_sga_funded'),
                         fmt.encode(None, frozen_on), event_value(event, 'frozen_rental_fee_percent')])
        self.write(fmt.BY_NAME['event_billing.csv'], rows)
        self.write(fmt.BY_NAME['event_frozen_prices.csv'], frozen_lines(
            [pk for pk, event in events.items() if getattr(event, 'prices_frozen_on', None)]))

    def mentioned(self):
        """The events, clients and people the books mention."""
        events = BaseEvent.objects.non_polymorphic().filter(pk__in=self.events).order_by('pk')
        self.clients.update(e.billing_org_id for e in events if e.billing_org_id)
        self.write(fmt.BY_NAME['events.csv'], (
            [str(e.pk), e.event_name, fmt.encode(None, e.datetime_start), fmt.encode(None, e.billing_org_id), '']
            for e in events))
        self.write(fmt.BY_NAME['clients.csv'], (
            [str(pk), name, ''] for pk, name in
            Organization.objects.filter(pk__in=self.clients).order_by('pk').values_list('pk', 'name')))
        self.write(fmt.BY_NAME['people.csv'], ([self.usernames[u], str(u)] for u in
                                               sorted(self.users, key=lambda u: self.usernames[u])))

    def history(self):
        """Every stored version of a finance record, and the revisions they belong to, unless left out."""
        revisions, rows = {}, []
        if self.with_history:
            from reversion.models import Version
            versions = (Version.objects.filter(content_type__app_label='finance').select_related('revision', 'content_type')
                        .order_by('revision__date_created', 'revision_id', 'pk'))
            for version in versions.iterator():
                model = version.content_type.model_class()
                record = fmt.BY_MODEL[model].name if model in fmt.BY_MODEL else 'finance.%s' % version.content_type.model
                revisions[version.revision_id] = version.revision
                rows.append([str(version.revision_id), record, version.object_id, version.object_repr, version.format,
                             version.serialized_data])
        self.users.update(r.user_id for r in revisions.values() if r.user_id)
        self.write(fmt.BY_NAME['revisions.csv'], (
            [str(r.pk), fmt.encode(None, r.date_created), self.usernames.get(r.user_id, ''), r.comment]
            for r in sorted(revisions.values(), key=lambda r: (r.date_created, r.pk))))
        self.write(fmt.BY_NAME['history.csv'], rows)

    def figures(self):
        """The control figures the import checks against: by fund, by funding request line, by year, and Balances."""
        for slug, total in sorted(self.by_fund.items()):
            self.totals.append(('entries by fund', slug, fmt.encode(None, total)))
        for line, total in sorted(self.by_line.items()):
            self.totals.append(('entries by funding request line', str(line), fmt.encode(None, total)))
        for year, total in sorted(self.by_year.items()):
            self.totals.append(('entries by fiscal year', str(year), fmt.encode(None, total)))
        from finance import balances
        year = current_fiscal_year()
        try:
            snapshot = balances.snapshot(balances.statement(year))
        except Exception:  # The figures are a check for later; odd books must not stop the export.
            log.exception('Balances could not be worked out for the books file')
            self.totals.append(('balances FY%s' % year, 'could not be worked out', ''))
            return
        for code, figures in sorted(snapshot['accounts'].items()):
            for what in ('opening_cash', 'cash', 'unfiled'):
                self.totals.append(('balances FY%s' % year, '%s %s' % (code, what), figures[what] or ''))
            for fund, value in sorted(figures['funds'].items()):
                self.totals.append(('balances FY%s' % year, '%s fund %s' % (code, fund), value or ''))

    def run(self):
        self.by_fund, self.by_line, self.by_year = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
        for sheet in fmt.SHEETS:
            if sheet.model is not None:
                self.model_sheet(sheet)
        self.event_billing()
        self.history()
        self.mentioned()
        self.figures()


def event_value(event, name):
    """A field only a 2019 event has, as text, or empty on an old one."""
    field = type(event)._meta.get_field(name) if hasattr(event, name) else None
    return fmt.encode(field, getattr(event, name, None))


def frozen_lines(events):
    """
    The rows of ``event_frozen_prices.csv`` for the events with these ids, in that order: each event's services,
    extras, fees and discounts. Four queries, however many events there are.
    """
    kinds = (
        ('service', ServiceInstance.objects.select_related('service').order_by('order', 'pk'),
         lambda line: (line.service, '', line.frozen_unit_price)),
        ('extra', ExtraInstance.objects.select_related('extra').order_by('order', 'pk'),
         lambda line: (line.extra, str(line.quant), line.frozen_unit_price)),
        ('fee', EventFee.objects.select_related('fee').order_by('pk'), lambda line: (line.fee, '', line.frozen_percent)),
        ('discount', EventDiscount.objects.select_related('discount').order_by('pk'),
         lambda line: (line.discount, '', line.frozen_percent)),
    )
    found = defaultdict(list)
    for kind, lines, cells in kinds:
        for line in lines.filter(event_id__in=events):
            what, quantity, price = cells(line)
            found[line.event_id, kind].append(
                [str(line.event_id), kind, str(line.pk), str(what), quantity, fmt.encode(None, price)])
    return [row for pk in events for kind, _, _ in kinds for row in found[pk, kind]]


def readme(with_files, missing, with_history=True):
    """README.txt: what each file is and how its columns link, from the format itself."""
    lines = [
        "PRIVATE. This file holds LNL's books: every client's billing, every entry and, unless left out, every "
        "receipt. Keep it as private as the books themselves.",
        "",
        "lnldb's finance records, as CSV files any spreadsheet can open (UTF-8, one header row). Dates are "
        "YYYY-MM-DD, times are in UTC, money is a plain decimal with money going out below zero, yes and no are "
        "true and false, and an empty cell means no value.",
        "",
        "Rows point at each other by the id column of the file named, reference data by its slug or code, events "
        "and clients by their id in events.csv and clients.csv, and people by username (people.csv).",
        "",
        "Cells are written exactly as lnldb has them. A cell starting with =, +, - or @ is text, but a spreadsheet "
        "may run it as a formula: open the files as text, or import them, rather than double-clicking them.",
        "",
        "totals.csv holds figures taken at the export (rows and sums per file, entries by fund, by funding request "
        "line and by fiscal year, and the Balances page), which an import checks itself against. manifest.json "
        "says which lnldb made the file, and each CSV's SHA-256, so a changed file can be told.",
        "",
    ]
    if with_files:
        lines.append("Receipts and kept invoices are under files/, at the names the CSVs give.")
        if missing:
            lines.append("These were named but not found in storage when the file was made: %s." % ', '.join(missing))
    else:
        lines.append("Receipts and kept invoices were left out of this file.")
    if not with_history:
        lines.append("The history (revisions.csv, history.csv) was left out of this file.")
    for sheet in fmt.SHEETS:
        lines += ['', sheet.name, '  ' + sheet.about]
        for col in sheet.cols:
            lines.append('  - %s: %s' % (col.name, describe(sheet, col)))
    return ('\n'.join(lines) + '\n').encode('utf-8')


def describe(sheet, col):
    """One column's line in the README: what it holds and, for a link, what it points at."""
    about = col.about
    if not about and sheet.model is not None:
        field = sheet.model._meta.get_field(col.field)
        about = str(getattr(field, 'help_text', '') or field.verbose_name).rstrip('.')
        about = about[:1].upper() + about[1:] + '.'
    link = {'row': 'the id of a row in %s' % col.to, 'key': 'a %s in %s' % (fmt.BY_NAME.get(col.to, sheet).key, col.to),
            'event': 'an id in events.csv', 'client': 'an id in clients.csv', 'user': 'a username',
            'file': 'a file under files/'}.get(col.how)
    return '%s (%s)' % (about, link) if link else about


def write_books(out, by=None, with_files=True, name=None, with_history=True):
    """
    Write the books file to ``out`` (a binary file open for writing and reading), log it, and return the log row.
    """
    writer = Writer(with_files, with_history)
    writer.run()
    name = name or file_name()
    missing = []
    stored = []
    if with_files:
        seen = set()
        for field, path in writer.files:
            if path in seen:
                continue
            seen.add(path)
            try:
                with field.storage.open(path, 'rb') as f:
                    stored.append((path, f.read()))
            except (FileNotFoundError, OSError):
                missing.append(path)
    totals = io.StringIO()
    csv.writer(totals, lineterminator='\r\n').writerows([fmt.TOTALS_COLUMNS] + [list(t) for t in writer.totals])
    contents = [(fmt.README, readme(with_files, missing, with_history)), (fmt.TOTALS, totals.getvalue().encode('utf-8'))]
    contents += [(sheet.name, writer.csvs[sheet.name]) for sheet in fmt.SHEETS]
    manifest = {
        'format': 'lnl-books', 'format_version': fmt.VERSION, 'lnldb_release': settings.GIT_RELEASE,
        'exported_at': fmt.encode(None, timezone.now()), 'exported_by': by.username if by else '',
        'with_files': with_files, 'with_history': with_history, 'missing_files': missing,
        'files': {path: {'columns': fmt.BY_NAME[path].columns if path in fmt.BY_NAME else fmt.TOTALS_COLUMNS
                         if path == fmt.TOTALS else None,
                         'rows': writer.counts.get(path, len(writer.totals) if path == fmt.TOTALS else None),
                         'sha256': hashlib.sha256(data).hexdigest()}
                  for path, data in contents},
        'stored_files': {fmt.FILES + path: hashlib.sha256(data).hexdigest() for path, data in stored},
    }
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as books:
        for path, data in [(fmt.MANIFEST, json.dumps(manifest, indent=2, sort_keys=True).encode('utf-8'))] + contents:
            books.writestr(zipfile.ZipInfo(path, ZIP_DATE), data, zipfile.ZIP_DEFLATED)
        for path, data in stored:
            books.writestr(zipfile.ZipInfo(fmt.FILES + path, ZIP_DATE), data, zipfile.ZIP_DEFLATED)
    out.seek(0)
    digest = hashlib.sha256()
    for chunk in iter(lambda: out.read(1 << 20), b''):
        digest.update(chunk)
    out.seek(0)
    counts = dict(writer.counts)
    return BooksTransfer.objects.create(
        direction=BooksTransfer.EXPORT, by=by, file_name=name, sha256=digest.hexdigest(), format_version=fmt.VERSION,
        release=settings.GIT_RELEASE[:64], with_files=with_files, counts=counts,
        report=dict({'with_history': with_history}, **({'missing_files': missing} if missing else {})))

