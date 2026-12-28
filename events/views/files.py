"""An event's or a group's pull list, and saving files. An event's files are edited in ``flow.assignattach`` and sent
by ``flow.download_attachment``; a group's are edited and sent here. A pull list view takes ``group=True`` from its
group address, and then ``id`` is the group's."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.views.decorators.http import require_GET, require_POST

from data.forms import LinesInlineFormSet
from data.views import serve_file
from events import copying, crew, groups
from events.edits import tell_of_charges
from events.forms import AttachmentForm, PullItemForm
from events.models import BaseEvent, EventAttachment, EventGroup, PullItem
from events.visibility import can_view, visible_to
from helpers.revision import set_revision_comment
from helpers.util import curry_class, row_id
from .access import closed

#: The most events the copy page lists. The find box searches only these.
COPY_FROM = 300


def uploaded(formset, user):
    """Save a formset of files, remembering who added the new ones."""
    formset.save()
    EventAttachment.objects.filter(pk__in=[file.pk for file in formset.new_objects]).update(uploaded_by=user)


def _priced(owner):
    """Whether its pull list is priced: only a rental of LNL's gear's is, never a group's."""
    return isinstance(owner, BaseEvent) and owner.kind.priced_by_gear


def _tab(event):
    """The tab with the pull list: Resources, or Gear on a rental of LNL's gear, which has no Resources tab."""
    return 'gear' if _priced(event) else 'files'


def _files_of(owner):
    """That tab's address."""
    if isinstance(owner, EventGroup):
        return owner.get_absolute_url() + '#files'
    return reverse('events:detail', args=[owner.pk]) + '#' + _tab(owner)


def _pull_list_editor(request, id, group=False):
    """The event or group, if the person can change its pull list now. On an event, anyone on the crew can, and whoever
    can change the crew or what the client pays, until the event is closed (``crew.on_crew``). On a group, its crew and
    the same people, whoever can open its page (``groups.keeps_pull_list``)."""
    if group:
        item = get_object_or_404(EventGroup, pk=id)
        if not groups.keeps_pull_list(request.user, item) or not groups.can_open(request.user, item):
            raise PermissionDenied
        return item, None
    event = get_object_or_404(BaseEvent, pk=id)
    if not crew.on_crew(request.user, event) or not can_view(request.user, event):
        raise PermissionDenied
    if event.closed:
        return event, closed(request, event, _files_of(event))
    return event, None


def _owner_field(owner):
    """The pull list line's field that points at it."""
    return 'group' if isinstance(owner, EventGroup) else 'event'


@login_required
def edit_pull_list(request, id, group=False):
    """The whole pull list as a table, to fix or remove lines. Ticking things off and adding one are on the event's or
    group's page."""
    event, refused = _pull_list_editor(request, id, group)
    if refused:
        return refused
    priced = _priced(event)
    mk = inlineformset_factory(type(event) if group else BaseEvent, PullItem, form=PullItemForm,
                               formset=LinesInlineFormSet, fk_name=_owner_field(event))
    formset = mk(request.POST or None, instance=event, form_kwargs={
        'priced': priced, 'may_price': priced and request.user.has_perm('events.adjust_event_charges', event)})
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment('Edited the gear and prices' if priced else 'Edited the pull list', None)
        formset.save()
        event.save()  # saving the event gives the change a revision in its history
        if priced and formset.has_changed():
            tell_of_charges(event, request.user, 'Gear')
        return HttpResponseRedirect(_files_of(event))
    return render(request, 'event_pull_list.html', {'event': event, 'group': event if group else None,
                                                    'formset': formset, 'priced': priced, 'back_tab': _tab(event),
                                                    'back_url': _files_of(event),
                                                    'msg': 'Edit gear and prices' if priced else 'Edit pull list'})


