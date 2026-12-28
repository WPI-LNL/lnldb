"""Members saying they want a wanted crew row, and what exec sees when choosing between them.

A wanted row is a crew chief or assigned crew row with nobody in it yet. An event that is missing a crew chief, because it
has none or a department it books has none (``events.crew.uncovered``), is offered as one too, for that department;
the row is made when the first person says they are interested. Who is interested is for exec and AVPs
(``events.see_crew_interest``). Everyone else sees only their own.

An event in a published or open crew chief call (``events/calls.py``) is asked about its crew chiefs there, not here
(``docs/plans/cc-interest.md``, C32): it offers a link to the call in their place, until the call closes. A department
the call's card has nothing to tick for is still asked for here.
"""
import datetime
from collections import defaultdict
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Count, F, Prefetch, Q, prefetch_related_objects
from django.utils import timezone

from events import crew
from events.checkin import last_end
from events.crew import NOT_A_CHIEF
from events.models import BaseEvent, CallChoice, Category, CrewCall, CrewSignup, Position, PositionInterest
from events.states import AGREED, OFF, State
from events.visibility import visible_to
from helpers.challenges import still_here
from helpers.util import row_id


@dataclass
class Opening:
    """One wanted crew row, or a crew chief an event is missing, which has no ``position`` yet. ``department`` is the
    missing chief's department, when there is one to say. One that a call asks for has the ``call`` in place of its rows,
    and those people asked for before it in ``asked``."""
    event: object
    job: str
    position: object = None
    mine: object = None
    interested: int = 0
    department: object = None
    call: object = None
    asked: list = field(default_factory=list)


def describe(position):
    """A wanted row in a few words: "Crew chief, Sound" or "A2 (Sound)"."""
    departments = ', '.join(str(area.category) for area in position.areas.all())
    if position.is_chief:
        return ', '.join(part for part in ('Crew chief', departments) if part)
    if position.role:
        return '%s (%s)' % (position.role, departments) if departments else position.role
    return 'Assigned crew%s' % (', %s' % departments if departments else '')


#: The statuses of a call that asks about its events' crew chiefs in place of Crew wanted.
CALLING = (CrewCall.PUBLISHED, CrewCall.OPEN)


def calls_for(events):
    """The published or open calls that ask for these events' crew chiefs, by event key: for each department members can
    tick, by its key, the call its event or its group is in. An event in several has the one that closes first, and its
    own before its group's."""
    events = list(events)
    groups = {event.group_id for event in events if event.group_id}
    choices = CallChoice.objects.filter(Q(option__event__in=events) | Q(option__group__in=groups),
                                        option__call__status__in=CALLING)
    by_event, by_group = defaultdict(dict), defaultdict(dict)
    for choice in choices.select_related('option__call').order_by(
            F('option__call__closes').asc(nulls_last=True), 'option__call_id'):
        option = choice.option
        if option.call.state in CALLING:
            asks = by_event[option.event_id] if option.event_id else by_group[option.group_id]
            asks.setdefault(choice.department_id, option.call)
    return {event.pk: {**by_event.get(event.pk, {}), **{
        department: call for department, call in by_group.get(event.group_id, {}).items()
        if department not in by_event.get(event.pk, {})}} for event in events}


def call_asking(asks, departments):
    """The call that asks for a crew chief of one of these departments (keys), or of any when there is none to say, or
    None. ``asks`` is an event's from ``calls_for``."""
    return next((asks[each] for each in departments or asks if each in asks), None)


def missing_chiefs(event, projection=None):
    """The departments an event needs a crew chief for and has no row for, chief or wanted: each booked one no chief
    covers, or, with no chief and nothing booked, its first category (projection, for a film). ``[None]`` when it needs
    a chief and there is no department to say, and nothing while a chief is wanted with no department said. A list
    prefetches ``crew.CHIEFS_AND_SERVICES`` and hands over the ``projection`` categories, so each event doesn't ask for
    them."""
    chiefs = [position for position in event.positions.all()
              if position.is_chief and (position.person_id is None or position.person.is_active)]
    wanted = [{area.category_id for area in chief.areas.all()} for chief in chiefs if chief.person_id is None]
    if not all(wanted):
        return []  # a chief is wanted for whatever there is; ask for that
    if chiefs or crew.booked(event):
        return [category for category in crew.uncovered(event) if category.pk not in set().union(*wanted)]
    if projection is None:
        projection = Category.objects.filter(is_projection=True)
    # As crew.categories_on, once it is known that nothing is booked
    found = {*event.categories, *(projection if event.is_film else ()), *(
        area.category for position in event.positions.all() for area in position.areas.all())}
    return [min(found, key=lambda category: (category.order, category.name), default=None)]


