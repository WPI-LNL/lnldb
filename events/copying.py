"""Copying an event, or a whole group, to another date ("paste special"), once or as a series.

Copies start again: a new status, today's price list, no hours, reports, documents or bills. A copy counts as what the
original was set to count as (``category_override``), keeps its picture, and a copied charge is announced with
``charge_copied``. Whoever can choose who sees an event chooses for the copy: the kind's usual, or anything else. The
choice starts at the original's when an officer had hidden it, and that is what the copy gets from anyone who can't
choose, so copying a surprise can't give it away by accident.
What else comes along is ticked: times, other places, what is booked, positions (open, or with their people), files,
notes and occurrences. Everything moves by the same number of days and keeps its time of day, so a 7 PM show stays at 7 PM
across a clock change.
"""
import datetime
import os
from dataclasses import dataclass, field

from django.core.files.base import ContentFile
from django.db import transaction
from django.dispatch import Signal
from django.utils import timezone

from events import crew
from events.making import prepare, settle
from events.models import (BaseEvent, Event2019, EventAttachment, EventGroup, EventLocation, EventOccurrence,
                           EventArbitrary, ExtraInstance, LocationRole, Position, PositionArea, PullItem, Rental,
                           ServiceAnswer, ServiceInstance, ServicePrice)
from events.progress import plural
from events.states import OFF, State
from events.tell import link_to, tell as send
from events.visibility import is_hidden
from events.workflow import move

#: Sent with ``original`` and ``copy`` for each sub-rental and one-off charge copied, so an app that keeps something about a
#: charge (analytics: what it was for) can keep it for the copy. Events never imports such an app.
charge_copied = Signal()
#: The same weekday next year. Unused: the Duplicate form works out its own 52 weeks (``forms.CopyForm``).
YEAR = datetime.timedelta(weeks=52)
#: The most copies one go can make.
MOST = 30

OPEN, WITH_PEOPLE = 'open', 'people'
#: Who can see a copy, besides the visibilities themselves: hidden the way an officer hid the original and otherwise the
#: usual, or the usual whatever the original was.
AS_IT_WAS, USUAL = 'as-it-was', ''


@dataclass
class What:
    """What to copy besides what every copy gets: the event's name, description, kind, requester, clients, payer and
    program."""
    times: bool = True
    places: bool = True
    lines: bool = True
    positions: str = OPEN  # '', OPEN or WITH_PEOPLE
    files: bool = False
    notes: bool = True
    occurrences: bool = True
    starts_as: str = State.REQUESTED
    visibility: str = AS_IT_WAS  # or USUAL, or one of events.visibility.Visibility
    ip: str = '0.0.0.0'  # where the person copying is
    people: dict = field(default_factory=dict)  # who was given a position on which copies, to tell them once


def shifted(moment, days):
    """A time moved by whole days, keeping its time of day."""
    if moment is None:
        return None
    local = timezone.localtime(moment)
    return timezone.make_aware(datetime.datetime.combine(local.date() + datetime.timedelta(days=days),
                                                         local.time().replace(tzinfo=None)))


def hidden_by_hand(event):
    """How an officer hid this event, or ``USUAL`` if nobody did."""
    return event.visibility if event.visibility_by_hand and is_hidden(event) else USUAL


def first_day(about):
    """The day an event or a group starts on."""
    start = about.datetime_start if isinstance(about, BaseEvent) else \
        events_to_copy(about).values_list('datetime_start', flat=True).first()
    return timezone.localtime(start).date() if start else None


def events_to_copy(group):
    """A group's events that still mean something. Canceled and declined ones stay behind."""
    return Event2019.objects.filter(group=group).exclude(state__in=OFF) \
        .order_by('datetime_start')


