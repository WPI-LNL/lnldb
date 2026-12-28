"""
Workday journal export -> :class:`WorkdayTransaction` rows.

Reads CSV and .xlsx alike, since Workday gives either. :func:`read_table`
reduces both to the same rows of cells, and nothing after it knows which
format came in.

The importer is forgiving about formatting, because Workday's exports vary:
a UTF-8 BOM, negatives in parentheses, thousands separators and currency
symbols, newlines inside quoted memos, non-breaking spaces in headers, and a
report title above the table in an Excel export.

How a line is told from another is in :func:`_resolve_duplicates`.
"""
import csv
import datetime
import io
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.db import models, transaction
from django.utils import timezone
from django.utils.crypto import get_random_string

from data.storage import private_storage
from finance.filters import plausible_year
from finance.models import (MEMO_SEPARATOR, WorkdayTransaction, books_start_date,
                            column_aliases, fiscal_year_bounds, fiscal_year_for, identity_text)

# Workday's columns: the normalized header, and the spellings Workday has
# used for it.
COLUMN_ALIASES = {
    'accounting_date': ('accounting date',),
    'debit_amount': ('debit amount',),                    # ignored, per spec
    'credit_amount': ('credit amount',),                  # ignored, per spec
    'credit_minus_debit': ('credit minus debit', 'credit - debit', 'credit minus debit amount'),
    'operational_transaction': ('operational transaction', 'operational transaction id'),
    'supplier': ('supplier',),
    'employee': ('employee',),
    'journal': ('journal',),
    'journal_line_memo': ('journal line memo', 'line memo'),
    'header_memo': ('header memo',),
    'fund': ('fund',),
    'cost_center': ('cost center', 'cost centre'),  # Workday may write either
    'ledger_account': ('ledger account',),
    'spend_category': ('spend category',),
    'revenue_category': ('revenue category',),
    'activity': ('activity',),
    'student_organization': ('student organization', 'student org'),
    'program': ('program',),
}

# Columns explicitly discarded: direction is derived solely from Credit Minus Debit.
IGNORED_COLUMNS = ('debit_amount', 'credit_amount')

# Columns that become dedicated model fields rather than worktags.
STRUCTURAL_COLUMNS = (
    'accounting_date', 'credit_minus_debit', 'operational_transaction',
    'supplier', 'employee', 'journal_line_memo', 'header_memo',
) + IGNORED_COLUMNS

# Columns whose *presence* proves this is a Workday journal export. Only the
# date and the amount are required to have a value on every line: journal entry
# lines legitimately carry no Operational Transaction.
REQUIRED_COLUMNS = ('accounting_date', 'credit_minus_debit', 'operational_transaction')

_DATE_FORMATS = ('%m/%d/%Y', '%Y-%m-%d', '%m/%d/%y', '%d/%m/%Y', '%b %d, %Y', '%m-%d-%Y')

#: Text that isn't dollars and cents as Workday writes them: a comma that groups no thousands or comes after the
#: point (1.234,50 and 234,50), or a number a spreadsheet shortened (1.23457E+05).
_NOT_DOLLARS = re.compile(r',(?!\d{3}(?!\d))|\.[^,]*,|\d\s*E\s*[+-]?\d', re.IGNORECASE)

#: Dashes Word, Excel and a web page put where a minus sign was typed.
_MINUS_SIGNS = re.compile('[\u2010-\u2015\u2212\ufe63\uff0d]')

#: A figure in brackets, with a currency sign or code on either side of them: Excel's accounting format saves
#: a charge to CSV as "$ (1,200.00)".
_IN_BRACKETS = re.compile(r'[^\d(]*\((.*)\)[^\d)]*', re.DOTALL)

#: An amount of this size or more fits no money column of the ledger (twelve digits, two of them cents).
MONEY_LIMIT = Decimal(10) ** 10


# How far down a sheet to look for the header row. Workday's Excel export
# puts a report title and a filter summary above the table.
HEADER_SCAN_ROWS = 25

XLSX_EXTENSIONS = ('.xlsx', '.xlsm')
CSV_EXTENSIONS = ('.csv', '.tsv', '.txt')
# Every xlsx is a zip, and every zip starts 'PK', whatever the file is named.
ZIP_MAGIC = b'PK\x03\x04'

#: How much of a workbook is read: what it holds once unpacked, and its cells, with an empty row counted as one. A
#: year of journal lines is a few megabytes and well under a hundred thousand cells, so more than this is another
#: file.
XLSX_MAX_UNPACKED = 50 * 1024 * 1024
XLSX_MAX_CELLS = 2000000


class ImportError_(Exception):
    """
    Raised when the file cannot be read at all: no Workday header row, or
    neither a CSV nor an .xlsx workbook.
    """


