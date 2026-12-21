"""
The *Ledger* tab: every entry, as a spreadsheet.

:data:`LEDGER_COLUMNS` lists every column the page can show and whether it is
shown by default; the column picker is built from it. The header and the
cells are written out in ``site_tmpl/finance/ledger.html``, keyed by the same
names (``data-col``), and ``SORTABLE`` says which columns sort. So adding
a column means an entry here, a ``<th>`` and a ``<td>`` in the template, an
entry in ``SORTABLE`` if it sorts, and a line in
:data:`LEDGER_CSV_COLUMNS` for the download. The bulk-action endpoint lives
here too, since it operates on exactly the rows the ledger's checkboxes select.

``?format=csv`` downloads every row the filters select rather than the page of
them on screen, with :data:`LEDGER_CSV_COLUMNS`: every column, since a
spreadsheet is where hidden columns get used.
"""
import csv
import io

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Case, F, IntegerField, Q, Sum, Value, When
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls.base import reverse
from django.views.decorators.http import require_POST

import reversion
from finance.checks import record_overrides
from finance.filters import FilterState, back_to, filter_context, get_filter_state
from finance.forms import BulkActionForm
from finance.locks import locks_books
from finance.models import (FundSource, MultiBilling, ParsedTransaction, ProjectTag, SpendCategory,
                            TransactionStatus, money)
from finance.reports import Period, csv_cell
from finance.views.reports import csv_response
from finance.views.shared import say_form_errors, say_refused

# Every column the spreadsheet can show: ``(key, label, shown by default)``.
# The key matches ``data-col`` in the template. ledger.js remembers each
# viewer's own choice of columns in localStorage.
LEDGER_COLUMNS = (
    ('date', 'Date', True),
    ('description', 'Description', True),
    ('payee', 'Payee', True),
    ('amount', 'Amount', True),
    ('type', 'Type', True),
    ('status', 'Status', True),
    ('partition', 'Partition', False),
    ('event', 'Event', True),
    ('client_type', 'Client type', False),
    ('services', 'Services', False),
    ('fund_source', 'Fund', True),
    ('spend_category', 'Spend category', True),
    ('fr_line', 'SGA line', False),
    ('project', 'Project', True),
    ('workday_ref', 'Workday ref', False),
    ('ledger_account', 'Ledger acct', False),
    ('receipt', 'Receipt', False),
)


def _request_label(entry):
    """ The funding request an entry names, by line or as SGA's payment. """
    line = entry.fr_line_target
    request = line.funding_request if line is not None else entry.funding_request
    if request is None:
        return ''
    return ('%s %s' % (request.reference, request.name)).strip()


def _workday(entry, attribute):
    """ An attribute of the bank line behind an entry; blank for an encumbrance. """
    parent = entry.parent_transaction
    return getattr(parent, attribute, '') if parent is not None else ''


#: The download's columns: ``(heading, how to read it off an entry)``.
LEDGER_CSV_COLUMNS = (
    ('Date', lambda e: e.effective_date.isoformat() if e.effective_date else ''),
    ('Description', lambda e: e.description),
    ('Payee', lambda e: e.payee_label),
    ('Amount', lambda e: '%.2f' % money(e.amount)),
    ('Type', lambda e: e.get_entry_type_display()),
    ('Status', lambda e: e.get_status_display()),
    ('Partition', lambda e: 'Projection' if e.is_projection else 'Event Production'),
    ('Event', lambda e: (e.linked_event.event_name if e.linked_event_id else
                         'Multi-bill: %s' % e.linked_multibill.display_name if e.linked_multibill_id
                         else '')),
    ('Client type',
     lambda e: e.client_type_display if e.linked_event_id or e.linked_multibill_id else ''),
    ('Fund', lambda e: e.fund_source.name if e.fund_source_id else ''),
    ('Spend category', lambda e: e.lnl_spend_category.name if e.lnl_spend_category_id else ''),
    ('Revenue source',
     lambda e: e.non_event_revenue_type.name if e.non_event_revenue_type_id else ''),
    ('Funding request', _request_label),
    ('SGA line', lambda e: e.fr_line_target.label if e.fr_line_target_id else ''),
    ('Project', lambda e: str(e.project_tag) if e.project_tag_id else ''),
    ('Workday reference', lambda e: _workday(e, 'reference')),
    ('Ledger account', lambda e: _workday(e, 'ledger_account')),
    ('Memo', lambda e: _workday(e, 'memo')),
    ('Note', lambda e: e.audit_explanation),
)