def openings(user, rows_only=False):
    """What is wanted on the confirmed events this person can see, soonest first, as dictionaries of the ``event`` and
    its ``openings``. ``rows_only`` leaves out the crew chiefs an event is missing and has no row for, and with them
    what only those and the Crew wanted page read (what is booked, and the parts of the event), for a list of the
    wanted rows alone."""
    now = timezone.now()
    read = ('positions__areas__category',) if rows_only else (
        'occurrences', 'positions__occurrences', *crew.CHIEFS_AND_SERVICES)
    asking = Prefetch('positions__interests', PositionInterest.objects.filter(still_here('person__')))
    events = list(visible_to(user, BaseEvent.objects.filter(
        Q(datetime_end__gte=now) | Q(occurrences__end__gte=now), state=State.CONFIRMED, kind__needs_crew=True)).distinct()
        .select_related('location', 'kind').prefetch_related(asking, *read)
        .order_by('datetime_start'))
    found, projection, called = [], Category.objects.filter(is_projection=True), calls_for(events)
    for event in events:
        asks, links, rows = called[event.pk], {}, []

        def link(call):
            return links.setdefault(call.pk, Opening(event, 'Crew chief', call=call))
        for department in () if rows_only else missing_chiefs(event, projection):
            call = call_asking(asks, [department.pk] if department else [])
            if call:
                link(call)
            else:
                rows.append(Opening(event, 'Crew chief%s' % (', %s' % department if department else ''),
                                    department=department))
        for position in event.positions.all():
            if position.person_id is not None:
                continue
            interests = list(position.interests.all())
            opening = Opening(event, describe(position), position, interested=len(interests), mine=next(
                (interest for interest in interests if interest.person_id == user.pk), None))
            call = position.is_chief and call_asking(asks, [area.category_id for area in position.areas.all()])
            if call:
                link(call).asked += [opening] if interests else []
            else:
                rows.append(opening)
        if not rows_only:
            rows = [*links.values(), *rows]
        if rows:
            found.append({'event': event, 'openings': rows})
    return found


def is_open(position):
    """Whether someone can still ask for a wanted row."""
    return position.person_id is None and position.event_id is not None and position.event.state == State.CONFIRMED \
        and last_end(position.event) >= timezone.now()


def wants_chief(event, department=None):
    """Whether someone can ask to be crew chief of an event that is missing one, for ``department``: what ``openings``
    offers."""
    return event.state == State.CONFIRMED and event.kind.needs_crew and last_end(event) >= timezone.now() \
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
                crew.set_area(position, department)
        return position


def department_from(value):
    """The department a form names by its key, or None."""
    return Category.objects.filter(pk=row_id(value)).first()


def assign(position, person):
    """Give a wanted row to someone. Saving it closes everyone's interest in it. Someone already in the same department
    of the event's crew keeps their own row there, which becomes a chief's if the wanted one is, and takes its role if
    theirs has none and its lead tick. Someone on the crew in another department gets the wanted row as a second row."""
    theirs = None
    if position.event_id:
        same = position.event.positions.filter(person=person).exclude(pk=position.pk)
        department = position.department
        # A row saved before every row had a department merges into any of theirs, as it did then.
        theirs = (same.filter(areas__category=department) if department else same).first()
    if theirs is None:
        position.person = person
        position.save()
        return position
    with transaction.atomic():
        if position.is_chief:
            theirs.tier = Position.CHIEF
        if not theirs.role:
            theirs.role = position.role
        theirs.save()
        if position.is_lead and not theirs.is_lead:
            theirs.areas.update(is_lead=True)
        position.delete()
    return theirs


