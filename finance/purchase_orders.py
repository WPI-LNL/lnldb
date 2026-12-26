"""
Workday's Purchase Order Status report -> encumbrances.

The report lists every PO line for the fiscal year with its memo, its money and
the supplier invoices charged to it so far. Read alongside the ledger, it says
exactly what is still to be charged on each line, and the memo (the same memo
the charge will carry into the journal) says where it goes. So the
encumbrances a Treasurer used to type from each order can be proposed instead,
filled in by the queue's own rules, and written with one click.

Nothing here writes on upload. :func:`read_purchase_orders` parses the file,
:func:`build_review` works out what it would change, and only
:func:`apply_review`, after the Treasurer has looked, saves anything.

How much to encumber is the line's obligation (goods plus its share of
freight, tax and other charges, which is what the journal will charge) less
what the ledger has already been charged for it. A journal line belongs to a PO
line when Workday lists its invoice on the line and its memo is the line's memo
(:func:`ledger_charges`). That figure agrees with Workday's own Obligation
Amount Remaining whenever the journal export is current; when it is behind, it
leaves the encumbrance in place for the invoices still to arrive.
"""
import datetime
import re
from collections import Counter, OrderedDict, defaultdict
from decimal import Decimal

import reversion
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from finance.activity import _allocate
from finance.checks import inherit_overrides, record_overrides
from finance.filters import plausible_year
from finance.importers import (MONEY_LIMIT, PURCHASE_ORDERS, _clean_header, _is_filled, _text,
                               normalize_header, parse_date, parse_decimal, read_table)
from finance.models import (ZERO, Encumbrance, FiscalYearClose, FRLineItem, FundSource,
                            ParsedTransaction, PurchaseOrder, PurchaseOrderLine,
                            TransactionStatus, WorkdayTransaction, dollars, fiscal_year_bounds,
                            fiscal_year_for, identity_text, line_charge_problem, money,
                            normalize_term)
from finance.suggestions import (EXPORT, HIGH, KEPT, Suggestion, _close_enough, _encumbrance_gap,
                                 _line_words, _refund_range, _same_word, _uncredited,
                                 active_suggestion_rules, suggest_all, suggest_description)

# ---------------------------------------------------------------------------
# Reading the report
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# What the ledger already has
# ---------------------------------------------------------------------------

def same_memo(one, other):
    """ Whether two memos are the same text, ignoring case and runs of spaces. """
    return bool(identity_text(one)) and identity_text(one) == identity_text(other)


def ledger_charges(lines):
    """
    ``{key: [WorkdayTransaction]}``: the journal lines charged to each PO line.

    A journal line belongs to a PO line when Workday lists its invoice on that
    line (its Operational Transaction reads "Supplier Invoice: <number>") and
    its memo is the line's memo. Every invoice on the example report that was in
    the ledger matched this way. When one invoice carries two lines with the
    same memo, the line whose listed invoice amount is nearest takes it, and
    between two billed the same, the one charged less often on that invoice. A
    journal line is only ever counted once. So pass every line of an order: a
    line left out has its charges counted on the one beside it.

    :param lines: ``{key: PurchaseOrderLine}``
    """
    by_reference = defaultdict(list)
    for key, line in lines.items():
        for invoice in line.invoices or []:
            reference = "%s: %s" % (invoice['kind'], invoice['number'])
            by_reference[identity_text(reference)].append((key, line, invoice))

    out = defaultdict(list)
    if not by_reference:
        return out
    references = {"%s: %s" % (invoice['kind'], invoice['number'])
                  for line in lines.values() for invoice in line.invoices or []}
    taken = Counter()
    for txn in (WorkdayTransaction.objects.filter(operational_transaction__in=references).with_allocation()
                .order_by('accounting_date', 'pk')):
        candidates = [(key, line, invoice)
                      for key, line, invoice in by_reference.get(identity_text(txn.operational_transaction), [])
                      if same_memo(txn.journal_line_memo, line.memo)]
        if not candidates:
            continue
        amount = abs(money(txn.net_amount))
        reference = identity_text(txn.operational_transaction)
        candidates.sort(key=lambda item: (abs(amount - abs(money(Decimal(item[2]['amount'])))),
                                          taken[item[0], reference]))
        chosen = candidates[0][0]
        taken[chosen, reference] += 1
        out[chosen].append(txn)
    return out


def _charges_on(po_line):
    """ The journal lines charged to one PO line, told apart from its order's other lines. """
    return ledger_charges({line.pk: line for line in po_line.purchase_order.lines.all()}).get(po_line.pk, [])


def charged(transactions):
    """ What a PO line has cost so far: its journal lines, money out positive, credits off. """
    return -sum((money(txn.net_amount) for txn in transactions), ZERO)


def encumbrance_date(order):
    """
    The day an encumbrance for ``order`` is dated: the day the PO was raised,
    when the money was committed in Workday. A PO from a year already closed
    takes the first day of the next open year instead, so a late upload does
    not change a closed year's figures.
    """
    day = order.document_date or timezone.localdate()
    closed = set(FiscalYearClose.objects.values_list('fiscal_year', flat=True))
    while fiscal_year_for(day) in closed:
        day = fiscal_year_bounds(fiscal_year_for(day))[1] + datetime.timedelta(days=1)
    return day


# ---------------------------------------------------------------------------
# What the upload proposes
# ---------------------------------------------------------------------------

NEW, ADOPT, CREDITED, NEEDS_YOU = 'new', 'adopt', 'credited', 'needs_you'
CHANGED, RELEASE = 'changed', 'release'

#: Sections that change encumbrance lines already there, rather than add new ones.
KEEP_IN_STEP = (CHANGED, RELEASE)

#: Sections of the review page, in order: (kind, heading, explanation). The
#: explanations are listed in the page's folded *How this works*.
SECTIONS = (
    (NEW, "New", "open purchase order lines with nothing encumbered for them yet."),
    (ADOPT, "Replaces your encumbrance",
     "an encumbrance you made by hand that looks like this order. Applying it replaces your "
     "encumbrance's line with the PO's lines at the PO's amounts, and keeps your fund, SGA line, "
     "category and event. Ticked only when one order fits."),
    (CHANGED, "Changed in Workday",
     "lines already encumbered whose amount Workday changed since the last upload, or that lnldb "
     "holds less for than is still to be charged. Applying one changes what is encumbered and "
     "keeps everything else about it. A line split between funds changes in proportion."),
    (RELEASE, "Finished: release what's left",
     "lines with money still encumbered that will not be charged again: Workday has closed the "
     "purchase order, or the ledger has charged the line in full. Applying one removes what is "
     "still encumbered; what was already charged stays. Not ticked when Workday still expects "
     "a charge."),
    (NEEDS_YOU, "Needs you",
     "lines that couldn't be saved as filled in; the reason is above each. Not ticked: fill them "
     "in and tick them, or leave them."),
    (CREDITED, "Charged, then credited back",
     "Workday charged these lines, credited the charge back, and still holds them open. That "
     "happens when an order is canceled, and also when the supplier will bill again, for "
     "example once the delivery is received in Workday. Not ticked: tick them if you expect to "
     "pay, or ask procurement to close the purchase orders listed."),
)

#: How close a hand-made encumbrance's amount must be to a PO's to replace it.
ADOPT_TOLERANCE = Decimal('0.25')

#: Words too common in memos and descriptions to say two of them are the same order.
COMMON_WORDS = frozenset((
    'and', 'for', 'the', 'with', 'from', 'new', 'replacement', 'replacements', 'restock',
    'order', 'orders', 'lnl', 'wpi', 'maintenance', 'repair', 'consumables', 'legacy',
    'equipment', 'rental', 'rentals', 'shipping', 'misc', 'parts', 'supplies', 'case', 'cases',
))


class ProposalRow:
    """ One encumbrance line an upload proposes, before its form is built. """

    def __init__(self, prefix, po_line, amount, suggestions, initial=None):
        self.prefix = prefix
        self.po_line = po_line
        self.amount = money(amount)
        self.suggestions = suggestions
        self.initial = dict(initial or {})
        self.form = None


class Adjustment:
    """
    One open encumbrance line a later upload changes: what it holds now and
    what it would hold, both as positive amounts. ``new`` of zero releases it.
    """

    def __init__(self, entry, old, new):
        self.entry = entry
        self.old = money(old)
        self.new = money(new)

    @property
    def difference(self):
        return self.new - self.old


