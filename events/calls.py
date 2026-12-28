"""Calls for crew chief interest (``docs/plans/cc-interest.md``): exec picks events and groups, writes a card for each,
and moves the call from draft to published, open and closed. Members answer while it is open. The site sends nothing
about a call.

Making and changing calls takes ``events.make_crew_calls`` (the Officer group). Members (``events.view_events``) read
a call once it is published, and those who may be a crew chief (``crew.may_be_chief``) answer it while it is open. A
card whose event members can't see is left off their view. Seeing the answers takes ``events.see_crew_interest``, as
Open positions does.
"""
from itertools import groupby

from django.db import transaction
from django.db.models import Count, Max, Min, Q, prefetch_related_objects
from django.utils import formats, timezone

from events import crew, interest
from events.crew import NOT_A_CHIEF
from events.models import (HAS_PROJECTION, BaseEvent, CallAnswer, CallChoice, CallOption, CallQuestion, CrewCall,
                           EventGroup, Position, Service)
from events.states import NOT_OFF, State
from events.visibility import LISTED

MAKES = 'events.make_crew_calls'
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


def _to_come():
    """Event Production's events still to come that need crew and aren't called off. Films are Projection's, which
    schedules its own projectionists."""
    return BaseEvent.objects.filter(NOT_OFF, kind__needs_crew=True, datetime_end__gte=timezone.now()).exclude(
        HAS_PROJECTION)


def upcoming_events():
    """Events that can go in a call: ``_to_come``, and not in a group (the group goes in instead)."""
    return _to_come().filter(group__isnull=True).order_by('datetime_start')


def upcoming_groups():
    """Groups with an event that can go in a call, soonest first, each with its ``starts`` and ``ends``, and how many of
    those events there are (``count``) and are confirmed (``confirmed``)."""
    return EventGroup.objects.filter(events__in=_to_come()).annotate(
        starts=Min('events__datetime_start'), ends=Max('events__datetime_end'),
        count=Count('events', distinct=True),
        confirmed=Count('events', filter=Q(events__state=State.CONFIRMED), distinct=True)).order_by('starts')


def events_of(option):
    """The events an option is about: its event, or its group's events that aren't called off, soonest first."""
    if option.event_id:
        return [option.event.get_real_instance()]  # the link gives the base event; the 2019 event knows its services
    return list(option.group.events.filter(NOT_OFF).order_by('datetime_start'))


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


def span(starts, ends):
    """A day and time, and when it ends: the time alone on the same day, else the day."""
    starts, ends = timezone.localtime(starts), timezone.localtime(ends)
    text = formats.date_format(starts, 'D M j, g:i A')
    if ends.date() != starts.date():
        return text + ' to ' + formats.date_format(ends, 'D M j')
    return text + ' to ' + formats.date_format(ends, 'g:i A') if ends > starts else text


def parts_of(item):
    """The lines a card or a slide lists under an event: each of its parts shown on the calendar, with its time and its
    place when that isn't the event's; or for a group, each of its events that isn't called off."""
    if isinstance(item, EventGroup):
        return ['%s · %s' % (each.event_name, span(each.datetime_start, each.datetime_end))
                for each in item.events.filter(NOT_OFF).order_by('datetime_start')]
    if not isinstance(item, BaseEvent):
        return []
    return [' · '.join([part.name, span(part.start, part.end)] +
                       ([str(part.location)] if part.location_id and part.location_id != item.location_id else []))
            for part in item.occurrences.filter(display_on_cal=True).select_related('location').order_by('start')]


def picture_of(item):
    """An event's or a group's picture, or None. Only 2019 events have one."""
    picture = getattr(item, 'picture', None)
    return picture or None


