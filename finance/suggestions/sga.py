"""
SGA's own payments for a funding request, which come in as journal entries.

SGA moves money with a journal entry: no supplier, no employee, and a memo
quoting the request; "F.26.86 Film Posters and Popcorn" coming in as a
reimbursement, "SGA FR F.25.33 was paid twice" going out when SGA
takes back a payment it made twice. That shape is what separates SGA paying
for a request from LNL spending on one: a supplier's credit quotes the request
too ("Lamp tape, Consumables, (A.27.16)"), and it is a refund.
"""
from finance.models import SGA_REFERENCE, FundingRequest, normalize_sga_reference
from finance.suggestions.basics import GUESS, HIGH, MEDIUM, MEMO, Suggestion, document_type_of
from finance.suggestions.funding import NEAR_MISS_REASON, near_miss_funding_request
from finance.suggestions.memo import memo_fields, requests_numbered


#: What :attr:`WorkdayTransaction.document_type` reads for a journal entry.
JOURNAL_ENTRY_DOCUMENT_TYPE = 'journal entry'


def _is_sga_journal_entry(txn):
    """ A journal entry naming nobody: how SGA moves money in and out of the account. """
    return (document_type_of(txn) == JOURNAL_ENTRY_DOCUMENT_TYPE
            and not (txn.supplier or txn.employee))


def is_sga_transfer(txn, fields=None):
    """
    Whether a bank line is SGA moving money for a funding request.

    A journal entry naming nobody, whose memo quotes a request number. Every
    such line in LNL's exports has been SGA's: reimbursements in, and the
    occasional payment taken back out.
    """
    fields = memo_fields(txn) if fields is None else fields
    return bool(fields.reference) and _is_sga_journal_entry(txn)


def find_funding_request(reference):
    """
    The request numbered ``reference``, open or closed, or ``None``.

    Closed requests count here, unlike when matching spending: SGA's payment
    for a request routinely arrives after it was closed for spending. ``None``
    too when several share the number (:func:`requests_numbered`).
    """
    found = requests_numbered(reference, include_closed=True,
                              queryset=FundingRequest.objects.with_totals())
    return found[0] if len(found) == 1 else None


def suggest_sga_payment(txn, fields=None):
    """
    The request an SGA payment is for, read off its memo.

    Returns ``(suggestion, request, near_miss)``. The suggestion fills the box
    when lnldb holds the request the memo quotes; when it holds the same number
    under another body's letter, that one is offered as a chip and named as
    ``near_miss``, because a typo on one side is likelier than a coincidence;
    see :func:`near_miss_funding_request`.
    """
    fields = memo_fields(txn) if fields is None else fields
    if not fields.reference:
        return None, None, None
    request = find_funding_request(fields.reference)
    if request is not None:
        reason = ('Memo quotes %s' % request.reference if txn.net_amount > 0
                  else 'Memo says SGA took back money for %s' % request.reference)
        return (Suggestion(request.pk, HIGH, reason, request.picker_label, source=MEMO),
                request, None)
    near = near_miss_funding_request(fields.reference, include_closed=True)
    if near is None:
        return None, None, None
    return (Suggestion(
        near.pk, MEDIUM,
        NEAR_MISS_REASON % (fields.reference, near.reference, near.name),
        near.picker_label, source=GUESS), None, near)


def unknown_request(fields):
    """
    What to pre-fill a new funding request with, for a number lnldb lacks.

    The memo has the number and usually the request's name after it, and the
    number has the fiscal year in it, so most of the form can be filled from
    the line that mentioned it.
    """
    match = SGA_REFERENCE.match(normalize_sga_reference(fields.reference))
    if match is None:
        return None
    return {'reference': normalize_sga_reference(fields.reference),
            'name': fields.description,
            'fiscal_year': 2000 + int(match.group(2))}
