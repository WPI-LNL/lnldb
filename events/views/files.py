"""Photos of an event and its pull list. Other files are edited in ``flow.assignattach``, and sent by
``flow.download_attachment``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.views.decorators.http import require_POST

from events import copying, crew
from events.forms import PhotosForm, PullItemForm
from events.models import BaseEvent, EventAttachment, FileType, PullItem
from events.visibility import can_view, visible_to
from helpers.revision import set_revision_comment

#: The most events the copy page lists. The find box searches only these.
COPY_FROM = 300


def uploaded(formset, user):
    """Save a formset of files, remembering who added the new ones."""
    formset.save()
    EventAttachment.objects.filter(pk__in=[file.pk for file in formset.new_objects]).update(uploaded_by=user)


def _files_of(event):
    return HttpResponseRedirect(reverse('events:detail', args=[event.pk]) + '#files')


@login_required
def add_photos(request, id):
    """Add photos, from anyone who worked the event."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.event_images', event):
        raise PermissionDenied
    if event.closed:
        messages.error(request, 'Event is closed.')
        return _files_of(event)
    form = PhotosForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        photo = FileType.objects.filter(is_photo=True).first()
        set_revision_comment('Added photos', None)
        for picture in form.cleaned_data['photos']:
            EventAttachment.objects.create(
                event=event, attachment=picture, type=photo, note=form.cleaned_data['note'],
                may_market=form.cleaned_data['may_market'], uploaded_by=request.user)
        event.save()  # saving the event gives the change a revision in its history
        messages.success(request, "Thanks for the photos!")
        return _files_of(event)
    return render(request, 'event_photos.html', {'event': event, 'form': form})


def _pull_list_editor(request, id):
    """The event, if the person can change its pull list now. Anyone on the crew can, until the event is closed."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not crew.on_crew(request.user, event):
        raise PermissionDenied
    if event.closed:
        messages.error(request, 'Event is closed.')
        return event, _files_of(event)
    return event, None


@login_required
def edit_pull_list(request, id):
    """The whole pull list as a table, to fix or remove lines. Ticking things off and adding one are on the event page."""
    event, refused = _pull_list_editor(request, id)
    if refused:
        return refused
    mk = inlineformset_factory(BaseEvent, PullItem, form=PullItemForm, extra=3)
    formset = mk(request.POST or None, instance=event)
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment('Edited the pull list', None)
        formset.save()
        event.save()  # saving the event gives the change a revision in its history
        return _files_of(event)
    return render(request, 'event_pull_list.html', {'event': event, 'formset': formset, 'msg': 'Pull list'})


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
    return _files_of(event)


@login_required
def copy_pull_list(request, id):
    """Start from another event's pull list: the events with one that the person can see, newest first, and a button on
    each that adds its lines here, unticked."""
    event, refused = _pull_list_editor(request, id)
    if refused:
        return refused
    if request.method == 'POST':
        source = get_object_or_404(BaseEvent, pk=request.POST.get('source'))
        if source.pk == event.pk or not can_view(request.user, source):
            raise PermissionDenied
        set_revision_comment('Copied the pull list from %s' % source.event_name, None)
        count = copying.copy_pull_list(source, event)
        event.save()  # saving the event gives the change a revision in its history
        messages.success(request, 'Added %d line%s from %s.' % (count, '' if count == 1 else 's', source.event_name))
        return _files_of(event)
    sources = visible_to(request.user, BaseEvent.objects.filter(pull_list__isnull=False).exclude(pk=event.pk)) \
        .distinct().select_related('location').prefetch_related('pull_list__source').order_by('-datetime_start')
    return render(request, 'event_pull_list_copy.html', {'event': event, 'sources': sources[:COPY_FROM]})


@login_required
def pull_list_now(request, id):
    """The pull list's lines as they are now, for the event page's script to swap in, so a phone left open shows what
    others have ticked and added."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not can_view(request.user, event):
        raise PermissionDenied
    return render(request, 'partials/_pull_list_places.html', {
        'event': event, 'places': crew.pull_list_by_place(event),
        'can_pull': crew.on_crew(request.user, event) and not event.closed})


@login_required
@require_POST
def mark_pulled(request, id, item):
    """Tick a line off as pulled, or untick it. Not kept in the event's history: it changes a lot while the crew
    pulls. Answers the page's script with the new state, and anyone without it with the page."""
    event, refused = _pull_list_editor(request, id)
    if refused:
        return refused
    row = get_object_or_404(PullItem, pk=item, event=event)
    row.pulled = request.POST.get('pulled') == '1'
    row.save(update_fields=['pulled'])
    if request.headers.get('Accept') == 'application/json':
        return JsonResponse({'pulled': row.pulled})
    return _files_of(event)
