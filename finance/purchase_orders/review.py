"""
Working out what an upload would encumber or change (:func:`build_review`):
new lines, encumbrances made by hand that a PO line replaces, and lines
already encumbered that have to keep in step.
"""
import datetime
import re
from collections import OrderedDict, defaultdict
from decimal import Decimal

from django.db.models import Q, Sum

from finance.activity import _allocate
from finance.models import (ZERO, Encumbrance, FiscalYearClose, FRLineItem, FundSource, ParsedTransaction,
                            PurchaseOrderLine, TransactionStatus, dollars, fiscal_year_for, line_charge_problem, money,
                            normalize_term)
from finance.purchase_orders.ledger import charged, encumbrance_date, ledger_charges
from finance.purchase_orders.proposals import (ADOPT, CHANGED, CREDITED, NEEDS_YOU, NEW, RELEASE, Adjustment,
                                               ProposalGroup, ProposalRow, Review)
from finance.suggestions import (FR_LINE_STOPWORDS, HIGH, KEPT, Suggestion, _line_words, _same_word,
                                 active_suggestion_rules, suggest_all)


#: How close a hand-made encumbrance's amount must be to a PO's to replace it.
ADOPT_TOLERANCE = Decimal('0.25')

#: Words too common in memos and descriptions to say two of them are the same order.
COMMON_WORDS = FR_LINE_STOPWORDS | frozenset((
    'order', 'orders', 'maintenance', 'repair', 'consumables', 'legacy',
    'equipment', 'rental', 'rentals', 'shipping', 'misc', 'parts', 'supplies', 'case', 'cases',
))


def _key(*parts):
    """ A form prefix from ``parts``: letters, digits and hyphens only. """
    return re.sub(r'[^A-Za-z0-9]+', '-', '-'.join(str(part) for part in parts)).strip('-').lower()


def _existing_lines(po_file):
    """ ``{key: saved PurchaseOrderLine}`` for the lines of this file already on record. """
    out = {}
    numbers = list(po_file.orders)
    for line in (PurchaseOrderLine.objects.filter(purchase_order__number__in=numbers)
                 .select_related('purchase_order')):
        out[(line.purchase_order.number, line.line_number)] = line
    return out


def _charged_and_credited(line):
    """
    Invoiced at some point but nothing invoiced now, and still open: the
    supplier's invoices were credited back, and Workday kept the line. The
    report can't say whether the order was canceled or will be billed again.
    """
    return bool(line.invoices) and not money(line.invoiced) and money(line.workday_remaining) > 0


def _words(text):
    """
    The words worth comparing in ``text``: the words the queue matches an SGA
    line's name on (:func:`finance.suggestions._line_words`), less ones every
    order shares, and each pair of neighboring words joined, so "Roadcases"
    meets "Road Cases".
    """
    tokens = re.findall(r'[a-z]+|\d+', (text or '').lower())
    words = {word for word in _line_words(text) if word not in COMMON_WORDS}
    words.update(one + two for one, two in zip(tokens, tokens[1:]) if one not in COMMON_WORDS)
    return words


def _shares_a_word(text, candidates):
    mine = _words(text)
    return any(_same_word(word, other) for word in mine for other in candidates)


def _hand_text(entry):
    header = entry.encumbrance.description if entry.encumbrance_id else ''
    return ' '.join(filter(None, (header, entry.description, entry.audit_explanation)))


def _brand(supplier):
    """
    The word a supplier goes by: its first that isn't a common word or a single
    letter ("B&H", "Amazon", "Home" of "The Home Depot") or ``''``.
    """
    for word in re.findall(r'[a-z0-9&]+', (supplier or '').lower()):
        if len(word) > 1 and word not in COMMON_WORDS:
            return word
    return ''