def _text(value):
    """
    One cell as trimmed text, whatever type it arrived as.

    A CSV gives strings; a spreadsheet gives numbers, dates and ``None``.
    """
    if value is None:
        return ''
    if isinstance(value, str):
        return value.replace('\xa0', ' ').strip()
    if isinstance(value, datetime.datetime):
        return value.date().isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        # Excel stores every number as a float, so an id would read '25071234.0'.
        return str(int(value))
    return str(value).strip()


def _is_filled(value):
    """
    Whether a cell holds anything once whitespace is discounted.

    A row of empty strings and a row of spaces count the same.
    """
    return bool(_text(value))


def _clean_header(raw):
    """
    A header reduced to lowercase words: ``"  Credit - Debit "`` -> ``"credit debit"``.

    Both the header and every alias go through this, so an alias written with
    punctuation, such as ``'credit - debit'``, still matches.
    """
    cleaned = raw.replace('\ufeff', '').replace('\xa0', ' ').strip().lower()
    return re.sub(r'[^a-z0-9]+', ' ', cleaned).strip()


#: ``{cleaned alias: canonical name}``, from :data:`COLUMN_ALIASES`, each alias
#: cleaned the same way as the header it is compared with.
_ALIAS_LOOKUP = {
    _clean_header(alias): canonical
    for canonical, aliases in COLUMN_ALIASES.items()
    for alias in aliases
}


def normalize_header(raw):
    """
    ``"  Credit Minus Debit "`` -> ``"credit_minus_debit"``.

    Aliases added in the admin come first, so a column Workday renames needs
    no code change.
    """
    if raw is None:
        return ''
    cleaned = _clean_header(raw)

    from_admin = column_aliases().get(cleaned)
    if from_admin:
        return from_admin
    canonical = _ALIAS_LOOKUP.get(cleaned)
    if canonical:
        return canonical
    return re.sub(r'\s+', '_', cleaned)


def _cents(value):
    """ ``value`` to the cent, or ``None`` when it is no sum of money: not a number, or too long to be one. """
    try:
        return value.quantize(Decimal('0.01')) if value.is_finite() else None
    except InvalidOperation:
        return None


def parse_decimal(raw):
    """
    Parse Workday's money formatting into a Decimal.

    Handles ``$1,200.00``, ``(1,200.00)`` and ``$ (1,200.00)`` (negative),
    ``1200``, ``-1,200.00``, ``1,200.00 USD`` and empty cells, and, from a
    spreadsheet, a number that arrives already typed. ``None`` for what can't
    be read as dollars and cents, ``1.234,50`` included: taken for dollars it
    would be $1.23 (:data:`_NOT_DOLLARS`).
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, Decimal)):
        return _cents(Decimal(raw))
    if isinstance(raw, float):
        # Through str(), so 17.91 does not become 17.910000000000000142.
        return _cents(Decimal(str(raw)))
    # A typeset minus sign is a minus: dropped with the other symbols, a charge would read as income.
    text = _MINUS_SIGNS.sub('-', str(raw).replace('\xa0', ' ')).strip()
    if not text:
        return None
    negative = _IN_BRACKETS.fullmatch(text)
    if negative:
        text = negative.group(1)
    if _NOT_DOLLARS.search(text):
        return None
    text = re.sub(r'[^0-9.\-]', '', text)
    if not text or text in ('-', '.', '-.'):
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if negative:
        # Not turned round: (-5.00) is written for a charge too.
        value = -abs(value)
    return _cents(value)


def parse_date(raw):
    """ A date from Workday's text formats, or from an already-typed cell. """
    if raw is None:
        return None
    # openpyxl gives a spreadsheet's dates as datetimes.
    if isinstance(raw, datetime.datetime):
        return raw.date()
    if isinstance(raw, datetime.date):
        return raw
    text = str(raw).replace('\xa0', ' ').strip()
    if not text:
        return None
    text = text.split(' ')[0] if ' ' in text and ',' not in text else text
    for fmt in _DATE_FORMATS:
        try:
            return datetime.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def build_memo(row):
    """ Journal Line Memo and Header Memo joined, without repeating one that is the same. """
    parts = []
    for key in ('journal_line_memo', 'header_memo'):
        value = _text(row.get(key))
        if value and value not in parts:
            parts.append(value)
    return MEMO_SEPARATOR.join(parts)


class RowResult:
    """ Outcome of a single row of the file, CSV or spreadsheet. """
    CREATED, DUPLICATE, ERROR = 'created', 'duplicate', 'error'

    def __init__(self, line_number, status, message='', transaction=None, preview=None,
                 warning=''):
        """
        Record what happened to one row.

        ``transaction`` is set only on a create. ``preview`` holds the parsed
        values, so a dry run can show what would be written. ``warning`` is set
        on a row that imports but looks like a line already on file; see
        :func:`_find_near_duplicates`.
        """
        self.line_number = line_number
        self.status = status
        self.message = message
        self.transaction = transaction
        self.preview = preview or {}
        self.warning = warning

    @property
    def is_error(self):
        """ Whether this row failed outright, as opposed to being a duplicate. """
        return self.status == self.ERROR


