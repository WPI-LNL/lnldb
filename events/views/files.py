"""Photos of an event, its patch and its pull list. Other files are edited in ``flow.assignattach``, and sent by
``flow.download_attachment``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse

from events import crew
from events.forms import PhotosForm
from events.models import BaseEvent, EventAttachment, FileType, PatchRow, PullItem
from helpers.revision import set_revision_comment

#: The two lists an event can have: the model, its fields, the title.
LISTS = {
    'patch': (PatchRow, ('channel', 'source', 'input', 'stand', 'note'), 'Patch'),
    'pull_list': (PullItem, ('quantity', 'item', 'note', 'pulled'), 'Pull list'),
}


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


@login_required
def edit_list(request, id, which):
    """The patch or the pull list, one row a line, for the event's crew."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not crew.on_crew(request.user, event):
        raise PermissionDenied
    if event.closed:
        messages.error(request, 'Event is closed.')
        return _files_of(event)
    model, fields, title = LISTS[which]
    formset = inlineformset_factory(BaseEvent, model, fields=fields, extra=5)(request.POST or None, instance=event)
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment('Edited the %s' % title.lower(), None)
        formset.save()
        event.save()  # saving the event gives the change a revision in its history
        return _files_of(event)
    return render(request, 'formset_event_list.html', {'event': event, 'formset': formset, 'msg': title, 'which': which})