def _names_the_order(entry, lines):
    """
    Whether a hand-made encumbrance line says it is for these PO lines: it names
    the supplier (:func:`_brand`) or the PO's number, shares a distinctive word
    with a memo or item, or is charged to the SGA line a memo names. ``lines``
    is ``[(PurchaseOrderLine, suggestions)]``.
    """
    order = lines[0][0].purchase_order
    text = _hand_text(entry)
    tokens = re.findall(r'[a-z0-9&]+', text.lower())
    digits = re.sub(r'\D', '', order.number)
    if digits and digits in re.sub(r'\D', ' ', text).split():
        return True
    brand = _brand(order.supplier)
    if brand and brand in tokens:
        return True
    for line, suggestions in lines:
        if _shares_a_word(text, _words(' '.join((line.memo, line.item)))):
            return True
        target = suggestions.get('fr_line_target')
        if entry.fr_line_target_id and target is not None and target.value == entry.fr_line_target_id:
            return True
    return False


def twin_encumbrance(description, total):
    """
    An encumbrance still waiting for its charge that a new one looks like: it
    holds the same ``total``, and the two share a distinctive word (in the
    description, a line's or the supplier's name) or the PO's number, or are
    called the same. A small number both mention, such as a size or a year, is
    nothing alike. ``None`` when there isn't one.
    """
    total = -abs(total)
    half = Decimal('0.005')  # SQLite adds amounts up as floats
    open_now = (Encumbrance.objects
                .annotate(held=Sum('lines__amount', filter=Q(lines__parent_transaction__isnull=True)))
                .filter(held__range=(total - half, total + half)).select_related('purchase_order').prefetch_related('lines'))
    called = normalize_term(description)
    numbers = set(re.findall(r'\d{5,}', description))
    for held in open_now:
        order = held.purchase_order
        text = ' '.join([held.description, *(line.description for line in held.lines.all()),
                         *([order.supplier, order.number] if order else ())])
        if (normalize_term(held.description) == called
                or _shares_a_word(description, {word for word in _words(text) if not word.isdigit()})
                or numbers.intersection(re.findall(r'\d{5,}', text))):
            return held
    return None


def _close(amount, target):
    target = abs(money(target))
    return bool(target) and abs(abs(money(amount)) - target) <= target * ADOPT_TOLERANCE


def _adoptions(open_lines, amounts, suggestions, exclude=()):
    """
    ``[(hand-made line, [PO line keys], ambiguous)]``: each hand-made open
    encumbrance line that looks like some of this upload's open PO lines.
    ``open_lines``, ``amounts`` and ``suggestions`` are all keyed by PO line key;
    hand-made lines whose pk is in ``exclude`` are left out.

    A line is compared with each PO line on its own, the lines of one PO that
    go to the same fund, and every open line of one PO; its amount must be
    within :data:`ADOPT_TOLERANCE` of their goods or of what is to be
    encumbered, and it must name the order (:func:`_names_the_order`). Closer
    amounts win, then a single PO line over several. Each PO line is taken once.
    """
    by_order = defaultdict(list)
    for key, line in open_lines.items():
        by_order[line.purchase_order.number].append(key)

    candidate_sets = []
    for number, keys in by_order.items():
        for key in keys:
            candidate_sets.append((key,))
        by_fund = defaultdict(list)
        for key in keys:
            fund = suggestions[key].get('fund_source')
            by_fund[fund.value if fund is not None else None].append(key)
        for group in by_fund.values():
            if len(group) > 1:
                candidate_sets.append(tuple(group))
        if len(keys) > 1 and tuple(keys) not in candidate_sets:
            candidate_sets.append(tuple(keys))

    hand_lines = list(ParsedTransaction.objects
                      .filter(parent_transaction__isnull=True, status=TransactionStatus.PENDING,
                              amount__lt=0, po_line__isnull=True, encumbrance__isnull=False)
                      .exclude(pk__in=list(exclude))
                      .select_related('encumbrance', 'fund_source', 'fr_line_target__funding_request')
                      .order_by('pk'))

    scored = []
    for entry in hand_lines:
        options = []
        for keys in candidate_sets:
            lines = [open_lines[key] for key in keys]
            goods = sum((money(line.extended) for line in lines), ZERO)
            owed = sum((amounts[key] for key in keys), ZERO)
            if not (_close(entry.amount, goods) or _close(entry.amount, owed)):
                continue
            if not _names_the_order(entry, [(open_lines[key], suggestions[key]) for key in keys]):
                continue
            gap = min(abs(abs(money(entry.amount)) - goods), abs(abs(money(entry.amount)) - owed))
            options.append(((gap / max(goods, owed, Decimal('0.01')), len(keys)), keys))
        options.sort(key=lambda option: option[0])
        if options:
            scored.append((entry, options))

    # The best fits claim their lines first.
    scored.sort(key=lambda item: item[1][0][0])
    taken = set()
    out = []
    for entry, options in scored:
        free = [option for option in options if not taken.intersection(option[1])]
        if not free:
            continue
        best = free[0]
        ambiguous = len(free) > 1 and free[1][0] == best[0]
        taken.update(best[1])
        out.append((entry, list(best[1]), ambiguous))
    return out


