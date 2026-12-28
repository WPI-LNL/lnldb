"""
Where income came from, which multi-bill a payment is for, the spend
category and the fund.
"""
import datetime

from django.utils.formats import date_format

from finance.models import (DrawsOn, FundSource, MultiBilling, SuggestionRule, default_fund_source,
                            fund_source_for_tracking, fund_source_for_workday_fund, money, own_fund_for_account,
                            reimbursement_source, revenue_sources_by_fund, spend_category_named)
from finance.suggestions.basics import (AWARD, DEFAULT, EXPORT, GUESS, HIGH, LOW, MEDIUM, MEMO, Suggestion,
                                        active_suggestion_rules)
from finance.suggestions.memo import memo_fields


def suggest_revenue_source(txn, fields=None, fund=None, sga_transfer=False):
    """
    The kind of non-event income a line is, when the export says.

    Two answers, both lookups:

    1. **SGA reimbursing a request.** An SGA journal entry quoting a request
       number is the reimbursement source: whichever active source pays into
       the fund that draws on funding requests.
    2. **The fund Workday named.** When the Tracking worktag or the Fund code
       says which pot a deposit went into and exactly one kind of income goes
       there (a deposit tracked "SGA Budget" is the budget deposit) that is
       the source. A fund that is only the account's own money by default says
       nothing about where the money came from, so it is not read this way.

    ``fund`` is the fund suggestion already worked out for the line.
    """
    fields = memo_fields(txn) if fields is None else fields
    if sga_transfer:
        source = reimbursement_source()
        if source is not None:
            return Suggestion(source.pk, HIGH,
                              'Memo quotes %s: SGA reimbursing a funding request'
                              % fields.reference, str(source), source=MEMO)
        return None
    if fund is None or fund.source not in (MEMO, EXPORT):
        return None
    sources = revenue_sources_by_fund().get(fund.value) or []
    if len(sources) != 1:
        return None
    source = sources[0]
    # A reimbursement is recognized by SGA's journal entry, never by the fund
    # alone: a supplier's credit on a funding-request purchase is tracked to
    # the same fund, and it is a refund.
    if source.repays_funding_requests:
        return None
    return Suggestion(source.pk, HIGH, '%s, and %s is what goes there' % (fund.reason, source),
                      str(source), source=EXPORT)


#: How long before the money arrives a multi-bill may have been sent and still
#: be offered as what the money pays.
MULTIBILL_LOOKBACK_DAYS = 365


def suggest_multibill(txn, linked_event=None, candidates=None):
    """
    The multi-bill a deposit pays, as ``{'multibill', 'reason', 'source'}`` or ``None``.

    One bill can cover several shows, and one payment settles it. The payment
    is linked to the bill, and each show's P&L sees its share. Found two ways:

    * the event the memo names was billed on a multi-bill for exactly this
      amount: the memo said which bill, in effect, so this is a lookup;
    * otherwise one multi-bill, and only one, for exactly this amount, sent in
      the year before the money arrived or up to a week after it: a
      resemblance, offered as a guess.

    The first fills in the queue's *Linked multi-bill* box and the second is a
    chip beside it (see :func:`_multibill_suggestion`). The queue also offers to
    split the line across the bill's events instead. Nothing here files
    anything.
    """
    if txn.net_amount <= 0:
        return None
    amount = money(txn.net_amount)
    if linked_event is not None and linked_event.is_lookup:
        if candidates is not None:
            bill = max((bill for bill in candidates.multibills_for(amount)
                        if linked_event.value in {event.pk for event in bill.events.all()}),
                       key=lambda bill: (bill.date_billed, bill.pk), default=None)
        else:
            bill = (MultiBilling.objects.filter(events__pk=linked_event.value, amount=amount)
                    .order_by('-date_billed', '-pk').prefetch_related('events').first())
        if bill is None:
            return None
        return {'multibill': bill, 'source': MEMO,
                'reason': 'Memo names one of the %s events on a multi-bill for exactly this '
                          'amount' % bill.events.count()}

    earliest = txn.accounting_date - datetime.timedelta(days=MULTIBILL_LOOKBACK_DAYS)
    latest = txn.accounting_date + datetime.timedelta(days=7)
    if candidates is not None:
        bills = [bill for bill in candidates.multibills_for(amount) if earliest <= bill.date_billed <= latest]
    else:
        bills = list(MultiBilling.objects.filter(amount=amount, date_billed__range=(earliest, latest))
                     .prefetch_related('events')[:2])
    if len(bills) != 1:
        return None
    bill = bills[0]
    return {'multibill': bill, 'source': GUESS,
            'reason': 'A multi-bill for exactly this amount, sent %s. Check it'
                      % date_format(bill.date_billed, 'M j, Y')}