@login_required
@require_POST
def add_to_pull_list(request, id, group=False):
    """One line added from the event's or group's page. The page's script asks for JSON, so the list is added to without
    a reload and the cursor stays in the box."""
    event, refused = _pull_list_editor(request, id, group)
    if refused:
        return refused
    form = PullItemForm(request.POST, prefix='pull')
    wants_json = request.headers.get('Accept') == 'application/json'
    if form.is_valid():
        setattr(form.instance, _owner_field(event), event)
        form.save()
    elif wants_json:
        return JsonResponse({'error': "Say what to bring, and how many."}, status=400)
    else:
        messages.error(request, "Say what to bring, and how many.")
    return JsonResponse({'added': form.instance.pk}) if wants_json else HttpResponseRedirect(_files_of(event))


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
def pull_list_now(request, id, group=False):
    """The pull list's lines as they are now, for the event's or group's page script to swap in, so a phone left open
    shows what others have ticked and added."""
    if group:
        item = get_object_or_404(EventGroup, pk=id)
        if not groups.can_open(request.user, item):
            raise PermissionDenied
        return render(request, 'partials/_pull_list_places.html', {
            'pull_group': item, 'places': crew.pull_list_by_place(item),
            'can_pull': groups.keeps_pull_list(request.user, item)})
    event = get_object_or_404(BaseEvent, pk=id)
    if not can_view(request.user, event):
        raise PermissionDenied
    return render(request, 'partials/_pull_list_places.html', {
        'event': event, 'places': crew.pull_list_by_place(event), 'out_and_back': event.kind.priced_by_gear,
        'can_pull': crew.on_crew(request.user, event) and not event.closed})


@login_required
@require_POST
def mark_pulled(request, id, item, group=False):
    """Tick a line off as pulled (on a rental, gone out), or untick it; on a rental of LNL's gear, ``returned`` ticks
    it back in instead. Not kept in the event's history: it changes a lot while the crew pulls. Answers the page's script
    with the new state, and anyone without it with the page."""
    event, refused = _pull_list_editor(request, id, group)
    if refused:
        return refused
    row = get_object_or_404(PullItem, pk=item, **{_owner_field(event): event})
    field = 'returned' if 'returned' in request.POST else 'pulled'
    if field == 'returned' and not _priced(event):
        raise PermissionDenied  # only a rental's pull list has a Back box
    setattr(row, field, request.POST.get(field) == '1')
    row.save(update_fields=[field])
    if request.headers.get('Accept') == 'application/json':
        return JsonResponse({field: getattr(row, field)})
    return HttpResponseRedirect(_files_of(event))


@login_required
def group_files(request, id):
    """Add and remove a group's own files: whoever may change any event's files, or a crew chief on its crew
    (``groups.edits_files``), if they can open its page. Nobody is emailed: the group's crew sees them on its events."""
    item = get_object_or_404(EventGroup, pk=id)
    if not groups.can_open(request.user, item) or not groups.edits_files(request.user, item):
        raise PermissionDenied
    mk = inlineformset_factory(EventGroup, EventAttachment, formset=LinesInlineFormSet, fk_name='group',
                               form=curry_class(AttachmentForm, event=None), exclude=[])
    formset = mk(request.POST or None, request.FILES or None, instance=item)
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment("Edited the group's files", None)
        uploaded(formset, request.user)
        item.save()  # saving the group gives the change a revision in its history
        return HttpResponseRedirect(item.get_absolute_url() + '#files')
    return render(request, 'formset_crispy_attachments.html', {
        'event': item, 'group': item, 'formset': formset, 'back_url': item.get_absolute_url() + '#files'})


@login_required
@require_GET
def group_attachment(request, id, att_id):
    """Send one of a group's own files to someone who can open its page."""
    item = get_object_or_404(EventGroup, pk=id)
    if not groups.can_open(request.user, item):
        raise PermissionDenied
    att = get_object_or_404(EventAttachment, pk=att_id, group=item)
    if not att.attachment:
        return HttpResponseRedirect(att.link)
    return serve_file(request, att.attachment, forced_name=att.file_name)
