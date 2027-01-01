"""The analytics pages: a tab of charts for each topic, for people with ``analytics.view_analytics``.

One view draws every tab. It reads what was asked for, has the tab load what its charts need once, and hands that to
every chart in the tab's ``CHARTS``. A chart's drawing, its table of figures and its CSV all come from the one answer its
function returns, so none can disagree with another. Every choice is in the address, so a view of a page can be
bookmarked or sent.
"""
import csv
import io

from ajax_select.fields import AutoCompleteSelectWidget
from django.contrib.auth.decorators import login_required, permission_required
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_GET

from events import terms
from events.models import Category, EventKind, Extra, Organization, Service
from finance.activity import Line
from finance.models import dollars, money
from finance.reports import csv_cell
from finance.downloads import csv_response

from . import charts, clients, crew, explore, finds, overview, reports, services, timing
from . import money as money_tab
from .charts import FUNDING, LISTED, TYPE, Select
from .models import Milestone

#: Each tab's module, by its key in ``urls.py``. What a tab has to have is at the top of ``charts.py``.
TABS = {'overview': overview, 'timing': timing, 'clients': clients, 'services': services, 'money': money_tab, 'crew': crew,
        'explore': explore}
#: What the partition switch can say (``events.models.projection_q``).
PARTITION = ('show', 'hide', 'only')
#: What the address carries that isn't a choice to keep.
NOT_KEPT = ('csv', 'client_text', 'page', 'format')
#: What a link to another page of analytics takes with it (``carried``), as the tab row does (``Area.carry``).
CARRIED = ('years', 'since', 'upto', 'terms', 'fee', 'building', 'funding', 'type', 'kind', 'service', 'item', 'client', 'projection')
#: What one of Explore's ready-made questions sets or clears.
PRESET_NAMES = ('count', 'split', 'and', 'per')
#: A table of colored cells with more columns than this is drawn across the whole page.
MANY_COLUMNS = 10
#: A Show menu this long has a box to find a name in.
LONG_MENU = 10


def _one_of(rows, asked_for):
    """The first of ``(id, name)`` rows whose id the address asks for, or a pair of Nones."""
    return next(((pk, name) for pk, name in rows if str(pk) == asked_for), (None, None))


def _extra_names(category):
    """One category's extras as the menu lists them under Add-ons: ``(id, name)``. A retired one says so, and two that
    still read the same each say their price, so no two lines of the menu are alike."""
    rows = list(Extra.objects.filter(category=category).order_by('name', 'pk').values_list('pk', 'name', 'disappear', 'cost'))
    names = [name + ' (retired)' * retired for _, name, retired, _ in rows]
    return [(pk, '%s, %s' % (name, dollars(cost)) if names.count(name) > 1 else name)
            for (pk, _, _, cost), name in zip(rows, names)]


def _item_select(ask, category, params):
    """The menu of one service category's services and extras, which narrows ``ask`` to the events that booked the one
    picked. Its values are a kind and an id (``service-12``), never a name: names repeat and change. One of another
    category, left in the address when the category changed, is every one of this category and no warning."""
    services = [('%s-%d' % (Line.SERVICE, pk), name)
                for pk, name in Service.objects.filter(category=category).order_by('longname').values_list('pk', 'longname')]
    extras = [('%s-%d' % (Line.EXTRA, pk), name) for pk, name in _extra_names(category)]
    every, asked_for = ('', 'Every one'), params.get('item', '')
    chosen = asked_for if asked_for in [value for value, _ in services + extras] else ''
    if chosen:
        kind, pk = chosen.split('-')
        ask.item = (kind, int(pk))
    return Select('item', 'Service or add-on', (every, *services, *extras), chosen, quiet=(asked_for,),
                  grouped=tuple(group for group in (('', (every,)), ('Services', tuple(services)), ('Add-ons', tuple(extras)))
                                if group[1]))


