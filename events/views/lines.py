"""An event's services: what the client asked for on each, and the order they are listed in."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseBadRequest, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.views.decorators.http import require_POST

from events.forms import RequestsForm
from events.models import BaseEvent
from helpers.revision import set_revision_comment


@login_required
def requests(request, id):
    """What the client needs from each service: the answers to its questions, and anything else."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.edit_event_text', event):
        raise PermissionDenied
    back = reverse('events:detail', args=[event.pk]) + '#services'
    if event.closed:
        messages.error(request, 'Event is closed.')
        return HttpResponseRedirect(back)
    form = RequestsForm(request.POST or None, services=event.serviceinstance_set.select_related('service'))
    if request.method == 'POST' and form.is_valid():
        set_revision_comment('Edited what was asked for', None)
        form.save()
        event.save()  # saving the event gives the change a revision in its history
        return HttpResponseRedirect(back)
    return render(request, 'event_requests.html', {'event': event, 'form': form})


@login_required
@require_POST
def order_lines(request, id):
    """Keep the order the services table was dragged into. ``line`` is ``service-<id>`` or ``extra-<id>``, in order."""
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.adjust_event_charges', event) or event.closed:
        raise PermissionDenied
    for number, line in enumerate(request.POST.getlist('line'), start=1):
        kind, _, pk = line.partition('-')
        lines = {'service': event.serviceinstance_set, 'extra': event.extrainstance_set}.get(kind)
        if lines is None or not pk.isdigit():
            return HttpResponseBadRequest()
        lines.filter(pk=pk).update(order=number)
    return JsonResponse({'saved': True})
