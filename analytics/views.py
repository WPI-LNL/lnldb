"""Event analytics' pages. Each works out what the request asks for and answers with the page, or with the same figures
as CSV; the figures themselves come from :mod:`analytics.metrics` and :mod:`analytics.reports`.

The controls live in the address, so a view can be bookmarked or sent: ``from`` and ``to`` (fiscal years, default the
last three including this one), ``cutoff`` (the day of the year to compare years up to, default today's),
``not_confirmed=1`` to count events not confirmed yet, ``lnl_own=0`` to leave LNL's own events out, and the filters
every page shares: ``kind``, ``building``, ``sga=yes|no`` and ``program``."""
from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from analytics import metrics, reports
from analytics.facts import BILLING_STATUSES, STAGE_WORDS, build_facts, charge_lines
from analytics.models import ChargeKind, EquipmentType
from events.models import BaseEvent, Category, ClientType, events_with_projection
from events.visibility import visible_to
from finance.models import current_fiscal_year, fiscal_year_bounds, fiscal_year_choices
from finance.reports import parse_period

VIEW = 'analytics.view_analytics'
#: Where each page's Help link goes, under the docs site.
HELP_PATH = 'help/analytics/reports.html'


def chosen_fiscal_year(request):
    """The fiscal year asked for with ``?fy=``, else the current one."""
    raw = (request.GET.get('fy') or '').strip()
    return int(raw) if raw.isdigit() and 2000 < int(raw) < 2100 else current_fiscal_year()