class ProposalGroup:
    """
    What applying one tick box does: one PO line encumbered, one hand-made
    encumbrance line replaced by its PO's lines, or the open encumbrance lines
    of one PO line changed or released.
    """

    def __init__(self, kind, key, po_lines, ticked=True, replaces=None):
        self.kind = kind
        self.key = key
        self.po_lines = po_lines
        self.ticked = ticked
        self.replaces = replaces
        self.rows = []
        #: For a change or release: [Adjustment], one per open line.
        self.adjustments = []
        #: Facts worth knowing; and things to check before ticking, shown louder.
        self.notes = []
        self.warnings = []

    @property
    def keeps_in_step(self):
        return self.kind in KEEP_IN_STEP

    @property
    def columns(self):
        """ How many columns the group's table has, for its heading row. """
        return 5 if self.keeps_in_step else 8

    @property
    def held(self):
        """ What the lines being changed hold now. """
        return sum((adjustment.old for adjustment in self.adjustments), ZERO)

    @property
    def becomes(self):
        """ What they would hold afterwards. """
        return sum((adjustment.new for adjustment in self.adjustments), ZERO)

    @property
    def order(self):
        return self.po_lines[0].purchase_order

    @property
    def total(self):
        return sum((row.amount for row in self.rows), ZERO)

    @property
    def tick_name(self):
        return 'apply-%s' % self.key

    @property
    def lines_label(self):
        """ ``26100578-PO · lines 3, 4, 5`` """
        numbers = [str(line.line_number) for line in self.po_lines]
        return "%s · line%s %s" % (self.order.number, 's' if len(numbers) > 1 else '',
                                   ', '.join(numbers))

    @property
    def memos(self):
        """ The lines' memos, each once, or their items where a memo is blank. """
        out = []
        for line in self.po_lines:
            text = line.memo or line.item
            if text and text not in out:
                out.append(text)
        return out

    @property
    def goods(self):
        return sum((money(line.extended) for line in self.po_lines), ZERO)

    @property
    def extras(self):
        """ Freight, tax and other charges on the lines. """
        return sum((line.extras for line in self.po_lines), ZERO)

    @property
    def obligation(self):
        return sum((money(line.obligation) for line in self.po_lines), ZERO)

    @property
    def account(self):
        """ The account the lines are in, e.g. ``226-AG``, or ``''``. """
        return self.po_lines[0].partition_code_label


class Review:
    """ Everything one upload of the report would change, for the review page. """

    def __init__(self, po_file):
        self.po_file = po_file
        self.groups = []
        self.charged_in_full = 0
        self.on_finished_orders = 0
        self.already_encumbered = 0
        self.waiting_to_match = 0
        # [(po_line, how much more than its order the ledger has charged)]
        self.over_charged = []
        # [(PurchaseOrder, what is encumbered on it, an Encumbrance id)]: orders
        # with money encumbered that the report doesn't list.
        self.missing = []
        # {PO line key: what was ordered before Workday cut it}: the cuts not made here yet.
        self.cuts = {}

    def groups_of(self, kind):
        return [group for group in self.groups if group.kind == kind]

    @property
    def sections(self):
        """ ``[(kind, heading, explanation, groups)]`` for the sections that have any. """
        return [(kind, heading, text, self.groups_of(kind)) for kind, heading, text in SECTIONS
                if self.groups_of(kind)]

    @property
    def nothing_to_do(self):
        """ The lines needing nothing, counted by why, as phrases for the page's footer. """
        out = []
        for count, what in ((self.charged_in_full, "already charged in full"),
                            (self.on_finished_orders, "on closed purchase orders"),
                            (self.already_encumbered, "already encumbered"),
                            (self.waiting_to_match,
                             "on closed purchase orders with charges still to match in the queue")):
            if count:
                out.append("%s line%s %s" % (count, '' if count == 1 else 's', what))
        return out

    @property
    def over_charged_warnings(self):
        """
        One sentence per line the ledger has charged past its order. A supplier
        that ships the wrong thing often bills again and credits later, so
        nothing is encumbered for it, but the treasurer should know.
        """
        return ["%s · line %s (%s) is charged %s more than ordered, so nothing is encumbered for it. "
                "If the supplier billed twice, a credit should follow."
                % (line.purchase_order.number, line.line_number, line.purchase_order.supplier,
                   dollars(excess))
                for line, excess in self.over_charged]

    @property
    def ticked_total(self):
        return sum((group.total for group in self.groups if group.ticked), ZERO)

    @property
    def ticked_changes(self):
        """ How many ticked groups change or release lines already encumbered. """
        return sum(1 for group in self.groups if group.ticked and group.keeps_in_step)

    @property
    def missing_total(self):
        return sum((held for order, held, header in self.missing), ZERO)

    @property
    def apply_label(self):
        """ The button's words for what is ticked; po_review.js keeps them up to date. """
        return apply_label(self.ticked_total, self.ticked_changes)

    @property
    def all_sections(self):
        """ Every section's heading and explanation, for *How this works*. """
        return [(heading, text) for kind, heading, text in SECTIONS]

    @property
    def credited_orders(self):
        """ The PO numbers holding lines charged and credited back, for procurement. """
        numbers = []
        for group in self.groups_of(CREDITED):
            if group.order.number not in numbers:
                numbers.append(group.order.number)
        return numbers

    def group(self, key):
        for group in self.groups:
            if group.key == key:
                return group
        return None


def apply_label(total, changes):
    """
    ``Encumber $1,100.00``, ``Apply 2 changes``, or both joined: what the
    review page's button says it will do.
    """
    changed = "%s %s change%s" % ("apply" if total else "Apply", changes, '' if changes == 1 else 's')
    if total and changes:
        return "Encumber %s and %s" % (dollars(total), changed)
    if changes:
        return changed
    return "Encumber %s" % dollars(total)


def _key(*parts):
    """ A form prefix from ``parts``: letters, digits and hyphens only. """
    return re.sub(r'[^A-Za-z0-9]+', '-', '-'.join(str(part) for part in parts)).strip('-').lower()


def _existing_lines(po_file):
    """ ``{key: saved PurchaseOrderLine}`` for the lines of this file already on record. """
    out = {}
    numbers = list(po_file.orders)
    for line in (PurchaseOrderLine.objects.filter(purchase_order__number__in=numbers)
                 .select_related('purchase_order')):
        out[(line.purchase_order.number, line.line_number)] = line
    return out


def _charged_and_credited(line):
    """
    Invoiced at some point but nothing invoiced now, and still open: the
    supplier's invoices were credited back, and Workday kept the line. The
    report can't say whether the order was canceled or will be billed again.
    """
    return bool(line.invoices) and not money(line.invoiced) and money(line.workday_remaining) > 0


def _words(text):
    """
    The words worth comparing in ``text``: the words the queue matches an SGA
    line's name on (:func:`finance.suggestions._line_words`), less ones every
    order shares, and each pair of neighboring words joined, so "Roadcases"
    meets "Road Cases".
    """
    tokens = re.findall(r'[a-z]+|\d+', (text or '').lower())
    words = {word for word in _line_words(text) if word not in COMMON_WORDS}
    words.update(one + two for one, two in zip(tokens, tokens[1:]) if one not in COMMON_WORDS)
    return words


def _shares_a_word(text, candidates):
    mine = _words(text)
    return any(_same_word(word, other) for word in mine for other in candidates)


def _hand_text(entry):
    header = entry.encumbrance.description if entry.encumbrance_id else ''
    return ' '.join(filter(None, (header, entry.description, entry.audit_explanation)))


def _brand(supplier):
    """
    The word a supplier goes by: its first that isn't a common word or a single
    letter ("B&H", "Amazon", "Home" of "The Home Depot") or ``''``.
    """
    for word in re.findall(r'[a-z0-9&]+', (supplier or '').lower()):
        if len(word) > 1 and word not in COMMON_WORDS:
            return word
    return ''


def _names_the_order(entry, lines):
    """
    Whether a hand-made encumbrance line says it is for these PO lines: it names
    the supplier (:func:`_brand`) or the PO's number, shares a distinctive word
    with a memo or item, or is charged to the SGA line a memo names. ``lines``
    is ``[(PurchaseOrderLine, suggestions)]``.
    """
    order = lines[0][0].purchase_order
    text = _hand_text(entry)
    tokens = re.findall(r'[a-z0-9&]+', text.lower())
    digits = re.sub(r'\D', '', order.number)
    if digits and digits in re.sub(r'\D', ' ', text).split():
        return True
    brand = _brand(order.supplier)
    if brand and brand in tokens:
        return True
    for line, suggestions in lines:
        if _shares_a_word(text, _words(' '.join((line.memo, line.item)))):
            return True
        target = suggestions.get('fr_line_target')
        if entry.fr_line_target_id and target is not None and target.value == entry.fr_line_target_id:
            return True
    return False


def twin_encumbrance(description, total):
    """
    An encumbrance still waiting for its charge that a new one looks like: it
    holds the same ``total``, and the two share a distinctive word (in the
    description, a line's or the supplier's name) or the PO's number, or are
    called the same. A small number both mention, such as a size or a year, is
    nothing alike. ``None`` when there isn't one.
    """
    total = -abs(total)
    half = Decimal('0.005')  # SQLite adds amounts up as floats
    open_now = (Encumbrance.objects
                .annotate(held=Sum('lines__amount', filter=Q(lines__parent_transaction__isnull=True)))
                .filter(held__range=(total - half, total + half)).select_related('purchase_order').prefetch_related('lines'))
    called = normalize_term(description)
    numbers = set(re.findall(r'\d{5,}', description))
    for held in open_now:
        order = held.purchase_order
        text = ' '.join([held.description, *(line.description for line in held.lines.all()),
                         *([order.supplier, order.number] if order else ())])
        if (normalize_term(held.description) == called
                or _shares_a_word(description, {word for word in _words(text) if not word.isdigit()})
                or numbers.intersection(re.findall(r'\d{5,}', text))):
            return held
    return None


