"""
Page 3: the ingestion queue, where bank lines become ledger entries.

This is the busiest module in the app because it owns the whole intake path:
uploading a Workday export, confirming it, reconciling a line (singly or in
bulk), undoing that reconciliation, logging an encumbrance and settling it
against the line that arrives, and a JSON view of one line's suggestions.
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
from reversion.errors import RevertError
from reversion.models import Version

from finance.billing import bill_closed, bills_paid_from, mark_paid_from_payments, payment_offer, unpay_uncovered
from finance.calculators import bill_payments, latest_bill
from finance.filters import back_to, filter_context, get_filter_state
from finance.checks import (TICKED_RULES, OverrideForm, acknowledge, checks_payload, inherit_overrides,
                            note_override, overrides_for, record_overrides, saved_past, stopped_page,
                            take_checks, unique_checks)
from finance.forms import (BulkEncumbranceForm, BulkReconcileForm, EncumbranceForm,
                           EncumbranceLineFormSet, POEncumbranceLineForm, ReconcileForm,
                           WorkdayCSVUploadForm, bulk_refusal, rows_and_blank, share_row_choices)
from finance.importers import (PURCHASE_ORDERS, ImportError_, discard_staged, export_kind,
                               import_workday_export, purge_stale_staged, read_staged, stage_upload)
from finance.models import (ZERO, Billing, Encumbrance, FundingRequest, FundTransfer,  # NOQA
                            MultiBilling, ParsedTransaction, TransactionStatus, WorkdayTransaction,
                            dollars, fiscal_year_for, money)
from finance.purchase_orders import (POLineIndex, POMatch, apply_review, build_review, encumbrance_date,
                                     give_back_to_encumbrance, invoice_number, obligations_check,
                                     open_po_lines, over_order_warning, po_line_description,
                                     read_purchase_orders, take_back_from_encumbrance,
                                     workday_status)
from finance.suggestions import (ENCUMBRANCE_CLOSE_ENOUGH, SUGGESTED_FIELDS,
                                 active_suggestion_rules,
                                 encumbrance_match_options, open_encumbrances, suggest_all,
                                 suggest_description, suggest_refund_targets)

#: Where a staged upload's details live between the two halves of an import.
#: The session, not a hidden form field, so a token cannot be replayed by
#: anyone but the person who uploaded the file.
STAGED_SESSION_KEY = 'finance_staged_import'

#: The same for a Purchase Order Status report waiting for its review page.
PO_STAGED_SESSION_KEY = 'finance_staged_purchase_orders'


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def queue(request):
    """
    Page 3: the ingestion queue.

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

    paginator = Paginator(unreconciled, 25)
    page = paginator.get_page(request.GET.get('page'))

    # Loaded once for the whole page rather than per row.
    rules = active_suggestion_rules()
    # Every PO line once, so each bill finds its PO line without a query.
    po_index = POLineIndex()
    pending, offered = open_encumbrances(), {}

    rows = []
    filled = 0
    for txn in page.object_list:
        # Worked out once and handed to the form, which fills in the answers
        # that came straight out of the export and leaves the guesses as chips.
        suggestions = suggest_all(txn, rules=rules)
        form = ReconcileForm(parent_transaction=txn, prefix='txn%s' % txn.pk,
                             suggestions=suggestions, offered=offered)
        filled += len(form.autofilled)
        # Only ever a shortlist to choose from.
        encumbrances = encumbrance_match_options(txn, pending)
        # A bill the purchase order report puts on a PO line offers that line's
        # encumbrance first, chosen when the match is exact (decision 4).
        po_match = po_index.match(txn) if txn.net_amount < 0 else None
        if po_match is not None and po_match.open_lines:
            encumbrances = [po_match.option(txn)] + [
                option for option in encumbrances if option['value'] not in po_match.line_values]
        else:
            po_match = None
        # Everything in the window is offered; only a candidate of roughly the
        # right size earns the warning on the row itself.
        close_encumbrance = any(option['close'] for option in encumbrances)

        rows.append({
            'txn': txn,
            'form': form,
            'suggestions': suggestions,
            'encumbrances': encumbrances,
            'close_encumbrance': close_encumbrance,
            'po_match': po_match,
            # Settling it the ordinary way would count the purchase twice.
            'guarded': po_match is not None and po_match.guards,
            'is_revenue': txn.net_amount > 0,
            'partially_allocated': txn.slice_count > 0,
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
        'fin_page': 'queue',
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
        # Every open reservation, not the per-row shortlist: a bulk draw spans
        # several lines, so no single line's ranking applies to it.
        'bulk_encumbrance_form': BulkEncumbranceForm() if can_edit else None,
        # Every bill in the queue, not only this page's, that the report puts
        # exactly on a PO line with money encumbered: one click matches them all.
        'po_ready': _ready_for_their_orders(unreconciled, po_index) if can_edit else [],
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


def _guarding_match(txn):
    """ The exact PO match that makes ordinary settling of ``txn`` a double count, or ``None``. """
    if txn.net_amount >= 0:
        return None
    match = POLineIndex.for_transaction(txn).match(txn)
    return match if match is not None and match.guards else None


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

    for row in result.errors[:10]:
        messages.warning(request, "Line %s: %s" % (row.line_number, row.message))
    if result.error_count > 10:
        messages.warning(request, "...and %s more problem rows." % (result.error_count - 10))

    # Louder than an error would be wrong (these rows are fine as far as the
    # ledger can tell) but quieter than this is how a double-counted line got
    # all the way to a reconciled entry without anyone seeing it.
    suspects = result.suspects
    for row in suspects[:5]:
        messages.warning(request, "Line %s: %s" % (row.line_number, row.warning))
    if len(suspects) > 5:
        messages.warning(request, "...and %s more line(s) resembling something already in "
                                  "the ledger." % (len(suspects) - 5))

    # A Workday spend category nothing maps is a category the Treasurer will
    # pick by hand on every line that carries it. One admin row ends that.
    unmapped = result.unmapped_spend_categories()
    if unmapped:
        messages.warning(
            request,
            "No spend category rule covers %s. Add one under Finance → Spend Category "
            "Suggestion Rules and those lines will fill themselves in: %s"
            % ("these Workday categories" if len(unmapped) > 1 else "this Workday category",
               ", ".join("%s (%s line%s)" % (name, count, '' if count == 1 else 's')
                         for name, count in unmapped[:8])))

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
@permission_required('finance.import_workdaytransaction', raise_exception=True)
@require_POST
def upload(request):
    """
    First half of an import: parse the file and ask before writing anything.

    An import is the one action on this page that is awkward to walk back:
    every line it creates lands in the queue as work somebody now has to do,
    and undoing it means finding and deleting them by hand. It also happens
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
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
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
        'fin_page': 'queue',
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
        'errors': result.errors[:5],
        'more_errors': max(0, result.error_count - 5),
        'suspects': result.suspects[:5],
        'suspect_count': len(result.suspects),
        'more_suspects': max(0, len(result.suspects) - 5),
        # Enough of the file to recognize it as the right one, without
        # reprinting a 253-line export on a confirmation screen.
        'preview_rows': [r.preview for r in result.created[:8]],
        'preview_more': max(0, result.created_count - 8),
        'net_total': sum((r.preview.get('net_amount') or Decimal('0.00')
                          for r in result.created), Decimal('0.00')),
        'orders_filename': (request.session.get(PO_STAGED_SESSION_KEY) or {}).get('filename'),
    }
    context.update(filter_context(request))
    return render(request, 'finance/import_confirm.html', context)


@login_required
@permission_required('finance.import_workdaytransaction', raise_exception=True)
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
@permission_required(('finance.import_workdaytransaction', 'finance.edit_subledger'),
                     raise_exception=True)
def po_review(request):
    """
    What an uploaded Purchase Order Status report would encumber, to check and apply.

    Read again from the staged file on every visit, so the page always reflects
    the ledger as it is now: a line settled in another tab since is no longer
    proposed. Nothing is written until the Treasurer applies it: then the report
    is recorded and the ticked groups' encumbrances are written, in one go. See
    :mod:`finance.purchase_orders`.

    Posting the same page twice writes it once: :func:`apply_review` skips
    what the first post encumbered, and when both posts created the same new
    purchase order, the second's ``IntegrityError`` is caught here, has written
    nothing, and sends the Treasurer back to the page rebuilt.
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
    review = build_review(po_file)

    data = request.POST if request.method == 'POST' else None
    dates, offered = {}, {}
    for group in review.groups:
        if data is not None:
            group.ticked = bool(data.get(group.tick_name))
        for row in group.rows:
            row.form = _po_row_form(row, data, dates, offered)

    if data is not None:
        # A change worked out from what an encumbrance held when the page was
        # drawn: if it holds something else now, the Treasurer hasn't seen
        # what would happen to it.
        stale = [group for group in review.groups
                 if group.ticked and group.keeps_in_step
                 and data.get('held-%s' % group.key) != str(group.held)]
        for group in stale:
            group.ticked = False
        chosen = [group for group in review.groups if group.ticked]
        # Every ticked group's forms are validated, so all of their problems show at once.
        valid = all([row.form.is_valid() for group in chosen for row in group.rows])
        # A tick for a line that needs nothing now: settled or encumbered
        # elsewhere since the page was drawn.
        # Named as the page showed them: each group posts its label beside its tick.
        gone = [data.get('label-%s' % name[6:]) or name[6:] for name in data
                if name.startswith('apply-') and review.group(name[6:]) is None]
        gone += [group.lines_label for group in stale]
        if valid:
            try:
                result = apply_review(review, chosen, request.user)
            except ValidationError as exc:
                messages.error(request, "Nothing was encumbered: %s" % " ".join(exc.messages))
            except IntegrityError:
                # Two applies of a report with a new order in it: both made the
                # order, and this one lost. The other one's encumbrances stand.
                messages.error(request, "This report was being applied in another window or by a "
                                        "second click, so nothing more was encumbered. The page "
                                        "now shows what is left.")
                return HttpResponseRedirect(reverse('finance:po-review'))
            else:
                _clear_staged_orders(request)
                messages.success(request, result.summary())
                if result.skipped or gone:
                    messages.warning(
                        request, "%s since this page was drawn, so %s left alone: %s."
                        % ("Some lines were settled, encumbered or changed elsewhere",
                           "they were", _name_a_few(result.skipped + gone)))
                # Whether lnldb now agrees with Workday about what is still to be charged.
                for sentence in obligations_check(review.po_file):
                    messages.info(request, sentence)
                return HttpResponseRedirect(redirect_to)
        else:
            messages.error(request, "Nothing was saved yet. Fix the lines marked below, "
                                    "or untick them.")

    share_row_choices([row.form for group in review.groups for row in group.rows])
    context = {
        'h2': "Purchase orders",
        'fin_page': 'queue',
        'review': review,
        'filename': staged.get('filename', ''),
        'errors': po_file.errors[:5],
        'more_errors': max(0, len(po_file.errors) - 5),
    }
    context.update(filter_context(request))
    return render(request, 'finance/po_review.html', context)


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
        from events.models import BaseEvent

        event = BaseEvent.objects.filter(pk=linked.value).prefetch_related('billings', 'multibillings').first()
        bill = latest_bill(event) if event is not None else None
    if not isinstance(bill, Billing):
        return None
    return payment_offer(bill, txn.unallocated_amount or txn.net_amount, txn.accounting_date)


def _mark_paid_on_filing(request, entry):
    """
    What filing ``entry`` did to its event's bill, as a sentence for the
    message, or ``''``.

    When the row's *Mark bill paid* box was ticked, the bill it named is
    marked paid (if the payment was filed against that bill's event and
    what has been filed now covers it) dated the day the last of the money
    arrived. When no box was offered (the event was chosen by hand) and the
    payment now covers the bill, it says so, so the bill is not forgotten.
    Unticking an offered box leaves the bill alone, and says nothing. A
    payment linked to a multi-bill does the same for the multi-bill.
    """
    if not request.user.has_perm('events.bill_event'):
        return ''
    if entry.linked_multibill_id or request.POST.get('mark_multibill_paid', '').isdigit():
        return _mark_multibill_paid_on_filing(request, entry)
    ticked = request.POST.get('mark_bill_paid', '')
    if ticked.isdigit():
        bill = Billing.objects.select_related('event').filter(pk=ticked).first()
        if bill is None or bill.date_paid or bill.event.closed:
            return ''
        if entry.linked_event_id != bill.event_id or entry.refund_of_id:
            return ("The bill for %s was not marked paid, because the payment was linked to another "
                    "event." % bill.event.event_name)
        paid_on = mark_paid_from_payments(bill)
        if paid_on is None:
            received, _ = bill_payments(bill)
            return ("The bill for %s was not marked paid: %s of its %s has been received."
                    % (bill.event.event_name, dollars(received), dollars(bill.amount)))
        return "Marked the bill for %s paid on %s." % (bill.event.event_name, date_format(paid_on, 'M j, Y'))
    if request.POST.get('bill_offered') or not entry.linked_event_id or entry.refund_of_id or entry.amount <= 0:
        return ''
    from events.models import BaseEvent

    event = BaseEvent.objects.filter(pk=entry.linked_event_id).prefetch_related('billings', 'multibillings').first()
    bill = latest_bill(event) if event is not None else None
    if bill is None or bill.date_paid or event.closed:
        return ''
    received, _ = bill_payments(bill)
    if received < money(bill.amount) or money(bill.amount) <= ZERO:
        return ''
    return ("The payments received now cover the bill for %s. Mark it paid from the Billing page."
            % (bill.display_name if not isinstance(bill, Billing) else event.event_name))


def _mark_multibill_paid_on_filing(request, entry):
    """
    :func:`_mark_paid_on_filing` for a multi-bill: mark it paid when its box
    was ticked and the payment was linked to it, or say when what has come in
    now covers it and no box was offered.
    """
    ticked = request.POST.get('mark_multibill_paid', '')
    if ticked.isdigit():
        bill = MultiBilling.objects.filter(pk=ticked).prefetch_related('events').first()
        if bill is None or bill.date_paid or bill_closed(bill):
            return ''
        if entry.linked_multibill_id != bill.pk:
            return ("%s was not marked paid, because the payment was not linked to it."
                    % bill.display_name)
        paid_on = mark_paid_from_payments(bill)
        if paid_on is None:
            received, _ = bill_payments(bill)
            return ("%s was not marked paid: %s of its %s has been received."
                    % (bill.display_name, dollars(received), dollars(bill.amount)))
        return "Marked %s paid on %s." % (bill.display_name, date_format(paid_on, 'M j, Y'))
    if request.POST.get('bill_offered'):
        return ''
    bill = entry.linked_multibill
    if bill.date_paid or bill_closed(bill):
        return ''
    received, _ = bill_payments(bill)
    if received < money(bill.amount) or money(bill.amount) <= ZERO:
        return ''
    return ("The payments received now cover %s. Mark it paid from the Billing page."
            % bill.display_name)


@login_required
@permission_required('finance.edit_subledger', raise_exception=True)
@require_POST
def reconcile(request, pk):
    """
    Save the inline routing form for one bank line in the queue.

    Answers XHR with JSON so the queue page can settle one row without
    reloading. Reloading is what it used to do, and it threw away whatever the
    Treasurer had already typed into the other rows on screen: the queue is
    designed to be worked down a screenful at a time, so that was expensive.

    The plain-POST path is kept intact underneath: without JavaScript the form
    still submits, redirects and reports through the messages framework.
    """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    form = ReconcileForm(request.POST, parent_transaction=txn, prefix='txn%s' % txn.pk)
    redirect_to = back_to(request, reverse('finance:queue'))
    wants_json = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    # The row's own Save anyway box (finance.checks), drawn by queue.js.
    posted = OverrideForm(request.POST, prefix=form.add_prefix('override'))
    acknowledge([form.instance], posted.acknowledged())

    if not form.is_valid():
        checks = unique_checks(take_checks(form))
        if wants_json:
            payload = {
                'ok': False,
                'reference': txn.reference,
                # Keyed by field so the page can put each message beside the
                # input that caused it rather than in a banner up the top.
                'errors': {name: [str(e) for e in errors]
                           for name, errors in form.errors.items()},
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
        return HttpResponseRedirect(redirect_to)

    # The double-count guard (decision 7): a bill the report puts exactly on a
    # PO line with money still encumbered is matched, not settled again,
    # unless the Treasurer says this charge isn't that encumbrance.
    guard = _guarding_match(txn)
    anyway = bool(request.POST.get(form.add_prefix('settle_anyway')))
    if guard is not None and not anyway:
        if wants_json:
            return JsonResponse({'ok': False, 'reference': txn.reference,
                                 'errors': {'settle_anyway': [guard.guard_message]}}, status=400)
        messages.error(request, "%s: %s" % (txn.reference, guard.guard_message))
        return HttpResponseRedirect(redirect_to)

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
    saved_past = [item for item in written if item.rule not in TICKED_RULES]
    if saved_past:
        message = "%s Saved past %s; it is on the entry's page and the Overrides report." % (
            message, "a check" if len(saved_past) == 1 else "%s checks" % len(saved_past))
    if gave_back:
        # A second change the Treasurer didn't ask for in so many words.
        message = ("%s %s is encumbered again on “%s”: the purchase it credits was drawn from it, "
                   "and Workday still holds %s open, so the supplier should bill again."
                   % (message, dollars(gave_back), gave_to.description, entry.refund_of.po_line.reference))

    if wants_json:
        txn.refresh_from_db()
        return JsonResponse({
            'ok': True,
            'reference': txn.reference,
            'message': message,
            'warning': bool(gave_back or saved_past),
            'settled': settled,
            # False when a partial split leaves work behind, so the row stays.
            'done': txn.is_fully_allocated,
            'unallocated': str(txn.unallocated_amount),
        })

    (messages.warning if gave_back or saved_past else messages.success)(request, message)
    return HttpResponseRedirect(redirect_to)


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
@permission_required('finance.edit_subledger', raise_exception=True)
def encumbrance(request, pk=None):
    """
    Add (or change) an encumbrance: money set aside for a purchase Workday has
    not seen yet, in one or more lines.
    """
    instance = get_object_or_404(Encumbrance, pk=pk) if pk is not None else None
    data = request.POST if request.method == 'POST' else None
    form = EncumbranceForm(data, request.FILES or None, instance=instance)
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
        encumbrance_date=header.logged_on, encumbrance_description=description)
    override, fixes_needed = OverrideForm(prefix='override'), False
    if data is not None:
        posted = OverrideForm(data, prefix='override')
        acknowledge([line.instance for line in formset.forms], posted.acknowledged())

    # Both validated, so a bad line and a missing description show together.
    if data is not None and formset.is_valid() and form_ok:
        with transaction.atomic(), reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Encumbrance added" if instance is None else "Encumbrance updated")
            header = form.save(commit=False)
            if instance is None:
                header.created_by = request.user
            header.save()
            formset.instance = header
            for line in formset.save(commit=False):
                line.encumbrance = header
                if line.pk is None:
                    line.created_by = request.user
                line.full_clean()
                line.save()
            for line in formset.deleted_objects:
                line.delete()
            # A line nobody touched still follows a new description when it
            # only ever had the old one.
            if old_description is not None and old_description != header.description:
                for line in header.open_lines().filter(description=old_description):
                    line.description = header.description
                    line.full_clean()
                    line.save()
            # Every open line was validated, so every check was asked.
            written = record_overrides([line.instance for line in formset.forms],
                                       posted.reason_given, request.user)

        lines = list(header.open_lines())
        total = abs(sum((money(line.amount) for line in lines), ZERO))
        messages.success(
            request,
            "Encumbered %s%s. %s Pending until the matching Workday line is imported. "
            "That line will then offer it under “Already encumbered?” in the queue."
            % (dollars(total), " across %s lines" % len(lines) if len(lines) > 1 else "",
               "It stays"))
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
        'overrides': overrides_for(list(instance.open_lines())) if instance else [],
    }
    context.update(filter_context(request))
    return render(request, 'finance/encumbrance.html', context)


@login_required
@permission_required('finance.edit_subledger', raise_exception=True)
@require_POST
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


def _name_a_few(labels, limit=5):
    """
    ``"A, B, C and 4 more"``: enough to recognize, not enough to scroll.

    A bulk action's report has to name the rows it did not finish, or the
    Treasurer has to go and find them; naming forty of them in a banner means
    nobody reads any.
    """
    labels = list(labels)
    named = ", ".join(labels[:limit])
    if len(labels) > limit:
        named += " and %s more" % (len(labels) - limit)
    return named


def _charged_to(entry):
    """ Where an encumbrance line charges its money, as a message names it. """
    return str(entry.fr_line_target or entry.fund_source or "the encumbrance's fund")


def _over_encumbered(needed, encumbered, left, entry):
    """
    The warning for a line that needed more than was encumbered for it, or ``''``.

    Said for any amount over, however small: a charge the encumbrance stretched
    over is still money nobody encumbered, and it should be seen every time. ``left`` is what the line still has to settle afterwards: the
    part the encumbrance did not stretch over. ``entry`` is the line that took
    the stretch, for where the extra was charged.
    """
    over = abs(money(needed)) - abs(money(encumbered))
    if over <= 0:
        return ''
    left = abs(money(left))
    stretched = over - left
    note = " The charge was %s more than was encumbered" % dollars(over)
    if stretched > 0 and left:
        return note + (": %s of it is charged to %s with the encumbrance, and %s of this line "
                       "is left to settle." % (dollars(stretched), _charged_to(entry), dollars(left)))
    if stretched > 0:
        return note + ", and the extra is charged to %s with the encumbrance." % _charged_to(entry)
    return note + ": %s of this line is left to settle." % dollars(left)


def _draw_message(txn, entry, reserved, drawn, exhausted, settled):
    """
    What one drawdown did, in a sentence, and whether it is a warning.

    Says all three of what the line took, what the reservation has left, and
    what the line still needs, because any of them can be non-obvious after a
    draw: a reservation spanning ten lines is neither used up nor
    untouched, and the Treasurer has no other way to see where it stands
    without going and looking.

    :returns: ``(message, warn)``; ``warn`` when the line needed more than
        was encumbered; see :func:`_over_encumbered`.
    """
    took = abs(money(drawn))
    estimate = abs(money(reserved))
    left = abs(money(txn.unallocated_amount))
    verb = "settled against" if settled else "matched to"

    if exhausted:
        message = "%s %s an encumbrance of %s." % (txn.reference, verb, dollars(estimate))
    else:
        message = ("%s %s %s of a %s encumbrance, and %s stays encumbered."
                   % (txn.reference, verb, dollars(took), dollars(estimate),
                      dollars(estimate - took)))

    # The line is left with something to settle only when it needed more than
    # the encumbrance held, so the warning says that too.
    warning = _over_encumbered(took + left, estimate, left, entry)
    return message + warning, bool(warning)


def _encumbrance_draw(reserved, remaining, stretch=True):
    """
    How much of one reservation this bank line takes, and whether that ends it.

    Three shapes, and the arithmetic has to tell them apart because charging the
    wrong one of them to a budget line is invisible afterwards. Everything here
    is negative (money going out) so the comparisons are on magnitude.

    * **The reservation is larger than the line.** One encumbrance covering ten
      invoice lines is the ordinary case: somebody reserves what the whole job
      will cost and Workday delivers it a line at a time. The line takes what it
      needs and the reservation stays open for the rest.
    * **The line is larger, but not by much.** An estimate is a round number and
      an invoice is not, so $200.00 reserved against $203.55 charged is the
      estimate being an estimate. The reservation covers the line and closes.
    * **The line is larger by a lot.** A $200 reservation is not evidence about
      a $2,000 charge. It covers the $200 it was written for and the rest of the
      line stays in the queue to be routed on its own: silently swallowing the
      difference would charge the budget line $1,800 nobody reserved, which is
      the exact failure this whole feature exists to prevent.

    With ``stretch`` off, the second shape is treated as the third: the
    reservation covers what it says and no more. See
    :func:`draw_whole_encumbrance`, where only the last line may stretch.
    Either way the callers warn about the second and third shapes; see
    :func:`_over_encumbered`.

    :returns: ``(draw, exhausted)``; what this line takes, and whether the
        reservation has nothing left afterwards.
    """
    reserved, remaining = money(reserved), money(remaining)
    if abs(reserved) > abs(remaining):
        return remaining, False
    if not stretch:
        return reserved, True
    # Within the tolerance the difference is estimate noise, so the reservation
    # stretches to cover the line; beyond it, it covers only what it says.
    slack = abs(money(remaining)) * ENCUMBRANCE_CLOSE_ENOUGH
    covers_the_line = abs(remaining - reserved) <= slack
    return (remaining if covers_the_line else reserved), True


def _matched_description(txn):
    """
    What an encumbrance line reads as once it is an entry on ``txn``.

    The Workday memo, the same way the queue's own form fills it in. The
    encumbrance's name was how the Treasurer found the reservation before the
    charge existed; once it has cleared, the memo says what the money actually
    bought, and the link back to the encumbrance is kept on the entry anyway.
    """
    return suggest_description(txn) or txn.description


def _slice_from_encumbrance(entry, txn, amount, user):
    """
    One bank line's share of a reservation, as its own ledger entry.

    Written when the reservation is bigger than the line and so survives it.
    The routing is copied, since somebody already decided what this money
    was for, but the receipt is not: it is evidence of
    a purchase that has cleared, and what is left reserved has not. Nor is the
    description: the entry reads as the Workday line does.

    ``created_by`` is the person allocating, while the reservation keeps whoever
    wrote it. The two are different facts and the ledger has room for both.
    """
    return ParsedTransaction(
        parent_transaction=txn,
        amount=amount,
        status=TransactionStatus.PENDING,
        effective_date=txn.accounting_date,
        description=_matched_description(txn),
        audit_explanation=entry.audit_explanation,
        is_projection=entry.is_projection,
        fund_source=entry.fund_source,
        lnl_spend_category=entry.lnl_spend_category,
        fr_line_target=entry.fr_line_target,
        project_tag=entry.project_tag,
        linked_event=entry.linked_event,
        encumbrance_id=entry.encumbrance_id,
        # So a credit on the same PO line can find what this drew, and give it back.
        po_line_id=entry.po_line_id,
        created_by=user,
    )


def draw_from_encumbrance(entry, txn, user, stretch=True, limit=None):
    """
    Charge as much of ``entry`` as ``txn`` accounts for against ``txn``.

    The reservation is the thing that persists. It keeps its primary key, its
    author and its whole revision history across every line it pays for, and
    shrinks as each one lands; only the line that finishes it off takes the row
    itself. That is what lets ten Workday lines map to one encumbrance without
    the reservation's identity churning underneath the Treasurer: it stays the
    same row in the picker, reading down towards zero.

    Raises ``ValidationError`` if the result would not be a legal entry, having
    written nothing: the caller runs inside an atomic revision.

    ``limit`` caps what this line may take, for a charge divided between
    several lines (:func:`draw_po_line`); otherwise it may take all it has left.

    :returns: ``(drawn, exhausted)``; how much this line took, and whether the
        reservation is now closed.
    """
    remaining = txn.unallocated_amount if limit is None else limit
    draw, exhausted = _encumbrance_draw(entry.amount, remaining, stretch=stretch)

    if not exhausted:
        # The reservation outlives this line, so the line gets a copy and the
        # reservation is written down by what it just paid for.
        slice_ = _slice_from_encumbrance(entry, txn, draw, user)
        # Whatever the encumbrance line was saved past, the money drawn from
        # it was too.
        inherit_overrides(slice_, entry)
        slice_.full_clean()
        slice_.save()
        record_overrides([slice_], '', user, rules=())
        entry.amount = money(entry.amount) - money(draw)
        entry.full_clean()
        entry.save()
        return draw, False

    # Nothing left over, so the reservation becomes this line's entry rather
    # than spawning one and deleting itself: the row keeps its history.
    entry.held_before_match = entry.amount
    entry.parent_transaction = txn
    entry.amount = draw
    entry.effective_date = txn.accounting_date
    entry.description = _matched_description(txn)
    entry.full_clean()
    entry.save()
    return draw, True


def draw_whole_encumbrance(lines, txn, user):
    """
    Charge every open line of one encumbrance to one bank line, in order.

    The ordinary case is an order charged to two funds that Workday delivers
    as one line: each encumbrance line becomes an entry for its own amount, on
    its own fund, and the bank line is divided the way the encumbrance was.

    Only the last line may stretch over an estimate's small difference. If
    every line could, a $480 line would stretch over a $500 charge on its own
    and leave the $20 line beside it encumbered for money already spent.

    :returns: ``[(line, drawn, exhausted)]`` for each line the bank line reached.
    """
    results = []
    for index, line in enumerate(lines):
        if not txn.unallocated_amount:
            break
        drawn, exhausted = draw_from_encumbrance(line, txn, user,
                                                 stretch=index == len(lines) - 1)
        results.append((line, drawn, exhausted))
    return results


def draw_po_line(lines, txn, user):
    """
    Charge one PO line's open encumbrance lines to the bill for that PO line.

    When the Treasurer split a PO line between funds (two thirds SGA, the
    rest Legacy) every bill for it is divided the same way, not "first line
    first": each line takes its share of the charge, and the last takes the
    rounding cent. A charge a little larger than what is encumbered (up to
    :data:`~finance.suggestions.ENCUMBRANCE_CLOSE_ENOUGH`) is divided whole, so
    each line stretches by the same fraction; a much larger one takes each line
    in full and leaves the rest in the queue, as a single match does.

    :returns: ``[(line, drawn, exhausted)]``, as :func:`draw_whole_encumbrance`.
    """
    total = sum((money(line.amount) for line in lines), ZERO)
    target = money(txn.unallocated_amount)
    if not total or not target:
        return []
    over = abs(target) - abs(total)
    divide = target if over <= abs(target) * ENCUMBRANCE_CLOSE_ENOUGH else total
    results, shared = [], ZERO
    for index, line in enumerate(lines):
        if index == len(lines) - 1:
            share = divide - shared
        else:
            share = money(divide * money(line.amount) / total)
            shared += share
        if not share:
            continue
        drawn, exhausted = draw_from_encumbrance(line, txn, user, limit=share)
        results.append((line, drawn, exhausted))
    return results


def _po_draw_message(txn, match, encumbered, results, settled):
    """
    What drawing a bill from its PO line's encumbrance did, and whether it is a
    warning: as for any match, plus a warning when the PO line is now charged
    past its order.
    """
    took = abs(sum((money(drawn) for _, drawn, _ in results), ZERO))
    message = "%s %s %s: %s from its encumbrance." % (
        txn.reference, "settled against" if settled else "matched to", match.po_line.reference,
        dollars(took))
    still = abs(sum((money(line.amount) for line in open_po_lines([match.po_line]).get(match.po_line.pk, [])),
                    ZERO))
    if still:
        message += " %s stays encumbered." % dollars(still)
    left = abs(money(txn.unallocated_amount))
    warning = _over_encumbered(took + left, encumbered, left, results[-1][0]) if results else ''
    over = over_order_warning(match.po_line)
    if over:
        warning = (warning + " " + over) if warning else " " + over
    return message + warning, bool(warning)


def _whole_draw_message(txn, header, encumbered, results, settled):
    """
    What matching a whole encumbrance did, in a sentence or two, and whether
    it is a warning. ``encumbered`` is what its lines held before the match.
    """
    took = abs(sum((money(drawn) for _, drawn, _ in results), ZERO))
    message = "%s %s “%s”: %s across %s line%s." % (
        txn.reference, "settled against" if settled else "matched to", header.description,
        dollars(took),
        len(results), '' if len(results) == 1 else 's')
    still = header.open_lines().count()
    if still:
        message += " %s line%s of it %s encumbered." % (
            still, '' if still == 1 else 's', 'stays' if still == 1 else 'stay')
    left = abs(money(txn.unallocated_amount))
    # Only the last line stretches, so the extra is charged the way it is.
    warning = _over_encumbered(took + left, encumbered, left, results[-1][0])
    return message + warning, bool(warning)


@login_required
@permission_required('finance.edit_subledger', raise_exception=True)
@require_POST
def match_encumbrance(request, pk):
    """
    Attach a pending encumbrance to the bank line that turned out to be it.

    This is the other half of :func:`encumbrance`, and the app once lacked it:
    the UI told the Treasurer an encumbrance "stays Pending until it is
    matched to an imported transaction", and nothing could do the matching.
    The consequence was not only a missing convenience: reconciling the
    imported line the ordinary way writes a *second* entry, so the funding
    request line was charged both the estimate and the actual, and the only
    sign of it was a balance quietly $200 short.

    Three things are settled here, all of which are wrong to leave to the
    person doing it:

    * **The amount becomes the actual.** An encumbrance is an estimate and the
      bank line is what happened, so the entry takes the line's unallocated
      remainder. An over-estimate keeps its difference reserved, and a line
      far larger than the estimate is covered only up to it; see
      ``_encumbrance_draw`` and :func:`draw_from_encumbrance`.
    * **The date becomes the accounting date.** ``effective_date`` is filled in
      only when blank, so an encumbrance carries the day it was *written*. A
      June reservation settling a July charge would otherwise stay in FY25
      while its bank line sits in FY26, splitting one purchase across two
      fiscal years on the ledger, the cash-flow chart and the award balance.
    * **Routing is left exactly as it was.** Somebody already decided what this
      money was for; the arrival of the invoice is not new information about
      that. The description is the exception: it becomes the Workday memo, as
      on any other settled line.
    """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    redirect_to = back_to(request, reverse('finance:queue'))
    wants_json = request.headers.get('x-requested-with') == 'XMLHttpRequest'

    def fail(message, status=400):
        if wants_json:
            return JsonResponse({'ok': False, 'reference': txn.reference,
                                 'message': message}, status=status)
        messages.error(request, message)
        return HttpResponseRedirect(redirect_to)

    # The picker's first option is "not encumbered", which is a real answer and
    # the common one: it just is not this button's answer. "all-<pk>" is a
    # whole encumbrance; a bare number is one of its lines.
    chosen = (request.POST.get('encumbrance') or '').strip()
    whole = chosen.startswith('all-') and chosen[4:].isdigit()
    # "po-<pk>" is a purchase order line's encumbrance, divided as the lines are.
    po = chosen.startswith('po-') and chosen[3:].isdigit()
    if not (whole or po or chosen.isdigit()):
        return fail("Pick an encumbrance from the list first, or settle %s with the form "
                    "below if it was never encumbered." % txn.reference)

    open_lines = ParsedTransaction.objects.filter(parent_transaction__isnull=True,
                                                  status=TransactionStatus.PENDING)
    match = None
    if po:
        lines = list(open_lines.filter(po_line_id=int(chosen[3:]), amount__lt=0)
                     .select_related('po_line__purchase_order').order_by('pk'))
        entry = lines[0] if lines else None
        if entry is not None:
            match = POMatch(entry.po_line, True, invoice_number(txn), lines)
    elif whole:
        header = Encumbrance.objects.filter(pk=int(chosen[4:])).first()
        lines = list(open_lines.filter(encumbrance=header).order_by('pk')) if header else []
        entry = lines[0] if lines else None
    else:
        entry = open_lines.filter(pk=int(chosen)).first()
    if entry is None:
        # Nearly always two people working the queue at once: the row was on
        # screen when the page rendered and matched by someone else since.
        return fail("That encumbrance is no longer pending. It may have been matched or "
                    "deleted already. Reload the queue and try again.", status=409)

    remaining = txn.unallocated_amount
    if not remaining:
        return fail("%s already has entries for its whole amount, so there is nothing left for an "
                    "encumbrance to cover." % txn.reference, status=409)
    if (remaining > 0) != (entry.amount > 0):
        # An encumbrance is always money out; a positive line is a receipt.
        return fail("%s is money coming in, and an encumbrance is for money going out."
                    % txn.reference)

    reserved = entry.amount
    encumbered = sum((money(line.amount) for line in lines), ZERO) if (whole or po) else reserved

    try:
        with transaction.atomic(), reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Matched to %s from the ingestion queue" % txn.reference)
            if po:
                results = draw_po_line(lines, txn, request.user)
            elif whole:
                results = draw_whole_encumbrance(lines, txn, request.user)
            else:
                drawn, exhausted = draw_from_encumbrance(entry, txn, request.user)
    except ValidationError as exc:
        # Attaching a parent brings the partition rules into play for the first
        # time, so a cross-partition encumbrance can fail here having been
        # perfectly valid as a standalone row.
        return fail("%s could not be matched: %s"
                    % (txn.reference, " ".join(exc.messages)))

    settled = txn.is_fully_allocated and request.user.has_perm('finance.settle_subledger')
    if settled:
        txn.settle()

    if po:
        message, warn = _po_draw_message(txn, match, encumbered, results, settled)
    elif whole:
        message, warn = _whole_draw_message(txn, header, encumbered, results, settled)
    else:
        message, warn = _draw_message(txn, entry, reserved, drawn, exhausted, settled)

    if wants_json:
        txn.refresh_from_db()
        # Undo is offered as after any other settle: it puts what came from the
        # encumbrance back on it (see unreconcile).
        return JsonResponse({
            'ok': True,
            'reference': txn.reference,
            'message': message,
            'warning': warn,
            'settled': settled,
            'done': txn.is_fully_allocated,
            'unallocated': str(txn.unallocated_amount),
        })

    (messages.warning if warn else messages.success)(request, message)
    return HttpResponseRedirect(redirect_to)


@login_required
@permission_required('finance.settle_subledger', raise_exception=True)
@require_POST
def settle(request, pk):
    """ Mark every slice of a fully-allocated bank line as Settled. """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    redirect_to = back_to(request, reverse('finance:queue'))
    try:
        txn.settle()
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return HttpResponseRedirect(redirect_to)
    messages.success(request, "%s settled." % txn.reference)
    return HttpResponseRedirect(redirect_to)


def _before_the_match(entry):
    """
    What ``entry`` held as an open encumbrance line, from its history, or ``None``.

    The newest version of it with no bank line. ``None`` for a slice drawn off a
    larger line, which was written already on its bank line, and for a row with
    no history from before its match.

    Good for the description, which a draw leaves alone, but not for the
    amount. Every draw in a bulk action is one revision, however it is
    written, because ``RevisionMiddleware`` wraps the whole request, and a
    revision keeps one version of a row. So the line seems to go straight from
    what it first held to its match. See ``ParsedTransaction.held_before_match``.
    """
    for version in Version.objects.get_for_object(entry):
        try:
            fields = version.field_dict
        except RevertError:                                 # pragma: no cover
            continue
        if fields.get('parent_transaction_id') is None:
            return fields
    return None


def _put_back_on_encumbrance(entry):
    """
    Return one entry that came from an encumbrance to it, as before the match.

    Two shapes, the two :func:`draw_from_encumbrance` writes:

    * **The encumbrance line itself**, which the match that finished it moved
      onto the bank line. It goes back to what it held just before that match,
      so an encumbrance the charge stretched over comes back at what was
      encumbered, not at what was charged, and to the description its history
      says it had.
    * **A slice drawn off a larger line.** Its money goes back onto that line
      if it is still open (the one on the same encumbrance with the same
      routing) and otherwise the slice becomes an open line again itself.
      A slice with a receipt on it stays a row of its own, so the receipt is
      kept.

    Either way the line is dated as every open line is: a purchase order's on
    the day the PO was raised (:func:`encumbrance_date`), any other on the day
    the encumbrance was logged.

    :returns: how much is encumbered again.
    """
    header = entry.encumbrance
    before = _before_the_match(entry)
    if before is None and not entry.receipt_file:
        line = header.open_lines().filter(
            po_line_id=entry.po_line_id,
            fund_source_id=entry.fund_source_id,
            lnl_spend_category_id=entry.lnl_spend_category_id,
            fr_line_target_id=entry.fr_line_target_id,
            project_tag_id=entry.project_tag_id,
            linked_event_id=entry.linked_event_id,
            is_projection=entry.is_projection).first()
        if line is not None:
            line.amount = money(line.amount) + money(entry.amount)
            line.full_clean()
            line.save()
            entry.delete()
            return money(entry.amount)

    entry.parent_transaction = None
    entry.status = TransactionStatus.PENDING
    # A purchase order's lines are dated the day the order was raised.
    entry.effective_date = (encumbrance_date(entry.po_line.purchase_order) if entry.po_line_id
                            else header.logged_on)
    if before is not None:
        # A row matched before held_before_match existed has only its history.
        entry.amount = (before['amount'] if entry.held_before_match is None
                        else entry.held_before_match)
        entry.description = before['description']
    else:
        entry.description = header.description
    entry.held_before_match = None
    entry.full_clean()
    entry.save()
    return money(entry.amount)


@login_required
@permission_required('finance.edit_subledger', raise_exception=True)
@require_POST
def unreconcile(request, pk):
    """
    Put a bank line back in the queue: delete its allocations, settled or not.

    Reconciling is a judgment call made twenty-five times in a sitting, and
    the moment you notice you filed one wrong is the moment right after you
    filed it. Without this the way back is to leave the queue, find the line
    in the ledger, open each slice and delete it one at a time through a
    confirmation page: five navigations to undo one click, which in practice
    meant the wrong answer stayed.

    The Workday line itself is never touched. It is immutable bank truth: only
    what LNL decided *about* it is being withdrawn, which is why this is a
    deletion of slices and not an edit of anything.

    The exception is an entry that came from an encumbrance. Deleting it would
    take the encumbrance with it (the description, the reason and the money
    somebody set aside weeks ago, none of which came from the bank line) so
    it is put back on the encumbrance instead (:func:`_put_back_on_encumbrance`),
    and the message is a warning that says both things happened.

    A bill marked paid from the payment being undone is marked unpaid again
    when what is left filed no longer covers it
    (:func:`finance.billing.unpay_uncovered`), and the warning says so too.
    """
    txn = get_object_or_404(WorkdayTransaction, pk=pk)
    redirect_to = back_to(request, reverse('finance:queue'))
    wants_json = request.headers.get('x-requested-with') == 'XMLHttpRequest'

    slices = list(txn.slices.all())
    if not slices:
        message = "%s had no entries." % txn.reference
        if wants_json:
            return JsonResponse({'ok': True, 'reference': txn.reference, 'message': message})
        messages.info(request, message)
        return HttpResponseRedirect(redirect_to)

    # Undoing a settled line unsettles it, which needs the same permission as
    # settling it did.
    if (any(s.status == TransactionStatus.SETTLED for s in slices)
            and not request.user.has_perm('finance.settle_subledger')):
        message = ("%s cannot be undone: it is settled, and you don't have permission to "
                   "unsettle it." % txn.reference)
        if wants_json:
            return JsonResponse({'ok': False, 'reference': txn.reference,
                                 'message': message}, status=403)
        messages.error(request, message)
        return HttpResponseRedirect(redirect_to)

    # A slice someone has since credited a refund against is load-bearing: the
    # refund exists to reverse *that* purchase, and the database refuses to
    # orphan it. Saying so beats a 500 from ProtectedError.
    refunded = [s for s in slices if s.refunds.exists()]
    if refunded:
        message = ("%s cannot be undone: %s of its entries %s a refund recorded against "
                   "%s. Remove the refund first."
                   % (txn.reference, len(refunded),
                      'has' if len(refunded) == 1 else 'have',
                      'it' if len(refunded) == 1 else 'them'))
        if wants_json:
            return JsonResponse({'ok': False, 'reference': txn.reference,
                                 'message': message}, status=409)
        messages.error(request, message)
        return HttpResponseRedirect(redirect_to)

    restored = {}
    taken_back = {}
    paid = bills_paid_from(slices)
    try:
        with transaction.atomic(), reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Settling undone: entries removed")
            for entry in slices:
                if entry.encumbrance_id is None:
                    # A supplier's credit that put money back on its bill's
                    # encumbrance takes it off again.
                    taken, header = take_back_from_encumbrance(entry)
                    if taken:
                        taken_back[header] = taken_back.get(header, ZERO) + taken
                    entry.delete()
                    continue
                header = entry.encumbrance
                restored[header] = restored.get(header, ZERO) + _put_back_on_encumbrance(entry)
            unpaid = unpay_uncovered(paid, request.user)
    except ValidationError as exc:                          # pragma: no cover
        message = "%s could not be undone: %s" % (txn.reference, " ".join(exc.messages))
        if wants_json:
            return JsonResponse({'ok': False, 'reference': txn.reference,
                                 'message': message}, status=409)
        messages.error(request, message)
        return HttpResponseRedirect(redirect_to)

    txn.refresh_from_db()
    message = ("Undone. %s is back in the queue with %s to settle."
               % (txn.reference, dollars(abs(txn.unallocated_amount))))
    if restored:
        # Unsettling the line and encumbering the money again are two changes,
        # and the second is easy to miss when you only meant the first.
        message = ("Undone. %s is unsettled and back in the queue with %s to settle, and its "
                   "%s restored: %s is encumbered again on %s."
                   % (txn.reference, dollars(abs(txn.unallocated_amount)),
                      "encumbrance was" if len(restored) == 1 else "encumbrances were",
                      dollars(abs(sum(restored.values(), ZERO))),
                      _name_a_few("“%s”" % header.description for header in restored)))
    if taken_back:
        message += (" %s is no longer encumbered on %s: the credit had put it back there."
                    % (dollars(sum(taken_back.values(), ZERO)),
                       _name_a_few("“%s”" % header.description for header in taken_back)))
    # A bill paid from this line is a third change, and as easy to miss.
    message = " ".join([message] + unpaid)
    warn = bool(restored or unpaid or taken_back)
    if wants_json:
        return JsonResponse({
            'ok': True,
            'reference': txn.reference,
            'message': message,
            'removed': len(slices),
            'warning': warn,
        })
    (messages.warning if warn else messages.success)(request, message)
    return HttpResponseRedirect(redirect_to)


@login_required
@permission_required('finance.edit_subledger', raise_exception=True)
@require_POST
def bulk_reconcile(request):
    """
    Reconcile every selected queue row with one set of answers.

    The per-row form is the right tool when the rows differ. When they do not
    (a dozen supply orders on one export, all Consumables out of Legacy)
    it asks the same two questions a dozen times, and the Treasurer
    answers them a dozen times identically. This is the ledger's bulk bar
    pointed at the queue.

    Each selected line gets one slice for whatever is still unallocated on it,
    which is exactly what :class:`ReconcileForm` does for a single row, so a
    part-allocated line is finished off rather than double-counted.

    The answers include a funding request line when the chosen fund draws on
    one: a dozen invoice lines against a single award is as ordinary a batch
    as a dozen supply orders out of Legacy. What that adds over
    the other fields is a rule they do not have: the request belongs to a
    fiscal year, and a row from the other side of a July is charged to it only
    if that was asked for.

    Every row is validated on its own and the failures are named. A bulk action
    must never be the thing that writes a row the rest of the app would have
    rejected: the same rule the ledger's bulk action follows.
    """
    form = BulkReconcileForm(request.POST)
    redirect_to = back_to(request, reverse('finance:queue'))

    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return HttpResponseRedirect(redirect_to)

    ids = form.selected_ids
    if not ids:
        messages.warning(request, "Nothing was selected.")
        return HttpResponseRedirect(redirect_to)

    lines = list(WorkdayTransaction.objects.filter(pk__in=ids))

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
               _name_a_few("%s on %s" % (t.reference, match.po_line.reference) for t, match in guarded),
               "it" if len(guarded) == 1 else "each",
               "its" if len(guarded) == 1 else "its own",
               "the charge" if len(guarded) == 1 else "a charge"))
        skipped = {t.pk for t, _ in guarded}
        lines = [t for t in lines if t.pk not in skipped]

    if not lines:
        return HttpResponseRedirect(redirect_to)

    can_settle = request.user.has_perm('finance.settle_subledger')
    done, settled, refused = 0, 0, []

    # Charging a batch to one funding request line is the ordinary way an award
    # gets spent, so the fund picker offers FR money and this is where the line
    # lands. The year rule is checked per row rather than once for the form: a
    # selection is whatever was ticked, which can straddle a July, and
    # ParsedTransaction.clean() does not police the year; only
    # BaseAllocationForm does, and that form is not in this path.
    line = form.cleaned_data.get('fr_line_target')
    line_year = line.funding_request.fiscal_year if line is not None else None
    cross_year_allowed = form.cleaned_data.get('allow_cross_year_fr')

    with reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("Settled in bulk from the ingestion queue")
        for txn in lines:
            entry_year = fiscal_year_for(txn.accounting_date)
            if line_year is not None and line_year != entry_year and not cross_year_allowed:
                refused.append((txn, ValidationError({'fr_line_target': [
                    "This is FY%s spending but %s is an FY%s %s. If that is right, "
                    "tick “Other year”."
                    % (str(entry_year)[-2:], line.funding_request.name, str(line_year)[-2:],
                       "budget" if line.funding_request.is_budget else "request")]})))
                continue

            remaining = txn.unallocated_amount
            entry = ParsedTransaction(
                parent_transaction=txn,
                amount=remaining if remaining else txn.net_amount,
                effective_date=txn.accounting_date,
                description=(txn.journal_line_memo or txn.description)[:255],
                fund_source=form.cleaned_data['fund_source'],
                lnl_spend_category=form.cleaned_data.get('lnl_spend_category'),
                project_tag=form.cleaned_data.get('project_tag'),
                fr_line_target=line,
                created_by=request.user)
            if line_year is not None and line_year != entry_year:
                # Ticked "Other year": recorded as an override, as on a row.
                note_override(entry, 'cross-year', (
                    "This is FY%s spending but %s is an FY%s %s."
                    % (str(entry_year)[-2:], line.funding_request.name, str(line_year)[-2:],
                       "budget" if line.funding_request.is_budget else "request")),
                    fingerprint=line.pk, reason="Ticked “Other year” on the queue's bulk bar")
            try:
                entry.full_clean()
            except ValidationError as exc:
                refused.append((txn, exc))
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
    for txn, exc in refused[:5]:
        messages.warning(request, "%s unchanged: %s" % (txn.reference, bulk_refusal(exc)))
    if len(refused) > 5:
        messages.warning(request, "...and %s more the settings would have invalidated."
                         % (len(refused) - 5))
    return HttpResponseRedirect(redirect_to)