def _kept_suggestions(entry):
    """
    A hand-made encumbrance line's own routing, as suggestions that fill the
    boxes in and say where they came from: the Treasurer's encumbrance beats
    the memo.
    """
    reason = 'Your encumbrance “%s”' % (entry.encumbrance.description if entry.encumbrance_id
                                        else entry.description)
    out = {}
    pairs = (('fund_source', entry.fund_source), ('spend_category', entry.lnl_spend_category),
             ('fr_line_target', entry.fr_line_target), ('linked_event', entry.linked_event))
    for key, value in pairs:
        if value is not None:
            out[key] = Suggestion(value.pk, HIGH, reason, str(value), source=KEPT)
    if entry.fr_line_target is not None:
        request = entry.fr_line_target.funding_request
        out['fr_request'] = Suggestion(request.pk, HIGH, reason, str(request), source=KEPT)
    return out


def _line_left(line_pk, cache):
    """ What an SGA line has left, or ``None`` while it is pending SGA approval. """
    if line_pk not in cache:
        line = FRLineItem.objects.select_related('funding_request').filter(pk=line_pk).first()
        cache[line_pk] = (line, line.remaining if line is not None else None)
    return cache[line_pk]


def waiting_in_queue(transactions):
    """
    What a PO line's imported but unsettled journal lines will still do to its
    SGA line once settled: a credit gives money back (+), a charge uses it (-).
    """
    return sum((money(txn.unallocated_amount) for txn in transactions), ZERO)


def _over_warning(sga_line_pk, needed, cache, waiting=ZERO):
    """
    A warning when encumbering ``needed`` more on an SGA line (a funding
    request's or a budget's) takes it past what it has left, or ``''``.

    The encumbrance stays on that line either way. Running short is the
    Treasurer's to resolve, and nothing is ever moved to another fund to make
    it fit. ``waiting`` (see :func:`waiting_in_queue`) is counted as if already
    settled, so a credit still in the queue doesn't read as a shortfall.
    Proposals on one line share ``cache``, so two PO lines on it add up.
    """
    sga_line, left = _line_left(sga_line_pk, cache)
    if sga_line is None or left is None:
        return ''
    have = money(left) + money(waiting)
    cache[sga_line_pk] = (sga_line, have - money(needed))
    if money(needed) <= have:
        return ''
    queue = ''
    if waiting:
        queue = (", counting %s %s for this PO line still waiting in the queue"
                 % (dollars(abs(waiting)), "of credits" if waiting > 0 else "of charges"))
    if have > 0:
        situation = ("%s has %s left%s, so this goes %s over it"
                     % (sga_line.label, dollars(have), queue, dollars(money(needed) - have)))
    else:
        situation = "%s has nothing left%s, so all of this goes over it" % (sga_line.label, queue)
    return ("%s. It is still encumbered there: if SGA won't pay all of it, change the line or "
            "charge part of it elsewhere." % situation)