def _more(ask, params):
    """Narrow ``ask`` by the menus under More filters, and return them: who the events were
    for, their kinds, the service categories they booked and, with one category picked, one service or extra of it. Each
    of the first three takes several, and keeps the events that fit any of them. One client is asked for by a link and
    has a menu only then, to let go."""
    kinds = [(str(pk), name) for pk, name in EventKind.objects.values_list('pk', 'name')]
    services = [(str(pk), name) for pk, name in Category.objects.values_list('pk', 'name')]
    types = charts.several(TYPE.name, TYPE.label, TYPE.options, ask.picks.get(TYPE.name))
    kind = charts.several('kind', 'Kind of event', (('', 'Every kind'), *kinds), params.get('kind'))
    service = charts.several('service', 'Service', (('', 'Every service'), *services), params.get('service'))
    ask.types = tuple(dict(TYPE.options)[value] for value in types.picked) or None
    ask.kind = tuple(int(pk) for pk in kind.picked) or None
    ask.service = tuple(dict(services)[pk] for pk in service.picked) or None
    found = [types, kind, service]
    if len(service.picked) == 1:
        found.append(_item_select(ask, int(service.picked[0]), params))
    # No longer than an id is: the database refuses a number of thousands of digits.
    if params.get('client', '').isdecimal() and len(params['client']) < 10:
        ask.client, name = _one_of(Organization.objects.filter(pk=params['client']).values_list('pk', 'name'),
                                   params['client'])
        if ask.client is not None:
            # An id in an address is no leave to learn whose it is.
            name = name if charts.may_name(ask.user, ask.client) else 'One client'
            found.append(Select('client', 'Client', (('', 'Every client'), (str(ask.client), name)), str(ask.client)))
    return found


def _client_picker(ask):
    """The site's client picker (``events.lookups.OrgLookup``), with the client the page is narrowed to in it, for
    somebody who may look every client up (``events.view_org``, which the lookup asks for too). '' for anybody else, who
    narrows a page to a client by a link, as before."""
    if not ask.user.has_perm('events.view_org'):
        return ''
    return AutoCompleteSelectWidget('Orgs').render('client', ask.client, {'id': 'f-client', 'class': 'form-control'})


def _ask(request):
    """What the address asks for. Anything it asks for wrongly falls back to what the page opens on."""
    ask, params = charts.asked(request, narrows=True), request.GET
    ask.partition = params.get('projection') if params.get('projection') in PARTITION else 'show'
    started = charts.started_terms(ask.today)
    ask.term = (next((period for period in started if period.code == params.get('term')), None)
                or terms.term_for(ask.today) or (started[0] if started else None))
    if params.get('against') in [charts.NOTHING, *(period.code for period in started if period != ask.term)]:
        ask.against = params['against']
    return ask


def narrowed(request):
    """What a page narrowed by the bar every tab has is asked for: ``(the Ask, the Terms, Building and Funding
    menus, the ones under More filters)``. The tabs and the list of events both ask here, so they count the same events."""
    places = charts.buildings()
    ask = _ask(request)
    building = charts.building_select(ask, places, request.GET.get('building'))
    in_terms = charts.terms_select(ask, request.GET.get('terms'))
    more = _more(ask, request.GET)
    return ask, [in_terms, building, FUNDING.select(ask)], more


def bar(request, ask, top=(), more=(), picker='', years=True, settings=()):
    """What the bar under the tabs holds on a page of analytics (``_bar.html``): the years if the page takes them, the
    menus every tab has (``top``) with the partition switch, and the ones under More filters, with the client ``picker``
    in place of the menu that only lets a client go. ``chips`` is what is on that isn't how the page opens, each with the
    address that lets it go: those menus, and any of ``settings`` (a choice that follows the reader and may have no menu
    on this page, such as the rental fee)."""
    period = charts.period_selects(ask) if years else ()
    on = [select for select in (*top, *more, *settings) if select.is_set]
    return {
        'years': period, 'bar': list(top), 'client_picker': picker,
        # The picker stands in for the menu that only lets a client go: two boxes of one name would send both.
        'more': [select for select in more if not picker or select.name != 'client'],
        'more_open': any(select.is_set for select in more),
        'chips': [(select.label, select.words, _address(request.GET, {select.name: None})) for select in on],
        'chip_names': ' '.join(select.name for select in on),
        'clear': _address(request.GET, {select.name: None for select in on}),
        # How many years an older address asked for is let go with them: the first year says it now.
        'bar_names': [select.name for select in (*period, *top, *more)] + ([charts.YEARS.name] if years else []),
        'kept': [(name, value) for name, value in request.GET.items() if value and name not in NOT_KEPT],
        # For a link back to the tabs, so what the bar says goes with the reader.
        'carried': carried(request.GET),
    }


def _listed(ask, selects):
    """What narrows the page, as the list of events takes it in its address: each menu that isn't on its first choice,
    and the partition switch. A choice asked for wrongly narrows nothing, so it isn't passed on."""
    kept = {select.name: select.chosen for select in selects
            if select.name in LISTED and select.is_set}
    # The list counts service value as the page does, so a tile of it leads to events that add up to it.
    kept.update(charts.fee_kept(ask))
    return {**kept, 'projection': ask.partition} if ask.partition != 'show' else kept


