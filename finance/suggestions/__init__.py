"""
Auto-suggest routing.

Everything here is advisory: nothing is written without a human submitting the
form. What the package decides is how much of that form is already filled in
when the Treasurer gets to it, and how each answer explains itself.

The design turns on where an answer came from, which :attr:`Suggestion.source`
records:

``AWARD``
    The funding request line the memo names was awarded for this. Somebody
    entered that when the award was recorded, so re-asking is double entry.

``MEMO``
    The Treasurer wrote it into the Workday memo themselves. LNL's memos are
    written to a house format (``{description}, {FR line}, {FR code}``, as in
    ``Velcro restock, consumables, (A.27.16)``) so the memo carries the
    routing outright and reading it back is reading their own answer.

``EXPORT``
    Workday stated it, through a table a Treasurer maintains: the ledger
    account, Workday's own spend category, a Fund code.

``DEFAULT``
    Nothing said, so the fallback configured in the admin. Only the fund has
    one: the account's own money (see :func:`finance.models.account_own_funds`),
    else :attr:`finance.models.FundSource.is_default`.

``GUESS``
    Our own reading of the line: a word noticed in some prose, a resemblance.

One more is only used when a purchase order upload proposes encumbrances
(:mod:`finance.purchase_orders`): ``KEPT``, the routing of the Treasurer's own
encumbrance that a PO's lines are replacing.

All but a guess fill the box in. A guess is offered as a chip to click and fills
in nothing, because a pre-selected dropdown gets accepted without being read,
and that is precisely the wrong thing to do with a guess.

Filling a box in is not deciding anything. Every autofilled field renders with
a caption saying which of the above answered it, the row still has to be
submitted by a person, and changing any box is one click. What it buys is that
the ordinary line (and on a house-format memo that is most of them) is read
and confirmed rather than retyped.

The package is split by subject, and this file brings every name back
together, so ``from finance.suggestions import X`` works for all of them:

* ``basics.py``: the confidence levels, the sources above, and
  :class:`Suggestion`.
* ``memo.py``: reading the request number, line and description out of a memo.
* ``funding.py``: the funding request and FR line a memo names, and a request
  that shares its number under another letter.
* ``budgets.py``: spending on and payments of the year's budget lines.
* ``sga.py``: SGA's own payments for a request.
* ``routing.py``: where income came from, the spend category and the fund.
* ``events.py``: the event, bill or ISD a line belongs to.
* ``refunds.py``: the earlier line a credit gives back.
* ``candidates.py``: what a page of lines reads once for all of them.
* ``answer.py``: :func:`suggest_all`, everything for one line together.
* ``encumbrance_matches.py``: which encumbrance a bank line settles.
"""
from finance.suggestions.basics import (
    HIGH,
    MEDIUM,
    LOW,
    AWARD,
    MEMO,
    EXPORT,
    DEFAULT,
    GUESS,
    KEPT,
    FILLS_IN,
    document_type_of,
    active_suggestion_rules,
    Suggestion,
)
from finance.suggestions.memo import (
    FR_REFERENCE,
    funding_request_references,
    requests_numbered,
    MemoFields,
    BUDGET_LINE_IN_MEMO,
    parse_memo,
    memo_fields,
    suggest_description,
)
from finance.suggestions.funding import (
    FILLER_WORDS,
    FR_LINE_STOPWORDS,
    _line_words,
    _same_word,
    chargeable_lines,
    match_fr_line,
    suggest_funding_request,
    NEAR_MISS_REASON,
    near_miss_funding_request,
    suggest_near_miss_line,
    suggest_fr_line,
    suggest_fr_request,
)
from finance.suggestions.budgets import (
    budget_fund,
    budgets_for_year,
    hint_fits_line,
    match_budget_line,
)
from finance.suggestions.sga import (
    JOURNAL_ENTRY_DOCUMENT_TYPE,
    _is_sga_journal_entry,
    is_sga_transfer,
    find_funding_request,
    suggest_sga_payment,
    unknown_request,
)
from finance.suggestions.routing import (
    suggest_revenue_source,
    MULTIBILL_LOOKBACK_DAYS,
    suggest_multibill,
    rule_reason,
    suggest_spend_category,
    unmapped_spend_categories,
    suggest_fund_source,
)
from finance.suggestions.events import (
    ISD_MEMO_PREFIX,
    ISD_DOCUMENT_TYPE,
    WPI_TERM_CODE,
    event_name_from_memo,
    event_name_from_transaction,
    event_names_from_transaction,
    suggest_linked_event,
    isd_number_of,
    suggest_bill_by_isd,
    EXPENSE_EVENT_LOOKUP_DAYS,
    WPI_TERM_MONTHS,
    WPI_TERM_SLACK_DAYS,
    EXPENSE_EVENT_GUESS_BEFORE_DAYS,
    EXPENSE_EVENT_GUESS_AFTER_DAYS,
    EXPENSE_EVENT_RENTAL_TOLERANCE,
    EVENT_NAME_STOPWORDS,
    _event_label,
    term_window,
    event_names_in_expense_memo,
    suggest_expense_event,
)
from finance.suggestions.refunds import (
    _uncredited,
    suggest_refund_target,
    _refund_range,
    suggest_refund_targets,
)
from finance.suggestions.candidates import (
    Candidates,
)
from finance.suggestions.answer import (
    SUGGESTED_FIELDS,
    FIELD_NAMES,
    suggest_all,
    lookups_for_form,
)
from finance.suggestions.encumbrance_matches import (
    ENCUMBRANCE_LOOKBACK_DAYS,
    ENCUMBRANCE_LOOKAHEAD_DAYS,
    encumbrance_close_enough,
    encumbrance_stretch,
    encumbrance_match_score,
    open_encumbrances,
    suggest_encumbrance_matches,
    _close_enough,
    encumbrance_match_label,
    _encumbrance_gap,
    encumbrance_match_options,
)

