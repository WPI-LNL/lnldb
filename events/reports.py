"""Crew chief reports: who owes one, the drafts they save, and crew notes.

Every crew chief of an event whose kind asks for reports owes one of their own, however many departments they led. A crew
chief who was put on a whole group, and is still its crew chief, owes one report for the group instead of one per event,
also where they are down for something else on one of its events. Anyone else on the crew can
leave a note, which is never owed. A report can be written at any time and never locks. A draft counts as not written.
"""
import datetime
from collections import defaultdict
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from events.models import (BaseEvent, CCReport, CrewAttendanceRecord, EventGroup, Position, PositionArea, has_row,
                           rows_of)
from events.states import OFF, OVER
from events.visibility import can_view
from helpers.challenges import Role


@dataclass
class Duty:
    """One report somebody is down to write, for an event or for a group (the other is None)."""
    person: object
    event: object
    group: object
    ended: datetime.datetime
    written: bool = False

    @property
    def about(self):
        return self.event or self.group

    @property
    def url(self):
        """Where its author writes it."""
        return write_url(event=self.event, group=self.group)


def write_url(event=None, group=None):
    """The page where someone writes their own report on an event, or on a whole group."""
    return reverse('my:report', args=[event.pk]) if event is not None else reverse('my:group-report', args=[group.pk])


def writes_for_group(position):
    """Whether this crew chief's report is the group's: they were put on the group and neither has changed since."""
    above = position.from_group
    return above is not None and above.person_id == position.person_id and above.group_id == position.event.group_id


def duties(over=True, **which):
    """The reports owed or written, as ``Duty`` rows, oldest event first. ``which`` filters the crew chief rows, such as
    ``person=user`` or ``event__group=group``. Only events that are over count, unless ``over`` is false. A group counts
    as over once none of its events are still to come. A duty's event comes with only the columns read here, and reads
    any other from the database when asked: ``missing`` swaps in the whole event."""
    # With ten years of crew chiefs, building the whole person, event and group row of every one took three times as
    # long as the rest. Each person is read once below, however many events they led.
    chiefs = Position.objects.filter(tier=Position.CHIEF, person__isnull=False, event__kind__needs_cc_report=True, **which) \
        .exclude(event__state__in=OFF).exclude(event__costs_billed=True) \
        .select_related('event', 'from_group').order_by('event__datetime_end', 'pk') \
        .only('person', 'event__group', 'event__state', 'event__datetime_end', 'from_group__person', 'from_group__group')
    found, groups = {}, {}
    chiefs = list(chiefs)
    for_group = {(position.event_id, position.person_id) for position in chiefs if writes_for_group(position)}
    for position in chiefs:
        event = position.event
        if (event.pk, position.person_id) in for_group:
            key = ('group', event.group_id, position.person_id)
            groups.setdefault(event.group_id, None)
        elif over and event.state not in OVER:
            continue
        else:
            key = ('event', event.pk, position.person_id)
        if key not in found:
            found[key] = Duty(None, event if key[0] == 'event' else None, None, event.datetime_end)
        found[key].ended = max(found[key].ended, event.datetime_end)
    if groups:
        groups = {group.pk: group for group in EventGroup.objects.filter(pk__in=groups).select_related('program')}
        ahead = set(BaseEvent.objects.filter(group__in=groups, kind__needs_cc_report=True).exclude(
            state__in=(*OVER, *OFF)).values_list('group', flat=True)) if over else set()
        for key in [key for key in found if key[0] == 'group']:
            if key[1] in ahead:
                del found[key]
            else:
                found[key].group = groups[key[1]]
    people = get_user_model().objects.in_bulk({key[2] for key in found})
    handed_in = CCReport.objects.filter(draft=False, crew_chief__in=list(people))
    done = {('group', group, person) if group else ('event', event, person)
            for event, group, person in handed_in.values_list('event', 'group', 'crew_chief')}
    for key, duty in found.items():
        duty.person, duty.written = people[key[2]], key in done
    return sorted(found.values(), key=lambda duty: duty.ended)


def missing(over=True, **which):
    """The reports still to come, each with its whole event and its kind, not the half of it that came with the
    position."""
    owed = [duty for duty in duties(over, **which) if not duty.written]
    whole = BaseEvent.objects.select_related('kind').in_bulk([duty.event.pk for duty in owed if duty.event])
    for duty in owed:
        if duty.event:
            duty.event = whole[duty.event.pk]
    return owed