@login_required
@permission_required('finance.edit_subledger', raise_exception=True)
@require_POST
def bulk_match_encumbrance(request):
    """
    Draw one reservation down across every selected queue row.

    One encumbrance written for a job, delivered by Workday as ten invoice
    lines, is the ordinary shape of a big purchase, and matching them one at
    a time is the same repetition the bulk bar exists to remove, with a running
    balance to keep in your head between clicks.

    Oldest line first, because that is the order the money actually left and it
    makes the drawdown reproducible: the same selection and the same reservation
    always produce the same allocation, whichever order the rows were ticked in.

    Stops when the reservation runs out and names the lines left over. A
    reservation is evidence about the purchase it was written for, not about
    whatever else is on the same export. The line that finishes it may stretch
    it over a small difference, as a single match does, and every way the
    selection needed more than was encumbered is said as a warning.
    """
    form = BulkEncumbranceForm(request.POST)
    redirect_to = back_to(request, reverse('finance:queue'))

    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return HttpResponseRedirect(redirect_to)

    entry = form.cleaned_data.get('encumbrance')
    if entry is None:
        messages.error(request, "Pick the encumbrance to draw from.")
        return HttpResponseRedirect(redirect_to)

    ids = form.selected_ids
    if not ids:
        messages.warning(request, "Nothing was selected.")
        return HttpResponseRedirect(redirect_to)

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
        return HttpResponseRedirect(redirect_to)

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
                refused.append((txn, exc))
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

    # Everything below is the selection needing more than was encumbered, so
    # each is a warning, however small.
    if stretched is not None:
        txn, extra = stretched
        messages.warning(
            request, "%s was %s more than was left on the encumbrance, and the extra is charged "
                     "to %s with it." % (txn.reference, dollars(extra), _charged_to(entry)))

    # A line the reservation reached but did not finish. It stays in the queue,
    # which is correct and easy to miss among nine that left it: the eye reads
    # "settled 9" and stops.
    short = [(t, t.unallocated_amount) for t, _ in covered if t.unallocated_amount]
    if short:
        messages.warning(
            request, "The encumbrance did not cover all of %s: %s. %s still in the queue."
            % ("one line" if len(short) == 1 else "%s lines" % len(short),
               _name_a_few("%s (%s left)" % (t.reference, dollars(abs(money(left))))
                           for t, left in short),
               "It is" if len(short) == 1 else "They are"))

    # The lines the reservation did not reach. Named rather than counted: the
    # Treasurer has to route them by hand and needs to know which.
    if untouched:
        messages.warning(
            request, "The encumbrance ran out before %s line%s: %s. Settle %s on %s own."
            % (len(untouched), '' if len(untouched) == 1 else 's',
               _name_a_few(t.reference for t in untouched),
               'it' if len(untouched) == 1 else 'them',
               'its' if len(untouched) == 1 else 'their'))

    for txn, exc in refused[:5]:
        messages.warning(request, "%s unchanged: %s" % (txn.reference, " ".join(exc.messages)))
    if len(refused) > 5:
        messages.warning(request, "...and %s more the encumbrance would have invalidated."
                         % (len(refused) - 5))

    return HttpResponseRedirect(redirect_to)


