"""Crew: assigning positions, signing up, checking in and out, and the hours that come of it.

Three ways to be on an event. A **lead** (a crew chief) and the **named positions** (LD, A1, rigger) are ``Position``
rows, assigned ahead of time. **Walk-up crew** have no position: they check in and get hours like everyone else.

Checking in records only the check-in. The hours are written at check-out, so an empty hours row never exists and a
forgotten check-out never blocks anything: a scheduled job closes it, and the person or a lead says when they left.

``events/checkin.py`` has when an event is open for check-in.
"""
import datetime
from dataclasses import dataclass, field
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from events import checkin
from events.models import BaseEvent, Category, CrewAttendanceRecord, CrewSignup, Event2019, Hours, Position
from events.states import SETTLED, State
from events.visibility import Visibility, can_view
from events.workflow import Caution, Refused


def leads_of(user):
    """The lead positions someone has on events, not on groups."""
    return Position.objects.filter(person=user, role__is_lead=True, event__isnull=False)


def led_event(user, event_id):
    """The event with this id if the person is a lead on it, or None."""
    position = leads_of(user).filter(event=event_id).select_related('event').first()
    return position and BaseEvent.objects.get(pk=position.event_id)


@dataclass
class Call:
    """Somewhere a person is expected: a position they have, or an event they said they are coming to."""
    event: object
    job: str
    start: datetime.datetime
    end: datetime.datetime
    key: str  # tells it apart from the person's others, for a calendar app
    note: str = ''
    #: Whether someone gave them a time, rather than it being when the event starts.
    called: bool = False
    #: The parts of the event to show with it: theirs, or all of them when they are called for the whole event.
    parts: list = field(default_factory=list)
    signed_up: bool = False


def calls_of(user, since):
    """Where a person is expected, soonest first, on events that are going ahead and end after ``since``: their positions,
    and what they signed up for where they have no position. ``My calls`` and their calendar feed both show these."""
    going = dict(person=user, event__state__in=(State.CONFIRMED, State.HAPPENED), event__datetime_end__gte=since)
    held = Position.objects.filter(**going).select_related('event__location', 'role')
    coming = CrewSignup.objects.filter(**going).exclude(event__in=held.values('event')).select_related('event__location')
    found = []
    for row in [*held.prefetch_related('occurrences__location', 'event__occurrences__location'),
                *coming.prefetch_related('occurrences__location', 'event__occurrences__location')]:
        event, signed_up = row.event, isinstance(row, CrewSignup)
        theirs, whole = list(row.occurrences.all()), list(event.occurrences.all())
        call_time = None if signed_up else row.call_time
        found.append(Call(
            event=event, job='Signed up' if signed_up else str(row.role), note=row.note, signed_up=signed_up,
            start=call_time or min([part.start for part in theirs] or [event.datetime_start, *(p.start for p in whole)]),
            end=max([part.end for part in theirs] or [event.datetime_end, *(p.end for p in whole)]),
            called=call_time is not None, parts=theirs or whole, key='%s%d' % ('signup' if signed_up else 'position', row.pk)))
    return sorted(found, key=lambda call: call.start)


# --- Assigning ------------------------------------------------------------------------------------------------------

def assignment_cautions(role, person):
    """What to say before giving someone a role. Each can be gone past with a reason, kept on the position."""
    found = []
    if person is None or role is None:
        return found
    if role.requires_active and not person.groups.filter(name='Active').exists():
        found.append(Caution('%s is not an active member, and a %s should be.' % (person, role.name.lower()), True))
    if role.required_training_id and not any(
            record.is_valid() for record in person.trainings.filter(
                training__training_type=role.required_training_id)):
        found.append(Caution('%s has no valid %s training.' % (person, role.required_training), True))
    return found


def clashes(positions):
    """People with two positions on one event called for overlapping occurrences in different places, as sentences. One
    person doing two jobs is otherwise fine."""
    found, by_person = [], {}
    for position in positions:
        if position.person_id:
            by_person.setdefault(position.person, []).append(position)
    for person, mine in by_person.items():
        calls = [(position, part) for position in mine for part in position.occurrences.all()]
        for index, (first, one) in enumerate(calls):
            for second, two in calls[index + 1:]:
                if first.pk != second.pk and one.pk != two.pk and one.start < two.end and two.start < one.end \
                        and one.cal_location() != two.cal_location():
                    found.append('%s is called for %s and %s at the same time, in different places.' % (
                        person, one.name, two.name))
    return found