def _fund_named_in(memo):
    """
    The fund a memo names in words ("Workbox, Cases, Legacy") or ``None``.
    The suggestions don't read this (only a request number decides the fund
    from a memo), so it is only used to point out a disagreement.
    """
    segments = {normalize_term(part) for part in re.split(r'[,()]', memo or '') if part.strip()}
    for source in FundSource.objects.active():
        names = {normalize_term(source.name), normalize_term(source.slug)}
        names.update(normalize_term(value) for value in (source.workday_tracking_values or '').split(','))
        if segments & (names - {''}):
            return source
    return None


def _fund_note(po_line, suggestions):
    """
    Says so when the fund filled in disagrees with Workday's Tracking or with a
    fund the memo names in words, so the Treasurer looks before ticking.
    """
    from finance.models import fund_source_for_tracking
    fund = suggestions.get('fund_source')
    if fund is None:
        return ''
    chosen = FundSource.objects.filter(pk=fund.value).first()
    named = _fund_named_in(po_line.memo)
    if named is not None and named.pk != fund.value:
        return ("The memo says %s, but %s is filled in (%s). Check which is right."
                % (named, chosen, fund.reason))
    tracking = po_line.worktag('tracking')
    tracked = fund_source_for_tracking(tracking) if tracking else None
    if tracked is not None and tracked.pk != fund.value:
        return ("Workday's Tracking says %s; %s is filled in from the memo, which wins. Check which "
                "is right." % (tracking, chosen))
    return ''


def _not_offered(sga_line, day):
    """
    Why the review's form can't fill ``sga_line`` in for an encumbrance dated
    ``day``, or ``''``. The form offers only the open lines of that day's year
    (:meth:`finance.forms.BaseAllocationForm._offer_lines`), so the box would
    render empty, and saving it would be refused.
    """
    from finance.forms import open_fr_lines
    year = fiscal_year_for(day)
    # Approved lines only: the review applies a page at a time, with no Save
    # anyway, so a line SGA approved nothing on waits under Needs you.
    if (open_fr_lines().chargeable()
            .filter(pk=sga_line.pk, funding_request__fiscal_year=year).exists()):
        return ''
    request = sga_line.funding_request
    if request.fiscal_year != year:
        closed = (" (FY%s is closed, so the encumbrance is dated %s)"
                  % (str(request.fiscal_year)[-2:], "%s %s, %s" % (day.strftime('%b'), day.day, day.year))
                  if FiscalYearClose.objects.filter(fiscal_year=request.fiscal_year).exists() else '')
        return ("The memo names %s, an FY%s line, but the encumbrance is in FY%s%s. Pick the SGA "
                "line, ticking Other year if it is right." % (sga_line.label, str(request.fiscal_year)[-2:],
                                                              str(year)[-2:], closed))
    return ("The memo names %s, which can't be charged now: its request is closed, or SGA approved "
            "nothing on it. Pick the SGA line." % sga_line.label)


def _needs_you(po_line, suggestions, day=None):
    """
    Why lnldb can't fill a line in well enough to tick it, or ``''``: what
    saving it as filled in would be refused for, said before anyone clicks.

    :param day: the day its encumbrance is dated (:func:`encumbrance_date`)
    """
    if po_line.matched_partition_code is None:
        return ("Its Student Organization (%s) is neither account lnldb knows."
                % (po_line.partition_worktag or "blank"))
    if suggestions.get('warning'):
        return suggestions['warning']
    fund = suggestions.get('fund_source')
    if fund is None or not fund.is_lookup:
        return "Nothing in the memo or Workday's worktags says which fund it comes out of."
    target = suggestions.get('fr_line_target')
    sga_line = (FRLineItem.objects.filter(pk=target.value).first()
                if target is not None and target.is_lookup else None)
    problem = line_charge_problem(FundSource.objects.filter(pk=fund.value).first(), sga_line)
    if problem:
        return problem
    if sga_line is not None:
        problem = _not_offered(sga_line, day or encumbrance_date(po_line.purchase_order))
        if problem:
            return problem
    category = suggestions.get('spend_category')
    if category is None or not category.is_lookup:
        return "Nothing in the memo or Workday's worktags says which spend category it is."
    return ''