__all__ = [
    'HIGH',
    'MEDIUM',
    'LOW',
    'AWARD',
    'MEMO',
    'EXPORT',
    'DEFAULT',
    'GUESS',
    'KEPT',
    'FILLS_IN',
    'document_type_of',
    'active_suggestion_rules',
    'Suggestion',
    'FR_REFERENCE',
    'funding_request_references',
    'requests_numbered',
    'MemoFields',
    'BUDGET_LINE_IN_MEMO',
    'parse_memo',
    'memo_fields',
    'suggest_description',
    'FILLER_WORDS',
    'FR_LINE_STOPWORDS',
    '_line_words',
    '_same_word',
    'chargeable_lines',
    'match_fr_line',
    'suggest_funding_request',
    'NEAR_MISS_REASON',
    'near_miss_funding_request',
    'suggest_near_miss_line',
    'suggest_fr_line',
    'suggest_fr_request',
    'budget_fund',
    'budgets_for_year',
    'hint_fits_line',
    'match_budget_line',
    'JOURNAL_ENTRY_DOCUMENT_TYPE',
    '_is_sga_journal_entry',
    'is_sga_transfer',
    'find_funding_request',
    'suggest_sga_payment',
    'unknown_request',
    'suggest_revenue_source',
    'MULTIBILL_LOOKBACK_DAYS',
    'suggest_multibill',
    'rule_reason',
    'suggest_spend_category',
    'unmapped_spend_categories',
    'suggest_fund_source',
    'ISD_MEMO_PREFIX',
    'ISD_DOCUMENT_TYPE',
    'WPI_TERM_CODE',
    'event_name_from_memo',
    'event_name_from_transaction',
    'event_names_from_transaction',
    'suggest_linked_event',
    'isd_number_of',
    'suggest_bill_by_isd',
    'EXPENSE_EVENT_LOOKUP_DAYS',
    'WPI_TERM_MONTHS',
    'WPI_TERM_SLACK_DAYS',
    'EXPENSE_EVENT_GUESS_BEFORE_DAYS',
    'EXPENSE_EVENT_GUESS_AFTER_DAYS',
    'EXPENSE_EVENT_RENTAL_TOLERANCE',
    'EVENT_NAME_STOPWORDS',
    '_event_label',
    'term_window',
    'event_names_in_expense_memo',
    'suggest_expense_event',
    '_uncredited',
    'suggest_refund_target',
    '_refund_range',
    'suggest_refund_targets',
    'Candidates',
    'SUGGESTED_FIELDS',
    'FIELD_NAMES',
    'suggest_all',
    'lookups_for_form',
    'ENCUMBRANCE_LOOKBACK_DAYS',
    'ENCUMBRANCE_LOOKAHEAD_DAYS',
    'encumbrance_close_enough',
    'encumbrance_stretch',
    'encumbrance_match_score',
    'open_encumbrances',
    'suggest_encumbrance_matches',
    '_close_enough',
    'encumbrance_match_label',
    '_encumbrance_gap',
    'encumbrance_match_options',
]
