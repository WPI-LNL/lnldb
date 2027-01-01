"""The Reports tab: the list of reports, and one of them as a page, to print, or as a CSV.

The figures are ``reports.py``'s. This only works out what was asked for. Two of the reports were finance's, and whoever
may read finance's reports may still read those.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from finance.kept import listed as readable
from finance.reports import as_csv
from finance.downloads import csv_response, file_response

from .charts import YEARS, asked, not_choices, span
from .models import KeptReport
from .reports import REPORTS, WORKBOOK
from .views import bar, carried, narrowed
from .workbook import build


def _may_open(user, listed):
    """Whether this person may open a report, its file and a kept copy of it. One that names people (``Listed.permission``)
    asks for that permission as well, of everybody."""
    if listed.permission and not user.has_perm(listed.permission):
        return False
    return user.has_perm('analytics.view_analytics') or listed.books and user.has_perm('finance.view_subledger')


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def workbook(request):
    """The Excel workbook, as a file."""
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
    copies = readable(KeptReport.objects.filter(slug__in=[slug for slug, _ in found]).select_related('kept_by')
                      .defer('figures'), request.user)
    return render(request, 'analytics/reports.html', {
        'reports': found, 'years': [years for years, _ in YEARS.options], 'copies': copies,
        # A report opens on the years and narrowed as the tab the reader came from, where it takes those.
        'carried': carried(request.GET),
        'workbook': WORKBOOK if request.user.has_perm('analytics.view_analytics') else None})


def _opened(request, slug):
    """The report at this address as this reader may see it, the menus that narrow it if it has them, and what the bar
    under the tabs holds on its page: ``(its row in REPORTS, the report Opened, the menus, the bar)``. A report by year
    has the years in the bar, and one narrowed as the tabs are has their menus there. A 404 or a refusal otherwise."""
    listed = REPORTS.get(slug)
    if listed is None:
        raise Http404
    if not _may_open(request.user, listed):
        raise PermissionDenied
    ask, top, more = narrowed(request) if listed.narrowed else (asked(request), (), ())
    built = listed.build(ask)
    # A report of one fiscal year has its own menu for it. Any other covers the years the bar says.
    years = all(select.name != 'fy' for select in built.selects)
    return listed, built, [*top, *more] if listed.narrowed else built.menus, bar(request, ask, top, more, years=years)


@login_required
@require_POST
def keep(request, slug):
    """Keep the report at this address as it stands now. Its choices are in the address, as they are on its page."""
    listed, built, narrow, _ = _opened(request, slug)
    report = built.report
    # What it was narrowed to and priced on: nothing in the figures says, and two copies would read the same.
    said = [report.period, report.dates if report.dates != report.period else '']
    if listed.narrowed:
        said += [select.words for select in narrow if select.is_set]
        said.append({'hide': 'Event Production', 'only': 'Projection'}.get(request.GET.get('projection')))
    else:  # Term and year comparison's count of events or of money: its other menus are in its dates
        said += [dict(select.options)[select.chosen] for select in built.selects if select.name == 'measure']
    copy = KeptReport.keep(request, report, ', '.join(filter(None, said)), request.GET.urlencode())
    messages.success(request, 'Kept a copy of %s, %s. It is under Kept copies.' % (copy.title, copy.period))
    return redirect('analytics:reports')


def _copy(request, pk):
    """The kept copy with this id, or a refusal if this person may not read it."""
    copy = get_object_or_404(KeptReport, pk=pk)
    listed = REPORTS.get(copy.slug)
    if listed is None or not _may_open(request.user, listed) or not copy.may_read(request.user):
        raise PermissionDenied
    return copy


@login_required
@require_POST
def delete_kept(request, pk):
    """Delete a kept copy. The report itself and the events behind it are untouched."""
    copy = _copy(request, pk)
    if not copy.may_delete(request.user):
        raise PermissionDenied
    copy.delete()
    messages.success(request, 'Deleted the copy of %s, %s.' % (copy.title, copy.period))
    return redirect('analytics:reports')


@login_required
@require_GET
def kept(request, pk):
    """A kept copy, as a page or with ``?format=csv`` as the file it was that day."""
    copy = _copy(request, pk)
    if request.GET.get('format') == 'csv':
        return csv_response(copy.figures, copy.saved_as)
    readable([copy], request.user)
    return render(request, 'analytics/kept.html', {'copy': copy})


@login_required
@require_GET
def report(request, slug):
    """One report, or with ``?format=csv`` its tables as a file. ``?fy=`` is the fiscal year for the ones that take one,
    ``?from=&to=`` any dates for those that take them, and ``?since=`` and ``?upto=`` the first and last year the others cover."""
    listed, built, narrow, held = _opened(request, slug)
    # A heading clicked sorts its table (``?sort=`` and ``?dir=``), as on finance's ledger. Before the file is written,
    # so a download is in the order the page was.
    heads = built.report.sorted_by(request.GET)
    if request.GET.get('format') == 'csv':
        return csv_response(as_csv(built.report), built.report.filename)
    # A report narrowed as the tabs are has those menus in the bar. Any other's are its own (Price list what-if's price list).
    own = [] if listed.narrowed else narrow
    return render(request, 'analytics/report.html', {
        **held, **heads,
        'report': built.report, 'selects': built.selects, 'error': built.error, 'takes_dates': listed.takes_dates,
        # Each form of a report with more menus carries what the others chose (``kept``), all but what it sets itself.
        'narrow': own, 'narrow_names': [select.name for select in own],
        'own_names': [select.name for select in built.selects] + ['from', 'to'],
        'mistyped': not_choices(request.GET, {select.name: select
                                              for select in [*held['years'], *built.selects, *narrow]}.values()),
        'printed_on': timezone.localtime(), 'range_from': request.GET.get('from', ''),
        'range_to': request.GET.get('to', '')})