def _spread(entries, total):
    """
    ``[Adjustment]`` giving ``entries`` (one PO line's open encumbrance
    lines) ``total`` between them, each in proportion to what it holds now,
    so a line split two thirds SGA stays two thirds SGA. The shares add up
    to ``total`` exactly. When none holds anything, the last takes it all.
    """
    held = [abs(money(entry.amount)) for entry in entries]
    weights = held if any(held) else [ZERO] * (len(held) - 1) + [Decimal(1)]
    return [Adjustment(entry, old, share)
            for entry, old, share in zip(entries, held, _allocate(money(total), weights))]


def _step_group(kind, key, line, adjustments, ticked=True):
    group = ProposalGroup(kind, _key('c' if kind == CHANGED else 'r', key[0], key[1]), [line],
                          ticked=ticked)
    group.adjustments = adjustments
    return group


def ordered_before_cut(po_line):
    """
    What a saved PO line is encumbered for: its obligation, or what that was
    before a cut in Workday that hasn't been made here (``last_obligation``).
    """
    return max(money(po_line.obligation), money(po_line.last_obligation))


def _keep_in_step(review, key, line, saved, entries, transactions, left_cache):
    """
    What an upload does about a PO line that already has money encumbered:
    a group under *Changed in Workday* or *Finished*, or ``None`` with the
    line counted as needing nothing.

    A cut left unticked, or skipped, is offered again by the next upload, no
    longer ticked: leaving it was somebody's answer. ``last_obligation`` is
    what the line was encumbered for until the cut is made (:func:`apply_review`).

    Hand edits stand. The encumbrance changes only when Workday's own figure for
    the line changed since the last upload (by the same amount, so whatever
    the Treasurer did to it is kept) or when the ledger shows it short: less
    held than is still to be charged, which a credit settled without going back
    on the encumbrance leaves behind. While a charge for the line is still
    waiting in the queue, the ledger's figure isn't judged at all: the charge
    will draw from the encumbrance when it is matched, and until then the line
    looks charged twice.

    :param saved: the line as the last upload recorded it
    :param entries: its open encumbrance lines, oldest first
    :param transactions: the journal lines charged to it (:func:`ledger_charges`)
    """
    order = line.purchase_order
    held = sum((abs(money(entry.amount)) for entry in entries), ZERO)
    waiting = any(money(txn.unallocated_amount) for txn in transactions)
    obligation = money(line.obligation)
    spent = charged(transactions)
    still_to_come = obligation - spent

    if order.is_finished:
        if waiting:
            review.waiting_to_match += 1
            return None
        group = _step_group(RELEASE, key, line, _spread(entries, ZERO))
        group.notes.append("%s is %s in Workday, so the %s still encumbered will never be charged."
                           % (order.number, order.status, dollars(held)))
        return group

    previous = ordered_before_cut(saved)
    left = previous != money(saved.obligation) and obligation < previous
    if left and waiting:
        # As below: the charge draws on what is encumbered first, and then the cut can be judged.
        review.cuts[key] = previous
        review.already_encumbered += 1
        return None
    if left and (still_to_come <= 0 or held <= still_to_come):
        # Made by hand since, or charged past: what is left to say is the ledger's, below.
        left, previous = False, money(saved.obligation)
    if previous != obligation:
        becomes = held + (obligation - previous)
        note = "Workday changed the line from %s to %s%s" % (
            dollars(previous), dollars(obligation), '' if left else " since the last upload")
        if not waiting and still_to_come <= 0:
            # The ledger already has all of the smaller order, or more.
            becomes = ZERO
        elif not waiting and becomes < still_to_come:
            becomes = still_to_come
        if becomes <= 0:
            group = _step_group(RELEASE, key, line, _spread(entries, ZERO))
            review.cuts[key] = previous
            group.notes.append(note + ", which leaves nothing to encumber.")
            return group
        if becomes == held:
            review.already_encumbered += 1
            return None
        if becomes < held:
            review.cuts[key] = previous
        group = _step_group(CHANGED, key, line, _spread(entries, becomes), ticked=not left)
        group.notes.append("%s, so what is encumbered changes from %s to %s."
                           % (note, dollars(held), dollars(becomes)))
        if left:
            group.warnings.append("Not ticked: this cut was left out when it was last offered.")
        return _with_over_warnings(group, transactions, left_cache)

    if waiting:
        review.already_encumbered += 1
        return None

    if still_to_come <= 0:
        if still_to_come < 0:
            text = ("The ledger has charged the line %s more than ordered (%s of %s)"
                    % (dollars(-still_to_come), dollars(spent), dollars(obligation)))
        else:
            text = "The ledger has charged the line in full (%s)" % dollars(spent)
        remaining = money(line.workday_remaining)
        group = _step_group(RELEASE, key, line, _spread(entries, ZERO), ticked=remaining <= 0)
        group.notes.append("%s, so the %s still encumbered would count it twice."
                           % (text, dollars(held)))
        if remaining > 0:
            group.warnings.append("Workday still shows %s to be charged on it, so it isn't ticked. "
                                  "Check in Workday before releasing it." % dollars(remaining))
        return group

    if held < still_to_come:
        group = _step_group(CHANGED, key, line, _spread(entries, still_to_come))
        group.notes.append(
            "lnldb holds %s for it, but %s is still to be charged: %s ordered, less %s charged in "
            "the ledger. A credit settled without going back on the encumbrance, or a charge matched "
            "to another encumbrance, leaves it short. If you lowered it on purpose, untick it."
            % (dollars(held), dollars(still_to_come), dollars(obligation), dollars(spent)))
        return _with_over_warnings(group, transactions, left_cache)

    review.already_encumbered += 1
    return None


