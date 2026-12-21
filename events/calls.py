"""Calls for crew chief interest (``docs/plans/cc-interest.md``): exec picks events and groups, writes a card for each,
and moves the call from draft to published, open and closed. Members answer while it is open. The site sends nothing
about a call.

Making and changing calls takes ``events.make_crew_calls`` (the Officer group). Seeing the answers takes
``events.see_crew_interest``, as Open positions does.
"""
from django.db import transaction
from django.db.models import Max, Min
from django.utils import timezone

from events import crew
from events.models import HAS_PROJECTION, BaseEvent, CallChoice, CallOption, CallQuestion, CrewCall, EventGroup, Service
from events.states import NOT_OFF, State
from events.visibility import LISTED

#: The moves each status offers, as (status, button).
MOVES = {
    CrewCall.DRAFT: [(CrewCall.PUBLISHED, 'Publish')],
    CrewCall.PUBLISHED: [(CrewCall.OPEN, 'Open for answers'), (CrewCall.DRAFT, 'Back to draft')],
    CrewCall.OPEN: [(CrewCall.CLOSED, 'Close')],
    CrewCall.CLOSED: [(CrewCall.OPEN, 'Reopen')],
}


class Refused(Exception):
    """A move that can't be made, with why."""


def start(user, call):
    """Save a new call with a copy of each standard question that is in use."""
    with transaction.atomic():
        call.made_by = user
        call.save()
        for question in CallQuestion.objects.filter(call__isnull=True, option__isnull=True, active=True):
            CallQuestion.objects.create(call=call, text=question.text, kind=question.kind, choices=question.choices,
                                        required=question.required, order=question.order)
    return call


def move(call, to):
    """Change a call's status, by one of its ``MOVES``. Opening one whose closing time has passed is refused, except a
    reopen, which clears the closing time so exec can set a new one."""
    if to not in [status for status, _ in MOVES[call.state]]:
        raise Refused("A call that is %s can't be moved there." % call.get_state_display().lower())
    if to == CrewCall.OPEN and call.closes and call.closes <= timezone.now():
        if call.status != CrewCall.OPEN:
            raise Refused("Its closing time has passed. Set a later one first.")
        call.closes = None  # reopening one that closed by its time
    call.status = to
    call.save()


def _to_come():
    """Event Production's events still to come that need crew and aren't called off. Films are Projection's, which
    schedules its own projectionists."""
    return BaseEvent.objects.filter(NOT_OFF, kind__needs_crew=True, datetime_end__gte=timezone.now()).exclude(
        HAS_PROJECTION)


def upcoming_events():
    """Events that can go in a call: ``_to_come``, and not in a group (the group goes in instead)."""
    return _to_come().filter(group__isnull=True).order_by('datetime_start')


def upcoming_groups():
    """Groups with an event that can go in a call, soonest first, each with its ``starts`` and ``ends``."""
    return EventGroup.objects.filter(events__in=_to_come()).annotate(
        starts=Min('events__datetime_start'), ends=Max('events__datetime_end')).order_by('starts')


def events_of(option):
    """The events an option is about: its event, or its group's events that aren't called off, soonest first."""
    if option.event_id:
        return [option.event]
    return list(option.group.events.filter(NOT_OFF).order_by('datetime_start'))


def add(call, event=None, group=None):
    """Put an event or a group in a call, last, with a choice for each department it books and every service it books
    on its card. Exec trims and splits them after."""
    with transaction.atomic():
        last = call.options.aggregate(last=Max('order'))['last'] or 0
        option = CallOption.objects.create(call=call, event=event, group=group, order=last + 10)
        events = events_of(option)
        departments = {department.pk: department for each in events for department in crew.booked(each)}
        for order, department in enumerate(sorted(departments.values(), key=lambda d: (d.order, d.name)), start=1):
            CallChoice.objects.create(option=option, department=department, order=order * 10)
        option.services.set(Service.objects.filter(serviceinstance__event__in=[each.pk for each in events]).distinct())
    return option


def members_see(option):
    """Whether members can see the option's event, or any of its group's: until they can, it is left off their view of
    the call."""
    return any(each.visibility in LISTED for each in events_of(option))


def warnings(option):
    """What exec should know about an option, as short sentences."""
    found = []
    events = events_of(option)
    if not events:
        found.append("Its events have all been called off.")
    elif not members_see(option):
        found.append("Members can't see %s yet, so it is left off their view of the call." % (
            'this event' if option.event_id else "this group's events"))
    if any(each.state != State.CONFIRMED for each in events):
        found.append("Not confirmed yet.")
    if not option.choices.exists():
        found.append("Nothing to tick: it books no services yet. Add a department.")
    return found


def card(option):
    """What an option's card shows: ``option``, ``item`` (its event or group), ``events``, ``starts`` and ``ends``,
    ``place``, ``clients``, ``confirmed``, ``choices``, ``services`` and ``warnings``."""
    events = events_of(option)
    item = option.event or option.group
    clients = sorted({str(client) for event in events for client in event.org.all()})
    return {
        'option': option, 'item': item, 'events': events,
        'starts': min((event.datetime_start for event in events), default=None),
        'ends': max((event.datetime_end for event in events), default=None),
        'place': (option.event.location if option.event_id else option.group.location) or None,
        'clients': clients, 'confirmed': bool(events) and all(event.state == State.CONFIRMED for event in events),
        'choices': list(option.choices.select_related('department')),
        'services': list(option.services.order_by('category__order', 'longname')), 'warnings': warnings(option)}