def copy_event(event, days, what, user, name=None, location=None, group=None, rescheduled=False, positions_from=None):
    """One copy of an event, ``days`` later. ``group`` puts it in that group, and ``positions_from`` maps the old group's
    positions to the new one's."""
    with transaction.atomic():
        copy = Event2019(
            event_name=name or event.event_name, description=event.description, kind=event.kind, subtype=event.subtype,
            contact=event.contact, billing_org=event.billing_org, lnl_own=event.lnl_own, location=location or home_of(event),
            lnl_contact=event.lnl_contact if rescheduled else event.kind.default_lnl_contact() or event.lnl_contact,
            program=event.program,
            datetime_start=shifted(event.datetime_start, days), datetime_end=shifted(event.datetime_end, days),
            datetime_setup_complete=shifted(event.datetime_setup_complete, days) if what.times else None,
            time_unknown=event.time_unknown or not what.times, send_survey=event.send_survey,
            is_sga_funded=event.is_sga_funded, copied_from=event, rescheduled=rescheduled,
            # Posted for stagehands only when the crew is copied too
            wants_stagehands=event.wants_stagehands and bool(what.positions),
            stagehands_wanted=event.stagehands_wanted if what.positions else None,
            # A copy is the same arrangement with the same client, so it counts as the same thing.
            category_override=event.category_override, category_reason=event.category_reason)
        prepare(copy, user, what.ip)
        visibility = hidden_by_hand(event) if what.visibility == AS_IT_WAS else what.visibility
        if visibility:
            copy.set_visibility(visibility)
        if what.starts_as in (State.EXPECTED, State.REQUESTED):
            copy.state = what.starts_as
        if what.notes:
            copy.internal_notes = event.internal_notes
        copy.save()
        copy.org.set(event.org.all())
        if what.places:
            EventLocation.objects.bulk_create(
                EventLocation(event=copy, location=place.location, role=place.role, active=False)
                for place in event.places.exclude(role__purpose=LocationRole.Purpose.MAIN))
        parts = {}
        if what.occurrences and what.times:
            for part in event.occurrences.all():
                parts[part.pk] = EventOccurrence.objects.create(
                    event=copy, name=part.name, start=shifted(part.start, days), end=shifted(part.end, days),
                    location=part.location, display_on_cal=part.display_on_cal)
        if what.lines:
            _copy_lines(event, copy)
        if what.positions:
            # A copy joining the original's group takes the group's crew from it, so only the event's own rows come
            _copy_positions(event, copy, days, what, parts, positions_from or {},
                            own_only=group is not None and positions_from is None)
        if what.files or what.lines and event.kind.priced_by_gear:  # a rental's pull list is what is booked on it
            copy_pull_list(event, copy)
        if what.files:
            _copy_files(event, event=copy)
        # In a copied group, its crew is what the original event had, so someone taken off one night stays off its copy
        copy_picture(event, copy)
        settle(copy, user, group, take_crew=positions_from is None)
        if what.starts_as == State.CONFIRMED:
            move(copy, State.CONFIRMED, user, note='Copied from %s.' % event, quiet=True)
    return copy


def home_of(event):
    """Where an event is without its rain plan."""
    main = event.places.filter(role__purpose=LocationRole.Purpose.MAIN).select_related('location').first()
    rain = event.places.filter(role__purpose=LocationRole.Purpose.RAIN, active=True).exists()
    return main.location if main and rain else event.location


def _copy_lines(event, copy):
    """What is booked, at today's prices: services with what was asked for, extras, sub-rentals, one-offs, and the fees and
    discounts someone ticked. The discounts an event earns by what it books are worked out again."""
    for line in event.serviceinstance_set.select_related('service').prefetch_related('answers'):
        new = ServiceInstance.objects.create(event=copy, service=line.service, detail=line.detail, order=line.order)
        ServiceAnswer.objects.bulk_create(
            ServiceAnswer(line=new, prompt=answer.prompt, text=answer.text) for answer in line.answers.all())
    for line in event.extrainstance_set.all():
        ExtraInstance.objects.create(event=copy, extra=line.extra, quant=line.quant, order=line.order)
    for rental in event.rentals.all():
        new = Rental.objects.create(event=copy, name=rental.name, cost=rental.cost, quantity=rental.quantity,
                                    rental_fee_applied=rental.rental_fee_applied)
        charge_copied.send(sender=Rental, original=rental, copy=new)
    for oneoff in event.arbitraryfees.all():
        new = EventArbitrary.objects.create(event=copy, key_name=oneoff.key_name, key_value=oneoff.key_value,
                                            key_quantity=oneoff.key_quantity)
        charge_copied.send(sender=EventArbitrary, original=oneoff, copy=new)
    copy.applied_fees.add(*event.applied_fees.all())
    copy.applied_discounts.add(*[row.discount for row in event.discount_rows.filter(automatic=False)])


def _copy_crew_row(position, person, **where):
    """A copy of a crew row, for ``person`` or wanted: its tier, role, department and lead tick. The row comes with its
    ``areas__category`` loaded. Each row is saved by itself, never in bulk: saving it is what puts it in the event's
    history and reminds a new crew chief to ask for a temp ID."""
    new = Position(tier=position.tier, person=person, role=position.role, **where)
    new.told_with_group = True  # each person is told once about all their copies
    new.save()
    area = next(iter(position.areas.all()), None)
    if area is not None:  # a new row has no other department to take away first, as crew.copy_area does
        PositionArea.objects.create(position=new, category=area.category, is_lead=area.is_lead)
    return new


def _kept_people(positions, what):
    """Who a copy keeps, by crew row: the row's person, or None for a wanted row, for a copy made with open rows, and for
    someone who can't have the job any more (their account is off, or a crew chief who is no longer an active member,
    alumni or an officer). Who can still be a chief is asked once for all the rows."""
    if what.positions != WITH_PEOPLE:
        return {position.pk: None for position in positions}
    people = {position.pk: position.person for position in positions if position.person_id and position.person.is_active}
    chiefs = crew.who_may_be_chief(position.person_id for position in positions
                                   if position.is_chief and position.pk in people)
    return {position.pk: people.get(position.pk) if not position.is_chief or position.person_id in chiefs else None
            for position in positions}