def _ledger_csv(entries, filename):
    """ ``entries`` as a CSV download, every column, in the order given. """
    out = io.StringIO()
    out.write('\ufeff')  # so Excel reads it as UTF-8; see finance.reports.as_csv
    writer = csv.writer(out)
    writer.writerow([heading for heading, _ in LEDGER_CSV_COLUMNS])
    for entry in entries.select_related('fund_source', 'lnl_spend_category',
                                        'non_event_revenue_type'):
        writer.writerow([csv_cell(read(entry) or '') for _, read in LEDGER_CSV_COLUMNS])
    return csv_response(out.getvalue(), filename)


def _rank(conditions):
    """ Each of ``conditions`` as its place in the list, for sorting on. """
    return Case(*[When(condition, then=Value(place)) for place, condition in enumerate(conditions)],
                output_field=IntegerField())


def _type_rank():
    """ The Type column as a number, in the order its dropdown lists the types. """
    return _rank([ParsedTransaction.entry_type_q(entry_type)
                  for entry_type in ParsedTransaction.ENTRY_TYPE_LABELS])


def _status_rank():
    """ The Status column as a number, in the order its dropdown lists the statuses. """
    return _rank([Q(status=value) for value, _ in TransactionStatus.choices])


#: How each sortable column sorts, keyed by its ``data-col``.
#:
#: ``by`` is what ascending runs through, most significant first. Where the
#: column has a filter on this page, ascending is the order that dropdown lists
#: things in: the types and statuses as listed, funds and categories by their
#: sort order then name, projects as their tree with each one's sub-projects
#: under it. The rest run A to Z, oldest first, or smallest first.
#:
#: ``blank`` picks out the rows with nothing in the column; a dash, or
#: "(untitled)". They go last whichever way the column runs, because a blank is
#: neither the start nor the end of anything.
#:
#: ``starts`` is the way a first click sorts: newest and largest first for the
#: date and the amount, which is what a ledger is read for, and from the top of
#: the list for everything else.
#:
#: Rows that tie stay newest first, as the ledger opens.
SORTABLE = {
    'date': {'by': ('effective_date',), 'starts': 'desc'},
    'description': {'by': ('description',), 'blank': Q(description='')},
    'amount': {'by': ('amount',), 'starts': 'desc'},
    'type': {'by': (_type_rank,)},
    'status': {'by': (_status_rank,)},
    'fund_source': {'by': ('fund_source__sort_order', 'fund_source__name'),
                    'blank': Q(fund_source__isnull=True)},
    'spend_category': {'by': ('lnl_spend_category__sort_order', 'lnl_spend_category__name'),
                       'blank': Q(lnl_spend_category__isnull=True)},
    'project': {'by': ('project_tag__tree_id', 'project_tag__lft'),
                'blank': Q(project_tag__isnull=True)},
}

SORT_DIRECTIONS = ('asc', 'desc')


def ledger_sort(params):
    """
    The column the ledger is sorted on and which way, from ``?sort=`` and
    ``?dir=``. A column that doesn't sort means the date, as the page opens;
    a missing or unknown direction means the way that column's first click
    goes. The header arrow and links are drawn from this, not from the
    address, so they always describe the rows on screen.
    """
    column = params.get('sort')
    if column not in SORTABLE:
        column = 'date'
    direction = params.get('dir')
    if direction not in SORT_DIRECTIONS:
        direction = SORTABLE[column].get('starts', 'asc')
    return column, direction


