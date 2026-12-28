"""
What the ledger has already been charged on each PO line, and the day an
order's encumbrance is dated.
"""
import datetime
from collections import Counter, defaultdict
from decimal import Decimal

from django.utils import timezone

from finance.models import (ZERO, FiscalYearClose, WorkdayTransaction, fiscal_year_bounds, fiscal_year_for,
                            identity_text, money)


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
