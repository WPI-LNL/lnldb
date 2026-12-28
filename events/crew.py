"""Crew: who is on an event, signing up, checking in and out, and the hours that come of it.

Three ways to be on an event. **Crew chiefs** and **assigned crew** are ``Position`` rows, one per person and department,
put on ahead of time; a chief can be marked the lead of the department, which is only a label.
**Stagehands** have no row: they say they're coming (``CrewSignup``) or just turn up, check in and get hours like
everyone else. ``turnout`` says who was expected and who came.

Checking in records only the check-in. The hours are written at check-out, so an empty hours row never exists and a
forgotten check-out never blocks anything: a scheduled job closes it, and the person or a crew chief says when they left.

``events/checkin.py`` has when an event is open for check-in.
"""
import datetime
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import combinations

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from accounts.perms import open_profiles
from events import checkin
from events.models import (BaseEvent, Category, CrewAttendanceRecord, CrewSignup, Event, Event2019, Hours, Position,
                           PositionArea, ServiceInstance, get_host, has_row, rows_of)
from events.states import REVIEWABLE, SETTLED, TO_COME, UNDER_WAY
from events.tell import tell, ways
from events.visibility import Visibility, can_view
from events.workflow import Refused
from helpers.challenges import Role, has_role, still_here, with_role

#: More hours than this at one event is usually a check-out someone forgot, so nobody gets them without saying so.
LONG_STAY = 24


def chiefs_of(user):
    """The crew chief rows someone has on events, not on groups."""
    return Position.objects.filter(person=user, tier=Position.CHIEF, event__isnull=False)


def chief_event(user, event_id):
    """The event with this id if the person is a crew chief on it, or None."""
    return BaseEvent.objects.get(pk=event_id) if chiefs_of(user).filter(event=event_id).exists() else None


@dataclass
class Call:
    """Somewhere a person is expected: a position they have, or an event they said they are coming to."""
    event: object
    job: str
    start: datetime.datetime
    end: datetime.datetime
    key: str  # unused: it told a person's calls apart on their own calendar feed, which is gone (calendar-feed.md)
    note: str = ''
    #: Whether they have a time of their own (a call time, or a stagehand's late arrival), rather than the event's start.
    called: bool = False
    #: The parts of the event to show with it: theirs, or all of them when they are called for the whole event.
    parts: list = field(default_factory=list)
    signed_up: bool = False
    #: Whether a stagehand said they have to leave early, at ``end``.
    leaves_early: bool = False

    @property
    def event_id(self):  # what the projection_marks tags read
        return self.event.pk


def calls_of(user, since):
    """Where a person is expected, soonest first, on events that are going ahead and end after ``since``, their last part
    (a strike) included: their positions, and what they signed up for where they have no position. ``My calls`` shows
    these."""
    going = Q(person=user, event__state__in=REVIEWABLE) & (
        Q(event__datetime_end__gte=since) | Q(event__occurrences__end__gte=since))
    held = Position.objects.filter(going).distinct().select_related('event__location')
    coming = CrewSignup.objects.filter(going).distinct().exclude(event__in=held.values('event')) \
        .select_related('event__location')
    found = []
    for row in [*held.prefetch_related('occurrences__location', 'event__occurrences__location'),
                *coming.prefetch_related('occurrences__location', 'event__occurrences__location')]:
        event, signed_up = row.event, isinstance(row, CrewSignup)
        theirs, whole = list(row.occurrences.all()), list(event.occurrences.all())
        call_time = row.arrives if signed_up else row.call_time  # a stagehand who said they'd be late is expected then
        leaves = row.leaves if signed_up else None
        found.append(Call(
            event=event, job='Stagehand' if signed_up else row.job, note=row.note if signed_up else '', signed_up=signed_up,
            start=call_time or min([part.start for part in theirs] or [event.datetime_start, *(p.start for p in whole)]),
            end=leaves or max([part.end for part in theirs] or [event.datetime_end, *(p.end for p in whole)]),
            called=call_time is not None, leaves_early=leaves is not None, parts=theirs or whole,
            key='%s%d' % ('signup' if signed_up else 'position', row.pk)))
    return sorted(found, key=lambda call: call.start)


