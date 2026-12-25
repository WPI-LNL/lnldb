"""
Encumbrances and the bank lines that turn out to be them.

An encumbrance is money set aside for a purchase Workday hasn't shown yet:
an :class:`~finance.models.Encumbrance` with one or more open lines, each a
:class:`~finance.models.ParsedTransaction` with no bank line. This module
holds the money rules for what happens when the charge arrives:

* **Drawing.** :func:`draw_from_encumbrance` charges a bank line to one open
  line, :func:`draw_whole_encumbrance` to every line of an encumbrance, and
  :func:`draw_po_line` to a purchase order line's, divided as they are.
  :func:`encumbrance_draw` decides how much, and how far an estimate stretches.
* **Putting back.** :func:`withdraw_entry` takes an entry off its bank line,
  the same way for *Undo*, *Remove entry*, a row removed from a split and a
  Workday line removed. Money that came from an encumbrance goes back on it
  (:func:`put_back_on_encumbrance`); it is never deleted with the entry.
* **Saying so.** A charge over what was encumbered always warns, however
  small the difference (:func:`over_encumbered`).

Nothing here opens a transaction or a revision, checks a permission or knows
about a request: the caller does, so one action is one revision. What a
supplier's *credit* does to an encumbrance belongs to its purchase order, and
is in :mod:`finance.purchase_orders`.
"""
from reversion.errors import RevertError
from reversion.models import Version

from finance.checks import inherit_overrides, record_overrides
from finance.models import ZERO, ParsedTransaction, TransactionStatus, dollars, money
from finance.purchase_orders import (POLineIndex, encumbrance_date, keep_encumbered_on, open_po_lines,
                                     over_order_warning, take_back_from_encumbrance)
from finance.suggestions import ENCUMBRANCE_CLOSE_ENOUGH, suggest_description


def guarding_match(txn):
    """ The exact PO match that makes ordinary settling of ``txn`` a double count, or ``None``. """
    if txn.net_amount >= 0:
        return None
    match = POLineIndex.for_transaction(txn).match(txn)
    return match if match is not None and match.guards else None


# ---------------------------------------------------------------------------
# Drawing from an encumbrance
# ---------------------------------------------------------------------------

def encumbrance_draw(reserved, remaining, stretch=True):
    """
    How much of one encumbrance line this bank line takes, and whether that ends it.

    Three shapes, and the arithmetic has to tell them apart because charging the
    wrong one of them to a budget line is invisible afterwards. Everything here
    is negative (money going out) so the comparisons are on magnitude.

    * **The encumbrance is larger than the line.** One encumbrance covering ten
      invoice lines is the ordinary case: somebody encumbers what the whole job
      will cost and Workday delivers it a line at a time. The line takes what it
      needs and the encumbrance stays open for the rest.
    * **The line is larger, but not by much.** An estimate is a round number and
      an invoice is not, so $200.00 encumbered against $203.55 charged is the
      estimate being an estimate. The encumbrance covers the line and closes.
    * **The line is larger by a lot.** A $200 encumbrance is not evidence about
      a $2,000 charge. It covers the $200 it was written for and the rest of the
      line stays in the queue to be routed on its own: silently swallowing the
      difference would charge the budget line $1,800 nobody encumbered, which is
      the exact failure this whole feature exists to prevent.

    With ``stretch`` off, the second shape is treated as the third: the
    encumbrance covers what it says and no more. See
    :func:`draw_whole_encumbrance`, where only the last line may stretch.
    Either way the callers warn about the second and third shapes; see
    :func:`over_encumbered`.

    :returns: ``(draw, exhausted)``; what this line takes, and whether the
        encumbrance has nothing left afterwards.
    """
    reserved, remaining = money(reserved), money(remaining)
    if abs(reserved) > abs(remaining):
        return remaining, False
    if not stretch:
        return reserved, True
    # Within the tolerance the difference is estimate noise, so the encumbrance
    # stretches to cover the line; beyond it, it covers only what it says.
    slack = abs(money(remaining)) * ENCUMBRANCE_CLOSE_ENOUGH
    covers_the_line = abs(remaining - reserved) <= slack
    return (remaining if covers_the_line else reserved), True


