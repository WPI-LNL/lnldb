"""An event's services: the one page that edits them, their extras and what the client asked for on each
(``docs/plans/services-editor.md``), including the order they are listed in."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse

from events import pricing
from events.edits import tell_of_edit
from events.forms import ServicesForm
from events.models import BaseEvent, Event2019, EventKind
from events.visibility import can_view
from helpers.revision import set_revision_comment
from .access import closed


@login_required
def services(request, id):
    """Edit an event's services, what the client said about each, and their extras, on one page. Choosing services and
    extras takes ``adjust_event_charges``, the notes and answers ``edit_event_text``; someone with one of them sees the
    booked services as text, and no extras. Saving tells people as an edit does. A service that now has questions brings
    them back here."""
    event = get_object_or_404(BaseEvent, pk=id)
    back = reverse('events:detail', args=[event.pk]) + '#services'
    if not isinstance(event, Event2019):
        return HttpResponseRedirect(reverse('events:extras', args=[event.pk]))
    if event.kind.priced_by_gear:
        # A rental of LNL's gear has no services: it is priced from its pull list
        return HttpResponseRedirect(reverse('events:pull-list', args=[event.pk]))
    charges = request.user.has_perm('events.adjust_event_charges', event)
    text = request.user.has_perm('events.edit_event_text', event)
    if not (charges or text) or not can_view(request.user, event):
        raise PermissionDenied
    refused = closed(request, event, back)
    if refused:
        return refused
    form = ServicesForm(request.POST or None, event=event, charges=charges, text=text).sent_by(request)
    changed_since = None
    if request.method == 'POST' and form.is_valid() and form.gone:
        messages.warning(request, "A service was removed or swapped while you had this page open. What you typed for it "
                                  "isn't saved. %s" % ' '.join('"%s"' % text for text in form.gone if text))
    if request.method == 'POST' and form.is_valid() and form.held_back():
        sent, form = form, ServicesForm(event=event, charges=charges, text=text)
        changed_since = form.put_back(sent)
    elif request.method == 'POST' and form.is_valid():
        had_projection = event.has_projection
        booked_projection = _books_projection(event)
        set_revision_comment('Edited services', None)
        changed, to_answer = form.save()
        if not changed:
            return HttpResponseRedirect(back)
        pricing.apply_automatic_discounts(event)
        event.save()  # saving the event gives the change a revision in its history
        if not event.is_test:
            tell_of_edit(event, request.user, ['services'], had_projection, ["Services"])
        if not booked_projection and not event.is_film and _books_projection(event):
            # Only films are projection's, so a film made as an Event would be missed. An Event on purpose (a film on
            # the quad) just ignores this.
            film = EventKind.for_purpose(EventKind.Purpose.FILM)
            messages.warning(request, "This books projection, but it isn't a film, so the Head Projectionist won't "
                                      "see it. If it is a film, change its kind to %s on Edit." % (film or 'Film'))
        if to_answer:
            messages.info(request, "Saved. Answer the questions for %s." % ', '.join(str(line.service) for line in to_answer))
            return HttpResponseRedirect(reverse('events:services', args=[event.pk]))
        messages.success(request, "Services saved.")
        return HttpResponseRedirect(back)
    # A form in parts, its categories listed beside it as on the event form
    parts = form.parts()
    if not charges:
        parts = [group for group in parts if group['lines']]  # there is nothing else here they can fill in
    sections = [{'key': 'services-%d' % group['category'].pk, 'title': group['category'], 'errors': group['errors']}
                for group in parts]
    return render(request, 'event_services.html', {'event': event, 'form': form, 'parts': parts, 'sections': sections,
                                                   'charges': charges, 'changed_since': changed_since},
                  status=409 if changed_since else 400 if request.method == 'POST' else 200)


def _books_projection(event):
    """Whether a projection service is booked. That doesn't make the event Projection's: only being a film does."""
    return event.serviceinstance_set.filter(service__category__is_projection=True).exists()


@login_required
def requests(request, id):
    """The old address of the What's-needed page, which is part of the services page."""
    return HttpResponseRedirect(reverse('events:services', args=[id]))

