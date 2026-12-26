"""
The *Queue* tab, where bank lines become ledger entries.

This is the busiest module in the app because it owns the whole intake path:
uploading a Workday export, confirming it, settling a line (singly or in
bulk), undoing that, logging an encumbrance and settling it
against the line that arrives, checking what a Purchase Order Status report
would encumber, and a JSON view of one line's suggestions.
What settling does to an encumbrance is in :mod:`finance.encumbrances`.
Uploads are two-step by design: the file is parsed and staged first so the
confirmation page can report an exact row count before anything is written.
"""
from decimal import Decimal

import reversion
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils.formats import date_format
from django.views.decorators.http import require_POST

from finance.billing import (bill_closed, bill_covered, bills_paid_from, mark_paid_on_settling, payment_offer,
                             unpay_uncovered)
from finance.calculators import latest_bill
from finance.filters import back_to, filter_context, get_filter_state
from finance.checks import (OverrideForm, acknowledge, checks_payload, note_override, overrides_for,
                            record_overrides, saved_past, stopped_page, take_checks, trip, unique_checks)
from finance.encumbrances import (charged_to, credit_spent_since, draw_from_encumbrance, draw_message, draw_po_line,
                                  draw_whole_encumbrance, guarding_match, keep_po_line, po_draw_message,
                                  total_drawn, whole_draw_message, withdraw_entry)
from finance.forms import (BulkEncumbranceForm, BulkReconcileForm, EncumbranceForm,
                           EncumbranceLineFormSet, POEncumbranceLineForm, ReconcileForm,
                           WorkdayCSVUploadForm, cross_year_problem, rows_and_blank, share_row_choices,
                           unname_receipt)
from finance.importers import (PURCHASE_ORDERS, ImportError_, discard_staged, export_kind,
                               import_workday_export, purge_stale_staged, read_staged, stage_upload)
from finance.locks import lock_books, locks_books
from finance.models import (ZERO, Billing, Encumbrance, FundingRequest, FundTransfer,
                            MultiBilling, ParsedTransaction, TransactionStatus, WorkdayTransaction,
                            dollars, fiscal_year_for, money)
from finance.purchase_orders import (POLineIndex, apply_review, build_review, encumbrance_date,
                                     give_back_to_encumbrance, obligations_check, open_po_lines,
                                     po_line_description, read_purchase_orders, twin_encumbrance, workday_status)
from finance.suggestions import (SUGGESTED_FIELDS, Candidates, active_suggestion_rules, encumbrance_match_options,
                                 open_encumbrances, suggest_all, suggest_description, suggest_refund_targets)
from finance.views.shared import EDIT_BOOKS, SETTLE_BOOKS, name_a_few, say_form_errors, say_refused
from helpers.util import row_id, row_ids

#: Where a staged upload's details live between the two halves of an import.
#: The session, not a hidden form field, so a token cannot be replayed by
#: anyone but the person who uploaded the file.
STAGED_SESSION_KEY = 'finance_staged_import'

#: The same for a Purchase Order Status report waiting for its review page.
PO_STAGED_SESSION_KEY = 'finance_staged_purchase_orders'

#: Lines to settle on one page of the queue.
QUEUE_PAGE = 25
#: How many of an import's problem rows the banner after it names. The rest are counted.
BANNER_ERRORS = 10
#: How many problem rows, and how many lines resembling one already in the
#: ledger, a confirmation or review page lists, and how many look-alikes the
#: banner names. Fewer than the banner's errors: the page is read before
#: anything is saved, and the file can still be fixed and uploaded again.
LISTED = 5
#: The rows of a file shown on its confirmation page, and the unmapped Workday categories a banner names.
PREVIEW_ROWS = 8


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def queue(request):
    """
    The *Queue* tab: every bank line still to settle.

    Upload zone on top, then a vertical list of imported-but-unreconciled bank
    lines, each with a routing form whose fields are chosen by the sign of the
    transaction.
    """
    state = get_filter_state(request)
    upload_form = WorkdayCSVUploadForm()
    can_edit = request.user.has_perm('finance.edit_subledger')
    # Marking a bill paid is billing, so the box is only offered to whoever can bill.
    can_bill = can_edit and request.user.has_perm('events.bill_event')

    unreconciled = list(
        state.apply_to_workday(WorkdayTransaction.objects.unreconciled())
        .order_by('-accounting_date', '-pk'))

    paginator = Paginator(unreconciled, QUEUE_PAGE)
    page = paginator.get_page(request.GET.get('page'))

    # Loaded once for the whole page rather than per row.
    rules = active_suggestion_rules()
    # Every PO line once, so each bill finds its PO line without a query.
    po_index = POLineIndex()
    pending, offered = open_encumbrances(), {}
    # What the page's memos, ISD numbers and amounts could be about, read once and not for each line.
    candidates = Candidates(page.object_list)

    rows = []
    filled = 0
    for txn in page.object_list:
        # Worked out once and handed to the form, which fills in the answers
        # that came straight out of the export and leaves the guesses as chips.
        suggestions = suggest_all(txn, rules=rules, candidates=candidates)
        form = ReconcileForm(parent_transaction=txn, prefix='txn%s' % txn.pk,
                             suggestions=suggestions, offered=offered)
        filled += len(form.autofilled)
        # Only ever a shortlist to choose from.
        encumbrances = encumbrance_match_options(txn, pending)
        # A bill the purchase order report puts on a PO line offers that line's
        # encumbrance first, chosen when the match is exact.
        po_match = po_index.match(txn) if txn.net_amount < 0 else None
        if po_match is not None and po_match.open_lines:
            encumbrances = [po_match.option(txn)] + [
                option for option in encumbrances if option['value'] not in po_match.line_values]
        else:
            po_match = None
        # Everything in the window is offered; only a candidate of roughly the
        # right size earns the warning on the row itself.
        close_encumbrance = any(option['close'] for option in encumbrances)
        # Its entries add up and wait to be settled, so the row has nothing to fill in or match.
        ready = txn.slice_count > 0 and txn.is_fully_allocated

        rows.append({
            'txn': txn,
            'form': form,
            'suggestions': suggestions,
            'encumbrances': encumbrances,
            # Still said on a row that is ready: settling its entries beside an open encumbrance counts the purchase twice.
            'close_encumbrance': close_encumbrance,
            'po_match': po_match,
            # Settling it the ordinary way would count the purchase twice.
            'guarded': po_match is not None and po_match.guards,
            'is_revenue': txn.net_amount > 0,
            'partially_allocated': txn.slice_count > 0,
            'ready': ready,
            'bill_offer': _bill_offer(txn, suggestions) if can_bill and txn.net_amount > 0 else None,
            # A cost filed as passed through to a show without saying which
            # show; see finance.suggestions._needs_event.
            'needs_event': suggestions.get('needs_event', False),
            # The seldom-used fields are folded away so a row reads as two
            # boxes and a button. Unfolded again for the lines that actually
            # have something in there: an event we found, a cost that still
            # needs its event, a partition that is not the ordinary one, or a
            # crossing that has to be explained.
            'expanded': bool(txn.crossing_requires_reason
                             or txn.defaults_to_projection
                             or (txn.net_amount < 0
                                 and (form.autofilled.get('linked_event')
                                      or suggestions.get('linked_event')
                                      or suggestions.get('needs_event')
                                      # SGA taking money back is answered in
                                      # the folded half.
                                      or suggestions.get('sga_return')))),
        })
    share_row_choices([row['form'] for row in rows])

    context = {
        'h2': "Queue",
        'upload_form': upload_form,
        'rows': rows,
        'page_obj': page,
        'queue_count': paginator.count,
        # The same figure as the dashboard's; see the note in views/dashboard.py.
        'queue_total': sum((abs(t.net_amount) for t in unreconciled), Decimal('0.00')),
        'autofilled_count': filled,
        'can_import': request.user.has_perm('finance.import_workdaytransaction'),
        'import_open': request.GET.get('import') == '1',
        'can_edit': can_edit,
        # A memo quoting a request lnldb lacks offers to add it, pre-filled.
        'can_add_request': request.user.has_perm('finance.manage_fundingrequest'),
        'bulk_reconcile_form': BulkReconcileForm() if can_edit else None,
        # Every open encumbrance, not the per-row shortlist: a bulk draw spans
        # several lines, so no single line's ranking applies to it.
        'bulk_encumbrance_form': BulkEncumbranceForm() if can_edit else None,
        # Every bill in the queue, not only this page's, that the report puts
        # exactly on a PO line with money encumbered: one click matches them all.
        'po_ready': _ready_for_their_orders(unreconciled, po_index) if can_edit else [],
        # That table links to a row only when the row is on this page.
        'on_this_page': {row['txn'].pk for row in rows},
    }
    context.update(filter_context(request))
    return render(request, 'finance/queue.html', context)


