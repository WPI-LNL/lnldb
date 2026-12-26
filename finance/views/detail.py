"""
One bank line and the entries posted against it, and one entry on a page of
its own.

Two things make these more than templates. The first is splitting, on the
bank line's page: a single Workday line frequently pays for several
different things, and the formset below is what carves it up. A payment for
a multi-bill is split across its events here, and the page offers to mark
the bill paid when the split covers it. The second is the audit trail, on the
entry's page: django-reversion stores each save as an opaque field snapshot,
so the helpers here diff consecutive versions and translate database column
names back into the labels a Treasurer actually recognizes.
"""
import mimetypes
import os
from itertools import zip_longest

import reversion
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.serializers.base import DeserializationError
from django.db import transaction
from django.db.models import FileField, Q
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils.formats import date_format
from django.views.decorators.cache import never_cache
from reversion.errors import RevertError
from reversion.models import Version

from finance.billing import bill_closed, bills_paid_from, mark_paid_on_settling, payment_offer, unpay_uncovered
from finance.calculators import multibill_income, split_by_price
from finance.filters import filter_context
from finance.checks import (OverrideForm, acknowledge, note_override, overrides_for, record_overrides,
                            saved_past, stopped_page, take_formset_checks, unique_checks)
from finance.encumbrances import credit_spent_since, guarding_match, withdraw_entry
from finance.forms import AllocationForm, SplitFormSet, rows_and_blank, unname_receipt
from finance.locks import locks_books
from finance.models import (ZERO, Encumbrance, MultiBilling, ParsedTransaction, TransactionStatus,
                            WorkdayTransaction, dollars, money, own_fund_for_account)
from finance.purchase_orders import move_refunded_money
from finance.views.shared import EDIT_BOOKS, name_a_few
from helpers.util import row_id


#: The models that hold a receipt, by the name the receipt page's address gives them (their ``receipt_kind``).
RECEIPT_HOLDERS = {model.receipt_kind: model for model in (ParsedTransaction, Encumbrance)}
#: Shown in the browser tab; anything else is downloaded, so an uploaded web page never runs on the site.
SHOWN_INLINE = ('application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp')


@login_required
@permission_required(('finance.view_subledger', 'finance.view_subledger_receipts'), raise_exception=True)
@never_cache
def receipt(request, kind, pk):
    """
    An entry's or an encumbrance's receipt, for whoever may see the books and
    view uploaded receipts. Every link to a receipt comes here (models.ReceiptFieldFile), so
    both are checked on the file and not only on the link to it.
    """
    model = RECEIPT_HOLDERS.get(kind)
    if model is None:
        raise Http404
    holder = get_object_or_404(model, pk=pk)
    if not holder.receipt_file:
        raise Http404('No receipt is attached.')
    try:
        handle = holder.receipt_file.open('rb')
    except OSError:
        raise Http404('The receipt file is missing.') from None
    name = os.path.basename(holder.receipt_file.name)
    content_type = mimetypes.guess_type(name)[0] or 'application/octet-stream'
    return FileResponse(handle, filename=name, content_type=content_type,
                        as_attachment=content_type not in SHOWN_INLINE)


def _snapshot(version):
    """
    A version's field snapshot, or ``None`` if it can no longer be read.

    Reversion serializes each revision against the schema of the day, so a
    field that later changed shape leaves older snapshots undeserializable:
    a routing column that became a foreign key stored 'sga_fr' where an id is
    now expected. Those revisions are history and cannot be re-recorded, so the
    trail degrades to "saved this entry" rather than taking the page down.
    """
    try:
        return version.field_dict
    except (RevertError, DeserializationError):
        return None


def _changed_fields(before, after):
    """ ``(field, old, new)`` for each field two snapshots differ in; none when either can't be read. """
    if before is None or after is None:
        return []
    return [(key, before.get(key), value) for key, value in after.items()
            if key not in ('id', 'updated_on', 'created_on') and before.get(key) != value]


def _field_labels(instance):
    """
    ``{field: its label}`` for the trail. Keyed by *attname* as well as name:
    reversion snapshots a foreign key as ``lnl_spend_category_id``, and the
    trail must show the field's label, not the column's name.
    """
    labels = {}
    for field in instance._meta.get_fields():
        label = getattr(field, 'verbose_name', None)
        if label:
            labels[field.name] = labels[getattr(field, 'attname', field.name)] = label.title()
    return labels