# --- Assigning ------------------------------------------------------------------------------------------------------

#: Who a crew chief can be, as on the old crew chief picker (``accounts.lookups.MemberLookup``).
CHIEF_ROLES = (Role.ACTIVE, Role.ALUMNI, Role.OFFICER)


def may_be_chief(person):
    """Whether ``person`` is someone who is usually a crew chief: an active member, alumni or an officer whose account
    isn't deactivated. Putting anyone else down as one is a warning, saved past with a tick. What fills a chief in by
    itself (``copying``) leaves them out."""
    return person.is_active and has_role(person, *CHIEF_ROLES)


def who_may_be_chief(people):
    """Those of some people, given as ids, who can be a crew chief (``may_be_chief``): a set of ids, asked once for all
    of them."""
    return set(get_user_model().objects.filter(still_here(), with_role(*CHIEF_ROLES), pk__in=set(people))
               .values_list('pk', flat=True))


NOT_A_CHIEF = "%s isn't an active member, alumni or an officer, so they aren't usually a crew chief."
ASSOCIATE_CHIEF = "%s is an associate member, and can't be a crew chief until they are active."


def refused_chief(person):
    """Why ``person`` can't be a crew chief at all, or ''. An associate member can't, past any warning (the maintainer,
    2026-12-28); anyone else who isn't usually one (``may_be_chief``) is only warned."""
    return ASSOCIATE_CHIEF % person if has_role(person, Role.ASSOCIATE) and not may_be_chief(person) else ''


def clashes(positions):
    """People called for parts of an event that overlap in different places, as sentences."""
    found = []
    for position in positions:
        if not position.person_id:
            continue
        for one, two in combinations(position.occurrences.all(), 2):
            if one.start < two.end and two.start < one.end and one.cal_location() != two.cal_location():
                found.append('%s is called for %s and %s at the same time, in different places.' % (
                    position.person, one.name, two.name))
    return found


def called_early(event, positions):
    """A sentence when someone is called before check-in opens, so they couldn't check in when they arrive: add a part
    to the schedule from then, such as a setup. Or None."""
    if not isinstance(event, Event2019) or not event.kind.checkin_allowed:
        return None
    opens = checkin.opens_at(event)
    early = [position.call_time for position in positions if position.call_time and position.call_time < opens]
    if not early:
        return None
    from data.templatetags.lnldb_tags import when
    return ("Crew are called from %s, but check-in opens %s, so they can't check in when they arrive. Add a Setup to "
            "the schedule from their call time." % (when(min(early)), when(opens)))


def double_leads(positions):
    """Departments with more than one lead among these crew rows, as sentences. Allowed, but usually a mistake."""
    leads = {}
    for area in PositionArea.objects.filter(position__in=[position.pk for position in positions], is_lead=True) \
            .select_related('category'):
        leads.setdefault(area.category, []).append(area)
    return ['%s has %d leads. There is usually one.' % (category, len(areas))
            for category, areas in leads.items() if len(areas) > 1]


def set_area(position, category, lead=False):
    """Make ``category`` the one department a crew row covers, leading it or not. None leaves it with no department,
    as some rows saved before every row had one are."""
    position.areas.exclude(category=category).delete()
    if category is not None:
        PositionArea.objects.update_or_create(position=position, category=category, defaults={'is_lead': bool(lead)})


def copy_area(source, target):
    """Give ``target`` the department of ``source``, and its lead tick."""
    area = source.areas.select_related('category').first()
    set_area(target, area.category if area else None, area.is_lead if area else False)