def _close(amount, target):
    target = abs(money(target))
    return bool(target) and abs(abs(money(amount)) - target) <= target * ADOPT_TOLERANCE


def _adoptions(open_lines, amounts, suggestions, exclude=()):
    """
    ``[(hand-made line, [PO line keys], ambiguous)]``: each hand-made open
    encumbrance line that looks like some of this upload's open PO lines.
    ``open_lines``, ``amounts`` and ``suggestions`` are all keyed by PO line key;
    hand-made lines whose pk is in ``exclude`` are left out.

    A line is compared with each PO line on its own, the lines of one PO that
    go to the same fund, and every open line of one PO; its amount must be
    within :data:`ADOPT_TOLERANCE` of their goods or of what is to be
    encumbered, and it must name the order (:func:`_names_the_order`). Closer
    amounts win, then a single PO line over several. Each PO line is taken once.
    """
    by_order = defaultdict(list)
    for key, line in open_lines.items():
        by_order[line.purchase_order.number].append(key)

    candidate_sets = []
    for number, keys in by_order.items():
        for key in keys:
            candidate_sets.append((key,))
        by_fund = defaultdict(list)
        for key in keys:
            fund = suggestions[key].get('fund_source')
            by_fund[fund.value if fund is not None else None].append(key)
        for group in by_fund.values():
            if len(group) > 1:
                candidate_sets.append(tuple(group))
        if len(keys) > 1 and tuple(keys) not in candidate_sets:
            candidate_sets.append(tuple(keys))

    hand_lines = list(ParsedTransaction.objects
                      .filter(parent_transaction__isnull=True, status=TransactionStatus.PENDING,
                              amount__lt=0, po_line__isnull=True, encumbrance__isnull=False)
                      .exclude(pk__in=list(exclude))
                      .select_related('encumbrance', 'fund_source', 'fr_line_target__funding_request')
                      .order_by('pk'))

    scored = []
    for entry in hand_lines:
        options = []
        for keys in candidate_sets:
            lines = [open_lines[key] for key in keys]
            goods = sum((money(line.extended) for line in lines), ZERO)
            owed = sum((amounts[key] for key in keys), ZERO)
            if not (_close(entry.amount, goods) or _close(entry.amount, owed)):
                continue
            if not _names_the_order(entry, [(open_lines[key], suggestions[key]) for key in keys]):
                continue
            gap = min(abs(abs(money(entry.amount)) - goods), abs(abs(money(entry.amount)) - owed))
            options.append(((gap / max(goods, owed, Decimal('0.01')), len(keys)), keys))
        options.sort(key=lambda option: option[0])
        if options:
            scored.append((entry, options))

    # The best fits claim their lines first.
    scored.sort(key=lambda item: item[1][0][0])
    taken = set()
    out = []
    for entry, options in scored:
        free = [option for option in options if not taken.intersection(option[1])]
        if not free:
            continue
        best = free[0]
        ambiguous = len(free) > 1 and free[1][0] == best[0]
        taken.update(best[1])
        out.append((entry, list(best[1]), ambiguous))
    return out


def _kept_suggestions(entry):
    """
    A hand-made encumbrance line's own routing, as suggestions that fill the
    boxes in and say where they came from: the Treasurer's encumbrance beats
    the memo.
    """
    reason = 'Your encumbrance “%s”' % (entry.encumbrance.description if entry.encumbrance_id
                                        else entry.description)
    out = {}
    pairs = (('fund_source', entry.fund_source), ('spend_category', entry.lnl_spend_category),
             ('fr_line_target', entry.fr_line_target), ('linked_event', entry.linked_event))
    for key, value in pairs:
        if value is not None:
            out[key] = Suggestion(value.pk, HIGH, reason, str(value), source=KEPT)
    if entry.fr_line_target is not None:
        request = entry.fr_line_target.funding_request
        out['fr_request'] = Suggestion(request.pk, HIGH, reason, str(request), source=KEPT)
    return out


def _line_left(line_pk, cache):
    """ What an SGA line has left, or ``None`` while it is pending SGA approval. """
    if line_pk not in cache:
        line = FRLineItem.objects.select_related('funding_request').filter(pk=line_pk).first()
        cache[line_pk] = (line, line.remaining if line is not None else None)
    return cache[line_pk]


def waiting_in_queue(transactions):
    """
    What a PO line's imported but unsettled journal lines will still do to its
    SGA line once settled: a credit gives money back (+), a charge uses it (-).
    """
    return sum((money(txn.unallocated_amount) for txn in transactions), ZERO)


def _over_warning(sga_line_pk, needed, cache, waiting=ZERO):
    """
    A warning when encumbering ``needed`` more on an SGA line (a funding
    request's or a budget's) takes it past what it has left, or ``''``.

    The encumbrance stays on that line either way. Running short is the
    Treasurer's to resolve, and nothing is ever moved to another fund to make
    it fit. ``waiting`` (see :func:`waiting_in_queue`) is counted as if already
    settled, so a credit still in the queue doesn't read as a shortfall.
    Proposals on one line share ``cache``, so two PO lines on it add up.
    """
    sga_line, left = _line_left(sga_line_pk, cache)
    if sga_line is None or left is None:
        return ''
    have = money(left) + money(waiting)
    cache[sga_line_pk] = (sga_line, have - money(needed))
    if money(needed) <= have:
        return ''
    queue = ''
    if waiting:
        queue = (", counting %s %s for this PO line still waiting in the queue"
                 % (dollars(abs(waiting)), "of credits" if waiting > 0 else "of charges"))
    if have > 0:
        situation = ("%s has %s left%s, so this goes %s over it"
                     % (sga_line.label, dollars(have), queue, dollars(money(needed) - have)))
    else:
        situation = "%s has nothing left%s, so all of this goes over it" % (sga_line.label, queue)
    return ("%s. It is still encumbered there: if SGA won't pay all of it, change the line or "
            "charge part of it elsewhere." % situation)


def _fund_named_in(memo):
    """
    The fund a memo names in words ("Workbox, Cases, Legacy") or ``None``.
    The suggestions don't read this (only a request number decides the fund
    from a memo), so it is only used to point out a disagreement.
    """
    segments = {normalize_term(part) for part in re.split(r'[,()]', memo or '') if part.strip()}
    for source in FundSource.objects.active():
        names = {normalize_term(source.name), normalize_term(source.slug)}
        names.update(normalize_term(value) for value in (source.workday_tracking_values or '').split(','))
        if segments & (names - {''}):
            return source
    return None


def _fund_note(po_line, suggestions):
    """
    Says so when the fund filled in disagrees with Workday's Tracking or with a
    fund the memo names in words, so the Treasurer looks before ticking.
    """
    from finance.models import fund_source_for_tracking
    fund = suggestions.get('fund_source')
    if fund is None:
        return ''
    chosen = FundSource.objects.filter(pk=fund.value).first()
    named = _fund_named_in(po_line.memo)
    if named is not None and named.pk != fund.value:
        return ("The memo says %s, but %s is filled in (%s). Check which is right."
                % (named, chosen, fund.reason))
    tracking = po_line.worktag('tracking')
    tracked = fund_source_for_tracking(tracking) if tracking else None
    if tracked is not None and tracked.pk != fund.value:
        return ("Workday's Tracking says %s; %s is filled in from the memo, which wins. Check which "
                "is right." % (tracking, chosen))
    return ''


def _not_offered(sga_line, day):
    """
    Why the review's form can't fill ``sga_line`` in for an encumbrance dated
    ``day``, or ``''``. The form offers only the open lines of that day's year
    (:meth:`finance.forms.BaseAllocationForm._offer_lines`), so the box would
    render empty, and saving it would be refused.
    """
    from finance.forms import open_fr_lines
    year = fiscal_year_for(day)
    # Approved lines only: the review applies a page at a time, with no Save
    # anyway, so a line SGA approved nothing on waits under Needs you.
    if (open_fr_lines().chargeable()
            .filter(pk=sga_line.pk, funding_request__fiscal_year=year).exists()):
        return ''
    request = sga_line.funding_request
    if request.fiscal_year != year:
        closed = (" (FY%s is closed, so the encumbrance is dated %s)"
                  % (str(request.fiscal_year)[-2:], "%s %s, %s" % (day.strftime('%b'), day.day, day.year))
                  if FiscalYearClose.objects.filter(fiscal_year=request.fiscal_year).exists() else '')
        return ("The memo names %s, an FY%s line, but the encumbrance is in FY%s%s. Pick the SGA "
                "line, ticking Other year if it is right." % (sga_line.label, str(request.fiscal_year)[-2:],
                                                              str(year)[-2:], closed))
    return ("The memo names %s, which can't be charged now: its request is closed, or SGA approved "
            "nothing on it. Pick the SGA line." % sga_line.label)


