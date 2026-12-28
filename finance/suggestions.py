"""
Auto-suggest routing.

Everything here is advisory: nothing is written without a human submitting the
form. What the module decides is how much of that form is already filled in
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
"""
import calendar
import datetime
import re
from decimal import Decimal

from django.db.models import F, Q, Value
from django.utils.formats import date_format
from django.utils.functional import cached_property

from data.dates import day_end, midnight

from events import terms

from finance.models import (ISD_NUMBER_FORMAT, ZERO, Billing, DrawsOn, FundSource, MultiBilling, local_day, started_between,
                            SuggestionRule, default_fund_source, dollars, finance_settings, fiscal_year_for,
                            fund_source_for_tracking, fund_source_for_workday_fund, money,
                            normalize_isd_number, normalize_sga_reference, normalize_term,
                            own_fund_for_account, refund_window, reimbursement_source,
                            revenue_sources_by_fund, spend_category_named, summed_money)
from events.states import NOT_OFF

HIGH, MEDIUM, LOW = 'high', 'medium', 'low'

#: Where a filled-in answer came from. See the module docstring; the order is
#: the order the suggesters try them in, most specific first.
AWARD, MEMO, EXPORT, DEFAULT, GUESS = 'award', 'memo', 'export', 'default', 'guess'
KEPT = 'kept'

#: The sources that entitle an answer to fill the form in rather than offer a
#: chip. ``GUESS`` is deliberately the only one left out.
FILLS_IN = (AWARD, MEMO, EXPORT, DEFAULT, KEPT)


def active_suggestion_rules():
    """ The rule table in priority order, category preloaded. """
    return list(SuggestionRule.objects.filter(is_active=True,
                                              spend_category__is_active=True)
                .select_related('spend_category'))


class Suggestion:
    """
    One proposed value for one field, and why it is being proposed.

    ``source`` is the interesting part; see the module docstring. It decides
    whether the form pre-fills this or only offers it, and it decides what
    the caption under the box says, which is what keeps a filled box from
    claiming more certainty than it has.
    """

    def __init__(self, value, confidence, reason, label='', source=GUESS):
        """ Hold the proposed ``value`` together with where it came from. """
        self.value = value
        self.confidence = confidence
        self.reason = reason
        self.label = label
        self.source = source

    def __repr__(self):
        return "<Suggestion %s (%s, %s)>" % (self.value, self.confidence, self.source)

    @property
    def is_lookup(self):
        """
        Whether this may fill the form in, rather than only offer itself.

        True for any of the sources in :data:`FILLS_IN`. The forms and
        templates ask this question, not which source it was.
        """
        return self.source in FILLS_IN

    @property
    def css_class(self):
        """ The end of the chip's class for this confidence: ``fin-suggest-success``, ``-info`` or ``-default``. """
        return {HIGH: 'success', MEDIUM: 'info', LOW: 'default'}.get(self.confidence, 'default')


# ---------------------------------------------------------------------------
# Reading the memo
#
# The single richest thing in a Workday export, because LNL writes it rather
# than Workday. Everything below is about getting the three fields back out of
# it without ever insisting they are there.
# ---------------------------------------------------------------------------

#: An SGA request number as it appears in a memo: F.26.6, A.26.115, F.25.33.
#: The letter is the body that heard it (A for Appropriations Committee, F for
#: Financial Board, S for Senate, by the size of the ask, and the rare E for
#: Exec) then the fiscal year, then the number within that body's year. Only
#: those letters, so "Invoice B.4.12" is not read as a funding request. A ``?``
#: or ``X`` stands for a part SGA never gave (``?.27.16``, or ``?.25.X`` for
#: a request SGA never numbered) and is still how LNL's memos quote it.
#: See :data:`finance.models.SGA_REFERENCE`.
#:
#: The lookarounds do what ``\b`` would for a letter or a digit: ``\b`` cannot
#: stand beside a ``?``, which is not a word character. They still stop
#: "Box.25.3" and "F.25.Xmas" being read as numbers.
FR_REFERENCE = re.compile(r'(?<![\w?])([AEFSXaefsx?])\.(\d{2})\.(\d+|[Xx?])(?!\w)')


def funding_request_references(text):
    """ Every SGA request number mentioned in a piece of text, normalized. """
    return ['%s.%s.%s' % (letter.upper(), year, number.upper())
            for letter, year, number in FR_REFERENCE.findall(text or '')]


def requests_numbered(reference, include_closed=False, queryset=None):
    """
    Every request whose number is ``reference``, compared by
    :func:`finance.models.reference_key`, so ``?.25.X`` finds ``?.25.?``.

    Compared in Python rather than SQL, so case and stray spaces in a stored
    reference ("f.26.6", "F. 26. 6") cannot stop a match (the forms
    normalize it, a shell or a migration need not) and there are only ever a
    handful of requests. Open ones only, unless ``include_closed``.

    More than one is a question, not an answer (two requests SGA never
    numbered in one year look alike, and a typo can give two the same number)
    so callers fill nothing in then, and say which requests share it.
    """
    from finance.models import FundingRequest, reference_key

    wanted = reference_key(reference)
    if not wanted:
        return []
    if queryset is None:
        queryset = FundingRequest.objects.all()
    queryset = queryset.exclude(reference='')
    if not include_closed:
        queryset = queryset.filter(closed=False)
    return [request for request in queryset if reference_key(request.reference) == wanted]


def _collapse(text):
    """ One space between words, nothing at either end. """
    return re.sub(r'\s+', ' ', text or '').strip()


def _without_reference(segment):
    """
    One comma-separated segment with any request number taken out of it.

    Brackets go with it, but only on a segment that actually carried a
    reference: "Live at the Side Window (Apr 27)" is a name with a date in it and
    the brackets are part of how the show is told from the other four of it.
    """
    if not FR_REFERENCE.search(segment or ''):
        return _collapse(segment)
    return _collapse(re.sub(r'[()\[\]]', ' ', FR_REFERENCE.sub(' ', segment)))


class MemoFields:
    """
    What a Workday memo turned out to be carrying.

    Four optional fields, none of which any particular memo has to have:

    ``description``
        What the line was for, in LNL's words. The ledger's description.
    ``line_hint``
        The funding request line the spending comes out of, as written: often
        the category name, often the line's own name, and matched against both.
    ``reference``
        The SGA request number, e.g. ``A.27.16``.
    ``budget_line``
        A budget line's four-digit Request ID, e.g. ``4521``, which a memo
        quotes in place of a request number: ``Velcro restock, consumables,
        (4521)``. Never both: a memo with a request number has no Request ID.
    """

    __slots__ = ('description', 'line_hint', 'reference', 'budget_line')

    def __init__(self, description='', line_hint='', reference='', budget_line=''):
        self.description = description
        self.line_hint = line_hint
        self.reference = reference
        self.budget_line = budget_line

    def __repr__(self):
        return "<MemoFields %r / %r / %r / %r>" % (self.description, self.line_hint,
                                                   self.reference, self.budget_line)