def _matched_description(txn):
    """
    What an encumbrance line reads as once it is an entry on ``txn``.

    The Workday memo, the same way the queue's own form fills it in. The
    encumbrance's name was how the Treasurer found it before the
    charge existed; once it has cleared, the memo says what the money actually
    bought, and the link back to the encumbrance is kept on the entry anyway.
    """
    return suggest_description(txn) or txn.description


def _slice_from_encumbrance(entry, txn, amount, user):
    """
    One bank line's share of an encumbrance line, as its own ledger entry.

    Written when the encumbrance is bigger than the line and so survives it.
    The routing is copied, since somebody already decided what this money
    was for, but the receipt is not: it is evidence of
    a purchase that has cleared, and what is left encumbered has not. Nor is the
    description: the entry reads as the Workday line does.

    ``created_by`` is the person settling, while the encumbrance keeps whoever
    wrote it. The two are different facts and the ledger has room for both.
    """
    return ParsedTransaction(
        parent_transaction=txn,
        amount=amount,
        status=TransactionStatus.PENDING,
        effective_date=txn.accounting_date,
        description=_matched_description(txn),
        audit_explanation=entry.audit_explanation,
        is_projection=entry.is_projection,
        fund_source=entry.fund_source,
        lnl_spend_category=entry.lnl_spend_category,
        fr_line_target=entry.fr_line_target,
        project_tag=entry.project_tag,
        linked_event=entry.linked_event,
        encumbrance_id=entry.encumbrance_id,
        # So a credit on the same PO line can find what this drew, and give it back.
        po_line_id=entry.po_line_id,
        created_by=user,
    )


def draw_from_encumbrance(entry, txn, user, stretch=True, limit=None):
    """
    Charge as much of ``entry`` as ``txn`` accounts for against ``txn``.

    The encumbrance line is what persists. It keeps its primary key, its
    author and its whole revision history across every line it pays for, and
    shrinks as each one lands; only the line that finishes it off takes the row
    itself. That is what lets ten Workday lines map to one encumbrance without
    its identity churning underneath the Treasurer: it stays the
    same row in the picker, reading down toward zero.

    Raises ``ValidationError`` if the result would not be a legal entry, having
    written nothing: the caller runs inside an atomic revision.

    ``limit`` is what this line takes of a charge divided between several
    lines (:func:`draw_po_line`), a stretch over it included; otherwise it may
    take all it has left.

    :returns: ``(drawn, exhausted)``; how much this line took, and whether the
        encumbrance is now closed.
    """
    if limit is None:
        draw, exhausted = encumbrance_draw(entry.amount, txn.unallocated_amount, stretch=stretch)
    else:
        # Whoever divided the charge decided how far it stretches. Judged again a share at a time, a cent of
        # rounding could leave one line's share in the queue.
        draw, exhausted = money(limit), abs(money(entry.amount)) <= abs(money(limit))

    if not exhausted:
        # The encumbrance outlives this line, so the line gets a copy and the
        # encumbrance is written down by what it just paid for.
        slice_ = _slice_from_encumbrance(entry, txn, draw, user)
        # Whatever the encumbrance line was saved past, the money drawn from
        # it was too.
        inherit_overrides(slice_, entry)
        slice_.full_clean()
        slice_.save()
        keep_encumbered_on(slice_, entry)
        record_overrides([slice_], '', user, rules=())
        entry.amount = money(entry.amount) - money(draw)
        entry.full_clean()
        entry.save()
        return draw, False

    # Nothing left over, so the encumbrance becomes this line's entry rather
    # than spawning one and deleting itself: the row keeps its history.
    entry.held_before_match = entry.amount
    entry.parent_transaction = txn
    entry.amount = draw
    entry.effective_date = txn.accounting_date
    entry.description = _matched_description(txn)
    entry.full_clean()
    entry.save()
    # On its bank line the entry can count on the other side from its account, for the reason
    # written on the encumbrance. That is recorded here, as it is for a slice above.
    record_overrides([entry], '', user, rules=())
    return draw, True