#: What a chart's labels are (``Answer.first``) where the list of events can be narrowed to one of them: the name in
#: the address, and what gives each label's value there.
GROUPS = {
    'Building': ('building', lambda labels: _named(charts.buildings())),
    'Service': ('service', lambda labels: _named(Category.objects.values_list('pk', 'name'))),
    'Kind of event': ('kind', lambda labels: _named(EventKind.objects.values_list('pk', 'name'))),
    'Client type': (TYPE.name, lambda labels: {label: value for value, label in TYPE.options[1:]}),
    # A client's name is its own: no two have one.
    'Client': ('client', lambda labels: dict(Organization.objects.filter(name__in=labels).values_list('name', 'pk'))),
    # One category's services or extras (Services booked): the category and the one thing booked, as More filters has them.
    'Service or extra': ('service', lambda labels: _booked()),
}


def _booked():
    """What narrows the list of events to each service and extra, by its name: its category and itself. None for a name
    two of them have, as ``_named`` gives."""
    found = {}
    for model, name, kind in ((Service, 'longname', Line.SERVICE), (Extra, 'name', Line.EXTRA)):
        for pk, label, category in model.objects.values_list('pk', name, 'category'):
            found[label] = None if label in found else {'service': category, 'item': '%s-%d' % (kind, pk)}
    return found


def _named(rows):
    """The id of each name in ``(id, name)`` rows, and None for a name two rows have: a chart adds those up as one, and a
    link to one of them would list fewer events than its bar."""
    found = {}
    for pk, name in rows:
        found[name] = None if name in found else pk
    return found


def _group_links(kept, chart, answer, ask):
    """Where each label of a chart of buildings, services, kinds, client types or clients leads: that group's events in
    the days the chart covers, narrowed as the page is (``kept``). None for a label that is no one group (Other), and for
    every service on a page already narrowed to a service or to one thing booked: its bar counts the events that booked
    both, which an address can't say."""
    name, values = GROUPS[answer.first]
    if name == 'service' and ('service' in kept or 'item' in kept):
        return [None] * len(answer.labels)
    # Several charts of a tab are of buildings or of services: the list is read for the first and kept on the ask.
    found = ask.__dict__.setdefault('group_values', {})
    key = (answer.first, tuple(answer.labels) if name == 'client' else ())
    values = found[key] if key in found else found.setdefault(key, values(answer.labels))
    first = ask.first_day if chart.all_years else ask.this_year.first
    days = {'from': first.isoformat(), 'to': ask.this_year.last.isoformat()}
    address = reverse('analytics:report', args=['events'])

    def narrowed(value):
        return value if isinstance(value, dict) else {name: value}
    return [address + '?' + urlencode({**kept, **narrowed(values[label]), **days}) if values.get(label) is not None else None
            for label in answer.labels]


def _event_links(kept, chart, answer, ask):
    """Where each label of a chart leads: the events it counted, narrowed as the page is (``kept``). A year or a term
    leads to the events held in its days, and a building, a service, a kind, a client type or a client to its own
    (``_group_links``). None for a label with neither, or with days still to come."""
    spans = answer.spans if chart.events and answer.shape != charts.RANGE else None
    if not spans:
        if chart.events and answer.first in GROUPS and not answer.is_empty:
            return _group_links(kept, chart, answer, ask)
        return [None] * len(answer.labels)
    address = reverse('analytics:report', args=['events'])
    found = [address + '?' + urlencode({**kept, 'from': first.isoformat(), 'to': last.isoformat()})
             if first <= ask.today else None for first, last in spans]
    return (found + [None] * len(answer.labels))[:len(answer.labels)]


