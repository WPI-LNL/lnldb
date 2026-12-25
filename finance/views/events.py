"""
What each event made or lost.

The question a Treasurer gets asked after a big show is "we hired a video wall
for that, did we come out ahead?" This page answers it for every event in the
selected year at once, from the entries linked to each event and its bill.
The arithmetic is :func:`finance.calculators.event_pnl_rows`, and the decisions
inside it are in the comment above ``_EVENT_REVENUE`` in that module.
"""
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.shortcuts import render

from finance.calculators import EVENT_FLAGS, event_pnl_rows, event_pnl_totals
from finance.filters import filter_context, get_filter_state
from finance.views.shared import ROWS_PAGE


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def event_pnl(request):
    """
    Every event in the selected year with its billed, received, cost and margin.

    ``?show=all`` adds events that were billed but have nothing linked yet. Off
    by default: until the queue's revenue is filed that is most of the year, and
    the events that cost money are what this page is for. ``?flag=<key>`` shows
    only the events carrying one of :data:`~finance.calculators.EVENT_FLAGS`.
    The rows are paged; the totals and each flag's count are of every one.
    """
    state = get_filter_state(request)
    show_all = request.GET.get('show') == 'all'
    flag = request.GET.get('flag')
    if flag not in EVENT_FLAGS:
        flag = None

    rows = event_pnl_rows(state.fiscal_year, state.projection_flag,
                          include_unlinked=show_all)
    # Totals describe the year, not whichever flag happens to be selected, so
    # they are taken before the rows are narrowed.
    totals = event_pnl_totals(rows)
    flag_counts = {key: sum(1 for r in rows if key in r['flag_keys']) for key in EVENT_FLAGS}
    if flag:
        rows = [r for r in rows if flag in r['flag_keys']]
    page = Paginator(rows, ROWS_PAGE).get_page(request.GET.get('page'))

    context = {
        'h2': "Events",
        'page': page,
        'rows': page.object_list,
        'totals': totals,
        'show_all': show_all,
        'active_flag': flag,
        'flag_options': [(key, label, flag_counts[key]) for key, label in EVENT_FLAGS.items()],
        # A flagged bill's Mark paid opens the billing form, which needs this.
        'can_mark_paid': request.user.has_perm('events.bill_event'),
    }
    context.update(filter_context(request))
    return render(request, 'finance/event_pnl.html', context)
