"""
Reading Workday's Purchase Order Status report into its orders and lines.
"""
import re
from collections import OrderedDict

from finance.filters import plausible_year
from finance.importers import (MONEY_LIMIT, PURCHASE_ORDERS, _clean_header, _is_filled, _text, normalize_header,
                               parse_date, parse_decimal, read_table)
from finance.models import ZERO, PurchaseOrder, PurchaseOrderLine


#: The report's columns, by cleaned header. Anything else is ignored.
PO_COLUMNS = {
    'purchase order': 'purchase_order',
    'po line': 'po_line',
    'item description': 'item',
    'po status': 'po_status',
    'po line receipt status': 'receipt_status',
    'document date': 'document_date',
    'requester': 'requester',
    'supplier': 'supplier',
    'supplier invoice line': 'invoices',
    'document payment status': 'payment_status',
    'extended amount': 'extended',
    'freight amount': 'freight',
    'tax amount': 'tax',
    'other charges': 'other',
    'obligation amount': 'obligation',
    'invoiced po amount': 'invoiced',
    'obligation amount remaining': 'workday_remaining',
    'line memo': 'memo',
    'spend category': 'spend_category',
    'worktags': 'worktags',
    'total po amount': 'total',
    'quantity': 'quantity',
    'unit cost': 'unit_cost',
}

#: "26100578-PO - Line 2": the PO's number, then the line's.
#: The number starts and ends on something written, so a long run of spaces in the cell is passed over once, and the
#: line's number is one the database can keep.
PO_LINE_KEY = re.compile(r'^\s*(?P<po>\S(?:.*\S)?)\s*-\s*line\s+(?P<line>\d{1,9})\s*$', re.IGNORECASE)

#: One invoice in the Supplier Invoice Line cell, which lists every invoice and
#: adjustment on the line: "Supplier Invoice: 26000004-SINV  - 1234.5".
INVOICE = re.compile(r'(Supplier Invoice(?: Adjustment)?)\s*:\s*(\S+)\s+-\s+(-?[\d,]*\.?\d+)',
                     re.IGNORECASE)

MONEY_FIELDS = ('extended', 'freight', 'tax', 'other', 'obligation', 'invoiced', 'workday_remaining')

#: The longest PO number :class:`PurchaseOrder` holds.
PO_NUMBER_LENGTH = PurchaseOrder._meta.get_field('number').max_length


def parse_invoices(cell):
    """ ``[{'kind', 'number', 'amount'}]`` from a Supplier Invoice Line cell, amounts as text. """
    out = []
    for kind, number, amount in INVOICE.findall(_text(cell)):
        value = parse_decimal(amount)
        out.append({'kind': ' '.join(word.capitalize() for word in kind.split()),
                    'number': number.upper(), 'amount': str(value if value is not None else ZERO)})
    return out


def parse_worktags(cell):
    """
    The Worktags cell ("Fund: 810-FD Agency", "Tracking: SGA Funding Request",
    one per line) as a dict keyed the way the journal importer keys its
    columns, so a PO line and its journal line answer ``worktag()`` alike.
    """
    out = {}
    for part in re.split(r'[\r\n]+', _text(cell)):
        if ':' not in part:
            continue
        key, value = part.split(':', 1)
        key, value = normalize_header(key.strip()), value.strip()
        if key and value:
            out[key] = value
    return out


class POFile:
    """
    One upload of the report: its PO lines, de-duplicated, as unsaved model
    instances, and the rows that could not be read.

    A line appears once per supplier invoice on it, with the same cells, so the
    first row of each line is kept and the invoices of all of them are joined.
    """

    def __init__(self, filename=''):
        self.filename = filename
        self.orders = OrderedDict()     # number -> PurchaseOrder (unsaved)
        self.lines = OrderedDict()      # (number, line number) -> PurchaseOrderLine (unsaved)
        self.errors = []                # (row number, message)
        self.row_count = 0

    def __len__(self):
        return len(self.lines)


def read_purchase_orders(file_obj, filename=''):
    """
    Parse the Purchase Order Status report.

    :raises ImportError_: when the file is not that report at all.
    :returns: :class:`POFile`
    """
    header_row, data_rows = read_table(file_obj, filename, kind=PURCHASE_ORDERS)
    columns = {}
    for index, cell in enumerate(header_row):
        name = PO_COLUMNS.get(_clean_header(_text(cell)))
        if name and name not in columns:
            columns[name] = index

    result = POFile(filename)

    def cell(row, name):
        index = columns.get(name)
        return row[index] if index is not None and index < len(row) else None

    for row_number, row in data_rows:
        if not any(_is_filled(value) for value in row):
            continue
        result.row_count += 1
        key_text = _text(cell(row, 'po_line'))
        match = PO_LINE_KEY.match(key_text)
        if match is None:
            result.errors.append((row_number, "Could not read the PO Line %r." % key_text[:80]))
            continue
        number = (_text(cell(row, 'purchase_order')) or match.group('po')).upper()
        if len(number) > PO_NUMBER_LENGTH:
            # Cut short it would no longer find itself on the next upload, and
            # two orders could become one; Workday's numbers are a dozen characters.
            result.errors.append((row_number, "The Purchase Order %r is longer than %s characters."
                                  % (number, PO_NUMBER_LENGTH)))
            continue
        line_number = int(match.group('line'))
        key = (number, line_number)

        invoices = parse_invoices(cell(row, 'invoices'))
        if key in result.lines:
            known = result.lines[key].invoices
            seen = {(invoice['kind'], invoice['number']) for invoice in known}
            known.extend(invoice for invoice in invoices
                         if (invoice['kind'], invoice['number']) not in seen)
            continue

        amounts = {name: parse_decimal(cell(row, name)) for name in MONEY_FIELDS}
        if amounts['obligation'] is None:
            parts = [amounts[name] for name in ('extended', 'freight', 'tax', 'other')]
            if all(part is None for part in parts):
                result.errors.append((row_number, "%s has no Obligation Amount." % key_text))
                continue
            amounts['obligation'] = sum((part or ZERO for part in parts), ZERO)
        total = parse_decimal(cell(row, 'total'))
        if any(value is not None and abs(value) >= MONEY_LIMIT for value in [total, *amounts.values()]):
            result.errors.append((row_number, "%s has an amount too large to keep." % key_text))
            continue

        document_date = parse_date(cell(row, 'document_date'))
        if document_date is not None and not plausible_year(document_date.year):
            result.errors.append((row_number, "%s has a Document Date in the year %s."
                                  % (key_text, document_date.year)))
            continue

        order = result.orders.get(number)
        if order is None:
            order = PurchaseOrder(
                number=number, supplier=_text(cell(row, 'supplier'))[:255],
                requester=_text(cell(row, 'requester'))[:255],
                document_date=document_date,
                status=_text(cell(row, 'po_status'))[:32], total=total,
                source_file=filename[:255])
            result.orders[number] = order

        worktags = parse_worktags(cell(row, 'worktags'))
        for name in ('quantity', 'unit_cost'):
            value = _text(cell(row, name))
            if value:
                worktags[name] = value
        line = PurchaseOrderLine(
            purchase_order=order, line_number=line_number,
            item=_text(cell(row, 'item')), memo=_text(cell(row, 'memo')),
            workday_spend_category=_text(cell(row, 'spend_category'))[:128],
            receipt_status=_text(cell(row, 'receipt_status'))[:64],
            payment_status=_text(cell(row, 'payment_status'))[:64],
            invoices=invoices, worktags=worktags,
            **{name: value if value is not None else ZERO for name, value in amounts.items()})
        result.lines[key] = line
    return result