def _tile_links(tiles, kept, ask):
    """The tiles, each with where it leads (``charts.tile``): the list a report has of what it counts, narrowed as the
    page is (``kept``), a report of the years the page covers (``report:crew``) if the reader may open it, or the chart
    on this page that says more (``#notice``)."""
    clients = reverse('analytics:report', args=['clients']) + '?' + reports.same_years(ask)
    leads = {charts.EVENTS: reports.events_address(ask.this_year, **kept),
             charts.CLIENTS: clients + '&' + urlencode({**kept, charts.WHICH.name: 'year'}),
             charts.NEW_CLIENTS: clients + '&' + urlencode({**kept, charts.WHICH.name: 'new'})}
    for stat in tiles:
        stat.url, kind, slug = leads.get(stat.leads), *(stat.leads.partition(':')[::2])
        if stat.leads.startswith('#'):
            stat.url, stat.url_title = '#chart-' + stat.leads[1:], 'See the chart'
        elif kind == 'report' and slug in reports.REPORTS:
            listed = reports.REPORTS[slug]
            if not listed.permission or ask.user.has_perm(listed.permission):
                # A report of one fiscal year opens on this one, and any other on the years the page covers.
                years = 'fy=%d' % ask.fiscal_year if listed.takes_dates else reports.same_years(ask)
                stat.url, stat.url_title = reverse('analytics:report', args=[slug]) + '?' + years, 'Open the report'
    return tiles


def _csv(chart, answer):
    """A chart's figures as a CSV file: the same answer the chart and its table are drawn from."""
    def cell(value, unit):
        if value is None:
            return ''
        return '%.2f' % money(value) if unit == charts.MONEY else value

    out = io.StringIO()
    out.write('\ufeff')  # without it Excel misreads anything outside plain ASCII
    writer = csv.writer(out)
    writer.writerow([csv_cell(answer.first)] + [csv_cell(series.label + (' (%)' if series.counted is not None else ''))
                                                for series in answer.series])
    for label, values in answer.rows():
        writer.writerow([csv_cell(label)] + [cell(*each) for each in values])
    return csv_response(out.getvalue(), 'lnl-analytics-%s.csv' % chart.key)


def _offered(tab, user):
    """The tab's charts this reader may see."""
    return [chart for chart in tab.CHARTS if not chart.permission or user.has_perm(chart.permission)]


def carried(params, *more):
    """What an address says that follows the reader to another page of analytics (``CARRIED``, and any of ``more``), as
    the end of an address: ``?since=2024``, or nothing."""
    kept = urlencode({name: params[name] for name in (*CARRIED, *more) if params.get(name)})
    return '?' + kept if kept else ''


def _address(params, changes):
    """This page's address with some of it changed. A change to None takes that name out."""
    kept = {name: value for name, value in params.items() if name not in NOT_KEPT and name not in changes}
    return '?' + urlencode({**kept, **{name: value for name, value in changes.items() if value is not None}})


def _switches(selects, params):
    """A chart's switches (``charts.Switch``), each button with the address it leads to."""
    return [{'label': switch.label, 'buttons': [(words, title, _address(params, changes), on)
                                                for words, title, changes, on in switch.buttons],
             'names': ' '.join(sorted({name for _, _, changes, _ in switch.buttons for name in changes}))}
            for switch in selects if isinstance(switch, charts.Switch)]


def _show_menu(groups):
    """A chart's Show menu, or None with nothing to take off: its groups, how many parts are on, and of how many."""
    parts = [on for _, names in groups for _, on in names]
    return {'groups': groups, 'on': sum(parts), 'of': len(parts), 'long': len(parts) > LONG_MENU} if parts else None


def _share_switch(key, answer, ask, params):
    """A chart's switch between its figures and their percents, as one of ``_switches``."""
    name, on = charts.AS + key, ask.as_percent(key)
    counted = 'Dollars' if charts.MONEY in (answer.unit, answer.counted_in) else 'Numbers'
    return {'label': 'As', 'names': name, 'buttons': [
        (counted, '', _address(params, {name: None}), not on),
        ('Percent', 'Each as a percent of %s' % (answer.whole_words or 'its bar'), _address(params, {name: charts.SHARE}), on)]}


def _card(kept, chart, loaded, ask, milestones, params):
    """A chart as the template draws it. ``names`` is the choices its own menus make, which its form doesn't carry along.
    ``rows`` is its table, each label with where it leads, and ``links`` those addresses if there are any."""
    answer, groups, can_share = charts.viewed(ask, chart, loaded)
    answer.mark(milestones)
    offered = chart.selects(ask) if chart.selects else []
    selects = [each for each in offered if isinstance(each, Select)]
    links = _event_links(kept, chart, answer, ask)
    return {'chart': chart, 'answer': answer, 'title': answer.title or chart.title, 'selects': selects,
            'switches': _switches(offered, params), 'show': _show_menu(groups),
            'share': _share_switch(chart.key, answer, ask, params) if can_share else None,
            'names': [select.name for select in selects], 'links': links if any(links) else None,
            'more': (chart.more[0], _more_address(chart.more[1], params)) if chart.more else None,
            'rows': [(label, values, link) for (label, values), link in zip(answer.rows(), links)]}