def copy_to_event(group_position, event, quietly=False):
    """Give one of a group's events the group's position. ``quietly`` when its person has just been told about the whole
    group."""
    position = Position(event=event, role=group_position.role, person=group_position.person, note=group_position.note,
                        override_reason=group_position.override_reason, from_group=group_position)
    position.told_with_group = quietly
    position.save()
    return position


def join_group(event):
    """An event joining a group takes the group's positions that it doesn't have yet."""
    for position in event.group.positions.all():
        if not event.positions.filter(from_group=position).exists():
            copy_to_event(position, event)


def save_group_position(position, old_person=None, new=False):
    """After a group's position changes, bring its copies along. The person only follows to the ones that still had the old
    one, and an event that is closed or called off keeps who it had."""
    if new:
        for event in position.group.events.exclude(state__in=SETTLED):
            copy_to_event(position, event, quietly=True)
        return
    for copy in position.copies.exclude(event__state__in=SETTLED):
        copy.role, copy.note = position.role, position.note
        copy.told_with_group = True
        if copy.person == old_person:
            copy.person, copy.override_reason = position.person, position.override_reason
        copy.save()


def drop_group_position(position, old_person=None):
    """Take a position off a group, and off its events that still had the same person and aren't closed or called off."""
    position.copies.filter(person=old_person).exclude(event__state__in=SETTLED).delete()
    position.delete()


def areas_of(user, event):
    """The service categories of the positions someone has on an event, whose files and notes they can edit."""
    return Category.objects.filter(crew_roles__positions__event=event, crew_roles__positions__person=user).distinct()


def on_crew(user, event):
    """Who writes the patch and the pull list: anyone in a position, and whoever fills positions."""
    return user.has_perm('events.assign_positions', event) or event.positions.filter(person=user).exists()


# --- Checking in and out --------------------------------------------------------------------------------------------

def may_check_in(user, event):
    """Anyone who can sign in can check in to an event they can see, member or not, so a new student at a public setup
    gets their hours. An involved event takes only those who can see it."""
    if event.visibility == Visibility.PUBLIC:
        return True
    if event.visibility == Visibility.MEMBERS and user.has_perm('events.view_events'):
        return True
    return can_view(user, event)


def events_for(user, now=None):
    """The events this person can check in to now."""
    return [event for event in checkin.open_events(now).order_by('datetime_start') if may_check_in(user, event)]


def current_check_in(user):
    return CrewAttendanceRecord.objects.filter(user=user, active=True).select_related('event').first()


def check_in(user, event):
    """Check someone in, while check-in is open for the event. One open check-in at a time, counted with their account locked
    so two taps can't make two."""
    if not checkin.open_events().filter(pk=event.pk).exists():
        raise Refused("Check-in isn't open for %s." % event)
    if not may_check_in(user, event):
        raise Refused("Only the people working on this event can check in to it.")
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        already = current_check_in(user)
        if already is not None:
            raise Refused("%s is already checked in to %s." % (user, already.event))
        return CrewAttendanceRecord.objects.create(
            user=user, event=event, position=event.positions.filter(person=user).order_by('role__order').first())


def categories_on(event):
    """What hours on an event can go under, in the categories' own order: what is booked on it, what its positions are
    for, and projection at a movie, since LNL's own showings book no service. Check-out and typed hours both offer these."""
    found = Q(crew_roles__positions__event=event)
    if isinstance(event, Event2019):
        found |= Q(service__serviceinstance__event=event)
    else:
        found |= Q(pk__in=[category.pk for category in event.categories])
    if event.is_movie:
        found |= Q(is_projection=True)
    return Category.objects.filter(found).distinct()


def categories_for(record):
    """What someone checking out can file hours under: their positions' categories first, then the event's. Returns
    ``(categories, theirs)``."""
    theirs = list(areas_of(record.user, record.event))
    return theirs + [category for category in categories_on(record.event) if category not in theirs], theirs