def _needs_you(po_line, suggestions, day=None):
    """
    Why lnldb can't fill a line in well enough to tick it, or ``''``: what
    saving it as filled in would be refused for, said before anyone clicks.

    :param day: the day its encumbrance is dated (:func:`encumbrance_date`)
    """
    if po_line.matched_partition_code is None:
        return ("Its Student Organization (%s) is neither account lnldb knows."
                % (po_line.partition_worktag or "blank"))
    if suggestions.get('warning'):
        return suggestions['warning']
    fund = suggestions.get('fund_source')
    if fund is None or not fund.is_lookup:
        return "Nothing in the memo or Workday's worktags says which fund it comes out of."
    target = suggestions.get('fr_line_target')
    sga_line = (FRLineItem.objects.filter(pk=target.value).first()
                if target is not None and target.is_lookup else None)
    problem = line_charge_problem(FundSource.objects.filter(pk=fund.value).first(), sga_line)
    if problem:
        return problem
    if sga_line is not None:
        problem = _not_offered(sga_line, day or encumbrance_date(po_line.purchase_order))
        if problem:
            return problem
    category = suggestions.get('spend_category')
    if category is None or not category.is_lookup:
        return "Nothing in the memo or Workday's worktags says which spend category it is."
    return ''


def _spread(entries, total):
    """
    ``[Adjustment]`` giving ``entries`` (one PO line's open encumbrance
    lines) ``total`` between them, each in proportion to what it holds now,
    so a line split two thirds SGA stays two thirds SGA. The shares add up
    to ``total`` exactly. When none holds anything, the last takes it all.
    """
    held = [abs(money(entry.amount)) for entry in entries]
    weights = held if any(held) else [ZERO] * (len(held) - 1) + [Decimal(1)]
    return [Adjustment(entry, old, share)
            for entry, old, share in zip(entries, held, _allocate(money(total), weights))]


def _step_group(kind, key, line, adjustments, ticked=True):
    group = ProposalGroup(kind, _key('c' if kind == CHANGED else 'r', key[0], key[1]), [line],
                          ticked=ticked)
    group.adjustments = adjustments
    return group


def ordered_before_cut(po_line):
    """
    What a saved PO line is encumbered for: its obligation, or what that was
    before a cut in Workday that hasn't been made here (``last_obligation``).
    """
    return max(money(po_line.obligation), money(po_line.last_obligation))


def _keep_in_step(review, key, line, saved, entries, transactions, left_cache):
    """
    What an upload does about a PO line that already has money encumbered:
    a group under *Changed in Workday* or *Finished*, or ``None`` with the
    line counted as needing nothing.

    A cut left unticked, or skipped, is offered again by the next upload, no
    longer ticked: leaving it was somebody's answer. ``last_obligation`` is
    what the line was encumbered for until the cut is made (:func:`apply_review`).

    Hand edits stand. The encumbrance changes only when Workday's own figure for
    the line changed since the last upload (by the same amount, so whatever
    the Treasurer did to it is kept) or when the ledger shows it short: less
    held than is still to be charged, which a credit settled without going back
    on the encumbrance leaves behind. While a charge for the line is still
    waiting in the queue, the ledger's figure isn't judged at all: the charge
    will draw from the encumbrance when it is matched, and until then the line
    looks charged twice.

    :param saved: the line as the last upload recorded it
    :param entries: its open encumbrance lines, oldest first
    :param transactions: the journal lines charged to it (:func:`ledger_charges`)
    """
    order = line.purchase_order
    held = sum((abs(money(entry.amount)) for entry in entries), ZERO)
    waiting = any(money(txn.unallocated_amount) for txn in transactions)
    obligation = money(line.obligation)
    spent = charged(transactions)
    still_to_come = obligation - spent

    if order.is_finished:
        if waiting:
            review.waiting_to_match += 1
            return None
        group = _step_group(RELEASE, key, line, _spread(entries, ZERO))
        group.notes.append("%s is %s in Workday, so the %s still encumbered will never be charged."
                           % (order.number, order.status, dollars(held)))
        return group

    previous = ordered_before_cut(saved)
    left = previous != money(saved.obligation) and obligation < previous
    if left and waiting:
        # As below: the charge draws on what is encumbered first, and then the cut can be judged.
        review.cuts[key] = previous
        review.already_encumbered += 1
        return None
    if left and (still_to_come <= 0 or held <= still_to_come):
        # Made by hand since, or charged past: what is left to say is the ledger's, below.
        left, previous = False, money(saved.obligation)
    if previous != obligation:
        becomes = held + (obligation - previous)
        note = "Workday changed the line from %s to %s%s" % (
            dollars(previous), dollars(obligation), '' if left else " since the last upload")
        if not waiting and still_to_come <= 0:
            # The ledger already has all of the smaller order, or more.
            becomes = ZERO
        elif not waiting and becomes < still_to_come:
            becomes = still_to_come
        if becomes <= 0:
            group = _step_group(RELEASE, key, line, _spread(entries, ZERO))
            review.cuts[key] = previous
            group.notes.append(note + ", which leaves nothing to encumber.")
            return group
        if becomes == held:
            review.already_encumbered += 1
            return None
        if becomes < held:
            review.cuts[key] = previous
        group = _step_group(CHANGED, key, line, _spread(entries, becomes), ticked=not left)
        group.notes.append("%s, so what is encumbered changes from %s to %s."
                           % (note, dollars(held), dollars(becomes)))
        if left:
            group.warnings.append("Not ticked: this cut was left out when it was last offered.")
        return _with_over_warnings(group, transactions, left_cache)

    if waiting:
        review.already_encumbered += 1
        return None

    if still_to_come <= 0:
        if still_to_come < 0:
            text = ("The ledger has charged the line %s more than ordered (%s of %s)"
                    % (dollars(-still_to_come), dollars(spent), dollars(obligation)))
        else:
            text = "The ledger has charged the line in full (%s)" % dollars(spent)
        remaining = money(line.workday_remaining)
        group = _step_group(RELEASE, key, line, _spread(entries, ZERO), ticked=remaining <= 0)
        group.notes.append("%s, so the %s still encumbered would count it twice."
                           % (text, dollars(held)))
        if remaining > 0:
            group.warnings.append("Workday still shows %s to be charged on it, so it isn't ticked. "
                                  "Check in Workday before releasing it." % dollars(remaining))
        return group

    if held < still_to_come:
        group = _step_group(CHANGED, key, line, _spread(entries, still_to_come))
        group.notes.append(
            "lnldb holds %s for it, but %s is still to be charged: %s ordered, less %s charged in "
            "the ledger. A credit settled without going back on the encumbrance, or a charge matched "
            "to another encumbrance, leaves it short. If you lowered it on purpose, untick it."
            % (dollars(held), dollars(still_to_come), dollars(obligation), dollars(spent)))
        return _with_over_warnings(group, transactions, left_cache)

    review.already_encumbered += 1
    return None


def _with_over_warnings(group, transactions, left_cache):
    """ Warns, as for a new line, when encumbering more takes an SGA line past what it has left. """
    for adjustment in group.adjustments:
        entry = adjustment.entry
        if adjustment.difference > 0 and entry.fr_line_target_id:
            over = _over_warning(entry.fr_line_target_id, adjustment.difference, left_cache,
                                 waiting_in_queue(transactions))
            if over:
                group.warnings.append(over)
    return group


def _open_po_entries(saved_lines):
    """ ``{po_line pk: [open encumbrance line]}`` for saved PO lines, oldest first. """
    out = defaultdict(list)
    for entry in (ParsedTransaction.objects
                  .filter(parent_transaction__isnull=True, status=TransactionStatus.PENDING,
                          po_line__in=list(saved_lines))
                  .select_related('encumbrance', 'fund_source', 'lnl_spend_category',
                                  'fr_line_target__funding_request')
                  .order_by('pk')):
        out[entry.po_line_id].append(entry)
    return out


def missing_orders(po_file):
    """
    ``[(PurchaseOrder, encumbered, Encumbrance id)]``: purchase orders with money
    still encumbered that this report doesn't list. The report should be the
    whole fiscal year, so one missing usually means it was run with other filters.
    A line gone from an order it does list is named by itself, as a
    ``PurchaseOrderLine``.
    """
    held = OrderedDict()
    for entry in (ParsedTransaction.objects
                  .filter(parent_transaction__isnull=True, status=TransactionStatus.PENDING,
                          po_line__isnull=False)
                  .select_related('po_line__purchase_order')
                  .order_by('po_line__purchase_order__number', 'pk')):
        order = entry.po_line.purchase_order
        if (order.number, entry.po_line.line_number) in po_file.lines:
            continue
        gone = entry.po_line if order.number in po_file.orders else order
        held.setdefault(gone, [gone, ZERO, entry.encumbrance_id])[1] += abs(money(entry.amount))
    return [tuple(values) for values in held.values()]


