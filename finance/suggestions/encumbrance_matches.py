"""
Matching an encumbrance to the bank line that finally settles it: the score,
the label and the options the queue shows.
"""
import datetime
from decimal import Decimal

from django.utils.formats import date_format

from finance.models import ZERO, ParsedTransaction, TransactionStatus, dollars, finance_settings, money


#: How far either side of the accounting date an encumbrance may sit and still
#: be offered. Wide on the earlier side, since an encumbrance is made before
#: the charge (gear ordered in June can clear in September) and narrow on
#: the later side, where the only honest case is someone logging the purchase a
#: few days after it already went through.
ENCUMBRANCE_LOOKBACK_DAYS = 365
ENCUMBRANCE_LOOKAHEAD_DAYS = 30


def encumbrance_close_enough():
    """
    Within this fraction of the bank amount, an encumbrance is close enough to
    be worth warning about on the row itself. Everything inside the date window
    is still offered in the picker (a badly estimated match is still a match,
    and only a person can tell) but a $900 encumbrance and a $12 charge should
    not put a warning on each other, or the warning stops being read. A quarter
    to start, set in Finance configuration.
    """
    return Decimal(finance_settings().encumbrance_close_percent) / 100


def encumbrance_stretch():
    """
    How far an encumbrance stretches over a charge bigger than it, as a fraction
    of the charge (see :func:`finance.encumbrances.encumbrance_draw`). Stretching
    is never silent: any charge over what was encumbered is reported as a warning.
    A tenth to start, set in Finance configuration.
    """
    return Decimal(finance_settings().encumbrance_stretch_percent) / 100


def encumbrance_match_score(entry, txn):
    """
    How well one pending encumbrance fits a bank line. Lower sorts first.

    Deliberately **not** symmetric about the line's amount, because the two
    directions mean opposite things. An encumbrance smaller than the charge has
    failed to cover it and something else will have to; an encumbrance larger
    than the charge is the ordinary shape of the whole feature (one
    encumbrance written for a job that Workday delivers as ten invoice lines)
    and penalizing it by the difference would bury a $1,000 encumbrance under
    every $80 stray on an $80 line, which is exactly the case a Treasurer opens
    this picker to find.

    So the signals, in the order a person weighs them:

    1. **What it fails to cover**, ignoring a shortfall small enough that the
       encumbrance will stretch over it; see
       :func:`finance.encumbrances.draw_from_encumbrance`, which does the
       stretching, and :func:`encumbrance_stretch`, which bounds it.
    2. **Whether the payee is named** in what somebody typed.
    3. **How much would be left over**, so the tightest sufficient encumbrance
       is offered ahead of a larger one that would also do.
    4. **How far apart the dates are**, last: an encumbrance is written weeks
       before the charge by definition, so this separates near-ties and nothing
       more.
    """
    target = abs(money(txn.net_amount))
    reserved = abs(money(entry.amount))
    if not target:                                          # pragma: no cover
        return (1.0, 1, 1.0, 0)

    uncovered = max(target - reserved, ZERO)
    # A shortfall this small is the estimate being an estimate, and the draw
    # will cover the line anyway, so it is not held against the match.
    if uncovered <= target * encumbrance_stretch():
        uncovered = ZERO
    surplus = max(reserved - target, ZERO)

    payee = (txn.payee or '').strip().lower()
    haystack = ' '.join(filter(None, (entry.description, entry.audit_explanation))).lower()
    names_payee = bool(payee) and payee in haystack

    days = abs((entry.effective_date - txn.accounting_date).days)
    return (float(uncovered / target), 0 if names_payee else 1,
            float(surplus / target), days)


def open_encumbrances():
    """ Every encumbrance line no Workday line has met yet, with what a picker says about each. """
    return list(ParsedTransaction.objects
                .filter(parent_transaction__isnull=True, status=TransactionStatus.PENDING, amount__lt=0)
                .select_related('lnl_spend_category', 'fund_source', 'encumbrance',
                                'fr_line_target__funding_request'))


def suggest_encumbrance_matches(txn, limit=8, encumbrances=None):
    """
    Pending encumbrances that this bank line might be the arrival of.

    An encumbrance is money set aside before the purchase reaches Workday, so
    the line that eventually settles it has to be recognized by resemblance:
    there is no shared identifier, and there cannot be one; the encumbrance
    was written before Workday had ever heard of the charge.

    Deliberately a shortlist, not an answer. Nothing here is auto-applied and
    nothing is pre-selected: getting this wrong files a purchase against the
    wrong budget line and marks a genuine commitment as spent, and neither is
    visible afterwards. The filters are only what would be *wrong* to offer
    (revenue, already-matched, absurd dates); everything else is ranking.

    ``encumbrances`` is :func:`open_encumbrances`, when the caller has it for
    a page of lines.
    """
    # Revenue never settles an encumbrance: you cannot encumber money coming in.
    if txn.net_amount >= 0:
        return []

    earliest = txn.accounting_date - datetime.timedelta(days=ENCUMBRANCE_LOOKBACK_DAYS)
    latest = txn.accounting_date + datetime.timedelta(days=ENCUMBRANCE_LOOKAHEAD_DAYS)

    candidates = [entry for entry in (open_encumbrances() if encumbrances is None else encumbrances)
                  if earliest <= entry.effective_date <= latest]

    return sorted(candidates, key=lambda entry: encumbrance_match_score(entry, txn))[:limit]


