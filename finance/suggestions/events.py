"""
The event a line belongs to: the bill its ISD number names, the event its
memo names, and the show a rental or other cost was for.
"""
import calendar
import datetime
import re
from decimal import Decimal

from django.db.models import Q
from django.utils.formats import date_format

from events import terms
from events.states import NOT_OFF
from finance.models import (ISD_NUMBER_FORMAT, ZERO, Billing, MultiBilling, event_passthrough_category, local_day,
                            money, normalize_isd_number, started_between)

from finance.suggestions.basics import EXPORT, GUESS, HIGH, MEDIUM, MEMO, Suggestion, document_type_of
from finance.suggestions.funding import FILLER_WORDS
from finance.suggestions.memo import _collapse, parse_memo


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
    if document_type_of(txn) != ISD_DOCUMENT_TYPE:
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
    if document_type_of(txn) != ISD_DOCUMENT_TYPE:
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
EVENT_NAME_STOPWORDS = FILLER_WORDS | frozenset((
    'lens', 'lights', 'light',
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


def _needs_event(spend_category, linked_event):
    """
    Whether a cost is filed as passed through to an event without naming one.

    The pass-through category exists to say "this was one show's cost", so a
    line headed there with no event filled in is a line whose most useful
    answer is still missing, and the event P&L cannot see it.
    """
    passthrough = event_passthrough_category()
    if passthrough is None or spend_category is None:
        return False
    if spend_category.value != passthrough.pk:
        return False
    return linked_event is None or not linked_event.is_lookup