def card(option):
    """What an option's card shows: ``option``, ``item`` (its event or group), ``events``, ``starts`` and ``ends``,
    ``place``, ``clients``, ``confirmed``, ``choices``, ``services``, ``departments``, ``parts`` (``parts_of``),
    ``picture`` (the event's or group's) and ``warnings``. Each choice
    carries ``booked``, its department's services, given only to the first choice of a split department;
    ``departments`` holds the rest, as (department, services), for departments with nothing to tick."""
    events = events_of(option)
    item = events[0] if option.event_id else option.group
    services = list(option.services.select_related('category').order_by('category__order', 'category__name',
                                                                         'longname'))
    clients = sorted({str(client) for event in events for client in event.org.all()})
    by_department = {department: list(rows) for department, rows in groupby(services, key=lambda row: row.category)}
    choices = list(option.choices.select_related('department'))
    for choice in choices:
        choice.booked = by_department.pop(choice.department, [])
    return {
        'option': option, 'item': item, 'events': events,
        'starts': min((event.datetime_start for event in events), default=None),
        'ends': max((event.datetime_end for event in events), default=None),
        'place': (option.event.location if option.event_id else option.group.location) or None,
        'clients': clients, 'confirmed': bool(events) and all(event.state == State.CONFIRMED for event in events),
        'choices': choices, 'services': services, 'departments': list(by_department.items()),
        'parts': parts_of(item), 'picture': picture_of(item), 'warnings': warnings(option)}


def can_read(user, call):
    """Whether someone can open a call: exec always, members once it is published and until it closes."""
    return user.has_perm(MAKES) or (user.has_perm('events.view_events') and call.state in READABLE)


def may_answer(user, call):
    """Whether someone can answer a call: it is open, and they may be a crew chief."""
    return call.state == CrewCall.OPEN and user.has_perm('events.view_events') and crew.may_be_chief(user)


def shown(options):
    """The cards members see: those whose event, or one of whose group's events, they can see."""
    return [option for option in options if members_see(option)]


def readable_calls(user):
    """The calls someone finds in the list: every call for exec, otherwise those published or open, newest first."""
    if user.has_perm(MAKES):
        return CrewCall.objects.all()
    if not user.has_perm('events.view_events'):
        return []
    return [call for call in CrewCall.objects.exclude(status=CrewCall.DRAFT) if call.state in READABLE]


def current(user):
    """The calls at the top of *Crew wanted*, newest first: those published or open, and for exec, drafts and closed
    ones with an event still to come, to choose from. Each has ``answered``, the number of answers, for exec, and
    ``mine``, whether this person has answered."""
    makes = user.has_perm(MAKES)
    if not makes and not user.has_perm('events.view_events'):
        return []
    now = timezone.now()
    found = CrewCall.objects.annotate(answered=Count('answers', distinct=True), last_event=Max('options__event__datetime_end'),
                                      last_group=Max('options__group__events__datetime_end'))
    if not makes:
        found = found.exclude(status=CrewCall.DRAFT)
    mine = set(CallAnswer.objects.filter(person=user).values_list('call', flat=True))
    shown = []
    for call in found:
        ends = max(filter(None, (call.last_event, call.last_group)), default=None)
        if call.state in READABLE or makes and (call.state == CrewCall.DRAFT or ends and ends >= now):
            call.mine = call.pk in mine
            shown.append(call)
    return shown


def waiting(user):
    """The open calls someone may answer and hasn't, for Home."""
    if not user.has_perm('events.view_events') or not crew.may_be_chief(user):
        return []
    answered = CallAnswer.objects.filter(person=user).values('call')
    return [call for call in CrewCall.objects.filter(status=CrewCall.OPEN).exclude(pk__in=answered)
            if call.state == CrewCall.OPEN]


def holders(choice):
    """Who is crew chief of a choice's department now, on its event or its group's crew."""
    option = choice.option
    rows = option.event.positions if option.event_id else option.group.positions
    return [row.person for row in rows.filter(tier=Position.CHIEF, person__isnull=False,
                                              areas__category=choice.department).select_related('person')]


