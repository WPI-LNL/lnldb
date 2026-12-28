"""Calls for crew chief interest (``docs/plans/cc-interest.md``): exec picks events and groups, writes a card for each,
and moves the call from draft to published, open and closed. Members answer while it is open. The site sends nothing
about a call.

Making and changing calls takes ``events.make_crew_calls`` (the Officer group). Members (``events.view_events``) read
a call once it is published, and those who may be a crew chief (``crew.may_be_chief``) answer it while it is open. A
card whose event members can't see is left off their view, and a group's card says nothing of its events they can't
see. Exec, who makes calls, sees every event in one. Seeing the answers takes ``events.see_crew_interest``, as
Crew wanted does.
"""
from itertools import groupby

from django.db import transaction
from django.db.models import Count, Max, Min, Q, prefetch_related_objects
from django.utils import formats, timezone

from events import crew, interest
from events.crew import NOT_A_CHIEF
from events.models import (HAS_PROJECTION, BaseEvent, CallAnswer, CallChoice, CallOption, CallQuestion, CrewCall,
                           EventGroup, Position, Service)
from events.states import AGREED, NOT_OFF, OFF, State
from events.visibility import LISTED, visible_to
from helpers.challenges import still_here

MAKES = 'events.make_crew_calls'
#: The answers of a call that count: not a deactivated person's, though they are kept.
HERE = still_here('answers__person__')
#: The statuses in which members can read a call.
READABLE = (CrewCall.PUBLISHED, CrewCall.OPEN)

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
    """Save a new call with a copy of each standard question in use that is asked once."""
    with transaction.atomic():
        call.made_by = user
        call.save()
        _copy_standard(per_event=False, call=call)
    return call


def _copy_standard(per_event, **place):
    """Copy the standard questions in use, asked once or about each event, into a call or onto a card."""
    for question in CallQuestion.objects.filter(call__isnull=True, option__isnull=True, active=True,
                                                per_event=per_event):
        CallQuestion.objects.create(text=question.text, kind=question.kind, choices=question.choices,
                                    required=question.required, order=question.order, **place)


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


def to_come():
    """Event Production's events still to come that need crew and aren't called off. Films are Projection's, which
    schedules its own projectionists."""
    return BaseEvent.objects.filter(NOT_OFF, kind__needs_crew=True, datetime_end__gte=timezone.now()).exclude(
        HAS_PROJECTION)


def upcoming_events():
    """Events that can go in a call: ``to_come``, and not in a group (the group goes in instead)."""
    return to_come().filter(group__isnull=True).order_by('datetime_start')


def upcoming_groups():
    """Groups with an event that can go in a call, soonest first, each with its ``starts`` and ``ends``, and how many of
    those events there are (``count``) and are confirmed (``confirmed``)."""
    return EventGroup.objects.filter(events__in=to_come()).annotate(
        starts=Min('events__datetime_start'), ends=Max('events__datetime_end'),
        count=Count('events', distinct=True),
        confirmed=Count('events', filter=Q(events__state=State.CONFIRMED), distinct=True)).order_by('starts')


def load_events(rows, *more):
    """Read the events of a call's cards or a deck's slides all at once, for ``item_of`` and ``events_in``, with
    what each card or slide shows of them; ``more`` names what else to read with each. Without it they are asked for
    one by one."""
    singles = {row.event_id for row in rows if row.event_id}
    groups = {row.group_id: [] for row in rows if row.group_id}
    found = BaseEvent.objects.filter(Q(pk__in=singles) | Q(group__in=list(groups)) & NOT_OFF).select_related(
        'location').prefetch_related('org', 'occurrences__location', *more).order_by('datetime_start')
    by_pk = {event.pk: event for event in found}
    for event in by_pk.values():
        if event.group_id in groups and event.state not in OFF and not event.costs_billed:  # NOT_OFF
            groups[event.group_id].append(event)
    for row in rows:
        if row.event_id:
            row.loaded_event = by_pk[row.event_id]
        elif row.group_id:
            row.group.loaded_events = groups[row.group_id]