def _charged_already(done_lines, charges, exclude):
    """
    *Finished* groups, not ticked, for hand-made encumbrance lines that look
    like a PO line the ledger has charged and that nothing more will be charged
    on: the double count that settling the charge the ordinary way leaves.

    It is the same resemblance that proposes a hand-made encumbrance for
    replacement (:func:`_adoptions`), so it is only a resemblance: the line is
    named and left unticked. A line logged after the last charge arrived is
    left out, since that is more likely the next order of the same thing, and
    so is a PO line with a charge still waiting in the queue, which may yet be
    matched to the encumbrance.

    :param done_lines: ``{key: PurchaseOrderLine}``
    """
    # A charge still in the queue may yet be matched to the encumbrance; only a
    # settled one makes it a double count.
    done_lines = OrderedDict((key, line) for key, line in done_lines.items()
                             if not any(money(txn.unallocated_amount) for txn in charges.get(key, [])))
    if not done_lines:
        return []
    spent = {key: charged(charges.get(key, [])) for key in done_lines}
    out = []
    for entry, keys, ambiguous in _adoptions(done_lines, spent, {key: {} for key in done_lines},
                                             exclude=exclude):
        transactions = [txn for key in keys for txn in charges.get(key, [])]
        last = max(txn.accounting_date for txn in transactions)
        if entry.effective_date > last:
            continue
        lines = [done_lines[key] for key in keys]
        group = _step_group(RELEASE, ('h', entry.pk), lines[0],
                            [Adjustment(entry, abs(money(entry.amount)), ZERO)], ticked=False)
        group.po_lines = lines
        held = dollars(abs(money(entry.amount)))
        group.notes.append(
            "Your encumbrance “%s” (%s) looks like %s, which the ledger has charged %s (%s). If it "
            "is the same purchase, it is counted twice: release it."
            % (entry.encumbrance.description, held,
               "this order line" if len(lines) == 1 else "these order lines",
               dollars(sum((spent[key] for key in keys), ZERO)),
               ", ".join(sorted({txn.reference for txn in transactions}))))
        group.warnings.append("Not ticked: lnldb can only tell from the description and amount. "
                              "Tick it if it is the same purchase.")
        out.append(group)
    return out


def _adoption_group(entry, owed, ambiguous, transactions, left_cache):
    """
    The group that offers to take over ``entry``, an encumbrance made by hand,
    with the PO lines it looks like: ``owed`` is ``[(PO line, amount)]``. Not
    ticked when it is ``ambiguous``: as much like other lines of the upload.
    """
    lines = [line for line, _ in owed]
    group = ProposalGroup(ADOPT, _key('h', entry.pk), lines, ticked=not ambiguous, replaces=entry)
    kept = _kept_suggestions(entry)
    initial = {'project_tag': entry.project_tag_id, 'is_projection': entry.is_projection}
    for index, (line, amount) in enumerate(owed):
        group.rows.append(ProposalRow('%s-%s' % (group.key, index), line, amount, kept, initial))
    difference = group.total - abs(money(entry.amount))
    if difference:
        extras = sum((line.extras for line in lines), ZERO)
        group.notes.append(
            "Your encumbrance holds %s; the PO's line%s come%s to %s%s."
            % (dollars(abs(money(entry.amount))), 's' if len(lines) > 1 else '',
               '' if len(lines) > 1 else 's', dollars(group.total),
               ", %s of it freight, tax and other charges" % dollars(extras)
               if any(line.extras for line in lines) else ''))
    if ambiguous:
        group.warnings.append("It looks just as much like other lines of this upload, so it "
                              "isn't ticked. Check it is the right order before applying.")
    if entry.fr_line_target_id:
        # The line already counts what was encumbered by hand; only the
        # difference is new.
        over = _over_warning(entry.fr_line_target_id, difference, left_cache, waiting_in_queue(transactions))
        if over:
            group.warnings.append(over)
    return group


def _new_group(key, line, owed, suggestions, day, transactions, left_cache):
    """
    The group that proposes a new encumbrance of ``owed`` for one PO line,
    dated ``day``: under *Needs you*, and not ticked, when its memo doesn't
    say enough to fill it in.
    """
    problem = _needs_you(line, suggestions, day)
    group = ProposalGroup(NEEDS_YOU if problem else NEW, _key('l', key[0], key[1]), [line],
                          ticked=not problem)
    group.warnings.extend(said for said in (problem, _fund_note(line, suggestions)) if said)
    if owed < money(line.obligation):
        group.notes.append("%s of the line is already charged in the ledger, so only the %s "
                           "still to come is encumbered."
                           % (dollars(money(line.obligation) - owed), dollars(owed)))
    target = suggestions.get('fr_line_target')
    if target is not None and target.is_lookup:
        over = _over_warning(target.value, owed, left_cache, waiting_in_queue(transactions))
        if over:
            group.warnings.append(over)
    group.rows = [ProposalRow(group.key + '-0', line, owed, suggestions)]
    return group


def build_review(po_file):
    """
    Work out what an upload proposes, without writing anything.

    Every open PO line still owed money is either already encumbered (left
    alone, changed or released), charged and credited back, taken over by a hand-made encumbrance that
    looks like it, or proposed new: under *Needs you* when its memo doesn't
    say enough to fill it in.
    """
    review = Review(po_file)
    existing = _existing_lines(po_file)
    charges = ledger_charges(po_file.lines)
    rules = active_suggestion_rules()
    encumbered = _open_po_entries(existing.values())
    review.missing = missing_orders(po_file)
    left_cache = {}

    open_lines = OrderedDict()
    amounts = {}
    credited = []
    # Lines nothing more will be charged on, that the ledger has charged: a
    # hand-made encumbrance that looks like one of them is probably counted twice.
    done_lines = OrderedDict()
    for key, line in po_file.lines.items():
        saved = existing.get(key)
        if saved is not None and encumbered.get(saved.pk):
            group = _keep_in_step(review, key, line, saved, encumbered[saved.pk],
                                  charges.get(key, []), left_cache)
            if group is not None:
                review.groups.append(group)
            continue
        # Only what reached the ledger counts: an invoice Workday lists but never
        # posted (a wrong shipment's, say) changes nothing, and an invoice and
        # the credit that undoes it cancel out however many times it happens.
        spent = charged(charges.get(key, []))
        if line.purchase_order.is_finished:
            review.on_finished_orders += 1
            if spent > 0:
                done_lines[key] = line
            continue
        owed = money(line.obligation) - spent
        if owed <= 0 and spent > 0:
            done_lines[key] = line
        if owed < 0:
            review.over_charged.append((line, -owed))
            continue
        if owed == 0:
            review.charged_in_full += 1
            continue
        amounts[key] = owed
        if _charged_and_credited(line):
            credited.append(key)
        else:
            open_lines[key] = line

    # Keyed by the line's key: an unsaved model instance can't be a dict key.
    suggestions = {key: suggest_all(po_file.lines[key], rules=rules) for key in list(open_lines) + credited}

    taken, adopted = set(), set()
    for entry, keys, ambiguous in _adoptions(open_lines, amounts, suggestions):
        owed = [(open_lines[key], amounts[key]) for key in keys]
        transactions = [txn for key in keys for txn in charges.get(key, [])]
        review.groups.append(_adoption_group(entry, owed, ambiguous, transactions, left_cache))
        taken.update(keys)
        adopted.add(entry.pk)

    review.groups.extend(_charged_already(done_lines, charges, adopted))

    dates = {}
    for key, line in open_lines.items():
        if key in taken:
            continue
        order = line.purchase_order
        if order.number not in dates:
            dates[order.number] = encumbrance_date(order)
        review.groups.append(_new_group(key, line, amounts[key], suggestions[key], dates[order.number],
                                        charges.get(key, []), left_cache))

    for key in credited:
        line = po_file.lines[key]
        group = ProposalGroup(CREDITED, _key('l', key[0], key[1]), [line], ticked=False)
        group.rows = [ProposalRow(group.key + '-0', line, amounts[key], suggestions[key])]
        review.groups.append(group)

    # Grouped by order on the page, oldest first, then by line.
    review.groups.sort(key=lambda group: (group.order.document_date or datetime.date.min,
                                          group.order.number, group.po_lines[0].line_number))
    return review


# ---------------------------------------------------------------------------
# Applying it
# ---------------------------------------------------------------------------

def save_purchase_orders(po_file, user=None):
    """
    Record the report as Workday shows it now, and return ``{key: saved line}``.

    A row is saved only when something on it changed, so its history holds one
    version per change rather than one per upload. When and by whom it was last
    seen changes with every upload, and is written without a version.
    """
    now = timezone.now()
    saved_orders = {order.number: order for order in
                    PurchaseOrder.objects.filter(number__in=list(po_file.orders))}
    order_fields = ('supplier', 'requester', 'document_date', 'status', 'total')
    for number, parsed in po_file.orders.items():
        order = saved_orders.get(number)
        if order is None:
            parsed.last_seen_on, parsed.last_seen_by = now, user
            parsed.save()
            saved_orders[number] = parsed
            continue
        changed = [name for name in order_fields if getattr(order, name) != getattr(parsed, name)]
        for name in changed:
            setattr(order, name, getattr(parsed, name))
        if changed:
            order.save()
    PurchaseOrder.objects.filter(number__in=list(po_file.orders)).update(
        last_seen_on=now, last_seen_by=user, source_file=po_file.filename[:255])

    existing = _existing_lines(po_file)
    line_fields = ('item', 'memo', 'workday_spend_category', 'receipt_status', 'payment_status',
                   'invoices', 'worktags') + MONEY_FIELDS
    out = {}
    for key, parsed in po_file.lines.items():
        order = saved_orders[key[0]]
        line = existing.get(key)
        if line is None:
            parsed.purchase_order = order
            parsed.save()
            out[key] = parsed
            continue
        changed = [name for name in line_fields if getattr(line, name) != getattr(parsed, name)]
        for name in changed:
            setattr(line, name, getattr(parsed, name))
        if changed:
            line.save()
        out[key] = line
    return out