def _close_enough(amount, txn):
    """ Whether ``amount`` is within :func:`encumbrance_close_enough` of the line. """
    target = abs(money(txn.net_amount))
    if not target:                                          # pragma: no cover
        return False
    return abs(abs(money(amount)) - target) / target <= encumbrance_close_enough()


def encumbrance_match_label(entry, txn):
    """
    One encumbrance as it reads in the picker.

    The gap against the bank line is on the label because it is the thing that
    decides whether this is the right row, and working it out in your head from
    two numbers on opposite sides of a dropdown is exactly the sort of small
    arithmetic that gets skipped.
    """
    return "%s — %s encumbered %s · %s" % (
        entry.encumbrance_label, dollars(abs(money(entry.amount))),
        date_format(entry.effective_date, 'M j, Y'), _encumbrance_gap(entry.amount, txn))


def _encumbrance_gap(amount, txn):
    """ ``exact match``, ``$12.50 over`` or ``$12.50 under``: the bank line against ``amount``. """
    difference = abs(money(txn.net_amount)) - abs(money(amount))
    if not difference:
        return "exact match"
    return "%s %s" % (dollars(abs(difference)), "over" if difference > 0 else "under")


def encumbrance_match_options(txn, encumbrances=None):
    """
    The queue's "Already encumbered?" picker for one bank line, in order.

    ``[{'value', 'label', 'close'}]``. An encumbrance with one open line is one
    option. One with several is offered whole, with its lines
    indented under it: an order charged partly to Legacy and partly to a
    funding request usually arrives as a single Workday line, and choosing the
    whole encumbrance divides that line the way the lines do. Each line can
    still be chosen on its own, for the order that arrives a piece at a time.

    Value ``all-<pk>`` is the whole encumbrance, a bare number one line; see
    :func:`finance.views.ingest.match_encumbrance`. ``close`` says whether the
    option is near enough in size to flag the row. ``encumbrances`` is as in
    :func:`suggest_encumbrance_matches`.
    """
    from types import SimpleNamespace

    encumbrances = open_encumbrances() if encumbrances is None else encumbrances
    # All of them, best first: one cut off could not be chosen on its row.
    candidates = suggest_encumbrance_matches(txn, limit=None, encumbrances=encumbrances)
    siblings = {}
    for line in sorted(encumbrances, key=lambda line: line.pk):
        if line.encumbrance_id:
            siblings.setdefault(line.encumbrance_id, []).append(line)

    groups = []
    for entry in candidates:
        lines = siblings.get(entry.encumbrance_id) if entry.encumbrance_id else None
        if not lines or len(lines) == 1:
            groups.append((encumbrance_match_score(entry, txn), [entry]))
            continue
        if any(entry in group for _, group in groups):
            continue
        header = entry.encumbrance
        whole = SimpleNamespace(amount=sum(money(line.amount) for line in lines),
                                description=header.description, audit_explanation='',
                                effective_date=lines[0].effective_date)
        # Ranked by the better of the whole and its best line, so a two-line
        # order that adds up to the charge is not buried under its own halves.
        score = min(encumbrance_match_score(whole, txn), encumbrance_match_score(entry, txn))
        groups.append((score, lines))
    groups.sort(key=lambda group: group[0])

    options = []
    for _, lines in groups:
        if len(lines) == 1:
            entry = lines[0]
            options.append({'value': str(entry.pk), 'label': encumbrance_match_label(entry, txn),
                            'close': _close_enough(entry.amount, txn)})
            continue
        header = lines[0].encumbrance
        total = sum(money(line.amount) for line in lines)
        options.append({
            'value': 'all-%s' % header.pk,
            'label': "%s — all %s lines, %s encumbered %s · %s" % (
                header.description, len(lines), dollars(abs(total)),
                date_format(lines[0].effective_date, 'M j, Y'), _encumbrance_gap(total, txn)),
            'close': _close_enough(total, txn)})
        for line in lines:
            own = (line.description or '').strip()
            if own.lower() == header.description.lower():
                own = ''
            options.append({
                'value': str(line.pk),
                # Indented with em spaces, which a <select> does not collapse.
                'label': " ↳ %s — %s from %s · %s" % (
                    own or "One line", dollars(abs(money(line.amount))), line.fund_source or "no fund",
                    _encumbrance_gap(line.amount, txn)),
                'close': _close_enough(line.amount, txn)})
    return options
