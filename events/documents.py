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
from django.utils.text import slugify

from events import pricing
from events.models import BaseEvent, Document, Event2019, EventGroup, StatusChange, rows_of
from events.states import BEFORE_REVIEW, UNDECIDED, State
from events.tell import link_to, tell_exec


def events_of(about, events=None):
    """The events a document covers: the event itself, or a group's events that can still be quoted, soonest first.
    ``events`` are all of a group's events, from a caller that has read them already; they come back in its order."""
    if isinstance(about, BaseEvent):
        return [about]
    if events is None:
        return [event for event in about.events.filter(
            state__in=BEFORE_REVIEW, kind__billable=True).order_by('datetime_start') if isinstance(event, Event2019)]
    return [event for event in events
            if isinstance(event, Event2019) and event.state in BEFORE_REVIEW and event.kind.billable]


def can_quote(about, events=None):
    """Whether there is anything to quote: something billable, not yet reviewed or called off, and not LNL's own.
    ``events`` are all of a group's events, from a caller that has read them already."""
    if about.lnl_own:
        return False
    if isinstance(about, BaseEvent):
        return isinstance(about, Event2019) and about.kind.billable and about.state in BEFORE_REVIEW
    return not about.reviewed_on and bool(events_of(about, events))


def total_of(about):
    """What the event, or all of a group's events, come to today."""
    events = events_of(about)
    if not isinstance(about, BaseEvent):
        pricing.load(events)  # read only here
    return sum(event.cost_total for event in events)


def problems(about, events=None):
    """What is wrong with the price, as sentences (``pricing.problems``), naming the event when there are several.
    ``events`` are the ones it covers, from a page that has read them with their prices (``pricing.load``)."""
    events = events_of(about) if events is None else events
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


def revised_quote(event, sent=None):
    """An event's latest quote, while it waits for an answer and the client had accepted an earlier one. A change after they
    said yes is normal and undoes nothing, but someone should know they haven't agreed to it. None otherwise, and once the
    event is reviewed, when the bill is what counts. ``sent`` is its ``history``, from a page that has read it already."""
    if event.state not in BEFORE_REVIEW:
        return None
    quotes = [document for document in (history(event) if sent is None else sent)
              if document.kind == Document.Kind.QUOTE]
    accepted = {(document.event_id, document.group_id) for document in quotes if document.accepted_on}
    return next((document for document in quotes if document.counts and not document.accepted_on
                 and (document.event_id, document.group_id) in accepted), None)


def stale_quote(about, sent=None, events=None):
    """The latest quote for an event (or its group's) or a group, when what it comes to now differs from what the quote
    said, so the client hasn't seen the price: ``(quote, total now)``. None when there is no quote, the prices still
    match, or it can't be quoted any more (reviewed, canceled, LNL's own). Estimates aren't checked: they are rough.
    ``sent`` is its ``history``, from a page that has read it already, and ``events`` every event of the group
    ``about``, from a page that shows them all, so they are read and priced once."""
    quotes = [document for document in (history(about) if sent is None else sent)
              if document.kind == Document.Kind.QUOTE and document.counts]
    if not quotes:
        return None
    latest = max(quotes, key=lambda document: document.sent_on)
    # The page's own event rather than the quote's, which is loaded as a plain BaseEvent with no price
    quoted = about if latest.group_id is None or not isinstance(about, BaseEvent) else latest.group
    if isinstance(quoted, BaseEvent):
        if not can_quote(quoted):
            return None
        now = total_of(quoted)
    else:
        from events.groups import total
        if events is None or quoted is not about:
            events = Event2019.objects.filter(group=quoted).select_related('kind')
        if not can_quote(quoted, events):
            return None
        every = [event for event in events if isinstance(event, Event2019)]
        # Reviewing one of the group's events changes no price, so it still counts, unless the quote was made after that
        before = set(StatusChange.objects.filter(to_state=State.REVIEWED, at__lt=latest.sent_on,
                                                 event__in=[event.pk for event in every]).values_list('event', flat=True))
        now = total([event for event in every
                     if not (event.reviewed and event.pk in before)])
    return None if now == latest.total else (latest, now)