class ImportResult:
    """
    Every row of one import, and the tallies the UI reports from them.

    A dry run and a real import give the same object, so the confirmation page
    can give the exact row count before anything is written. Each row is kept,
    so an error is reported against its line.
    """

    def __init__(self, filename=''):
        self.filename = filename
        self.rows = []
        self.headers = []
        self.unmapped_headers = []
        #: The day the books start, as it stood before this import.
        self.books_start = None

    def add(self, row_result):
        self.rows.append(row_result)

    def _count(self, status):
        """ How many rows ended in ``status``. """
        return sum(1 for r in self.rows if r.status == status)

    @property
    def created(self):
        """ The rows that produced a transaction. """
        return [r for r in self.rows if r.status == RowResult.CREATED]

    @property
    def created_count(self):
        """ How many new transactions this import would write, or wrote. """
        return self._count(RowResult.CREATED)

    @property
    def new_books_start(self):
        """
        The day the books will start once this import is in, if it moves them.

        Every line imported is in the books, so an export older than everything
        on file moves the start back to the beginning of its first fiscal year.
        ``None`` when the start stays where it is, and on an empty install,
        where there is nothing to move.
        """
        if self.books_start is None:
            return None
        dates = [r.preview['accounting_date'] for r in self.created
                 if r.preview.get('accounting_date')]
        if not dates or min(dates) >= self.books_start:
            return None
        return fiscal_year_bounds(fiscal_year_for(min(dates)))[0]

    @property
    def duplicate_count(self):
        """
        How many rows were already in the ledger.

        A high count is normal: exports overlap, and the row fingerprint keeps
        the overlap from counting twice.
        """
        return self._count(RowResult.DUPLICATE)

    @property
    def error_count(self):
        """ How many rows could not be parsed at all. """
        return self._count(RowResult.ERROR)

    @property
    def errors(self):
        """ The failed rows, each still carrying its line number and message. """
        return [r for r in self.rows if r.is_error]

    @property
    def suspects(self):
        """
        New rows that look like a line the ledger already holds.

        They import, since the fingerprint says they are new. They are shown
        because a charge whose detail changed between two exports is the one
        way an import can count a line twice, and a count of new rows does not
        show it.
        """
        return [r for r in self.rows if r.warning]

    @property
    def total(self):
        """ Every data row seen, whatever became of it. """
        return len(self.rows)

    @property
    def ok(self):
        """
        Whether the file parsed cleanly end to end.

        Duplicates do not count against it.
        """
        return self.error_count == 0

    def summary(self):
        """ One-line tally for the confirmation page and the messages framework. """
        return "%s imported, %s skipped as duplicates, %s errors" % (
            self.created_count, self.duplicate_count, self.error_count)

    def unmapped_spend_categories(self):
        """
        Workday spend categories on the new lines that no rule accounts for.

        Without a rule the Treasurer picks the category by hand on every line
        that carries it. Reported after an import, when a new one appears; one
        row in the admin settles it.
        """
        from finance.suggestions import unmapped_spend_categories
        return unmapped_spend_categories(
            [r.transaction for r in self.created if r.transaction is not None
             and r.transaction.net_amount < 0])


def _resolve_duplicates(candidates):
    """
    Decide which parsed rows are new and which the ledger already holds.

    Nothing Workday exports identifies a line. ``Operational Transaction``
    names the document (one supplier invoice covers a dozen lines, and a
    journal entry has none), and every other column can repeat, since two
    identical charges in a month are two charges.

    So a line is the whole exported line, and the rule is:

        the ledger holds as many copies of a line as the fullest export has
        ever shown

    A file listing a subscription twice imports both. Uploading it again
    imports neither, because two are on file. A later export covering the same
    period plus a third charge imports only the third. The counting is per
    file, so the order within the file does not matter.

    The limit: an export narrowed to a single line cannot add a second copy of
    a charge already on file, since it looks the same as a re-upload of that
    line. It is skipped as a duplicate (the message gives the count once the
    ledger holds more than one copy); an export whose range shows both copies
    brings the second one in.

    :param candidates: ``(line_number, transaction)`` in file order.
    :returns: ``(to_create, decisions)`` where decisions maps line number to
        either ``None`` (create) or a message explaining the skip.
    """
    fingerprints = {txn.row_fingerprint for _, txn in candidates}
    already_held = defaultdict(int)
    highest_ordinal = defaultdict(int)
    if fingerprints:
        # How many copies are on file decides what is a duplicate; the highest
        # occurrence number taken decides what a new row is numbered. They
        # differ once hard_delete() removes any but the last occurrence, and
        # numbering from the count would then break the unique constraint.
        held = (WorkdayTransaction.objects
                .filter(row_fingerprint__in=fingerprints)
                .values('row_fingerprint')
                .annotate(n=models.Count('pk'),
                          top=models.Max('fingerprint_ordinal')))
        for row in held:
            already_held[row['row_fingerprint']] = row['n']
            highest_ordinal[row['row_fingerprint']] = row['top'] or 0

    seen_in_file = Counter()
    to_create, decisions = [], {}

    for line_number, txn in candidates:
        seen_in_file[txn.row_fingerprint] += 1
        occurrence = seen_in_file[txn.row_fingerprint]
        held = already_held[txn.row_fingerprint]

        if occurrence <= held:
            decisions[line_number] = (
                "Already imported." if held == 1 else
                "Already imported. The ledger holds %s identical lines and this file "
                "shows %s." % (held, occurrence))
            continue

        # Occurrences 1..held are on file; this one continues the sequence.
        highest_ordinal[txn.row_fingerprint] += 1
        txn.fingerprint_ordinal = highest_ordinal[txn.row_fingerprint]
        to_create.append(txn)
        decisions[line_number] = None

    return to_create, decisions