def _copy_shape(source, target):
    """Give ``target`` the role and department of ``source``."""
    if target.role != source.role:
        target.role = source.role
        target.save(update_fields=['role'])
    copy_area(source, target)


def on_in_department(event, person, category):
    """Whether ``person`` already has a row in ``category`` on ``event``'s crew."""
    return person is not None and event.positions.filter(person=person, areas__category=category).exists()


def copy_to_event(group_position, event, quietly=False):
    """Give one of a group's events the group's crew row. ``quietly`` when its person has just been told about the whole
    group. Someone already in that department of the event's crew keeps their own row."""
    if group_position.person_id and on_in_department(event, group_position.person_id, group_position.department):
        return None
    position = Position(event=event, tier=group_position.tier, person=group_position.person, role=group_position.role,
                        from_group=group_position)
    position.told_with_group = quietly
    position.save()
    _copy_shape(group_position, position)
    return position


def join_group(event):
    """An event joining a group takes the group's crew that it doesn't have yet."""
    for position in event.group.positions.all():
        if not event.positions.filter(from_group=position).exists():
            copy_to_event(position, event)


def save_group_position(position, old_person=None, new=False):
    """After a group's crew row changes, bring its copies along. The person only follows to the ones that still had the
    old one, and an event that is closed or called off, or has left the group, keeps who it had. Where the new one is in the department already,
    they keep their own row and the old one's goes."""
    if new:
        for event in position.group.events.exclude(state__in=SETTLED):
            copy_to_event(position, event, quietly=True)
        return
    for copy in position.copies.filter(event__group=position.group_id).exclude(event__state__in=SETTLED):
        copy.tier = position.tier
        copy.told_with_group = True
        if copy.person == old_person:
            there_already = position.person_id and copy.event.positions.filter(
                person=position.person_id, areas__category=position.department).exclude(pk=copy.pk).exists()
            if there_already and old_person is not None and old_person != position.person:
                copy.delete()
                continue
            if not there_already:
                copy.person = position.person
        copy.save()
        _copy_shape(position, copy)


#: What the event page and Reopen say of an event whose crew isn't its group's.
OUT_OF_STEP = "Some of its crew differ from its group's crew, so it keeps them. Edit crew to match the group."


def out_of_step(event):
    """The event's rows copied from its group that no longer have the group's person or tier: kept while it was called
    off when the group's changed. A row changed on the event's own Edit crew is untied from the group, so isn't one. Reads the rows loaded with ``from_group``."""
    return [row for row in event.positions.all() if row.from_group_id and event.group_id
            and row.from_group.group_id == event.group_id
            and (row.person_id, row.tier) != (row.from_group.person_id, row.from_group.tier)]


def drop_group_position(position, old_person=None):
    """Take a position off a group, and off its events that still had the same person and aren't closed, called off or out of the group."""
    position.copies.filter(person=old_person, event__group=position.group_id).exclude(event__state__in=SETTLED).delete()
    position.delete()


def areas_of(user, event):
    """The departments someone covers on an event's crew, which come first when they file hours."""
    return Category.objects.filter(crew_areas__position__event=event, crew_areas__position__person=user).distinct()


#: What a list of events prefetches to ask ``chief_gaps`` or ``interest.missing_chiefs`` about each.
CHIEFS_AND_SERVICES = ('positions__areas__category', 'positions__person', 'serviceinstance_set__service__category')


def booked(event):
    """The departments an event books services in, in the categories' own order. Empty for a 2012 event."""
    if not isinstance(event, Event2019):
        return []
    return sorted(event.categories, key=lambda category: (category.order, category.name))


def coming_chiefs(event):
    """The event's crew chiefs who can still come: a deactivated account stays on the event, but it still needs a chief."""
    return [chief for chief in event.chiefs if chief.person.is_active]


def uncovered(event):
    """The departments an event books that no crew chief covers."""
    covered = {area.category_id for chief in coming_chiefs(event) for area in chief.areas.all()}
    return [category for category in booked(event) if category.pk not in covered]


