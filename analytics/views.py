"""The analytics page: one page of charts, for people with ``analytics.view_analytics``.

The view only reads what was asked for, loads the shows once and hands them to every chart in
``analytics.charts.CHARTS``. A chart's drawing, its table of figures and its CSV all come from the one answer its
function returns, so none can disagree with another. Every choice is in the address, so a view of the page can be
bookmarked or sent.
"""
import csv
import io

from django.contrib.auth.decorators import login_required, permission_required
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from events import terms
from events.models import BaseEvent
from events.visibility import visible_to
from finance.models import fiscal_year_for, money
from finance.reports import csv_cell

from . import charts
from .charts import CHARTS, Ask, Select

#: How many fiscal years the first chart can cover. The first is what the page opens on.
YEARS = ('3', '5', '10')
#: Everything the address can carry, so a form that changes one choice keeps the others.
PARAMS = ('years', 'projection', 'count', 'split', 'per', 'term')


def _one_of(params, name, allowed, default):
    value = params.get(name)
    return value if value in allowed else default


def _ask(params, today):
    """What the address asks for. Anything it asks for wrongly falls back to what the page opens on."""
    back = int(_one_of(params, 'years', YEARS, YEARS[0]))
    year = fiscal_year_for(today)
    started = charts.started_terms(today)
    term = (next((period for period in started if period.code == params.get('term')), None)
            or terms.term_for(today) or (started[0] if started else None))
    return Ask(today, tuple(range(year - back + 1, year + 1)),
               count=_one_of(params, 'count', charts.COUNTS, 'events'),
               split=_one_of(params, 'split', charts.SPLITS, 'kind'),
               per=_one_of(params, 'per', charts.PER, 'term'), term=term)


def _visible(user, work):
    """The ids of the loaded events this person may see by name, or None for all of them. One query."""
    if user.has_perm('events.view_hidden_event'):
        return None
    ids = [item.event.pk for item in work]
    return set(visible_to(user, BaseEvent.objects.filter(pk__in=ids)).values_list('pk', flat=True))


def _csv(chart, answer):
    """A chart's figures as a CSV file: the same answer the chart and its table are drawn from."""
    def cell(value):
        if value is None:
            return ''
        return '%.2f' % money(value) if answer.is_money else value

    out = io.StringIO()
    out.write('\ufeff')  # without it Excel misreads anything outside plain ASCII
    writer = csv.writer(out)
    writer.writerow([csv_cell(answer.first)] + [csv_cell(series.label) for series in answer.series])
    for label, values in answer.rows():
        writer.writerow([csv_cell(label)] + [cell(value) for value in values])
    response = HttpResponse(out.getvalue(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="lnl-analytics-%s.csv"' % chart.key
    return response


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def page(request):
    """The charts, or with ``?csv=`` and a chart's key, that chart's figures as a file."""
    ask = _ask(request.GET, timezone.localdate())
    wanted = request.GET.get('csv')
    asked = next((chart for chart in CHARTS if chart.key == wanted), None)
    if wanted and asked is None:
        raise Http404
    if asked is not None and not asked.all_years:
        # One chart's file doesn't load the older years only the first chart reads.
        ask.years = (ask.fiscal_year,)
    work = charts.load(ask, request.GET.get('projection'))
    ask.visible = _visible(request.user, charts.this_year(work, ask))
    if asked is not None:
        return _csv(asked, asked.answer(work, ask))

    cards = []
    for chart in CHARTS:
        answer = chart.answer(work, ask)
        selects = chart.selects(ask) if chart.selects else []
        cards.append({'chart': chart, 'answer': answer, 'title': answer.title or chart.title, 'selects': selects,
                      'names': [select.name for select in selects]})
    years = Select('years', 'Years', tuple((value, 'Last %s' % value) for value in YEARS), str(len(ask.years)))
    return render(request, 'analytics/charts.html', {
        'cards': cards,
        'tiles': charts.tiles(work, ask),
        'years': years,
        'kept': [(name, request.GET[name]) for name in PARAMS if request.GET.get(name)],
        'payload': {card['chart'].key: card['answer'].payload() for card in cards if not card['answer'].is_empty},
    })
