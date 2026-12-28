"""
Spending on the year's budget lines, SGA's deposit of the budget, and money
going back to SGA from it.

Spending on a budget line quotes the line's four-digit Request ID where a
request number would go ("Velcro restock, consumables, (4521)") and from
FY27 on Workday's Tracking worktag says "SGA Budget" as well. A budget has
no number of its own: there is one a year, so the line's fiscal year says
which budget, and the Request ID says which line of it.
"""
from django.db.models import Prefetch

from finance.models import (DrawsOn, FRLineItem, FundingRequest, FundSource, fiscal_year_for, fund_source_for_tracking,
                            normalize_term)
from finance.suggestions.basics import EXPORT, HIGH, MEDIUM, MEMO, Suggestion
from finance.suggestions.events import _needs_event, suggest_expense_event
from finance.suggestions.funding import _line_by_wording, _line_words, _same_word, chargeable_lines
from finance.suggestions.memo import suggest_description
from finance.suggestions.routing import suggest_spend_category
from finance.suggestions.sga import _is_sga_journal_entry


def budget_fund():
    """ The active fund that draws on budgets, or ``None``. """
    return FundSource.objects.filter(draws_on=DrawsOn.BUDGET, is_active=True).first()


def budgets_for_year(fiscal_year):
    """
    The budgets for ``fiscal_year``, open or closed, lines attached.

    Normally one. A year can have two when the Treasurer saved past the check
    (finance.checks), and then nothing here guesses which one a line is for.
    """
    return list(FundingRequest.objects.budgets().filter(fiscal_year=fiscal_year).with_totals()
                .prefetch_related(Prefetch('line_items', queryset=FRLineItem.objects
                                           .select_related('lnl_spend_category', 'category')))
                .order_by('pk'))


def _several_budgets(year, budgets, what):
    """ The warning for a year with more than one budget, so ``what`` can't be told. """
    return ("FY%s has %s budgets in lnldb (%s), so %s isn't clear. Pick it by hand."
            % (str(year)[-2:], len(budgets), ', '.join(budget.name for budget in budgets), what))


def _tracked_to_budget(txn):
    """ The Tracking worktag's fund, when it is one that draws on budgets; else ``None``. """
    tracking = txn.worktag('tracking')
    fund = fund_source_for_tracking(tracking)
    return fund if fund is not None and fund.draws_on_budget else None


def _names_of(line):
    """ What a budget line can be called in a memo: its name, its spend category, its category. """
    names = [line.name]
    if line.lnl_spend_category_id:
        names.append(line.lnl_spend_category.name)
    if line.category_id:
        names.append(line.category.name)
    return [normalize_term(name) for name in names if normalize_term(name)]


def hint_fits_line(line, hint):
    """
    Whether a memo's middle field could be talking about ``line``.

    The house format puts the line's category there as often as its name
    (``consumables`` against a line called Gaff tape awarded for Consumables)
    so any of the line's names counts, whole or one inside the other, and so
    does a word in common.
    """
    wanted = normalize_term(hint)
    if not wanted:
        return True
    for name in _names_of(line):
        if name == wanted or wanted in name or name in wanted:
            return True
    hint_words = _line_words(hint)
    return any(_same_word(word, other)
               for name in [line.name] + ([line.category.name] if line.category_id else [])
               for word in _line_words(name) for other in hint_words)


def match_budget_line(budget, fields):
    """
    The one line of ``budget`` the memo's words point to, or ``None``.

    For a line tracked to the budget whose memo has no Request ID. A budget
    has many alike lines, so each test must pick out exactly one: the hint as
    a line's name, then as the name of one line's spend category or category,
    then the memo's wording (:func:`_line_by_wording`).
    """
    lines = chargeable_lines(budget)
    if not lines:
        return None
    wanted = normalize_term(fields.line_hint)
    if wanted:
        named = [line for line in lines if normalize_term(line.name) == wanted]
        if len(named) == 1:
            return named[0]
        # Every name but the line's own, which _names_of leaves out when it has no letters or digits.
        grouped = [line for line in lines if wanted in _names_of(line)[1 if normalize_term(line.name) else 0:]]
        if len(grouped) == 1:
            return grouped[0]
    return _line_by_wording(lines, fields)