#: A budget line's Request ID at the end of a memo, where the house format puts
#: it: in brackets (``Gaff tape (4521)``) or as the last comma-separated
#: field; ``Velcro restock, consumables, 4521``. Only there, and only four
#: digits, so "Spring Fest 2026" is a name with a year in it, not a line.
BUDGET_LINE_IN_MEMO = re.compile(r'(?:,\s*\(?\s*(\d{4})\s*\)?|\(\s*(\d{4})\s*\))\s*$')


def parse_memo(text):
    """
    Pull a memo in LNL's house format apart into its fields.

    The format is ``{line description}, {FR line}, {FR code}``::

        Velcro restock, consumables, (A.27.16)

    Nothing insists on it, and the parser is written so that a memo which does
    not follow it degrades to "the whole thing is the description" rather than
    to nonsense. Three real shapes, all handled:

    * the full format above, which yields all three fields;
    * a description with the request number written into it
      (``Lantern Show Film Rights (F.26.6)``) which yields a description and a
      reference and leaves the line to be worked out another way;
    * anything else at all, which is a description.

    The request number is looked for anywhere in the text rather than only in
    the last segment, because it is as often written inline as appended. The
    segment it leaves empty behind it is dropped; the segment it leaves words
    behind in is kept, minus the number.

    Where several segments survive, the **last** is the line hint and the rest
    rejoin as the description, so a description that itself contains a comma
    ("Gaff tape, spike tape, consumables") keeps both halves.

    Spending on a budget line quotes the line's Request ID where a request
    number would go (``Velcro restock, consumables, (4521)``) and it is
    read off the end the same way (:data:`BUDGET_LINE_IN_MEMO`).
    """
    text = _collapse(text)
    if not text:
        return MemoFields()

    references = funding_request_references(text)
    reference = references[0] if references else ''

    budget_line = ''
    if not reference:
        match = BUDGET_LINE_IN_MEMO.search(text)
        if match is not None:
            budget_line = match.group(1) or match.group(2)
            text = text[:match.start()].rstrip(' ,')

    segments = [s for s in (_without_reference(part) for part in text.split(',')) if s]
    if not segments:
        # A memo that was nothing but a request number. Odd, but it happens,
        # and the number is the useful half anyway.
        return MemoFields(reference=reference, budget_line=budget_line)
    if len(segments) == 1:
        return MemoFields(description=segments[0], reference=reference, budget_line=budget_line)
    return MemoFields(description=', '.join(segments[:-1]), line_hint=segments[-1],
                      reference=reference, budget_line=budget_line)


def memo_fields(txn):
    """
    :func:`parse_memo` applied to the part of a bank line LNL wrote.

    The Journal Line Memo is what somebody typed; ``memo`` is that with
    Workday's header memo concatenated on, which is nobody's sentence and would
    put a stranger's words into the ledger's description column.
    """
    return parse_memo(txn.journal_line_memo or txn.memo)


def suggest_description(txn):
    """
    What LNL said this line was for, in their own words, or ``''``.

    The first field of the memo, which is what the house format puts first:
    "Velcro restock", not "Velcro restock, consumables, (A.27.16)". The routing
    that follows it is about to be recorded in its own columns, and repeating
    it in prose is how a description column stops being read.

    Empty when the memo is empty, deliberately, and callers that need a label
    whatever happens fall back themselves. Reaching for the payee here would
    put "B&H Photo" in a Description column on a row that already says B&H
    Photo, and, worse, would make a blank spare row on the split page look
    like one somebody had filled in.

    Cut to the 255 characters a description holds: a memo can be longer, and
    the entry it is copied onto would be refused.
    """
    return memo_fields(txn).description[:255]


# ---------------------------------------------------------------------------
# Funding requests
# ---------------------------------------------------------------------------

def _named_category(line):
    """ The normalized name of the category a line was awarded for, or ``''``. """
    category = line.lnl_spend_category
    return normalize_term(category.name) if category is not None else ''


#: Words a memo shares with half the lines LNL is ever awarded, so finding one
#: in both says nothing about which line was meant.
FR_LINE_STOPWORDS = frozenset((
    'and', 'for', 'the', 'with', 'from', 'new', 'replacement', 'replacements', 'restock',
    'lnl', 'wpi',
))


def _line_words(text):
    """
    The words in ``text`` worth matching a funding request line on.

    Digits are split off the letters they are written against, so "10ft Truss"
    and "10 foot square truss sticks" share the 10. A number is kept whatever its
    length (it is usually a size, and sizes are what tell two lines of one
    request apart) and a word only from three letters up.
    """
    words = set()
    for word in re.findall(r'[a-z]+|\d+', (text or '').lower()):
        if word.isdigit() or (len(word) >= 3 and word not in FR_LINE_STOPWORDS):
            words.add(word)
    return words


def _same_word(one, other):
    """ Two words, allowing for one being the plural of the other. """
    return (one == other or one + 's' == other or other + 's' == one
            or one + 'es' == other or other + 'es' == one)


def _shared_line_words(fields, line):
    """ The words of ``line``'s name that the memo also uses, sorted. """
    memo = _line_words(' '.join(filter(None, (fields.description, fields.line_hint))))
    return sorted(word for word in _line_words(line.name)
                  if any(_same_word(word, other) for other in memo))


def _line_by_wording(lines, fields):
    """
    The one line whose name the memo's wording leads on, or ``None``.

    The line hint is matched as a whole first, by :func:`match_fr_line`; this
    is for the memo that names its request but not the line, the way nobody
    writes "10ft Truss" twice in one sentence: ``10 foot square truss
    sticks, Truss, F.27.95``. One line has to lead outright: two lines each
    sharing a word is a question, the same as two lines matching the hint.
    """
    scored = sorted(((len(_shared_line_words(fields, line)), line) for line in lines),
                    key=lambda row: row[0], reverse=True)
    if not scored or not scored[0][0]:
        return None
    if len(scored) > 1 and scored[1][0] == scored[0][0]:
        return None
    return scored[0][1]


def chargeable_lines(funding_request):
    """
    The request's lines SGA approved money for: the only ones worth filling
    in. A line waiting for SGA's decision, or turned down at $0, is left out.
    The line pickers still list one, because charging it is a check the
    Treasurer can save past.

    Read through ``.all()``, so a caller that prefetched the lines uses them.
    """
    return [line for line in funding_request.line_items.all() if line.amount_awarded]