@login_required
@permission_required('finance.edit_subledger', raise_exception=True)
@require_POST
def bulk_match_purchase_orders(request):
    """
    *Match & settle all*: draw every listed bill from its PO line's encumbrance.

    Only the lines the queue listed, and each one only if it is still an exact
    match with money encumbered: the page may be stale, and two people can
    work the queue at once. Oldest first, so two bills on one PO line draw in
    the order the money left. Each uses the same draw, stretch and warnings as
    a single *Match & settle*, and each can be undone on its own.
    """
    redirect_to = back_to(request, reverse('finance:queue'))
    ids = [int(pk) for pk in (request.POST.get('selected') or '').split(',') if pk.strip().isdigit()]
    if not ids:
        messages.warning(request, "Nothing was listed to match.")
        return HttpResponseRedirect(redirect_to)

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
            # Fresh, because an earlier bill on the same PO line drew on them.
            open_lines = open_po_lines([match.po_line]).get(match.po_line.pk, [])
            if not open_lines:
                refused.append("%s (%s has nothing left encumbered)" % (txn.reference, match.po_line.reference))
                continue
            match = POMatch(match.po_line, True, match.invoice, open_lines)
            encumbered = -match.encumbered
            try:
                with transaction.atomic():
                    results = draw_po_line(open_lines, txn, request.user)
            except ValidationError as exc:
                refused.append("%s (%s)" % (txn.reference, " ".join(exc.messages)))
                continue
            matched += 1
            total += abs(sum((money(drawn) for _, drawn, _ in results), ZERO))
            done = can_settle and txn.is_fully_allocated
            if done:
                txn.settle()
                settled += 1
            message, warn = _po_draw_message(txn, match, encumbered, results, done)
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
                         % (_name_a_few(refused), 'it' if len(refused) == 1 else 'them',
                            'its' if len(refused) == 1 else 'their'))
    if gone:
        messages.info(request, "%s listed line%s no longer matched exactly, so %s left alone."
                      % (gone, '' if gone == 1 else 's', 'it was' if gone == 1 else 'they were'))
    return HttpResponseRedirect(redirect_to)
