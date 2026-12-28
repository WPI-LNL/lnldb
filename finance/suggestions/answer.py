"""
Every suggestion for one bank line together (:func:`suggest_all`), and the
answers a form may fill in.
"""
from finance.models import MultiBilling
from finance.suggestions.basics import EXPORT, FILLS_IN, HIGH, MEDIUM, Suggestion, document_type_of
from finance.suggestions.budgets import _budget_payment, _budget_spending, _tracked_to_budget
from finance.suggestions.events import (ISD_DOCUMENT_TYPE, _needs_event, suggest_bill_by_isd, suggest_expense_event,
                                        suggest_linked_event)
from finance.suggestions.funding import (near_miss_funding_request, suggest_fr_line, suggest_fr_request,
                                         suggest_funding_request, suggest_near_miss_line)
from finance.suggestions.memo import memo_fields, requests_numbered, suggest_description
from finance.suggestions.refunds import suggest_refund_target
from finance.suggestions.routing import (suggest_fund_source, suggest_multibill, suggest_revenue_source,
                                         suggest_spend_category)
from finance.suggestions.sga import is_sga_transfer, suggest_sga_payment, unknown_request


#: Fields ``suggest_all`` may return a :class:`Suggestion` for. The form walks
#: this rather than a list of its own, so adding a suggester here is enough to
#: have it pre-fill.
SUGGESTED_FIELDS = ('spend_category', 'fund_source', 'fr_request', 'fr_line_target',
                    'linked_event', 'linked_multibill', 'refund_of', 'revenue_source',
                    'funding_request')

#: The form field each of those maps to. Spend category is the odd one out
#: because LNL's category and Workday's share a name but are different things,
#: and revenue source because the model calls it a non-event revenue type.
#: ``fr_request`` is the request a spending line's FR line is picked from; the
#: model's own ``funding_request`` is the one SGA pays back or takes back.
FIELD_NAMES = {
    'spend_category': 'lnl_spend_category',
    'fund_source': 'fund_source',
    'fr_request': 'fr_request',
    'fr_line_target': 'fr_line_target',
    'linked_event': 'linked_event',
    'linked_multibill': 'linked_multibill',
    'refund_of': 'refund_of',
    'revenue_source': 'non_event_revenue_type',
    'funding_request': 'funding_request',
}


def suggest_all(txn, rules=None, candidates=None):
    """
    Everything the ingestion queue needs for one bank line, in one call.

    The memo is parsed once here and handed down, because most of the
    suggesters below read it and it is the same sentence every time.

    ``rules`` lets the queue load the rule table once for the whole page
    instead of per row, and ``candidates`` (a :class:`Candidates` of the
    page's lines) the events, bills and purchases its lines could be about.
    """
    fields = memo_fields(txn)
    sga_transfer = is_sga_transfer(txn, fields)

    if txn.net_amount > 0:
        return _suggest_revenue(txn, fields, sga_transfer, candidates)

    if sga_transfer:
        return _suggest_sga_return(txn, fields)

    budget_return = _budget_payment(txn, fields)
    if budget_return is not None:
        return _suggest_budget_return(txn, fields, budget_return)

    # A memo quoting a budget line's Request ID, or a line tracked to the
    # budget: the line, the budget and the fund follow from the year's budget.
    if not fields.reference:
        budget_spending = _budget_spending(txn, fields, rules, candidates)
        if budget_spending is not None:
            return budget_spending

    # Looked up once: the request drives the fund, the request box, the FR line
    # and, through the line or the request's awards, the spend category.
    funding_request, fr_line = suggest_funding_request(txn, fields=fields)

    # A number the memo quotes that lnldb has never heard of. Worth saying out
    # loud: either the request has not been entered yet or the memo is wrong,
    # and both are things to fix before this line is filed anywhere. When the
    # same number exists under another body's letter, that request is offered
    # as the likely typo, unless the number is a closed request's.
    unmatched = fields.reference if (fields.reference and funding_request is None) else ''
    shared = requests_numbered(unmatched, include_closed=True) if unmatched else []
    near_miss = near_miss_funding_request(unmatched) if unmatched and not shared else None

    spend_category = suggest_spend_category(txn, rules=rules, fr_line=fr_line, fields=fields,
                                            funding_request=funding_request)
    linked_event = suggest_expense_event(txn, spend_category=spend_category, candidates=candidates)

    return {
        'kind': 'expense',
        'memo': fields,
        'description': suggest_description(txn),
        'spend_category': spend_category,
        'fund_source': suggest_fund_source(txn, funding_request=funding_request,
                                           reference=fields.reference),
        'fr_request': suggest_fr_request(funding_request, fr_line, fields),
        'fr_line_target': (suggest_fr_line(funding_request, fr_line, fields)
                           or suggest_near_miss_line(unmatched, near_miss, fields)),
        'matched_request': funding_request,
        'near_miss': near_miss,
        'unknown_request': (unknown_request(fields)
                            if unmatched and near_miss is None and not shared else None),
        'linked_event': linked_event,
        'needs_event': _needs_event(spend_category, linked_event),
        'warning': _unmatched_reference_warning(unmatched, near_miss, shared=shared),
        'warning_label': _shared_number_label(shared),
    }