class ApplyResult:
    """ What applying a review did, for the message afterwards. """

    def __init__(self):
        self.lines = 0
        self.total = ZERO
        self.orders = set()
        self.replaced = 0
        self.skipped = []
        self.changed = 0
        self.change = ZERO
        self.released = 0
        self.released_total = ZERO

    def summary(self):
        parts = []
        if self.lines:
            text = "Encumbered %s on %s line%s of %s purchase order%s." % (
                dollars(self.total), self.lines, '' if self.lines == 1 else 's',
                len(self.orders), '' if len(self.orders) == 1 else 's')
            if self.replaced:
                text += " %s of your encumbrances %s replaced by %s PO's." % (
                    self.replaced, 'was' if self.replaced == 1 else 'were', 'its' if self.replaced == 1 else 'their')
            parts.append(text)
        if self.changed:
            text = "Changed %s encumbered line%s to Workday's figures" % (
                self.changed, '' if self.changed == 1 else 's')
            if self.change:
                text += ": %s %s encumbered" % (dollars(abs(self.change)),
                                                "more" if self.change > 0 else "less")
            parts.append(text + ".")
        if self.released:
            parts.append("Released the %s still encumbered on %s finished line%s." % (
                dollars(self.released_total), self.released, '' if self.released == 1 else 's'))
        return " ".join(parts) or "Saved the purchase orders. Nothing was encumbered."


def _po_encumbrance(order, user=None):
    """ The encumbrance an upload keeps for ``order``, made the first time. """
    found = (Encumbrance.objects.filter(purchase_order=order, description=order.encumbrance_name)
             .order_by('pk').first())
    if found is None:
        found = Encumbrance.objects.create(description=order.encumbrance_name, purchase_order=order,
                                           created_by=user if user is not None and user.pk else None)
    return found


def _encumbered_since(po_lines):
    """
    Whether any of ``po_lines`` (saved) has an open encumbrance line now. The
    review only proposes a new line for a PO line that had none, so one there
    now was written after the page was drawn: by a second click, or another tab.
    """
    return ParsedTransaction.objects.filter(
        po_line__in=[line.pk for line in po_lines], parent_transaction__isnull=True,
        status=TransactionStatus.PENDING).exists()


@transaction.atomic
def apply_review(review, ticked_groups, user=None):
    """
    Save the report and write the ticked groups' encumbrances.

    Every group's forms must already be valid. A group whose hand-made
    encumbrance line was matched or removed since the page was drawn is skipped
    and named, rather than replaced, and so is one whose PO lines were
    encumbered since: applying the same page twice writes it once. A cut in
    Workday's amount that isn't made here, unticked or skipped, leaves what was
    ordered before it in ``last_obligation``, so the next upload offers it
    again (:func:`_keep_in_step`). The page
    holds the books' lock (:mod:`finance.locks`) from before it works out the
    review, so two applies can't both see a line as not encumbered yet.
    """
    result = ApplyResult()
    with reversion.create_revision():
        reversion.set_user(user)
        reversion.set_comment("Encumbered from the purchase order report %s"
                              % review.po_file.filename)
        saved = save_purchase_orders(review.po_file, user)
        by_identity = {id(line): saved[key] for key, line in review.po_file.lines.items()}

        for group in ticked_groups:
            if group.keeps_in_step:
                if _adjust(group, result):
                    line = group.po_lines[0]
                    review.cuts.pop((line.purchase_order.number, line.line_number), None)
                continue
            if _encumbered_since([by_identity[id(line)] for line in group.po_lines]):
                result.skipped.append(group.lines_label)
                continue
            header = None
            if group.kind == ADOPT:
                entry = ParsedTransaction.objects.filter(pk=group.replaces.pk,
                                                         parent_transaction__isnull=True).first()
                if entry is None:
                    result.skipped.append(group.replaces.description or str(group.replaces))
                    continue
                header = entry.encumbrance
                entry.delete()
                result.replaced += 1
            for row in group.rows:
                po_line = by_identity[id(row.po_line)]
                if header is None:
                    header = _po_encumbrance(po_line.purchase_order, user)
                if header.purchase_order_id is None:
                    header.purchase_order = po_line.purchase_order
                    header.save()
                line = row.form.save(commit=False)
                line.encumbrance = header
                line.po_line = po_line
                line.parent_transaction = None
                line.status = TransactionStatus.PENDING
                line.created_by = user
                line.full_clean()
                line.save()
                result.lines += 1
                result.total += abs(money(line.amount))
                result.orders.add(po_line.purchase_order_id)

        for key, line in saved.items():
            if line.last_obligation != review.cuts.get(key):
                line.last_obligation = review.cuts.get(key)
                line.save()
    return result


def _adjust(group, result):
    """
    Change or release one PO line's open encumbrance lines as the group says.
    If any of them was matched, removed or changed since the page was drawn,
    the whole group is skipped and named: half a change to a split line would
    leave it split the wrong way. Returns whether it was made.
    """
    entries = []
    for adjustment in group.adjustments:
        entry = ParsedTransaction.objects.filter(pk=adjustment.entry.pk, parent_transaction__isnull=True,
                                                 status=TransactionStatus.PENDING).first()
        if entry is None or abs(money(entry.amount)) != adjustment.old:
            result.skipped.append(group.lines_label)
            return False
        entries.append(entry)
    for entry, adjustment in zip(entries, group.adjustments):
        if adjustment.new:
            entry.amount = -adjustment.new
            entry.full_clean()
            entry.save()
            result.changed += 1
            result.change += adjustment.difference
            continue
        header = entry.encumbrance
        entry.delete()
        # As removing an encumbrance's last line by hand does.
        if header is not None and not header.lines.exists():
            header.delete()
        result.released += 1
        result.released_total += adjustment.old
    return True


def workday_status(header):
    """
    What the last upload of the report said about an encumbrance's purchase
    order, for its page: the order, and ``[(PurchaseOrderLine, encumbered)]``
    for the lines this encumbrance is for (every line of the order when none of
    its lines names one), with what is still encumbered on each. ``None`` when
    the encumbrance isn't for a purchase order.
    """
    order = header.purchase_order if header is not None and header.purchase_order_id else None
    if order is None:
        return None
    entries = list(header.lines.filter(po_line__isnull=False)
                   .values_list('po_line_id', 'parent_transaction_id', 'status', 'amount'))
    held = defaultdict(lambda: ZERO)
    for po_line_id, parent_id, status, amount in entries:
        if parent_id is None and status == TransactionStatus.PENDING:
            held[po_line_id] += abs(money(amount))
    lines = order.lines.all()
    if entries:
        lines = lines.filter(pk__in={entry[0] for entry in entries})
    rows = [(line, held[line.pk]) for line in lines]
    return {
        'order': order,
        'rows': rows,
        'held': sum((amount for line, amount in rows), ZERO),
        'ordered': sum((money(line.obligation) for line, amount in rows), ZERO),
        'remaining': sum((money(line.workday_remaining) for line, amount in rows), ZERO),
    }


def obligations_check(po_file):
    """
    One sentence per account comparing what Workday holds open on the report's
    purchase orders with what lnldb has encumbered for them, and naming what is
    encumbered by hand besides. Read after applying, from what was saved.

    Workday's figure is each open line's Obligation Amount Remaining. The two
    agree when the journal export is as recent as the report and every open line
    is encumbered; the sentence says which way they differ when they don't.
    """
    from finance.models import partition_codes
    lines = list(PurchaseOrderLine.objects.filter(purchase_order__number__in=list(po_file.orders))
                 .select_related('purchase_order'))
    held = defaultdict(lambda: ZERO)
    for po_line_id, amount in (ParsedTransaction.objects
                               .filter(parent_transaction__isnull=True,
                                       status=TransactionStatus.PENDING, po_line__in=lines)
                               .values_list('po_line_id', 'amount')):
        held[po_line_id] += abs(money(amount))

    accounts = OrderedDict()
    for line in sorted(lines, key=lambda line: line.partition_code_label):
        figures = accounts.setdefault(line.partition_code_label, {
            'workday': ZERO, 'ours': ZERO, 'unencumbered': ZERO, 'unencumbered_lines': 0})
        figures['ours'] += held[line.pk]
        remaining = money(line.workday_remaining)
        if line.purchase_order.is_finished or remaining <= 0:
            continue
        figures['workday'] += remaining
        if not held[line.pk]:
            figures['unencumbered'] += remaining
            figures['unencumbered_lines'] += 1

    by_side = {code['is_projection']: code['code'] for code in partition_codes()}
    hand = defaultdict(lambda: [ZERO, 0])
    for is_projection, amount in (ParsedTransaction.objects
                                  .filter(parent_transaction__isnull=True,
                                          status=TransactionStatus.PENDING,
                                          encumbrance__isnull=False, po_line__isnull=True)
                                  .values_list('is_projection', 'amount')):
        figures = hand[by_side.get(is_projection, '')]
        figures[0] += abs(money(amount))
        figures[1] += 1

    out = []
    for account, figures in accounts.items():
        if not (figures['workday'] or figures['ours']):
            continue
        prefix = "%s: " % account if account else ''
        text = ("%sWorkday holds %s open on the purchase orders in this report, and lnldb has %s "
                "encumbered for them" % (prefix, dollars(figures['workday']), dollars(figures['ours'])))
        if figures['workday'] == figures['ours']:
            text += ", the same."
        else:
            reasons = []
            if figures['unencumbered']:
                reasons.append("%s is on %s line%s with nothing encumbered, such as lines left unticked"
                               % (dollars(figures['unencumbered']), figures['unencumbered_lines'],
                                  '' if figures['unencumbered_lines'] == 1 else 's'))
            rest = figures['workday'] - figures['unencumbered'] - figures['ours']
            if rest < 0:
                reasons.append("lnldb holds %s more on the lines it encumbers, usually because the "
                               "journal export is older than the report" % dollars(-rest))
            elif rest > 0:
                reasons.append("lnldb holds %s less on the lines it encumbers, usually because the "
                               "report is older than the journal export" % dollars(rest))
            text += ". Of the difference, %s." % "; ".join(reasons)
        others, count = hand.get(account, (ZERO, 0))
        if count:
            text += (" Another %s is encumbered by hand for things not on a purchase order (%s line%s)."
                     % (dollars(others), count, '' if count == 1 else 's'))
        out.append(text)
    return out


