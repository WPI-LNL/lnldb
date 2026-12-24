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

from finance.reports import as_csv
from finance.views.reports import csv_response, file_response

from .charts import YEARS, asked, not_choices, span
from .reports import REPORTS, WORKBOOK
from .views import narrowed
from .workbook import build


def _may_open(user, listed):
    return user.has_perm('analytics.view_analytics') or listed.books and user.has_perm('finance.view_subledger')


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def workbook(request):
    """The yearly workbook, as an Excel file."""
    ask = asked(request)
    return file_response(build(ask), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                         'lnl-analytics-%s.xlsx' % span(ask.years).lower().replace(' ', '-'), 'attachment')


@login_required
@require_GET
def report_list(request):
    """Every report this person may open, with what it answers and what it covers."""
    found = [(slug, listed) for slug, listed in REPORTS.items() if _may_open(request.user, listed)]
    if not found:
        raise PermissionDenied
    return render(request, 'analytics/reports.html', {
        'reports': found, 'years': [years for years, _ in YEARS.options],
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
    ask, narrow = asked(request), []
    if listed.narrowed:
        # The year a tab ends at isn't offered: this report's own dates say that.
        ask, top, more = narrowed(request)
        narrow = [*top, *more[1:]]
    built = listed.build(ask)
    if request.GET.get('format') == 'csv':
        return csv_response(as_csv(built.report), built.report.filename)
    return render(request, 'analytics/report.html', {
        'report': built.report, 'selects': built.selects, 'error': built.error, 'takes_dates': listed.takes_dates,
        # Each form of a narrowed report carries what the others chose (``kept``), all but what it sets itself.
        'narrow': narrow, 'narrow_names': [select.name for select in narrow],
        'own_names': [select.name for select in built.selects] + ['from', 'to'],
        'kept': [(name, value) for name, value in request.GET.items() if value and name != 'format'] if narrow else [],
        'mistyped': not_choices(request.GET, narrow),
        'printed_on': timezone.localtime(), 'range_from': request.GET.get('from', ''),
        'range_to': request.GET.get('to', '')})