def _more_address(key, params):
    """Where a chart's link to more leads (``Chart.more``): a tab by its key, or ``report:`` and a report's name, with
    what follows the reader there."""
    kind, _, slug = key.partition(':')
    if kind == 'report':
        return reverse('analytics:report', args=[slug]) + carried(params)
    return finds.tab_address(key) + carried(params, charts.PER.name)


def _fill_rows(cards):
    """Say how wide each card is drawn. Half-width cards stand two to a row, so the last of an odd run of them takes the
    whole row, in place of half a row left empty. Which cards a reader has depends on what they may see. A table of
    colored cells with a column for each of many years takes the whole row too, so its figures fit their cells."""
    def wide(card):
        return card['chart'].wide or (card['answer'].shape == charts.HEAT and len(card['answer'].series) > MANY_COLUMNS)
    run = []
    for card in [*cards, None]:
        if card is not None and not wide(card):
            card['wide'] = False
            run.append(card)
            continue
        if len(run) % 2:
            run[-1]['wide'] = True
        run = []
        if card is not None:
            card['wide'] = True


def _warnings(request, selects):
    """What the reader should know before reading a figure: a choice in the address that isn't one, and a setup that
    bends every figure."""
    found = charts.not_choices(request.GET, selects)
    if request.GET.get('projection') and request.GET['projection'] not in PARTITION:
        found.append('Partition "%s" is not a choice here, so this shows every event.' % request.GET['projection'])
    own = charts.own_client_warning()
    return [*found, own] if own else found


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def page(request, key):
    """A tab, or with ``?csv=`` and a chart's key, that chart's figures as a file. A key the tab doesn't have, or has only
    for other readers, is a 404."""
    tab = TABS[key]
    offered = _offered(tab, request.user)
    ask, top, more = narrowed(request)
    wanted = request.GET.get('csv')
    asked = next((chart for chart in offered if chart.key == wanted), None)
    if wanted and asked is None:
        raise Http404
    if asked is not None and not asked.all_years:
        # One chart's file doesn't load the older years only another chart reads.
        ask.years = (ask.fiscal_year,)
    loaded = tab.load(ask)
    if asked is not None:
        return _csv(asked, charts.viewed(ask, asked, loaded)[0])

    milestones = list(Milestone.objects.all())
    listed = _listed(ask, [*top, *more])
    cards = [_card(listed, chart, loaded, ask, milestones, request.GET) for chart in offered]
    _fill_rows(cards)
    # The ones every tab has stand in the bar under the tabs, and the ones this tab chose for itself under that.
    own = tab.selects(ask)
    selects = [*own, *top]
    settings = [choice.select(ask) for choice in getattr(tab, 'SETTINGS', ())]
    held = bar(request, ask, top, more, _client_picker(ask), settings=settings)
    return render(request, 'analytics/charts.html', {
        **held,
        # A tab of many charts lists them, so what it holds is seen without scrolling through it.
        'jumps': [(card['title'], card['chart'].key) for card in cards] if len(cards) > 2 else [],
        'guide': [(question, finds.tab_address(tab) + carried(request.GET) + '#chart-' + chart)
                  for question, tab, chart in finds.GUIDE] if key == 'overview' else [],
        'presets': [(words, _address(request.GET, {**dict.fromkeys(PRESET_NAMES), **choices}))
                    for words, choices in finds.PRESETS] if key == 'explore' else [],
        'key': key,
        # The tabs analytics.js draws in place: the ones this view draws. Any other tab is a page of its own.
        'chart_tabs': ' '.join(reverse('analytics:' + ('charts' if name == 'overview' else name)) for name in TABS),
        'title': tab.TITLE,
        'cards': cards,
        'tiles': _tile_links(tab.tiles(loaded, ask), listed, ask),
        'notes': (*tab.NOTES, charts.ONLY_VISIBLE_NOTE) if charts.only_visible(ask) else tab.NOTES,
        'selects': own,
        'warnings': _warnings(request, [*held['years'], *settings, *selects, *more,
                                        *(select for card in cards for select in card['selects'])]),
        'page_names': [select.name for select in own],
        'payload': {card['chart'].key: {**card['answer'].payload(), 'links': card['links']}
                    for card in cards if not card['answer'].is_empty},
    })