def _ready_for_their_orders(transactions, index):
    """
    ``[(txn, POMatch)]``: the bills ``index`` puts exactly on a PO line that has
    money encumbered, oldest first; what *Match & settle all* would match.
    """
    ready = []
    for txn in transactions:
        if txn.net_amount >= 0 or not txn.unallocated_amount:
            continue
        match = index.match(txn)
        if match is not None and match.guards:
            ready.append((txn, match))
    ready.sort(key=lambda pair: (pair[0].accounting_date, pair[0].pk))
    return ready


def _wants_json(request):
    """ Whether the queue page's script sent this, to settle one row without reloading. """
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


def _back_to_queue(request):
    return HttpResponseRedirect(back_to(request, reverse('finance:queue')))


def _refuse_line(request, txn, message, status):
    """ Say why one bank line was left as it was: beside its row, or as a banner without JavaScript. """
    if _wants_json(request):
        return JsonResponse({'ok': False, 'reference': txn.reference, 'message': message}, status=status)
    messages.error(request, message)
    return _back_to_queue(request)


def _report_import(request, result, dry_run=False):
    """ Turn an :class:`ImportResult` into the banner messages for the queue. """
    if dry_run:
        messages.info(request, "Preview only: nothing was saved. %s" % result.summary())
    elif result.created_count:
        messages.success(request, result.summary())
    else:
        messages.info(request, result.summary())

    if result.duplicate_count and not result.created_count:
        messages.info(request, "Every line in that file had already been imported.")

    for row in result.errors[:BANNER_ERRORS]:
        messages.warning(request, "Line %s: %s" % (row.line_number, row.message))
    if result.error_count > BANNER_ERRORS:
        messages.warning(request, "...and %s more problem rows." % (result.error_count - BANNER_ERRORS))

    # Louder than an error would be wrong (these rows are fine as far as the
    # ledger can tell) but quieter than this is how a double-counted line got
    # all the way to a reconciled entry without anyone seeing it.
    suspects = result.suspects
    for row in suspects[:LISTED]:
        messages.warning(request, "Line %s: %s" % (row.line_number, row.warning))
    if len(suspects) > LISTED:
        messages.warning(request, "...and %s more line(s) resembling something already in "
                                  "the ledger." % (len(suspects) - LISTED))

    # A Workday spend category nothing maps is a category the Treasurer will
    # pick by hand on every line that carries it. One admin row ends that.
    unmapped = result.unmapped_spend_categories()
    if unmapped:
        messages.warning(
            request,
            "No spend category rule covers %s. Add one under Spend Category Suggestion "
            "Rules in the admin and those lines will fill themselves in: %s"
            % ("these Workday categories" if len(unmapped) > 1 else "this Workday category",
               name_a_few(("%s (%s line%s)" % (name, count, '' if count == 1 else 's')
                           for name, count in unmapped), PREVIEW_ROWS)))

    if result.unmapped_headers:
        messages.info(
            request, "Unrecognized columns were stored as worktags: %s"
            % ", ".join(h.replace('_', ' ').title() for h in result.unmapped_headers))


def _clear_staged(request):
    """ Drop whatever upload was waiting for confirmation, file and all. """
    staged = request.session.pop(STAGED_SESSION_KEY, None)
    if staged:
        discard_staged(staged.get('token'))
    return staged


def _clear_staged_orders(request):
    """ Drop a purchase order report waiting for its review page, file and all. """
    staged = request.session.pop(PO_STAGED_SESSION_KEY, None)
    if staged:
        discard_staged(staged.get('token'))
    return staged


def _after_import(request):
    """
    Where an upload goes once its journal half is done: the purchase order
    review when a report came with it, else the queue.
    """
    if request.session.get(PO_STAGED_SESSION_KEY):
        return HttpResponseRedirect(reverse('finance:po-review'))
    return HttpResponseRedirect(reverse('finance:queue'))


def _sort_uploads(request, files):
    """
    ``(journal file, purchase order report)`` out of what was chosen, either
    ``None``, or ``None`` after saying why the choice can't be used: a file
    neither export, or two of one kind. A single file whose header names
    neither is taken as a journal export, whose importer then says what it
    expected; one of several is named, so it isn't counted as a second journal.
    """
    journal = orders = None
    for upload_file in files:
        try:
            kind = export_kind(upload_file, upload_file.name)
        except ImportError_ as exc:
            messages.error(request, "%s: %s" % (upload_file.name, exc))
            return None
        if kind is None and len(files) > 1:
            messages.error(request, "%s is neither a journal export nor a purchase order report."
                                    % upload_file.name)
            return None
        if kind == PURCHASE_ORDERS:
            if orders is not None:
                messages.error(request, "Those are two purchase order reports. Upload one at a time.")
                return None
            orders = upload_file
        else:
            if journal is not None:
                messages.error(request, "Those are two journal exports. Upload one at a time.")
                return None
            journal = upload_file
    return journal, orders


