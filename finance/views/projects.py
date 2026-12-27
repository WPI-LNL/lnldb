"""
The *Projects* tab, and the *SGA Funding* tab with its requests and budgets.

Project tags are an MPTT forest, so the sidebar here shows the whole tree with
rollup totals while the main pane shows one branch. Funding requests and
budgets share the module because they are the other half of the same question:
a tag says what money was spent on, SGA's funding says what money was
promised for it.
"""
from decimal import Decimal

import reversion
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db.models import F, Prefetch, Sum
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse

from finance.calculators import sga_receivables
from finance.checks import (OverrideForm, acknowledge, overrides_for, record_overrides,
                            take_checks, take_formset_checks, unique_checks)
from finance.filters import back_to, filter_context, get_filter_state
from finance.forms import (BudgetCategoryFormSet, FRLineItemFormSet, FundingRequestForm,
                           ProjectTagForm, kind_for, rows_and_blank)
from finance.locks import locks_books
from finance.models import (FRLineItem, FundingKind, FundingRequest, LineTotals,
                            ParsedTransaction, ProjectTag, budget_name, current_fiscal_year,
                            money, project_tag_costs)
from finance.views.shared import ROWS_PAGE, counted


def _tree_context(state, selected=None, rollup=None):
    """
    The left sidebar: the whole project forest with live rollup totals.

    Tree figures are deliberately *lifetime* rather than fiscal-year scoped:
    a project like NEL26 spans years by definition, and scoping the browser to
    one FY would hide most of what the explorer exists to show.

    Costs come from :func:`finance.models.project_tag_costs` in one pass rather
    than from ``node.total_cost()`` per row: this sidebar renders every tag
    there is, and asking each one separately made the page cost a pair of
    queries per project. The caller passes the map in when it has already
    built one, since it needs the same figures for the pane on the right.

    Returns ``(tree, archived)``. Archived projects are not in the tree but
    in a list of their own, which the sidebar keeps folded at the bottom: an
    archived project is finished, not gone, and this is the one place to find
    it again. They are listed flat, each with the project it sits in, since
    its place in the tree may be among projects that are still live.
    """
    nodes = ProjectTag.objects.select_related('parent')
    if state.projection_flag is not None:
        nodes = nodes.filter(is_projection=state.projection_flag)

    if rollup is None:
        rollup = project_tag_costs()[1]

    # Resolved once rather than per row: it was a query inside the loop.
    ancestors = set()
    if selected is not None:
        ancestors = set(selected.get_ancestors().values_list('pk', flat=True))

    tree, archived = [], []
    for node in nodes:
        item = {
            'node': node,
            'depth': node.level,
            'cost': rollup.get(node.pk, Decimal('0.00')),
            'is_selected': selected is not None and node.pk == selected.pk,
            'is_ancestor': node.pk in ancestors,
        }
        (archived if node.archived else tree).append(item)
    archived.sort(key=lambda item: item['node'].name.lower())
    return tree, archived


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def project_explorer(request, pk=None):
    """
    The *Projects* tab, in two panes. Folder tree on the left, the filtered
    ledger for the selected node on the right.
    """
    state = get_filter_state(request)
    selected = get_object_or_404(ProjectTag, pk=pk) if pk is not None else None

    include_children = request.GET.get('children', '1') != '0'
    page, total, children = None, Decimal('0.00'), []
    lifetime = Decimal('0.00')

    # One pass for the sidebar, the lifetime figure and the child list, all of
    # which ask the same question of overlapping sets of nodes.
    direct_costs, rollup_costs = project_tag_costs()

    if selected is not None:
        costs = rollup_costs if include_children else direct_costs
        lifetime = costs.get(selected.pk, Decimal('0.00'))

        qs = selected.rollup_transactions(include_descendants=include_children)
        qs = state.apply(qs).select_related(
            'parent_transaction', 'project_tag', 'linked_event', 'lnl_spend_category', 'fund_source',
            'fr_line_target__funding_request').order_by('-effective_date', '-pk')
        # Every entry on one page to print, which has the total under it.
        size = max(qs.count(), 1) if request.GET.get('print') == '1' else ROWS_PAGE
        page = Paginator(qs, size).get_page(request.GET.get('page'))
        total = -money(qs.aggregate(t=Sum('amount'))['t'])

        for child in selected.get_children():
            children.append({'node': child,
                             'cost': rollup_costs.get(child.pk, Decimal('0.00'))})

    tree, archived = _tree_context(state, selected, rollup_costs)
    context = {
        'h2': selected.name if selected is not None else "Projects",
        'title_of': "Projects" if selected is not None else None,
        'tree': tree,
        'archived': archived,
        'selected': selected,
        'page': page,
        'entries': page.object_list if page is not None else [],
        'total_cost': total,
        'lifetime_cost': lifetime,
        'children': children,
        'include_children': include_children,
        'can_edit': request.user.has_perm('finance.manage_projecttag'),
    }
    context.update(filter_context(request))
    return render(request, 'finance/projects.html', context)