def load(options, *more):
    """A call's cards as a list, with everything ``card`` shows read at once. ``more`` as in ``load_events``."""
    options = list(options.select_related('event__location', 'group__location').prefetch_related(
        'choices__department', 'services__category', *['group__%s' % name for name in more]))
    load_events(options, *more)
    return options


def item_of(row):
    """The event or group a card or a deck's slide is about, or None once a slide's was deleted."""
    if hasattr(row, 'loaded_event'):
        return row.loaded_event
    if row.event_id:
        return row.event.get_real_instance()  # the link gives the base event; the 2019 event knows its services
    return row.group


def events_in(item):
    """The events ``item_of`` stands for: the event, or the group's that aren't called off, soonest first."""
    if not isinstance(item, EventGroup):
        return [item] if item is not None else []
    if hasattr(item, 'loaded_events'):
        return item.loaded_events
    return list(item.events.filter(NOT_OFF).order_by('datetime_start'))


def events_of(option):
    """The events an option is about, as ``events_in`` gives them."""
    return events_in(item_of(option))


def is_off(option):
    """Whether everything an option is about was called off, as its card's ``off`` says."""
    return all(event.state in OFF for event in events_of(option))


def listed(events):
    """Of some events, those members can see."""
    return [each for each in events if each.visibility in LISTED]


def summary(events):
    """What a card and a slide both say of their events: ``starts`` and ``ends``, ``clients`` by name, and whether all
    are ``confirmed`` or all are ``off`` (called off)."""
    return {
        'starts': min((event.datetime_start for event in events), default=None),
        'ends': max((event.datetime_end for event in events), default=None),
        'clients': sorted({str(client) for event in events for client in event.org.all()}),
        'confirmed': bool(events) and all(event.state in AGREED for event in events),
        'off': all(event.state in OFF for event in events),  # so are a group's when none is left
    }


def add(call, event=None, group=None):
    """Put an event or a group in a call, last, with a choice for each department it books, every service it books on
    its card, and a copy of each standard question asked about each event. Exec trims and splits them after."""
    with transaction.atomic():
        last = call.options.aggregate(last=Max('order'))['last'] or 0
        option = CallOption.objects.create(call=call, event=event, group=group, order=last + 10)
        events = events_of(option)
        departments = {department.pk: department for each in events for department in crew.booked(each)}
        for order, department in enumerate(sorted(departments.values(), key=lambda d: (d.order, d.name)), start=1):
            CallChoice.objects.create(option=option, department=department, order=order * 10)
        option.services.set(Service.objects.filter(serviceinstance__event__in=[each.pk for each in events]).distinct())
        _copy_standard(per_event=True, option=option)
    return option


def members_see(option):
    """Whether members can see the option's event, or any of its group's: until they can, it is left off their view of
    the call."""
    return bool(listed(events_of(option)))


#: What exec is told of a group with some events members can't see, on its card and its slide.
PART_HIDDEN = "Members can't see %d of its events yet, so what they see leaves that out."


def warnings(option):
    """What exec should know about an option, as short sentences."""
    found = []
    events = events_of(option)
    if not events:
        found.append("Its events have all been called off.")
    elif not members_see(option):
        found.append("Members can't see %s yet, so it is left off their view of the call." % (
            'this event' if option.event_id else "this group's events"))
    elif len(listed(events)) < len(events):
        found.append(PART_HIDDEN % (len(events) - len(listed(events))))
    if events and all(each.state in OFF for each in events):
        found.append("Called off. Its card says so; remove it if it shouldn't be shown.")
    elif any(each.state not in AGREED for each in events):
        found.append("Not confirmed yet.")
    if not option.choices.all():
        found.append("Nothing to tick: it books no services yet. Add a department.")
    return found