def _charged_to_quoted_line(budget, line, fields):
    """
    ``(request, line, warning, label)`` for a memo quoting the Request ID of
    ``line``. Not filled in when SGA hasn't approved the line, and filled in
    as one to check when the memo's words name something else.
    """
    number = fields.budget_line
    fr_request = Suggestion(budget.pk, HIGH, 'Memo quotes Request ID %s' % number,
                            budget.short_label, source=MEMO)
    if not line.amount_awarded:
        state = 'pending SGA approval' if line.is_waiting else 'denied'
        return (fr_request, None,
                'The memo quotes Request ID %s, %s, which is %s: nothing can be charged '
                'to it.' % (number, line.label, state), '%s %s' % (number, state))
    if hint_fits_line(line, fields.line_hint):
        fr_line = Suggestion(line.pk, HIGH, 'Memo quotes Request ID %s: %s' % (number, line.name),
                             line.picker_label, source=MEMO)
    else:
        fr_line = Suggestion(
            line.pk, MEDIUM, 'Memo quotes Request ID %s (%s), but says "%s". Check it'
            % (number, line.name, fields.line_hint), line.picker_label, source=MEMO)
    return fr_request, fr_line, '', ''


def _charged_to_tracked_budget(txn, budget, fields):
    """
    The same for a line only its Tracking worktag ties to the budget: a
    Request ID the budget doesn't have is said out loud, and with none quoted
    the memo's words may point to one line, to check.
    """
    number = fields.budget_line
    tracking = 'Workday Tracking "%s"' % txn.worktag('tracking')
    if number:
        return (Suggestion(budget.pk, HIGH, '%s; Request ID %s is none of its lines' % (tracking, number),
                           budget.short_label, source=EXPORT), None,
                'The memo quotes Request ID %s, which is not a line of %s. Add the line '
                'to the budget, or route this line by hand.' % (number, budget.name),
                'Unknown Request ID %s' % number)
    fr_line = None
    guess = match_budget_line(budget, fields)
    if guess is not None:
        fr_line = Suggestion(
            guess.pk, MEDIUM, 'Tracked to the budget; the memo\'s words point to its %s '
            'line. Check it' % guess.label, guess.picker_label, source=MEMO)
    return Suggestion(budget.pk, HIGH, tracking, budget.short_label, source=EXPORT), fr_line, '', ''