@login_required
@permission_required(('finance.view_subledger', 'finance.import_workdaytransaction'), raise_exception=True)
@require_POST
def upload(request):
    """
    First half of an import: parse the file and ask before writing anything.

    An import is the one action on this page that is awkward to walk back:
    every line it creates lands in the queue as work somebody now has to do,
    and undoing it means removing them one at a time, each from its own page. It also happens
    once a month, from a file exported by a system nobody here controls, and
    the two ways it goes wrong are picking last month's export and picking a
    file that is not an export at all. Both are obvious the moment you see a
    count of new lines, and invisible before it.

    So nothing is written here. The file is parsed with ``dry_run``, staged in
    the file store, and its counts are put in front of the Treasurer;
    :func:`upload_confirm` runs the real import against the same bytes.

    Workday's Purchase Order Status report can come with it, or on its own. It
    is staged too and reviewed on its own page (:func:`po_review`), after the
    journal is imported, so what it encumbers nets off the newest charges. That
    page writes encumbrances, so a report also needs ``edit_subledger``: without
    it the whole upload is refused here, journal and all, rather than staged
    for a page that would answer 403.
    """
    form = WorkdayCSVUploadForm(request.POST, request.FILES)
    redirect_to = reverse('finance:queue')

    if not form.is_valid():
        say_form_errors(request, form)
        return HttpResponseRedirect(redirect_to)

    dry_run = form.cleaned_data.get('dry_run')

    # A second upload replaces the first rather than leaving it on disk.
    _clear_staged(request)
    _clear_staged_orders(request)
    purge_stale_staged()

    sorted_files = _sort_uploads(request, form.cleaned_data['csv_file'])
    if sorted_files is None:
        return HttpResponseRedirect(redirect_to)
    upload_file, orders = sorted_files

    if orders is not None and not request.user.has_perm('finance.edit_subledger'):
        # Its review page writes encumbrances, which needs that permission too.
        messages.error(request, "%s is a purchase order report. Encumbering from it needs "
                                "permission to edit the ledger, which your account doesn't have%s."
                                % (orders.name, ", so nothing was imported: upload the journal "
                                                "export on its own" if upload_file is not None else ''))
        return HttpResponseRedirect(redirect_to)

    if orders is not None:
        # Read now, so a report that can't be read says so before anything else.
        try:
            read_purchase_orders(orders, orders.name)
        except ImportError_ as exc:
            messages.error(request, "%s: %s" % (orders.name, exc))
            return HttpResponseRedirect(redirect_to)
        request.session[PO_STAGED_SESSION_KEY] = {
            'token': stage_upload(orders),
            'filename': orders.name,
        }
        if upload_file is None:
            # The review page is the preview: nothing is written until it is applied.
            return HttpResponseRedirect(reverse('finance:po-review'))

    try:
        result = import_workday_export(upload_file, user=request.user,
                                       filename=upload_file.name, dry_run=True)
    except ImportError_ as exc:
        _clear_staged_orders(request)
        messages.error(request, str(exc))
        return HttpResponseRedirect(redirect_to)

    # "Preview only" is already an explicit request to look and not touch, so
    # asking "are you sure?" about it would be asking the same question twice.
    if dry_run:
        _report_import(request, result, dry_run=True)
        return _after_import(request)

    # Nothing to confirm: with no new lines the button does nothing either way,
    # and a confirmation screen offering to add zero rows is just a detour.
    if not result.created_count:
        _report_import(request, result)
        return _after_import(request)

    token = stage_upload(upload_file)
    request.session[STAGED_SESSION_KEY] = {
        'token': token,
        'filename': upload_file.name,
    }

    # An export older than everything on file moves the books back. What was
    # entered for the old start (the opening split, and what SGA owed on each
    # request then) is only right for that day, so the page names it. It is
    # not changed here: the Treasurer decides once the older lines are settled.
    moved = result.new_books_start
    context = {
        'h2': "Confirm import",
        'filename': upload_file.name,
        'created_count': result.created_count,
        'books_start': result.books_start,
        'new_books_start': moved,
        'opening_splits': (FundTransfer.objects.filter(kind=FundTransfer.OPENING).count()
                           if moved else 0),
        'owed_at_start': (list(FundingRequest.objects.exclude(owed_at_books_start=0)
                               .order_by('reference'))
                          if moved else []),
        'duplicate_count': result.duplicate_count,
        'error_count': result.error_count,
        'errors': result.errors[:LISTED],
        'more_errors': max(0, result.error_count - LISTED),
        'suspects': result.suspects[:LISTED],
        'suspect_count': len(result.suspects),
        'more_suspects': max(0, len(result.suspects) - LISTED),
        # Enough of the file to recognize it as the right one, without
        # reprinting a 200-line export on a confirmation screen.
        'preview_rows': [r.preview for r in result.created[:PREVIEW_ROWS]],
        'preview_more': max(0, result.created_count - PREVIEW_ROWS),
        'net_total': sum((r.preview.get('net_amount') or Decimal('0.00')
                          for r in result.created), Decimal('0.00')),
        'orders_filename': (request.session.get(PO_STAGED_SESSION_KEY) or {}).get('filename'),
    }
    context.update(filter_context(request))
    return render(request, 'finance/import_confirm.html', context)


@login_required
@permission_required(('finance.view_subledger', 'finance.import_workdaytransaction'), raise_exception=True)
@require_POST
def upload_confirm(request):
    """ Second half of an import: the Treasurer said yes, so write the rows. """
    redirect_to = reverse('finance:queue')
    staged = request.session.get(STAGED_SESSION_KEY) or {}

    if request.POST.get('cancel'):
        _clear_staged(request)
        _clear_staged_orders(request)
        messages.info(request, "Import canceled. Nothing was added.")
        return HttpResponseRedirect(redirect_to)

    handle = read_staged(staged.get('token'))
    if handle is None:
        # Staged files expire, and a confirmation left open overnight is
        # exactly the one that should not quietly import itself in the morning.
        _clear_staged(request)
        _clear_staged_orders(request)
        messages.error(request, "That upload is no longer waiting to be imported. "
                                "Upload the file again.")
        return HttpResponseRedirect(redirect_to)

    try:
        with transaction.atomic():
            result = import_workday_export(handle, user=request.user,
                                           filename=staged.get('filename', ''))
    except ImportError_ as exc:
        _clear_staged(request)
        _clear_staged_orders(request)
        messages.error(request, str(exc))
        return HttpResponseRedirect(redirect_to)
    except IntegrityError:
        # Both clicks numbered the same lines and this one lost. The other one's lines are in.
        messages.error(request, "This file was being imported in another window or by a second click, so "
                                "nothing was added twice.")
        return HttpResponseRedirect(redirect_to)

    _clear_staged(request)
    _report_import(request, result)
    return _after_import(request)


def _po_row_form(row, data, dates, offered=None):
    """ The form for one encumbrance line a purchase order upload proposes. """
    order = row.po_line.purchase_order
    if order.number not in dates:
        dates[order.number] = encumbrance_date(order)
    description = po_line_description(row.po_line)
    return POEncumbranceLineForm(
        data, prefix=row.prefix, po_line=row.po_line, suggestions=row.suggestions,
        initial=dict(row.initial, amount=row.amount, description=description), offered=offered,
        encumbrance_date=dates[order.number], encumbrance_description=order.encumbrance_name)


@login_required
@permission_required(EDIT_BOOKS + ('finance.import_workdaytransaction',), raise_exception=True)
def po_review(request):
    """
    What an uploaded Purchase Order Status report would encumber, to check and apply.

    Read again from the staged file on every visit, so the page always reflects
    the ledger as it is now: a line settled in another tab since is no longer
    proposed. Nothing is written until the Treasurer applies it: then the report
    is recorded and the ticked groups' encumbrances are written, in one go. See
    :mod:`finance.purchase_orders`.

    Posting the same page twice writes it once: the second post waits for the
    first (:mod:`finance.locks`), then finds nothing left to propose. Should
    two still create the same new purchase order, the second's
    ``IntegrityError`` is caught here, has written nothing, and sends the
    Treasurer back to the page rebuilt.
    """
    redirect_to = reverse('finance:queue')
    staged = request.session.get(PO_STAGED_SESSION_KEY) or {}

    if request.method == 'POST' and request.POST.get('cancel'):
        _clear_staged_orders(request)
        messages.info(request, "Nothing was encumbered.")
        return HttpResponseRedirect(redirect_to)

    handle = read_staged(staged.get('token'))
    if handle is None:
        _clear_staged_orders(request)
        messages.error(request, "That purchase order report is no longer waiting to be reviewed. "
                                "Upload it again.")
        return HttpResponseRedirect(redirect_to)

    try:
        po_file = read_purchase_orders(handle, staged.get('filename', ''))
    except ImportError_ as exc:
        _clear_staged_orders(request)
        messages.error(request, str(exc))
        return HttpResponseRedirect(redirect_to)
    if request.method == 'POST':
        # Not before the file is read, which a first click deletes once it is done with it.
        lock_books()
    review = build_review(po_file)

    data = request.POST if request.method == 'POST' else None
    dates, offered = {}, {}
    for group in review.groups:
        if data is not None:
            group.ticked = bool(data.get(group.tick_name))
        for row in group.rows:
            row.form = _po_row_form(row, data, dates, offered)

    if data is not None:
        leave_for = _apply_ticked(request, review)
        if leave_for is not None:
            return HttpResponseRedirect(leave_for)

    share_row_choices([row.form for group in review.groups for row in group.rows])
    context = {
        'h2': "Purchase orders",
        'review': review,
        'filename': staged.get('filename', ''),
        'errors': po_file.errors[:LISTED],
        'more_errors': max(0, len(po_file.errors) - LISTED),
    }
    context.update(filter_context(request))
    return render(request, 'finance/po_review.html', context)


