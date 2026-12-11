"""Copying an event, or a whole group, to another date ("paste special"), once or as a series.

Copies start again: a new status, today's price list, the kind's usual visibility, no hours, reports, documents or bills.
What else comes along is ticked: times, other places, what is booked, positions (open, or with their people), files,
notes and occurrences. Everything moves by the same number of days and keeps its time of day, so a 7 PM show stays at 7 PM
across a clock change.
"""
import datetime
import os
from dataclasses import dataclass, field

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from events import crew, pricing
from events.models import (BaseEvent, Event2019, EventAttachment, EventGroup, EventLocation, EventOccurrence,
                           EventArbitrary, ExtraInstance, Position, Pricelist, Rental, ServiceAnswer, ServiceInstance,
                           ServicePrice)
from events.states import State
from events.workflow import move

#: The same weekday next year.
YEAR = datetime.timedelta(weeks=52)
#: The most copies one go can make.
MOST = 30

OPEN, WITH_PEOPLE = 'open', 'people'


@dataclass
class What:
    """What to copy besides the event's name, kind, clients and description."""
    times: bool = True
    places: bool = True
    lines: bool = True
    positions: str = OPEN  # '', OPEN or WITH_PEOPLE
    files: bool = False
    notes: bool = True
    occurrences: bool = True
    starts_as: str = State.REQUESTED
    ip: str = '0.0.0.0'  # where the person copying is
    people: dict = field(default_factory=dict)  # who was given a position on which copies, to tell them once


def shifted(moment, days):
    """A time moved by whole days, keeping its time of day."""
    if moment is None:
        return None
    local = timezone.localtime(moment)
    return timezone.make_aware(datetime.datetime.combine(local.date() + datetime.timedelta(days=days),
                                                         local.time().replace(tzinfo=None)))


def first_day(about):
    """The day an event or a group starts on."""
    start = about.datetime_start if isinstance(about, BaseEvent) else \
        events_to_copy(about).values_list('datetime_start', flat=True).first()
    return timezone.localtime(start).date() if start else None


def events_to_copy(group):
    """A group's events that still mean something. Cancelled and declined ones stay behind."""
    return Event2019.objects.filter(group=group).exclude(state__in=(State.CANCELLED, State.DECLINED)) \
        .order_by('datetime_start')


def default_pricelist():
    return Pricelist.objects.filter(is_default_pricelist=True).first() or Pricelist.objects.order_by('pk').last()


def copy_event(event, days, what, user, name=None, location=None, group=None, rescheduled=False, positions_from=None):
    """One copy of an event, ``days`` later. ``group`` puts it in that group, and ``positions_from`` maps the old group's
    positions to the new one's."""
    with transaction.atomic():
        copy = Event2019(
            event_name=name or event.event_name, description=event.description, kind=event.kind, subtype=event.subtype,
            contact=event.contact, billing_org=event.billing_org, lnl_own=event.lnl_own, location=location or _home(event),
            lnl_contact=event.lnl_contact if rescheduled else event.kind.default_lnl_contact() or event.lnl_contact,
            program=event.program, submitted_by=user, submitted_ip=what.ip,
            datetime_start=shifted(event.datetime_start, days), datetime_end=shifted(event.datetime_end, days),
            datetime_setup_complete=shifted(event.datetime_setup_complete, days) if what.times else None,
            time_unknown=event.time_unknown or not what.times, send_survey=event.send_survey,
            is_sga_funded=event.is_sga_funded, uses_new_discounts=True, pricelist=default_pricelist(),
            copied_from=event, rescheduled=rescheduled)
        if what.starts_as in (State.EXPECTED, State.REQUESTED):
            copy.state = what.starts_as
        if what.notes:
            copy.internal_notes = event.internal_notes
        copy.save()
        copy.org.set(event.org.all())
        if what.places:
            EventLocation.objects.bulk_create(
                EventLocation(event=copy, location=place.location, role=place.role, active=False)
                for place in event.places.exclude(role__purpose='main'))
        parts = {}
        if what.occurrences and what.times:
            for part in event.occurrences.all():
                parts[part.pk] = EventOccurrence.objects.create(
                    event=copy, name=part.name, start=shifted(part.start, days), end=shifted(part.end, days),
                    location=part.location, display_on_cal=part.display_on_cal)
        if what.lines:
            _copy_lines(event, copy)
        if what.positions:
            _copy_positions(event, copy, days, what, parts, positions_from or {})
        if what.files:
            _copy_files(event, copy)
        if group is not None:
            from events.groups import join
            join(copy, group, user)
        else:
            from finance.billing import sync_lnl_own
            sync_lnl_own(copy, user)
        pricing.apply_automatic_discounts(copy)
        if what.starts_as == State.CONFIRMED:
            move(copy, State.CONFIRMED, user, note='Copied from %s.' % event, quiet=True)
    return copy


def _home(event):
    """Where an event is without its rain plan."""
    main = event.places.filter(role__purpose='main').select_related('location').first()
    rain = event.places.filter(role__purpose='rain', active=True).exists()
    return main.location if main and rain else event.location