@login_required
@permission_required(('finance.view_subledger', 'finance.manage_projecttag'), raise_exception=True)
def project_edit(request, pk=None):
    """
    Create or change a project tag.

    ``pk`` is ``None`` on the "new tag" route and set on the edit route; the
    two share a template because the only difference is the heading.
    """
    instance = get_object_or_404(ProjectTag, pk=pk) if pk is not None else None

    if request.method == 'POST':
        form = ProjectTagForm(request.POST, instance=instance)
        if form.is_valid():
            with reversion.create_revision():
                reversion.set_user(request.user)
                reversion.set_comment("Project tag saved")
                tag = form.save()
            messages.success(request, "Saved %s." % tag)
            return HttpResponseRedirect(reverse('finance:projects-detail', args=[tag.pk]))
    else:
        form = ProjectTagForm(instance=instance)

    context = {
        'h2': "Add project" if instance is None else "Edit project",
        'title_of': instance.name if instance is not None else None,
        'cancel_url': reverse('finance:projects-detail', args=[instance.pk]) if instance is not None else reverse('finance:projects'),
        'back_label': instance.name if instance is not None else "Projects",
        'form': form,
        'instance': instance,
    }
    context.update(filter_context(request))
    return render(request, 'finance/project_form.html', context)


# ---------------------------------------------------------------------------
# SGA funding: funding requests and budgets
# ---------------------------------------------------------------------------

def budget_rows(state):
    """
    The Budget box: each budget in the filter, with its figures.

    The filter bar's side narrows the figures to that side's lines (a
    budget's lines are each Event Production or Projection) and leaves out a
    budget with no lines on it. What SGA deposited is the whole budget's
    whatever the side, since SGA deposits one sum.
    """
    budgets = FundingRequest.objects.budgets().with_totals().prefetch_related(
        Prefetch('line_items', queryset=FRLineItem.objects.with_spend()))
    if state.fiscal_year:
        budgets = budgets.filter(fiscal_year=state.fiscal_year)
    rows = []
    for budget in budgets:
        totals = LineTotals.for_side(list(budget.line_items.all()), state.projection_flag)
        if totals is not None:
            rows.append({'budget': budget, 'totals': totals})
    return rows


def budget_groups(budget, lines):
    """
    A budget's lines nested under their categories, in the categories' order,
    each with its subtotals. A category with no lines yet is listed too: the
    Treasurer made it. Lines with no category come last.

    Returns ``[{'category', 'lines', 'totals'}]``; ``category`` is ``None``
    for the uncategorized group.
    """
    by_category = {}
    for line in lines:
        by_category.setdefault(line.category_id, []).append(line)
    groups = []
    for category in budget.budget_categories.all():
        members = by_category.pop(category.pk, [])
        groups.append({'category': category, 'lines': members, 'totals': LineTotals(members)})
    leftover = [line for members in by_category.values() for line in members]
    if leftover:
        leftover.sort(key=lambda line: (line.sort_order, line.pk))
        groups.append({'category': None, 'lines': leftover, 'totals': LineTotals(leftover)})
    return groups


