"""The analytics pages: a tab of charts for each topic, for people with ``analytics.view_analytics``.

One view draws every tab. It reads what was asked for, has the tab load what its charts need once, and hands that to
every chart in the tab's ``CHARTS``. A chart's drawing, its table of figures and its CSV all come from the one answer its
function returns, so none can disagree with another. Every choice is in the address, so a view of a page can be
bookmarked or sent.
"""
import csv
import io

from django.contrib.auth.decorators import login_required, permission_required
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from events import terms
from finance.models import fiscal_year_for, money
from finance.reports import csv_cell
from finance.views.reports import csv_response

from . import charts, clients, crew, overview, timing
from . import money as money_tab
from .charts import FUNDING, YEARS, Ask, Select
from .models import Milestone

#: Each tab's charts, by its key in ``urls.py``.
TABS = {'overview': overview, 'timing': timing, 'clients': clients, 'money': money_tab,
        'crew': crew}
#: Whether service value has LNL's fee on hired-in gear added. The first is what the page opens on.
FEES = (('with', 'With rental fee'), ('without', 'Without rental fee'))
#: What the address carries that isn't a choice to keep.
NOT_KEPT = ('csv',)


def _one_of(params, name, allowed, default):
    value = params.get(name)
    return value if value in allowed else default


def _ask(request, today, places):
    """What the address asks for. Anything it asks for wrongly falls back to what the page opens on."""
    params = request.GET
    back = int(_one_of(params, 'years', YEARS, YEARS[0]))
    year = fiscal_year_for(today)
    started = charts.started_terms(today)
    term = (next((period for period in started if period.code == params.get('term')), None)
            or terms.term_for(today) or (started[0] if started else None))
    building = _one_of(params, 'building', [str(pk) for pk, _ in places], None)
    others = [period.code for period in started if period != term]
    return Ask(today, tuple(range(year - back + 1, year + 1)),
               count=_one_of(params, 'count', charts.COUNTS, Ask.count),
               split=_one_of(params, 'split', overview.SPLITS, Ask.split),
               per=_one_of(params, 'per', charts.PER, Ask.per), term=term,
               against=_one_of(params, 'against', [charts.NOTHING, *others], charts.YEAR_BEFORE),
               rental_fee=params.get('fee') != 'without', partition=params.get('projection') or 'show',
               user=request.user, picks=params, building=int(building) if building else None)


def _csv(chart, answer):
    """A chart's figures as a CSV file: the same answer the chart and its table are drawn from."""
    def cell(value, is_money):
        if value is None:
            return ''
        return '%.2f' % money(value) if is_money else value

    out = io.StringIO()
    out.write('\ufeff')  # without it Excel misreads anything outside plain ASCII
    writer = csv.writer(out)
    writer.writerow([csv_cell(answer.first)] + [csv_cell(series.label) for series in answer.series])
    for label, values in answer.rows():
        writer.writerow([csv_cell(label)] + [cell(*each) for each in values])
    return csv_response(out.getvalue(), 'lnl-analytics-%s.csv' % chart.key)


def _selects(tab, ask, places):
    """The choices at the top of a tab, which change every chart on it: its own, the rental fee where it shows money, and
    the building and funding every tab can be narrowed to."""
    own = tab.selects(ask) if hasattr(tab, 'selects') else []
    fee = [Select('fee', 'Service value', FEES, 'with' if ask.rental_fee else 'without')]
    return [*own, *(fee if charts.VALUE_NOTES[0] in tab.NOTES else []), charts.building_select(ask, places),
            FUNDING.select(ask)]


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def page(request, key):
    """A tab, or with ``?csv=`` and a chart's key, that chart's figures as a file. A key the tab doesn't have is a 404."""
    tab = TABS[key]
    places = charts.buildings()
    ask = _ask(request, timezone.localdate(), places)
    wanted = request.GET.get('csv')
    asked = next((chart for chart in tab.CHARTS if chart.key == wanted), None)
    if wanted and asked is None:
        raise Http404
    if asked is not None and not asked.all_years:
        # One chart's file doesn't load the older years only another chart reads.
        ask.years = (ask.fiscal_year,)
    loaded = tab.load(ask)
    if asked is not None:
        return _csv(asked, asked.answer(loaded, ask))

    cards, milestones = [], list(Milestone.objects.all())
    for chart in tab.CHARTS:
        answer = chart.answer(loaded, ask)
        answer.mark(milestones)
        offered = chart.selects(ask) if chart.selects else []
        cards.append({'chart': chart, 'answer': answer, 'title': answer.title or chart.title, 'selects': offered,
                      'names': [select.name for select in offered]})
    selects = _selects(tab, ask, places)
    return render(request, 'analytics/charts.html', {
        'title': tab.TITLE,
        'cards': cards,
        'tiles': tab.tiles(loaded, ask),
        'notes': tab.NOTES,
        'selects': selects,
        'page_names': [select.name for select in selects],
        'kept': [(name, value) for name, value in request.GET.items() if value and name not in NOT_KEPT],
        'payload': {card['chart'].key: card['answer'].payload() for card in cards if not card['answer'].is_empty},
    })
