"""Members saying they want a wanted crew row, and what exec sees when choosing between them.

A wanted row is a crew chief or assigned crew row with nobody in it yet, which someone posted
(``docs/plans/crew-posting.md``). An event missing a crew chief (``missing_chiefs``) isn't offered until someone posts
it. Who is interested is for exec and AVPs (``events.see_crew_interest``), and for whoever may assign an event's crew,
its crew chiefs, on that event only (``sees_interest``). Everyone else sees only their own.

An event in a published or open crew chief call (``events/calls.py``) is asked about its crew chiefs there, not here
(``docs/plans/cc-interest.md``, C32): its posted chief rows link to the call instead, until the call closes. A
department the call's card has nothing to tick for is still posted and asked for here.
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
    """One wanted crew row, or, with ``call`` and no ``position``, the call an event's crew chiefs are asked in. The rows
    it stands for that people asked for before the call are in ``asked``."""
    event: object
    job: str
    position: object = None
    mine: object = None
    interested: int = 0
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


def to_post(missing, asks):
    """Of the departments an event is missing a crew chief for (``missing_chiefs``), those no call asks for, so someone
    has to post them. ``asks`` is the event's from ``calls_for``."""
    return [department for department in missing if not call_asking(asks, [department.pk] if department else [])]


#: Who asked for each wanted row, less anyone deactivated.
ASKING = Prefetch('positions__interests', PositionInterest.objects.filter(still_here('person__')))


def sees_interest(user, event):
    """Whether this person sees who is interested in an event's wanted rows, and may open the page to choose between
    them: exec and AVPs on every event, and whoever may assign this event's crew (its crew chiefs) on this one."""
    return user.has_perm('events.see_crew_interest') or user.has_perm('events.assign_positions', event)


def openings(user, projection=None):
    """What is wanted on the confirmed events this person can see, soonest first, as dictionaries of the ``event``, its
    ``openings`` and whether they ``sees`` who is interested (``sees_interest``): only rows someone posted, a crew row with nobody in it (``docs/plans/crew-posting.md``, P1). An
    event missing a chief is listed only once someone posts it. A posted chief row that an open call asks for links
    to the call instead. ``projection`` is the partition switch's choice (``models.projection_filter``)."""
    from events.models import projection_filter
    now = timezone.now()
    events = list(projection_filter(visible_to(user, BaseEvent.objects.filter(
        Q(datetime_end__gte=now) | Q(occurrences__end__gte=now), state=State.CONFIRMED, kind__needs_crew=True,
        positions__event__isnull=False, positions__person__isnull=True)), projection).distinct()
        .select_related('location', 'kind').prefetch_related(ASKING, 'positions__areas__category',
                                                      'serviceinstance_set__service__category')
        .order_by('datetime_start'))
    found, called = [], calls_for(events)
    for event in events:
        links, rows = {}, []
        for position in event.positions.all():
            if position.person_id is not None:
                continue
            interests = list(position.interests.all())
            opening = Opening(event, describe(position), position, interested=len(interests), mine=next(
                (interest for interest in interests if interest.person_id == user.pk), None))
            call = position.is_chief and call_asking(
                called[event.pk], [area.category_id for area in position.areas.all()])
            if call:
                link = links.setdefault(call.pk, Opening(event, 'Crew chief', call=call))
                link.asked += [opening] if interests else []
            else:
                rows.append(opening)
        rows = [*links.values(), *rows]
        if rows:
            found.append({'event': event, 'openings': rows, 'sees': sees_interest(user, event)})
    return found


def stagehands_wanted(user, projection=None):
    """The events posted for stagehands (``docs/plans/crew-posting.md``, P7) that this person can see, soonest first:
    confirmed, not over, and short of the number asked for, if there is one. Each says how many have signed up
    (``signed``) and whether this person has (``mine``). ``projection`` is the partition switch's choice."""
    from events.models import projection_filter
    now = timezone.now()
    events = projection_filter(visible_to(user, BaseEvent.objects.filter(
        Q(datetime_end__gte=now) | Q(occurrences__end__gte=now), state=State.CONFIRMED, wants_stagehands=True,
        kind__checkin_allowed=True)),
        projection).distinct().annotate(
        signed=Count('signups', filter=still_here('signups__person__'), distinct=True),
        mine=Count('signups', filter=Q(signups__person=user), distinct=True)) \
        .select_related('location', 'kind').order_by('datetime_start')
    return [event for event in events if event.stagehands_wanted is None or event.signed < event.stagehands_wanted]