def _suggest_revenue(txn, fields, sga_transfer, candidates=None):
    """
    The revenue half of :func:`suggest_all`.

    Money coming in is one of four things, and the suggestions say which:

    * a purchase credited back, when the export quotes the purchase;
    * event billing, when an Internal Service Delivery's number is recorded
      on a bill, or else its memo names the show;
    * SGA paying for a funding request, when an SGA journal entry quotes it:
      source, request and fund all follow from the number;
    * some other kind of income, when Workday names the fund it went into.

    An ISD that names no show lnldb has is still event billing, so the row says
    the event is missing rather than leaving it to be noticed on the P&L.
    """
    refund = suggest_refund_target(txn, candidates)
    if refund is None:
        # A supplier's credit that the purchase order report puts on a PO
        # line: what that line was charged is what it gives back to.
        from finance.purchase_orders import suggest_po_refund_target
        refund = suggest_po_refund_target(txn)
    # The ISD number names the bill outright; the memo's event name is only
    # read when it does not.
    paid_bill = suggest_bill_by_isd(txn, candidates)
    isd_shared = paid_bill['shared'] if paid_bill is not None and paid_bill.get('shared') else []
    if isd_shared:
        # The ISD is on two bills, so neither it nor the memo can say which.
        paid_bill = None
        linked_event = None
    elif paid_bill is None:
        linked_event = suggest_linked_event(txn, candidates)
    elif isinstance(paid_bill['bill'], MultiBilling):
        linked_event = None
    else:
        event = paid_bill['bill'].event
        linked_event = Suggestion(event.pk, HIGH, paid_bill['reason'], str(event), source=EXPORT)
    # Only SGA's own journal entry makes a quoted request number mean "this is
    # a reimbursement". A supplier's credit quotes the request too, and is a
    # refund; its fund comes from the purchase it gives back to.
    fund = suggest_fund_source(txn, reference=fields.reference if sga_transfer else '')

    payment = request = near_miss = None
    budget_warning, unknown_budget = '', None
    if sga_transfer:
        payment, request, near_miss = suggest_sga_payment(txn, fields)
    elif refund is None:
        # SGA depositing the year's budget: tracked to the budget's fund.
        deposit = _budget_payment(txn, fields)
        if deposit is not None:
            payment, request, budget_warning, unknown_budget = deposit
    unmatched = fields.reference if (sga_transfer and request is None) else ''
    shared = requests_numbered(unmatched, include_closed=True) if unmatched else []

    if refund is not None or isd_shared or (paid_bill is not None and linked_event is not None):
        multibill = None
    elif paid_bill is not None:
        multibill = {'multibill': paid_bill['bill'], 'source': EXPORT, 'reason': paid_bill['reason']}
    else:
        multibill = suggest_multibill(txn, linked_event, candidates)
    is_isd = document_type_of(txn) == ISD_DOCUMENT_TYPE
    event_named = linked_event is not None and linked_event.is_lookup
    linked_multibill = _multibill_suggestion(multibill)
    if linked_multibill is not None and linked_multibill.is_lookup:
        # The payment is the bill's, so it is linked to the bill. The event the
        # memo named is one of its shows, and gets its share from there.
        linked_event = None

    return {
        'kind': 'revenue',
        'memo': fields,
        'description': suggest_description(txn),
        'linked_event': linked_event,
        'linked_multibill': linked_multibill,
        'refund_of': refund,
        'fund_source': fund,
        # Event billing has no source of its own: the event is the answer.
        'revenue_source': (None if event_named
                           else suggest_revenue_source(txn, fields, fund, sga_transfer)),
        'funding_request': payment,
        'matched_request': request,
        'near_miss': near_miss,
        'unknown_request': (unknown_request(fields)
                            if unmatched and near_miss is None and not shared else None),
        'multibill': multibill,
        # The bill the ISD number names, which the queue offers to mark paid.
        'isd_bill': paid_bill['bill'] if paid_bill is not None else None,
        # LNL billing that names no event lnldb has. The P&L cannot see money
        # that is not linked to its show.
        'needs_event': bool(is_isd and refund is None and multibill is None
                            and not event_named and not isd_shared),
        'warning': (_shared_isd_warning(isd_shared)
                    or _unmatched_reference_warning(unmatched, near_miss, revenue=True,
                                                    shared=shared)
                    or budget_warning),
        'warning_label': ('ISD on %s bills' % len(isd_shared) if isd_shared
                          else 'No FY%s budget' % str(unknown_budget['fiscal_year'])[-2:] if unknown_budget
                          else _shared_number_label(shared)),
        'unknown_budget': unknown_budget,
    }