def _audit_trail(instance, name_files=False, limit=50):
    """
    Human-readable change history from django-reversion.

    Reversion stores a full field snapshot per revision, so the trail is built
    by diffing consecutive versions and reporting only what actually moved.
    A link is named rather than given as the row's number. A file is "a file"
    unless ``name_files``, which is for whoever may view receipts, and never
    its folder.
    """
    versions = list(Version.objects.get_for_object(instance).select_related('revision__user')[:limit])
    entries = []
    field_labels = _field_labels(instance)
    links = {field.attname: field.related_model for field in instance._meta.concrete_fields if field.many_to_one}
    files = {field.attname for field in instance._meta.concrete_fields if isinstance(field, FileField)}
    linked = {}

    for version, previous in zip_longest(versions, versions[1:]):
        current_data = _snapshot(version)
        previous_data = _snapshot(previous) if previous is not None else None
        changes = []
        for key, old, new in _changed_fields(previous_data, current_data):
            if key in files:
                old, new = [(os.path.basename(str(value)) if name_files else 'a file') if value else None
                            for value in (old, new)]
            elif key in links:
                linked.setdefault(links[key], set()).update({old, new} - {None})
            changes.append({'key': key, 'field': field_labels.get(key, key.replace('_', ' ').title()),
                            'old': old, 'new': new})
        entries.append({
            'version': version,
            'user': version.revision.user,
            'date': version.revision.date_created,
            'comment': version.revision.get_comment(),
            'changes': changes,
            'is_creation': previous is None,
            'unreadable': current_data is None,
        })
    # Every row the trail names, in one query for each kind.
    rows = {model: model._base_manager.in_bulk(pks) for model, pks in linked.items()}
    for change in (change for entry in entries for change in entry['changes'] if change['key'] in links):
        for side in ('old', 'new'):
            if change[side] is not None:
                change[side] = str(rows[links[change['key']]].get(change[side], "deleted (#%s)" % change[side]))
    return entries


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
@locks_books
def transaction_detail(request, pk):
    """
    One bank line: immutable Workday data locked on the left, editable subledger
    metadata and the split interface on the right.
    """
    lines = WorkdayTransaction.objects.prefetch_related('slices__project_tag')
    if request.method != 'POST':
        # What the page says several times is added up once. A save adds it up again as it goes.
        lines = lines.with_allocation()
    txn = get_object_or_404(lines, pk=pk)
    can_edit = request.user.has_perm('finance.edit_subledger')
    bill_offer = None
    override, fixes_needed = OverrideForm(prefix='override'), False

    # The double-count guard, as in the queue: a bill on a PO line with money
    # encumbered is matched there, unless this charge isn't that encumbrance.
    guard = guarding_match(txn) if can_edit else None

    if request.method == 'POST' and can_edit:
        formset = SplitFormSet(request.POST, request.FILES, instance=txn, parent_transaction=txn,
                               can_settle=request.user.has_perm('finance.settle_subledger'))
        posted = OverrideForm(request.POST, prefix='override')
        acknowledge([form.instance for form in formset.forms], posted.acknowledged())
        # Only a new entry could count a guarded purchase twice.
        past_guard = guard if guard is not None and _adds_an_entry(formset) else None
        if past_guard is not None and not request.POST.get('settle_anyway'):
            messages.error(request, guard.guard_message)
        elif formset.is_valid():
            _save_split(request, txn, formset, past_guard, posted.reason_given)
            return HttpResponseRedirect(txn.get_absolute_url())
        else:
            checks = unique_checks(take_formset_checks(formset))
            for error in formset.non_form_errors():
                messages.error(request, error)
            override = posted.for_page(checks)
            override.missing_reason = bool(posted.ticked_without_reason and checks)
            # Not stopped_page(): a row being removed has nothing to fix.
            fixes_needed = bool(any(formset.errors) or formset.non_form_errors())
            offered = row_id(request.POST.get('bill_offered'))
            if offered is not None:
                bill_offer = _split_bill_offer(request, txn, MultiBilling.objects.filter(pk=offered).first())
    else:
        multibill = _multibill_to_split(request, txn)
        if multibill is None:
            formset = SplitFormSet(instance=txn, parent_transaction=txn)
        else:
            formset = _lay_out_multibill(request, txn, multibill)
            bill_offer = _split_bill_offer(request, txn, multibill)

    slices = list(txn.slices.select_related(
        'project_tag', 'lnl_spend_category', 'fund_source', 'non_event_revenue_type',
        'fr_line_target__funding_request', 'linked_event',
        'linked_multibill__org', 'funding_request').prefetch_related('linked_multibill__events'))

    context = {
        'h2': "Transaction %s" % txn.reference,
        'txn': txn,
        'slices': slices,
        # Undo settling puts these back on their encumbrance rather than
        # deleting them, and the page says so before it is clicked.
        'from_encumbrance': any(entry.encumbrance_id for entry in slices),
        'formset': formset,
        'blank_row': rows_and_blank(formset) if can_edit else None,
        'suggestions': formset.suggestions,
        'unallocated': txn.unallocated_amount,
        'is_balanced': txn.is_fully_allocated,
        'can_edit': can_edit,
        'can_settle': request.user.has_perm('finance.settle_subledger'),
        'can_remove_line': can_edit and request.user.has_perm('finance.import_workdaytransaction'),
        'bill_offer': bill_offer,
        'guard': guard,
        'override': override,
        'fixes_needed': fixes_needed,
        'overrides': overrides_for(slices),
        'worktags': _worktags(txn),
    }
    context.update(filter_context(request))
    return render(request, 'finance/transaction_detail.html', context)