def po_line_description(po_line):
    """ What an encumbrance line for ``po_line`` is called: the memo's first part, else the item. """
    return (suggest_description(po_line) or po_line.item or po_line.memo or po_line.reference)[:255]


# ---------------------------------------------------------------------------
# When the charges arrive: the queue
# ---------------------------------------------------------------------------

#: A journal line's Operational Transaction when it is a supplier's bill or
#: credit: ``Supplier Invoice: 26000005-SINV``, ``Supplier Invoice Adjustment: …``.
INVOICE_REFERENCE = re.compile(r'^\s*supplier invoice(?:\s+adjustment)?\s*:\s*(\S+)', re.I)


def invoice_number(txn):
    """ The supplier invoice ``txn`` is a line of, e.g. ``26000005-SINV``, or ``''``. """
    found = INVOICE_REFERENCE.match(txn.operational_transaction or '')
    return found.group(1) if found else ''


class POMatch:
    """
    The PO line one journal line belongs to.

    ``exact`` when the report lists the line's own invoice on that PO line and
    the memos are the same: only then is the encumbrance chosen in
    the queue, counted in *Match & settle all*, and guarded against ordinary
    settling. Otherwise it is a PO line with the same supplier and memo whose
    report is older than the invoice, which is offered first and never chosen.

    ``left_out`` when the line was already imported as its PO line was
    encumbered, for only what was still to come: it is offered and never chosen,
    since drawing on that would leave the later bills short.
    """

    def __init__(self, po_line, exact, invoice, open_lines, left_out=False):
        self.po_line = po_line
        self.exact = exact
        self.invoice = invoice
        #: The PO line's encumbrance lines still waiting for their charge.
        self.open_lines = list(open_lines)
        self.left_out = left_out

    @property
    def encumbered(self):
        """ What is still encumbered for the PO line, as a positive amount. """
        return abs(sum((money(line.amount) for line in self.open_lines), ZERO))

    @property
    def guards(self):
        """ Whether ordinary settling would count this purchase twice. """
        return self.exact and bool(self.open_lines) and not self.left_out

    @property
    def value(self):
        """ The picker's value for drawing on the PO line's encumbrance. """
        return 'po-%s' % self.po_line.pk

    @property
    def line_values(self):
        """ The picker values of the open lines themselves, offered once already as :attr:`value`. """
        return {str(line.pk) for line in self.open_lines}

    def option(self, txn):
        """ The PO line's encumbrance as the first choice in the queue's picker. """
        count = len(self.open_lines)
        return {
            'value': self.value,
            'label': "%s (%s) — %s encumbered%s · %s" % (
                self.po_line.reference, self.po_line.supplier or "no supplier", dollars(self.encumbered),
                " on %s lines" % count if count > 1 else '', _encumbrance_gap(-self.encumbered, txn)),
            'close': _close_enough(self.encumbered, txn) and not self.left_out,
            'selected': self.exact and not self.left_out,
        }

    @property
    def caption(self):
        """ Why the PO line is first in the picker, as the row's caption says it. """
        if self.left_out:
            return ("Invoice %s is on %s, but was already imported when that was encumbered, so what is "
                    "encumbered is for later charges. Settle it below." % (self.invoice, self.po_line.reference))
        if self.exact:
            return ("Invoice %s is on %s, so its encumbrance is chosen."
                    % (self.invoice, self.po_line.reference))
        return ("Same supplier and memo as %s, but the purchase order report doesn't list invoice %s "
                "yet, so it isn't chosen. Upload a newer report, or check it is the same order."
                % (self.po_line.reference, self.invoice or "for this line"))

    @property
    def guard_message(self):
        """ Why ordinary settling is refused while the PO line's encumbrance is open. """
        return ("This is %s, which has %s encumbered. Settling it here counts the purchase twice: "
                "match it to the encumbrance above instead. If this charge really isn't that "
                "encumbrance, tick Settle anyway." % (self.po_line.reference, dollars(self.encumbered)))


def open_po_lines(po_lines):
    """ ``{po_line pk: [open encumbrance line]}``, oldest first. """
    out = defaultdict(list)
    for line in (ParsedTransaction.objects
                 .filter(po_line__in=list(po_lines), parent_transaction__isnull=True,
                         status=TransactionStatus.PENDING, amount__lt=0)
                 .select_related('fund_source', 'fr_line_target', 'encumbrance').order_by('pk')):
        out[line.po_line_id].append(line)
    return out


class POLineIndex:
    """
    PO lines looked up by invoice and by memo, so a page of journal lines is
    matched without a query each. :meth:`for_transaction` loads just what one
    line could match.
    """

    def __init__(self, po_lines=None):
        if po_lines is None:
            po_lines = PurchaseOrderLine.objects.select_related('purchase_order')
        self.po_lines = list(po_lines)
        self.by_reference = defaultdict(list)
        self.by_memo = defaultdict(list)
        for line in self.po_lines:
            for invoice in line.invoices or []:
                reference = identity_text("%s: %s" % (invoice['kind'], invoice['number']))
                self.by_reference[reference].append((line, invoice))
            if identity_text(line.memo):
                self.by_memo[identity_text(line.memo)].append(line)
        self.open_lines = open_po_lines(self.po_lines) if self.po_lines else {}
        self._charges = None

    @classmethod
    def for_transaction(cls, txn):
        """ An index of only the PO lines ``txn`` could belong to: its invoice, or its memo. """
        from django.db.models import Q
        number = invoice_number(txn)
        memo = (txn.journal_line_memo or '').strip()
        if not number or not memo:
            return cls([])
        return cls(PurchaseOrderLine.objects
                   .filter(Q(invoices__icontains=number) | Q(memo__iexact=memo))
                   .select_related('purchase_order'))

    def match(self, txn):
        """ The :class:`POMatch` for ``txn``, or ``None``. """
        number = invoice_number(txn)
        memo = txn.journal_line_memo
        if not number or not identity_text(memo) or not self.po_lines:
            return None
        listed = self.by_reference.get(identity_text(txn.operational_transaction), [])
        same = [(line, invoice) for line, invoice in listed if same_memo(memo, line.memo)]
        lines = _unique(line for line, _ in same)
        if len(lines) > 1:
            # One invoice carrying the same memo on two lines: only the line
            # whose listed amount is exactly this one's can be it.
            amount = abs(money(txn.net_amount))
            lines = _unique(line for line, invoice in same
                            if abs(money(Decimal(str(invoice.get('amount') or 0)))) == amount)
        if len(lines) == 1:
            open_lines = self.open_lines.get(lines[0].pk, [])
            return POMatch(lines[0], True, number, open_lines, self._left_out(txn, lines[0], open_lines))
        if listed:
            # The report lists this invoice, on other lines: it isn't one of these.
            return None
        near = [line for line in self.by_memo.get(identity_text(memo), [])
                if not line.purchase_order.is_finished
                and identity_text(line.supplier) == identity_text(txn.supplier)
                and self.open_lines.get(line.pk)]
        if len(near) == 1:
            return POMatch(near[0], False, number, self.open_lines[near[0].pk])
        return None

    def _left_out(self, txn, po_line, open_lines):
        """
        Whether what is encumbered on ``po_line`` never counted ``txn``.

        A charge already imported when the line is encumbered is left out of the
        amount (:func:`build_review`), settled or not. So one that was, on a
        line whose charges and encumbrance come to no more than its order, isn't
        in what is encumbered. When they come to more, it is: the report hadn't
        listed its invoice yet, or it was matched and undone. A later charge
        still in the queue says nothing about it, so isn't counted.
        """
        if txn.net_amount >= 0 or not open_lines:
            return False
        encumbered_on = min(line.created_on for line in open_lines)
        if txn.imported_on >= encumbered_on:
            return False
        if self._charges is None:
            # Every line of the orders, as ledger_charges needs.
            orders = {line.purchase_order_id for line in self.po_lines}
            self._charges = ledger_charges({
                line.pk: line for line in PurchaseOrderLine.objects.filter(purchase_order__in=orders)})
        spent = charged(charge for charge in self._charges.get(po_line.pk, [])
                        if charge.imported_on < encumbered_on or not charge.unallocated_amount)
        held = sum((abs(money(line.amount)) for line in open_lines), ZERO)
        return spent + held <= ordered_before_cut(po_line)