def span(starts, ends, end_time=True):
    """A day and time, and when it ends: the last day when that's another, else the time, unless ``end_time`` is
    False."""
    starts, ends = timezone.localtime(starts), timezone.localtime(ends)
    text = formats.date_format(starts, 'D, M j, g:i A')
    if ends.date() != starts.date():
        return text + ' to ' + formats.date_format(ends, 'D, M j')
    return text + ' to ' + formats.date_format(ends, 'g:i A') if end_time and ends > starts else text


def parts_of(item, events=None):
    """The lines a card or a slide lists under an event: each of its parts shown on the calendar, with its time and its
    place when that isn't the event's; or for a group, each of its events that isn't called off, or only ``events``."""
    if isinstance(item, EventGroup):
        return ['%s · %s' % (each.event_name, span(each.datetime_start, each.datetime_end))
                for each in (events_in(item) if events is None else events)]
    if not isinstance(item, BaseEvent):
        return []
    return [' · '.join([part.name, span(part.start, part.end)] +
                       ([str(part.location)] if part.location_id and part.location_id != item.location_id else []))
            for part in sorted(item.occurrences.all(), key=lambda part: part.start) if part.display_on_cal]


def picture_of(item):
    """An event's or a group's picture, or None. Only 2019 events have one."""
    picture = getattr(item, 'picture', None)
    return picture or None


def choices_of(option):
    """What can be ticked on a card, without what ``shown`` left out."""
    departments, _ = getattr(option, 'left_out', ((), ()))
    return [choice for choice in option.choices.all() if choice.department_id not in departments]


def card(option):
    """What an option's card shows: its ``summary``, and ``option``, ``item`` (its event or group), ``events``,
    ``place``, ``choices``, ``services``, ``departments``, ``parts`` (``parts_of``), ``picture`` (the event's or
    group's) and ``warnings``. Each choice carries ``booked``, its department's services, given only to the first choice
    of a split department; ``departments`` holds the rest, as (department, services), for departments with nothing to
    tick. For a list of them, ``load`` first."""
    item = item_of(option)
    events = events_in(item)
    _, left_out = getattr(option, 'left_out', ((), ()))
    services = sorted((service for service in option.services.all() if service.pk not in left_out), key=lambda service: (
        service.category.order, service.category.name.lower(), service.longname.lower()))
    by_department = {department: list(rows) for department, rows in groupby(services, key=lambda row: row.category)}
    choices = choices_of(option)
    for choice in choices:
        choice.booked = by_department.pop(choice.department, [])
    return {
        **summary(events), 'option': option, 'item': item, 'events': events, 'place': item.location,
        'choices': choices, 'services': services, 'departments': list(by_department.items()),
        'parts': parts_of(item), 'picture': picture_of(item), 'warnings': warnings(option)}


def can_read(user, call):
    """Whether someone can open a call: exec always, members once it is published and until it closes."""
    return user.has_perm(MAKES) or (user.has_perm('events.view_events') and call.state in READABLE)


def may_answer(user, call):
    """Whether someone can answer a call: it is open, and they may be a crew chief."""
    return call.state == CrewCall.OPEN and user.has_perm('events.view_events') and crew.may_be_chief(user)


def sees_all(user):
    """Whether someone sees every event in a call or deck: only whoever sees every event. Someone who makes calls or
    decks without that works with what members see."""
    return user.has_perm('events.view_hidden_event')


def theirs(user, events, group_choices):
    """Of the events and groups a call or a deck can take, those this person may see: for a group, every one of its
    events."""
    if sees_all(user):
        return events, group_choices
    hidden = BaseEvent.objects.exclude(pk__in=visible_to(user, BaseEvent.objects.all())).filter(group__isnull=False)
    return visible_to(user, events), group_choices.exclude(pk__in=hidden.values('group'))