def _with_over_warnings(group, transactions, left_cache):
    """ Warns, as for a new line, when encumbering more takes an SGA line past what it has left. """
    for adjustment in group.adjustments:
        entry = adjustment.entry
        if adjustment.difference > 0 and entry.fr_line_target_id:
            over = _over_warning(entry.fr_line_target_id, adjustment.difference, left_cache,
                                 waiting_in_queue(transactions))
            if over:
                group.warnings.append(over)
    return group


def _open_po_entries(saved_lines):
    """ ``{po_line pk: [open encumbrance line]}`` for saved PO lines, oldest first. """
    out = defaultdict(list)
    for entry in (ParsedTransaction.objects
                  .filter(parent_transaction__isnull=True, status=TransactionStatus.PENDING,
                          po_line__in=list(saved_lines))
                  .select_related('encumbrance', 'fund_source', 'lnl_spend_category',
                                  'fr_line_target__funding_request')
                  .order_by('pk')):
        out[entry.po_line_id].append(entry)
    return out


def missing_orders(po_file):
    """
    ``[(PurchaseOrder, encumbered, Encumbrance id)]``: purchase orders with money
    still encumbered that this report doesn't list. The report should be the
    whole fiscal year, so one missing usually means it was run with other filters.
    A line gone from an order it does list is named by itself, as a
    ``PurchaseOrderLine``.
    """
    held = OrderedDict()
    for entry in (ParsedTransaction.objects
                  .filter(parent_transaction__isnull=True, status=TransactionStatus.PENDING,
                          po_line__isnull=False)
                  .select_related('po_line__purchase_order')
                  .order_by('po_line__purchase_order__number', 'pk')):
        order = entry.po_line.purchase_order
        if (order.number, entry.po_line.line_number) in po_file.lines:
            continue
        gone = entry.po_line if order.number in po_file.orders else order
        held.setdefault(gone, [gone, ZERO, entry.encumbrance_id])[1] += abs(money(entry.amount))
    return [tuple(values) for values in held.values()]