def _unique(lines):
    out = []
    for line in lines:
        if line not in out:
            out.append(line)
    return out


def over_order_warning(po_line):
    """
    A warning when the ledger has charged ``po_line`` more than it was ordered
    for, or ``''``. A supplier that bills for a wrong shipment and credits it
    later does this between the two.
    """
    excess = charged(_charges_on(po_line)) - money(po_line.obligation)
    if excess <= 0:
        return ''
    return ("%s is now charged %s more than ordered. If the supplier billed twice, a credit "
            "should follow." % (po_line.reference, dollars(excess)))


def suggest_po_refund_target(txn):
    """
    The purchase a supplier's credit gives back, found through its PO line.

    A credit for a wrong shipment rarely mirrors one bill line for line (ten
    lenses billed together can be credited two at a time), so
    :func:`finance.suggestions.suggest_refund_target` can't see it.
    When the report puts the credit exactly on a PO line, the purchases charged
    to that line are the ones it can give back to: those of exactly its amount,
    or with none of those, the ones it fits in full. It is filled in when they
    are all charged the same way, which is what decides where the money goes
    back; the newest of them is chosen.
    """
    credit = money(txn.net_amount)
    if credit <= 0 or not invoice_number(txn):
        return None
    match = POLineIndex.for_transaction(txn).match(txn)
    if match is None or not match.exact:
        return None
    po_line = match.po_line
    bills = [charge.pk for charge in _charges_on(po_line) if money(charge.net_amount) < 0]
    from django.db.models import Q
    candidates = list(_uncredited(
        ParsedTransaction.objects
        .filter(Q(parent_transaction__in=bills) | Q(po_line=po_line),
                amount__lt=0, parent_transaction__isnull=False,
                effective_date__range=_refund_range(txn))
        .exclude(parent_transaction=txn)
        .select_related('parent_transaction')
        .order_by('-effective_date', '-pk')))
    fits = [entry for entry in candidates if -money(entry.amount) - money(entry._credited) >= credit]
    exact = [entry for entry in fits if -money(entry.amount) - money(entry._credited) == credit]
    pool = exact or fits
    routing = {(entry.fund_source_id, entry.fr_line_target_id, entry.lnl_spend_category_id,
                entry.is_projection) for entry in pool}
    if len(routing) != 1:
        return None
    entry = pool[0]
    return Suggestion(entry.pk, HIGH,
                      "Invoice %s is a credit on %s, which this purchase was charged to"
                      % (match.invoice, po_line.reference),
                      entry.picker_label, source=EXPORT)


def _drawn_from_encumbrance(entry):
    """ How much of ``entry`` came out of its encumbrance, not counting a stretch over it. """
    if entry.held_before_match is not None:
        return min(abs(money(entry.held_before_match)), abs(money(entry.amount)))
    return abs(money(entry.amount))


def _same_routing(entry):
    """ The open lines of ``entry``'s encumbrance charged the way it was, for its PO line. """
    return entry.encumbrance.open_lines().filter(
        po_line_id=entry.po_line_id, amount__lt=0,
        fund_source_id=entry.fund_source_id, lnl_spend_category_id=entry.lnl_spend_category_id,
        fr_line_target_id=entry.fr_line_target_id, project_tag_id=entry.project_tag_id,
        linked_event_id=entry.linked_event_id, is_projection=entry.is_projection)


def keep_encumbered_on(line, source):
    """
    Say ``line``, just made from ``source``'s money, was encumbered when that was, not now: ``created_on`` is what
    :meth:`POLineIndex._left_out` goes by if ``line`` is ever open, and Django sets it to now on the first save.
    """
    line.created_on = source.created_on
    line.save(update_fields=['created_on'])


def give_back_to_encumbrance(refund, user=None, still_there=ZERO):
    """
    Put a supplier's credit back on the encumbrance its bill was drawn from.

    A supplier can ship the wrong thing, bill it and credit the bill, again and
    again. Each bill draws on the PO line's encumbrance when it is matched;
    settled as a refund, its credit would hand the money back to the SGA line
    while the encumbrance stayed short, and the line would look richer by a
    bill every round. So, while Workday still holds
    the PO open, the credit goes back on the encumbrance (at most what its
    bill drew, less what earlier credits on the bill put back) and every round
    nets to nothing. A bill that didn't come from the encumbrance gives nothing
    back, and neither does a credit on a closed or canceled order.

    ``still_there`` is how much of the credit's money the encumbrance already
    had back and a later bill has since drawn (:func:`move_refunded_money`).

    :returns: ``(amount, encumbrance)``; ``(ZERO, None)`` when nothing went back.
    """
    original = refund.refund_of
    if original is None or original.encumbrance_id is None or original.po_line_id is None:
        return ZERO, None
    if original.po_line.purchase_order.is_finished:
        return ZERO, None
    earlier = sum((money(other.returned_to_encumbrance) for other in original.refunds.exclude(pk=refund.pk)
                   if other.returned_to_encumbrance), ZERO)
    amount = min(money(refund.amount), _drawn_from_encumbrance(original) - earlier)
    if amount <= 0:
        return ZERO, None

    header = original.encumbrance
    refund.returned_to_encumbrance = amount
    refund.save(update_fields=['returned_to_encumbrance'])
    adding = amount - still_there
    if adding <= 0:
        return ZERO, header
    line = _same_routing(original).order_by('pk').first()
    reopened = line is None
    if not reopened:
        line.amount = money(line.amount) - adding
    else:
        line = ParsedTransaction(
            encumbrance=header, po_line=original.po_line, amount=-adding,
            status=TransactionStatus.PENDING,
            effective_date=encumbrance_date(original.po_line.purchase_order),
            description=po_line_description(original.po_line),
            created_by=user if user is not None and user.pk else None,
            **{name: getattr(original, name) for name in (
                'fund_source', 'lnl_spend_category', 'fr_line_target', 'project_tag',
                'linked_event', 'is_projection', 'audit_explanation')})
        # Charged as its purchase was, so whatever that was saved past, this was too.
        inherit_overrides(line, original)
    line.full_clean()
    line.save()
    if reopened:
        keep_encumbered_on(line, original)
    record_overrides([line], '', user, rules=())
    return adding, header


def take_back_from_encumbrance(refund):
    """
    Undo :func:`give_back_to_encumbrance` for a credit being removed.

    Takes what the credit put back off the PO line's open encumbrance lines,
    newest first. If a later bill has drawn some of it already, only what is
    still there comes off, and :func:`~finance.encumbrances.credit_spent_since`
    says so.

    :returns: ``(amount taken off, encumbrance)``; ``(ZERO, None)`` when there was nothing.
    """
    amount = money(refund.returned_to_encumbrance)
    original = refund.refund_of
    if not amount or original is None or original.encumbrance_id is None:
        return ZERO, None
    header = original.encumbrance
    left = amount
    same = list(_same_routing(original).order_by('-pk'))
    others = list(header.open_lines().filter(po_line_id=original.po_line_id, amount__lt=0)
                  .exclude(pk__in=[line.pk for line in same]).order_by('-pk'))
    for line in same + others:
        if left <= 0:
            break
        take = min(left, abs(money(line.amount)))
        left -= take
        if take == abs(money(line.amount)):
            line.delete()
        else:
            line.amount = money(line.amount) + take
            line.full_clean()
            line.save()
    return amount - left, header


def move_refunded_money(before, entry, user=None):
    """
    After an entry was changed on its page or a split: take back what
    ``before``, the entry as it was, had put on an encumbrance as a refund, and
    give back what ``entry`` does now. Nothing moves unless the purchase it
    refunds or its amount changed.

    :returns: ``{encumbrance: amount}``, above zero for money encumbered again
        and below for money no longer encumbered.
    """
    if (before.refund_of_id, money(before.amount)) == (entry.refund_of_id, money(entry.amount)):
        return {}
    given = money(before.returned_to_encumbrance)
    taken, taken_from = take_back_from_encumbrance(before)
    if given:
        entry.returned_to_encumbrance = None
        entry.save(update_fields=['returned_to_encumbrance'])
    old, new = before.refund_of, entry.refund_of
    same = (old is not None and new is not None
            and (old.encumbrance_id, old.po_line_id) == (new.encumbrance_id, new.po_line_id))
    gave, gave_to = give_back_to_encumbrance(entry, user, still_there=given - taken if same else ZERO)
    moved = defaultdict(lambda: ZERO)
    if taken:
        moved[taken_from] -= taken
    if gave:
        moved[gave_to] += gave
    return {header: amount for header, amount in moved.items() if amount}