def _worktags(txn):
    """ A bank line's worktags as ``[(label, value)]`` for its card, by label; none without a line. """
    tags = (txn.worktags_json or {}) if txn is not None else {}
    return sorted((key.replace('_', ' ').title(), value) for key, value in tags.items())


def _adds_an_entry(formset):
    """ Whether a split that can be saved has a new row in it. """
    return formset.is_valid() and any(
        form.has_changed() and not form.instance.pk and form.cleaned_data
        and not form.cleaned_data.get('DELETE')
        for form in formset.forms)


def _save_rows(request, txn, formset, past_guard, before, stay_settled):
    """
    Save the new and changed rows of a split of ``txn``. ``before`` are the
    line's entries as they were, and ``stay_settled`` the keys of those that
    are not to be left Pending.

    Returns ``(gave back, taken back)``, each ``{encumbrance: amount}``: what
    changing a refund did to the encumbrance its purchase was drawn from.
    """
    saved = {entry.pk: entry for entry in before}
    gave_back, taken_back = {}, {}
    for entry in formset.save(commit=False):
        entry.parent_transaction = txn
        if entry.created_by_id is None:
            entry.created_by = request.user
        entry.full_clean()
        # Checked above as Pending, against the other rows' new amounts; the
        # formset has made the whole line add up, which is all Settled asks.
        if entry.pk in stay_settled:
            entry.status = TransactionStatus.SETTLED
        is_new = entry.pk is None
        if past_guard is not None and is_new:
            note_override(entry, 'po-double-count', past_guard.guard_message,
                          fingerprint=past_guard.po_line.reference,
                          reason="Ticked Settle anyway: this charge isn't that encumbrance")
        entry.save()
        if is_new:
            # A new row is never a refund: that is chosen in the queue or on the entry's page.
            continue
        for header, amount in move_refunded_money(saved[entry.pk], entry, request.user).items():
            side = gave_back if amount > 0 else taken_back
            side[header] = side.get(header, ZERO) + abs(amount)
    return gave_back, taken_back


def _withdraw_removed(formset, taken_back, notes):
    """
    Take the rows a saved split removed off the line. An entry that came from
    an encumbrance goes back on it: returns ``{encumbrance: what was put
    back}``. What a removed credit had put on an encumbrance comes off it
    again, and is added to ``taken_back``; what is gone from it since is said in
    ``notes``.
    """
    restored = {}
    for removed in formset.deleted_objects:
        # Fetched again, without what the deleted row had typed in.
        entry = ParsedTransaction.objects.select_related('encumbrance').get(pk=removed.pk)
        put_back, taken, header = withdraw_entry(entry)
        if removed.encumbrance_id is not None:
            restored[header] = restored.get(header, ZERO) + put_back
            continue
        # Deleted, which is how record_overrides knows to pass it by.
        removed.pk = None
        if taken:
            taken_back[header] = taken_back.get(header, ZERO) + taken
        notes.extend(filter(None, [credit_spent_since(entry, taken)]))
    return restored


