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

The package is split by subject, and this file brings every name back
together, so ``from finance.purchase_orders import X`` works for all of them:

* ``reading.py``: reading the report's file.
* ``ledger.py``: what the ledger has already been charged on each PO line.
* ``proposals.py``: the review page's sections, groups and rows.
* ``review.py``: working out what the upload proposes (:func:`build_review`).
* ``applying.py``: saving the report and applying the ticked groups.
* ``queue.py``: matching the charges to their PO lines when they arrive, and
  what a credit gives back to an encumbrance.
"""
from finance.purchase_orders.reading import (
    PO_COLUMNS,
    PO_LINE_KEY,
    INVOICE,
    MONEY_FIELDS,
    PO_NUMBER_LENGTH,
    parse_invoices,
    parse_worktags,
    POFile,
    read_purchase_orders,
)
from finance.purchase_orders.ledger import (
    same_memo,
    ledger_charges,
    charged,
    encumbrance_date,
)
from finance.purchase_orders.proposals import (
    NEW,
    ADOPT,
    CREDITED,
    NEEDS_YOU,
    CHANGED,
    RELEASE,
    KEEP_IN_STEP,
    SECTIONS,
    ProposalRow,
    Adjustment,
    ProposalGroup,
    Review,
    apply_label,
)
from finance.purchase_orders.review import (
    ADOPT_TOLERANCE,
    COMMON_WORDS,
    twin_encumbrance,
    waiting_in_queue,
    _spread,
    ordered_before_cut,
    missing_orders,
    build_review,
)
from finance.purchase_orders.applying import (
    save_purchase_orders,
    ApplyResult,
    apply_review,
    workday_status,
    obligations_check,
    po_line_description,
)
from finance.purchase_orders.queue import (
    INVOICE_REFERENCE,
    invoice_number,
    POMatch,
    open_po_lines,
    POLineIndex,
    over_order_warning,
    suggest_po_refund_target,
    keep_encumbered_on,
    give_back_to_encumbrance,
    take_back_from_encumbrance,
    move_refunded_money,
)

__all__ = [
    'PO_COLUMNS',
    'PO_LINE_KEY',
    'INVOICE',
    'MONEY_FIELDS',
    'PO_NUMBER_LENGTH',
    'parse_invoices',
    'parse_worktags',
    'POFile',
    'read_purchase_orders',
    'same_memo',
    'ledger_charges',
    'charged',
    'encumbrance_date',
    'NEW',
    'ADOPT',
    'CREDITED',
    'NEEDS_YOU',
    'CHANGED',
    'RELEASE',
    'KEEP_IN_STEP',
    'SECTIONS',
    'ProposalRow',
    'Adjustment',
    'ProposalGroup',
    'Review',
    'apply_label',
    'ADOPT_TOLERANCE',
    'COMMON_WORDS',
    'twin_encumbrance',
    'waiting_in_queue',
    '_spread',
    'ordered_before_cut',
    'missing_orders',
    'build_review',
    'save_purchase_orders',
    'ApplyResult',
    'apply_review',
    'workday_status',
    'obligations_check',
    'po_line_description',
    'INVOICE_REFERENCE',
    'invoice_number',
    'POMatch',
    'open_po_lines',
    'POLineIndex',
    'over_order_warning',
    'suggest_po_refund_target',
    'keep_encumbered_on',
    'give_back_to_encumbrance',
    'take_back_from_encumbrance',
    'move_refunded_money',
]