def draw_whole_encumbrance(lines, txn, user):
    """
    Charge every open line of one encumbrance to one bank line, in order.

    The ordinary case is an order charged to two funds that Workday delivers
    as one line: each encumbrance line becomes an entry for its own amount, on
    its own fund, and the bank line is divided the way the encumbrance was.

    Only the last line may stretch over an estimate's small difference. If
    every line could, a $480 line would stretch over a $500 charge on its own
    and leave the $20 line beside it encumbered for money already spent.

    :returns: ``[(line, drawn, exhausted)]`` for each line the bank line reached.
    """
    results = []
    for index, line in enumerate(lines):
        if not txn.unallocated_amount:
            break
        drawn, exhausted = draw_from_encumbrance(line, txn, user,
                                                 stretch=index == len(lines) - 1)
        results.append((line, drawn, exhausted))
    return results


def keep_po_line(before, added):
    """
    Put the PO line on lines ``added`` to an encumbrance to divide one of its
    lines, so charges and later reports count the parts together. ``before`` is
    the encumbrance's open lines as they were.

    A line added for something else has no PO line of its own: only money taken
    off one, and off that one alone, says which it is.
    """
    held, now = {}, {}
    for line in before:
        if line.po_line_id:
            held[line.po_line_id] = held.get(line.po_line_id, ZERO) + abs(money(line.amount))
    for line in ParsedTransaction.objects.filter(pk__in=[line.pk for line in before]):
        now[line.po_line_id] = now.get(line.po_line_id, ZERO) + abs(money(line.amount))
    moved = sum((abs(money(line.amount)) for line in added), ZERO)
    fits = [pk for pk, amount in held.items() if amount - now.get(pk, ZERO) >= moved]
    if not added or len(fits) != 1:
        return
    source = next(line for line in before if line.po_line_id == fits[0])
    for line in added:
        line.po_line = source.po_line
        line.save(update_fields=['po_line'])
        keep_encumbered_on(line, source)


def draw_po_line(lines, txn, user):
    """
    Charge one PO line's open encumbrance lines to the bill for that PO line.

    When the Treasurer split a PO line between funds (two thirds SGA, the
    rest Legacy) every bill for it is divided the same way, not "first line
    first": each line takes its share of the charge, and the last takes the
    rounding cent. A charge a little larger than what is encumbered (up to
    :data:`~finance.suggestions.ENCUMBRANCE_CLOSE_ENOUGH`) is divided whole, so
    each line stretches by the same fraction; a much larger one takes each line
    in full and leaves the rest in the queue, as a single match does.

    :returns: ``[(line, drawn, exhausted)]``, as :func:`draw_whole_encumbrance`.
    """
    total = sum((money(line.amount) for line in lines), ZERO)
    target = money(txn.unallocated_amount)
    if not total or not target:
        return []
    over = abs(target) - abs(total)
    divide = target if over <= abs(target) * ENCUMBRANCE_CLOSE_ENOUGH else total
    results, shared = [], ZERO
    for index, line in enumerate(lines):
        if index == len(lines) - 1:
            share = divide - shared
        else:
            share = money(divide * money(line.amount) / total)
            shared += share
        if not share:
            continue
        drawn, exhausted = draw_from_encumbrance(line, txn, user, limit=share)
        results.append((line, drawn, exhausted))
    return results


# ---------------------------------------------------------------------------
# Putting money back on one
# ---------------------------------------------------------------------------

def _before_the_match(entry):
    """
    What ``entry`` held as an open encumbrance line, from its history, or ``None``.

    The newest version of it with no bank line. ``None`` for a slice drawn off a
    larger line, which was written already on its bank line, and for a row with
    no history from before its match.

    Good for the description, which a draw leaves alone, but not for the
    amount. Every draw in a bulk action is one revision, however it is
    written, because ``RevisionMiddleware`` wraps the whole request, and a
    revision keeps one version of a row. So the line seems to go straight from
    what it first held to its match. See ``ParsedTransaction.held_before_match``.
    """
    for version in Version.objects.get_for_object(entry):
        try:
            fields = version.field_dict
        except RevertError:                                 # pragma: no cover
            continue
        if fields.get('parent_transaction_id') is None:
            return fields
    return None


