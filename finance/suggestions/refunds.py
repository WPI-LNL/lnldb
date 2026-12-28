"""
The earlier line a credit gives money back to.

Workday does not mark a refund. It emits the reversal as it emitted the charge
(same memo, spend category and payee) with the sign turned round, so the
original line can be found exactly.
"""
from django.db.models import F, Q, Value
from django.utils.formats import date_format

from finance.models import ParsedTransaction, fiscal_year_for, money, refund_window, summed_money
from finance.suggestions.basics import EXPORT, HIGH, Suggestion
from finance.suggestions.memo import _collapse


def _payee_of(txn):
    """ Who a bank line actually names, or ``''`` where it names nobody. """
    return (txn.supplier or txn.employee or '').strip().lower()


def _payees_agree(one, other):
    """
    Whether two bank lines name the same counterparty.

    An Internal Service Delivery names neither side (both are WPI) so a
    line with no payee at all does not disagree with anything. Its memo
    carries the identity instead, and has already matched exactly.
    """
    left, right = _payee_of(one), _payee_of(other)
    if not left or not right:
        return True
    return left == right


def _same_text(one, other):
    """ Two export fields, compared the way a person reads them. """
    return _collapse(one).lower() == _collapse(other).lower()


def _uncredited(queryset):
    """ Purchases not yet given back in full; one that has been can take no more refunds. """
    return queryset.annotate(_credited=summed_money('refunds__amount')
                             ).exclude(_credited__gte=F('amount') * Value(-1))


def suggest_refund_target(txn, candidates=None):
    """
    The purchase a credit gives back, when the export quotes it.

    A reversal in Workday is the original line with the sign turned round: the
    same Journal Line Memo, Workday spend category, supplier and amount. Four
    fields agreeing exactly is one purchase described twice, so this fills the
    box in, and the row says what it matched on. It fills nothing in:

    * on a partial agreement: a credit for part of an order, a restocking fee,
      a vendor who bills the same wording every month at a different price.
      Only a person can tell which purchase those belong to, and a refund
      filed against the wrong one gives the money back to a funding request
      line nobody spent it from;
    * when *two* earlier purchases reverse this line equally well, as when LNL
      buys the same thing twice. If the two were charged to different awards,
      picking one could give the wrong one its money back.

    The picker (:func:`suggest_refund_targets`) still offers both.
    """
    reversals = _exact_reversals(txn, limit=2, candidates=candidates)
    if len(reversals) != 1:
        return None
    entry = reversals[0]
    return Suggestion(
        entry.pk, HIGH,
        'Same memo, spend category, payee and amount as this purchase on %s, with the '
        'sign turned round' % date_format(entry.effective_date, 'M j'),
        entry.picker_label, source=EXPORT)


def _refund_range(txn):
    """
    The purchases a credit can be offered as refunding: up to its own date, and
    no older than the refund picker goes back (:func:`finance.models.refund_window`).
    """
    return refund_window(fiscal_year_for(txn.accounting_date))[0], txn.accounting_date


def _exact_reversals(txn, limit=8, candidates=None):
    """
    Entries this credit reverses line for line. Newest first.

    Memo equality is done in SQL because it is the field that narrows hardest;
    the spend category lives inside a JSON blob and the payee has two possible
    columns, so both are compared in Python over the handful of rows that
    survive.
    """
    # As it is stored, runs of spaces and all: both came through the importer.
    memo = (txn.memo or '').strip()
    if txn.net_amount <= 0 or not memo:
        return []

    entries = candidates.reversals_of(txn, memo) if candidates is not None else None
    if entries is None:
        entries = _uncredited(
            ParsedTransaction.objects
            .filter(parent_transaction__isnull=False,
                    parent_transaction__memo__iexact=memo,
                    amount=-money(txn.net_amount),
                    effective_date__range=_refund_range(txn))
            .exclude(parent_transaction=txn)
            .select_related('parent_transaction')
            .order_by('-effective_date', '-pk'))

    found = []
    for entry in entries[:50]:
        original = entry.parent_transaction
        if not _payees_agree(original, txn):
            continue
        if not _same_text(original.worktag('spend_category'), txn.worktag('spend_category')):
            continue
        found.append(entry)
        if len(found) >= limit:
            break
    return found


def suggest_refund_targets(txn, limit=8):
    """
    Everything this credit might be giving back, best first, for the picker.

    Two pools, in order: the lines that reverse this one exactly (see
    :func:`_exact_reversals`), then earlier purchases from the same payee. The
    second is offered and never applied: a partial credit or a restocking fee
    carries nothing that says which purchase it belongs to.
    """
    if txn.net_amount <= 0:
        return []

    found = _exact_reversals(txn, limit=limit)
    seen = {entry.pk for entry in found}
    if len(found) >= limit or not txn.payee:
        return found

    same_payee = _uncredited(
        ParsedTransaction.objects
        .filter(Q(parent_transaction__supplier__iexact=txn.payee) |
                Q(parent_transaction__employee__iexact=txn.payee),
                amount__lt=0,
                effective_date__range=_refund_range(txn))
        .select_related('parent_transaction')
        .order_by('-effective_date', '-pk'))

    for entry in same_payee[:limit * 2]:
        if entry.pk in seen:
            continue
        found.append(entry)
        if len(found) >= limit:
            break
    return found