def is_open(position):
    """Whether someone can still ask for a wanted row."""
    return position.person_id is None and position.event_id is not None and position.event.state == State.CONFIRMED \
        and last_end(position.event) >= timezone.now()


@dataclass
class Posting:
    """Whether an event's crew chief gaps are posted on Crew wanted (``docs/plans/crew-posting.md``, P3 and P4):
    ``to_post``, the departments still to post (None for a chief of no department said); how many chief rows are
    ``posted`` and how many ``asked`` for them; the ``call`` that asks for any of them instead; and whether this person
    ``may_post``."""
    to_post: list
    posted: int = 0
    asked: int = 0
    call: object = None
    may_post: bool = False


#: What ``mark_postings`` reads of each event.
POSTING = (*crew.CHIEFS_AND_SERVICES, ASKING, 'occurrences', 'kind')


def mark_postings(user, events):
    """Give each event its ``posting``, for the lists exec posts chief gaps from: Home's and the Needs a chief list.
    Asks the same few questions however many events there are."""
    events = list(events)
    prefetch_related_objects(events, *POSTING)
    projection, called = list(Category.objects.filter(is_projection=True)), calls_for(events)
    now = timezone.now()
    for event in events:
        wanted = [position for position in event.positions.all() if position.is_chief and position.person_id is None]
        asks, missing = called[event.pk], missing_chiefs(event, projection)
        gaps = [area.category_id for position in wanted for area in position.areas.all()] + [
            department.pk for department in missing if department]
        call = call_asking(asks, gaps) if wanted or missing else None
        event.posting = Posting(
            to_post=to_post(missing, asks) if _postable(event, now) else [], posted=len(wanted),
            asked=sum(len(position.interests.all()) for position in wanted), call=call,
            may_post=user.has_perm('events.assign_positions', event))
    return events


def may_post(event, department=None):
    """Whether a crew chief an event is missing can be posted, for ``department``: it is confirmed, not over, of a kind
    that needs crew, no call asks for the department, and it has no chief row yet."""
    return _postable(event, timezone.now()) and department in to_post(missing_chiefs(event), calls_for([event])[event.pk])


def _postable(event, now):
    """Whether an event can post what it wants on Crew wanted at all: confirmed, of a kind that needs crew, not over."""
    return event.state == State.CONFIRMED and event.kind.needs_crew and last_end(event) >= now


def missing_chief(event, department=None):
    """Post a crew chief an event is missing: its wanted row, made now. One made a moment ago by someone else is used
    instead."""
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
    prefetch_related_objects(people, 'trainings__training__training_type', 'groups')
    chiefs = crew.who_may_be_chief(person.pk for person in people) if position.is_chief else set()
    done = Position.objects.filter(person__in=people, event__state__in=AGREED, event__datetime_end__lt=timezone.now())
    done = done.filter(role__iexact=position.role) if position.role else done.filter(tier=position.tier)
    if department is not None:
        done = done.filter(areas__category=department)
    times = dict(done.order_by().values_list('person').annotate(Count('pk')))
    week_of, coming = weeks_of(people, {None: (position.event.datetime_start, {position.event_id})}, user)[None]
    found = []
    for interest in interests:
        warned = position.is_chief and interest.person_id not in chiefs
        refused = crew.refused_chief(interest.person) if warned else ''
        found.append({
            'interest': interest, 'person': interest.person,
            'warning': (refused or NOT_A_CHIEF % interest.person) if warned else '', 'refused': refused,
            'times': times.get(interest.person_id, 0),
            'trainings': valid_trainings(interest.person),
            'week': week_of[interest.person_id], 'coming': coming[interest.person_id]})
    return found
