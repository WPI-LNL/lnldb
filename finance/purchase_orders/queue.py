"""
When the charges arrive: matching a journal line to its PO line in the queue,
and what a credit gives back to the encumbrance it drew from.
"""
import re
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q

from finance.checks import inherit_overrides, record_overrides
from finance.models import ZERO, ParsedTransaction, PurchaseOrderLine, TransactionStatus, dollars, identity_text, money
from finance.purchase_orders.applying import po_line_description
from finance.purchase_orders.ledger import _charges_on, charged, encumbrance_date, ledger_charges, same_memo
from finance.purchase_orders.review import ordered_before_cut
from finance.suggestions import EXPORT, HIGH, Suggestion, _close_enough, _encumbrance_gap, _refund_range, _uncredited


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
