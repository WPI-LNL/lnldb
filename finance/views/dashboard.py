"""
The *Dashboard* tab.

This module is deliberately thin. Every number on the page is produced by
:mod:`finance.calculators`; the view's whole job is to run the active filter
state through those calculators and reshape the results into the JSON blobs
Chart.js expects. If a figure looks wrong, the bug is almost certainly in the
calculator, not here.
"""
from decimal import Decimal

from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Sum
from django.shortcuts import render

from finance.activity import CLIENT_GROUPS, Prices
from finance.balances import Books, statement
from finance.calculators import (billing_totals, cash_flow_by_month, client_retention,
                                 client_type_breakdown, event_billing_kept, event_pnl_rows,
                                 project_composition, revenue_by_client, revenue_by_source,
                                 revenue_rows, service_mix, sga_receivables, spend_by_category)
from finance.filters import filter_context, get_filter_state
from finance.models import (FundingKind, FundingRequest, LineTotals, ParsedTransaction,
                            TransactionStatus, WorkdayTransaction, books_start_date, current_fiscal_year,
                            money)


def _doughnut(rows, label_key='label'):
    """
    Shape a calculator result for Chart.js.

    Decimals become floats here rather than in the template: ``json_script``
    serializes Decimal as a *string*, which Chart.js would silently plot as
    zero.
    """
    return {
        'labels': [str(row[label_key]) for row in rows],
        'data': [float(row['amount']) for row in rows],
        'colors': [row['color'] for row in rows],
    }


