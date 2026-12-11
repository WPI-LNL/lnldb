"""Crew chief reports: who owes one, the drafts they save, crew notes, and what was written last time.

Every lead (crew chief) on an event whose kind asks for reports owes one of their own. A lead who was put on a whole
group, and is still the lead there, owes one report for the group instead of one per event. Anyone else on the crew can
leave a note, which is never owed. A report can be written at any time and never locks. A draft counts as not written.
"""
import datetime
import re
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from events.models import BaseEvent, CCReport, CrewAttendanceRecord, EventGroup, Position
from events.states import State

#: The statuses of an event that is over, so its reports are due.
OVER = (State.HAPPENED, State.REVIEWED, State.CLOSED)
#: The shortest report that can be handed in.
SHORTEST = 20
#: Reminders go this many days after the event.
REMIND_AFTER = (1, 8, 15, 22)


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
    return reverse('my:report', args=[event.pk]) if event is not None else reverse('my:group-report', args=[group.pk])


def writes_for_group(position):
    """Whether this lead's report is the group's: they were put on the group and neither has changed since."""
    above = position.from_group
    return above is not None and above.person_id == position.person_id and above.group_id == position.event.group_id


def duties(over=True, **which):
    """The reports owed or written, as ``Duty`` rows, oldest event first. ``which`` filters the lead positions, such as
    ``person=user`` or ``event__group=group``. Only events that are over count, unless ``over`` is false. A group counts
    as over once none of its events are still to come."""
    leads = Position.objects.filter(role__is_lead=True, person__isnull=False, event__kind__needs_cc_report=True, **which) \
        .exclude(event__state__in=(State.CANCELLED, State.DECLINED)).exclude(event__costs_billed=True) \
        .select_related('person', 'event', 'from_group').order_by('event__datetime_end')
    found, groups = {}, {}
    for position in leads:
        event = position.event
        if writes_for_group(position):
            key = ('group', event.group_id, position.person_id)
            groups.setdefault(event.group_id, None)
        elif over and event.state not in OVER:
            continue
        else:
            key = ('event', event.pk, position.person_id)
        if key not in found:
            found[key] = Duty(position.person, event if key[0] == 'event' else None, None, event.datetime_end)
        found[key].ended = max(found[key].ended, event.datetime_end)
    # The whole event, not the half of it that came with the position
    whole = BaseEvent.objects.in_bulk([key[1] for key in found if key[0] == 'event'])
    for key, duty in found.items():
        if key[0] == 'event':
            duty.event = whole[key[1]]
    if groups:
        groups = {group.pk: group for group in EventGroup.objects.filter(pk__in=groups)}
        ahead = set(BaseEvent.objects.filter(group__in=groups, kind__needs_cc_report=True).exclude(
            state__in=(*OVER, State.CANCELLED, State.DECLINED)).values_list('group', flat=True)) if over else set()
        for key in [key for key in found if key[0] == 'group']:
            if key[1] in ahead:
                del found[key]
            else:
                found[key].group = groups[key[1]]
    handed_in = CCReport.objects.filter(draft=False, crew_chief__in={duty.person.pk for duty in found.values()})
    done = {('group', group, person) if group else ('event', event, person)
            for event, group, person in handed_in.values_list('event', 'group', 'crew_chief')}
    for key, duty in found.items():
        duty.written = key in done
    return sorted(found.values(), key=lambda duty: duty.ended)


def missing(over=True, **which):
    """The reports still to come."""
    return [duty for duty in duties(over, **which) if not duty.written]


def missing_on(event):
    """The lead positions on one event whose person still owes it a report. Leads who write for the whole group are left
    out: ``missing(event__group=...)`` has those."""
    if not event.kind.needs_cc_report:
        return event.positions.none()
    chiefs = event.positions.filter(role__is_lead=True, person__isnull=False).exclude(
        person__in=event.ccreport_set.filter(draft=False).values('crew_chief')).select_related('person')
    if event.group_id is None:
        return chiefs
    return chiefs.exclude(pk__in=event.positions.filter(from_group__group=event.group_id,
                                                        from_group__person=F('person')).values('pk'))


def leads(user, about):
    """Whether someone is a lead on this event or group, so a report on it is theirs to write."""
    return about.positions.filter(person=user, role__is_lead=True).exists()


def shame():
    """The Hall of Shame: active members who led something that is over, the worst first, as dictionaries of ``person``,
    ``led``, ``missing`` and ``percent``. A report written for a whole group counts once."""
    people = {}
    for duty in duties(person__groups__name='Active'):
        row = people.setdefault(duty.person.pk, {'person': duty.person, 'led': 0, 'missing': 0})
        row['led'] += 1
        row['missing'] += not duty.written
    for row in people.values():
        row['percent'] = round(100 * row['missing'] / row['led'])
    return sorted(people.values(), key=lambda row: (-row['percent'], -row['missing'], str(row['person'])))


# --- Writing --------------------------------------------------------------------------------------------------------

def mine(user, event=None, group=None):
    """Someone's own report on an event or group, draft or not, or a new one that isn't saved yet."""
    return CCReport.objects.filter(event=event, group=group, crew_chief=user).order_by('draft', 'pk').first() \
        or CCReport(event=event, group=group, crew_chief=user, draft=True)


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


def may_note(user, event):
    """Crew notes are for whoever was on the crew, in a position, checked in or with hours, and for officers."""
    return user.has_perm('events.add_event_report') \
        or event.positions.filter(person=user).exists() or event.hours.filter(user=user).exists() \
        or CrewAttendanceRecord.objects.filter(event=event.pk, user=user).exists()


# --- Last time ------------------------------------------------------------------------------------------------------

def plain_name(name):
    """An event's name without what changes from year to year, so "NSO 2025" and "NSO26" match."""
    words = re.findall(r'[a-z0-9]+', re.sub(r"'s\b", '', name.lower()))
    words = [re.sub(r'\d+$', '', word) if re.search(r'[a-z]{2}', word) else word for word in words]
    return ' '.join(word for word in words if word and not re.fullmatch(r"[a-e]?\d+", word))


def last_time(event, user):
    """The last event like this one with a report on it, if this person can see it: the one it was copied from, or one for
    the same client with the same name apart from the year, at least two months earlier. None if there isn't one."""
    from events.visibility import can_view

    source = event.copied_from
    if source is not None and source.submitted_reports.exists():
        return source if can_view(user, source) else None
    name = plain_name(event.event_name)
    if not name:
        return None
    before = BaseEvent.objects.filter(
        org__in=event.org.all(), datetime_start__lt=event.datetime_start - datetime.timedelta(days=60)).filter(
        Q(ccreport__draft=False) | Q(group__ccreport__draft=False)).exclude(pk=event.pk).distinct()
    for pk, other in before.order_by('-datetime_start').values_list('pk', 'event_name'):
        if plain_name(other) == name:
            found = BaseEvent.objects.get(pk=pk)
            return found if can_view(user, found) else None
    return None