def give(choice, person, tell=False):
    """Make someone crew chief of a choice's department, with its role, on the event or on the group's crew (which
    copies to each of its events). A wanted chief row in that department is filled first, and someone already in the
    department keeps their row, made chief (``interest.assign``). Nobody is told unless ``tell``: exec tells people
    (C9, C27). Refused for someone who can't be a crew chief."""
    if not crew.may_be_chief(person):
        raise Refused(NOT_A_CHIEF % person)
    option = choice.option
    with transaction.atomic():
        if option.event_id:
            event = events_of(option)[0]
            row = event.positions.filter(tier=Position.CHIEF, person__isnull=True,
                                         areas__category=choice.department).first()
            if row is None:
                row = Position.objects.create(event=event, tier=Position.CHIEF, role=choice.role)
                crew.set_area(row, choice.department)
            elif choice.role and not row.role:
                row.role = choice.role
            row.told_with_group = not tell  # what the crew notice reads to stay quiet
            return interest.assign(row, person)
        group = option.group
        row = group.positions.filter(person=person, areas__category=choice.department).first()
        new = row is None
        if new:
            row = Position(group=group, person=person, role=choice.role)
        row.tier = Position.CHIEF
        row.role = row.role or choice.role
        row.told_with_group = not tell
        row.save()
        crew.set_area(row, choice.department)
        crew.save_group_position(row, old_person=None if new else person, new=new)
        return row


def results(call):
    """What exec chooses from: every answer with its person, ``ticks`` (how many choices they ticked in the whole
    call), ``about``, their replies to the call's questions, and ``cards`` (what they ticked on each, with ``extra``,
    their replies to its questions); and ``by_choice``,
    each choice's answers, first come first."""
    answers = list(call.answers.select_related('person').prefetch_related(
        'replies__question', 'options__choices__department', 'options__option'))
    by_choice = {}
    for answer in answers:
        answer.cards = list(answer.options.all())
        answer.ticks = sum(len(card.choices.all()) for card in answer.cards)
        answer.about = [reply for reply in answer.replies.all() if reply.question.option_id is None]
        extra = {}
        for reply in answer.replies.all():
            if reply.question.option_id:
                extra.setdefault(reply.question.option_id, []).append(reply)
        for card in answer.cards:
            card.extra = extra.get(card.option_id, [])
            for choice in card.choices.all():
                by_choice.setdefault(choice.pk, []).append((answer, card))
    return answers, by_choice


def helps_to_choose(cards, answers, user):
    """What helps exec choose a crew chief, as on Open positions (C35): for each person and card, ``times`` they were
    crew chief of each department on the card, ``trainings`` that are valid, and ``week`` and ``coming``, what else they
    are on or signed up for that week, of the events ``user`` can see. ``cards`` are ``card``'s. By (person key, option
    key). A few queries however many cards and answers."""
    people = [answer.person for answer in answers]
    prefetch_related_objects(people, 'trainings__training__training_type')
    spans = {card['option'].pk: (card['starts'], {event.pk for event in card['events']}) for card in cards
             if card['starts']}
    weeks = interest.weeks_of(people, spans, user)
    times = interest.times_chief(people, {choice.department_id for card in cards for choice in card['choices']})
    found = {}
    for person in people:
        trainings = interest.valid_trainings(person)
        for card in cards:
            week, coming = weeks.get(card['option'].pk, ({}, {}))
            found[person.pk, card['option'].pk] = {
                'times': {choice.pk: times.get((person.pk, choice.department_id), 0) for choice in card['choices']},
                'trainings': trainings, 'week': week.get(person.pk, []), 'coming': coming.get(person.pk, [])}
    return found


def answer_counts(user):
    """The open calls with how many have answered, for Home, to those who see the answers."""
    if not user.has_perm('events.see_crew_interest'):
        return []
    found = CrewCall.objects.filter(status=CrewCall.OPEN).annotate(answered=Count('answers'))
    return [(call, call.answered) for call in found if call.state == CrewCall.OPEN]