def _shared_isd_warning(bills):
    """ What a payment row says when its ISD is recorded on more than one bill. """
    if not bills:
        return ''
    from finance.billing import bill_label

    return ('ISD %s is recorded on %s, so nothing is filled in. Split the payment between them.'
            % (bills[0].isd_number, ' and '.join(bill_label(bill) for bill in bills)))


def _multibill_suggestion(multibill):
    """
    :func:`suggest_multibill`'s answer as a :class:`Suggestion` for the
    *Linked multi-bill* box, or ``None``. The ISD number and the memo fill it
    in; a bill found by its amount alone is a chip.
    """
    if multibill is None:
        return None
    bill = multibill['multibill']
    source = multibill['source']
    return Suggestion(bill.pk, HIGH if source in FILLS_IN else MEDIUM, multibill['reason'],
                      bill.display_name, source=source)


def _suggest_sga_return(txn, fields):
    """
    The expense half of :func:`suggest_all`, for money SGA takes back.

    SGA reclaiming a payment (a reimbursement it made twice) is a journal
    entry out of the account quoting the request. It is not LNL spending, so
    no spend category, event or funding request line is offered: the request
    itself is the answer, and the fund is the one that draws on requests.
    """
    payment, request, near_miss = suggest_sga_payment(txn, fields)
    unmatched = fields.reference if request is None else ''
    shared = requests_numbered(unmatched, include_closed=True) if unmatched else []
    return {
        'kind': 'expense',
        'memo': fields,
        'description': suggest_description(txn),
        'spend_category': None,
        'fund_source': suggest_fund_source(txn, funding_request=request,
                                           reference=fields.reference),
        'fr_line_target': None,
        'funding_request': payment,
        'matched_request': request,
        'near_miss': near_miss,
        'unknown_request': (unknown_request(fields)
                            if unmatched and near_miss is None and not shared else None),
        'sga_return': True,
        'linked_event': None,
        'needs_event': False,
        'warning': _unmatched_reference_warning(unmatched, near_miss, revenue=True,
                                                shared=shared),
        'warning_label': _shared_number_label(shared),
    }


def _suggest_budget_return(txn, fields, found):
    """
    The expense half of :func:`suggest_all`, for money going back to SGA from
    a budget: its unspent money at year end. Like money SGA takes back from
    a request: no spend category, event or line, only the budget.
    """
    payment, budget, warning, unknown_budget = found
    tracking = txn.worktag('tracking')
    fund = _tracked_to_budget(txn)
    return {
        'kind': 'expense',
        'memo': fields,
        'description': suggest_description(txn),
        'spend_category': None,
        'fund_source': Suggestion(fund.pk, HIGH, 'Workday Tracking "%s"' % tracking, str(fund),
                                  source=EXPORT),
        'fr_line_target': None,
        'funding_request': payment,
        'matched_request': budget,
        'near_miss': None,
        'unknown_request': None,
        'unknown_budget': unknown_budget,
        'sga_return': True,
        'linked_event': None,
        'needs_event': False,
        'warning': warning,
        'warning_label': ('No FY%s budget' % str(unknown_budget['fiscal_year'])[-2:]
                          if unknown_budget else ''),
    }


def _unmatched_reference_warning(reference, near_miss, revenue=False, shared=()):
    """
    What the queue row says about a request number lnldb does not have, or
    has on more than one request, ``shared``, so it cannot say which, or only
    on a closed one.

    ``revenue`` is for SGA's own payments, which name the request itself rather
    than one of its lines.
    """
    if not reference:
        return ''
    if len(shared) > 1:
        return ('The memo quotes %s, which %s requests share: %s. Pick the right one by hand.'
                % (reference, len(shared),
                   '; '.join('%s %s' % (request.reference, request.name) for request in shared)))
    if shared and shared[0].closed:
        return ('The memo quotes %s (%s), which is closed. Reopen it to charge this line to it, or route '
                'this line by hand.' % (reference, shared[0].name))
    what = 'that request' if revenue else "that request's line"
    if near_miss is not None:
        return ('The memo quotes %s, which is not in lnldb, but %s (%s) has the same number. '
                "If one of the letters is a typo, pick %s; if not, enter %s."
                % (reference, near_miss.reference, near_miss.name, what, reference))
    return ('The memo quotes funding request %s, which is not in lnldb. Enter the request, '
            'or route this line by hand.' % reference)


def _shared_number_label(shared):
    """ The queue's short tag for a number lnldb has, but not on one open request; ``''`` for one it hasn't. """
    if len(shared) > 1:
        return 'Number on %s requests' % len(shared)
    return 'Closed request' if shared and shared[0].closed else ''


def lookups_for_form(suggestions):
    """
    ``{form field: Suggestion}`` for the answers a form may fill in.

    This is the whole of what the reconciliation form is allowed to pre-select;
    see the module docstring for why a guess is deliberately not here.
    """
    out = {}
    for key in SUGGESTED_FIELDS:
        suggestion = suggestions.get(key)
        if suggestion is not None and suggestion.is_lookup:
            out[FIELD_NAMES[key]] = suggestion
    return out