def _row(name, quantity, unit, total, about=''):
    return {'name': str(name), 'about': about or '', 'quantity': quantity, 'unit': None if unit is None else '%.2f' % unit,
            'total': '%.2f' % total}


def snapshot(about):
    """What a document says, one entry for each event with its lines in sections, as it was made and never what the event
    comes to today. Kept with each estimate and quote, though nothing shows it yet. Amounts are strings with two
    decimals."""
    return [{'name': event.event_name, 'when': event.datetime_nice, 'where': str(event.location),
             'sections': _sections(event), 'total': '%.2f' % event.cost_total} for event in events_of(about)]


def _sections(event):
    """An event's lines, in the sections its document has. ``covered`` is whether SGA pays for one."""
    sections = []

    def add(title, rows, covered):
        if rows:
            sections.append({'title': title, 'rows': rows, 'covered': covered})

    funded = event.is_sga_funded
    services = rows_of(event.serviceinstance_set, 'service__category')
    extras = rows_of(event.extrainstance_set, 'extra__category')
    for category in sorted({line.priced_category for line in (*services, *extras)},
                           key=lambda category: (category.order, category.name)):
        add(category.name,
            [_row(line.service, 1, line.cost, line.cost, line.service.help_desc)
             for line in services if line.priced_category == category]
            + [_row(line.extra, line.quant, line.cost, line.totalcost)
               for line in extras if line.priced_category == category], funded)
    # Over everything they cover rather than by category, where each rounding could leave the total a cent out
    off = [_row('%s (%g%%)' % (fee, percent), None, None, value) for (fee, percent), value in event.fee_values.items()]
    off += [_row('%s (%g%%)' % (discount, percent), None, None, -value)
            for (discount, percent), value in event.discount_values.items()]
    if event.discount_applied:
        off.append(_row('Lighting and sound together (15%)', None, None, -event.discount_value))
    add('Fees and discounts', off, funded)
    # LNL's own gear rented out: the unit is each item for the whole time, and SGA-funded doesn't pay it
    add('Gear', [_row(line.item, line.quantity, line.each_total, line.totalcost, line.terms)
                 for line in event.gear_lines], funded)
    if event.uses_new_discounts:
        rentals = [_row(rental.name, rental.quantity, rental.cost, rental.totalcost) for rental in event.rentals.all()]
        if rentals and event.rental_fee_total and not funded:
            rentals.append(_row('LNL sub-rental fee (%g%%)' % event.rental_fee_percent, None, None, event.rental_fee_total))
        add('Sub-rentals', rentals, False)
    add('Other charges', [_row(oneoff.key_name, oneoff.key_quantity, oneoff.key_value, oneoff.totalcost)
                          for oneoff in event.oneoffs], False)
    return sections


def keep(about, kind, pdf, total, user=None, sent_to=()):
    """Store a document as it was made (and, for a bill, sent), as the next version of its kind."""
    where = {'event': about} if isinstance(about, BaseEvent) else {'group': about}
    with transaction.atomic():
        # One at a time for each event or group, so two made at once don't get the same version
        rows = BaseEvent.objects.non_polymorphic() if 'event' in where else EventGroup.objects
        rows.select_for_update().get(pk=about.pk)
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
        return keep(about, kind, draw_document(about, kind, by=user), total_of(about), user)


def file_name(document):
    """What a document's PDF is called when it is saved, such as ``fall-concert-quote-2.pdf``."""
    return '%s-%s-%d.pdf' % (slugify(str(document.about)), document.kind, document.version)


def accept(document, who, user=None, note=''):
    """Record that the client said yes to a quote, and tell exec, who confirm the event themselves. ``user`` is whoever
    recorded it."""
    document.accepted_on, document.accepted_by, document.accepted_note = timezone.now(), who, note
    document.accepted_recorded_by = user
    document.save()
    about = document.about
    waiting = any(event.state in UNDECIDED for event in events_of(about))
    tell_exec('Quote accepted: %s' % about, '%s accepted quote %d for %s.%s\n\n%s%s' % (
        who, document.version, about, ' They said: "%s"' % note if note else '',
        'Nothing is confirmed until an officer confirms it: ' if waiting else '', link_to(about)))