def _split_saved_words(txn, can_settle, was_settled):
    """ Where a saved split stands: settled, or waiting for someone who can settle it. """
    if can_settle:
        return 'Split saved and settled.'
    if not txn.slices.filter(status=TransactionStatus.PENDING).exists():
        return 'Split saved, and it stays settled.'
    if was_settled:
        return ('Split saved. Settled entries stay settled; the rest stay Pending until someone who can settle the '
                'line clicks Mark settled.')
    return 'Split saved. It stays Pending until someone who can settle it clicks Mark settled.'


def _save_split(request, txn, formset, past_guard, reason):
    """
    Save a valid split of ``txn``, settle it when this person can, and say
    everything that changed besides.

    ``past_guard`` is the PO match whose encumbrance the new rows were saved
    past, if any, and ``reason`` the *Save anyway* box's.
    """
    can_settle = request.user.has_perm('finance.settle_subledger')
    # Read from the database: SplitLineForm.clean() has set every row
    # to Pending, so that they are weighed together.
    before = list(txn.slices.all())
    was_settled = {entry.pk for entry in before if entry.status == TransactionStatus.SETTLED}
    paid = bills_paid_from(before)
    with transaction.atomic(), reversion.create_revision():
        reversion.set_user(request.user)
        rows = len([f for f in formset.forms if f.cleaned_data and not f.cleaned_data.get('DELETE')])
        comment = "Split purchase across %s entr%s" % (rows, 'y' if rows == 1 else 'ies')
        if past_guard is not None:
            comment += ", despite open encumbrance on %s" % past_guard.po_line.reference
        reversion.set_comment(comment)
        # Changing a settled entry doesn't unsettle it for someone who can't settle, as on its own page.
        gave_back, taken_back = _save_rows(request, txn, formset, past_guard, before,
                                           () if can_settle else was_settled)
        notes = []
        restored = _withdraw_removed(formset, taken_back, notes)
        notes += unpay_uncovered(paid, request.user)
        # Every check on every entry ran in this save.
        written = record_overrides([form.instance for form in formset.forms], reason, request.user)

    past = saved_past(written)
    if past:
        messages.warning(request, "Saved past %s. %s on the entr%s and on the Overrides report." % (
            "a check" if len(past) == 1 else "%s checks" % len(past),
            "It is" if len(past) == 1 else "They are",
            "y" if len(past) == 1 else "ies"))
    # It cannot be saved unless it balances, so it is finished: settled
    # now, as the queue settles a line it files whole. Left Pending for
    # someone without the permission, which keeps it in the queue.
    if can_settle:
        # Fetched with its slices prefetched, so it still believes it
        # has the ones it had before this save.
        txn.refresh_from_db()
        txn.settle()
    messages.success(request, _split_saved_words(txn, can_settle, was_settled))
    if restored:
        messages.warning(request, "%s encumbered again on %s: the entries removed came from "
                                  "%s, so their money was put back rather than deleted."
                         % (dollars(abs(sum(restored.values(), ZERO))),
                            name_a_few("“%s”" % header.description for header in restored),
                            "it" if len(restored) == 1 else "them"))
    _say_credit_moved(request, gave_back, taken_back)
    for note in notes:
        messages.warning(request, note)
    marked_paid = _mark_paid_on_split(request, txn)
    if marked_paid:
        messages.info(request, marked_paid)


def _say_credit_moved(request, gave_back, taken_back):
    """ What changed or removed refunds did to encumbrances, each ``{encumbrance: amount}``. """
    if gave_back:
        messages.warning(request, "%s encumbered again on %s: the purchase credited was drawn "
                                  "from it, and Workday still holds its order open, so the "
                                  "supplier should bill again."
                         % (dollars(sum(gave_back.values(), ZERO)),
                            name_a_few("“%s”" % header.description for header in gave_back)))
    if taken_back:
        messages.warning(request, "%s no longer encumbered on %s: the credit had put it back there."
                         % (dollars(sum(taken_back.values(), ZERO)),
                            name_a_few("“%s”" % header.description for header in taken_back)))