def _near_duplicate_key(txn):
    """
    The part of a line that a re-parse cannot plausibly change.

    Date, amount and who the document was with are their own columns, and
    survive a difference in quoting, column names or how memos are joined. The
    memo and the worktags do not, so they are what goes wrong unseen.

    ``None`` when the line names neither a document nor a person: a journal
    entry line has only a date and an amount, and one journal can hold several
    charges of the same amount.
    """
    document = identity_text(txn.operational_transaction)
    supplier = identity_text(txn.supplier)
    employee = identity_text(txn.employee)
    if not (document or supplier or employee):
        return None
    return (txn.accounting_date,
            Decimal(txn.net_amount or 0).quantize(Decimal('0.01')),
            document, supplier, employee)


def _find_near_duplicates(to_create):
    """
    Rows that are new by fingerprint but look like a line already on file.

    The fingerprint is an exact hash of the whole exported line, so a line read
    differently, such as a memo shifted into the next column, is a new charge,
    and the import's counts look normal.

    The fingerprint decides what is written; this decides what is said about
    it. A match is not proof of a duplicate (one supplier invoice can carry two
    lines of the same amount), so these rows import with a warning.

    :param to_create: ``(line_number, transaction)`` for the rows being written.
    :returns: ``{line_number: [existing WorkdayTransaction, ...]}``
    """
    keyed = defaultdict(list)
    for line_number, txn in to_create:
        key = _near_duplicate_key(txn)
        if key is not None:
            keyed[key].append((line_number, txn))
    if not keyed:
        return {}

    # Narrowed in SQL by date (indexed) and amount, then matched in Python.
    candidates = WorkdayTransaction.objects.filter(
        accounting_date__in={key[0] for key in keyed},
        net_amount__in={key[1] for key in keyed})

    matches = {}
    for existing in candidates:
        key = _near_duplicate_key(existing)
        if key not in keyed:
            continue
        for line_number, txn in keyed[key]:
            # The same fingerprint is a second copy of an identical charge,
            # numbered by its ordinal, not a suspect.
            if existing.row_fingerprint == txn.row_fingerprint:
                continue
            matches.setdefault(line_number, []).append(existing)
    return matches


def _describe_near_duplicates(existing):
    """
    The one-line warning for a row :func:`_find_near_duplicates` flagged.

    Names the rows it resembles so the Treasurer can open them, and says what
    it means, so a real second line is not deleted as a duplicate.
    """
    if not existing:
        return ''
    which = ", ".join("#%s" % txn.pk for txn in existing[:3])
    if len(existing) > 3:
        which += " and %s more" % (len(existing) - 3)
    return ("Same date, amount, document and payee as %s already in the ledger, but the "
            "memo or worktags differ, so this imports as a separate line. Check %s before "
            "confirming: if it is the same charge read differently, this would double-count "
            "it." % (which, "them" if len(existing) > 1 else "it"))