def _copy_lines(event, copy):
    """What is booked, at today's prices: services with what was asked for, extras, rentals, one-offs, and the fees and
    discounts someone ticked. The discounts an event earns by what it books are worked out again."""
    for line in event.serviceinstance_set.all():
        new = ServiceInstance.objects.create(event=copy, service=line.service, detail=line.detail, order=line.order)
        ServiceAnswer.objects.bulk_create(
            ServiceAnswer(line=new, prompt=answer.prompt, text=answer.text) for answer in line.answers.all())
    for line in event.extrainstance_set.all():
        ExtraInstance.objects.create(event=copy, extra=line.extra, quant=line.quant, order=line.order)
    for rental in event.rentals.all():
        Rental.objects.create(event=copy, name=rental.name, cost=rental.cost, quantity=rental.quantity,
                              rental_fee_applied=rental.rental_fee_applied, vendor=rental.vendor)
    for oneoff in event.arbitraryfees.all():
        EventArbitrary.objects.create(event=copy, key_name=oneoff.key_name, key_value=oneoff.key_value,
                                      key_quantity=oneoff.key_quantity)
    copy.applied_fees.add(*event.applied_fees.all())
    copy.applied_discounts.add(*[row.discount for row in event.discount_rows.filter(automatic=False)])


def _copy_positions(event, copy, days, what, parts, positions_from):
    """Its positions, open or with their people. Someone who shouldn't have the role any more, because they aren't active
    or their training ran out, leaves it open."""
    for position in event.positions.select_related('role', 'person').prefetch_related('occurrences'):
        if not position.role.active:
            continue
        person = position.person if what.positions == WITH_PEOPLE else None
        if person is not None and (not person.is_active or crew.assignment_cautions(position.role, person)):
            person = None
        new = Position(event=copy, role=position.role, person=person, note=position.note,
                       call_time=shifted(position.call_time, days) if what.times else None,
                       from_group=positions_from.get(position.from_group_id))
        new.told_with_group = True  # each person is told once about all their copies
        new.save()
        new.occurrences.set([parts[part.pk] for part in position.occurrences.all() if part.pk in parts])
        if person is not None:
            what.people.setdefault(person, []).append((position.role, copy))


def _copy_files(event, copy):
    """Copies of its files, so deleting one event's leaves the other's, and of its patch and pull list. Photos stay with
    the event they are of."""
    for row in event.patch.all():
        row.pk, row.event = None, copy
        row.save()
    for row in event.pull_list.all():
        row.pk, row.event, row.pulled = None, copy, False
        row.save()
    for attachment in event.attachments.exclude(type__is_photo=True):
        try:
            contents = None
            if attachment.attachment:
                with attachment.attachment.open('rb') as stored:
                    contents = ContentFile(stored.read(), name=os.path.basename(attachment.file_name))
        except FileNotFoundError:
            continue  # the row outlived its file
        new = EventAttachment.objects.create(
            event=copy, attachment=contents, link=attachment.link, note=attachment.note, type=attachment.type,
            externally_uploaded=attachment.externally_uploaded, uploaded_by=attachment.uploaded_by)
        new.for_service.set(attachment.for_service.all())


def copy_group(group, days, what, user, name):
    """A copy of a group and its events, ``days`` later."""
    with transaction.atomic():
        copy = EventGroup.objects.create(name=name, program=group.program, payer=group.payer, lnl_own=group.lnl_own,
                                         location=group.location, notes=group.notes if what.notes else '')
        positions = {}
        if what.positions:
            for position in group.positions.select_related('role', 'person'):
                person = position.person if what.positions == WITH_PEOPLE else None
                if not position.role.active:
                    continue
                if person is not None and (not person.is_active or crew.assignment_cautions(position.role, person)):
                    person = None
                new = Position(group=copy, role=position.role, person=person, note=position.note)
                new.told_with_group = True
                new.save()
                positions[position.pk] = new
        events = [copy_event(event, days, what, user, group=copy, positions_from=positions)
                  for event in events_to_copy(group)]
    return copy, events


def series(first, every_days, times):
    """How many days after the first copy each one in a series falls."""
    return [first + every_days * number for number in range(max(1, min(times, MOST)))]


def not_on_the_list(event):
    """The booked services today's price list has no price for, so they are at their own base price: the names."""
    priced = ServicePrice.objects.filter(pricelist=event.pricelist_id).values('service')
    return [str(line.service) for line in event.serviceinstance_set.exclude(service__in=priced).select_related('service')]


def tell(people):
    """Tell each person once about the positions they were given on copies."""
    from django.urls import reverse
    from emails.generators import DefaultLNLEmailGenerator
    from events.models import get_host
    from events.signals import ways_to_tell
    from slack.api import lookup_user, slack_post

    for person, given in people.items():
        wants = ways_to_tell(person)
        lines = ['%s for %s, %s: %s%s' % (role, event.event_name, event.datetime_nice, get_host(),
                                          reverse('events:detail', args=[event.pk]))
                 for role, event in given if not event.is_test]
        if not lines:
            continue
        words = 'You have been put down for:\n\n' + '\n'.join('- ' + line for line in lines)
        if 'email' in wants and person.email:
            DefaultLNLEmailGenerator(subject='You have a position on %d event%s' % (
                len(lines), '' if len(lines) == 1 else 's'), to_emails=[person.email], body=words).send()
        if 'slack' in wants:
            slack_user = lookup_user(person.email)
            if slack_user:
                slack_post(slack_user, text=words)
