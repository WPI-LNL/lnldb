"""The Reports tab: the list of reports, and one of them as a page, to print, or as a CSV.

The figures are ``reports.py``'s. This only works out what was asked for. Two of the reports were finance's, and whoever
may read finance's reports may still read those.
"""
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from events.models import BaseEvent
from finance.models import fiscal_year_for
from finance.reports import as_csv, parse_period, short_year
from finance.views.reports import csv_response, file_response

from .charts import YEARS, Ask, Choice, Select, years_select
from .reports import REPORTS, TREND_GROUPINGS, TREND_MEASURES, WORKBOOK, activity_trends, work_split
from .workbook import build

BY = Choice('by', 'Compare', tuple(TREND_GROUPINGS.items()))
MEASURE = Choice('measure', 'Count', tuple(TREND_MEASURES.items()))


def _may_open(user, listed):
    return user.has_perm('analytics.view_analytics') or listed.books and user.has_perm('finance.view_subledger')


def _fiscal_years(today):
    """Every fiscal year with an event on file, the latest first."""
    first = BaseEvent.objects.order_by('datetime_start').values_list('datetime_start', flat=True).first()
    oldest = fiscal_year_for(timezone.localtime(first).date()) if first is not None else fiscal_year_for(today)
    return list(range(fiscal_year_for(today), oldest - 1, -1))


def _last_years(request):
    """What a report of the last few fiscal years was asked for: ``?years=`` 3, 5 or 10."""
    today = timezone.localdate()
    this = fiscal_year_for(today)
    back = int(request.GET['years'] if request.GET.get('years') in YEARS else YEARS[0])
    return Ask(today, tuple(range(this - back + 1, this + 1)), picks=request.GET)


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def workbook(request):
    """The yearly workbook, as an Excel file."""
    ask = _last_years(request)
    return file_response(build(ask, request.user), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                         'lnl-analytics-%s-to-%s.xlsx' % (short_year(min(ask.years)).lower(),
                                                          short_year(max(ask.years)).lower()), 'attachment')


@login_required
@require_GET
def report_list(request):
    """Every report this person may open, with what it answers and what it covers."""
    found = [(slug, listed) for slug, listed in REPORTS.items() if _may_open(request.user, listed)]
    if not found:
        raise PermissionDenied
    return render(request, 'analytics/reports.html', {
        'reports': found, 'years': YEARS,
        'workbook': WORKBOOK if request.user.has_perm('analytics.view_analytics') else None})


@login_required
@require_GET
def report(request, slug):
    """One report, or with ``?format=csv`` its tables as a file. ``?fy=`` is the fiscal year for the two that take one,
    ``?from=&to=`` any dates for the split, and ``?years=`` how many years the others cover."""
    listed = REPORTS.get(slug)
    if listed is None:
        raise Http404
    if not _may_open(request.user, listed):
        raise PermissionDenied
    params, ask = request.GET, _last_years(request)
    today, this = ask.today, ask.fiscal_year
    selects, error = [years_select(ask)], ''
    if listed.build is None:
        offered = _fiscal_years(today)
        year = int(params['fy']) if params.get('fy') in [str(each) for each in offered] else this
        selects = [Select('fy', 'Fiscal year', tuple((str(each), short_year(each)) for each in offered), str(year))]
    if slug == 'activity':
        built = activity_trends(year, BY.of(ask), MEASURE.of(ask), today)
        selects += [BY.select(ask), MEASURE.select(ask)]
    elif slug == 'work-split':
        period, error = parse_period(year, params.get('from'), params.get('to'), today)
        built = work_split(period, today)
    else:
        built = listed.build(ask, request.user)
    if params.get('format') == 'csv':
        return csv_response(as_csv(built), built.filename)
    return render(request, 'analytics/report.html', {
        'report': built, 'selects': selects, 'error': error, 'takes_dates': slug == 'work-split', 'printed_on':
        timezone.localtime(), 'range_from': params.get('from', ''), 'range_to': params.get('to', '')})