def csv_response(report):
    response = HttpResponse(reports.as_csv(report), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="%s"' % report.filename
    return response


def show(request, report, takes, **context):
    """The report as a page, or as CSV with ``?format=csv``."""
    if request.GET.get('format') == 'csv':
        return csv_response(report)
    params = request.GET.copy()
    params['format'] = 'csv'
    context.update({
        'report': report,
        'takes': takes,
        'csv_url': '?' + params.urlencode(),
        'fiscal_year_choices': fiscal_year_choices(),
        'printed_on': timezone.localtime(),
        'HELP_PATH': HELP_PATH,
    })
    return render(request, 'analytics/report.html', context)


@login_required
@permission_required(VIEW, raise_exception=True)
def work_split(request):
    """Student organizations and departments: who LNL's work was for, at full rates, with the external wear
    percentage. A fiscal year, or any dates with ``?from=&to=``."""
    today = timezone.localdate()
    fiscal_year = chosen_fiscal_year(request)
    period, period_error = parse_period(fiscal_year, request.GET.get('from'), request.GET.get('to'), today)
    return show(request, reports.work_split(period, today), 'range', fiscal_year=fiscal_year,
                period_error=period_error, range_from=(request.GET.get('from') or '').strip(),
                range_to=(request.GET.get('to') or '').strip())


@login_required
@permission_required(VIEW, raise_exception=True)
def activity(request):
    """Event activity term over term or year over year, up to ``?fy=``; ``?by=term|year`` cuts the columns and
    ``?measure=events|value`` says what each cell counts."""
    fiscal_year = chosen_fiscal_year(request)
    by = request.GET.get('by') if request.GET.get('by') in reports.TREND_GROUPINGS else 'term'
    measure = request.GET.get('measure') if request.GET.get('measure') in reports.TREND_MEASURES else 'events'
    built = reports.activity_trends(fiscal_year, by, measure, timezone.localdate())
    return show(request, built, 'trend', fiscal_year=fiscal_year, trend_by=by, trend_measure=measure,
                trend_groupings=reports.TREND_GROUPINGS.items(), trend_measures=reports.TREND_MEASURES.items())


def _year(raw, default):
    raw = (raw or '').strip()
    return int(raw) if raw.isdigit() and 2000 < int(raw) < 2100 else default


def analytics_options(request):
    """The :class:`~analytics.metrics.Options` the address asks for."""
    current = current_fiscal_year()
    first, last = _year(request.GET.get('from'), current - 2), _year(request.GET.get('to'), current)
    first, last = min(first, last), max(first, last)
    raw = (request.GET.get('cutoff') or '').strip()
    cutoff = int(raw) if raw.isdigit() and int(raw) <= 366 else None
    sga = request.GET.get('sga')
    options = metrics.Options(first_fy=first, last_fy=last, cutoff_day=cutoff,
                              include_not_confirmed=request.GET.get('not_confirmed') == '1',
                              include_lnl_own=request.GET.get('lnl_own') != '0', today=timezone.localdate(),
                              kind=_pk(request.GET.get('kind')), building=_pk(request.GET.get('building')),
                              sga=sga if sga in ('yes', 'no') else '', program=_pk(request.GET.get('program')))
    options.scope = scope_words(options)
    return options


def _pk(raw):
    raw = (raw or '').strip()
    return int(raw) if raw.isdigit() else None


def scope_choices(options):
    """``[(name, label, words for none chosen, [(value, words, chosen)])]`` for the filters every page shares: which
    events its figures are about. Program is offered only once there are programs."""
    from events.models import Building, EventKind, Program
    rows = [
        ('kind', 'Kind of event', 'Any kind of event',
         [(kind.pk, kind.name, kind.pk == options.kind) for kind in EventKind.objects.all()]),
        ('building', 'Building', 'Any building', [(building.pk, building.name, building.pk == options.building)
                                                  for building in Building.objects.all()]),
        ('sga', 'SGA-funded', 'Funded or not', [('yes', 'SGA-funded', options.sga == 'yes'),
                                                ('no', 'Not SGA-funded', options.sga == 'no')]),
    ]
    programs = [(program.pk, program.name, program.pk == options.program) for program in Program.objects.all()]
    if programs:
        rows.append(('program', 'Program', 'Any program', programs))
    return rows


def scope_words(options):
    """The filters that are on, in words, for the page's title and its printout: ``Movie, Arts Hall``."""
    from events.models import Building, EventKind, Program
    words = []
    for model, pk in ((EventKind, options.kind), (Building, options.building), (Program, options.program)):
        if pk:
            found = model.objects.filter(pk=pk).first()
            words.append(found.name if found is not None else 'nothing (no longer on file)')
    if options.sga:
        words.append('SGA-funded' if options.sga == 'yes' else 'not SGA-funded')
    return ', '.join(words)


def figures_for(request, options):
    """The facts and charge lines for these years, only the events the filters ask for, with who may be named and which
    events carry the purple bar. The filters are applied here, once, so every figure built from these agrees."""
    facts = build_facts(options.first_fy, options.last_fy)
    if options.filtered:
        facts = [fact for fact in facts if options.matches(fact)]
        options.allowed = {fact.pk for fact in facts}
    pks = [fact.pk for fact in facts]
    options.visible = set(visible_to(request.user, BaseEvent.objects.filter(pk__in=pks)).values_list('pk', flat=True))
    options.projection = events_with_projection(pks)
    return facts, charge_lines(facts)


def page(request, report, options, name, **context):
    """An analytics page with its controls, or the same figures as CSV."""
    if request.GET.get('format') == 'csv':
        return csv_response(report)
    params = request.GET.copy()
    params['format'] = 'csv'
    years = sorted(year for year, _ in fiscal_year_choices())
    context.update({
        'report': report, 'options': options, 'page_name': name, 'csv_url': '?' + params.urlencode(),
        'years': [(year, 'FY%02d' % (year % 100)) for year in years], 'printed_on': timezone.localtime(),
        'cutoff_now': options.cutoff, 'HELP_PATH': HELP_PATH,
        'scope_choices': scope_choices(options), 'scope_words': options.scope,
        'first_day': fiscal_year_bounds(options.first_fy)[0],
    })
    return render(request, 'analytics/page.html', context)


@login_required
@permission_required(VIEW, raise_exception=True)
def trends(request):
    """The headline year by year, client types, service mix, fall and spring, billing status and the top clients."""
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    to_check = None
    if request.user.has_perm('analytics.edit_analytics'):
        from analytics import quality
        to_check = quality.count(quality.find(facts, lines, options))
    from analytics import crew
    report = metrics.trends(facts, lines, options)
    report.stats += crew.headline(options)
    return page(request, report, options, 'trends', to_check=to_check,
                chart_data=metrics.chart_data(facts, lines, options),
                projection_categories=list(Category.objects.filter(is_projection=True).values_list('name', flat=True)))


@login_required
@permission_required(VIEW, raise_exception=True)
def demand(request):
    """When requests arrive and how far ahead, new clients, what became of requests, the busiest days and hours,
    buildings, films and the survey."""
    from analytics import demand as figures
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    return page(request, figures.demand(facts, lines, options), options, 'demand',
                chart_data=figures.chart_data(facts, lines, options),
                projection_categories=list(Category.objects.filter(is_projection=True).values_list('name', flat=True)))


@login_required
@permission_required(VIEW, raise_exception=True)
def crew(request):
    """Crew-hours and people by term, how the work is shared, who stays, the pipeline, crew chiefs and their reports,
    check-in and projection."""
    from analytics import crew as figures
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    loaded = figures.load(options)
    return page(request, figures.crew_page(facts, lines, options, loaded), options, 'crew',
                chart_data=figures.chart_data(loaded, facts, options))


@login_required
@permission_required(VIEW, raise_exception=True)
def people(request):
    """Everyone who worked in the years, one row each: hours, events, crew chief, reports, meetings and trainings."""
    from analytics import crew as figures
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    return page(request, figures.people(figures.load(options, people=True), facts, options), options, 'people')


@login_required
@permission_required(VIEW, raise_exception=True)
def rentals(request):
    """Hired-in gear by type and year, the other charge kinds, vendors, buy or rent, gear rented out, extras and the
    biggest lines."""
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    return page(request, metrics.rentals(facts, lines, options), options, 'rentals',
                chart_data=metrics.chart_data(facts, lines, options))


@login_required
@permission_required(VIEW, raise_exception=True)
def events(request):
    """Every event in the years, one row each, filtered by client type, service, billing status, stage and whether it
    counts."""
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    filters = {name: (request.GET.get(name) or '').strip()
               for name in ('client_type', 'category', 'status', 'stage', 'counts')}
    choices = {
        'client_type': [(name, name) for name in ClientType.objects.values_list('name', flat=True)]
        + [(metrics.NOT_CLASSIFIED, metrics.NOT_CLASSIFIED)],
        'category': [(name, name) for name in Category.objects.values_list('name', flat=True)],
        'status': [(status, status) for status in BILLING_STATUSES],
        'stage': list(STAGE_WORDS.items()),
        'counts': [('yes', 'Counted'), ('no', "Not counted")],
    }
    return page(request, metrics.events_table(facts, lines, options, filters), options, 'events', filters=filters,
                filter_choices=_filter_rows(filters, choices, {
                    'client_type': 'Client type', 'category': 'Service', 'status': 'Billing status',
                    'stage': 'Stage', 'counts': 'Counts'}, blanks={'counts': 'Counted or not'}))


@login_required
@permission_required(VIEW, raise_exception=True)
def charges(request):
    """Every charge line in the years, with its kind, equipment type, vendor and splits."""
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    filters = {name: (request.GET.get(name) or '').strip() for name in ('kind', 'equipment_type')}
    choices = {'kind': [(name, name) for name in ChargeKind.objects.values_list('name', flat=True)],
               'equipment_type': [(name, name) for name in EquipmentType.objects.values_list('name', flat=True)]}
    return page(request, metrics.charges_table(facts, lines, options, filters), options, 'charges', filters=filters,
                filter_choices=_filter_rows(filters, choices, {'kind': 'Kind', 'equipment_type': 'Equipment type'}))


def _filter_rows(filters, choices, labels, blanks=None):
    """``[(name, label, words for none chosen, [(value, words, chosen)])]`` for a page's own filter boxes, as
    :func:`scope_choices` gives the shared ones. None chosen is "Any ..." unless ``blanks`` says otherwise."""
    blanks = blanks or {}
    return [(name, labels[name], blanks.get(name) or 'Any %s' % labels[name].lower(),
             [(value, words, filters.get(name) == value) for value, words in choices[name]])
            for name in labels]


@login_required
@permission_required(VIEW, raise_exception=True)
def workbook(request):
    """The whole analysis for the years asked for, as an Excel workbook whose summaries are formulas. An event the
    person can't see by name is a row like any other, so the totals hold, without its name."""
    from analytics import spreadsheet
    options = analytics_options(request)
    facts, lines = figures_for(request, options)
    response = HttpResponse(spreadsheet.build(facts, lines, options),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="lnl-event-analytics-%s.xlsx"' % options.file_part
    return response
