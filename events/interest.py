"""Members saying they want a wanted crew row, and what exec sees when choosing between them.

A wanted row is a crew chief or named crew row with nobody in it yet. An event that is missing a crew chief, because it
has none or a department it books has none (``events.crew.uncovered``), is offered as one too, for that department;
the row is made when the first person says they are interested. Who is interested is for exec and AVPs
(``events.see_crew_interest``). Everyone else sees only their own.
"""
import datetime
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from events import crew
from events.crew import assignment_cautions
from events.models import BaseEvent, Category, Position
from events.states import AGREED, OFF, State
from events.visibility import visible_to


@dataclass
class Opening:
    """One wanted crew row, or a crew chief an event is missing, which has no ``position`` yet. ``department`` is the
    missing chief's department, when there is one to say."""
    event: object
    job: str
    position: object = None
    mine: object = None
    interested: int = 0
    department: object = None


def describe(position):
    """A wanted row in a few words: "Crew chief, Sound" or "A2 (Sound)"."""
    departments = ', '.join(str(area.category) for area in position.areas.all())
    if position.is_chief:
        return ', '.join(part for part in ('Crew chief', departments) if part)
    roles = ', '.join(role.name for role in position.roles.all())
    if roles:
        return '%s (%s)' % (roles, departments) if departments else roles
    return 'Named crew%s' % (', %s' % departments if departments else '')


def missing_chiefs(event):
    """The departments an event needs a crew chief for and has no row for, chief or wanted: each booked one no chief
    covers, or, with no chief and nothing booked, its first category (projection, for a movie). ``[None]`` when it needs
    a chief and there is no department to say."""
    rows = event.positions.filter(tier=Position.CHIEF)
    if rows.filter(person__isnull=True).exists():
        return []  # a chief is already wanted; ask for that
    if not rows.exists():
        first = crew.booked(event).first() or crew.categories_on(event).first()
        return [first]
    return list(crew.uncovered(event))


def openings(user):
    """What is wanted on the confirmed events this person can see, soonest first, as dictionaries of the ``event`` and
    its ``openings``."""
    events = list(visible_to(user, BaseEvent.objects.filter(
        state=State.CONFIRMED, kind__needs_crew=True, datetime_end__gte=timezone.now()))
        .select_related('location').prefetch_related('occurrences', 'positions__areas__category', 'positions__roles',
                                                     'positions__occurrences', 'positions__interests')
        .order_by('datetime_start'))
    found = []
    for event in events:
        rows = [Opening(event, 'Crew chief%s' % (', %s' % department if department else ''), department=department)
                for department in missing_chiefs(event)]
        for position in event.positions.all():
            if position.person_id is None:
                interests = list(position.interests.all())
                rows.append(Opening(event, describe(position), position, interested=len(interests), mine=next(
                    (interest for interest in interests if interest.person_id == user.pk), None)))
        if rows:
            found.append({'event': event, 'openings': rows})
    return found


def is_open(position):
    """Whether someone can still ask for a wanted row."""
    return position.person_id is None and position.event_id is not None and position.event.state == State.CONFIRMED \
        and position.event.datetime_end >= timezone.now()


def wants_chief(event, department=None):
    """Whether someone can ask to be crew chief of an event that is missing one, for ``department``: what ``openings``
    offers."""
    return event.state == State.CONFIRMED and event.kind.needs_crew and event.datetime_end >= timezone.now() \
        and department in missing_chiefs(event)


def missing_chief(event, department=None):
    """The wanted crew chief row of an event that is missing one, made now so someone can ask for it. One made a moment
    ago by someone else is used instead."""
    with transaction.atomic():
        BaseEvent.objects.non_polymorphic().select_for_update().get(pk=event.pk)
        wanted = event.positions.filter(tier=Position.CHIEF, person__isnull=True)
        if department is not None:
            wanted = wanted.filter(areas__category=department)
        position = wanted.order_by('pk').first()
        if position is None:
            position = Position.objects.create(event=event, tier=Position.CHIEF)
            if department is not None:
                crew.set_areas(position, [department])
        return position


def department_from(value):
    """The department a form names by its key, or None."""
    return Category.objects.filter(pk=value).first() if str(value or '').isdigit() else None


def assign(position, person, reason=''):
    """Give a wanted row to someone. Saving it closes everyone's interest in it. Someone already on the event's crew keeps
    their own row, which takes the wanted one's tier, roles and departments."""
    theirs = position.event.positions.filter(person=person).exclude(pk=position.pk).first() if position.event_id else None
    if theirs is None:
        position.person, position.override_reason = person, reason
        position.save()
        return position
    with transaction.atomic():
        if position.is_chief:
            theirs.tier = Position.CHIEF
        if reason:
            theirs.override_reason = reason
        theirs.save()
        theirs.roles.add(*position.roles.all())
        for area in position.areas.all():
            mine, _ = theirs.areas.get_or_create(category=area.category)
            if area.is_lead and not mine.is_lead:
                mine.is_lead = True
                mine.save()
        position.delete()
    return theirs


def candidates(position):
    """Everyone who asked for a wanted row, first come first, each with what helps to choose: ``cautions`` about it,
    ``times`` they have done the same job, ``trainings`` that are valid, and ``week``, what else they are on that week."""
    start = timezone.localtime(position.event.datetime_start)
    monday = (start - datetime.timedelta(days=start.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    week = (monday, monday + datetime.timedelta(days=7))
    roles = list(position.roles.all())
    found = []
    for interest in position.interests.select_related('person'):
        person = interest.person
        others = person.positions.filter(event__datetime_start__range=week, event__isnull=False).exclude(
            event=position.event_id).exclude(event__state__in=OFF)
        done = person.positions.filter(event__state__in=AGREED, event__datetime_end__lt=timezone.now())
        done = done.filter(roles__in=roles).distinct() if roles else done.filter(tier=position.tier)
        found.append({
            'interest': interest, 'person': person, 'cautions': assignment_cautions(position.tier, roles, person),
            'times': done.count(),
            'trainings': sorted({str(record.training.training_type) for record in person.trainings.select_related(
                'training__training_type') if record.is_valid()}),
            'week': list(others.select_related('event').prefetch_related('roles').order_by('event__datetime_start')),
            'coming': person.crew_signups.filter(event__datetime_start__range=week).exclude(
                event__positions__person=person).select_related('event')})
    return found