def _apply_ticked(request, review):
    """
    Encumber the groups ticked on the review page, whose forms are bound, and
    say what happened. Returns where to go next, or ``None`` when nothing was
    written and the page has something to fix.
    """
    data = request.POST
    # A change worked out from what an encumbrance held when the page was
    # drawn: if it holds something else now, the Treasurer hasn't seen
    # what would happen to it.
    stale = [group for group in review.groups
             if group.ticked and group.keeps_in_step
             and data.get('held-%s' % group.key) != str(group.held)]
    for group in stale:
        group.ticked = False
    chosen = [group for group in review.groups if group.ticked]
    # A list, not a generator, so every ticked group's forms are validated and all of their problems show at once.
    if not all([row.form.is_valid() for group in chosen for row in group.rows]):
        messages.error(request, "Nothing was saved yet. Fix the lines marked below, "
                                "or untick them.")
        return None

    try:
        result = apply_review(review, chosen, request.user)
    except ValidationError as exc:
        messages.error(request, "Nothing was encumbered: %s" % " ".join(exc.messages))
        return None
    except IntegrityError:
        # Two applies of a report with a new order in it: both made the
        # order, and this one lost. The other one's encumbrances stand.
        messages.error(request, "This report was being applied in another window or by a "
                                "second click, so nothing more was encumbered. The page "
                                "now shows what is left.")
        return reverse('finance:po-review')

    _clear_staged_orders(request)
    messages.success(request, result.summary())
    # Ticks for lines that need nothing now, settled or encumbered elsewhere
    # since the page was drawn, named as the page showed them: each group
    # posts its label beside its tick.
    gone = [data.get('label-%s' % name[6:]) or name[6:] for name in data
            if name.startswith('apply-') and review.group(name[6:]) is None]
    left_alone = result.skipped + gone + [group.lines_label for group in stale]
    if left_alone:
        messages.warning(request, "Some lines were settled, encumbered or changed elsewhere since this page "
                                  "was drawn, so they were left alone: %s." % name_a_few(left_alone))
    # Whether lnldb now agrees with Workday about what is still to be charged.
    for sentence in obligations_check(review.po_file):
        messages.info(request, sentence)
    return reverse('finance:queue')


def _event_and_bill(pk):
    """ The event with this key and its newest bill, each ``None`` when there is none. """
    from events.models import BaseEvent

    event = BaseEvent.objects.filter(pk=pk).prefetch_related('billings', 'multibillings').first()
    return event, latest_bill(event) if event is not None else None


def _bill_offer(txn, suggestions):
    """
    The pre-ticked *Mark bill paid* box for a queue row, as
    :func:`finance.billing.payment_offer` describes it, or ``None``.

    Offered when the row fills in the event (from the ISD number recorded
    on the bill, or the memo) the event's bill is its own, and filing this
    line would cover it. The same when the row fills in a multi-bill, with
    ``is_multibill`` set so the box names it apart from an event's bill.
    """
    linked = suggestions.get('linked_event')
    multibill = suggestions.get('linked_multibill')
    refund = suggestions.get('refund_of')
    if refund is not None and refund.is_lookup:
        return None
    if multibill is not None and multibill.is_lookup:
        bill = MultiBilling.objects.filter(pk=multibill.value).prefetch_related('events').first()
        offer = payment_offer(bill, txn.unallocated_amount or txn.net_amount, txn.accounting_date)
        if offer is not None:
            offer['is_multibill'] = True
        return offer
    if linked is None or not linked.is_lookup:
        return None
    bill = suggestions.get('isd_bill')
    if not isinstance(bill, Billing):
        _, bill = _event_and_bill(linked.value)
    if not isinstance(bill, Billing):
        return None
    return payment_offer(bill, txn.unallocated_amount or txn.net_amount, txn.accounting_date)


def _mark_paid_on_filing(request, entry):
    """
    What filing ``entry`` did to its event's bill, as a sentence for the
    message, or ``''``.

    When the row's *Mark bill paid* box was ticked, the bill it named is
    marked paid (if the payment was linked to that bill's event and
    what has been received now covers it) dated the day the last of the money
    arrived. When no box was offered (the event was chosen by hand) and the
    payment now covers the bill, it says so, so the bill is not forgotten.
    Unticking an offered box leaves the bill alone, and says nothing. A
    payment linked to a multi-bill does the same for the multi-bill.
    """
    if not request.user.has_perm('events.bill_event'):
        return ''
    if entry.linked_multibill_id or row_id(request.POST.get('mark_multibill_paid')) is not None:
        return _mark_multibill_paid_on_filing(request, entry)
    ticked = row_id(request.POST.get('mark_bill_paid'))
    if ticked is not None:
        bill = Billing.objects.select_related('event').filter(pk=ticked).first()
        linked = bill is not None and entry.linked_event_id == bill.event_id and not entry.refund_of_id
        return mark_paid_on_settling(bill, linked, "the payment was linked to another event")
    if request.POST.get('bill_offered') or not entry.linked_event_id or entry.refund_of_id or entry.amount <= 0:
        return ''
    event, bill = _event_and_bill(entry.linked_event_id)
    if bill is None or bill.date_paid or event.closed or not bill_covered(bill):
        return ''
    return ("The payments received now cover the bill for %s. Mark it paid from the Billing page."
            % (bill.display_name if not isinstance(bill, Billing) else event.event_name))


def _mark_multibill_paid_on_filing(request, entry):
    """
    :func:`_mark_paid_on_filing` for a multi-bill: mark it paid when its box
    was ticked and the payment was linked to it, or say when what has come in
    now covers it and no box was offered.
    """
    ticked = row_id(request.POST.get('mark_multibill_paid'))
    if ticked is not None:
        bill = MultiBilling.objects.filter(pk=ticked).prefetch_related('events').first()
        linked = bill is not None and entry.linked_multibill_id == bill.pk
        return mark_paid_on_settling(bill, linked, "the payment was not linked to it")
    if request.POST.get('bill_offered'):
        return ''
    bill = entry.linked_multibill
    if bill.date_paid or bill_closed(bill) or not bill_covered(bill):
        return ''
    return ("The payments received now cover %s. Mark it paid from the Billing page."
            % bill.display_name)


def _entry_refused(request, txn, form, posted):
    """
    Say what is wrong with a queue row's form: to the page's script as JSON,
    keyed by field so it can put each message beside the input that caused it,
    and without JavaScript as banners.
    """
    checks = unique_checks(take_checks(form))
    if _wants_json(request):
        payload = {
            'ok': False,
            'reference': txn.reference,
            'errors': {name: [str(e) for e in errors] for name, errors in form.errors.items()},
        }
        if checks:
            payload['checks'] = checks_payload(checks, posted, form.errors)
        return JsonResponse(payload, status=400)
    for field, errors in form.errors.items():
        for error in errors:
            messages.error(request, "%s: %s" % (txn.reference, error))
    for tripped in checks:
        messages.error(request, "%s: %s Open the line to save past this." % (
            txn.reference, tripped.message))
    return _back_to_queue(request)


