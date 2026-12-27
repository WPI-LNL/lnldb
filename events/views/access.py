"""The checks that open a page about one event: may this person see it, may they change it, and is it closed. Every page
that changes an event asks ``refuse`` or ``closed`` first, so none forgets that a closed event takes no changes. The
exceptions don't ask: hours, checking out, crew chief reports, crew notes, survey answers and what the event counts
as."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect

from events.visibility import can_view


def check_can_view(user, event):
    """Refuse (403) anyone who may not see this event (``events.visibility``): the rule for the event page and
    everything that shows the same details."""
    if not can_view(user, event):
        raise PermissionDenied


def closed(request, event, back=None):
    """If the event is closed, say so and return where to send the person: ``back``, or the event's page. None when
    it is open."""
    if not event.closed:
        return None
    messages.error(request, "This event is %s. An officer can reopen it." % event.get_state_display().lower())
    return HttpResponseRedirect(back or event.get_absolute_url())


def refuse(request, event, permission, back=None):
    """Refuse (403) someone who may not change this about the event, or not see it. If they may but it is closed, say so
    and return the page to send them to (``closed``). None when they can go on."""
    if not request.user.has_perm(permission, event) or not can_view(request.user, event):
        raise PermissionDenied
    return closed(request, event, back)