def _lay_out_multibill(request, txn, multibill):
    """
    The split form with one unsaved row to check for each show on
    ``multibill``. The POST builds its formset without them, so what is saved
    is what was submitted.
    """
    shares = _multibill_rows(txn, multibill)
    formset = SplitFormSet(instance=txn, parent_transaction=txn, initial=shares)
    formset.extra = len(shares)
    on_bill = len(multibill.events.all())
    across = ("the %s events" % on_bill if len(shares) == on_bill
              else "%s of the %s events (the others come to $0)" % (len(shares), on_bill))
    messages.info(request, "Laid out across %s on %s, the multi-bill sent %s, "
                           "each by its share. Check the amounts, then save."
                  % (across, multibill.display_name, date_format(multibill.date_billed, 'M j, Y')))
    return formset


def _split_bill_offer(request, txn, multibill):
    """
    The pre-ticked *Mark paid* box for a multi-bill whose payment this line
    is being split as, when filing it would cover the bill, or ``None``. Only
    for someone who can bill.
    """
    if multibill is None or not request.user.has_perm('events.bill_event'):
        return None
    return payment_offer(multibill, txn.net_amount, txn.accounting_date)


def _mark_paid_on_split(request, txn):
    """
    Mark the multi-bill paid when the split page's box was ticked, and say
    what happened, as a sentence or ``''``.

    Only when the split linked money to the bill's events and what has
    been received against them now covers it, dated the day the last of the
    money arrived: the rules the *Mark paid* form and the queue follow.
    """
    ticked = row_id(request.POST.get('mark_bill_paid'))
    if ticked is None or not request.user.has_perm('events.bill_event'):
        return ''
    bill = MultiBilling.objects.filter(pk=ticked).prefetch_related('events').first()
    if bill is None or bill.date_paid or bill_closed(bill):
        return ''
    shows = [event.pk for event in bill.events.all()]
    linked = txn.slices.filter(Q(linked_event_id__in=shows) | Q(linked_multibill=bill)).exists()
    return mark_paid_on_settling(bill, linked, "none of this line was linked to it or its events")


def _multibill_to_split(request, txn):
    """
    The multi-bill ``?multibill=`` asks to split this line across, or ``None``.

    Only for a deposit with nothing filed against it yet: laying the shares out
    over existing slices would ask the Treasurer to save a split that silently
    replaces what was already there.
    """
    raw = row_id(request.GET.get('multibill'))
    if raw is None or txn.net_amount <= 0:
        return None
    if txn.slices.exists():
        messages.warning(request, "This line already has entries. Undo them first to "
                                  "split it across a multi-bill.")
        return None
    return MultiBilling.objects.filter(pk=raw).prefetch_related('events').first()