def _line_answer(request, txn, message, warn, settled):
    """
    Say what settling or matching one bank line did: to the page's script as
    JSON, with whether the row is finished, or as a banner without JavaScript.
    """
    if _wants_json(request):
        txn.refresh_from_db()
        return JsonResponse({
            'ok': True,
            'reference': txn.reference,
            'message': message,
            'warning': warn,
            'settled': settled,
            # False when a partial split leaves work behind, so the row stays.
            'done': txn.is_fully_allocated,
            'unallocated': str(txn.unallocated_amount),
        })
    (messages.warning if warn else messages.success)(request, message)
    return _back_to_queue(request)


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@require_POST
@locks_books
def reconcile(request, pk):
    """
    Save the inline routing form for one bank line in the queue.

    Answers the page's script with JSON, so settling one row never reloads the
    page: the queue is worked down a screenful at a time, and a reload throws
    away whatever was typed into the other rows. Without JavaScript the same
    form submits, redirects and reports as banners.
    """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    if not txn.unallocated_amount:  # nearly always pressed twice, or settled by somebody else since
        return _refuse_line(request, txn, "%s already has entries for its whole amount, so there is nothing left to "
                                          "settle. Open the line to change how it is split." % txn.reference, status=409)
    form = ReconcileForm(request.POST, parent_transaction=txn, prefix='txn%s' % txn.pk)
    wants_json = _wants_json(request)
    # The row's own Save anyway box (finance.checks), drawn by queue.js.
    posted = OverrideForm(request.POST, prefix=form.add_prefix('override'))
    acknowledge([form.instance], posted.acknowledged())

    if not form.is_valid():
        return _entry_refused(request, txn, form, posted)

    # The double-count guard: a bill the report puts exactly on a
    # PO line with money still encumbered is matched, not settled again,
    # unless the Treasurer says this charge isn't that encumbrance.
    guard = guarding_match(txn)
    anyway = bool(request.POST.get(form.add_prefix('settle_anyway')))
    if guard is not None and not anyway:
        if wants_json:
            return JsonResponse({'ok': False, 'reference': txn.reference,
                                 'errors': {'settle_anyway': [guard.guard_message]}}, status=400)
        messages.error(request, "%s: %s" % (txn.reference, guard.guard_message))
        return _back_to_queue(request)

    gave_back, gave_to = ZERO, None
    with transaction.atomic(), reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("Settled despite open encumbrance on %s" % guard.po_line.reference
                              if guard is not None else "Settled from the ingestion queue")
        entry = form.save(commit=False)
        entry.created_by = request.user
        entry.full_clean()
        if guard is not None:
            note_override(entry, 'po-double-count', guard.guard_message,
                          fingerprint=guard.po_line.reference,
                          reason="Ticked Settle anyway: this charge isn't that encumbrance")
        entry.save()
        written = record_overrides([entry], posted.reason_given, request.user)
        if entry.refund_of_id:
            gave_back, gave_to = give_back_to_encumbrance(entry, request.user)

    # A single full-value slice is complete by definition, so settle it now and
    # save the Treasurer a second click.
    settled = txn.is_fully_allocated and request.user.has_perm('finance.settle_subledger')
    if settled:
        txn.settle()
        message = "%s settled." % txn.reference
    else:
        message = "%s: entry saved." % txn.reference
    paid = _mark_paid_on_filing(request, entry)
    if paid:
        message = "%s %s" % (message, paid)
    past = saved_past(written)
    if past:
        message = "%s Saved past %s; it is on the entry's page and the Overrides report." % (
            message, "a check" if len(past) == 1 else "%s checks" % len(past))
    if gave_back:
        # A second change the Treasurer didn't ask for in so many words.
        message = ("%s %s is encumbered again on “%s”: the purchase it credits was drawn from it, "
                   "and Workday still holds %s open, so the supplier should bill again."
                   % (message, dollars(gave_back), gave_to.description, entry.refund_of.po_line.reference))

    return _line_answer(request, txn, message, bool(gave_back or past), settled)


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def suggestions_json(request, pk):
    """
    Everything the suggesters say about one bank line, as JSON.

    No page fetches this: the queue works its suggestions out on the server
    and renders them into each row. It is kept, and tested, as the quickest
    way to see exactly what :func:`finance.suggestions.suggest_all` makes of a
    line: useful when a row fills in something unexpected.
    """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    data = suggest_all(txn)
    payload = {'kind': data['kind'],
               'default_partition': txn.default_partition,
               'crossing_requires_reason': txn.crossing_requires_reason}

    payload['warning'] = data.get('warning', '')
    payload['needs_event'] = data.get('needs_event', False)
    payload['sga_return'] = data.get('sga_return', False)
    multibill = data.get('multibill')
    payload['multibill'] = None if multibill is None else {
        'pk': multibill['multibill'].pk, 'reason': multibill['reason'],
        'source': multibill['source']}
    # The request whose number differs from the memo's only by its letter
    # (A.27.16 against F.27.16) or '' when there is none.
    near_miss = data.get('near_miss')
    payload['near_miss'] = near_miss.reference if near_miss is not None else ''
    # The memo's first field, which is what the ledger's Description gets.
    payload['description'] = data.get('description', '')

    for key in SUGGESTED_FIELDS:
        suggestion = data.get(key)
        payload[key] = None if suggestion is None else {
            'value': str(suggestion.value),
            'label': suggestion.label,
            'confidence': suggestion.confidence,
            'reason': suggestion.reason,
            # Where the answer came from: 'award', 'memo', 'export',
            # 'default' or 'guess'. See finance.suggestions.
            'source': suggestion.source,
            # True when the form has already filled this in; False when this is
            # ours to offer and theirs to accept.
            'is_lookup': suggestion.is_lookup,
        }

    if txn.net_amount > 0:
        payload['refund_targets'] = [{
            'value': str(entry.pk),
            'label': "%s — %s" % (entry.description or entry.parent_transaction.payee, entry.amount),
        } for entry in suggest_refund_targets(txn)]
    else:
        payload['encumbrances'] = [{'value': option['value'], 'label': option['label']}
                                   for option in encumbrance_match_options(txn)]

    return JsonResponse(payload)


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@locks_books
def encumbrance(request, pk=None):
    """
    Add (or change) an encumbrance: money set aside for a purchase Workday has
    not seen yet, in one or more lines.
    """
    instance = get_object_or_404(Encumbrance, pk=pk) if pk is not None else None
    data = request.POST if request.method == 'POST' else None
    form = EncumbranceForm(data, request.FILES or None, instance=instance)
    if not request.user.has_perm('finance.view_subledger_receipts'):
        unname_receipt(form)
    old_description = instance.description if instance else None

    # The lines are dated the day the encumbrance was logged and, when they
    # have no description of their own, take its: the submitted one once it
    # is known to be good.
    description = old_description or ''
    form_ok = data is not None and form.is_valid()
    if form_ok:
        description = form.cleaned_data['description']

    header = instance or Encumbrance()
    formset = EncumbranceLineFormSet(
        data, instance=header, prefix='lines',
        encumbrance_date=header.logged_on, encumbrance_description=description,
        encumbrance_called=old_description or '')
    override, fixes_needed = OverrideForm(prefix='override'), False
    if data is not None:
        posted = OverrideForm(data, prefix='override')
        acknowledge([form.instance] + [line.instance for line in formset.forms], posted.acknowledged())
        formset.is_valid()  # so the amounts below are read
        read = [getattr(line, 'cleaned_data', {}) for line in formset.forms]
        total = sum((line.get('amount') or ZERO for line in read if not line.get('DELETE')), ZERO)
        # Only a new one: an edit would be asked about itself or what was already said yes to.
        twin = twin_encumbrance(description, total) if form_ok and instance is None and total else None
        if twin is not None:
            tripped = trip('encumbered-twice', "%s is already encumbered for “%s”, logged %s." % (
                dollars(-total), twin.description, date_format(twin.logged_on, 'M j, Y')), form.instance, twin.pk)
            if tripped is not None:
                tripped.about = twin
                form.add_error(None, tripped)
                form_ok = False

    # Both validated, so a bad line and a missing description show together.
    if data is not None and formset.is_valid() and form_ok:
        with transaction.atomic(), reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Encumbrance added" if instance is None else "Encumbrance updated")
            header = form.save(commit=False)
            if instance is None:
                header.created_by = request.user
            header.save()
            before = list(header.open_lines().select_related('po_line'))
            formset.instance = header
            for line in formset.save(commit=False):
                line.encumbrance = header
                if line.pk is None:
                    line.created_by = request.user
                line.full_clean()
                line.save()
            for line in formset.deleted_objects:
                line.delete()
            keep_po_line(before, formset.new_objects)
            # A line nobody touched still follows a new description when it
            # only ever had the old one.
            if old_description is not None and old_description != header.description:
                for line in header.open_lines().filter(description=old_description):
                    line.description = header.description
                    line.full_clean()
                    line.save()
            # Every open line was validated, so every check was asked.
            written = record_overrides([header] * (instance is None) + [line.instance for line in formset.forms],
                                       posted.reason_given, request.user)

        lines = list(header.open_lines())
        total = abs(sum((money(line.amount) for line in lines), ZERO))
        messages.success(
            request,
            "Encumbered %s%s. It stays Pending until the matching Workday line is imported. "
            "That line will then offer it under “Already encumbered?” in the queue."
            % (dollars(total), " across %s lines" % len(lines) if len(lines) > 1 else ""))
        if saved_past(written):
            messages.warning(request, "Saved past a check. Each entry drawn from it carries the same "
                                      "reason, and all are on the Overrides report.")
        return HttpResponseRedirect(reverse('finance:ledger'))

    if data is not None:
        override, fixes_needed = stopped_page(posted, form, formset)

    context = {
        'h2': "Add encumbrance" if instance is None else "Edit encumbrance",
        'form': form,
        'formset': formset,
        'blank_line': rows_and_blank(formset),
        'instance': instance,
        # Lines already matched are entries on a bank line now, changed from
        # their own page; listed so the encumbrance still adds up on screen.
        'matched': (instance.lines.filter(parent_transaction__isnull=False)
                    .select_related('parent_transaction', 'fund_source')
                    if instance else []),
        # Workday's side of an encumbrance made from a purchase order, as the
        # last upload of the report showed it.
        'workday': workday_status(instance),
        'override': override,
        'fixes_needed': fixes_needed,
        'overrides': overrides_for([instance, *instance.open_lines()]) if instance else [],
    }
    context.update(filter_context(request))
    return render(request, 'finance/encumbrance.html', context)


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@require_POST
@locks_books
def encumbrance_delete(request, pk):
    """
    Cancel an encumbrance: its open lines stop counting as encumbered.

    Lines already matched to a Workday charge are entries on that line now and
    are left alone; they only lose the link back to this row.
    """
    header = get_object_or_404(Encumbrance, pk=pk)
    with transaction.atomic(), reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("Encumbrance deleted")
        for line in header.open_lines():
            line.delete()
        header.delete()
    messages.success(request, "Deleted the encumbrance “%s”." % header.description)
    return HttpResponseRedirect(reverse('finance:ledger'))


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@require_POST
@locks_books
def match_encumbrance(request, pk):
    """
    Attach a pending encumbrance to the bank line that turned out to be it.

    This is the other half of :func:`encumbrance`. Settling the imported line
    the ordinary way would write a *second* entry, charging the funding
    request line both the estimate and the actual.

    Three things are settled here, all of which are wrong to leave to the
    person doing it:

    * **The amount becomes the actual.** An encumbrance is an estimate and the
      bank line is what happened, so the entry takes the line's unallocated
      remainder. An over-estimate keeps its difference encumbered, and a line
      far larger than the estimate is covered only up to it; see
      :func:`~finance.encumbrances.encumbrance_draw`.
    * **The date becomes the accounting date.** ``effective_date`` is filled in
      only when blank, so an encumbrance carries the day it was *written*. A
      June encumbrance settling a July charge would otherwise stay in FY25
      while its bank line sits in FY26, splitting one purchase across two
      fiscal years on the ledger, the cash-flow chart and the award balance.
    * **Routing is left exactly as it was.** Somebody already decided what this
      money was for; the arrival of the invoice is not new information about
      that. The description is the exception: it becomes the Workday memo, as
      on any other settled line.
    """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    kind, lines = _chosen_encumbrance(request.POST.get('encumbrance'))
    if kind is None:
        return _refuse_line(request, txn, "Pick an encumbrance from the list first, or settle %s with the form "
                                          "below if it was never encumbered." % txn.reference, status=400)
    if not lines:
        # Nearly always two people working the queue at once: the row was on
        # screen when the page rendered and matched by someone else since.
        return _refuse_line(request, txn, "That encumbrance is no longer pending. It may have been matched or "
                                          "deleted already. Reload the queue and try again.", status=409)
    if not txn.unallocated_amount:
        return _refuse_line(request, txn, "%s already has entries for its whole amount, so there is nothing "
                                          "left for an encumbrance to cover." % txn.reference, status=409)
    if (txn.unallocated_amount > 0) != (lines[0].amount > 0):
        # An encumbrance is always money out; a positive line is a receipt.
        return _refuse_line(request, txn, "%s is money coming in, and an encumbrance is for money going out."
                            % txn.reference, status=400)

    encumbered = sum((money(line.amount) for line in lines), ZERO)
    draw = draw_po_line if kind == 'po' else draw_whole_encumbrance
    try:
        with transaction.atomic(), reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Matched to %s from the ingestion queue" % txn.reference)
            results = draw(lines, txn, request.user)
    except ValidationError as exc:
        # Attaching a parent brings the partition rules into play for the first
        # time, so a cross-partition encumbrance can fail here having been
        # perfectly valid as a standalone row.
        return _refuse_line(request, txn, "%s could not be matched: %s"
                            % (txn.reference, " ".join(exc.messages)), status=400)

    settled = txn.is_fully_allocated and request.user.has_perm('finance.settle_subledger')
    if settled:
        txn.settle()

    if kind == 'po':
        message, warn = po_draw_message(txn, lines[0].po_line, encumbered, results, settled)
    elif kind == 'all':
        message, warn = whole_draw_message(txn, lines[0].encumbrance, encumbered, results, settled)
    else:
        entry, drawn, exhausted = results[0]
        message, warn = draw_message(txn, entry, encumbered, drawn, exhausted, settled)

    # Undo is offered as after any other settle: it puts what came from the
    # encumbrance back on it (see unreconcile).
    return _line_answer(request, txn, message, warn, settled)