def chief_gaps(event):
    """Why an event still needs a crew chief, as short sentences, or nothing when it doesn't: it has none, a department it
    books has none, or a chief is still wanted. A kind that needs no crew, such as a rental, never needs one."""
    if not event.kind.needs_crew:
        return []
    found = ['no %s chief' % category for category in uncovered(event)] if coming_chiefs(event) else ['no crew chief']
    wanted = sum(1 for position in event.positions.all() if position.is_chief and not position.person_id)
    if wanted:
        found.append('%s still wanted' % ('a crew chief' if wanted == 1 else '%d crew chiefs' % wanted))
    return found


def needs_chief_filter():
    """``chief_gaps`` as a filter on events: no crew chief, a booked department no chief covers, or a chief still
    wanted. Leaves the kind to the caller."""
    chiefs = Position.objects.filter(event=OuterRef('pk'), tier=Position.CHIEF)
    covered = PositionArea.objects.filter(position__event=OuterRef(OuterRef('pk')), position__tier=Position.CHIEF,
                                          position__person__is_active=True).values('category')
    bare = ServiceInstance.objects.filter(event=OuterRef('pk')).exclude(service__category__in=covered)
    return ~Exists(chiefs.filter(still_here('person__'))) | Exists(bare) | Exists(chiefs.filter(person__isnull=True))


@dataclass
class Turnout:
    """One person expected at an event, or who came anyway, and how it went."""
    person: object
    who: str  # 'chief', 'assigned', 'stagehand' or 'walk-up'
    state: str  # 'waiting', 'here', 'done' or 'missed'
    since: datetime.datetime = None
    hours: Decimal = None
    row: object = None  # their crew row or sign-up


def turnout(event, now=None):
    """Who was expected at an event and who came: its crew, the stagehands who signed up, and anyone else who checked in.
    Worked out from the check-ins and hours, never stored. Someone who never checked in counts as missed once check-in
    has closed."""
    now = now or timezone.now()
    records = {}
    for record in CrewAttendanceRecord.objects.filter(event=event).order_by('checkin'):
        records.setdefault(record.user_id, []).append(record)
    hours = {}
    for row in Hours.objects.filter(event=event, hours__gt=0):
        hours[row.user_id] = hours.get(row.user_id, 0) + row.hours
    closed = checkin.closes_at(event) <= now

    def state_of(person):
        theirs = records.get(person.pk, [])
        open_one = next((record for record in theirs if record.active), None)
        if open_one is not None:
            return 'here', open_one.checkin
        if theirs or person.pk in hours:
            return 'done', theirs[0].checkin if theirs else None
        return ('missed' if closed else 'waiting'), None

    found, seen = [], set()
    rows = [row for row in rows_of(event.positions, 'person') if row.person_id]
    signups = rows_of(event.signups, 'person')
    for who, items in (('chief', [row for row in rows if row.is_chief]), ('assigned', [row for row in rows if not row.is_chief]),
                       ('stagehand', list(signups))):
        for item in items:
            if item.person_id in seen:
                continue
            seen.add(item.person_id)
            state, since = state_of(item.person)
            found.append(Turnout(item.person, who, state, since, hours.get(item.person_id), item))
    walked = get_user_model().objects.filter(pk__in=[pk for pk in [*records, *hours] if pk not in seen])
    for person in walked:
        state, since = state_of(person)
        found.append(Turnout(person, 'walk-up', state, since, hours.get(person.pk)))
    return found


def open_chiefs(viewer, events):
    """The keys of the events' crew chiefs whose profile opens for ``viewer`` (``accounts.perms.open_profiles``), for a
    list that links their names. Load the events with ``positions__person``, and through ``with_2012``."""
    return open_profiles(viewer, [person for event in events for person in (
        *(lead.person for lead in event.chiefs), *(event.crew_chief.all() if isinstance(event, Event) else ()))])


