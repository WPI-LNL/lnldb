"""Estimates and quotes for clients, for an event or a whole group, and whether a quote was accepted.

An officer makes one and attaches the PDF to their own email to the client: the site never emails a quote or an
estimate, since it usually comes up in a thread with the client. Making one keeps the PDF, the total and its lines as a
``Document`` that never changes. Making another is the next version, and only the latest of its kind counts. Making a
quote freezes the event's prices (``events/pricing.py``), or every event's in the group, so the bill matches it. An
estimate is the same PDF with another word in its corner, and freezes nothing.

When the client says yes, an officer records it. Exec is told, and nothing is confirmed: an officer does that.
"""
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from events import pricing
from events.models import BaseEvent, Document, Event2019
from events.states import BEFORE_REVIEW
from events.tell import link_to, tell_exec


def events_of(about):
    """The events a document covers: the event itself, or a group's events that can still be quoted."""
    if isinstance(about, BaseEvent):
        return [about]
    return [event for event in about.events.filter(
        state__in=BEFORE_REVIEW, kind__billable=True).order_by('datetime_start') if isinstance(event, Event2019)]


def can_quote(about):
    """Whether there is anything to quote: something billable, not yet reviewed, and not LNL's own."""
    if about.lnl_own:
        return False
    if isinstance(about, BaseEvent):
        return isinstance(about, Event2019) and about.kind.billable and about.state in BEFORE_REVIEW
    return not about.reviewed_on and bool(events_of(about))


def total_of(about):
    events = events_of(about)
    if not isinstance(about, BaseEvent):
        pricing.load(events)  # read only here
    return sum(event.cost_total for event in events)


def problems(about):
    """What is wrong with the price, as sentences (``pricing.problems``), naming the event when there are several."""
    events = events_of(about)
    return [problem if len(events) == 1 else '%s: %s' % (event.event_name, problem)
            for event in events for problem in pricing.problems(event)]


def history(about):
    """Every document made for an event, its group's included, newest first, each marked with whether it counts."""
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
        # On an event's page, one made for its whole group says so
        document.for_group = isinstance(about, BaseEvent) and document.group_id is not None
    return sent


def accepted_quote(about):
    """The quote in force that the client has accepted: the latest version, for the event or its group. None when the
    latest hasn't been, even if an older one was."""
    return next((document for document in history(about) if document.kind == Document.Kind.QUOTE and document.counts
                 and document.accepted_on), None)


def revised_quote(event):
    """An event's latest quote, while it waits for an answer and the client had accepted an earlier one. A change after they
    said yes is normal and undoes nothing, but someone should know they haven't agreed to it. None otherwise, and once the
    event is reviewed, when the bill is what counts."""
    if event.state not in BEFORE_REVIEW:
        return None
    quotes = [document for document in history(event) if document.kind == Document.Kind.QUOTE]
    accepted = {(document.event_id, document.group_id) for document in quotes if document.accepted_on}
    return next((document for document in quotes if document.counts and not document.accepted_on
                 and (document.event_id, document.group_id) in accepted), None)


def stale_quote(about):
    """The latest quote for an event (or its group's) or a group, when what it comes to now differs from what the quote
    said, so the client hasn't seen the price: ``(quote, total now)``. None when there is no quote, the prices still
    match, or it can't be quoted any more (reviewed, canceled, LNL's own). Estimates aren't checked: they are rough."""
    quotes = [document for document in history(about) if document.kind == Document.Kind.QUOTE and document.counts]
    if not quotes:
        return None
    latest = max(quotes, key=lambda document: document.sent_on)
    # The page's own event rather than the quote's, which is loaded as a plain BaseEvent with no price
    quoted = about if latest.group_id is None or not isinstance(about, BaseEvent) else latest.group
    if not can_quote(quoted):
        return None
    now = total_of(quoted)
    return None if now == latest.total else (latest, now)


def _row(name, quantity, unit, total, about=''):
    return {'name': str(name), 'about': about or '', 'quantity': quantity, 'unit': None if unit is None else '%.2f' % unit,
            'total': '%.2f' % total}