def match_fr_line(funding_request, hint, fields=None):
    """
    The line of ``funding_request`` a memo names, or ``None``.

    Tried in descending order of how sure it makes us:

    1. The line's own name, normalized: "Film Rights" for a line called
       ``Film Rights``.
    2. The spend category that line was awarded for, because a memo written as
       ``..., consumables, (A.27.16)`` is naming the category as often as the
       line, and on a well-formed request those are the same thing anyway.
       Only where one line is awarded for it: a film request's lines all are.
    3. One containing the other, which catches "consumables" against a line
       called "Consumable Supplies", but only where exactly one line matches
       that way. Two candidates is not a near miss, it is a question, and
       picking one of them would answer it silently.
    4. The memo's wording, when ``fields`` is given: the one line whose name
       shares the most words with the description and hint together. See
       :func:`_line_by_wording`.

    Only the lines SGA approved money for are looked at
    (:func:`chargeable_lines`). A request with a single one falls through to
    that line whatever the hint said: there is nowhere else the money could
    have come from.
    """
    # ``.all()`` rather than a fresh ``select_related``, so a caller that
    # prefetched the lines (:func:`suggest_funding_request` does, once per
    # row of a queue page) gets to use what it fetched.
    lines = chargeable_lines(funding_request)
    if not lines:
        return None
    if len(lines) == 1:
        return lines[0]

    wanted = normalize_term(hint)
    if wanted:
        # Three separate passes rather than three tests per line, so that the
        # order above is the order that actually decides: a line *named*
        # "Consumables" must beat one only awarded for consumables, whichever
        # of the two the request happens to list first.
        # In each, one line: several of a name, or awarded for one category, is a question.
        named = [line for line in lines if normalize_term(line.name) == wanted]
        if len(named) == 1:
            return named[0]
        awarded = [line for line in lines if _named_category(line) == wanted]
        if len(awarded) == 1:
            return awarded[0]
        loose = [line for line in lines
                 if normalize_term(line.name)
                 and (wanted in normalize_term(line.name)
                      or normalize_term(line.name) in wanted)]
        if len(loose) == 1:
            return loose[0]

    return _line_by_wording(lines, fields) if fields is not None else None


def suggest_funding_request(txn, fields=None):
    """
    The funding request the memo quotes, and the line of it the memo names.

    Workday memos routinely carry the SGA request the spending was approved
    under, and LNL's house format carries the line as well; that is what the
    middle field of ``Velcro restock, consumables, (A.27.16)`` is for. Both are
    the Treasurer's own reference, written down at the time, so reading them
    back is a lookup and not a guess.

    Returns ``(funding_request, line_or_None)``.
    """
    from django.db.models import Prefetch

    from finance.models import FRLineItem, FundingRequest

    fields = memo_fields(txn) if fields is None else fields
    if not fields.reference:
        return None, None

    # The lines come with their awarded spend category attached, because that
    # category is the next question this answers (see
    # :func:`suggest_spend_category`) and fetching it per line would be a
    # query per line per row of the queue.
    found = requests_numbered(fields.reference, queryset=FundingRequest.objects.prefetch_related(
        Prefetch('line_items',
                 queryset=FRLineItem.objects.select_related('lnl_spend_category'))))
    if len(found) != 1:
        # None, or several sharing the number: see requests_numbered.
        return None, None
    funding_request = found[0]
    return funding_request, match_fr_line(funding_request, fields.line_hint, fields)


def near_miss_funding_request(reference, include_closed=False):
    """
    The open request numbered like ``reference`` in every part but the letter.

    SGA numbers each body's requests separately, so A.27.16 and F.27.16 are two
    different requests and nothing here may treat them as one. But a memo whose
    number lnldb lacks, while the same year and number exist under another
    letter, is far more often a typo on one side than a coincidence. So the
    request is offered as a chip, labeled as the question it is, and only a
    person decides which side has the typo. A ``?``
    number is the same question from the other side: SGA left the letter out,
    and either side may since have put one in.

    ``None`` when the reference is not SGA's format, when nothing matches, or
    when two do: two candidates is a question this cannot narrow down. And
    ``None`` when either side has no number (``?.25.X``): a request SGA never
    numbered shares its number with nothing.

    ``include_closed`` looks at closed requests too, which is right for SGA's
    payments: a reimbursement often arrives after a request is closed.
    """
    from django.db.models import Prefetch

    from finance.models import (SGA_REFERENCE, FRLineItem, FundingRequest, reference_key,
                                reference_number)

    match = SGA_REFERENCE.match(normalize_sga_reference(reference))
    number = reference_number(reference)
    if match is None or number is None:
        return None
    # Letters compared by key, so ? and X (both "no letter") are not a
    # disagreement with each other.
    letter, year = reference_key(reference).split('.')[0], match.group(2)

    found = []
    candidates = FundingRequest.objects.all()
    if not include_closed:
        candidates = candidates.filter(closed=False)
    candidates = candidates.prefetch_related(
        Prefetch('line_items',
                 queryset=FRLineItem.objects.select_related('lnl_spend_category')))
    for funding_request in candidates:
        theirs = SGA_REFERENCE.match(normalize_sga_reference(funding_request.reference))
        their_number = reference_number(funding_request.reference)
        if theirs is None or their_number is None:
            continue
        their_letter = reference_key(funding_request.reference).split('.')[0]
        if their_letter != letter and theirs.group(2) == year and their_number == number:
            found.append(funding_request)
    return found[0] if len(found) == 1 else None


def suggest_near_miss_line(reference, funding_request, fields):
    """
    A chip for the line of a request whose letter disagrees with the memo's.

    Never a fill: the memo names a request lnldb does not have, and the request
    offered is a different one that only shares its number. See
    :func:`near_miss_funding_request`.
    """
    if funding_request is None:
        return None
    line = match_fr_line(funding_request, fields.line_hint, fields)
    if line is None:
        return None
    return Suggestion(
        line.pk, MEDIUM,
        'Memo says %s, which lnldb does not have; %s (%s) has the same number. '
        'Check which letter is right' % (reference, funding_request.reference,
                                         funding_request.name),
        line.picker_label, source=GUESS)


