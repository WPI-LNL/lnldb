"""Members saying they want an open position, and what exec sees when choosing between them.

An event that needs crew but has no lead position at all still needs a crew chief (``events.lists.needs_chief``), so it is offered as one
too; the position is made when the first person says they are interested. Who is interested is for exec and AVPs
(``events.see_crew_interest``). Everyone else sees only their own.
"""
import datetime
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from events.crew import assignment_cautions
from events.models import BaseEvent, CrewRole, Position
from events.states import AGREED, OFF, State
from events.visibility import visible_to


@dataclass
class Opening:
    """One open position, or an event's missing crew chief, which has no ``position`` yet."""
    event: object
    role: object
    position: object = None
    mine: object = None
    interested: int = 0


def openings(user):
    """What is open on the confirmed events this person can see, soonest first, as dictionaries of the ``event`` and
    its ``openings``."""
    events = list(visible_to(user, BaseEvent.objects.filter(
        state=State.CONFIRMED, kind__needs_crew=True, datetime_end__gte=timezone.now()))
        .select_related('location').prefetch_related('occurrences', 'positions__role', 'positions__occurrences',
                                                     'positions__interests').order_by('datetime_start'))
    lead, found = CrewRole.default_lead(), []
    for event in events:
        positions = list(event.positions.all())
        rows = []
        if lead is not None and not any(position.role.is_lead for position in positions):
            rows.append(Opening(event, lead))
        for position in positions:
            if position.person_id is None:
                interests = list(position.interests.all())
                rows.append(Opening(event, position.role, position, interested=len(interests), mine=next(
                    (interest for interest in interests if interest.person_id == user.pk), None)))
        if rows:
            found.append({'event': event, 'openings': rows})
    return found


def is_open(position):
    """Whether someone can still ask for a position."""
    return position.person_id is None and position.event_id is not None and position.event.state == State.CONFIRMED \
        and position.event.datetime_end >= timezone.now()


def wants_lead(event):
    """Whether someone can ask to be crew chief of an event that has no lead position yet: what ``openings`` offers."""
    return event.state == State.CONFIRMED and event.kind.needs_crew and event.datetime_end >= timezone.now() \
        and CrewRole.default_lead() is not None and not event.positions.filter(role__is_lead=True).exists()


def missing_lead(event):
    """The open lead position of an event that has none, made now so someone can ask for it."""
    with transaction.atomic():
        BaseEvent.objects.non_polymorphic().select_for_update().get(pk=event.pk)
        return event.positions.filter(role__is_lead=True).order_by('pk').first() \
            or Position.objects.create(event=event, role=CrewRole.default_lead())


def assign(position, person, reason=''):
    """Give an open position to someone. Saving it closes everyone's interest in it."""
    position.person, position.override_reason = person, reason
    position.save()


def candidates(position):
    """Everyone who asked for a position, first come first, each with what helps to choose: ``cautions`` about the role,
    ``times`` they have done it, ``trainings`` that are valid, and ``week``, what else they are on that week."""
    start = timezone.localtime(position.event.datetime_start)
    monday = (start - datetime.timedelta(days=start.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    week = (monday, monday + datetime.timedelta(days=7))
    found = []
    for interest in position.interests.select_related('person'):
        person = interest.person
        others = person.positions.filter(event__datetime_start__range=week, event__isnull=False).exclude(
            event=position.event_id).exclude(event__state__in=OFF)
        found.append({
            'interest': interest, 'person': person, 'cautions': assignment_cautions(position.role, person),
            'times': person.positions.filter(role=position.role, event__state__in=AGREED,
                                             event__datetime_end__lt=timezone.now()).count(),
            'trainings': sorted({str(record.training.training_type) for record in person.trainings.select_related(
                'training__training_type') if record.is_valid()}),
            'week': list(others.select_related('event', 'role').order_by('event__datetime_start')),
            'coming': person.crew_signups.filter(event__datetime_start__range=week).exclude(
                event__positions__person=person).select_related('event')})
    return found