#: What ``missing_on`` reads.
WHO_OWES = ('positions__person', 'positions__from_group', 'ccreport_set')


def missing_on(event):
    """The crew chiefs on one event who still owe it a report, as a list with one row for each person. Chiefs who write
    for the whole group are left out: ``missing(event__group=...)`` has those. A list of events prefetches ``WHO_OWES`` to
    ask about all of them."""
    if not event.kind.needs_cc_report:
        return []
    chiefs = [position for position in rows_of(event.positions, 'person', 'from_group')
              if position.is_chief and position.person_id]
    seen = {report.crew_chief_id for report in event.ccreport_set.all() if not report.draft}
    seen |= {position.person_id for position in chiefs if event.group_id and writes_for_group(position)}
    owing = []
    for position in chiefs:
        if position.person_id not in seen:
            seen.add(position.person_id)
            owing.append(position)
    return owing


def is_chief(user, about):
    """Whether someone is a crew chief on this event or group, so a report on it is theirs to write."""
    return has_row(about.positions, person_id=user.pk, tier=Position.CHIEF)


def shame():
    """The Hall of Shame: active members who were crew chief of something that is over, the most reports missing first, as
    dictionaries of ``person``, ``led``, ``missing`` and ``percent``. A report written for a whole group counts once."""
    people = {}
    for duty in duties(person__groups__roles__role=Role.ACTIVE, person__is_active=True):
        row = people.setdefault(duty.person.pk, {'person': duty.person, 'led': 0, 'missing': 0})
        row['led'] += 1
        row['missing'] += not duty.written
    for row in people.values():
        row['percent'] = round(100 * row['missing'] / row['led'])
    return sorted(people.values(), key=lambda row: (-row['missing'], -row['percent'], str(row['person'])))


# --- Writing --------------------------------------------------------------------------------------------------------

def mine(user, event=None, group=None):
    """Someone's own report on an event or group, draft or not, or a new one that isn't saved yet."""
    return CCReport.objects.filter(event=event, group=group, crew_chief=user).order_by('draft', 'pk').first() \
        or CCReport(event=event, group=group, crew_chief=user, draft=True)


def readable(user, found):
    """Of some handed-in reports, those this person may read: a group's only by its author or someone who sees every
    event in the group, since its text can be about any of them."""
    from events.groups import sees_all
    whole = {}
    for report in found:
        if report.group_id and report.crew_chief_id != user.pk and report.group_id not in whole:
            whole[report.group_id] = sees_all(user, report.group)
    return [report for report in found if not report.group_id or report.crew_chief_id == user.pk or whole[report.group_id]]


def with_departments(found):
    """These reports as a list, each knowing what its author was crew chief of (``CCReport.departments``), asked of the
    database once for all of them and not once for each."""
    found = list(found)
    led = defaultdict(dict)
    events = {report.event_id for report in found if report.event_id}
    if events:
        for area in PositionArea.objects.filter(position__event__in=events, position__tier=Position.CHIEF,
                                                position__person__isnull=False).select_related('category', 'position'):
            led[area.position.event_id, area.position.person_id][str(area.category)] = True
    for report in found:
        report.loaded_departments = ', '.join(led[report.event_id, report.crew_chief_id])
    return found


def save_draft(user, text, event=None, group=None):
    """Keep what has been written so far. Does nothing to a report that was handed in, which changes only when its author
    saves it. The account is locked so two saves at once can't make two drafts."""
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        report = mine(user, event, group)
        if report.draft and (report.pk or text.strip()):
            report.report = text
            report.save()
    return report


def hand_in(report):
    """A draft becomes the report, dated now."""
    if report.draft:
        report.draft, report.created_on = False, timezone.now()


def adds_for_others(user, event):
    """Officers add anyone's report, on the events they can see."""
    return user.has_perm('events.add_event_report') and can_view(user, event)


def may_note(user, event):
    """Crew notes are for whoever was on the crew, named on it, checked in or with hours, and for officers."""
    return adds_for_others(user, event) \
        or has_row(event.positions, person_id=user.pk) or has_row(event.hours, user_id=user.pk) \
        or CrewAttendanceRecord.objects.filter(event=event.pk, user=user).exists()
