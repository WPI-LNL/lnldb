"""Event analytics' pages. Each works out what the request asks for and answers with the page, or with the same figures
as CSV; the figures themselves come from :mod:`analytics.reports`."""
from django.contrib.auth.decorators import login_required, permission_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from analytics import reports
from finance.models import current_fiscal_year, fiscal_year_choices
from finance.reports import parse_period

VIEW = 'analytics.view_analytics'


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