def ledger_order(column, direction):
    """ The ``order_by()`` arguments for the ledger sorted on ``column``, ``direction``. """
    spec = SORTABLE[column]
    order = []
    if 'blank' in spec:
        order.append(Case(When(spec['blank'], then=Value(1)), default=Value(0),
                          output_field=IntegerField()).asc())
    for key in spec['by']:
        expression = key() if callable(key) else F(key)
        order.append(expression.desc() if direction == 'desc' else expression.asc())
    if column == 'date':
        # The same day runs in the order the entries were written, the same
        # way round as the dates.
        order.append(F('pk').desc() if direction == 'desc' else F('pk').asc())
    else:
        order += [F('effective_date').desc(), F('pk').desc()]
    return order


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def ledger(request):
    """ The *Ledger* tab: every entry the filters select, a page at a time, or all of them as CSV. """
    state = get_filter_state(request)

    base = (ParsedTransaction.objects.select_related(
                'parent_transaction', 'project_tag', 'fr_line_target__funding_request',
                'funding_request', 'linked_event', 'linked_multibill__org',
                'po_line__purchase_order', 'fund_source', 'lnl_spend_category', 'non_event_revenue_type')
            .prefetch_related('linked_event__serviceinstance_set__service__category', 'linked_event__org',
                              'linked_multibill__events__serviceinstance_set__service__category'))

    # One event's entries, from the event P&L or the event's own page. Every
    # year of them: a late-June show is billed in July, so its revenue and its
    # rental sit in different fiscal years, and a year filter would show half
    # an event. The partition still applies; that is a question about the
    # entries, not about when they landed.
    # A payment linked to a multi-bill the event is on is one of its entries
    # too: the event takes its share of it.
    #
    # One multi-bill's entries are the same, for the bill: what is linked to
    # it, and to any event on it.
    event = _event_filter(request.GET.get('event'))
    multibill = None if event is not None else _multibill_filter(request.GET.get('multibill'))
    if event is not None:
        qs = FilterState(None, state.partition).apply(base).filter(
            Q(linked_event=event) | Q(linked_multibill__in=MultiBilling.objects.filter(events=event)))
    elif multibill is not None:
        qs = FilterState(None, state.partition).apply(base).filter(
            Q(linked_multibill=multibill) | Q(linked_event__in=multibill.events.all()))
    else:
        qs = state.apply(base)

    # -- text search --------------------------------------------------------
    query = (request.GET.get('q') or '').strip()
    if query:
        qs = qs.filter(
            Q(description__icontains=query) |
            Q(audit_explanation__icontains=query) |
            Q(parent_transaction__supplier__icontains=query) |
            Q(parent_transaction__employee__icontains=query) |
            Q(parent_transaction__memo__icontains=query) |
            Q(parent_transaction__operational_transaction__icontains=query) |
            Q(linked_event__event_name__icontains=query) |
            Q(linked_multibill__name__icontains=query) |
            Q(project_tag__name__icontains=query))

    # -- facet filters ------------------------------------------------------
    status = request.GET.get('status')
    if status in dict(TransactionStatus.choices):
        qs = qs.filter(status=status)

    # Filtered by slug rather than primary key so links stay readable and
    # survive the rows being reordered or renamed in the admin.
    category = request.GET.get('category')
    if category:
        qs = qs.filter(lnl_spend_category__slug=category)

    fund = request.GET.get('fund')
    if fund:
        qs = qs.filter(fund_source__slug=fund)

    project = request.GET.get('project')
    if project and project.isdecimal():
        qs = qs.filter(project_tag_id=int(project))

    # Each type is exactly the rows whose Type column says it: "Expense"
    # leaves out refunds and encumbrances, which have types of their own.
    kind = request.GET.get('kind')
    if kind in ParsedTransaction.ENTRY_TYPE_LABELS:
        qs = qs.of_type(kind)

    # -- sorting ------------------------------------------------------------
    sort, direction = ledger_sort(request.GET)
    qs = qs.order_by(*ledger_order(sort, direction))

    if request.GET.get('format') == 'csv':
        if event is not None:
            part = 'event-%s' % event.pk
        elif multibill is not None:
            part = 'multibill-%s' % multibill.pk
        elif state.fiscal_year:
            part = Period(fiscal_year=state.fiscal_year).file_part
        else:
            part = 'all-years'
        return _ledger_csv(qs, 'lnl-ledger-%s.csv' % part)

    net_total = money(qs.aggregate(net=Sum('amount'))['net'])
    revenue_total = money(qs.revenue().aggregate(t=Sum('amount'))['t'])
    expense_total = -money(qs.expenses().aggregate(t=Sum('amount'))['t'])

    paginator = Paginator(qs, 100)
    page = paginator.get_page(request.GET.get('page'))

    # Preserve every filter except page when building pagination links.
    params = request.GET.copy()
    params.pop('page', None)

    bulk_form = BulkActionForm()
    if not request.user.has_perm('finance.settle_subledger'):
        bulk_form.fields['action'].choices = [
            choice for choice in bulk_form.fields['action'].choices if choice[0] != 'status']

    context = {
        'h2': "Ledger",
        'fin_page': 'ledger',
        'page_obj': page,
        # A receipt is only for those allowed to see receipts, so its column
        # isn't offered to anyone else.
        'columns': [column for column in LEDGER_COLUMNS
                    if column[0] != 'receipt'
                    or request.user.has_perm('finance.view_subledger_receipts')],
        'result_count': paginator.count,
        'net_total': net_total,
        'revenue_total': revenue_total,
        'expense_total': expense_total,
        'query': query,
        'sort': sort,
        'dir': direction,
        'sort_starts': {column: spec.get('starts', 'asc') for column, spec in SORTABLE.items()},
        'querystring': params.urlencode(),
        'type_choices': list(ParsedTransaction.ENTRY_TYPE_LABELS.items()),
        'status_choices': TransactionStatus.choices,
        'category_choices': [(c.slug, c.name) for c in SpendCategory.objects.active()],
        'fund_choices': [(f.slug, f.name) for f in FundSource.objects.active()],
        'projects': ProjectTag.objects.filter(archived=False),
        'active_filters': {
            'status': status, 'category': category, 'fund': fund,
            'project': project, 'kind': kind,
        },
        'filters_on': sum(map(bool, (query, status, category, fund, project, kind))),
        'event_filter': event,
        'event_clear_querystring': _without(params, 'event'),
        'multibill_filter': multibill,
        'multibill_clear_querystring': _without(params, 'multibill'),
        'bulk_form': bulk_form,
        'can_edit': request.user.has_perm('finance.edit_subledger'),
        'sees_receipts': request.user.has_perm('finance.view_subledger_receipts'),
    }
    context.update(filter_context(request))
    return render(request, 'finance/ledger.html', context)