def suggest_fr_line(funding_request, line, fields):
    """
    The FR line picker's answer, as a :class:`Suggestion` or ``None``.

    The caption says which way :func:`match_fr_line` found the line, because
    they are not equally sure: the memo naming the line outright is the
    Treasurer's answer read back, while a word the memo shares with the line's
    name is a strong hint among the few lines of one request; filled in, but
    worded as something to check.
    """
    if line is None:
        return None
    reference = funding_request.reference
    if normalize_term(fields.line_hint) == normalize_term(line.name):
        reason = 'Memo quotes %s and names its %s line' % (reference, line.name)
    elif len(chargeable_lines(funding_request)) == 1:
        # Say so; otherwise the caption claims the memo named a line it
        # never did. The request may have other lines SGA hasn't approved,
        # and the memo may have named one of those.
        if len(funding_request.line_items.all()) > 1:
            reason = '%s is the only line of %s SGA has approved' % (line.name, reference)
        else:
            reason = '%s has only the one line' % reference
    elif match_fr_line(funding_request, fields.line_hint) == line:
        reason = 'Memo quotes %s and names "%s"' % (reference, fields.line_hint)
    else:
        return Suggestion(
            line.pk, MEDIUM,
            'Memo quotes %s; "%s" points to its %s line. Check it'
            % (reference, '", "'.join(_shared_line_words(fields, line)), line.name),
            line.picker_label, source=MEMO)
    return Suggestion(line.pk, HIGH, reason, line.picker_label, source=MEMO)


def suggest_fr_request(funding_request, line, fields):
    """
    The funding request box on spending: the request the memo quotes.

    Filled in whenever lnldb holds the request, whether or not the line could
    be worked out too. The number in the memo is the Treasurer's own answer
    about which award paid; which *line* of it is a second question, and not
    being able to answer the second is no reason to hide the answer to the
    first. The queue narrows the line picker to this request's lines, so the
    line left open is a choice among a handful rather than a hunt.
    """
    if funding_request is None:
        return None
    reference = funding_request.reference
    count = len(chargeable_lines(funding_request))
    if line is not None:
        reason = 'Memo quotes %s' % reference
    elif not count and funding_request.line_items.all():
        reason = 'Memo quotes %s, but SGA has approved none of its lines yet' % reference
    elif not count:
        reason = 'Memo quotes %s, which has no lines yet' % reference
    elif fields.line_hint:
        reason = ('Memo quotes %s; "%s" is none of its %s lines, so pick one'
                  % (reference, fields.line_hint, count))
    else:
        reason = 'Memo quotes %s but not which of its %s lines' % (reference, count)
    return Suggestion(funding_request.pk, HIGH, reason,
                      '%s %s' % (reference, funding_request.name), source=MEMO)


# ---------------------------------------------------------------------------
# The year's budget
#
# Spending on a budget line quotes the line's four-digit Request ID where a
# request number would go ("Velcro restock, consumables, (4521)") and from
# FY27 on Workday's Tracking worktag says "SGA Budget" as well. A budget has
# no number of its own: there is one a year, so the line's fiscal year says
# which budget, and the Request ID says which line of it.
# ---------------------------------------------------------------------------

def budget_fund():
    """ The active fund that draws on budgets, or ``None``. """
    return FundSource.objects.filter(draws_on=DrawsOn.BUDGET, is_active=True).first()


def budgets_for_year(fiscal_year):
    """
    The budgets for ``fiscal_year``, open or closed, lines attached.

    Normally one. A year can have two when the Treasurer saved past the check
    (finance.checks), and then nothing here guesses which one a line is for.
    """
    from django.db.models import Prefetch

    from finance.models import FRLineItem, FundingRequest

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


def _is_sga_journal_entry(txn):
    """ A journal entry naming nobody: how SGA moves money in and out of the account. """
    return ((txn.document_type or '').strip().lower() == JOURNAL_ENTRY_DOCUMENT_TYPE
            and not (txn.supplier or txn.employee))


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


# ---------------------------------------------------------------------------
# SGA's own payments
#
# SGA moves money with a journal entry: no supplier, no employee, and a memo
# quoting the request; "F.26.86 Film Posters and Popcorn" coming in as a
# reimbursement, "SGA FR F.25.33 was paid twice" going out when SGA
# takes back a payment it made twice. That shape is what separates SGA paying
# for a request from LNL spending on one: a supplier's credit quotes the request
# too ("Lamp tape, Consumables, (A.27.16)"), and it is a refund.
# ---------------------------------------------------------------------------

#: What :attr:`WorkdayTransaction.document_type` reads for a journal entry.
JOURNAL_ENTRY_DOCUMENT_TYPE = 'journal entry'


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
    from finance.models import FundingRequest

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
        'Memo says %s, which lnldb does not have; %s (%s) has the same number. '
        'Check which letter is right' % (fields.reference, near.reference, near.name),
        near.picker_label, source=GUESS), None, near)


def unknown_request(fields):
    """
    What to pre-fill a new funding request with, for a number lnldb lacks.

    The memo has the number and usually the request's name after it, and the
    number has the fiscal year in it, so most of the form can be filled from
    the line that mentioned it.
    """
    from finance.models import SGA_REFERENCE

    match = SGA_REFERENCE.match(normalize_sga_reference(fields.reference))
    if match is None:
        return None
    return {'reference': normalize_sga_reference(fields.reference),
            'name': fields.description,
            'fiscal_year': 2000 + int(match.group(2))}


# ---------------------------------------------------------------------------
# Where income came from
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Linking an event
# ---------------------------------------------------------------------------

#: How Workday writes an Internal Service Delivery that bills event work.
#: LNL invoices departments (and, before FY27, student orgs) through ISDs, and
#: the memo is written to a house format: the words "Lens and Lights services
#: for" and then the event, spelled the way it is spelled in lnldb because
#: whoever raised the ISD copied it from there. Such as::
#:
#:     Lens and Lights services for Paper Lantern Festival D26
#:     Lens and Lights Services for Live at the Side Window (Apr 27) D26
#:     LNL Services for C26 Chess Social Movies
#:
#: Whoever raises the ISD sometimes skips the preamble and writes the event
#: alone; "Winter Carnival C26", "Drama Club Revue A25". That shape is
#: handled too, but only on a document Workday itself calls an Internal Service
#: Delivery, and only when the name matches an event exactly. See
#: :func:`event_name_from_transaction`.
ISD_MEMO_PREFIX = re.compile(
    r'^\s*(?:lens\s+and\s+lights|lnl|l\s*&\s*l)\s+services?\s+for\s+',
    re.IGNORECASE)

#: What :attr:`WorkdayTransaction.document_type` reads for an ISD.
ISD_DOCUMENT_TYPE = 'internal service delivery'

