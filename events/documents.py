"""Estimates and quotes sent to clients, for an event or a whole group, and whether a quote was accepted.

A document is made when it is sent, not when it is looked at: the PDF, the total and who it went to are kept as a
``Document`` that never changes. Sending again makes the next version, and only the latest of its kind counts. Sending a
quote freezes the event's prices (``events/pricing.py``), or every event's in the group, so the bill matches it. An
estimate is the same page with another word in its corner, and freezes nothing.

A client accepting a quote is recorded here and exec is told. It confirms nothing: an officer does that.
"""
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from events import pricing
from events.models import BaseEvent, Document, Event2019, Organization, get_host
from events.states import State

#: The statuses in which an event can still be quoted. After review it is billed instead.
QUOTABLE = (State.EXPECTED, State.REQUESTED, State.ACCEPTED, State.CONFIRMED, State.HAPPENED)


def events_of(about):
    """The events a document covers: the event itself, or a group's events that can still be quoted."""
    if isinstance(about, BaseEvent):
        return [about]
    return [event for event in about.events.filter(
        state__in=QUOTABLE, kind__billable=True).order_by('datetime_start') if isinstance(event, Event2019)]


def can_quote(about):
    """Whether there is anything to quote: something billable, not yet reviewed, and not LNL's own."""
    if about.lnl_own:
        return False
    if isinstance(about, BaseEvent):
        return isinstance(about, Event2019) and about.kind.billable and about.state in QUOTABLE
    return not about.reviewed_on and bool(events_of(about))


def total_of(about):
    return sum(event.cost_total for event in events_of(about))


def problems(about):
    """What is wrong with the price, as sentences (``pricing.problems``), naming the event when there are several."""
    events = events_of(about)
    return [problem if len(events) == 1 else '%s: %s' % (event.event_name, problem)
            for event in events for problem in pricing.problems(event)]


def history(about):
    """Every document sent for an event, its group's included, newest first, each marked with whether it counts."""
    sent = Document.objects.filter(event=about) if isinstance(about, BaseEvent) else Document.objects.filter(group=about)
    if isinstance(about, BaseEvent) and about.group_id:
        sent = sent | Document.objects.filter(group=about.group_id)
    sent = list(sent.select_related('event', 'group', 'sent_by'))
    newest = {}
    for document in sent:
        key = (document.event_id, document.group_id, document.kind)
        newest[key] = max(newest.get(key, 0), document.version)
    for document in sent:
        document.counts = newest[document.event_id, document.group_id, document.kind] == document.version
    return sent


def accepted_quote(about):
    """The quote in force that the client has accepted: the latest version, for the event or its group. None when the
    latest hasn't been, even if an older one was."""
    return next((document for document in history(about) if document.kind == Document.Kind.QUOTE and document.counts
                 and document.accepted_on), None)


def clients_of(about):
    """The clients a document can go to: the payer, then the event's clients."""
    if isinstance(about, BaseEvent):
        found = [about.billing_org] if about.billing_org else []
        return found + [org for org in about.org.all() if org not in found]
    found = [about.payer] if about.payer else []
    return found + [org for org in Organization.objects.filter(events__group=about).distinct() if org not in found]


def recipients(about):
    """``[(address, who)]`` to offer when sending: the requesters and the clients' addresses."""
    found = {}
    for event in events_of(about):
        if event.contact and event.contact.email:
            found.setdefault(event.contact.email, 'Requester, %s' % event.contact)
    for org in clients_of(about):
        if org.exec_email:
            found.setdefault(org.exec_email, org.name)
    return list(found.items())


def keep(about, kind, pdf, total, user=None, sent_to=()):
    """Store a document as it was sent, as the next version of its kind."""
    where = {'event': about} if isinstance(about, BaseEvent) else {'group': about}
    last = Document.objects.filter(kind=kind, **where).order_by('-version').values_list('version', flat=True).first()
    document = Document(kind=kind, version=(last or 0) + 1, total=total, sent_by=user, sent_to=', '.join(sent_to), **where)
    document.file.save('document.pdf', ContentFile(pdf), save=False)
    document.save()
    return document


def send(about, kind, user, to=(), message=''):
    """Make and send an estimate or a quote. With nobody in ``to`` it is only kept, for handing over some other way."""
    from emails.generators import DefaultLNLEmailGenerator
    from pdfs.views import draw_document

    with transaction.atomic():
        if kind == Document.Kind.QUOTE:
            for event in events_of(about):
                pricing.freeze(event)
        pdf = draw_document(about, kind)
        document = keep(about, kind, pdf, total_of(about), user, to)
    if to:
        DefaultLNLEmailGenerator(
            subject='%s for %s' % (document.get_kind_display(), about), to_emails=list(to), body=message,
            bcc=[settings.EMAIL_TARGET_VP_DB], reply_to=[settings.EMAIL_TARGET_VP],
            attachments=[{'file_handle': pdf, 'name': file_name(document)}]).send()
    return document


def file_name(document):
    from django.utils.text import slugify
    return '%s-%s-%d.pdf' % (slugify(str(document.about)), document.kind, document.version)


def accept(document, who, user=None, note=''):
    """Record that the client said yes to a quote, and tell exec, who confirm the event themselves. ``user`` is whoever
    recorded it."""
    from emails.generators import DefaultLNLEmailGenerator

    document.accepted_on, document.accepted_by, document.accepted_note = timezone.now(), who, note
    document.accepted_recorded_by = user
    document.save()
    about = document.about
    path = about.get_absolute_url() if hasattr(about, 'get_absolute_url') else '/db/events/view/%d/' % about.pk
    DefaultLNLEmailGenerator(
        subject='Quote accepted: %s' % about, to_emails=[settings.EMAIL_TARGET_VP_DB],
        body='%s accepted quote %d for %s.%s\n\nNothing is confirmed until an officer confirms it: %s%s' % (
            who, document.version, about, ' They said: "%s"' % note if note else '', get_host(), path)).send()