def on_crew(user, event):
    """Who keeps the pull list: anyone on the crew, whoever can change the crew, and whoever can change what the client
    pays, since a rental of LNL's gear is priced from its pull list and has no crew."""
    return (user.has_perm('events.assign_positions', event) or user.has_perm('events.adjust_event_charges', event)
            or has_row(event.positions, person_id=user.pk))


@dataclass
class PullPlace:
    """The lines of a pull list kept in one place, or with no place said (``place`` None)."""
    place: object
    rows: list

    @property
    def pulled(self):
        return sum(1 for row in self.rows if row.pulled)

    @property
    def back(self):
        return sum(1 for row in self.rows if row.returned)


def still_out(event):
    """The lines of a rental of LNL's gear (a kind priced item by item) that went out and haven't come back. Empty on
    any other kind, whose pull list has no Back box."""
    if not event.kind.priced_by_gear:
        return []
    return [row for row in event.pull_list.all() if row.still_out]


def pull_list_by_place(event):
    """An event's pull list split by where each line is pulled from, so whoever is at the shelf sees only theirs.
    Places in name order, the lines with no place last."""
    places = {}
    for row in rows_of(event.pull_list, 'source'):
        places.setdefault(row.source, []).append(row)
    named = sorted((place for place in places if place is not None), key=lambda place: place.name.lower())
    return [PullPlace(place, places[place]) for place in [*named, *([None] if None in places else [])]]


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


def coming_to_check_in(user, now=None):
    """The events this person could check in to whose check-in opens in the coming week, for saying when the next
    opens."""
    now = now or timezone.now()
    soon = now + datetime.timedelta(days=7)
    found = Event2019.objects.filter(UNDER_WAY, kind__checkin_allowed=True).filter(
        Q(datetime_start__gt=now, datetime_start__lte=soon) | Q(occurrences__start__gt=now, occurrences__start__lte=soon)
    ).distinct().prefetch_related('occurrences')
    return [event for event in found if may_check_in(user, event)]


def current_check_in(user):
    """Their open check-in, or None. There is never more than one (``check_in``)."""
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
            user=user, event=event, position=event.positions.filter(person=user).first())


def categories_on(event):
    """What hours on an event can go under, in the categories' own order: what is booked on it, what its positions are
    for, and projection at a film, since one with no title yet may book no service. Check-out and typed hours both offer
    these."""
    # Each part is its own small subquery: joined together, positions times services made it take over a second on a
    # big event, once per row of its hours page.
    found = Q(pk__in=PositionArea.objects.filter(position__event=event).values('category'))
    if isinstance(event, Event2019):
        found |= Q(pk__in=ServiceInstance.objects.filter(event=event).values('service__category'))
    else:
        found |= Q(pk__in=[category.pk for category in event.categories])
    if event.is_film:
        found |= Q(is_projection=True)
    return Category.objects.filter(found)


def categories_for(record):
    """What someone checking out can file hours under: their own departments first, then the event's. Returns
    ``(categories, theirs)``."""
    theirs = list(areas_of(record.user, record.event))
    return theirs + [category for category in categories_on(record.event) if category not in theirs], theirs


def suggested_split(record, total):
    """``{category: hours}`` to fill the check-out form in with. Someone who covers one department did that; anyone else
    says for themselves."""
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
    they worked is for a crew chief or officer to correct, what they worked on is theirs to say."""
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
    wasn't themselves. Sent twice at once, as by a double tap, only the first counts."""
    with transaction.atomic():
        if CrewAttendanceRecord.objects.select_for_update().get(pk=record.pk).checkout is not None:
            return
        record.checkin = max(record.checkin, checkin.opens_at(record.event)) if record.event else record.checkin
        record.checkout, record.active = left_at, False
        record.save()
        for category, hours in split.items():
            if hours and record.event_id:  # an event deleted since they checked in takes no hours
                file_hours(record.event, record.user, category, hours, position=record.position,
                           typed_by=by if by != record.user else None)


