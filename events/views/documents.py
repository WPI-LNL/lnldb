"""Sending estimates and quotes, keeping them, recording that one was accepted, and pricing an event again. The rules are
in ``events/documents.py`` and ``events/pricing.py``."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils.crypto import constant_time_compare

from data.views import serve_file
from events import documents, pricing
from events.forms import AcceptQuoteForm, RepriceForm, SendDocumentForm
from events.models import BaseEvent, Document, Event2019, EventGroup
from events.workflow import Caution
from helpers.revision import set_revision_comment


def _sends(user, about):
    return user.has_perm('events.send_event_documents') if isinstance(about, EventGroup) \
        else user.has_perm('events.send_event_documents', about)


def _home(about):
    """The page a document belongs to, at the part that lists it."""
    if isinstance(about, EventGroup):
        return about.get_absolute_url() + '#documents'
    return reverse('events:detail', args=[about.pk]) + '#billing'


@login_required
def send_document(request, id, kind, group=False):
    """Send an estimate or a quote for an event or a group, after seeing what it comes to."""
    about = get_object_or_404(EventGroup if group else BaseEvent, pk=id)
    if not _sends(request.user, about):
        raise PermissionDenied
    if not documents.can_quote(about):
        messages.error(request, "There is nothing to quote here. It's LNL's own, not billed, or already reviewed.")
        return HttpResponseRedirect(_home(about))
    cautions = [Caution(problem, True) for problem in documents.problems(about)]
    if not documents.total_of(about):
        cautions.append(Caution('It comes to $0.', False))
    form = SendDocumentForm(request.POST or None, about=about, kind=kind, recipients=documents.recipients(about),
                            reason_required=any(caution.reason for caution in cautions))
    if request.method == 'POST' and form.is_valid():
        reason = form.cleaned_data.get('reason')
        set_revision_comment('Sent %s.%s' % ('a quote' if kind == 'quote' else 'an estimate',
                                             ' ' + reason if reason else ''), None)
        document = documents.send(about, kind, request.user, form.addresses, form.cleaned_data['message'])
        for event in documents.events_of(about):
            event.save()  # saving the event gives the change a revision in its history
        messages.success(request, '%s %d is saved%s.' % (
            document.get_kind_display(), document.version,
            ' and on its way to %s' % document.sent_to if document.sent_to else '. Download it to hand it over'))
        return HttpResponseRedirect(_home(about))
    return render(request, 'event_send_document.html', {
        'about': about, 'group': about if group else None, 'event': None if group else about, 'form': form,
        'kind': Document.Kind(kind), 'cautions': cautions, 'events': documents.events_of(about),
        'total': documents.total_of(about)})


@login_required
def preview_document(request, id, kind, group=False):
    """What an estimate or a quote would look like if it were sent now. Nothing is kept."""
    from pdfs.views import draw_document
    about = get_object_or_404(EventGroup if group else BaseEvent, pk=id)
    if not _sends(request.user, about):
        raise PermissionDenied
    response = HttpResponse(draw_document(about, kind, preview=True), content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="preview.pdf"'
    return response


def can_read(user, document):
    """A sent document is for whoever can see the event's billing: officers, its crew chiefs and its clients. A group's is
    for those who can see the billing of any of its events."""
    events = [document.event] if document.event_id else document.group.events.all()
    return any(user.has_perm('events.view_event_billing', event) for event in events)


@login_required
def read_document(request, document_id):
    """A document exactly as it was sent."""
    document = get_object_or_404(Document, pk=document_id)
    if not can_read(request.user, document):
        raise PermissionDenied
    return serve_file(request, document.file, forced_name=documents.file_name(document))


def _by_link(document_id, key):
    """The document a link is for. A link to one that isn't there and a wrong key look the same."""
    document = Document.objects.exclude(kind=Document.Kind.INVOICE).filter(pk=document_id).first()
    if document is None or not constant_time_compare(key, documents.key_for(document)):
        raise Http404
    return document


def document_page(request, document_id, key):
    """An estimate or a quote for whoever has its link, with no sign-in: its lines as they were sent, the PDF, and Accept.
    Accepting takes signing in as one of the client's people."""
    document = _by_link(document_id, key)
    waiting = documents.can_accept(document)
    client = request.user.is_authenticated and documents.is_client(request.user, document)
    if request.method == 'POST':
        if not client:
            raise PermissionDenied
        if waiting:
            documents.accept(document, request.user.get_full_name() or str(request.user), request.user,
                             request.POST.get('note', '')[:255])
            messages.success(request, "Thank you! We've told Lens and Lights. They'll confirm your event.")
        return HttpResponseRedirect(request.path)
    response = render(request, 'document_page.html', {
        'document': document, 'waiting': waiting, 'client': client, 'latest': document.is_latest,
        'pdf': reverse('events:document-page-pdf', args=[document.pk, key])})
    response['X-Robots-Tag'] = 'noindex'
    return response


def document_page_pdf(request, document_id, key):
    """The PDF, for whoever has the document's link."""
    document = _by_link(document_id, key)
    return serve_file(request, document.file, forced_name=documents.file_name(document))


@login_required
def accept_document(request, document_id):
    """Record that the client accepted a quote. It tells exec and changes nothing else."""
    document = get_object_or_404(Document, pk=document_id, kind=Document.Kind.QUOTE)
    if not _sends(request.user, document.about):
        raise PermissionDenied
    if document.accepted_on or not document.is_latest:
        messages.error(request, "That quote has been accepted already." if document.accepted_on else
                       "A newer quote has been sent. Record the answer on that one.")
        return HttpResponseRedirect(_home(document.about))
    form = AcceptQuoteForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        documents.accept(document, form.cleaned_data['who'], request.user, form.cleaned_data['note'])
        messages.success(request, "Recorded. Exec have been told. Confirm the event when LNL is ready to.")
        return HttpResponseRedirect(_home(document.about))
    return render(request, 'event_accept_quote.html', {'document': document, 'form': form, 'event': document.event,
                                                       'group': document.group})


@login_required
def reprice(request, id):
    """Price an event from its price list again, after its prices were fixed by a quote or a bill."""
    event = get_object_or_404(Event2019, pk=id)
    if not request.user.has_perm('events.adjust_event_charges', event):
        raise PermissionDenied
    back = reverse('events:detail', args=[event.pk]) + '#billing'
    if event.closed or event.prices_frozen_on is None:
        messages.error(request, 'Event is closed.' if event.closed else "This event's prices aren't fixed.")
        return HttpResponseRedirect(back)
    was = event.cost_total
    form = RepriceForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment('Repriced from the price list. %s' % form.cleaned_data['reason'], None)
        pricing.reprice(event)
        event.save()  # saving the event gives the change a revision in its history
        messages.success(request, "Priced from %s again. A new quote or bill fixes the prices." % (
            event.pricelist or 'the base prices'))
        return HttpResponseRedirect(back)
    return render(request, 'event_reprice.html', {
        'event': event, 'form': form, 'was': was, 'now': pricing.price_after_repricing(event),
        'quote': next((document for document in documents.history(event)
                       if document.kind == Document.Kind.QUOTE and document.counts), None)})