def _event_filter(raw):
    """ The event an ``?event=<pk>`` names, or ``None`` for anything else. """
    from events.models import BaseEvent

    raw = (raw or '').strip()
    if not raw.isdecimal():
        return None
    return BaseEvent.objects.filter(pk=int(raw)).first()


def _multibill_filter(raw):
    """ The multi-bill a ``?multibill=<pk>`` names, or ``None`` for anything else. """
    raw = (raw or '').strip()
    if not raw.isdecimal():
        return None
    return MultiBilling.objects.filter(pk=int(raw)).prefetch_related('events').first()


def _without(params, key):
    """ ``params`` as a querystring with ``key`` taken out. """
    params = params.copy()
    params.pop(key, None)
    return params.urlencode()


@login_required
@permission_required('finance.edit_subledger', raise_exception=True)
@require_POST
@locks_books
def bulk_action(request):
    """ Backs the slide-up bulk action bar. """
    form = BulkActionForm(request.POST)
    redirect_to = back_to(request, reverse('finance:ledger'))

    if not form.is_valid():
        say_form_errors(request, form)
        return HttpResponseRedirect(redirect_to)

    ids = form.selected_ids
    if not ids:
        messages.warning(request, "Nothing was selected.")
        return HttpResponseRedirect(redirect_to)

    action = form.cleaned_data['action']
    value = form.cleaned_data[action]

    # Settling, or taking an entry back out of Settled, is a separate
    # permission from editing, and the bulk bar must not be a way around it.
    if action == 'status' and not request.user.has_perm('finance.settle_subledger'):
        messages.error(request, "You don't have permission to change whether entries are settled.")
        return HttpResponseRedirect(redirect_to)

    entries = _entries_to_change(request, list(ParsedTransaction.objects.filter(pk__in=ids)), action, value)
    if not entries:
        return HttpResponseRedirect(redirect_to)

    with reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("Bulk %s via ledger" % action.replace('_', ' '))
        updated, refused = 0, []
        for entry in entries:
            setattr(entry, action, value)
            try:
                # Validate each row rather than trusting the selection: a bulk
                # action must never be the thing that writes an entry the rest
                # of the app would have rejected.
                entry.full_clean()
            except ValidationError as exc:
                refused.append(("Entry #%s" % entry.pk, exc))
                continue
            entry.save()
            if action == 'fund_source':
                # Only the checks a fund decides: full_clean() doesn't ask the forms' own.
                record_overrides([entry], '', request.user,
                                 rules=('source-fund', 'sga-money-unnamed', 'sga-spending-no-line'))
            updated += 1

    if updated:
        messages.success(request, "Updated %s entr%s." % (updated, 'y' if updated == 1 else 'ies'))
    say_refused(request, refused, cause='change')
    return HttpResponseRedirect(redirect_to)