def _budget_spending(txn, fields, rules, candidates=None):
    """
    :func:`suggest_all` for spending charged to a budget line, or ``None``
    when nothing says the line is a budget's.

    The memo's Request ID names the line; the Tracking worktag only says the
    money is the budget's. Either is enough to fill the fund and the budget
    in. The line is filled from the Request ID, and without one only when the
    memo's words point to a single line. Saying so out loud: a Request ID the
    year's budget doesn't have or two lines share, a line SGA hasn't approved,
    a budget that has been closed, or a year with two budgets or none in lnldb.
    """
    tracked = _tracked_to_budget(txn)
    number = fields.budget_line
    if not number and tracked is None:
        return None

    year = fiscal_year_for(txn.accounting_date)
    short = 'FY%s' % str(year)[-2:]
    budgets = budgets_for_year(year)
    # One budget a year is a check the Treasurer can save past, and so is one
    # Request ID a line: a number on two lines, or a year with two budgets,
    # is a question, so neither is filled in.
    budget = budgets[0] if len(budgets) == 1 else None
    line = None
    matches = []
    if number:
        matches = [item for each in budgets for item in each.line_items.all()
                   if item.number == number]
        if len(matches) == 1:
            line = matches[0]
            budget = next(each for each in budgets if each.pk == line.funding_request_id)
    if line is None and tracked is None and len(matches) < 2:
        # A four-digit number nothing else ties to the budget is just a number.
        return None

    fund = budget_fund()
    warning = label = ''
    fr_line = fr_request = fund_suggestion = None
    if fund is not None:
        if matches:
            fund_suggestion = Suggestion(fund.pk, HIGH, 'Memo quotes Request ID %s, a budget line'
                                         % number, str(fund), source=MEMO)
        else:
            fund_suggestion = Suggestion(fund.pk, HIGH, 'Workday Tracking "%s"'
                                         % txn.worktag('tracking'), str(fund), source=EXPORT)

    if not budgets:
        warning = ('Tracked to %s, but lnldb has no %s budget. Add the budget and its lines, '
                   'or, if LNL has no budget that year, change the fund.' % (tracked or fund, short))
        if number:
            warning = 'The memo quotes Request ID %s. %s' % (number, warning)
        label = 'No %s budget' % short
    elif len(matches) > 1:
        warning = ('The memo quotes Request ID %s, which %s budget lines share: %s. Pick the '
                   'right one by hand.' % (number, len(matches),
                                           '; '.join(item.picker_label for item in matches)))
        label = 'Request ID %s twice' % number
        owners = {item.funding_request_id for item in matches}
        if len(owners) == 1:
            owner = next(each for each in budgets if each.pk in owners)
            fr_request = Suggestion(owner.pk, HIGH, 'Memo quotes Request ID %s' % number,
                                    owner.short_label, source=MEMO)
    elif budget is None:
        warning = _several_budgets(year, budgets, 'which one this is for')
        label = '%s: %s budgets' % (short, len(budgets))
    elif budget.closed:
        # A closed budget isn't in the line picker, so naming it would fill in
        # nothing and say nothing. Tell the Treasurer why the boxes are empty.
        warning = ('%s is closed, so nothing can be charged to %s. Reopen it on the SGA Funding '
                   'tab, or route this line by hand.'
                   % (budget.name, line.label if line is not None else 'its lines'))
        label = '%s budget closed' % short
    elif line is not None:
        fr_request, fr_line, warning, label = _charged_to_quoted_line(budget, line, fields)
    else:
        fr_request, fr_line, warning, label = _charged_to_tracked_budget(txn, budget, fields)

    spend_category = suggest_spend_category(
        txn, rules=rules, fr_line=line if fr_line is not None and line is not None else None,
        fields=fields, funding_request=budget if line is None else None)
    linked_event = suggest_expense_event(txn, spend_category=spend_category, candidates=candidates)
    return {
        'kind': 'expense',
        'memo': fields,
        'description': suggest_description(txn),
        'spend_category': spend_category,
        'fund_source': fund_suggestion,
        'fr_request': fr_request,
        'fr_line_target': fr_line,
        'matched_request': budget,
        'near_miss': None,
        'unknown_request': None,
        'unknown_budget': {'fiscal_year': year} if not budgets else None,
        'linked_event': linked_event,
        'needs_event': _needs_event(spend_category, linked_event),
        'warning': warning,
        'warning_label': label,
    }


def _budget_payment(txn, fields):
    """
    SGA's deposit of a budget, or money going back to SGA from one, as
    ``(suggestion, budget, warning, unknown_budget)``, or ``None`` when the
    line isn't one.

    Both are SGA's journal entries naming nobody, tracked to the budget's
    fund, with no Request ID: a line quoting one is spending on that line.
    The deposit is for the budget of the year it lands in. Unspent money goes
    back around June 30, so a return can land in the next year: it is for
    last year's budget while that one still has money left, else this year's.
    """
    tracked = _tracked_to_budget(txn)
    if tracked is None or fields.budget_line or not _is_sga_journal_entry(txn):
        return None
    year = fiscal_year_for(txn.accounting_date)
    tracking = txn.worktag('tracking')
    if txn.net_amount > 0:
        found = budgets_for_year(year)
        reason = 'Workday Tracking "%s": SGA depositing the FY%s budget' % (
            tracking, str(year)[-2:])
    else:
        left = [budget for budget in budgets_for_year(year - 1) if budget.left_in_account > 0]
        if left:
            found, year = left, year - 1
        else:
            found = budgets_for_year(year)
        reason = 'Workday Tracking "%s": money going back to SGA from the FY%s budget' % (
            tracking, str(year)[-2:])
    if len(found) > 1:
        # Two budgets in a year: saved past a check, and not for this to guess.
        return None, None, _several_budgets(year, found, "which one SGA's money is for"), None
    budget = found[0] if found else None
    if budget is None:
        return (None, None,
                'Tracked to %s, but lnldb has no FY%s budget for SGA\'s money to be for. Add the '
                'budget, then settle this line.' % (tracked, str(year)[-2:]),
                {'fiscal_year': year})
    return (Suggestion(budget.pk, HIGH, reason, budget.picker_label, source=EXPORT),
            budget, '', None)