def shown(options):
    """The cards members see, of those ``load`` gave: those whose event, or one of whose group's events, they can see. A
    group keeps only the events they can see, and its card loses the departments and services (``left_out``) that only
    its others book."""
    found = [option for option in options if members_see(option)]
    part = [option for option in found if option.group_id and len(listed(events_of(option))) < len(events_of(option))]
    prefetch_related_objects([each for option in part for each in events_of(option)], 'serviceinstance_set__service')
    for option in part:
        seen = listed(events_of(option))
        kept, others = (
            [line.service for each in some for line in each.serviceinstance_set.all()]
            for some in (seen, [each for each in events_of(option) if each not in seen]))
        option.left_out = ({service.category_id for service in others} - {service.category_id for service in kept},
                           {service.pk for service in others} - {service.pk for service in kept})
        option.group.loaded_events = seen
    return found


def readable_calls(user):
    """The calls someone finds in the list, newest first, each with how many ``cards`` it has and how many ``answered``:
    every call for exec, otherwise those published or open, and the closed ones too for someone who reads the answers."""
    found = CrewCall.objects.annotate(cards=Count('options', distinct=True), answered=Count(
        'answers', filter=HERE, distinct=True))
    if user.has_perm(MAKES):
        return found
    if not user.has_perm('events.view_events'):
        return []
    found = found.exclude(status=CrewCall.DRAFT)
    if user.has_perm('events.see_crew_interest'):
        return found
    return [call for call in found if call.state in READABLE]


def current(user):
    """The calls at the top of *Crew wanted*, newest first: those published or open, and for exec, drafts and closed
    ones with an event still to come, to choose from. Each has ``answered``, the number of answers, and ``mine``,
    whether this person has answered."""
    found = CrewCall.objects.annotate(answered=Count('answers', filter=HERE))
    choosing = ()
    if user.has_perm(MAKES):
        now = timezone.now()
        choosing = set(CallOption.objects.filter(
            Q(event__datetime_end__gte=now) | Q(group__events__datetime_end__gte=now)).values_list('call', flat=True))
    elif user.has_perm('events.view_events'):
        found = found.exclude(status__in=(CrewCall.DRAFT, CrewCall.CLOSED))
    else:
        return []
    mine = set(CallAnswer.objects.filter(person=user).values_list('call', flat=True))
    shown = [call for call in found if call.state in READABLE + (CrewCall.DRAFT,) or call.pk in choosing]
    for call in shown:
        call.mine = call.pk in mine
    return shown


def waiting(user):
    """The open calls someone may answer and hasn't, for Home."""
    if not user.has_perm('events.view_events') or not crew.may_be_chief(user):
        return []
    answered = CallAnswer.objects.filter(person=user).values('call')
    return [call for call in CrewCall.objects.filter(status=CrewCall.OPEN).exclude(pk__in=answered)
            if call.state == CrewCall.OPEN]


def holders(choice):
    """Who is crew chief of a choice's department now, on its event or its group's crew. A deactivated one isn't."""
    return [row.person for row in item_of(choice.option).positions.all()
            if row.is_chief and row.person_id and row.person.is_active
            and any(area.category_id == choice.department_id for area in row.areas.all())]


def _wanted_row(crew_of, choice):
    """The wanted chief row that a choice fills on an event's or a group's crew: one with its role, else one with none.
    One for another role stays wanted, unless the choice has no role. Locked, so two people can't both fill it."""
    rows = crew_of.positions.select_for_update().filter(tier=Position.CHIEF, person__isnull=True,
                                                        areas__category=choice.department)
    return rows.filter(role=choice.role).first() or rows.filter(role='').first() or (
        None if choice.role else rows.first())