def _chosen_encumbrance(raw):
    """
    The open lines the *Already encumbered?* picker's value names, and which
    kind of choice it was.

    ``all-<pk>`` is a whole encumbrance, ``po-<pk>`` a purchase order line's,
    and a bare number one line. The picker's first option is "not encumbered":
    a real answer, and the common one, but not this button's, so it comes back
    as ``(None, [])`` like anything else that names none.
    """
    raw = (raw or '').strip()
    kind, dash, number = raw.rpartition('-')
    number = row_id(number)
    if number is None or (dash and kind not in ('all', 'po')):
        return None, []
    lines = (ParsedTransaction.objects
             .filter(parent_transaction__isnull=True, status=TransactionStatus.PENDING)
             .select_related('encumbrance', 'po_line__purchase_order').order_by('pk'))
    if kind == 'po':
        lines = lines.filter(po_line_id=number, amount__lt=0)
    elif kind == 'all':
        lines = lines.filter(encumbrance_id=number)
    else:
        lines = lines.filter(pk=number)
    return kind, list(lines)


@login_required
@permission_required(SETTLE_BOOKS, raise_exception=True)
@require_POST
@locks_books
def settle(request, pk):
    """ Mark every entry of a Workday line as Settled, once they add up to it. """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    try:
        txn.settle()
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "%s settled." % txn.reference)
    return _back_to_queue(request)


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@require_POST
@locks_books
def unreconcile(request, pk):
    """
    Put a bank line back in the queue: delete its entries, settled or not.

    A line settled wrong is usually noticed right after the click, so taking
    it back is one click too, rather than opening each entry and deleting it
    through a confirmation page.

    The Workday line itself is never touched. It is immutable bank truth: only
    what LNL decided *about* it is being withdrawn, which is why this is a
    deletion of entries and not an edit of anything.

    An entry that came from an encumbrance is put back on it instead
    (:func:`~finance.encumbrances.withdraw_entry`), and the message is a
    warning that says both things happened.

    A bill marked paid from the payment being undone is marked unpaid again
    when what is still received no longer covers it
    (:func:`finance.billing.unpay_uncovered`), and the warning says so too.
    """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    slices = list(txn.slices.all())
    if not slices:
        message = "%s had no entries." % txn.reference
        if _wants_json(request):
            return JsonResponse({'ok': True, 'reference': txn.reference, 'message': message})
        messages.info(request, message)
        return _back_to_queue(request)

    # Undoing a settled line unsettles it, which needs the same permission as
    # settling it did.
    if (any(s.status == TransactionStatus.SETTLED for s in slices)
            and not request.user.has_perm('finance.settle_subledger')):
        return _refuse_line(request, txn, "%s cannot be undone: it is settled, and you don't have permission to "
                                          "unsettle it." % txn.reference, status=403)

    # A slice someone has since credited a refund against is load-bearing: the
    # refund exists to reverse *that* purchase, and the database refuses to
    # orphan it. Saying so beats a 500 from ProtectedError.
    refunded = [s for s in slices if s.refunds.exists()]
    if refunded:
        one = len(refunded) == 1
        return _refuse_line(request, txn, "%s cannot be undone: %s of its entries %s a refund recorded against "
                                          "%s. Remove the refund first."
                            % (txn.reference, len(refunded), 'has' if one else 'have', 'it' if one else 'them'),
                            status=409)

    restored, taken_back, spent = {}, {}, []
    paid = bills_paid_from(slices)
    try:
        with transaction.atomic(), reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Settling undone: entries removed")
            for entry in slices:
                from_encumbrance = entry.encumbrance_id is not None
                put_back, taken, header = withdraw_entry(entry)
                if from_encumbrance:
                    restored[header] = restored.get(header, ZERO) + put_back
                elif taken:
                    taken_back[header] = taken_back.get(header, ZERO) + taken
                spent.extend(filter(None, [credit_spent_since(entry, taken)]))
            unpaid = unpay_uncovered(paid, request.user)
    except ValidationError as exc:                          # pragma: no cover
        return _refuse_line(request, txn, "%s could not be undone: %s"
                            % (txn.reference, " ".join(exc.messages)), status=409)

    txn.refresh_from_db()
    message = _undone_message(txn, restored, taken_back, spent + unpaid)
    warn = bool(restored or unpaid or taken_back or spent)
    if _wants_json(request):
        return JsonResponse({
            'ok': True,
            'reference': txn.reference,
            'message': message,
            'removed': len(slices),
            'warning': warn,
        })
    (messages.warning if warn else messages.success)(request, message)
    return _back_to_queue(request)


