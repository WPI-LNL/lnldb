"""
Saving the report as Workday shows it, applying the groups the Treasurer
ticked, and checking the report against itself.
"""
from collections import OrderedDict, defaultdict

import reversion
from django.db import transaction
from django.utils import timezone

from finance.models import (ZERO, Encumbrance, ParsedTransaction, PurchaseOrder, PurchaseOrderLine, TransactionStatus,
                            dollars, money)
from finance.purchase_orders.proposals import ADOPT
from finance.purchase_orders.reading import MONEY_FIELDS
from finance.purchase_orders.review import _existing_lines
from finance.suggestions import suggest_description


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