#: A WPI term code, which the memo carries and the event name does not: the
#: seven-week terms A-E, plus CM for Commencement. It turns up at either end of
#: the name and occasionally in the middle ("QBF E26 Rental"), so it is removed
#: wherever it appears rather than trimmed off one end.
WPI_TERM_CODE = re.compile(r'\b(?:CM|[A-E])\d{2}\b', re.IGNORECASE)


def event_name_from_memo(text):
    """
    The event name a prefixed ISD memo is billing for, or ``''``.

    Only memos in the ISD house format yield anything; see
    :data:`ISD_MEMO_PREFIX`. Everything else (journal entries quoting an SGA
    request, expense lines, prose somebody typed freehand) returns empty.

    Use :func:`event_name_from_transaction` unless you specifically want the
    prefixed form: it also covers the bare-name shape, which needs the document
    type to be safe.
    """
    if not text:
        return ''
    match = ISD_MEMO_PREFIX.match(text)
    if not match:
        return ''
    return _collapse(WPI_TERM_CODE.sub(' ', text[match.end():]))


def event_name_from_transaction(txn):
    """
    The event name a bank line names, in either ISD memo shape, or ``''``.

    Two shapes turn up in practice, and they need different amounts of care:

    1. The house format, ``"Lens and Lights services for <event> <term>"``. The
       preamble is itself the evidence that what follows is an event, so this
       is read off any line that carries it.

    2. The event alone, ``"Winter Carnival C26"``. There is nothing in the text
       to distinguish that from any other short memo: "Lighting console
       software" is the same shape and is not an event, so it is only read
       off a document Workday calls an Internal Service Delivery, which is LNL
       invoicing somebody and is therefore about work LNL did.

    Neither shape is trusted on its own. Both hand back a name that
    :func:`suggest_linked_event` still has to match exactly against the events
    table, and that exact match is what makes shape 2 safe: a memo naming
    software matches no event and fills nothing in.
    """
    return _collapse(WPI_TERM_CODE.sub(' ', _event_text_of_transaction(txn)))


def _event_text_of_transaction(txn):
    """
    The part of a bank line's memo that names an event, term code and all, in
    either shape :func:`event_name_from_transaction` reads, or ``''``. The
    line's own memo when it has one: ``memo`` can have the header's after it.
    """
    memo = txn.journal_line_memo or txn.memo or ''
    match = ISD_MEMO_PREFIX.match(memo)
    if match:
        return memo[match.end():]
    if (txn.document_type or '').strip().lower() != ISD_DOCUMENT_TYPE:
        return ''
    return memo


def event_names_from_transaction(txn):
    """
    Every name a bank line's memo might give its event, as
    :func:`suggest_linked_event` looks them up: as written, then with the term
    code removed. lnldb names some shows with the term and some without
    (``Convocation CM27`` sits beside ``Fall Concert``) so both are tried.
    """
    text = _event_text_of_transaction(txn)
    out = []
    for name in (_collapse(text), _collapse(WPI_TERM_CODE.sub(' ', text))):
        if name and name.lower() not in (n.lower() for n in out):
            out.append(name)
    return out


def suggest_linked_event(txn, candidates=None):
    """
    The event an ISD memo names, matched against lnldb by name.

    The memo is not evidence *about* which event this is; it is somebody
    writing down which event this is, at the time they raised the invoice.
    Matching it is reading their answer, the same as reading a funding request
    number out of an expense memo.

    Matching is exact on the name, case-insensitively. Nothing fuzzy: a filled
    box is the one nobody re-reads, so a near-miss that silently attributes
    thousands of dollars of revenue to the wrong show is far worse than an
    empty box the Treasurer fills in by hand. When the same event name has run
    in several years, the one nearest the accounting date wins and the reason
    names its date so the year can be checked at a glance.

    Returns a :class:`Suggestion` or ``None``.
    """
    from events.models import BaseEvent

    if txn.net_amount <= 0:
        return None

    names = event_names_from_transaction(txn)
    if not names:
        return None

    # A term code in the memo says when the show was, so "Convocation CM27"
    # can't match a show of the same name from another year.
    term = term_window(_event_text_of_transaction(txn), txn.accounting_date)
    # An annual event has one row per year; the name as written is the closer
    # match, and after that the accounting date decides, because an ISD is
    # raised within weeks of the show.
    written = names[0].lower()

    def closest(e):
        return e.event_name.lower() != written, abs((local_day(e.datetime_start) - txn.accounting_date).days)

    matches = candidates.events_named(names, term, closest) if candidates is not None else None
    if matches is None:
        named = Q()
        for name in names:
            named |= Q(event_name__iexact=name)
        events = BaseEvent.objects.filter(named, NOT_OFF, kind__counts_in_stats=True)
        if term:
            events = events.filter(started_between(*term))
        matches = list(events.select_related('billing_org'))
    if not matches:
        return None

    event = min(matches, key=closest)
    return Suggestion(
        event.pk, HIGH,
        'Memo names this event (%s)' % _event_day(event),
        str(event), source=EXPORT)


# -- the bill an ISD pays, by its number ---------------------------------------
#
# When the Treasurer creates an ISD they record the number Workday gives it on
# the bill. The payment that arrives later names the same ISD in its
# Operational Transaction ("Internal Service Delivery: 25000001-ISD") so
# finding the bill it pays is a lookup of the Treasurer's own record, exact in
# a way no reading of the memo can be. It is tried first. The memo's event name
# stays as the fallback, for bills whose ISD number was never recorded.

def isd_number_of(txn):
    """ The ISD number a bank line's Operational Transaction names, or ``''``. """
    if (txn.document_type or '').strip().lower() != ISD_DOCUMENT_TYPE:
        return ''
    number = normalize_isd_number((txn.operational_transaction or '').split(':', 1)[-1])
    return number if ISD_NUMBER_FORMAT.match(number) else ''


def suggest_bill_by_isd(txn, candidates=None):
    """
    The bill a payment settles, found by the ISD number it names, as
    ``{'bill', 'number', 'reason'}``, or ``None``. ``bill`` is a
    :class:`~finance.models.Billing` or a :class:`~finance.models.MultiBilling`.

    When two bills share the number, ``bill`` is ``None`` and ``shared`` lists
    them, so the row can say why nothing is filled in.
    """
    if txn.net_amount <= 0:
        return None
    number = isd_number_of(txn)
    if not number:
        return None
    bills = candidates.bills_numbered(number) if candidates is not None else None
    if bills is None:
        bills = (list(Billing.objects.filter(isd_number=number).select_related('event'))
                 + list(MultiBilling.objects.filter(isd_number=number).prefetch_related('events')))
    if not bills:
        return None
    if len(bills) > 1:
        # Recorded on two bills past the ISD form's check: the number can't
        # say which this pays, so nothing is filled and the row says why.
        return {'bill': None, 'number': number, 'shared': bills, 'reason': ''}
    bill = bills[0]
    kind = 'multi-bill' if isinstance(bill, MultiBilling) else 'bill'
    return {'bill': bill, 'number': number,
            'reason': 'ISD number recorded on the %s (%s)' % (kind, number)}