def suggested_split(record, total):
    """``{category: hours}`` to fill the check-out form in with. Someone whose positions are all in one category did
    that; anyone else says for themselves."""
    _, theirs = categories_for(record)
    return {theirs[0]: total} if len(theirs) == 1 else {}


def file_hours(event, user, category, hours, typed_by=None, position=None):
    """Add to someone's hours on an event in one category, or in none ("General"). One row per person, event and
    category; the database can't see to that for a row with no service, so this does. An empty row left by an old
    check-in is used up first."""
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        mine = Hours.objects.filter(event=event, user=user)
        row = mine.filter(category=category, service__isnull=True).order_by('pk').first() \
            or (mine.filter(category=category).order_by('pk').first() if category is not None else None) \
            or mine.filter(category__isnull=True, service__isnull=True, hours__isnull=True).first() \
            or Hours(event=event, user=user)
        row.category = category
        row.hours = (row.hours or 0) + Decimal(hours)
        row.position = row.position or position
        if typed_by is not None:
            row.typed_by = typed_by
        row.save()
        mine.filter(hours__isnull=True).exclude(pk=row.pk).delete()
    return row


def split_of(user, event):
    """How someone's hours on an event are shared out, as ``{category or None: hours}``. A row filed by service counts under
    the service's category."""
    found = {}
    for row in Hours.objects.filter(event=event, user=user, hours__gt=0).select_related('category', 'service__category'):
        category = row.category or (row.service.category if row.service else None)
        found[category] = found.get(category, 0) + row.hours
    return found


def share_out(event, user, split):
    """Share someone's hours on an event out again, ``{category or None: hours}``. The total has to stay what it was: what
    they worked is for a lead to correct, what they worked on is theirs to say."""
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        if sum(split.values()) != sum(split_of(user, event).values()):
            raise Refused("The hours have to add up to what they were.")
        rows = list(Hours.objects.filter(event=event, user=user).select_related('service__category').order_by('pk'))
        first = rows[0]
        for category, hours in split.items():
            row = next((row for row in rows if (row.category or (row.service and row.service.category)) == category), None)
            if row is None:
                row = Hours(event=event, user=user, category=category, position=first.position, typed_by=first.typed_by)
            else:
                rows.remove(row)
            row.hours = hours
            row.save()
        for row in rows:
            row.delete()


def finish(record, left_at, split, by=None):
    """Check someone out: when they left, and ``{category or None: hours}``. ``by`` is who answered for them, if it
    wasn't themselves."""
    record.checkin = max(record.checkin, checkin.opens_at(record.event)) if record.event else record.checkin
    record.checkout, record.active = left_at, False
    record.save()
    for category, hours in split.items():
        if hours:
            file_hours(record.event, record.user, category, hours, position=record.position,
                       typed_by=by if by != record.user else None)


def swipe_out(record):
    """Check out by ID card, where there is nobody to ask how the hours split: all to the person's own category when
    they have one, and otherwise to General, to correct later."""
    left = timezone.now()
    total = checkin.hours_between(max(record.checkin, checkin.opens_at(record.event)), left)
    _, theirs = categories_for(record)
    finish(record, left, {theirs[0] if len(theirs) == 1 else None: total})


def forgotten(event):
    """The check-ins to this event nobody checked out of, still waiting to hear when they left."""
    if not hasattr(event, 'crew_attendance'):
        return CrewAttendanceRecord.objects.none()
    return event.crew_attendance.filter(forgot=True, checkout__isnull=True).select_related('user')


def may_fix(user, record):
    """Who can say when someone left: themselves, the event's leads, and officers."""
    return record.user_id == user.pk or user.has_perm('events.edit_event_hours', record.event)


def categories_to_share(user, event):
    """What someone can share their hours on an event between: their positions' categories, the event's, and any their hours
    are in already."""
    found = [*areas_of(user, event), *categories_on(event),
             *(category for category in split_of(user, event) if category is not None)]
    return list(dict.fromkeys(found))


def can_sign_up(user, event):
    """Signing up says who to expect. It holds nobody to anything, and nobody needs it to turn up."""
    return event.state == State.CONFIRMED and event.kind.checkin_allowed \
        and checkin.last_end(event) > timezone.now() and may_check_in(user, event)