# ---------------------------------------------------------------------------
# Spend category
# ---------------------------------------------------------------------------

def rule_reason(rule, txn):
    """ Human explanation shown on the auto-suggest badge. """
    if rule.match_field == SuggestionRule.LEDGER_ACCOUNT:
        return 'Ledger account %s' % (txn.ledger_account or rule.pattern)
    if rule.match_field == SuggestionRule.SPEND_CATEGORY:
        return 'Workday spend category "%s"' % txn.worktag('spend_category')
    if rule.match_field == SuggestionRule.SUPPLIER:
        return 'Supplier "%s"' % txn.payee
    return 'Memo mentions "%s"' % rule.pattern


def _awarded_categories(funding_request):
    """
    ``{pk: SpendCategory}`` for the categories a request's lines are awarded for.

    Lines with no category recorded are left out: they say nothing either way.
    """
    return {line.lnl_spend_category_id: line.lnl_spend_category
            for line in funding_request.line_items.all()
            if line.lnl_spend_category_id}


def suggest_spend_category(txn, rules=None, fr_line=None, fields=None, funding_request=None):
    """
    Work out the LNL spend category, most specific evidence first.

    Everything the memo says comes before anything Workday says, because the
    memo is the Treasurer writing down the answer and Workday's category is
    WPI's list, not LNL's: everything LNL buys arrives as "Supplies" or
    "Audio Visual Equipment" whatever it was really for. So, in order:

    1. **What the funding request line was awarded for.** If the memo named a
       line and somebody recorded a category against that line when the award
       was entered, that is the answer: it is the same question, asked once
       already, by the person best placed to answer it.
    2. **What the memo says.** The middle field of the house format is usually
       an LNL category by name: ``Velcro restock, consumables, (A.27.16)``.
       Matching it back to the row is reading the Treasurer's own answer.
    3. **What the request the memo quotes was awarded for**, when the line is
       not known but every line of the request is awarded for the same
       category: ``Acoustic foam, foam, (F.27.90)`` on a request whose three lines
       are all Equipment - Capital is Equipment - Capital, whichever line it is.
    4. **The rule table**, in priority order. The seeded rules put Workday's
       own spend category matched exactly first, then the ledger account
       matched on its number. Both are codes somebody at WPI assigned, read
       through a mapping a Treasurer maintains in the admin, so a new code is
       one row rather than a deploy.
    5. **Wording**: the rule table's "contains" and "whole word" rules,
       ranked after the codes. A match is a guess and stays a chip.

    Passes 4 and 5 are one walk down the table and the first rule to match
    wins, so a wording rule given a lower priority number than a code rule
    would be tried first.

    When the memo quotes a request whose lines are awarded for several
    categories, the table may only fill the box with one of those. A Workday
    category none of the lines was awarded for contradicts the memo, so it is
    offered as a chip and nothing more; picking the line fills the category
    in from the award (routing.js, rule 2).

    ``funding_request`` is the request the memo quotes, when lnldb holds it.
    ``rules`` lets a caller rendering many rows load the table once.
    """
    if fr_line is not None and fr_line.lnl_spend_category_id:
        return Suggestion(
            fr_line.lnl_spend_category_id, HIGH,
            'The %s line of %s is awarded for it'
            % (fr_line.label, fr_line.funding_request.reference
               or fr_line.funding_request.name),
            str(fr_line.lnl_spend_category), source=AWARD)

    fields = memo_fields(txn) if fields is None else fields
    named = spend_category_named(fields.line_hint)
    if named is not None:
        return Suggestion(named.pk, HIGH, 'Memo says "%s"' % fields.line_hint,
                          str(named), source=MEMO)

    awarded = _awarded_categories(funding_request) if funding_request is not None else {}
    if len(awarded) == 1:
        category = next(iter(awarded.values()))
        # A budget has no number for a memo to quote: the line is tracked to it, or quotes a Request ID.
        reason = ('Memo quotes %s, and its lines are awarded for nothing else' % funding_request.reference
                  if funding_request.reference
                  else "%s's lines are awarded for nothing else" % funding_request.name)
        return Suggestion(category.pk, HIGH, reason, str(category), source=AWARD)

    for rule in (active_suggestion_rules() if rules is None else rules):
        if not rule.matches(txn):
            continue
        if awarded and rule.spend_category_id not in awarded:
            return Suggestion(
                rule.spend_category_id, LOW,
                '%s, but no line of %s is awarded for it'
                % (rule_reason(rule, txn), funding_request.reference or funding_request.name),
                str(rule.spend_category), source=GUESS)
        return Suggestion(rule.spend_category_id, rule.confidence,
                          rule_reason(rule, txn), str(rule.spend_category),
                          source=EXPORT if rule.is_lookup else GUESS)
    return None