def _multibill_rows(txn, multibill):
    """
    One unsaved split row per event on the bill, each with its share.

    The payment is shared by price (:func:`finance.calculators.split_by_price`),
    as a payment linked to the bill is (:func:`~finance.calculators.multibill_income`),
    so the rows add up to the bank line to the cent and each show's figures are
    the same either way. The whole bill paid gives each show what the P&L says
    it was billed; part of it gives each show its part, not the first shows
    their whole share and the last whatever is left, or less than nothing. A
    show whose share is $0 (one SGA pays for, with nothing to charge) gets
    no row: a slice cannot be $0, so its row could only be refused.
    """
    shares = split_by_price(multibill, txn.net_amount)
    fund = own_fund_for_account(txn.partition_code_label)
    rows = []
    for event in sorted(multibill.events.all(), key=lambda e: e.pk):
        rows.append({'amount': shares.get(event.pk, 0), 'description': event.event_name,
                     'linked_event': event.pk,
                     'fund_source': fund.pk if fund is not None else None})
    return [row for row in rows if row['amount']]


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
@locks_books
def entry_detail(request, pk):
    """ Focused edit of a single allocation slice, with its audit trail. """
    entry = get_object_or_404(
        ParsedTransaction.objects.select_related(
            'parent_transaction', 'linked_event', 'linked_multibill', 'project_tag',
            'fr_line_target__funding_request', 'refund_of'), pk=pk)
    can_edit = request.user.has_perm('finance.edit_subledger')
    override, fixes_needed, changed_since = OverrideForm(prefix='override'), False, None

    if request.method == 'POST' and can_edit:
        # Before the form writes what was typed onto the entry.
        paid = bills_paid_from([entry])
        before = ParsedTransaction.objects.select_related('refund_of').get(pk=entry.pk)
        form = AllocationForm(request.POST, request.FILES, instance=entry,
                              parent_transaction=entry.parent_transaction).sent_by(request)
        posted = OverrideForm(request.POST, prefix='override')
        acknowledge([form.instance], posted.acknowledged())
        if form.is_valid() and form.held_back():
            sent, entry = form, before
            form = AllocationForm(instance=entry, parent_transaction=entry.parent_transaction)
            changed_since = form.put_back(sent)
        elif form.is_valid():
            with reversion.create_revision():
                reversion.set_user(request.user)
                reversion.set_comment("Edited from the line item detail page")
                obj = form.save(commit=False)
                obj.full_clean()
                obj.save()
                moved = move_refunded_money(before, obj, request.user)
                unpaid = unpay_uncovered(paid, request.user)
                written = record_overrides([obj], posted.reason_given, request.user)
            if saved_past(written):
                messages.warning(request, "Saved past a check. It is on this page and on the "
                                          "Overrides report.")
            else:
                messages.success(request, "Saved.")
            _say_credit_moved(request, {header: amount for header, amount in moved.items() if amount > 0},
                              {header: -amount for header, amount in moved.items() if amount < 0})
            for note in unpaid:
                messages.warning(request, note)
            return HttpResponseRedirect(entry.get_absolute_url())
        else:
            override, fixes_needed = stopped_page(posted, form)
            # The form keeps what was typed. What the page says around it is what is saved.
            entry = before
    else:
        form = AllocationForm(instance=entry, parent_transaction=entry.parent_transaction)
    can_view_receipts = request.user.has_perm('finance.view_subledger_receipts')
    if not can_view_receipts:
        unname_receipt(form)

    context = {
        'h2': "Entry #%s" % entry.pk,
        'entry': entry,
        'txn': entry.parent_transaction,
        'form': form,
        'audit_trail': _audit_trail(entry, name_files=can_view_receipts),
        'can_edit': can_edit,
        'can_view_receipts': can_view_receipts,
        'worktags': _worktags(entry.parent_transaction),
        'multibill_shares': _multibill_shares_of(entry),
        'override': override,
        'fixes_needed': fixes_needed,
        'overrides': overrides_for([entry]),
        'changed_since': changed_since,
    }
    context.update(filter_context(request))
    return render(request, 'finance/entry_detail.html', context, status=409 if changed_since else 200)


def _multibill_shares_of(entry):
    """
    ``[(event, share)]`` of a multi-bill's payment, each event with what it is
    credited, as :func:`finance.calculators.multibill_income` shares it out.
    Empty for any other entry.
    """
    if not entry.linked_multibill_id:
        return []
    shares = multibill_income(ParsedTransaction.objects.filter(pk=entry.pk))
    return sorted(((event, share) for _, event, share in shares),
                  key=lambda pair: (pair[0].datetime_start, pair[0].pk))


def _why_not_removable(request, entry):
    """ Why ``entry`` can't be removed by this person, or ``None`` if it can. """
    # The database won't orphan a refund, so its purchase stays until the
    # refund goes.
    if entry.refunds.exists():
        return "This purchase has a refund recorded against it. Remove the refund first."
    if (entry.status == TransactionStatus.SETTLED
            and not request.user.has_perm('finance.settle_subledger')):
        return "This entry is settled, and you don't have permission to unsettle it."
    return None