# -- the same question asked of a cost ----------------------------------------
#
# A sub-rental hired for one show is that show's cost, and the memo usually
# says which show, but not in a house format. Rental invoices are written by
# whoever placed the order, so the event turns up in brackets ("DT projector
# rental (Quilt Show D25)"), as the whole description ("Equipment rental for
# Night of Stars event") or folded into prose ("WPI Paper Lantern Festival
# lighting and sound rental"). The first two can be matched exactly; the third
# can only be guessed at.

#: How far from the accounting date an exactly-named event may sit, when the
#: memo carries no term code to say when it was. Wide, because an invoice can
#: land months after the show, and safe to be wide because the name has to
#: match outright.
EXPENSE_EVENT_LOOKUP_DAYS = 180

#: Roughly when each WPI term runs, as the first and last month of the calendar
#: year its code names: ``D25`` is March to May **2025**, ``A25`` August to
#: October 2025. Used only for a code whose term isn't typed in
#: (:mod:`events.terms`), and for CM, which is no term. The year matters more
#: than the months. The Theatre department
#: bills projector hire in batches, so ``DT projector rental (Quilt Show D25)``
#: arrives in October 2025 for the spring show, and nearest-to-the-charge
#: would pick the *next* spring's Quilt Show instead.
WPI_TERM_MONTHS = {'A': (8, 10), 'B': (10, 12), 'C': (1, 3), 'D': (3, 5), 'E': (5, 8),
                   'CM': (5, 6)}

#: Slack either side of a term, for the shows that straddle a boundary; NSO
#: runs in the week before A-term starts.
WPI_TERM_SLACK_DAYS = 21

#: The window a *guessed* event has to fall in: rentals are invoiced after the
#: show far more often than before it, and a guess needs every narrowing it can
#: get.
EXPENSE_EVENT_GUESS_BEFORE_DAYS = 60
EXPENSE_EVENT_GUESS_AFTER_DAYS = 30

#: Within this fraction of the line, the rentals billed on an event count as
#: the same money; LNL hired the gear and passed its cost straight through.
EXPENSE_EVENT_RENTAL_TOLERANCE = Decimal('0.10')

#: Words a rental memo shares with half the events in lnldb, so finding one in
#: both says nothing about which show it was.
EVENT_NAME_STOPWORDS = frozenset((
    'and', 'for', 'the', 'with', 'from', 'wpi', 'lnl', 'lens', 'lights', 'light',
    'services', 'service', 'rental', 'rentals', 'rent', 'hire', 'equipment', 'gear',
    'lighting', 'sound', 'audio', 'video', 'stage', 'staging', 'projector',
    'projection', 'invoice', 'event', 'events', 'show', 'expenses', 'expense',
))


def _event_day(event):
    """ The day an event started, here rather than in UTC: 9pm is still that day. """
    return date_format(local_day(event.datetime_start), 'M j, Y')


def _event_label(event):
    """ How a suggested event reads on a chip: the name, and when it ran. """
    return '%s · %s' % (event.event_name, _event_day(event))


def term_window(text, day):
    """
    ``(first day, last day)`` of the WPI term a piece of text names, or ``None``.

    The first code for a term within a year of ``day``, the line's own date,
    wins, widened by :data:`WPI_TERM_SLACK_DAYS` on each side. Any further off
    is a product that looks like a code: ``A24`` is a film company and ``E26``
    a lamp. See :data:`WPI_TERM_MONTHS` for why the code is read rather than
    thrown away.
    """
    slack, near = datetime.timedelta(days=WPI_TERM_SLACK_DAYS), datetime.timedelta(days=365)
    for match in WPI_TERM_CODE.finditer(text or ''):
        code = match.group(0).upper()
        letter, year = (code[:2], code[2:]) if code.startswith('CM') else (code[:1], code[1:])
        first, last = _term_days(letter, 2000 + int(year))
        if first - near <= day <= last + near:
            return first - slack, last + slack
    return None


def _term_days(letter, year):
    """
    The first and last day a memo's term code covers: the term's own days
    where it is typed in (a memo's E is E-Term 1 and 2 together), else
    roughly, by :data:`WPI_TERM_MONTHS`.
    """
    letters = ('E1', 'E2') if letter == 'E' else () if letter == 'CM' else (letter,)
    known = [terms.days_of(terms.code_of(each, year)) for each in letters]
    if known and None not in known:
        return known[0][0], known[-1][1]
    first, last = WPI_TERM_MONTHS[letter]
    return (datetime.date(year, first, 1),
            datetime.date(year, last, calendar.monthrange(year, last)[1]))


def event_names_in_expense_memo(txn):
    """
    Every piece of an expense memo that might be an event's name, as written.

    Bracketed segments first, because that is where an event is most often
    parked; then the house-format description; then the memo whole. Each is
    offered with its term code stripped, as :func:`event_name_from_memo` does,
    and as written, because lnldb names some shows with the term and some
    without: ``Winter Talent C26`` sits beside ``Paper Lantern Festival``.
    """
    memo = txn.journal_line_memo or txn.memo or ''
    pieces = re.findall(r'\(([^()]+)\)', memo)
    pieces.append(parse_memo(memo).description)
    pieces.append(memo)
    out = []
    for piece in pieces:
        for name in (_collapse(WPI_TERM_CODE.sub(' ', piece or '')), _collapse(piece)):
            if len(name) >= 3 and name.lower() not in (n.lower() for n in out):
                out.append(name)
    return out


def _distinctive_words(text):
    """
    The words in ``text`` worth matching an event name on.

    A trailing two-digit year comes off ("NSO25" is NSO), term codes go
    entirely, and anything on :data:`EVENT_NAME_STOPWORDS` or shorter than three
    letters is dropped.
    """
    words = set()
    for word in re.findall(r'[a-z0-9]+', WPI_TERM_CODE.sub(' ', text or '').lower()):
        word = re.sub(r'^([a-z]+)\d{2}$', r'\1', word)
        if len(word) >= 3 and word not in EVENT_NAME_STOPWORDS:
            words.add(word)
    return words


def _rentals_total(event):
    """ What the event billed its client for hired-in gear, before LNL's fee. """
    return sum((money(rental.totalcost) for rental in event.rentals.all()), ZERO)


