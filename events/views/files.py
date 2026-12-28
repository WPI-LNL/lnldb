"""An event's pull list, and saving its files. The files are edited in ``flow.assignattach``, and sent by
``flow.download_attachment``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.views.decorators.http import require_POST

from data.forms import LinesInlineFormSet
from events import copying, crew
from events.edits import tell_of_charges
from events.forms import PullItemForm
from events.models import BaseEvent, EventAttachment, PullItem
from events.visibility import can_view, visible_to
from helpers.revision import set_revision_comment
from helpers.util import row_id
from .access import closed

#: The most events the copy page lists. The find box searches only these.
COPY_FROM = 300


def uploaded(formset, user):
    """Save a formset of files, remembering who added the new ones."""
    formset.save()
    EventAttachment.objects.filter(pk__in=[file.pk for file in formset.new_objects]).update(uploaded_by=user)


def _tab(event):
    """The tab with the pull list: Resources, or Gear on a rental of LNL's gear, which has no Resources tab."""
    return 'gear' if event.kind.priced_by_gear else 'files'


def _files_of(event):
    """That tab's address."""
    return reverse('events:detail', args=[event.pk]) + '#' + _tab(event)


def _pull_list_editor(request, id):
    """The event, if the person can change its pull list now. Anyone on the crew can, and whoever can change the crew or
    what the client pays, until the event is closed (``crew.on_crew``)."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not crew.on_crew(request.user, event) or not can_view(request.user, event):
        raise PermissionDenied
    if event.closed:
        return event, closed(request, event, _files_of(event))
    return event, None


@login_required
def edit_pull_list(request, id):
    """The whole pull list as a table, to fix or remove lines. Ticking things off and adding one are on the event page."""
    event, refused = _pull_list_editor(request, id)
    if refused:
        return refused
    priced = event.kind.priced_by_gear
    mk = inlineformset_factory(BaseEvent, PullItem, form=PullItemForm, formset=LinesInlineFormSet)
    formset = mk(request.POST or None, instance=event, form_kwargs={
        'priced': priced, 'may_price': request.user.has_perm('events.adjust_event_charges', event)})
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment('Edited the gear and prices' if priced else 'Edited the pull list', None)
        formset.save()
        event.save()  # saving the event gives the change a revision in its history
        if priced and formset.has_changed():
            tell_of_charges(event, request.user, 'Gear')
        return HttpResponseRedirect(_files_of(event))
    return render(request, 'event_pull_list.html', {'event': event, 'formset': formset, 'priced': priced,
                                                    'back_tab': _tab(event),
                                                    'msg': 'Edit gear and prices' if priced else 'Edit pull list'})


@login_required
@require_POST
def add_to_pull_list(request, id):
    """One line added from the event page."""
    event, refused = _pull_list_editor(request, id)
    if refused:
        return refused
    form = PullItemForm(request.POST, prefix='pull')
    if form.is_valid():
        form.instance.event = event
        form.save()
    else:
        messages.error(request, "Say what to bring, and how many.")
    return HttpResponseRedirect(_files_of(event))


@login_required
def copy_pull_list(request, id):
    """Start from another event's pull list: the events with one that the person can see, newest first, and a button on
    each that adds its lines here, unticked. Crew who can't see events are offered only the ones they are on."""
    event, refused = _pull_list_editor(request, id)
    if refused:
        return refused
    if request.method == 'POST':
        source = get_object_or_404(BaseEvent, pk=row_id(request.POST.get('source')))
        if source.pk == event.pk or not can_view(request.user, source):
            raise PermissionDenied
        set_revision_comment('Copied the %s from %s' % (
            'gear and prices' if event.kind.priced_by_gear else 'pull list', source.event_name), None)
        # Prices are for whoever may set them here and sees them there, as on the source's Gear tab
        may_price = request.user.has_perm('events.adjust_event_charges', event) and (
            crew.on_crew(request.user, source) or request.user.has_perm('events.view_event_billing', source))
        count = copying.copy_pull_list(source, event, may_price)
        event.save()  # saving the event gives the change a revision in its history
        if count and event.kind.priced_by_gear:
            tell_of_charges(event, request.user, 'Gear')
        messages.success(request, 'Added %d line%s from %s.' % (count, '' if count == 1 else 's', source.event_name))
        return HttpResponseRedirect(_files_of(event))
    sources = BaseEvent.objects.filter(pull_list__isnull=False).exclude(pk=event.pk)
    if request.user.has_perm('events.view_events'):
        sources = visible_to(request.user, sources)
    else:
        sources = sources.filter(positions__person=request.user)
    sources = sources.distinct().select_related('location').prefetch_related('pull_list__source').order_by('-datetime_start')
    return render(request, 'event_pull_list_copy.html', {'event': event, 'sources': sources[:COPY_FROM],
                                                         'back_tab': _tab(event)})


@login_required
def pull_list_now(request, id):
    """The pull list's lines as they are now, for the event page's script to swap in, so a phone left open shows what
    others have ticked and added."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not can_view(request.user, event):
        raise PermissionDenied
    return render(request, 'partials/_pull_list_places.html', {
        'event': event, 'places': crew.pull_list_by_place(event), 'out_and_back': event.kind.priced_by_gear,
        'can_pull': crew.on_crew(request.user, event) and not event.closed})


@login_required
@require_POST
def mark_pulled(request, id, item):
    """Tick a line off as pulled (on a rental, gone out), or untick it; on a rental of LNL's gear, ``returned`` ticks
    it back in instead. Not kept in the event's history: it changes a lot while the crew pulls. Answers the page's script
    with the new state, and anyone without it with the page."""
    event, refused = _pull_list_editor(request, id)
    if refused:
        return refused
    row = get_object_or_404(PullItem, pk=item, event=event)
    field = 'returned' if 'returned' in request.POST else 'pulled'
    if field == 'returned' and not event.kind.priced_by_gear:
        raise PermissionDenied  # only a rental's pull list has a Back box
    setattr(row, field, request.POST.get(field) == '1')
    row.save(update_fields=[field])
    if request.headers.get('Accept') == 'application/json':
        return JsonResponse({field: getattr(row, field)})
    return HttpResponseRedirect(_files_of(event))