def put_back_on_encumbrance(entry):
    """
    Return one entry that came from an encumbrance to it, as before the match.

    Two shapes, the two :func:`draw_from_encumbrance` writes:

    * **The encumbrance line itself**, which the match that finished it moved
      onto the bank line. It goes back to what it held just before that match,
      so an encumbrance the charge stretched over comes back at what was
      encumbered, not at what was charged, and to the description its history
      says it had.
    * **A slice drawn off a larger line.** Its money goes back onto that line
      if it is still open (the one on the same encumbrance with the same
      routing) and otherwise the slice becomes an open line again itself.
      A slice with a receipt on it stays a row of its own, so the receipt is
      kept.

    Either way the line is dated as every open line is: a purchase order's on
    the day the PO was raised (:func:`encumbrance_date`), any other on the day
    the encumbrance was logged.

    :returns: how much is encumbered again.
    """
    header = entry.encumbrance
    before = _before_the_match(entry)
    # held_before_match is only on the encumbrance line itself, whatever its history says.
    if before is None and entry.held_before_match is None and not entry.receipt_file:
        line = header.open_lines().filter(
            po_line_id=entry.po_line_id,
            fund_source_id=entry.fund_source_id,
            lnl_spend_category_id=entry.lnl_spend_category_id,
            fr_line_target_id=entry.fr_line_target_id,
            project_tag_id=entry.project_tag_id,
            linked_event_id=entry.linked_event_id,
            is_projection=entry.is_projection).first()
        if line is not None:
            line.amount = money(line.amount) + money(entry.amount)
            line.full_clean()
            line.save()
            entry.delete()
            return money(entry.amount)

    entry.parent_transaction = None
    entry.status = TransactionStatus.PENDING
    # A purchase order's lines are dated the day the order was raised.
    entry.effective_date = (encumbrance_date(entry.po_line.purchase_order) if entry.po_line_id
                            else header.logged_on)
    if entry.held_before_match is not None:
        entry.amount = entry.held_before_match
    elif before is not None:
        # A row matched before held_before_match existed has only its history.
        entry.amount = before['amount']
    entry.description = header.description if before is None else before['description']
    entry.held_before_match = None
    entry.full_clean()
    entry.save()
    return money(entry.amount)


def withdraw_entry(entry):
    """
    Take ``entry`` off its bank line.

    An entry that came from an encumbrance goes back on it
    (:func:`put_back_on_encumbrance`): deleting it would take the encumbrance
    with it, and the money somebody set aside weeks ago didn't come from the
    bank line. Any other entry is deleted, after a supplier's credit that had
    put money back on its bill's encumbrance has taken it off again.

    :returns: ``(put back, taken off, encumbrance)``: what is encumbered again,
        what no longer is, and on which encumbrance. Both are zero, and the
        encumbrance ``None``, when none was involved.
    """
    if entry.encumbrance_id is not None:
        header = entry.encumbrance
        return put_back_on_encumbrance(entry), ZERO, header
    taken, header = take_back_from_encumbrance(entry)
    entry.delete()
    return ZERO, taken, header


def credit_spent_since(entry, taken):
    """
    What to say when ``entry``, a credit just undone, had put more on its
    encumbrance than the ``taken`` that was still there to come off, or ``''``.
    A later bill drew the rest, and undoing that bill puts it back.
    """
    gone = money(entry.returned_to_encumbrance) - taken
    if gone <= 0 or entry.refund_of is None or entry.refund_of.encumbrance is None:
        return ''
    return ("%s that the credit had put on “%s” has been used or released since. If you undo the bill that used it, "
            "that much too much is encumbered, so take it off by hand."
            % (dollars(gone), entry.refund_of.encumbrance.description))


# ---------------------------------------------------------------------------
# What a draw did, in words
# ---------------------------------------------------------------------------

def total_drawn(results):
    """ What a draw took from every line it reached, as a positive amount. """
    return abs(sum((money(drawn) for _, drawn, _ in results), ZERO))


