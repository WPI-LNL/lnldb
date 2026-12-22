"""
The Reports tab: the subledger's figures laid out to print and to download.

The reports are pure functions in :mod:`finance.reports`. This module only
works out what a request asks for (the period, the side of the partition, a
fund, a funding request) and answers with the page, or with the same figures
as CSV. The Funding Request Report Form also answers as the PDF SGA asks for,
made by :mod:`finance.frrf`; the Budget Report Form as one PDF a line item,
or all of them in a zip, made by :mod:`finance.brf`.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.views.decorators.http import require_POST

from finance import brf, frrf, reports
from finance.filters import filter_context, get_filter_state
from finance.models import FundingRequest, FundSource, current_fiscal_year

#: The partition as a report's printed header says it.
PARTITION_WORDS = {True: 'Projection only', False: 'Event Production only'}


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def report_list(request):
    """ Every report, with what it answers and what period it takes. """
    context = {
        'h2': "Reports",
        'fin_page': 'reports',
        'reports': [{'slug': slug, 'title': title, 'summary': summary, 'takes': takes}
                    for slug, (title, summary, takes) in reports.REPORTS.items()],
    }
    context.update(filter_context(request))
    return render(request, 'finance/reports.html', context)


def report_form_request(request, fiscal_year):
    """
    ``(requests to offer, the one chosen)`` for the report form.

    The picker offers the filter bar's year's requests, and the one asked for
    by ``?request=`` whatever its year: a request's own page links here, and
    SGA can still owe on last year's. With none asked for, it is the first SGA
    still owes on, as that is the one waiting for its form, or else the first.
    """
    # A budget has a report form of its own; SGA's FR one is for requests.
    requests = FundingRequest.objects.requests().with_totals()
    offered = list(requests.filter(fiscal_year=fiscal_year) if fiscal_year else requests)
    raw = (request.GET.get('request') or '').strip()
    if raw:
        if not raw.isdecimal():
            raise Http404
        chosen = get_object_or_404(requests, pk=raw)
        if chosen not in offered:
            offered.insert(0, chosen)
        return offered, chosen
    owed = [fr for fr in offered if fr.awaiting_sga > 0]
    return offered, (owed or offered or [None])[0]


def report_form_budget(request, fiscal_year):
    """
    ``(budgets to offer, the one chosen)`` for the Budget Report Form: the
    one asked for by ``?budget=``, else the filter bar's year's, else the
    latest. Every budget is offered: there is one a year.
    """
    budgets = list(FundingRequest.objects.budgets().with_totals().order_by('-fiscal_year'))
    raw = (request.GET.get('budget') or '').strip()
    if raw:
        if not raw.isdecimal():
            raise Http404
        return budgets, get_object_or_404(FundingRequest.objects.budgets().with_totals(),
                                          pk=raw)
    for budget in budgets:
        if budget.fiscal_year == fiscal_year:
            return budgets, budget
    return budgets, (budgets or [None])[0]


def file_response(data, content_type, filename, disposition='inline'):
    """ Bytes as a download called ``filename``, which no browser keeps a copy of: these are the books. """
    response = HttpResponse(data, content_type=content_type)
    response['Content-Disposition'] = '%s; filename="%s"' % (disposition, filename)
    add_never_cache_headers(response)
    return response


def csv_response(text, filename):
    """ ``text`` as a CSV download called ``filename``. """
    return file_response(text, 'text/csv; charset=utf-8', filename, 'attachment')


def _without(slug, title, heading, warning):
    """ The report shown when there is no request or budget to report on. """
    return reports.Report(slug, title, heading, '', 'none', [], [], warnings=[warning])


def _fr_report_form(request, state, slug, title):
    """
    The Funding Request Report Form as ``(report or response, context)``.

    It is one request, whenever its spending was, so neither the year nor the
    side narrows it; the year only decides which requests are offered. The
    response is the PDF SGA asks for, receipts and all, which takes
    permission to view receipts.
    """
    fr_choices, fr = report_form_request(request, state.fiscal_year)
    extra = {'fr': fr, 'fr_choices': fr_choices}
    if fr is None:
        return _without(slug, title, 'No funding request', "There are no funding requests for %s." % (
            reports.short_year(state.fiscal_year) if state.fiscal_year else 'any year')), extra
    if request.GET.get('format') == 'pdf':
        if not request.user.has_perm('finance.view_subledger_receipts'):
            raise PermissionDenied
        form = frrf.gather(fr)
        return file_response(frrf.report_form_pdf(form, request), 'application/pdf', form.filename), extra
    pdf_params = request.GET.copy()
    pdf_params['request'] = fr.pk
    pdf_params['format'] = 'pdf'
    extra['pdf_url'] = '?' + pdf_params.urlencode()
    return reports.fr_report_form(fr), extra


def _budget_report_form(request, state, slug, title):
    """
    The Budget Report Form as ``(report or response, context)``. The response
    is one line item's PDF, or every line's in a zip, which take permission
    to view receipts.
    """
    budget_choices, budget = report_form_budget(request, state.fiscal_year)
    extra = {'budget': budget, 'budget_choices': budget_choices}
    if budget is None:
        return _without(slug, title, 'No budget',
                        "No budget yet. Enter one on the SGA Funding tab."), extra
    budget_form = brf.gather(budget)
    wanted = request.GET.get('format')
    if wanted in ('pdf', 'zip'):
        if not request.user.has_perm('finance.view_subledger_receipts'):
            raise PermissionDenied
        if wanted == 'zip':
            return file_response(brf.all_pdfs(budget_form, request), 'application/zip',
                                 budget_form.zip_filename, 'attachment'), extra
        raw = (request.GET.get('line') or '').strip()
        item = budget_form.line(int(raw)) if raw.isdecimal() else None
        if item is None:
            raise Http404
        return file_response(brf.line_pdf(budget_form, item, request), 'application/pdf', item.filename), extra
    # The page's own address without the format and line, for its PDF links.
    budget_params = request.GET.copy()
    budget_params['budget'] = budget.pk
    budget_params.pop('format', None)
    budget_params.pop('line', None)
    extra.update(budget_form=budget_form, budget_query=budget_params.urlencode())
    return reports.budget_report_form(budget, budget_form), extra


@login_required
@permission_required('finance.view_subledger', raise_exception=True)
def report(request, slug):
    """
    One report, for the filter bar's fiscal year and partition.

    ``?from=&to=`` reports on any dates instead of the year, for the reports
    that can; ``?fund=<slug>`` narrows income and spending to one fund;
    ``?by=term|year`` and ``?measure=events|value`` cut and count event
    activity; ``?request=<pk>`` picks the funding request for its report
    form, and ``?budget=<pk>`` the budget for its own; and ``?format=csv``
    downloads it. ``?format=pdf`` is a report form's PDF, receipts and all,
    which takes permission to view receipts. The budget's form makes one PDF
    a line: ``?format=pdf&line=<pk>`` is one of them and ``?format=zip`` all.

    Each branch below builds one report. Only income and spending, events and
    Owed to LNL are narrowed to a side, so the rest clear ``projection`` and
    the printed header says nothing about it.
    """
    if slug not in reports.REPORTS:
        raise Http404
    title, _, takes = reports.REPORTS[slug]
    state = get_filter_state(request)
    today = timezone.localdate()
    projection = state.projection_flag
    period, period_error = None, ''
    # What only one report puts on the page: the fund, or a report form's pickers and links.
    extra = {}
    by = request.GET.get('by') if request.GET.get('by') in reports.TREND_GROUPINGS else 'term'
    measure = (request.GET.get('measure') if request.GET.get('measure') in reports.TREND_MEASURES
               else 'events')

    if takes == 'range':
        period, period_error = reports.parse_period(
            state.fiscal_year, request.GET.get('from'), request.GET.get('to'), today)
    if slug == 'income-and-spending':
        fund_slug = (request.GET.get('fund') or '').strip()
        fund = FundSource.objects.filter(slug=fund_slug).first() if fund_slug else None
        extra = {'fund': fund, 'fund_choices': FundSource.objects.active()}
        built = reports.income_and_spending(period, projection, fund)
    elif slug == 'events':
        built = reports.event_report(period, projection, today)
    elif slug == 'owed-to-lnl':
        built = reports.owed_to_lnl(projection, today)
    else:
        projection = None
        if slug == 'fund-balances':
            # A balance is always a balance on some day, so "All years" means now.
            built = reports.fund_balances(state.fiscal_year or current_fiscal_year(), today)
        elif slug == 'work-split':
            built = reports.work_split(period, today)
        elif slug == 'activity':
            built = reports.activity_trends(state.fiscal_year or current_fiscal_year(), by, measure, today)
        elif slug == 'fr-report-form':
            built, extra = _fr_report_form(request, state, slug, title)
        elif slug == 'budget-report-form':
            built, extra = _budget_report_form(request, state, slug, title)
        else:
            built = reports.overrides_report()
    if isinstance(built, HttpResponse):
        return built

    if request.GET.get('format') == 'csv':
        return csv_response(reports.as_csv(built), built.filename)

    params = request.GET.copy()
    params['format'] = 'csv'
    context = {
        'h2': title,
        'fin_page': 'reports',
        'report': built,
        'takes': takes,
        'period_error': period_error,
        'range_from': (request.GET.get('from') or '').strip(),
        'range_to': (request.GET.get('to') or '').strip(),
        'fund': None,
        'fund_choices': None,
        'partition_words': PARTITION_WORDS.get(projection, ''),
        'trend_by': by,
        'trend_measure': measure,
        'trend_groupings': reports.TREND_GROUPINGS.items(),
        'trend_measures': reports.TREND_MEASURES.items(),
        'csv_url': '?' + params.urlencode(),
        'fr': None,
        'fr_choices': None,
        'pdf_url': '',
        'budget': None,
        'budget_choices': None,
        'budget_form': None,
        'budget_query': '',
        'can_edit_lines': request.user.has_perm('finance.manage_fundingrequest'),
        'can_view_receipts': request.user.has_perm('finance.view_subledger_receipts'),
        'printed_on': timezone.localtime(),
    }
    context.update(extra)
    context.update(filter_context(request))
    return render(request, 'finance/report.html', context)


@login_required
@permission_required('finance.manage_fundingrequest', raise_exception=True)
@require_POST
def budget_report_save(request, pk):
    """
    Save the undergraduates typed on the Budget Report Form for each line,
    recorded in each line's history.
    """
    import reversion

    budget = get_object_or_404(FundingRequest.objects.budgets(), pk=pk)
    with reversion.create_revision():
        reversion.set_user(request.user)
        reversion.set_comment("Undergraduates entered on the Budget Report Form")
        saved, problems = brf.save_answers(brf.gather(budget), request.POST)
    for problem in problems:
        messages.error(request, problem)
    if saved:
        messages.success(request, "Saved %s answer%s." % (saved, '' if saved == 1 else 's'))
    elif not problems:
        messages.info(request, "Nothing had changed.")
    return HttpResponseRedirect('%s?budget=%s' % (
        reverse('finance:report', args=['budget-report-form']), budget.pk))