def suggest_expense_event(txn, spend_category=None, candidates=None):
    """
    The event a cost was incurred for, when the memo says so.

    Two answers, and they are not the same kind of thing:

    * **An exact name.** A bracketed segment, the description, or the memo
      whole matching an event's name outright, case-insensitively, with or without
      the term code. That is somebody writing down which show the money was for,
      so it fills the box in, the same as an ISD memo does for revenue.
    * **A resemblance.** On a line that looks like an event cost (filed to the
      pass-through category, or a memo that says "rental") the events either
      side of the date whose names share a distinctive word with the memo. One
      chip at most, and only when one event leads outright: several guesses are
      a puzzle rather than a shortcut. An event that billed its client for
      hired-in gear scores higher, and higher again when that gear was billed
      at about this price, because a pass-through is exactly that.

    ``spend_category`` is the category suggestion already worked out for this
    line, if any; it decides whether guessing is worth doing at all.

    Returns a :class:`Suggestion` or ``None``.
    """
    from events.models import BaseEvent

    from finance.models import event_passthrough_category

    if txn.net_amount >= 0:
        return None

    memo = txn.journal_line_memo or txn.memo or ''
    # A term code in the memo says when the show was, which beats any window
    # drawn round the date the money moved. See WPI_TERM_MONTHS.
    term = term_window(memo, txn.accounting_date)

    names = event_names_in_expense_memo(txn)
    if names:
        reach = datetime.timedelta(days=EXPENSE_EVENT_LOOKUP_DAYS)
        days = term or (txn.accounting_date - reach, txn.accounting_date + reach)

        def closest(e):
            return abs((local_day(e.datetime_start) - txn.accounting_date).days)

        matches = candidates.events_named(names, days, closest) if candidates is not None else None
        if matches is None:
            named = Q()
            for name in names:
                named |= Q(event_name__iexact=name)
            matches = list(BaseEvent.objects.filter(named, started_between(*days), NOT_OFF,
                                                    kind__counts_in_stats=True))
        if matches:
            event = min(matches, key=closest)
            return Suggestion(
                event.pk, HIGH,
                'Memo names this event (%s)' % _event_day(event),
                _event_label(event), source=MEMO)

    passthrough = event_passthrough_category()
    looks_like_event_cost = (
        'rental' in memo.lower()
        or (passthrough is not None and spend_category is not None
            and spend_category.value == passthrough.pk))
    wanted = _distinctive_words(memo)
    if not looks_like_event_cost or not wanted:
        return None

    window = term or (
        txn.accounting_date - datetime.timedelta(days=EXPENSE_EVENT_GUESS_BEFORE_DAYS),
        txn.accounting_date + datetime.timedelta(days=EXPENSE_EVENT_GUESS_AFTER_DAYS))
    if candidates is not None:
        running = candidates.events_between(window)
    else:
        running = (BaseEvent.objects
                   .filter(started_between(*window), NOT_OFF, kind__counts_in_stats=True)
                   .prefetch_related('rentals'))

    cost = -money(txn.net_amount)
    scored = []
    for event in running:
        shared = wanted & _distinctive_words(event.event_name)
        if not shared:
            continue
        score = Decimal(len(shared))
        billed = _rentals_total(event)
        if billed:
            score += Decimal('0.5')
            if abs(billed - cost) <= cost * EXPENSE_EVENT_RENTAL_TOLERANCE:
                score += 1
        distance = abs((local_day(event.datetime_start) - txn.accounting_date).days)
        scored.append((score, -distance, event, shared))
    if not scored:
        return None

    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    best = scored[0]
    # A tie on the evidence is a question, not an answer. Being nearer in date
    # is not evidence of which show it was, so it orders the list but never
    # breaks a tie on its own.
    if len(scored) > 1 and scored[1][0] == best[0]:
        return None

    score, _, event, shared = best
    return Suggestion(
        event.pk, MEDIUM,
        'Memo shares "%s" with this event (%s). Check it'
        % ('", "'.join(sorted(shared)), _event_day(event)),
        _event_label(event), source=GUESS)


# ---------------------------------------------------------------------------
# Refunds
#
# Workday does not say a line is a refund. What it does is emit the reversal
# the same way it emitted the charge (same memo, same spend category, same
# payee) with the sign turned round, and that is a good deal more than a
# resemblance: it is the original line, quoted back.
# ---------------------------------------------------------------------------

def _payee_of(txn):
    """ Who a bank line actually names, or ``''`` where it names nobody. """
    return (txn.supplier or txn.employee or '').strip().lower()


def _payees_agree(one, other):
    """
    Whether two bank lines name the same counterparty.

    An Internal Service Delivery names neither side (both are WPI) so a
    line with no payee at all does not disagree with anything. Its memo is
    carrying the identity instead, and the memo has already had to match
    exactly to get this far.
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
    The purchase a credit gives back, when the export quotes it back to us.

    A reversal in Workday is the original line re-emitted with the sign turned
    round: the same Journal Line Memo, the same Workday spend category, the
    same supplier, the same amount. Four fields agreeing exactly is not a
    resemblance between two purchases, it is one purchase described twice.

    So this fills the box in, and the row says what it matched on. Two things
    it will not do:

    * fill it in on a partial agreement: a credit for part of an order, a
      restocking fee, a vendor who bills the same wording every month at a
      different price. Only a person can tell which purchase those belong to,
      and filing a refund against the wrong one quietly hands the money back
      to a funding request line nobody spent it from;
    * fill it in when *two* earlier purchases reverse this line equally well,
      which happens when LNL buys the same thing twice. Nothing distinguishes
      them, so choosing one would be answering a question rather than reading
      an answer, and if the two were charged to different awards, the wrong
      one gets its money back.

    The picker (:func:`suggest_refund_targets`) is still there for both.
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
    from finance.models import ParsedTransaction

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
    second pool is a genuine shortlist rather than an answer (a partial
    credit or a restocking fee has nothing in it that identifies which purchase
    it belongs to) so it is offered and never applied.
    """
    from finance.models import ParsedTransaction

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


# ---------------------------------------------------------------------------
# A page of lines at once
# ---------------------------------------------------------------------------

def _same_to_the_database(stored, asked):
    """
    Whether the database's ``iexact`` holds ``stored`` equal to ``asked``:
    ``None`` when only it can say. Every database holds a text equal to
    itself, and two of plain letters that differ by more than their capitals
    apart. The rest is each one's own to say: MySQL takes an accent for the
    same letter where SQLite does not, and a collation can be set to tell a
    capital from a small letter.
    """
    if stored == asked:
        return True
    if stored.isascii() and asked.isascii() and stored.lower() != asked.lower():
        return False
    return None