@login_required
@permission_required(('finance.view_subledger', 'finance.view_fundingrequest'), raise_exception=True)
def funding_list(request):
    """
    The SGA Funding tab: what SGA owes, every funding request for the
    selected year, and the year's budget, each with spend rolled up.

    ``with_totals()`` is what keeps this to a constant number of queries. The
    template asks every row for its approved, spent and remaining figures,
    and all three are aggregating properties, so a plain
    ``prefetch_related('line_items__allocations')`` bought nothing here, since
    an aggregate never reads a prefetch cache. The totals are computed in SQL
    alongside the rows instead.

    Closed requests are split off into a list the page keeps folded under
    the open ones: they are finished, so they are kept out of the way, but
    they stay on the page because SGA often pays for one after it is closed.
    """
    state = get_filter_state(request)
    qs = FundingRequest.objects.requests().with_totals()
    if state.fiscal_year:
        qs = qs.filter(fiscal_year=state.fiscal_year)
    if state.projection_flag is not None:
        qs = qs.filter(is_projection=state.projection_flag)
    requests, closed_requests = [], []
    for fr in qs:
        (closed_requests if fr.closed else requests).append(fr)

    context = {
        'h2': "SGA Funding",
        'requests': requests,
        'closed_requests': closed_requests,
        'budgets': budget_rows(state),
        # Across every year, whatever the filter says: SGA can owe on an FY26
        # request well into FY27, and that is exactly what this is for.
        'receivables': sga_receivables(),
        'can_edit': request.user.has_perm('finance.manage_fundingrequest'),
    }
    context.update(filter_context(request))
    return render(request, 'finance/funding_list.html', context)


@login_required
@permission_required(('finance.view_subledger', 'finance.view_fundingrequest'), raise_exception=True)
def funding_detail(request, pk):
    """
    One funding request or budget, line by line, with the entries charged to
    each line.

    The per-line dictionary is built here rather than in the template so that
    each property (``spent``, ``remaining``, ``percent_spent``) is evaluated
    exactly once: they are computed, not stored, and several of them hit the
    database.

    ``with_lines()`` annotates each line's spend in SQL, which is what makes
    "evaluated exactly once" cheap rather than merely tidy: without it every
    one of those three properties aggregates, because an aggregate does not
    read a prefetch cache.
    """
    fr = get_object_or_404(FundingRequest.objects.with_totals().with_lines(), pk=pk)
    if fr.is_budget:
        return budget_detail(request, fr)

    lines, entries = [], entries_by_line(fr, 'pk')
    for line in fr.line_items.all():
        lines.append({
            'obj': line,
            'spent': line.spent,
            'remaining': line.remaining,
            'percent': line.percent_spent,
            'overspent': line.is_overspent,
            'allocations': entries.get(line.pk, []),
        })

    context = {
        'h2': fr.name,
        'title_of': "SGA Funding",
        'fr': fr,
        'lines': lines,
        # SGA's own payments for the request: reimbursements, and anything it
        # took back.
        'payments': fr.sga_payments.select_related('parent_transaction')
                                   .order_by('-effective_date', '-pk'),
        'unreimbursed_since': fr.unreimbursed_since(),
        'can_edit': request.user.has_perm('finance.manage_fundingrequest'),
        # With no money on it, Edit changes the side; with money, this moves it all.
        'can_move': _can_move(request.user) and fr.has_money,
        'overrides': overrides_for([fr] + [line['obj'] for line in lines]),
    }
    context.update(filter_context(request))
    return render(request, 'finance/funding_detail.html', context)


def _can_move(user):
    """ Whether ``user`` may move a request or line to the other side with its money. """
    return user.has_perm('finance.manage_fundingrequest') and user.has_perm('finance.edit_subledger')


def entries_by_line(fr, same_day):
    """
    ``{line pk: its entries, newest first}`` for a request or a budget, which
    can run to a hundred lines: one query. ``same_day`` orders those of one day.
    """
    entries = {}
    for entry in (ParsedTransaction.objects.filter(fr_line_target__funding_request=fr)
                  .select_related('parent_transaction', 'project_tag')
                  .order_by('-effective_date', same_day)):
        entries.setdefault(entry.fr_line_target_id, []).append(entry)
    return entries


def budget_detail(request, budget):
    """
    One budget: its figures, what SGA has deposited, and its lines grouped by
    category.
    """
    lines = list(budget.line_items.all())
    entries = entries_by_line(budget, '-pk')
    for line in lines:
        line.entries = entries.get(line.pk, [])

    context = {
        'h2': budget.name,
        'title_of': "SGA Funding",
        'fr': budget,
        'totals': LineTotals(lines),
        'sides': [('Event Production',
                   LineTotals([line for line in lines if not line.is_projection])),
                  ('Projection', LineTotals([line for line in lines if line.is_projection]))],
        'groups': budget_groups(budget, lines),
        'unnumbered': [line for line in lines if not line.number],
        # SGA's own payments for the budget: the deposit, and money returned.
        'payments': budget.sga_payments.select_related('parent_transaction')
                                       .order_by('-effective_date', '-pk'),
        'can_edit': request.user.has_perm('finance.manage_fundingrequest'),
        'can_move': _can_move(request.user),
        'overrides': overrides_for([budget] + lines),
    }
    context.update(filter_context(request))
    return render(request, 'finance/budget_detail.html', context)