def _copy_positions(event, copy, days, what, parts, positions_from, own_only=False):
    """Its crew, wanted or with their people. ``own_only`` leaves out the rows that came from its group."""
    positions = event.positions.select_related('person').prefetch_related('occurrences', 'areas__category')
    positions = list(positions.filter(from_group__isnull=True) if own_only else positions)
    people = _kept_people(positions, what)
    for position in positions:
        person = people[position.pk]
        new = _copy_crew_row(position, person, event=copy,
                             call_time=shifted(position.call_time, days) if what.times else None,
                             from_group=positions_from.get(position.from_group_id))
        called_for = [parts[part.pk] for part in position.occurrences.all() if part.pk in parts]
        if called_for:  # setting none would only ask what the new row is called for
            new.occurrences.add(*called_for)
        if person is not None:
            what.people.setdefault(person, []).append((position.job, copy))


def _stored(attachment):
    """An attachment's file read into a new one of the same name, or None for one that is only a link."""
    if not attachment.attachment:
        return None
    with attachment.attachment.open('rb') as stored:
        return ContentFile(stored.read(), name=os.path.basename(attachment.file_name))


def copy_picture(source, copy):
    """A copy of an event's or a group's picture, for its call cards and slides, so deleting one's leaves the other's.
    Always copied: last year's picture is the usual start for this year's."""
    if not getattr(source, 'picture', None):
        return
    try:
        with source.picture.open('rb') as stored:
            copy.picture.save(os.path.basename(source.picture.name), ContentFile(stored.read()), save=True)
    except FileNotFoundError:
        pass  # the row outlived its file


def _copy_files(source, **into):
    """Copies of an event's or a group's files, so deleting one's leaves the other's. ``into`` is ``event=`` or
    ``group=`` the copy."""
    for attachment in source.attachments.all():
        try:
            contents = _stored(attachment)
        except FileNotFoundError:
            continue  # the row outlived its file
        new = EventAttachment.objects.create(
            **into, attachment=contents, link=attachment.link, note=attachment.note,
            externally_uploaded=attachment.externally_uploaded, uploaded_by=attachment.uploaded_by)
        new.for_service.set(attachment.for_service.all())


def copy_pull_list(source, event, may_price=True):
    """Add another event's pull list to this one's, unticked, after any lines it has. Returns how many lines came.

    Prices come along only to an event priced item by item, and how many weeks or days is worked out again from the
    new event's dates. ``may_price`` is False for someone who may not change what the client pays: the lines come
    without prices."""
    priced = event.kind.priced_by_gear and may_price
    rows = list(source.pull_list.all())
    for row in rows:
        row.pk, row.event, row.pulled, row.returned, row.periods = None, event, False, False, None
        if not priced:
            row.unit_price = None
    PullItem.objects.bulk_create(rows)
    return len(rows)


def copy_group(group, days, what, user, name):
    """A copy of a group and its events, ``days`` later."""
    with transaction.atomic():
        copy = EventGroup.objects.create(name=name, program=group.program, payer=group.payer, lnl_own=group.lnl_own,
                                         one_survey=group.one_survey,
                                         location=group.location, notes=group.notes if what.notes else '')
        copy_picture(group, copy)
        if what.files:  # the group's own files and pull list, unticked
            _copy_files(group, group=copy)
            rows = list(group.pull_list.all())
            for row in rows:
                row.pk, row.group, row.pulled, row.returned = None, copy, False, False
            PullItem.objects.bulk_create(rows)
        positions = {}
        if what.positions:
            rows = list(group.positions.select_related('person').prefetch_related('areas__category'))
            people = _kept_people(rows, what)
            for position in rows:
                positions[position.pk] = _copy_crew_row(position, people[position.pk], group=copy)
        events = [copy_event(event, days, what, user, group=copy, positions_from=positions)
                  for event in events_to_copy(group)]
    return copy, events


def series(first, every_days, times):
    """How many days after the original each copy in a series falls: the first ``first`` days after it, then one every
    ``every_days``, ``times`` of them and never more than ``MOST``."""
    return [first + every_days * number for number in range(max(1, min(times, MOST)))]


def not_on_the_list(event):
    """The booked services today's price list has no price for, so they are at their own base price: the names."""
    priced = ServicePrice.objects.filter(pricelist=event.pricelist_id).values('service')
    return [str(line.service) for line in event.serviceinstance_set.exclude(service__in=priced).select_related('service')]


def tell(people):
    """Tell each person once about the positions they were given on copies."""
    for person, given in people.items():
        lines = ['- %s for %s, %s: %s' % (role, event.event_name, event.datetime_short, link_to(event))
                 for role, event in given if not event.is_test]
        if lines:
            send([person], 'You have a position on %s' % plural(len(lines), 'event'),
                 'You have been put down for:\n\n' + '\n'.join(lines))