def _undone_message(txn, restored, taken_back, notes):
    """
    What undoing ``txn`` did. Money encumbered again, or a bill marked unpaid,
    is a second change and easy to miss when you only meant the first, so each
    is named. ``restored`` and ``taken_back`` are ``{encumbrance: amount}``, and
    ``notes`` whatever else to say, a sentence each.
    """
    to_settle = dollars(abs(txn.unallocated_amount))
    if restored:
        message = ("Undone. %s is unsettled and back in the queue with %s to settle, and its "
                   "%s restored: %s is encumbered again on %s."
                   % (txn.reference, to_settle,
                      "encumbrance was" if len(restored) == 1 else "encumbrances were",
                      dollars(abs(sum(restored.values(), ZERO))),
                      name_a_few("“%s”" % header.description for header in restored)))
    else:
        message = "Undone. %s is back in the queue with %s to settle." % (txn.reference, to_settle)
    if taken_back:
        message += (" %s is no longer encumbered on %s: the credit had put it back there."
                    % (dollars(sum(taken_back.values(), ZERO)),
                       name_a_few("“%s”" % header.description for header in taken_back)))
    return " ".join([message] + notes)


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@require_POST
@locks_books
def bulk_reconcile(request):
    """
    Settle every selected queue row with one set of answers.

    The per-row form is the right tool when the rows differ. When they do not
    (a dozen supply orders on one export, all Consumables out of Legacy)
    it asks the same two questions a dozen times, and the Treasurer
    answers them a dozen times identically. This is the ledger's bulk bar
    pointed at the queue.

    Each selected line gets one entry for whatever is still unallocated on it,
    which is exactly what :class:`ReconcileForm` does for a single row, so a
    part-allocated line is finished off rather than double-counted.

    Every row is validated on its own and the failures are named. A bulk action
    must never be the thing that writes a row the rest of the app would have
    rejected: the same rule the ledger's bulk action follows.
    """
    form = BulkReconcileForm(request.POST)
    if not form.is_valid():
        say_form_errors(request, form)
        return _back_to_queue(request)

    ids = form.selected_ids
    if not ids:
        messages.warning(request, "Nothing was selected.")
        return _back_to_queue(request)

    lines = _lines_to_settle(request, list(WorkdayTransaction.objects.filter(pk__in=ids)))
    if not lines:
        return _back_to_queue(request)

    can_settle = request.user.has_perm('finance.settle_subledger')
    done, settled, refused = 0, 0, []

    with reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("Settled in bulk from the ingestion queue")
        for txn in lines:
            try:
                entry = _bulk_entry(txn, form.cleaned_data, request.user)
            except ValidationError as exc:
                refused.append((txn.reference, exc))
                continue
            entry.save()
            record_overrides([entry], '', request.user)
            done += 1
            # Settled here for the same reason the single-row path settles: a
            # line whose one slice is its whole value is complete by definition.
            if can_settle and txn.is_fully_allocated:
                txn.settle()
                settled += 1

    if done and settled == done:
        messages.success(request, "Settled %s line%s." % (done, '' if done == 1 else 's'))
    elif done:
        messages.success(
            request, "Saved entries on %s line%s%s. The rest stay Pending until someone who can "
                     "settle them does." % (done, '' if done == 1 else 's',
                                            ", and settled %s" % settled if settled else ''))
    say_refused(request, refused, cause='settings')
    return _back_to_queue(request)


def _lines_to_settle(request, lines):
    """
    The ticked ``lines`` the bulk bar can settle, saying which it leaves
    alone and why.
    """
    # Revenue routes to an event or a revenue source, and the bar's spend
    # category and FR line are expense routing, which the database refuses on
    # it outright. Said plainly rather than silently dropped.
    revenue = [t for t in lines if t.net_amount > 0]
    if revenue:
        messages.warning(
            request,
            "%s revenue line%s skipped: money coming in is linked to an event or a "
            "revenue type, which is a different question from a fund. Settle %s on "
            "%s own row."
            % (len(revenue), '' if len(revenue) == 1 else 's',
               'it' if len(revenue) == 1 else 'them',
               'its' if len(revenue) == 1 else 'their'))
        lines = [t for t in lines if t.net_amount <= 0]

    already = [t for t in lines if t.is_fully_allocated and t.slice_count]
    if already:
        messages.info(request, "%s line%s left alone: nothing was left to settle."
                      % (len(already), ' was' if len(already) == 1 else 's were'))
        lines = [t for t in lines if not (t.is_fully_allocated and t.slice_count)]

    # The double-count guard: bills on a PO line with money encumbered are
    # skipped and named, rather than refusing the whole batch.
    index = POLineIndex()
    guarded = [(t, index.match(t)) for t in lines]
    guarded = [(t, match) for t, match in guarded if match is not None and match.guards]
    if guarded:
        messages.warning(
            request, "%s skipped: %s on purchase order lines with money encumbered (%s). Match %s to "
                     "the encumbrance on %s row instead, or tick Settle anyway there if %s isn't it."
            % ("One line" if len(guarded) == 1 else "%s lines" % len(guarded),
               "it is" if len(guarded) == 1 else "they are",
               name_a_few("%s on %s" % (t.reference, match.po_line.reference) for t, match in guarded),
               "it" if len(guarded) == 1 else "each",
               "its" if len(guarded) == 1 else "its own",
               "the charge" if len(guarded) == 1 else "a charge"))
        skipped = {t.pk for t, _ in guarded}
        lines = [t for t in lines if t.pk not in skipped]
    return lines