def _entries_to_change(request, entries, action, value):
    """
    The ticked ``entries`` the bulk bar can set ``action`` to ``value`` on,
    saying which it leaves alone and why.
    """
    # A refund is charged wherever its purchase is, and saving one puts it back
    # there, so changing its routing here could only be undone silently. One
    # whose purchase is ticked too moves with it, and isn't reported.
    if action in ParsedTransaction.REFUND_INHERITED:
        chosen = {entry.pk for entry in entries}
        refunds = [e for e in entries if e.refund_of_id]
        alone = [e for e in refunds if e.refund_of_id not in chosen]
        if alone:
            messages.warning(
                request,
                "%s refund%s skipped: a refund is charged where its purchase is. Change the "
                "purchase, and its refunds follow."
                % (len(alone), ' was' if len(alone) == 1 else 's were'))
        entries = [e for e in entries if not e.refund_of_id]

    # Expense routing on a revenue row is refused by a database constraint, so
    # without this a mixed selection takes the whole action down with a 500.
    # The fund is not expense routing: money coming in names one too.
    if action == 'lnl_spend_category':
        wrong_direction = [e for e in entries if e.is_revenue]
        if wrong_direction:
            messages.warning(
                request,
                "%s revenue entr%s skipped: a spend category is expense routing and cannot "
                "be used on money coming in."
                % (len(wrong_direction), 'y was' if len(wrong_direction) == 1 else 'ies were'))
            entries = [e for e in entries if not e.is_revenue]

    if action == 'fund_source':
        # Changing the fund out from under an entry that names an FR line would
        # break the pairing the model insists on.
        # The same goes for SGA's payment for a request.
        pinned = [e for e in entries if e.fr_line_target_id or e.funding_request_id]
        if pinned:
            messages.warning(
                request,
                "%s entr%s skipped: they are charged to a funding request, or are SGA's "
                "payment for one, so the fund has to stay as it is."
                % (len(pinned), 'y was' if len(pinned) == 1 else 'ies were'))
            entries = [e for e in entries
                       if not (e.fr_line_target_id or e.funding_request_id)]

    if action == 'status' and value == TransactionStatus.SETTLED:
        # Settling in bulk still has to respect the balance rule, so anything
        # that doesn't add up is reported rather than silently skipped.
        blocked, allowed = [], []
        for entry in entries:
            parent = entry.parent_transaction
            (allowed if parent is not None and parent.is_fully_allocated else blocked).append(entry)
        if blocked:
            messages.warning(
                request,
                "%s entr%s left Pending: their Workday lines still have money left to settle."
                % (len(blocked), 'y was' if len(blocked) == 1 else 'ies were'))
        entries = allowed
    return entries
