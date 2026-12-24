"""The analytics pages, a tab for each topic (Overview and Money), for people with ``analytics.view_analytics``.

Each view only reads what was asked for, loads the shows once and hands them to every chart in its tab's ``CHARTS``
(``analytics/charts.py``, ``analytics/money.py``). A chart's drawing, its table of figures and its CSV all come from the one answer its
function returns, so none can disagree with another. Every choice is in the address, so a view of the page can be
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
from events.models import BaseEvent
from events.visibility import visible_to
from finance.models import fiscal_year_for, money
from finance.reports import SERVICE_VALUE_NOTE, csv_cell
from finance.views.reports import csv_response

from . import charts, money as money_tab
from .charts import YEARS, Ask, Select

#: Whether service value has LNL's fee on hired-in gear added. The first is what the page opens on.
FEES = (('with', 'With rental fee'), ('without', 'Without rental fee'))
#: Everything the address can carry, so a form that changes one choice keeps the others.
PARAMS = ('years', 'fee', 'projection', 'count', 'split', 'per', 'term', 'against', 'typical')
#: How the figures are worked out, at the foot of every tab. What service value is, finance says for both.
NOTES = (
    SERVICE_VALUE_NOTE,
    "With rental fee adds LNL's fee on the gear hired in for an event, a percentage of what the gear cost, on events "
    "that were priced with one. Events on the original 15% discount were not. The gear's own cost is never counted. "
    "Service value in finance's reports always leaves the fee out, so choose Without rental fee to compare with them.",
    "With the rental fee, service value is close to what LNL's gross profit would be if every client were charged: "
    "crew are volunteers, hired-in gear is passed on at cost, and supplies such as tape and batteries are overhead. "
    "Overhead, and buying and repairing gear, still have to come out of it.",
    "Every approved event that has started counts. Canceled and test events are left out, and so is any kind of event "
    "set not to count in statistics.",
)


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
    others = [period.code for period in started if period != term]
    return Ask(today, tuple(range(year - back + 1, year + 1)),
               count=_one_of(params, 'count', charts.COUNTS, Ask.count),
               split=_one_of(params, 'split', charts.SPLITS, Ask.split),
               per=_one_of(params, 'per', charts.PER, Ask.per), term=term,
               against=_one_of(params, 'against', [charts.NOTHING, *others], charts.YEAR_BEFORE),
               rental_fee=params.get('fee') != 'without',
               typical=_one_of(params, 'typical', money_tab.TYPICAL, Ask.typical))


def _visible(user, work):
    """The ids of the loaded events this person may see by name, or None for all of them. One query."""
    if user.has_perm('events.view_hidden_event'):
        return None
    ids = [item.event.pk for item in work]
    return set(visible_to(user, BaseEvent.objects.filter(pk__in=ids)).values_list('pk', flat=True))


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


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def page(request):
    """The Overview tab, or with ``?csv=`` and a chart's key, that chart's figures as a file."""
    ask = _ask(request.GET, timezone.localdate())
    asked = _asked_for(request, charts.CHARTS)
    if asked is not None and not asked.all_years:
        # One chart's file doesn't load the older years only the first chart reads.
        ask.years = (ask.fiscal_year,)
    work = charts.load(ask, request.GET.get('projection'))
    ask.visible = _visible(request.user, charts.shows_this_year(work, ask))
    return _tab(request, 'Analytics', charts, work, ask, asked)


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def money_page(request):
    """The Money tab, or one of its charts as a file. Every figure on it is a price, so every show is loaded with them,
    and no terms are followed."""
    ask = _ask(request.GET, timezone.localdate())
    ask.term = None
    asked = _asked_for(request, money_tab.CHARTS)
    work = charts.load(ask, request.GET.get('projection'), priced=True)
    return _tab(request, 'Money', money_tab, work, ask, asked, [charts.years_select(ask)])


def _asked_for(request, offered):
    """The chart whose figures ``?csv=`` asks for, or None for the page. A key the tab doesn't have is a 404."""
    wanted = request.GET.get('csv')
    asked = next((chart for chart in offered if chart.key == wanted), None)
    if wanted and asked is None:
        raise Http404
    return asked


def _tab(request, title, tab, work, ask, asked, selects=()):
    """A tab drawn from its module's ``CHARTS``, ``tiles`` and ``NOTES``, or the one chart asked for as a file. ``selects`` are
    the choices at the top that change every chart on it, before the one every tab has."""
    if asked is not None:
        return _csv(asked, asked.answer(work, ask))
    cards = []
    for chart in tab.CHARTS:
        answer = chart.answer(work, ask)
        offered = chart.selects(ask) if chart.selects else []
        cards.append({'chart': chart, 'answer': answer, 'title': answer.title or chart.title, 'selects': offered,
                      'names': [select.name for select in offered]})
    page_selects = [*selects, Select('fee', 'Service value', FEES, 'with' if ask.rental_fee else 'without')]
    return render(request, 'analytics/charts.html', {
        'title': title,
        'cards': cards,
        'tiles': tab.tiles(work, ask),
        'notes': (*NOTES, *tab.NOTES),
        'selects': page_selects,
        'page_names': [select.name for select in page_selects],
        'kept': [(name, request.GET[name]) for name in PARAMS if request.GET.get(name)],
        'payload': {card['chart'].key: card['answer'].payload() for card in cards if not card['answer'].is_empty},
    })