def _charged_already(done_lines, charges, exclude):
    """
    *Finished* groups, not ticked, for hand-made encumbrance lines that look
    like a PO line the ledger has charged and that nothing more will be charged
    on: the double count that settling the charge the ordinary way leaves.

    It is the same resemblance that proposes a hand-made encumbrance for
    replacement (:func:`_adoptions`), so it is only a resemblance: the line is
    named and left unticked. A line logged after the last charge arrived is
    left out, since that is more likely the next order of the same thing, and
    so is a PO line with a charge still waiting in the queue, which may yet be
    matched to the encumbrance.

    :param done_lines: ``{key: PurchaseOrderLine}``
    """
    done_lines = OrderedDict((key, line) for key, line in done_lines.items()
                             if not any(money(txn.unallocated_amount) for txn in charges.get(key, [])))
    if not done_lines:
        return []
    spent = {key: charged(charges.get(key, [])) for key in done_lines}
    out = []
    for entry, keys, ambiguous in _adoptions(done_lines, spent, {key: {} for key in done_lines},
                                             exclude=exclude):
        transactions = [txn for key in keys for txn in charges.get(key, [])]
        last = max(txn.accounting_date for txn in transactions)
        if entry.effective_date > last:
            continue
        lines = [done_lines[key] for key in keys]
        group = _step_group(RELEASE, ('h', entry.pk), lines[0],
                            [Adjustment(entry, abs(money(entry.amount)), ZERO)], ticked=False)
        group.po_lines = lines
        held = dollars(abs(money(entry.amount)))
        group.notes.append(
            "Your encumbrance “%s” (%s) looks like %s, which the ledger has charged %s (%s). If it "
            "is the same purchase, it is counted twice: release it."
            % (entry.encumbrance.description, held,
               "this order line" if len(lines) == 1 else "these order lines",
               dollars(sum((spent[key] for key in keys), ZERO)),
               ", ".join(sorted({txn.reference for txn in transactions}))))
        group.warnings.append("Not ticked: lnldb can only tell from the description and amount. "
                              "Tick it if it is the same purchase.")
        out.append(group)
    return out


def _adoption_group(entry, owed, ambiguous, transactions, left_cache):
    """
    The group that offers to take over ``entry``, an encumbrance made by hand,
    with the PO lines it looks like: ``owed`` is ``[(PO line, amount)]``. Not
    ticked when it is ``ambiguous``: as much like other lines of the upload.
    """
    lines = [line for line, _ in owed]
    group = ProposalGroup(ADOPT, _key('h', entry.pk), lines, ticked=not ambiguous, replaces=entry)
    kept = _kept_suggestions(entry)
    initial = {'project_tag': entry.project_tag_id, 'is_projection': entry.is_projection}
    for index, (line, amount) in enumerate(owed):
        group.rows.append(ProposalRow('%s-%s' % (group.key, index), line, amount, kept, initial))
    difference = group.total - abs(money(entry.amount))
    if difference:
        extras = sum((line.extras for line in lines), ZERO)
        group.notes.append(
            "Your encumbrance holds %s; the PO's line%s come%s to %s%s."
            % (dollars(abs(money(entry.amount))), 's' if len(lines) > 1 else '',
               '' if len(lines) > 1 else 's', dollars(group.total),
               ", %s of it freight, tax and other charges" % dollars(extras)
               if any(line.extras for line in lines) else ''))
    if ambiguous:
        group.warnings.append("It looks just as much like other lines of this upload, so it "
                              "isn't ticked. Check it is the right order before applying.")
    if entry.fr_line_target_id:
        # The line already counts what was encumbered by hand; only the
        # difference is new.
        over = _over_warning(entry.fr_line_target_id, difference, left_cache, waiting_in_queue(transactions))
        if over:
            group.warnings.append(over)
    return group