def _bulk_entry(txn, answers, user):
    """
    The entry the bulk bar's ``answers`` make of what is left on ``txn``,
    checked but not saved. Raises ``ValidationError`` for one the rest of the
    app would refuse.

    A funding request line belongs to a fiscal year, and a selection can
    straddle a July. The model doesn't check the year (only the entry forms
    do, and none is used here), so it is checked here for each row, with the
    forms' own :func:`~finance.forms.cross_year_problem`.
    """
    line = answers.get('fr_line_target')
    entry = ParsedTransaction(
        parent_transaction=txn,
        amount=txn.unallocated_amount or txn.net_amount,
        effective_date=txn.accounting_date,
        description=(suggest_description(txn) or txn.description)[:255],
        fund_source=answers['fund_source'],
        lnl_spend_category=answers.get('lnl_spend_category'),
        project_tag=answers.get('project_tag'),
        fr_line_target=line,
        created_by=user)
    other_year = cross_year_problem(line, fiscal_year_for(txn.accounting_date)) if line is not None else ''
    if other_year:
        if not answers.get('allow_cross_year_fr'):
            raise ValidationError({'fr_line_target': [
                "%s If that is right, tick “Other year”." % other_year]})
        # Ticked "Other year": recorded as an override, as on a row.
        note_override(entry, 'cross-year', other_year, fingerprint=line.pk,
                      reason="Ticked “Other year” on the queue's bulk bar")
    entry.full_clean()
    return entry


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@require_POST
@locks_books
def bulk_match_encumbrance(request):
    """
    Draw one encumbrance down across every selected queue row.

    One encumbrance written for a job, delivered by Workday as ten invoice
    lines, is the ordinary shape of a big purchase, and matching them one at
    a time is the same repetition the bulk bar exists to remove, with a running
    balance to keep in your head between clicks.

    Oldest line first, because that is the order the money actually left and it
    makes the drawdown reproducible: the same selection and the same encumbrance
    always produce the same entries, whichever order the rows were ticked in.

    Stops when the encumbrance runs out and names the lines left over. An
    encumbrance is evidence about the purchase it was written for, not about
    whatever else is on the same export. The line that finishes it may stretch
    it over a small difference, as a single match does, and every way the
    selection needed more than was encumbered is said as a warning.
    """
    form = BulkEncumbranceForm(request.POST)
    if not form.is_valid():
        say_form_errors(request, form)
        return _back_to_queue(request)

    entry = form.cleaned_data.get('encumbrance')
    if entry is None:
        messages.error(request, "Pick the encumbrance to draw from.")
        return _back_to_queue(request)

    ids = form.selected_ids
    if not ids:
        messages.warning(request, "Nothing was selected.")
        return _back_to_queue(request)

    lines = list(WorkdayTransaction.objects.filter(pk__in=ids)
                 .order_by('accounting_date', 'pk'))

    revenue = [t for t in lines if t.net_amount > 0]
    if revenue:
        messages.warning(
            request, "%s revenue line%s skipped: an encumbrance is for money going out."
            % (len(revenue), '' if len(revenue) == 1 else 's'))
    lines = [t for t in lines if t.net_amount < 0 and t.unallocated_amount]

    if not lines:
        messages.info(request, "Nothing was left to settle on the selected lines.")
        return _back_to_queue(request)

    reserved = entry.amount
    can_settle = request.user.has_perm('finance.settle_subledger')
    covered, settled, refused, untouched = [], 0, [], []
    exhausted, stretched = False, None

    with reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("Drawn from an encumbrance in bulk from the ingestion queue")
        for index, txn in enumerate(lines):
            if exhausted:
                # Nothing left to draw, so every remaining line is untouched
                # rather than partly done, and is named below.
                untouched = lines[index:]
                break
            left_before = abs(money(entry.amount))
            try:
                # Each row is validated on its own and a failure leaves it
                # alone: a bulk action must never write a row the rest of the
                # app would have rejected. Savepointed so one refusal does not
                # take the successful draws before it down with it.
                with transaction.atomic():
                    drawn, exhausted = draw_from_encumbrance(entry, txn, request.user)
            except ValidationError as exc:
                # The savepoint undid the database, but the draw had already
                # changed the encumbrance in memory, and the next row would
                # draw from that.
                entry.refresh_from_db()
                refused.append((txn.reference, exc))
                continue
            covered.append((txn, drawn))
            if exhausted and abs(money(drawn)) > left_before:
                stretched = (txn, abs(money(drawn)) - left_before)
            if can_settle and txn.is_fully_allocated:
                txn.settle()
                settled += 1

    if covered:
        total = abs(sum((money(d) for _, d in covered), ZERO))
        messages.success(
            request, "Drew %s from the encumbrance across %s line%s%s. %s" % (
                dollars(total), len(covered), '' if len(covered) == 1 else 's',
                " and settled %s" % settled if settled else '',
                "The encumbrance is now closed." if exhausted else
                "%s stays encumbered." % dollars(abs(money(reserved)) - total)))
    _say_ran_short(request, entry, [txn for txn, _ in covered], stretched, untouched)
    say_refused(request, refused, cause='encumbrance', words=lambda exc: " ".join(exc.messages))
    return _back_to_queue(request)


def _say_ran_short(request, entry, covered, stretched, untouched):
    """
    Every way a bulk draw's selection needed more than was encumbered, each a
    warning, however small: the line that ``stretched`` the encumbrance and by
    how much, the ``covered`` lines it didn't finish, and the ``untouched``
    ones it never reached. Lines are named rather than counted, because the
    Treasurer has to settle them by hand.
    """
    if stretched is not None:
        txn, extra = stretched
        messages.warning(
            request, "%s was %s more than was left on the encumbrance, and the extra is charged "
                     "to %s with it." % (txn.reference, dollars(extra), charged_to(entry)))

    # A line the encumbrance reached but did not finish. It stays in the queue,
    # which is correct and easy to miss among nine that left it: the eye reads
    # "settled 9" and stops.
    short = [(t, t.unallocated_amount) for t in covered if t.unallocated_amount]
    if short:
        messages.warning(
            request, "The encumbrance did not cover all of %s: %s. %s still in the queue."
            % ("one line" if len(short) == 1 else "%s lines" % len(short),
               name_a_few("%s (%s left)" % (t.reference, dollars(abs(money(left))))
                          for t, left in short),
               "It is" if len(short) == 1 else "They are"))

    if untouched:
        messages.warning(
            request, "The encumbrance ran out before %s line%s: %s. Settle %s on %s own."
            % (len(untouched), '' if len(untouched) == 1 else 's',
               name_a_few(t.reference for t in untouched),
               'it' if len(untouched) == 1 else 'them',
               'its' if len(untouched) == 1 else 'their'))


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@require_POST
@locks_books
def bulk_match_purchase_orders(request):
    """
    *Match & settle all*: draw every listed bill from its PO line's encumbrance.

    Only the lines the queue listed, and each one only if it is still an exact
    match with money encumbered: the page may be stale, and two people can
    work the queue at once. Oldest first, so two bills on one PO line draw in
    the order the money left. Each uses the same draw, stretch and warnings as
    a single *Match & settle*, and each can be undone on its own.
    """
    ids = row_ids((request.POST.get('selected') or '').split(','))
    if not ids:
        messages.warning(request, "Nothing was listed to match.")
        return _back_to_queue(request)

    lines = WorkdayTransaction.objects.unreconciled().filter(pk__in=ids)
    ready = _ready_for_their_orders(lines, POLineIndex())
    gone = len(set(ids)) - len(ready)
    can_settle = request.user.has_perm('finance.settle_subledger')
    matched, settled, warnings, refused = 0, 0, [], []
    total = ZERO

    with reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("Matched to their purchase orders from the ingestion queue")
        for txn, match in ready:
            # Read again without the queue's sums, which are from before the draw.
            txn = WorkdayTransaction.objects.get(pk=txn.pk)
            # Fresh, because an earlier bill on the same PO line drew on them.
            open_lines = open_po_lines([match.po_line]).get(match.po_line.pk, [])
            if not open_lines:
                refused.append("%s (%s has nothing left encumbered)" % (txn.reference, match.po_line.reference))
                continue
            encumbered = sum((money(line.amount) for line in open_lines), ZERO)
            try:
                with transaction.atomic():
                    results = draw_po_line(open_lines, txn, request.user)
            except ValidationError as exc:
                refused.append("%s (%s)" % (txn.reference, " ".join(exc.messages)))
                continue
            matched += 1
            total += total_drawn(results)
            done = can_settle and txn.is_fully_allocated
            if done:
                txn.settle()
                settled += 1
            message, warn = po_draw_message(txn, match.po_line, encumbered, results, done)
            if warn:
                warnings.append(message)

    if matched:
        messages.success(request, "Matched %s line%s to %s purchase order%s, %s in all%s." % (
            matched, '' if matched == 1 else 's', 'its' if matched == 1 else 'their',
            '' if matched == 1 else 's', dollars(total),
            ", and settled %s" % ('it' if settled == 1 == matched else settled) if settled else ''))
    for message in warnings:
        messages.warning(request, message)
    if refused:
        messages.warning(request, "Not matched: %s. Settle %s on %s own row."
                         % (name_a_few(refused), 'it' if len(refused) == 1 else 'them',
                            'its' if len(refused) == 1 else 'their'))
    if gone:
        messages.info(request, "%s listed line%s no longer matched exactly, so %s left alone."
                      % (gone, '' if gone == 1 else 's', 'it was' if gone == 1 else 'they were'))
    return _back_to_queue(request)