def charged_to(entry):
    """ Where an encumbrance line charges its money, as a message names it. """
    return str(entry.fr_line_target or entry.fund_source or "the encumbrance's fund")


def over_encumbered(needed, encumbered, left, entry):
    """
    The warning for a line that needed more than was encumbered for it, or ``''``.

    Said for any amount over, however small: a charge the encumbrance stretched
    over is still money nobody encumbered, and it should be seen every time.
    ``left`` is what the line still has to settle afterwards: the part the
    encumbrance did not stretch over. ``entry`` is the line that took the
    stretch, for where the extra was charged.
    """
    over = abs(money(needed)) - abs(money(encumbered))
    if over <= 0:
        return ''
    left = abs(money(left))
    stretched = over - left
    note = " The charge was %s more than was encumbered" % dollars(over)
    if stretched > 0 and left:
        return note + (": %s of it is charged to %s with the encumbrance, and %s of this line "
                       "is left to settle." % (dollars(stretched), charged_to(entry), dollars(left)))
    if stretched > 0:
        return note + ", and the extra is charged to %s with the encumbrance." % charged_to(entry)
    return note + ": %s of this line is left to settle." % dollars(left)


def draw_message(txn, entry, reserved, drawn, exhausted, settled):
    """
    What one drawdown did, in a sentence, and whether it is a warning.

    Says all three of what the line took, what the encumbrance has left, and
    what the line still needs, because any of them can be non-obvious after a
    draw: an encumbrance spanning ten lines is neither used up nor
    untouched, and the Treasurer has no other way to see where it stands
    without going and looking.

    :returns: ``(message, warn)``; ``warn`` when the line needed more than
        was encumbered; see :func:`over_encumbered`.
    """
    took = abs(money(drawn))
    estimate = abs(money(reserved))
    left = abs(money(txn.unallocated_amount))
    verb = "settled against" if settled else "matched to"

    if exhausted:
        message = "%s %s an encumbrance of %s." % (txn.reference, verb, dollars(estimate))
    else:
        message = ("%s %s %s of a %s encumbrance, and %s stays encumbered."
                   % (txn.reference, verb, dollars(took), dollars(estimate),
                      dollars(estimate - took)))

    # The line is left with something to settle only when it needed more than
    # the encumbrance held, so the warning says that too.
    warning = over_encumbered(took + left, estimate, left, entry)
    return message + warning, bool(warning)


def po_draw_message(txn, po_line, encumbered, results, settled):
    """
    What drawing a bill from its PO line's encumbrance did, and whether it is a
    warning: as for any match, plus a warning when the PO line is now charged
    past its order.
    """
    took = total_drawn(results)
    message = "%s %s %s: %s from its encumbrance." % (
        txn.reference, "settled against" if settled else "matched to", po_line.reference,
        dollars(took))
    still = abs(sum((money(line.amount) for line in open_po_lines([po_line]).get(po_line.pk, [])), ZERO))
    if still:
        message += " %s stays encumbered." % dollars(still)
    left = abs(money(txn.unallocated_amount))
    warning = over_encumbered(took + left, encumbered, left, results[-1][0]) if results else ''
    over = over_order_warning(po_line)
    if over:
        warning = (warning + " " + over) if warning else " " + over
    return message + warning, bool(warning)


def whole_draw_message(txn, header, encumbered, results, settled):
    """
    What matching a whole encumbrance did, in a sentence or two, and whether
    it is a warning. ``encumbered`` is what its lines held before the match.
    """
    took = total_drawn(results)
    message = "%s %s “%s”: %s across %s line%s." % (
        txn.reference, "settled against" if settled else "matched to", header.description,
        dollars(took),
        len(results), '' if len(results) == 1 else 's')
    still = header.open_lines().count()
    if still:
        message += " %s line%s of it %s encumbered." % (
            still, '' if still == 1 else 's', 'stays' if still == 1 else 'stay')
    left = abs(money(txn.unallocated_amount))
    # Only the last line stretches, so the extra is charged the way it is.
    warning = over_encumbered(took + left, encumbered, left, results[-1][0])
    return message + warning, bool(warning)