def _cancel_open_line(entry, header):
    """
    Remove a line of an encumbrance still waiting for its Workday charge, and
    the encumbrance with its last line. Returns ``(the banner to say it with,
    what happened)``, as :func:`_take_off_line` does.
    """
    encumbered = dollars(abs(money(entry.amount)))
    entry.delete()
    if header.lines.exists():
        return messages.success, ("Removed a line of %s from the encumbrance “%s”: it is no longer encumbered. The "
                                  "rest of the encumbrance stays." % (encumbered, header.description))
    header.delete()
    return messages.success, "Deleted the encumbrance “%s”: %s is no longer encumbered." % (
        header.description, encumbered)


def _take_off_line(entry, header):
    """
    Take an entry off its Workday line: back onto ``header``, the encumbrance
    it was matched from, or else deleted. A second change to an encumbrance
    is a warning, so it is seen.
    """
    put_back, taken, taken_from = withdraw_entry(entry)
    if header is not None:
        return messages.warning, ("Entry removed, and its money put back on the encumbrance “%s”: %s is encumbered "
                                  "again. The Workday line itself is untouched."
                                  % (header.description, dollars(abs(put_back))))
    spent = credit_spent_since(entry, taken)
    if taken:
        return messages.warning, ("Entry removed. The Workday line itself is untouched, and %s is no longer encumbered "
                                  "on “%s”: this credit had put it back there. %s"
                                  % (dollars(taken), taken_from.description, spent)).strip()
    if spent:
        return messages.warning, "Entry removed. The Workday line itself is untouched. " + spent
    return messages.success, "Entry removed. The Workday line itself is untouched."


@login_required
@permission_required(EDIT_BOOKS, raise_exception=True)
@locks_books
def entry_delete(request, pk):
    """
    Remove an allocation slice. The parent bank line is never touched.

    Only what LNL decided *about* the money is withdrawn. The Workday row is
    immutable bank truth and keeps its own value, which is why removing a slice
    returns that amount to the unallocated remainder rather than making it
    disappear.

    .. note::

       The deletion itself leaves no new version. ``_save_revision`` in
       django-reversion drops any version whose row no longer exists (by
       design, since a version is a snapshot of something that is there) so
       adding the entry to the revision opened below would be silently
       discarded, which is why it is not tried. What does
       survive is everything recorded *before* the deletion: the entry's
       history stays queryable through
       ``Version.objects.get_for_object_reference(ParsedTransaction, pk)``,
       which is how a removed allocation can still be accounted for.

    Two things happen besides. An entry matched from an encumbrance goes
    back on it, as Undo puts it back, rather than taking the encumbered money
    with it. And a bill marked paid from this payment is marked unpaid again
    when what is still received no longer covers it.

    A line of an encumbrance still waiting for its Workday charge has no bank
    line to go back to: removing it cancels that much of the encumbrance, so a
    purchase that fell through never has to be matched to get rid of it. When
    it was the encumbrance's last line, the encumbrance goes too, as its own
    *Delete* would have done.
    """
    entry = get_object_or_404(ParsedTransaction.objects.select_related('encumbrance'), pk=pk)
    parent = entry.parent_transaction
    blocked = _why_not_removable(request, entry)
    header = entry.encumbrance
    open_line = header is not None and parent is None

    if request.method == 'POST':
        if blocked:
            messages.error(request, blocked)
            return HttpResponseRedirect(reverse('finance:entry-delete', args=[entry.pk]))
        paid = bills_paid_from([entry])
        with transaction.atomic(), reversion.create_revision():
            reversion.set_user(request.user)
            reversion.set_comment("Encumbrance line removed" if open_line else "Entry removed")
            say, words = _cancel_open_line(entry, header) if open_line else _take_off_line(entry, header)
            unpaid = unpay_uncovered(paid, request.user)
        say(request, words)
        for note in unpaid:
            messages.warning(request, note)
        return HttpResponseRedirect(
            parent.get_absolute_url() if parent else reverse('finance:ledger'))

    context = {
        'h2': "Remove this entry?",
        'entry': entry,
        'txn': parent,
        'blocked': blocked,
        # An open encumbrance line: the other lines of its encumbrance that
        # removing this one leaves behind, matched or not.
        'open_line': open_line,
        'other_lines': header.lines.exclude(pk=entry.pk).count() if open_line else 0,
        'encumbered': dollars(abs(money(entry.amount))),
    }
    context.update(filter_context(request))
    return render(request, 'finance/entry_confirm_delete.html', context)