class Candidates:
    """
    What the suggesters look up for a page of bank lines, read once for the
    page. Alone, each line asks which events its memo names, which bills have
    its ISD number or its amount and which purchases it reverses: four or five
    queries a line, nearly all of which find nothing.

    Each answer is the one the line's own query gives. Where that can't be
    said without asking (a name that differs from an event's only by its
    capitals or has a letter outside ASCII, two events equally near, a number
    on two bills) the answer is ``None`` and the
    suggester asks for itself, so the database's own rules and order decide
    as they would alone. A line that isn't one of ``transactions`` is asked
    for by itself too.
    """

    #: Names in one query: each is a comparison, and SQLite reads no more than 1,000 joined by OR.
    NAMES_A_QUERY = 200

    def __init__(self, transactions):
        self.transactions = list(transactions)
        self._between = {}

    @cached_property
    def _names(self):
        """ Every event name a line's memo might hold, as the suggesters read them. """
        names = set()
        for txn in self.transactions:
            names.update(event_names_from_transaction(txn) if txn.net_amount > 0 else
                         event_names_in_expense_memo(txn) if txn.net_amount < 0 else ())
        return names

    @cached_property
    def _named(self):
        """ The events any of those names is the name of, whenever they ran. """
        from events.models import BaseEvent

        names, found = sorted(self._names), {}
        for start in range(0, len(names), self.NAMES_A_QUERY):
            named = Q()
            for name in names[start:start + self.NAMES_A_QUERY]:
                named |= Q(event_name__iexact=name)
            for event in (BaseEvent.objects.filter(named, NOT_OFF, kind__counts_in_stats=True)
                          .select_related('billing_org')):
                found[event.pk] = event
        return list(found.values())

    def events_named(self, names, days, closest):
        """
        The events one of ``names`` is the name of, case aside, that started
        in ``days`` (a first and last day, or ``None`` for any day), or
        ``None`` to ask the database: for a name it has not looked up, one
        only the database can compare, or two events ``closest`` ranks the
        same, which its order would settle.
        """
        if not self._names.issuperset(names):
            return None
        first, last = (midnight(days[0]), day_end(days[1])) if days else (None, None)
        found = []
        for event in self._named:
            same = [_same_to_the_database(event.event_name, name) for name in names]
            if True not in same:
                if None in same:
                    return None
                continue
            if days is None or (event.datetime_start is not None and first <= event.datetime_start < last):
                found.append(event)
        ranks = sorted(closest(event) for event in found)
        return None if len(ranks) > 1 and ranks[0] == ranks[1] else found

    def events_between(self, days):
        """ The events that started in ``days`` with their hired gear, read once for each stretch of days. """
        from events.models import BaseEvent

        if days not in self._between:
            self._between[days] = list(
                BaseEvent.objects.filter(started_between(*days), NOT_OFF, kind__counts_in_stats=True)
                .prefetch_related('rentals'))
        return self._between[days]

    @cached_property
    def _numbered(self):
        """ ``{ISD number: [bill or multi-bill]}`` for the numbers the lines name, or ``None`` when one can't be placed. """
        bills = {isd_number_of(txn): [] for txn in self.transactions if txn.net_amount > 0}
        bills.pop('', None)
        if bills:
            for bill in (*Billing.objects.filter(isd_number__in=list(bills)).select_related('event'),
                         *MultiBilling.objects.filter(isd_number__in=list(bills)).prefetch_related('events')):
                if bill.isd_number not in bills:
                    # Equal to the database and not here (MySQL sets a trailing space aside).
                    return None
                bills[bill.isd_number].append(bill)
        return bills

    def bills_numbered(self, number):
        """ The one bill with this ISD number, or none, as a list; ``None`` to ask the database, as for two. """
        bills = (self._numbered or {}).get(number)
        return None if bills is None or len(bills) > 1 else bills

    @cached_property
    def _multibills(self):
        amounts = {money(txn.net_amount) for txn in self.transactions if txn.net_amount > 0}
        return list(MultiBilling.objects.filter(amount__in=amounts).prefetch_related('events')) if amounts else []

    def multibills_for(self, amount):
        """ Every multi-bill for exactly ``amount``, with its events. """
        if not any(money(txn.net_amount) == amount for txn in self.transactions):
            return list(MultiBilling.objects.filter(amount=amount).prefetch_related('events'))
        return [bill for bill in self._multibills if money(bill.amount) == amount]

    @cached_property
    def _reversed(self):
        """ The uncredited entries whose line has the memo of one of these credits and the amount of one, newest first. """
        from finance.models import ParsedTransaction

        memos = {(txn.memo or '').strip() for txn in self.transactions if txn.net_amount > 0} - {''}
        if not memos:
            return []
        same = Q()
        for memo in sorted(memos):
            same |= Q(parent_transaction__memo__iexact=memo)
        amounts = {-money(txn.net_amount) for txn in self.transactions if txn.net_amount > 0}
        return list(_uncredited(ParsedTransaction.objects
                                .filter(same, parent_transaction__isnull=False, amount__in=amounts)
                                .select_related('parent_transaction').order_by('-effective_date', '-pk')))

    def reversals_of(self, txn, memo):
        """
        The entries :func:`_exact_reversals` reads for a credit with this
        memo, newest first, or ``None`` to ask the database.
        """
        if not any(txn is each for each in self.transactions):
            return None
        first, last = _refund_range(txn)
        amount, found = -money(txn.net_amount), []
        for entry in self._reversed:
            same = _same_to_the_database(entry.parent_transaction.memo, memo)
            if same is None:
                return None
            if (same and money(entry.amount) == amount and first <= entry.effective_date <= last
                    and entry.parent_transaction_id != txn.pk):
                found.append(entry)
        return found


# ---------------------------------------------------------------------------
# The whole answer for one line
# ---------------------------------------------------------------------------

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
    is_isd = (txn.document_type or '').strip().lower() == ISD_DOCUMENT_TYPE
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


def _needs_event(spend_category, linked_event):
    """
    Whether a cost is filed as passed through to an event without naming one.

    The pass-through category exists to say "this was one show's cost", so a
    line headed there with no event filled in is a line whose most useful
    answer is still missing, and the event P&L cannot see it.
    """
    from finance.models import event_passthrough_category

    passthrough = event_passthrough_category()
    if passthrough is None or spend_category is None:
        return False
    if spend_category.value != passthrough.pk:
        return False
    return linked_event is None or not linked_event.is_lookup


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


# ---------------------------------------------------------------------------
# Matching an encumbrance to the bank line that finally settles it
# ---------------------------------------------------------------------------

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
    from finance.models import ParsedTransaction, TransactionStatus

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
