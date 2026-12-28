"""Making estimates and quotes, keeping them, recording that one was accepted, and pricing an event again. The rules are
in ``events/documents.py`` and ``events/pricing.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse

from data.views import serve_file
from events import documents, groups, pricing
from events.edits import tell_of_charges
from events.forms import AcceptQuoteForm, MakeDocumentForm, RepriceForm
from events.models import BaseEvent, Document, Event2019, EventGroup
from events.states import UNDECIDED
from events.visibility import can_view
from events.workflow import Caution
from helpers.revision import set_revision_comment


def _sends(user, about):
    """Whoever sends documents, for an event they can see, or a group whose events they can all see."""
    if isinstance(about, EventGroup):
        return user.has_perm('events.send_event_documents') and groups.sees_all(user, about)
    return user.has_perm('events.send_event_documents', about) and can_view(user, about)


def _home(about, download=None):
    """The page a document belongs to, at the part that lists it. With ``download``, that page starts downloading it."""
    page = about.get_absolute_url() if isinstance(about, EventGroup) else reverse('events:detail', args=[about.pk])
    return '%s%s#%s' % (page, '?download=%d' % download.pk if download else '',
                        'documents' if isinstance(about, EventGroup) else 'billing')


def _priced(about):
    """The events a document would cover, read again with their prices loaded (``pricing.load``), for adding up and for
    the page to list. Read again, and never the event the view holds: making a quote fixes prices, and nothing that
    changes them may have them loaded first."""
    events = documents.events_of(about)
    if isinstance(about, BaseEvent):
        events = list(Event2019.objects.filter(pk=about.pk))
    pricing.load(events)
    return events


@login_required
def make_document(request, id, kind, group=False):
    """Make an estimate or a quote for an event or a group and keep it, then go back with the PDF downloading, for the
    officer to attach to their own email. One click from the event's page: this page only shows first when something is
    wrong with the price (a problem needs a reason) or it comes to $0."""
    about = get_object_or_404(EventGroup if group else BaseEvent, pk=id)
    if not _sends(request.user, about):
        raise PermissionDenied
    if not documents.can_quote(about):
        messages.error(request, "There is nothing to quote here. It's LNL's own, not billed, or already reviewed.")
        return HttpResponseRedirect(_home(about))
    events = _priced(about)
    cautions = [Caution(problem, True) for problem in documents.problems(about, events)]
    total = sum(event.cost_total for event in events)
    if not total:
        cautions.append(Caution('It comes to $0.', False))
    checked = request.method == 'POST' and (not cautions or 'checked' in request.POST)
    form = MakeDocumentForm(request.POST if checked else None, reason_required=any(caution.reason for caution in cautions))
    if checked and form.is_valid():
        reason = form.cleaned_data.get('reason')
        set_revision_comment('Made %s.%s' % ('a quote' if kind == 'quote' else 'an estimate',
                                             ' ' + reason if reason else ''), None)
        document = documents.make(about, kind, request.user)
        for event in documents.events_of(about):
            event.save()  # saving the event gives the change a revision in its history
        messages.success(request, '%s %d is made and downloading. Attach it to your email to the client.' % (
            document.get_kind_display(), document.version))
        return HttpResponseRedirect(_home(about, download=document))
    return render(request, 'event_make_document.html', {
        'about': about, 'group': about if group else None, 'event': None if group else about, 'form': form,
        'kind': Document.Kind(kind), 'cautions': cautions, 'events': events, 'total': total})


@login_required
def preview_document(request, id, kind, group=False):
    """What an estimate or a quote would look like if it were made now. Nothing is kept."""
    from pdfs.views import draw_document
    about = get_object_or_404(EventGroup if group else BaseEvent, pk=id)
    if not _sends(request.user, about):
        raise PermissionDenied
    response = HttpResponse(draw_document(about, kind, preview=True, by=request.user), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="preview.pdf"'
    return response


def can_read(user, document):
    """A sent document is for whoever can see the event and its billing: officers, its crew chiefs and its clients. A
    group's covers all its events, so it is for those who can see every one of them and its billing."""
    events = [document.event] if document.event_id else list(document.group.events.all())
    return bool(events) and all(
        user.has_perm('events.view_event_billing', event) and can_view(user, event) for event in events)


@login_required
def read_document(request, document_id):
    """A document exactly as it was made."""
    document = get_object_or_404(Document, pk=document_id)
    if not can_read(request.user, document):
        raise PermissionDenied
    return serve_file(request, document.file, forced_name=documents.file_name(document))


@login_required
def accept_document(request, document_id):
    """Record that the client accepted a quote. It tells exec and changes nothing else."""
    # One answer at a time, so a form sent twice at once records it and tells exec once
    rows = Document.objects.select_for_update() if request.method == 'POST' else Document.objects
    document = get_object_or_404(rows, pk=document_id, kind=Document.Kind.QUOTE)
    if not _sends(request.user, document.about):
        raise PermissionDenied
    if document.accepted_on or not document.is_latest:
        messages.error(request, "That quote has been accepted already." if document.accepted_on else
                       "There is a newer quote. Record the answer on that one.")
        return HttpResponseRedirect(_home(document.about))
    waiting = any(event.state in UNDECIDED for event in documents.events_of(document.about))
    form = AcceptQuoteForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        documents.accept(document, form.cleaned_data['who'], request.user, form.cleaned_data['note'])
        messages.success(request, "Recorded. Exec have been told."
                         + (" Confirm the event when LNL is ready to." if waiting else ""))
        return HttpResponseRedirect(_home(document.about))
    return render(request, 'event_accept_quote.html', {'document': document, 'form': form, 'event': document.event,
                                                       'group': document.group, 'waiting': waiting})


@login_required
def reprice(request, id):
    """Price an event from its price list again, after its prices were fixed by a quote or a bill. For officers, like the
    price list itself, so it asks for the site-wide permission: being the event's crew chief or client isn't enough."""
    event = get_object_or_404(Event2019, pk=id)
    if not request.user.has_perm('events.edit_event_fund') or not can_view(request.user, event):
        raise PermissionDenied
    back = reverse('events:detail', args=[event.pk]) + '#billing'
    if event.closed or event.prices_frozen_on is None:
        messages.error(request, "This event is %s. An officer can reopen it." % event.get_state_display().lower()
                       if event.closed else "This event's prices aren't fixed.")
        return HttpResponseRedirect(back)
    form = RepriceForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment('Repriced from the price list. %s' % form.cleaned_data['reason'], None)
        pricing.reprice(event)
        event.save()  # saving the event gives the change a revision in its history
        tell_of_charges(event, request.user, 'Prices (priced from the price list again)')
        messages.success(request, "Priced from %s again. A new quote or bill fixes the prices." % (
            event.pricelist or 'the base prices'))
        return HttpResponseRedirect(back)
    pricing.load([event])  # only to show: nothing was repriced on the way here
    return render(request, 'event_reprice.html', {
        'event': event, 'form': form, 'was': event.cost_total, 'now': pricing.price_after_repricing(event),
        'quote': next((document for document in documents.history(event)
                       if document.kind == Document.Kind.QUOTE and document.counts), None)})
