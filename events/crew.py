"""Crew: assigning positions, signing up, checking in and out, and the hours that come of it.

Three ways to be on an event. A **lead** (a crew chief) and the **named positions** (LD, A1, rigger) are ``Position``
rows, assigned ahead of time. **Walk-up crew** have no position: they check in and get hours like everyone else.

Checking in records only the check-in. The hours are written at check-out, so an empty hours row never exists and a
forgotten check-out never blocks anything: a scheduled job closes it, and the person or a lead says when they left.

``events/checkin.py`` has when an event is open for check-in.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from events import checkin
from events.models import BaseEvent, Category, CrewAttendanceRecord, Hours, Position
from events.states import State
from events.visibility import Visibility, can_view
from events.workflow import Caution, Refused


def leads_of(user):
    """The lead positions someone has on events, not on groups."""
    return Position.objects.filter(person=user, role__is_lead=True, event__isnull=False)


def led_event(user, event_id):
    """The event with this id if the person is a lead on it, or None."""
    position = leads_of(user).filter(event=event_id).select_related('event').first()
    return position and BaseEvent.objects.get(pk=position.event_id)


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
    """After a group's position changes, bring its copies along: the ones that still had the old person."""
    if new:
        for event in position.group.events.exclude(state__in=(State.CLOSED, State.CANCELLED, State.DECLINED)):
            copy_to_event(position, event, quietly=True)
        return
    for copy in position.copies.all():
        copy.role, copy.note = position.role, position.note
        copy.told_with_group = True
        if copy.person == old_person:
            copy.person, copy.override_reason = position.person, position.override_reason
        copy.save()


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
    """Check someone in. One open check-in at a time, counted with their account locked so two taps can't make two."""
    if not may_check_in(user, event):
        raise Refused("Only the people working on this event can check in to it.")
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        already = current_check_in(user)
        if already is not None:
            raise Refused("%s is already checked in to %s." % (user, already.event))
        return CrewAttendanceRecord.objects.create(
            user=user, event=event, position=event.positions.filter(person=user).order_by('role__order').first())


def categories_for(record):
    """What someone checking out can file hours under: their positions' categories first, then the event's. Returns
    ``(categories, theirs)``."""
    theirs = list(areas_of(record.user, record.event))
    others = [category for category in sorted(record.event.categories, key=lambda c: (c.order, c.name))
              if category not in theirs]
    return theirs + others, theirs


def suggested_split(record, total):
    """``{category id: hours}`` to fill the check-out form in with. Someone whose positions are all in one category did
    that; anyone else says for themselves."""
    _, theirs = categories_for(record)
    return {theirs[0].pk: total} if len(theirs) == 1 else {}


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


def can_sign_up(user, event):
    """Signing up says who to expect. It holds nobody to anything, and nobody needs it to turn up."""
    return event.state == State.CONFIRMED and event.kind.checkin_allowed \
        and checkin.last_end(event) > timezone.now() and may_check_in(user, event)
