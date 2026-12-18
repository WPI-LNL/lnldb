"""Card access pages, under ``/db/members/access/``: who holds each level, adding and changing access, and the
readers each level opens."""
import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from helpers.revision import set_revision_comment

from . import readers
from .forms import AccessForm, ReportForm
from .models import Access, AccessLevel, Reader, suggest_end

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