def snapshot(about):
    """What a document says, one entry for each event with its lines in sections, as it was made and never what the event
    comes to today. Kept with each estimate and quote, though nothing shows it yet. Amounts are strings with two
    decimals."""
    found = []
    for event in events_of(about):
        sections = []
        for category in sorted(event.categories | {line.extra.category for line in event.extrainstance_set.all()},
                               key=lambda category: (category.order, category.name)):
            rows = [_row(line.service, 1, line.cost, line.cost, line.service.help_desc)
                    for line in event.serviceinstance_set.filter(service__category=category)]
            rows += [_row(line.extra, line.quant, line.cost, line.totalcost)
                     for line in event.extrainstance_set.filter(extra__category=category)]
            if rows:
                sections.append({'title': category.name, 'rows': rows, 'covered': event.is_sga_funded})
        # Over everything they cover rather than by category, where each rounding could leave the total a cent out
        rows = [_row('%s (%g%%)' % (fee, percent), None, None, value) for (fee, percent), value in event.fee_values.items()]
        rows += [_row('%s (%g%%)' % (discount, percent), None, None, -value)
                 for (discount, percent), value in event.discount_values.items()]
        if event.discount_applied:
            rows.append(_row('Lighting and sound together (15%)', None, None, -event.discount_value))
        if rows:
            sections.append({'title': 'Fees and discounts', 'rows': rows, 'covered': event.is_sga_funded})
        # LNL's own gear rented out: the unit is each item for the whole time, and SGA-funded doesn't pay it
        gear = [_row(line.item, line.quantity, line.each_total, line.totalcost, line.terms)
                for line in event.gear_lines]
        if gear:
            sections.append({'title': 'Gear', 'rows': gear, 'covered': event.is_sga_funded})
        rentals = [_row(rental.name, rental.quantity, rental.cost, rental.totalcost) for rental in event.rentals.all()]
        if rentals and event.uses_new_discounts:
            if event.rental_fee_total and not event.is_sga_funded:
                rentals.append(_row('LNL sub-rental fee (%g%%)' % event.rental_fee_percent, None, None, event.rental_fee_total))
            sections.append({'title': 'Sub-rentals', 'rows': rentals, 'covered': False})
        oneoffs = [_row(oneoff.key_name, oneoff.key_quantity, oneoff.key_value, oneoff.totalcost) for oneoff in event.oneoffs]
        if oneoffs:
            sections.append({'title': 'Other charges', 'rows': oneoffs, 'covered': False})
        found.append({'name': event.event_name, 'when': event.datetime_nice, 'where': str(event.location),
                      'sections': sections, 'total': '%.2f' % event.cost_total})
    return found


def keep(about, kind, pdf, total, user=None, sent_to=()):
    """Store a document as it was made (and, for a bill, sent), as the next version of its kind."""
    where = {'event': about} if isinstance(about, BaseEvent) else {'group': about}
    last = Document.objects.filter(kind=kind, **where).order_by('-version').values_list('version', flat=True).first()
    document = Document(kind=kind, version=(last or 0) + 1, total=total, sent_by=user, sent_to=', '.join(sent_to),
                        lines=[] if kind == Document.Kind.INVOICE else snapshot(about), **where)
    document.file.save('document.pdf', ContentFile(pdf), save=False)
    document.save()
    return document


def make(about, kind, user):
    """Make an estimate or a quote and keep it, for the officer to attach to their own email. A quote freezes the
    prices first, so the PDF and the bill agree."""
    from pdfs.views import draw_document

    with transaction.atomic():
        if kind == Document.Kind.QUOTE:
            for event in events_of(about):
                pricing.freeze(event)
        return keep(about, kind, draw_document(about, kind), total_of(about), user)


def file_name(document):
    from django.utils.text import slugify
    return '%s-%s-%d.pdf' % (slugify(str(document.about)), document.kind, document.version)


def accept(document, who, user=None, note=''):
    """Record that the client said yes to a quote, and tell exec, who confirm the event themselves. ``user`` is whoever
    recorded it."""
    document.accepted_on, document.accepted_by, document.accepted_note = timezone.now(), who, note
    document.accepted_recorded_by = user
    document.save()
    about = document.about
    tell_exec('Quote accepted: %s' % about, '%s accepted quote %d for %s.%s\n\nNothing is confirmed until an officer '
              'confirms it: %s' % (who, document.version, about, ' They said: "%s"' % note if note else '', link_to(about)))