def _decode(file_obj):
    """ Read an uploaded file into text, tolerating BOMs and cp1252 exports. """
    raw = file_obj.read()
    if isinstance(raw, str):
        return raw
    for encoding in ('utf-8-sig', 'cp1252'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode('latin-1')  # takes any byte


def _looks_like_header(cells):
    """ True if this row names every column the importer cannot do without. """
    found = {normalize_header(_text(cell)) for cell in cells if _is_filled(cell)}
    return all(column in found for column in REQUIRED_COLUMNS)


#: The two exports the Import box takes. A journal export becomes Workday lines
#: to settle; Workday's Purchase Order Status report becomes encumbrances (see
#: :mod:`finance.purchase_orders`).
JOURNAL, PURCHASE_ORDERS = 'journal', 'purchase_orders'

#: Headers that only the Purchase Order Status report has, cleaned as by
#: :func:`_clean_header`. Neither export has the other's required columns.
PO_REQUIRED_HEADERS = ('purchase order', 'po line', 'obligation amount')


def _looks_like_po_header(cells):
    """ True if this row is the Purchase Order Status report's header. """
    found = {_clean_header(_text(cell)) for cell in cells if _is_filled(cell)}
    return all(column in found for column in PO_REQUIRED_HEADERS)


def _looks_like_any_header(cells):
    """ True if this row is either export's header. """
    return _looks_like_header(cells) or _looks_like_po_header(cells)


def _find_header(rows, looks_like=_looks_like_header):
    """
    Pick the header row out of the first :data:`HEADER_SCAN_ROWS` rows.

    Workday's Excel export puts a report title and the filters used above the
    table, so the header is rarely the first row. Returns
    ``(header_cells, [(line number, row), ...])`` with line numbers counted
    from 1 as a spreadsheet or a text editor would show them.
    """
    for index, cells in enumerate(rows[:HEADER_SCAN_ROWS]):
        if looks_like(cells):
            return cells, list(enumerate(rows[index + 1:], start=index + 2))
    if not rows:
        raise ImportError_("That file has no rows in it.")

    # Nothing matched: the message quotes the row with the most cells filled.
    widest = max(rows[:HEADER_SCAN_ROWS], key=lambda cells: sum(1 for c in cells if _is_filled(c)))
    found = ", ".join(_text(c) for c in widest if _is_filled(c))
    raise ImportError_(
        "This doesn't look like a Workday journal export or Purchase Order Status report: no "
        "row in the first %s names Accounting Date, Credit Minus Debit and Operational "
        "Transaction, or Purchase Order, PO Line and Obligation Amount. "
        "The most likely header row reads: %s" % (HEADER_SCAN_ROWS, found or "(nothing)"))


def _read_csv(raw):
    """
    Parse a CSV or tab-separated export into a list of rows.

    Returns cell lists, not dictionaries: the header row need not be the
    first, and :func:`_find_header` finds it.
    """
    text = _decode(io.BytesIO(raw) if isinstance(raw, bytes) else raw)
    if not text.strip():
        raise ImportError_("That file is empty.")

    # Only the delimiter is sniffed (Workday sometimes gives tab-separated
    # files), with Excel's quoting kept: the sniffed dialect can say
    # doublequote=False, which breaks the "" escape, so a memo reading
    # Acme 20" monitor would gain a stray quote.
    try:
        delimiter = csv.Sniffer().sniff(text[:8192], delimiters=',\t;').delimiter
    except csv.Error:
        delimiter = ','
    try:
        return list(csv.reader(io.StringIO(text), delimiter=delimiter))
    except csv.Error as exc:
        raise ImportError_("That file could not be read as a CSV (%s). Export it from Workday "
                           "again." % exc) from exc


#: Said of a workbook past ``XLSX_MAX_UNPACKED`` or ``XLSX_MAX_CELLS``.
TOO_BIG = ("That workbook holds far more than a Workday export does, so it was not read. Check it is the "
           "right file, or export it from Workday as CSV.")


def _sheet_rows(sheet, cells_read):
    """
    One worksheet's rows as cell lists. ``cells_read`` is a one-item list
    counting the cells of the whole workbook, sheet after sheet, up to
    ``XLSX_MAX_CELLS``.
    """
    rows = []
    try:
        for row in sheet.iter_rows(values_only=True):
            cells_read[0] += len(row) or 1
            if cells_read[0] > XLSX_MAX_CELLS:
                raise ImportError_(TOO_BIG)
            rows.append(list(row))
    except ImportError_:
        raise
    except Exception as exc:
        # A sheet can be damaged further down than opening the workbook looks.
        raise ImportError_("That .xlsx file could not be read (%s). If Excel can open it, try "
                           "re-saving it as .xlsx or CSV." % exc) from exc
    return rows


def _as_it_unpacks(raw):
    """
    A workbook's zip written again for openpyxl, each file copied a piece at a
    time, so no file unpacks past the size it gives for itself, and none does
    when those sizes come to more than ``XLSX_MAX_UNPACKED``. What is not a zip
    comes back as it is, so opening it says what is wrong.
    """
    try:
        packed = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        return raw
    out = io.BytesIO()
    with packed, zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as plain:
        files = [info for info in packed.infolist() if not info.is_dir()]
        if sum(info.file_size for info in files) > XLSX_MAX_UNPACKED:
            raise ImportError_(TOO_BIG)
        try:
            for info in files:
                with packed.open(info) as member, plain.open(info.filename, 'w') as copy:
                    shutil.copyfileobj(member, copy, 1024 * 1024)
        except Exception as exc:
            raise ImportError_("That .xlsx file could not be opened (%s). If Excel can open "
                               "it, try re-saving it as .xlsx or CSV." % exc) from exc
    return out.getvalue()


def _read_xlsx(raw):
    """
    Every row of the first worksheet that holds a Workday table.

    A workbook can have more than one sheet (a summary tab, or last term's
    export), so the first sheet with the required columns wins.
    """
    try:
        from openpyxl import load_workbook
    except ImportError:                                     # pragma: no cover
        raise ImportError_(
            "Reading .xlsx files needs the openpyxl package, which is not installed on "
            "this server. Export the journal as CSV instead, or ask the webmaster to "
            "install it.") from None

    raw = _as_it_unpacks(raw)

    try:
        # read_only streams the sheet; data_only reads a formula's cached
        # result, not its text.
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:
        raise ImportError_("That .xlsx file could not be opened (%s). If Excel can open "
                           "it, try re-saving it as .xlsx or CSV." % exc) from exc

    try:
        best, cells_read = None, [0]
        for sheet in workbook.worksheets:
            # The size is worked out from the cells, not the sheet's
            # <dimension>: a read-only sheet clips every row to it, and
            # Workday writes A1:A1 on a thirty-column export, so every row
            # would be one cell wide.
            if hasattr(sheet, 'reset_dimensions'):
                sheet.reset_dimensions()
            rows = _sheet_rows(sheet, cells_read)
            if any(_looks_like_any_header(cells) for cells in rows[:HEADER_SCAN_ROWS]):
                return rows
            if best is None and any(any(_is_filled(c) for c in cells) for cells in rows):
                best = rows
        if best is None:
            raise ImportError_("That workbook has no data in it.")
        # No sheet matched: the first one with data goes to _find_header,
        # whose message says what is missing.
        return best
    finally:
        workbook.close()


def _read_rows(file_obj, filename=''):
    """
    Every row of an upload as cell lists, whichever format arrived.

    Decided by the file's own bytes first and its name second, because
    browsers get content types wrong and a spreadsheet named ``.csv`` is a
    common mistake.
    """
    raw = file_obj.read()
    if isinstance(raw, str):
        raw = raw.encode('utf-8')

    name = (filename or getattr(file_obj, 'name', '') or '').lower()
    if raw[:4] == ZIP_MAGIC:
        return _read_xlsx(raw)
    if name.endswith(XLSX_EXTENSIONS):
        # Named .xlsx but not a zip: almost always an .xls or a CSV renamed.
        raise ImportError_(
            "That file is named .xlsx but is not a valid Excel workbook. If it came from "
            "an older Excel, open it and 'Save As' .xlsx or CSV.")
    return _read_csv(raw)


def read_table(file_obj, filename='', kind=JOURNAL):
    """
    Reduce an upload to ``(header cells, [(line number, row cells), ...])``.

    ``kind`` says which export's header to look for: :data:`JOURNAL` or
    :data:`PURCHASE_ORDERS`.
    """
    looks_like = _looks_like_po_header if kind == PURCHASE_ORDERS else _looks_like_header
    return _find_header(_read_rows(file_obj, filename), looks_like)


def export_kind(file_obj, filename=''):
    """
    Which export an upload is: :data:`JOURNAL`, :data:`PURCHASE_ORDERS`, or
    ``None`` when its header names neither (the journal importer then says what
    it expected). Leaves the file at its start, for the importer to read again.
    """
    try:
        rows = _read_rows(file_obj, filename)
    finally:
        file_obj.seek(0)
    for cells in rows[:HEADER_SCAN_ROWS]:
        if _looks_like_header(cells):
            return JOURNAL
        if _looks_like_po_header(cells):
            return PURCHASE_ORDERS
    return None


class RowProblem(Exception):
    """ Why one line of an export can't be imported, in words for the Treasurer. """


def _line_from(headers, raw_row, user, filename):
    """
    The :class:`WorkdayTransaction`, not saved, that one row of an export
    describes. Raises :class:`RowProblem` for a row that can't be trusted.
    """
    # A row wider than the header did not split where the header did, so every
    # cell after the break is under the wrong column. A memo like
    # Stereo 1/4" cables, Maintenance and Repair, split at its comma, moves
    # every worktag one column, and the line would look real and count twice
    # on the next import, since its fingerprint never matches the same line
    # exported again. Empty cells at the end are a stray delimiter, so only
    # filled ones count.
    overflow = [cell for cell in raw_row[len(headers):] if _is_filled(cell)]
    if overflow:
        raise RowProblem(
            "This line has %s more value(s) than there are columns, so the "
            "columns after the overflow cannot be trusted. Usually a quote or a "
            "delimiter inside a memo. Extra value(s): %s"
            % (len(overflow), ", ".join(repr(_text(c)) for c in overflow[:3])))

    row = {header: raw_row[index] if index < len(raw_row) else ''
           for index, header in enumerate(headers) if header}

    net_amount = parse_decimal(row.get('credit_minus_debit'))
    if net_amount is None:
        raise RowProblem("Could not read 'Credit Minus Debit' (got %r)." % _text(row.get('credit_minus_debit')))
    if net_amount == 0:
        raise RowProblem("Net amount is $0.00, so there is nothing to settle.")
    if abs(net_amount) >= MONEY_LIMIT:
        raise RowProblem("'Credit Minus Debit' is larger than the ledger can keep (got %r)."
                         % _text(row.get('credit_minus_debit'))[:40])
    accounting_date = parse_date(row.get('accounting_date'))
    # A date no fiscal year can be worked out for would stop every page that lists the line.
    if accounting_date is None or not plausible_year(accounting_date.year):
        raise RowProblem("Could not read 'Accounting Date' (got %r)." % _text(row.get('accounting_date')))

    worktags = {}
    for header, value in row.items():
        cleaned = '' if header in STRUCTURAL_COLUMNS else _text(value)
        if cleaned:
            worktags[header] = cleaned

    # Kept on its own as well as in `memo`: it fills an entry's description,
    # and the two memos can't be split apart once joined.
    line_memo = _text(row.get('journal_line_memo'))
    if line_memo:
        worktags['journal_line_memo'] = line_memo

    txn = WorkdayTransaction(
        # Blank on every journal entry line. Telling lines apart does not
        # depend on it.
        operational_transaction=_text(row.get('operational_transaction'))[:128],
        accounting_date=accounting_date,
        net_amount=net_amount,
        supplier=_text(row.get('supplier'))[:255],
        employee=_text(row.get('employee'))[:255],
        memo=build_memo(row),
        worktags_json=worktags,
        imported_by=user,
        source_file=filename[:255],
    )
    txn.row_fingerprint = txn.compute_fingerprint()
    return txn


def _preview(txn):
    """ What the confirmation page shows of a line that isn't saved yet. """
    return {
        'operational_transaction': txn.operational_transaction,
        'reference': txn.reference,
        'accounting_date': txn.accounting_date,
        'net_amount': txn.net_amount,
        'payee': txn.payee,
        'ledger_account': txn.worktags_json.get('ledger_account', ''),
        'is_projection': txn.defaults_to_projection,
    }


def import_workday_export(file_obj, user=None, filename='', dry_run=False):
    """
    Parse a Workday export and create :class:`WorkdayTransaction` rows.

    Takes a CSV or an .xlsx workbook (see :func:`read_table`).

    Rows already on file are skipped, never updated, since Workday lines are
    never changed, so uploading the same file twice is safe.
    :func:`_resolve_duplicates` says how "already on file" is decided.

    :param dry_run: parse and validate without writing anything.
    :returns: :class:`ImportResult`
    """
    header_row, data_rows = read_table(file_obj, filename)

    headers = [normalize_header(h) for h in header_row]
    result = ImportResult(filename=filename)
    result.headers = headers
    result.books_start = books_start_date()

    missing = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing:
        pretty = ", ".join(c.replace('_', ' ').title() for c in missing)
        raise ImportError_(
            "This doesn't look like a Workday journal export. Missing required column(s): %s. "
            "Found: %s" % (pretty, ", ".join(h.replace('_', ' ').title() for h in headers if h)))

    result.unmapped_headers = [h for h in headers if h and h not in COLUMN_ALIASES]

    candidates = []
    for line_number, raw_row in data_rows:
        if not any(_is_filled(cell) for cell in raw_row):
            continue  # blank spacer row
        try:
            candidates.append((line_number, _line_from(headers, raw_row, user, filename)))
        except RowProblem as problem:
            result.add(RowResult(line_number, RowResult.ERROR, str(problem)))

    # Duplicates are decided on the whole file: a line repeated within one
    # export is two charges, the same line in a second export is one.
    to_create, decisions = _resolve_duplicates(candidates)

    # The overflow check in _line_from catches a line that arrived misaligned;
    # this catches one that arrived clean but differs from a copy on file.
    near = _find_near_duplicates(
        [(line_number, txn) for line_number, txn in candidates
         if decisions[line_number] is None])

    for line_number, txn in candidates:
        skip_reason = decisions[line_number]
        if skip_reason:
            result.add(RowResult(line_number, RowResult.DUPLICATE, skip_reason))
        else:
            result.add(RowResult(line_number, RowResult.CREATED, transaction=txn, preview=_preview(txn),
                                 warning=_describe_near_duplicates(near.get(line_number))))
    result.rows.sort(key=lambda r: r.line_number)

    if not dry_run and to_create:
        with transaction.atomic():
            # bulk_create skips save()'s guard against changing a line; these
            # are all new rows.
            WorkdayTransaction.objects.bulk_create(to_create)

    return result


# ---------------------------------------------------------------------------
# Staging an upload between "here is a file" and "yes, import it"
# ---------------------------------------------------------------------------

class Staging:
    """
    Uploads held in private storage between a check page and its
    confirmation, under unguessable names. The Workday import and the books
    file each keep their own folder, wait and rule for which names are theirs.

    A name is ``<folder>/<UTC time>-<random><suffix>``, and is the token handed
    back on confirmation. The uploader's own filename travels in the session
    and never decides a path in the file store. ``names`` is the pattern a
    token must match after ``<folder>/``, and a token holding ``..`` is never
    one.
    """

    def __init__(self, folder, max_age, names, suffix=''):
        self.folder = folder
        self.max_age = max_age
        self.names = names
        self.suffix = suffix

    def save(self, file_obj):
        """ Keep the upload's bytes and return its token. """
        file_obj.seek(0)
        token = '%s-%s%s' % (timezone.now().strftime('%Y%m%d%H%M%S'), get_random_string(24), self.suffix)
        saved = private_storage().save('%s/%s' % (self.folder, token), ContentFile(file_obj.read()))
        file_obj.seek(0)
        return saved

    def is_ours(self, token):
        """ Whether ``token`` names a file :meth:`save` could have made. """
        return bool(token) and '..' not in str(token) \
            and re.fullmatch(re.escape(self.folder) + '/' + self.names, str(token), re.S) is not None

    def saved_at(self, path):
        """
        When an upload was kept, or ``None`` if that can't be told: the file
        store's modified time, else the time :meth:`save` put at the start of
        its name, for a store that doesn't keep one.
        """
        try:
            modified = private_storage().get_modified_time(path)
        except (OSError, NotImplementedError):
            try:
                modified = datetime.datetime.strptime(path.rsplit('/', 1)[-1][:14], '%Y%m%d%H%M%S')
            except ValueError:
                return None
            return timezone.make_aware(modified, datetime.timezone.utc)
        if timezone.is_naive(modified):
            modified = timezone.make_aware(modified, timezone.get_default_timezone())
        return modified

    def read(self, token, now=None):
        """
        The kept bytes as a file object, or ``None`` if they are no longer
        waiting: never kept, gone, or kept longer than ``max_age``. One that
        has waited too long is deleted, as the next upload would.
        """
        if not self.is_ours(token) or not private_storage().exists(token):
            return None
        # A confirmation page left open overnight must not import in the morning:
        # the check it showed may no longer be what the file does.
        kept = self.saved_at(token)
        if kept is None or (now or timezone.now()) - kept > self.max_age:
            self.discard(token)
            return None
        with private_storage().open(token, 'rb') as handle:
            return io.BytesIO(handle.read())

    def discard(self, token):
        """ Delete one kept upload. Safe to call twice. """
        if not self.is_ours(token):
            return
        try:
            private_storage().delete(token)
        except (OSError, NotImplementedError):
            pass

    def purge(self, now=None):
        """
        Delete uploads nobody came back for. Called when a new upload starts,
        not by a scheduled job, since only an upload makes them.
        """
        now = now or timezone.now()
        try:
            _dirs, files = private_storage().listdir(self.folder)
        except (OSError, NotImplementedError):
            return
        for name in files:
            path = '%s/%s' % (self.folder, name)
            modified = self.saved_at(path)
            if modified is not None and now - modified > self.max_age:
                self.discard(path)


#: Where a not-yet-confirmed upload waits. Under the private file store, so it
#: works the same on S3 as on a local disk.
STAGING_DIR = 'finance/staged_imports'

#: Anything left here longer than this was abandoned.
STAGING_MAX_AGE = datetime.timedelta(hours=6)

#: Workday uploads: a token is only ever a file straight inside the folder.
STAGED_IMPORTS = Staging(STAGING_DIR, STAGING_MAX_AGE, r'[\w.-]+')


def stage_upload(file_obj):
    """
    Park an upload where the confirmation step can pick it up again.

    The confirmation page's count comes from parsing the file, and a browser
    does not send the file again with the answer, so the bytes are kept and
    parsed twice: once to count, once to import.

    :returns: the storage token to hand back on confirmation.
    """
    return STAGED_IMPORTS.save(file_obj)


def read_staged(token, now=None):
    """ The staged bytes, or ``None`` once they are not waiting (see :meth:`Staging.read`). """
    return STAGED_IMPORTS.read(token, now)


def discard_staged(token):
    """ Delete one staged upload. Safe to call twice. """
    STAGED_IMPORTS.discard(token)


def purge_stale_staged(now=None):
    """ Delete staged uploads older than :data:`STAGING_MAX_AGE`. """
    STAGED_IMPORTS.purge(now)
