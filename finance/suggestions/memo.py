"""
Reading the Workday memo: the request number, the line and the description
the Treasurer wrote into it.

The single richest thing in a Workday export, because LNL writes it rather
than Workday. Everything here is about getting the three fields back out of
it without ever insisting they are there.
"""
import re

from finance.models import FundingRequest, reference_key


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
