"""
The funding request and FR line a memo names, and the request offered when
only another letter has the memo's number.
"""
import re

from django.db.models import Prefetch

from finance.models import (SGA_REFERENCE, FRLineItem, FundingRequest, normalize_sga_reference, normalize_term,
                            reference_key, reference_number)
from finance.suggestions.basics import GUESS, HIGH, MEDIUM, MEMO, Suggestion
from finance.suggestions.memo import memo_fields, requests_numbered


def _named_category(line):
    """ The normalized name of the category a line was awarded for, or ``''``. """
    category = line.lnl_spend_category
    return normalize_term(category.name) if category is not None else ''


#: Words in nearly every memo, line, order and event name, so matching on one says nothing. The lists of words skipped
#: below start from it. They stay in code, not the admin: they tune how matching works, and nobody running the club
#: would edit them (the maintainer, 2026-12-28).
FILLER_WORDS = frozenset(('and', 'for', 'the', 'with', 'from', 'lnl', 'wpi'))

#: Words a memo shares with half the lines LNL is ever awarded, so finding one
#: in both says nothing about which line was meant.
FR_LINE_STOPWORDS = FILLER_WORDS | {'new', 'replacement', 'replacements', 'restock'}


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


#: The caption on a request, or its line, offered because it shares the
#: memo's number under another letter: the memo's number, then the request's
#: number and name.
NEAR_MISS_REASON = ('Memo says %s, which lnldb does not have; %s (%s) has the same number. '
                    'Check which letter is right')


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
        NEAR_MISS_REASON % (reference, funding_request.reference, funding_request.name),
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