def swipe_out(record):
    """Check out by ID card, where there is nobody to ask how the hours split: all to the person's own category when
    they have one, and otherwise to General, to correct later. Nor is there anybody to say that more than a day
    (``LONG_STAY``) is right, so that is left for them to answer (``leave_unanswered``). Returns whether they are out
    with their hours."""
    left = timezone.now()
    total = checkin.hours_between(max(record.checkin, checkin.opens_at(record.event)), left)
    if total > LONG_STAY:
        leave_unanswered(record, tell)
        return False
    _, theirs = categories_for(record)
    finish(record, left, {theirs[0] if len(theirs) == 1 else None: total})
    return True


def leave_unanswered(record, send):
    """Close a check-in with no check-out and no hours, and ask its owner when they left, with ``send`` (``tell`` or, in a
    job, ``tell_now``). Returns whether it was still open."""
    if not CrewAttendanceRecord.objects.filter(pk=record.pk, active=True).update(active=False, forgot=True):
        return False
    if record.event is not None:
        # Not crew news, and their hours hang on it: email when they asked for neither way
        send({record.user: ways(record.user) or ['email']}, "You didn't check out of %s" % record.event.event_name,
             'You checked in to "%s" and never checked out, so your hours are missing. When did you leave?\n\n%s%s' % (
                 record.event.event_name, get_host(), reverse('events:fix-checkout', args=[record.pk])))
    return True


def forgotten(event):
    """The check-ins to this event nobody checked out of, still waiting to hear when they left."""
    if not hasattr(event, 'crew_attendance'):
        return CrewAttendanceRecord.objects.none()
    return event.crew_attendance.filter(forgot=True, checkout__isnull=True).select_related('user')


def may_fix(user, record):
    """Who can say when someone left: themselves, the event's crew chiefs, and officers who can see the event."""
    return record.user_id == user.pk \
        or user.has_perm('events.edit_event_hours', record.event) and can_view(user, record.event)


def categories_to_share(user, event):
    """What someone can share their hours on an event between: their departments, the event's, and any their hours
    are in already."""
    found = [*areas_of(user, event), *categories_on(event),
             *(category for category in split_of(user, event) if category is not None)]
    return list(dict.fromkeys(found))


def _span(event, parts):
    """When the ``parts`` of an event someone signed up for start and end, or the event when they picked none."""
    if parts:
        return min(part.start for part in parts), max(part.end for part in parts)
    return event.datetime_start, event.datetime_end


def on_the_day(event, time, parts=()):
    """A time of day a stagehand picked, as a moment on ``event``: on whichever of the days of their ``parts``, or of the
    event, puts it nearest them, so 12:30 AM on a show that runs past midnight is the next morning."""
    start, end = (timezone.localtime(moment) for moment in _span(event, parts))
    # At least the day it starts: an old event or part can end before it starts
    days = [start.date() + datetime.timedelta(days=n) for n in range(max((end.date() - start.date()).days, 0) + 1)]

    def outside(moment):
        return max(start - moment, moment - end, datetime.timedelta(0))
    return min((timezone.make_aware(datetime.datetime.combine(day, time)) for day in days), key=outside)


def outside_the_event(event, moment, parts=()):
    """Whether a stagehand's time is before their ``parts``, or the event, start or after they end, to warn about, never
    refuse. An event with no times yet can't tell."""
    start, end = _span(event, parts)
    return not event.time_unknown and not start <= moment <= end


def can_sign_up(user, event):
    """Signing up as a stagehand says who to expect. It holds nobody to anything, and nobody needs it to turn up. It opens
    as soon as the person can see the event, and closes once it is over or called off. A kind with check-in off
    (``EventKind.checkin_allowed``) takes no sign-ups."""
    return (event.state in TO_COME and event.kind.checkin_allowed
            and checkin.last_end(event) > timezone.now() and may_check_in(user, event))