def _lines_in_order(instance):
    """
    The lines the edit form lists, in the order the request's page shows
    them: a budget's under its categories, in the categories' order.
    """
    lines = FRLineItem.objects.select_related('category')
    if instance is not None and instance.is_budget:
        return lines.order_by(F('category__sort_order').asc(nulls_last=True), 'category__name',
                              'sort_order', 'pk')
    return lines.order_by('sort_order', 'pk')


def _order_of(form):
    """ Where a line's row sits within its category, as the form says. """
    value = form['sort_order'].value()
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def category_blocks(formset, categories):
    """
    The line rows, nested under the category each belongs to, for the form.

    Each block is ``{'form', 'key', 'lines'}``: a category's form and the key
    its lines name it by, or ``None`` and ``''`` for the lines with no
    category, which always come last. A line names its category by key
    (:class:`finance.forms.FRLineItemForm`), so this works on a form sent
    back with errors as on a fresh one: including for categories added on
    the page and not saved yet. A line naming a category that is not there
    any more joins the lines with none.
    """
    blocks = []
    if categories is not None:
        ordered = sorted(enumerate(categories.forms),
                         key=lambda pair: (_order_of(pair[1]), pair[0]))
        for _, form in ordered:
            if form['DELETE'].value():
                continue
            key = form['key'].value() or ''
            if not key and form.instance.pk is not None:
                key = str(form.instance.pk)
            blocks.append({'form': form, 'key': str(key), 'lines': []})
    by_key = {block['key']: block for block in blocks if block['key']}
    loose = {'form': None, 'key': '', 'lines': []}
    for index, form in enumerate(formset.forms):
        key = str(form['category_key'].value() or '')
        # Saved lines in their order, then new ones in the order they came:
        # the page only ever adds a line at the end of its category.
        place = (form.instance.pk is None, _order_of(form), index)
        by_key.get(key, loose)['lines'].append((place, form))
    blocks.append(loose)
    for block in blocks:
        block['lines'] = [form for _, form in sorted(block['lines'], key=lambda pair: pair[0])]
    return blocks


