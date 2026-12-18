"""Card access pages, under ``/db/members/access/``: who holds each level, adding and changing access, the bulk
requests to the Student Activities Office, and the readers each level opens."""
import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET
from django.urls import reverse

from data.views import serve_file
from helpers.revision import set_revision_comment

from . import bulk, readers
from .forms import AccessForm, ReportForm
from .models import Access, AccessLevel, AccessRequest, Reader, RequestLine, suggest_end

#: How far ahead "Ending soon" looks.
SOON = datetime.timedelta(days=61)


@login_required
@permission_required('access.view_access', raise_exception=True)
def access_list(request):
    """Who holds each level. The Show switch: what is held now (the default), ``?show=soon`` what is held and ends in
    the next two months, to renew, ``?show=ended`` what ran out on its date or was taken away early. ``?level=<id>``
    narrows to one level."""
    show = request.GET.get('show') if request.GET.get('show') in ('soon', 'ended') else ''
    today = datetime.date.today()
    rows = Access.objects.select_related('person', 'level').prefetch_related('reasons')
    held = Q(status__in=Access.HOLDING) & (Q(ends__isnull=True) | Q(ends__gte=today))
    if show == 'soon':
        rows = rows.filter(held, ends__lte=today + SOON)
    elif show == 'ended':
        rows = rows.exclude(held).order_by('-ends', 'person__last_name')
    else:
        rows = rows.filter(held)
    levels = list(AccessLevel.objects.all())
    level = next((each for each in levels if str(each.pk) == request.GET.get('level')), None)
    if level:
        rows = rows.filter(level=level)
    if show == 'soon':
        rows = rows.order_by('ends', 'person__last_name')
    return render(request, 'access/access_list.html', {
        'rows': rows, 'levels': levels, 'level': level, 'show': show,
        'see_ids': request.user.has_perm('access.change_access')})


def _save(form, request, what):
    with transaction.atomic():
        set_revision_comment(what, form)
        access = form.save()
        added = _also_add(access) if what == 'Added' else None
    messages.success(request, "Saved %s." % access + (" Also added %s." % added if added else ''))
    return HttpResponseRedirect(reverse('access:list') + '?level=%d' % access.level_id)


def _also_add(access):
    """Add the level that ``access``'s level also adds (``AccessLevel.also_adds``), unless the person has it."""
    other = access.level.also_adds
    if other is None or Access.objects.filter(person=access.person, level=other).exists():
        return None
    reasons = [access.level.also_reason] if access.level.also_reason else list(access.reasons.all())
    extra = Access.objects.create(person=access.person, level=other, status=access.status,
                                  ends=suggest_end(reasons, access.person, datetime.date.today()) or access.ends)
    extra.reasons.set(reasons)
    return extra


@login_required
@permission_required('access.add_access', raise_exception=True)
def access_new(request):
    """Add someone to a level. With a level that also adds another, they get both."""
    form = AccessForm(request.POST or None, initial={'level': request.GET.get('level')})
    if request.method == 'POST' and form.is_valid():
        return _save(form, request, 'Added')
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Add access", 'back_url': reverse('access:list')})


@login_required
@permission_required('access.change_access', raise_exception=True)
def access_edit(request, pk):
    """Change someone's reasons, end date, status or note."""
    access = get_object_or_404(Access, pk=pk)
    form = AccessForm(request.POST or None, instance=access)
    if request.method == 'POST' and form.is_valid():
        return _save(form, request, 'Changed')
    return render(request, 'form_crispy.html', {'form': form, 'msg': str(access),
                                                'back_url': reverse('access:list')})


@login_required
@permission_required('access.view_reader', raise_exception=True)
def reader_list(request):
    """Each level's readers, by building."""
    levels = AccessLevel.objects.prefetch_related('readers')
    return render(request, 'access/readers.html', {'levels': levels,
                                                   'unused': Reader.objects.filter(levels__isnull=True)})


@login_required
@permission_required('access.change_reader', raise_exception=True)
def reader_upload(request):
    """Load the card access report (``readers.load``)."""
    form = ReportForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        try:
            saved, levels, skipped = readers.load(form.cleaned_data['report'])
        except readers.ReportError as error:
            form.add_error('report', str(error))
        else:
            messages.success(request, "Loaded %d reader%s on %d level%s." % (
                saved, '' if saved == 1 else 's', levels, '' if levels == 1 else 's'))
            for name, count in skipped.items():
                messages.info(request, "Skipped %d row%s for %s, which isn't a level here." % (
                    count, '' if count == 1 else 's', name))
            return HttpResponseRedirect(reverse('access:readers'))
    return render(request, 'form_crispy.html', {'form': form, 'msg': "Upload the card access report",
                                                'back_url': reverse('access:readers')})


@login_required
@permission_required('access.change_access', raise_exception=True)
def request_list(request):
    """What is waiting to be sent, to tick and make a request of (``bulk.make``), and the requests made, those with
    lines still waiting for WPI first. Someone with no WPI ID on record can't be sent."""
    rows = list(bulk.waiting())
    if request.method == 'POST':
        ticked = set(request.POST.getlist('rows'))
        made = bulk.make([row for row in rows if str(row.pk) in ticked], request.user)
        if made is None:
            messages.error(request, "Tick at least one person with a WPI ID on record.")
        else:
            count = made.lines.count()
            messages.success(request, "Made a request of %d line%s. Download it and send it to the Student "
                                      "Activities Office." % (count, '' if count == 1 else 's'))
            return HttpResponseRedirect(made.get_absolute_url())
    made = AccessRequest.objects.select_related('made_by').annotate(
        waiting=Count('lines', filter=Q(lines__outcome=RequestLine.WAITING)), size=Count('lines'))
    return render(request, 'access/requests.html', {
        'rows': rows, 'requests': sorted(made, key=lambda each: not each.waiting)})


@login_required
@permission_required('access.change_access', raise_exception=True)
def request_detail(request, pk):
    """One request: its file, and each line to mark done or refused (with why) as WPI answers (``bulk.settle``)."""
    made = get_object_or_404(AccessRequest.objects.select_related('made_by'), pk=pk)
    lines = list(made.lines.select_related('access__person', 'access__level'))
    if request.method == 'POST':
        moved, left, missing = 0, [], []
        for line in lines:
            outcome = request.POST.get('outcome-%d' % line.pk)
            if line.outcome != RequestLine.WAITING or outcome not in (RequestLine.DONE, RequestLine.REFUSED):
                continue
            note = request.POST.get('note-%d' % line.pk, '').strip()[:200]
            if outcome == RequestLine.REFUSED and not note:
                missing.append(str(line.access.person))
                continue
            if bulk.settle(line, outcome, note):
                moved += 1
            else:
                left.append(str(line.access))
        if moved:
            messages.success(request, "Saved %d line%s." % (moved, '' if moved == 1 else 's'))
        if left:
            messages.warning(request, "Marked, but changed by hand since it was sent, so left as it is: %s."
                             % ', '.join(left))
        if missing:
            messages.error(request, "Say why WPI refused it: %s." % ', '.join(missing))
        return HttpResponseRedirect(made.get_absolute_url())
    return render(request, 'access/request_detail.html', {
        'made': made, 'lines': lines, 'waiting': any(line.outcome == RequestLine.WAITING for line in lines)})


@login_required
@require_GET
@permission_required('access.change_access', raise_exception=True)
def request_file(request, pk):
    """A request's spreadsheet, as it was made."""
    made = get_object_or_404(AccessRequest, pk=pk)
    return serve_file(request, made.file, forced_name=made.download_name)