def _monday(when):
    """The start of the week, in local time, that ``when`` is in."""
    start = timezone.localtime(when)
    return (start - datetime.timedelta(days=start.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def weeks_of(people, spans, user):
    """What else these people are on the crew of, and signed up to come to, in the week of each span, of the events
    ``user`` can see. ``spans`` maps a key to when the job starts and the events to leave out (the job's own). Gives each
    key ``(week, coming)``, both lists by person key. Two queries however many people and spans."""
    weeks = {key: (_monday(start), set(leave)) for key, (start, leave) in spans.items()}
    if not weeks or not people:
        return {key: (defaultdict(list), defaultdict(list)) for key in spans}
    # Up to the next Monday and not into it: an event whose times aren't known starts at midnight
    near = {'event__datetime_start__gte': min(monday for monday, _ in weeks.values()),
            'event__datetime_start__lt': max(monday for monday, _ in weeks.values()) + datetime.timedelta(days=7)}
    others = list(visible_to(user, Position.objects.filter(person__in=people, event__isnull=False, **near).exclude(
        event__state__in=OFF), 'event__').select_related('event').order_by('event__datetime_start', 'pk'))
    signups = list(visible_to(user, CrewSignup.objects.filter(person__in=people, **near).exclude(
        event__state__in=OFF), 'event__').select_related('event'))
    # A sign-up to an event they are on the crew of says nothing more
    on_crew = {(other.person_id, other.event_id) for other in others}
    found = {}
    for key, (monday, leave) in weeks.items():
        end, week, coming = monday + datetime.timedelta(days=7), defaultdict(list), defaultdict(list)
        for other in others:
            if monday <= other.event.datetime_start < end and other.event_id not in leave:
                week[other.person_id].append(other)
        for signup in signups:
            if monday <= signup.event.datetime_start < end and signup.event_id not in leave \
                    and (signup.person_id, signup.event_id) not in on_crew:
                coming[signup.person_id].append(signup)
        found[key] = (week, coming)
    return found


def times_chief(people, departments):
    """How many events now over each person was crew chief of, in each of these departments, by (person key,
    department key)."""
    done = Position.objects.filter(person__in=people, tier=Position.CHIEF, event__state__in=AGREED,
                                   event__datetime_end__lt=timezone.now(), areas__category__in=departments)
    return {(person, department): n for person, department, n in
            done.order_by().values_list('person', 'areas__category').annotate(Count('pk', distinct=True))}


def valid_trainings(person):
    """The names of a person's trainings that are valid, A to Z. Prefetch ``trainings__training__training_type``."""
    return sorted({str(record.training.training_type) for record in person.trainings.all() if record.is_valid()})


def candidates(position, user):
    """Everyone who asked for a wanted row, first come first, each with what helps to choose: ``warning``, for a
    chief's row and someone who isn't usually a chief, or "", ``times`` they have done the same job, ``trainings`` that
    are valid, ``week``, what else they are on the crew of that week, and ``coming``, what else they signed up for then.
    Those last two are only of the events ``user``, who is choosing, can see. Each of these is asked once for
    everyone who asked, so the page costs the same however many did."""
    department = position.department
    interests = list(position.interests.filter(still_here('person__')).select_related('person'))
    people = [interest.person for interest in interests]
    prefetch_related_objects(people, 'trainings__training__training_type')
    chiefs = crew.who_may_be_chief(person.pk for person in people) if position.is_chief else set()
    done = Position.objects.filter(person__in=people, event__state__in=AGREED, event__datetime_end__lt=timezone.now())
    done = done.filter(role__iexact=position.role) if position.role else done.filter(tier=position.tier)
    if department is not None:
        done = done.filter(areas__category=department)
    times = dict(done.order_by().values_list('person').annotate(Count('pk')))
    week_of, coming = weeks_of(people, {None: (position.event.datetime_start, {position.event_id})}, user)[None]
    return [{
        'interest': interest, 'person': interest.person,
        'warning': NOT_A_CHIEF % interest.person if position.is_chief and interest.person_id not in chiefs else '',
        'times': times.get(interest.person_id, 0),
        'trainings': valid_trainings(interest.person),
        'week': week_of[interest.person_id], 'coming': coming[interest.person_id]} for interest in interests]