def unmapped_spend_categories(transactions, rules=None):
    """
    Workday spend categories on these lines that no rule will fill a box from.

    Every one of them is a category the Treasurer will have to pick by hand on
    every line that carries it, so the importer reports them: one row in the
    admin retires the question permanently.

    A category matched only by a *wording* rule counts as unmapped here, which
    is not a contradiction. Those rules offer a chip and fill nothing in (see
    :attr:`finance.models.SuggestionRule.LOOKUP_MODES`) so the box is still
    one the Treasurer answers by hand, and that is exactly what this list is
    for. The chip is a convenience; a mapping is an answer.
    """
    rules = [rule for rule in (active_suggestion_rules() if rules is None else rules)
             if rule.is_lookup]
    missing = {}
    for txn in transactions:
        value = (txn.worktag('spend_category') or '').strip()
        if not value or any(rule.matches(txn) for rule in rules):
            continue
        missing[value] = missing.get(value, 0) + 1
    return sorted(missing.items(), key=lambda kv: (-kv[1], kv[0]))


# ---------------------------------------------------------------------------
# Fund
# ---------------------------------------------------------------------------

def suggest_fund_source(txn, funding_request=None, reference=''):
    """
    Which pot of money this came out of, or, for money in, went into.

    In descending order of evidence:

    1. **A funding request number in the memo.** Every SGA number names a
       funding request (budgets and mandatory transfers have none) so the
       memo quoting one says this is award money, whichever award it is. The
       fund is whichever bucket is marked as drawing on a request. That holds
       even when lnldb has no request by that number: the fund is still known,
       and the funding request line beside it is the question left open, which
       the queue asks out loud.
    2. **The Tracking worktag**, which Workday exports from FY27 on and which
       names the pot in words: "SGA Budget", "Student Org Legacy Funds". Read
       through each fund's list in the admin.
    3. **The Fund worktag**, through the code list on each :class:`FundSource`.
       Which Workday code means which LNL bucket is WPI's numbering and LNL's
       bookkeeping convention, so it is typed into the admin rather than
       compiled in here. A fund with no codes configured is never chosen this
       way, which matters, because 810-FD is the agency fund *all* of LNL's
       spending comes out of and identifies nothing at all.
    4. **The account's own money**: the carry-forward fund held in the account
       the line is on, so Legacy on 226-AG and the mandatory transfer on 315-AG.
       A line nothing else identifies is the account spending, or receiving,
       its own money.
    5. **The default**, if a Treasurer has named one, for a line on no account
       anyone has described.

    The last two are stated rather than read, and the queue's caption says so
    in those words: they do not claim the export answered. They fill the box
    because fund is required on every line, and the fallback is the
    Treasurer's own, written down in the admin.

    ``reference`` is the request number the memo quotes, matched or not;
    ``funding_request`` is lnldb's request by that number, when there is one.
    """
    reference = reference or (funding_request.reference if funding_request else '')
    if reference:
        source = FundSource.objects.filter(draws_on=DrawsOn.REQUEST, is_active=True).first()
        if source is None:
            # No fund is configured to draw on a request, so there is nothing
            # right to offer, and falling through would be actively wrong:
            # the memo has just said this is award money, and the passes below
            # would answer with the account's own money.
            return None
        if funding_request is not None:
            reason = 'Memo quotes %s' % funding_request.reference
        else:
            reason = 'Memo quotes %s, an SGA funding request number' % reference
        return Suggestion(source.pk, HIGH, reason, str(source), source=MEMO)

    tracking = txn.worktag('tracking')
    source = fund_source_for_tracking(tracking)
    if source is not None:
        return Suggestion(source.pk, HIGH, 'Workday Tracking "%s"' % tracking, str(source),
                          source=EXPORT)

    fund = txn.worktag('fund')
    source = fund_source_for_workday_fund(fund)
    if source is not None:
        return Suggestion(source.pk, HIGH, 'Workday fund "%s"' % fund, str(source),
                          source=EXPORT)

    account = txn.partition_code_label
    own = own_fund_for_account(account)
    if own is not None:
        return Suggestion(own.pk, MEDIUM,
                          "%s's own money: nothing in the export says otherwise" % account,
                          str(own), source=DEFAULT)

    fallback = default_fund_source()
    if fallback is None:
        return None
    return Suggestion(fallback.pk, MEDIUM,
                      "LNL's stated default: nothing in the export says otherwise",
                      str(fallback), source=DEFAULT)