@login_required
@permission_required(('finance.view_subledger', 'finance.manage_fundingrequest'), raise_exception=True)
@locks_books
def funding_edit(request, pk=None):
    """
    Edit a funding request or a budget: the header and its lines together.

    The formset is the interesting half: a request is meaningless without the
    lines that break it down, so both are validated before either is written.
    Each line and category says what is wrong beside itself, and one message at
    the top says to look for it.

    A budget has one more formset, for its categories: added, renamed,
    reordered and removed on the same page, with each line nested under one.
    A line names its category by a key the page gives it (see
    :func:`category_blocks`), since a category added on the page has no pk
    until it is saved.
    """
    instance = get_object_or_404(FundingRequest, pk=pk) if pk is not None else None
    lines = _lines_in_order(instance)
    categories = existing_budget = None
    override = OverrideForm(prefix='override')
    fixes_needed = False

    if request.method == 'POST':
        kind = kind_for(request.POST, instance)
        form = FundingRequestForm(request.POST, instance=instance)
        formset = FRLineItemFormSet(request.POST, instance=instance, kind=kind, queryset=lines)
        if instance is None:
            # One new request either way: what the lines' checks say about the
            # budget is about the record the header form is about to save.
            formset.instance = form.instance
        if kind == FundingKind.BUDGET and 'budget_categories-TOTAL_FORMS' in request.POST:
            categories = BudgetCategoryFormSet(request.POST, instance=instance,
                                               prefix='budget_categories')
        # The checks the page showed last time, if Save anyway was ticked
        # with a reason: those, and only those, are let through.
        posted = OverrideForm(request.POST, prefix='override')
        acknowledge([form.instance] + [line.instance for line in formset.forms],
                    posted.acknowledged())
        # Every part is validated before any is written, so a bad line cannot
        # leave the header saved and the lines rejected. Each is checked even
        # when an earlier one failed, so every error shows at once.
        valid = [form.is_valid(), formset.is_valid(),
                 categories is None or categories.is_valid()]
        if all(valid):
            fr = _save_request(request, kind, form, formset, categories, posted.reason_given)
            # The queue links here to add a request a memo quoted, and wants the row back afterwards.
            return HttpResponseRedirect(back_to(request, reverse('finance:fr-detail', args=[fr.pk])))

        # The checks go in the amber box; everything else is still to fix.
        checks = unique_checks(take_checks(form) + take_formset_checks(formset))
        formsets = [formset] + ([categories] if categories is not None else [])
        # A line or a category says what is wrong beside itself. One message here, as they are well down the page.
        if any(any(part.errors) for part in formsets):
            messages.error(request, "Fix the problems marked in red below.")
        for part in formsets:
            for error in part.non_form_errors():
                messages.error(request, error)
        fixes_needed = bool(form.errors or any(any(part.errors) or part.non_form_errors() for part in formsets))
        override = posted.for_page(checks)
        override.missing_reason = bool(posted.ticked_without_reason and checks)
        if any(tripped.rule == 'one-budget-a-year' for tripped in checks):
            existing_budget = (FundingRequest.objects.budgets()
                               .filter(fiscal_year=form.instance.fiscal_year or 0)
                               .exclude(pk=instance.pk if instance is not None else None)
                               .first())
    else:
        if instance is not None:
            kind, initial = instance.kind, {}
        else:
            kind, initial = _new_request(request.GET)
        form = FundingRequestForm(instance=instance, initial=initial)
        formset = FRLineItemFormSet(instance=instance, kind=kind, queryset=lines)

    # The categories are on the page whichever type it opens as, so switching
    # a new form to a budget has them to hand; a request's form hides
    # them.
    if categories is None:
        categories = BudgetCategoryFormSet(instance=instance, prefix='budget_categories')

    if instance is not None:
        h2 = "Edit budget" if instance.is_budget else "Edit funding request"
    else:
        h2 = "Add budget" if kind == FundingKind.BUDGET else "Add funding request"
    context = {
        'h2': h2,
        'title_of': instance.name if instance is not None else None,
        'cancel_url': reverse('finance:fr-detail', args=[instance.pk]) if instance is not None else reverse('finance:fr-list'),
        'back_label': instance.name if instance is not None else "SGA Funding",
        'form': form,
        'formset': formset,
        'categories': categories,
        'blank_line': rows_and_blank(formset),
        'blocks': category_blocks(formset, categories),
        'kind': kind,
        'is_budget': kind == FundingKind.BUDGET,
        'existing_budget': existing_budget,
        'instance': instance,
        'override': override,
        'fixes_needed': fixes_needed,
    }
    context.update(filter_context(request))
    return render(request, 'finance/funding_form.html', context)


def _new_request(asked):
    """
    ``(kind, initial answers)`` for a new request's form. It can arrive
    pre-filled from the memo that quoted it: the number, the name written after
    it, and the year the number says. A new budget starts named for its year.
    """
    kind = asked.get('kind')
    if kind not in FundingKind.values:
        kind = FundingKind.REQUEST
    initial = {key: asked[key] for key in ('reference', 'name', 'fiscal_year') if asked.get(key)}
    initial['kind'] = kind
    if kind == FundingKind.BUDGET:
        initial.setdefault('name', budget_name(initial.get('fiscal_year') or current_fiscal_year()))
    return kind, initial


def _save_request(request, kind, form, formset, categories, reason):
    """
    Save a valid request or budget with its lines, and say so. Returns it.

    The categories are saved first, and the lines then nested under what each
    key on the page turned out to be.
    """
    with reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("%s saved" % FundingKind(kind).label)
        fr = form.save()
        by_key = {'': None}
        if categories is not None:
            categories.instance = fr
            categories.save()
            by_key = categories.by_key()
        formset.instance = fr
        formset.assign_categories(by_key)
        formset.save()
        if not fr.is_budget:
            fr.line_items.update(number='', is_projection=False, category=None)
            fr.budget_categories.all().delete()
        # Every check on the request and its lines ran in this save.
        written = record_overrides([fr] + [line.instance for line in formset.forms], reason, request.user)
    if written:
        messages.warning(request, "Saved %s past %s. %s on the %s's page and on the Overrides report." % (
            fr.name, counted(len(written), "check"), "It is" if len(written) == 1 else "They are",
            "budget" if fr.is_budget else "request"))
    else:
        messages.success(request, "Saved %s." % fr.name)
    return fr