def _new_group(key, line, owed, suggestions, day, transactions, left_cache):
    """
    The group that proposes a new encumbrance of ``owed`` for one PO line,
    dated ``day``: under *Needs you*, and not ticked, when its memo doesn't
    say enough to fill it in.
    """
    problem = _needs_you(line, suggestions, day)
    group = ProposalGroup(NEEDS_YOU if problem else NEW, _key('l', key[0], key[1]), [line],
                          ticked=not problem)
    group.warnings.extend(said for said in (problem, _fund_note(line, suggestions)) if said)
    if owed < money(line.obligation):
        group.notes.append("%s of the line is already charged in the ledger, so only the %s "
                           "still to come is encumbered."
                           % (dollars(money(line.obligation) - owed), dollars(owed)))
    target = suggestions.get('fr_line_target')
    if target is not None and target.is_lookup:
        over = _over_warning(target.value, owed, left_cache, waiting_in_queue(transactions))
        if over:
            group.warnings.append(over)
    group.rows = [ProposalRow(group.key + '-0', line, owed, suggestions)]
    return group


def build_review(po_file):
    """
    Work out what an upload proposes, without writing anything.

    Every open PO line still owed money is either already encumbered (left
    alone, changed or released), charged and credited back, taken over by a hand-made encumbrance that
    looks like it, or proposed new: under *Needs you* when its memo doesn't
    say enough to fill it in.
    """
    review = Review(po_file)
    existing = _existing_lines(po_file)
    charges = ledger_charges(po_file.lines)
    rules = active_suggestion_rules()
    encumbered = _open_po_entries(existing.values())
    review.missing = missing_orders(po_file)
    left_cache = {}

    open_lines = OrderedDict()
    amounts = {}
    credited = []
    # Lines nothing more will be charged on, that the ledger has charged: a
    # hand-made encumbrance that looks like one of them is probably counted twice.
    done_lines = OrderedDict()
    for key, line in po_file.lines.items():
        saved = existing.get(key)
        if saved is not None and encumbered.get(saved.pk):
            group = _keep_in_step(review, key, line, saved, encumbered[saved.pk],
                                  charges.get(key, []), left_cache)
            if group is not None:
                review.groups.append(group)
            continue
        # Only what reached the ledger counts: an invoice Workday lists but never
        # posted (a wrong shipment's, say) changes nothing, and an invoice and
        # the credit that undoes it cancel out however many times it happens.
        spent = charged(charges.get(key, []))
        if line.purchase_order.is_finished:
            review.on_finished_orders += 1
            if spent > 0:
                done_lines[key] = line
            continue
        owed = money(line.obligation) - spent
        if owed <= 0 and spent > 0:
            done_lines[key] = line
        if owed < 0:
            review.over_charged.append((line, -owed))
            continue
        if owed == 0:
            review.charged_in_full += 1
            continue
        amounts[key] = owed
        if _charged_and_credited(line):
            credited.append(key)
        else:
            open_lines[key] = line

    # Keyed by the line's key: an unsaved model instance can't be a dict key.
    suggestions = {key: suggest_all(po_file.lines[key], rules=rules) for key in list(open_lines) + credited}

    taken, adopted = set(), set()
    for entry, keys, ambiguous in _adoptions(open_lines, amounts, suggestions):
        owed = [(open_lines[key], amounts[key]) for key in keys]
        transactions = [txn for key in keys for txn in charges.get(key, [])]
        review.groups.append(_adoption_group(entry, owed, ambiguous, transactions, left_cache))
        taken.update(keys)
        adopted.add(entry.pk)

    review.groups.extend(_charged_already(done_lines, charges, adopted))

    dates = {}
    for key, line in open_lines.items():
        if key in taken:
            continue
        order = line.purchase_order
        if order.number not in dates:
            dates[order.number] = encumbrance_date(order)
        review.groups.append(_new_group(key, line, amounts[key], suggestions[key], dates[order.number],
                                        charges.get(key, []), left_cache))

    for key in credited:
        line = po_file.lines[key]
        group = ProposalGroup(CREDITED, _key('l', key[0], key[1]), [line], ticked=False)
        group.rows = [ProposalRow(group.key + '-0', line, amounts[key], suggestions[key])]
        review.groups.append(group)

    # Grouped by order on the page, oldest first, then by line.
    review.groups.sort(key=lambda group: (group.order.document_date or datetime.date.min,
                                          group.order.number, group.po_lines[0].line_number))
    return review