def give(choice, person, tell=False):
    """Make someone crew chief of a choice's department, with its role, on the event or on the group's crew (which
    copies to each of its events). A wanted chief row for it (``_wanted_row``) is filled first, and someone already in the
    department keeps their row, made chief (``interest.assign``). Nobody is told unless ``tell``: exec tells people
    (C9, C27). Refused for someone who can't be a crew chief."""
    if not crew.may_be_chief(person):
        raise Refused(NOT_A_CHIEF % person)
    option = choice.option
    with transaction.atomic():
        if option.event_id:
            event = item_of(option)
            row = _wanted_row(event, choice)
            if row is None:
                row = Position.objects.create(event=event, tier=Position.CHIEF, role=choice.role)
                crew.set_area(row, choice.department)
            elif choice.role and not row.role:
                row.role = choice.role
            row.told_with_group = not tell  # what the crew notice reads to stay quiet
            return interest.assign(row, person)
        group = option.group
        wanted = _wanted_row(group, choice)
        theirs = group.positions.filter(person=person, areas__category=choice.department).first()
        row = theirs or wanted or Position(group=group)
        new, old_person, row.person = row.pk is None, row.person, person
        row.tier = Position.CHIEF
        row.role = row.role or choice.role
        row.told_with_group = not tell
        row.save()
        if new:
            crew.set_area(row, choice.department)
        crew.save_group_position(row, old_person=old_person, new=new)
        if theirs and wanted:
            crew.drop_group_position(wanted)
        return row


def results(call, options):
    """What exec chooses from, on the cards in ``options``: every answer with its person, ``ticks`` (how many choices
    they ticked in all), ``about``, their replies to the call's questions, and ``cards`` (what they ``ticked`` on each,
    with ``extra``, their replies to its questions); and ``by_choice``,
    each choice's answers, first come first."""
    answers = list(call.answers.filter(still_here('person__')).select_related('person').prefetch_related(
        'replies__question', 'options__choices__department', 'options__option__event', 'options__option__group'))
    offered = {option.pk: {choice.pk for choice in choices_of(option)} for option in options}
    by_choice = {}
    for answer in answers:
        answer.cards = [card for card in answer.options.all() if card.option_id in offered]
        for card in answer.cards:
            card.ticked = [choice for choice in card.choices.all() if choice.pk in offered[card.option_id]]
        answer.ticks = sum(len(card.ticked) for card in answer.cards)
        answer.about = [reply for reply in answer.replies.all() if reply.question.option_id is None]
        extra = {}
        for reply in answer.replies.all():
            if reply.question.option_id:
                extra.setdefault(reply.question.option_id, []).append(reply)
        for card in answer.cards:
            card.extra = extra.get(card.option_id, [])
            for choice in card.ticked:
                by_choice.setdefault(choice.pk, []).append((answer, card))
    return answers, by_choice


def helps_to_choose(cards, answers, user):
    """What helps exec choose a crew chief, as on Crew wanted (C35), as a function of a person, a card and one of its
    choices: ``times`` they were crew chief of its department, ``trainings`` that are valid, and ``week`` and
    ``coming``, what else they are on or signed up for that week, of the events ``user`` can see. ``cards`` are
    ``card``'s. A few queries however many cards and answers."""
    people = [answer.person for answer in answers]
    prefetch_related_objects(people, 'trainings__training__training_type')
    weeks = interest.weeks_of(people, {card['option'].pk: (card['starts'], {event.pk for event in card['events']})
                                       for card in cards if card['starts']}, user)
    times = interest.times_chief(people, {choice.department_id for card in cards for choice in card['choices']})
    trainings = {person.pk: interest.valid_trainings(person) for person in people}

    def helps(person, card, choice):
        week, coming = weeks.get(card['option'].pk, ({}, {}))
        return {'times': times.get((person.pk, choice.department_id), 0), 'trainings': trainings[person.pk],
                'week': week.get(person.pk, []), 'coming': coming.get(person.pk, [])}
    return helps


def answer_counts(user):
    """The open calls with how many have answered, for Home, to those who see the answers."""
    if not user.has_perm('events.see_crew_interest'):
        return []
    found = CrewCall.objects.filter(status=CrewCall.OPEN).annotate(answered=Count('answers', filter=HERE))
    return [(call, call.answered) for call in found if call.state == CrewCall.OPEN]