def _funding_burndowns(state):
    """
    The open funding requests and budgets in the filter, each with its lines
    and the figures its burndown bar shows, budgets after the requests.

    A request is on one side whole. A budget's lines are each on a side of
    their own, so the side filter narrows a budget to that side's lines
    rather than keeping or dropping it whole.
    """
    # with_totals() puts the request's own figures in SQL; with_lines() does
    # the same for each line's spend. Both are aggregating properties, so a
    # plain prefetch of the allocations would not have been read by either.
    fr_qs = (FundingRequest.objects.filter(closed=False).with_totals().with_lines()
             .order_by('-kind', '-fiscal_year', 'name'))
    if state.projection_flag is not None:
        fr_qs = fr_qs.exclude(kind=FundingKind.REQUEST, is_projection=not state.projection_flag)
    if state.fiscal_year:
        fr_qs = fr_qs.filter(fiscal_year=state.fiscal_year)

    rows = []
    for fr in fr_qs:
        lines = list(fr.line_items.all())
        figures = fr
        if fr.is_budget and state.projection_flag is not None:
            figures = LineTotals.for_side(lines, state.projection_flag)
            if figures is None:
                continue
            lines = figures.lines
        rows.append({
            'obj': fr,
            'lines': lines,
            # None is ?: every line is pending SGA approval, which isn't $0.
            'awarded': figures.total_awarded if figures.approved_known else None,
            'spent': figures.total_spent,
            'remaining': figures.total_remaining,
            'percent': figures.percent_spent,
            'overspent': figures.is_overspent,
            'approved_known': figures.approved_known,
        })
    return rows


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def dashboard(request):
    """ The *Dashboard* tab: the year at a glance. """
    state = get_filter_state(request)
    fy, proj = state.fiscal_year, state.projection_flag

    # -- action banner: what still needs a human -----------------------------
    # Reconciliation state is resolved in SQL rather than by asking each row.
    unreconciled = list(state.apply_to_workday(
        WorkdayTransaction.objects.unreconciled()))
    pending_encumbrances = state.apply(
        ParsedTransaction.objects.filter(parent_transaction__isnull=True,
                                         status=TransactionStatus.PENDING)).count()

    # -- headline numbers ----------------------------------------------------
    entries = state.apply(ParsedTransaction.objects.all())
    # What SGA took back undoes income: off both, as on the Income and Spending report.
    taken_back = -money(entries.taken_back_by_sga().aggregate(t=Sum('amount'))['t'])
    revenue = money(entries.revenue().aggregate(t=Sum('amount'))['t']) - taken_back
    expense = -money(entries.spending().aggregate(t=Sum('amount'))['t']) - taken_back

    # -- what clients owe -----------------------------------------------------
    # First, as it prices the most events, and what follows shares the prices.
    prices = Prices()
    unpaid_bills = billing_totals(is_projection=proj, since=books_start_date(), prices=prices)

    # -- charts --------------------------------------------------------------

    categories = spend_by_category(fiscal_year=fy, is_projection=proj)
    cash_flow = cash_flow_by_month(fiscal_year=fy, is_projection=proj)

    # One enriched revenue pass feeds every revenue widget below rather than
    # re-resolving the polymorphic events once per widget.
    rev_rows = revenue_rows(fiscal_year=fy, is_projection=proj, prices=prices)
    clients = revenue_by_client(rows=rev_rows)
    client_types = client_type_breakdown(rows=rev_rows)
    for group in client_types:  # named as the reports name them: outside clients count with the departments
        group['label'] = CLIENT_GROUPS[group['key']]
    services = service_mix(rows=rev_rows)
    retention = client_retention(fy, proj, rows=rev_rows)

    # -- what is owed ----------------------------------------------------------
    # Today's balances whatever year the filter shows: what a fund holds, and
    # what LNL is owed, are questions about now.
    funds_now = statement(current_fiscal_year(), books=Books(prices))
    receivables = sga_receivables(statement_=funds_now)

    projects = project_composition(fiscal_year=fy, is_projection=proj)

    # Already worst-first, so the first five losses are the five biggest.
    event_losses = event_pnl_rows(fiscal_year=fy, is_projection=proj, flag='loss', prices=prices)[:5]

    context = {
        'h2': "Dashboard",
        'fin_page': 'dashboard',
        'unreconciled_count': len(unreconciled),
        # Gross, not net: a $350 deposit and a $475 invoice are two pieces of
        # work, not $125 of it. Netting them would understate the queue. Each
        # line's whole amount, as a line with entries and not yet settled is
        # still waiting, and leaving it out would read as $0 of work.
        'unreconciled_total': sum((abs(t.net_amount) for t in unreconciled),
                                  Decimal('0.00')),
        'pending_encumbrances': pending_encumbrances,
        'total_revenue': revenue,
        'total_expense': expense,
        'net_position': revenue - expense,
        'categories': categories,
        'category_total': sum((c['amount'] for c in categories), Decimal('0.00')),

        'cash_flow': cash_flow,
        'cash_flow_peak': max([r['revenue'] for r in cash_flow] +
                              [r['expense'] for r in cash_flow] + [Decimal('0.00')]),
        'clients': clients,
        'client_total': sum((c['amount'] for c in clients), Decimal('0.00')),
        # Bars are drawn relative to the biggest value so the leader fills the
        # track; the true share of total is shown as the percentage label.
        'client_max': max([c['amount'] for c in clients] + [Decimal('0.00')]),
        'client_types': client_types,
        'client_type_total': sum((c['amount'] for c in client_types), Decimal('0.00')),
        'client_type_shows': sum(c['shows'] for c in client_types),
        'services': services,
        'service_total': sum((s['amount'] for s in services), Decimal('0.00')),
        'projects': projects,
        'project_grand_total': sum((p['total'] for p in projects), Decimal('0.00')),
        'project_max': max([p['total'] for p in projects] + [Decimal('0.00')]),
        'event_losses': event_losses,
        'revenue_sources': revenue_by_source(fiscal_year=fy, is_projection=proj),
        'billing_kept': event_billing_kept(fiscal_year=fy, is_projection=proj),
        'retention': retention,
        'funds_now': funds_now,
        'owed_by_sga': receivables['owed'],
        'owed_by_clients': unpaid_bills['owed'],
        'owed_by_clients_count': unpaid_bills['unpaid'],
        'oldest_bill_days': unpaid_bills['oldest'],

        'chart_data': {
            'categories': _doughnut(categories),
            'client_types': _doughnut(client_types),
            'services': _doughnut(services),
            'cash_flow': {
                'labels': [r['label'] for r in cash_flow],
                'revenue': [float(r['revenue']) for r in cash_flow],
                'expense': [float(r['expense']) for r in cash_flow],
            },
        },

        'funding_requests': _funding_burndowns(state),
        'can_edit': request.user.has_perm('finance.edit_subledger'),
        'can_import': request.user.has_perm('finance.import_workdaytransaction'),
    }
    context.update(filter_context(request))
    return render(request, 'finance/dashboard.html', context)
