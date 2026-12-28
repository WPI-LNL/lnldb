"""Programs and Groups: a Group's shared fields, reviewing it, and what its page adds up.

The levels are fixed: Program, Group, Event, Occurrence. Both upper ones are optional tables of their own, so nothing
that lists events ever meets one. A Group has exactly one payer, or none when it is LNL's own, and its events are billed
together on one multi-bill.

What a Group's events share is copied onto each of them (``apply``), so everything that reads an event reads the event.
An event's payer always matches its Group's (``BaseEvent.save`` sees to that). Its place can differ. One that is closed or
called off keeps what it had.
"""
from collections import Counter

from django.db import transaction
from django.db.models import prefetch_related_objects
from django.urls import reverse
from django.utils import timezone
from reversion.models import Version

from events import pricing
from events.crew import join_group
from events.models import (BaseEvent, EventAttachment, EventGroup, LocationRole, Position, PullItem, StatusChange,
                           with_bills)
from events.reports import WHO_OWES
from events.states import OFF, REVIEWABLE, SETTLED, State
from events.visibility import can_view, visible_to
from events.workflow import Caution, Refused, is_billed, move, warnings_for


def visible_of(user, events):
    """Of some events, the ones this person can see, tied to them or not, soonest first, with what a list of them shows."""
    listed = set(visible_to(user, events).values_list('pk', flat=True)) if user.has_perm('events.view_events') else set()
    return [event for event in with_bills(events).select_related('location', 'subtype').order_by('datetime_start')
            if event.pk in listed or can_view(user, event)]


def visible_events_of(user, parent):
    """The events under a Program or Group that this person can see, tied to them or not."""
    return visible_of(user, parent.events.all())


def can_open(user, parent):
    """A Program or Group's page is for anyone who can see one of its events, and for those who edit them."""
    return user.has_perm('events.edit_event_groups') or bool(visible_events_of(user, parent))


def sees_all(user, parent, visible=None):
    """Whether this person can see every event under a Program or Group, which acting on all of them at once takes.
    ``visible`` is ``visible_events_of`` for them, from a page that has worked it out already."""
    return len(visible_events_of(user, parent) if visible is None else visible) == parent.events.count()


def summary(events):
    """Where a Program or Group's events stand, such as "2 confirmed, 1 requested", since it has no status itself."""
    counts = Counter(event.state for event in events)
    return ', '.join('%d %s' % (counts[state], state.label.lower()) for state in State if counts[state]) or 'no events'


def why_not_join(event, group):
    """Why an event can't join a Group, as a sentence, or None."""
    if event.closed:
        return "%s is %s." % (event.event_name, event.get_state_display().lower())
    if is_billed(event):
        return "%s has a bill already." % event.event_name
    if group.is_billed:
        return "%s has its bill already." % group
    return None


def survey_gone(group):
    """A warning for an event joining a group whose one survey has gone out: nobody is asked about it then. Or None."""
    if group is not None and group.one_survey and group.survey_sent:
        return "%s's survey went out already, so nobody is asked about what joins it now." % group
    return None


def join(event, group, user, keep_place=False, take_crew=True):
    """Put an event in a Group, or take it out (``group`` None). Joining copies what the Group's events share: its payer,
    positions and place, or not its place with ``keep_place``, for an event that was given one on purpose, nor its
    positions without ``take_crew``, for a copied event that has its own already. A Group that had
    been reviewed has to be reviewed again, with the new event. Leaving keeps all of that, LNL's own included, because
    nobody knows what it was before; it is only no longer billed in bulk."""
    from finance.billing import sync_lnl_own

    if group is not None:
        refusal = why_not_join(event, group)
        if refusal:
            raise Refused(refusal)
        if group.location_id and not keep_place:
            event.location = group.location
        event.lnl_own = group.lnl_own
        group.forget_review()
    elif event.closed:
        raise Refused("%s is closed. Reopen it first." % event.event_name)
    elif event.group_id and is_billed(event):
        raise Refused("%s is on its group's bill." % event.event_name)
    elif event.group_id and event.group.one_survey and event.group.survey_sent:
        event.survey_sent = True  # its requester was asked with the group, so the survey job leaves it alone
    event.group = group
    event.billed_in_bulk = bool(group is not None and event.kind.billable and not group.lnl_own)
    event.save()
    if group is not None and take_crew:
        join_group(event)
    sync_lnl_own(event, user)


#: What deleting a Group would take with it, so it has to go first: the relation's name in a filter, and the words.
KEPT_BY = (('positions', 'crew'), ('ccreport', 'a crew chief report'), ('documents', 'a quote or another document'),
           ('call_options', 'a card in a crew chief call'), ('attachments', 'a file'), ('pull_list', 'a pull list'))


def why_not_delete(group):
    """Why a Group can't be deleted, as a sentence, or None. Its events only leave it, but its crew, reports, quotes
    and call cards would go with it."""
    if group.is_billed:
        return "%s has its bill." % group
    rows = type(group).objects.filter(pk=group.pk)
    kept = [words for relation, words in KEPT_BY if rows.filter(**{relation + '__isnull': False}).exists()]
    return "%s has %s. Remove %s first." % (group, ' and '.join(kept), 'them' if len(kept) > 1 else 'it') if kept else None


def delete_group(group, user):
    """Take every event out of a Group (``join``) and delete it. They stay in its Program. Changes nothing if one
    can't leave."""
    refusal = why_not_delete(group)
    if refusal:
        raise Refused(refusal)
    with transaction.atomic():
        for event in group.events.all():
            join(event, None, user)
        group.delete()


def leave_program(item):
    """Take a Group, with its events, or an event outside a group out of its Program. An event in a group goes with
    its group (``BaseEvent.save``)."""
    item.program = None
    item.save()
    if isinstance(item, EventGroup):
        item.events.update(program=None)


def delete_program(program):
    """Delete a Program. Its groups and events stay, on their own."""
    with transaction.atomic():
        program.events.update(program=None)
        program.groups.update(program=None)
        program.delete()


def share_payment(event, group):
    """Give an event what its group says about paying, besides the payer (``BaseEvent.save``): LNL's own or not, and held
    for the group's bill when there will be one."""
    event.lnl_own = group.lnl_own
    event.billed_in_bulk = event.kind.billable and not group.lnl_own


def apply(group, user, old_location=None):
    """Copy a changed Group onto its events: the payer and LNL's own always, and the place to those still at
    ``old_location``, when that is given, or that go back there when their rain plan is called off. Closed, canceled and
    declined ones keep what they had, all but the program. Returns how many those are."""
    from finance.billing import sync_lnl_own

    settled = group.events.filter(state__in=SETTLED)
    settled.update(program=group.program)
    for event in group.events.exclude(state__in=SETTLED):
        if old_location is not None and group.location_id and event.location_id == old_location:
            event.location = group.location
        if old_location is not None and group.location_id:
            event.places.filter(role__purpose=LocationRole.Purpose.MAIN, location=old_location).update(
                location=group.location)
        share_payment(event, group)
        event.save()
        sync_lnl_own(event, user)
    return settled.count()


def total(events):
    """What a Group's events come to together."""
    pricing.load(events)
    return sum(event.cost_total for event in events if event.state not in OFF and event.kind.billable)


def to_review(group):
    """``(event, cautions)`` for each event a Group's review would review, and the ones it can't as plain cautions."""
    found, waiting = [], []
    events = list(group.events.select_related('kind').prefetch_related(
        *WHO_OWES, 'hours', 'occurrences', 'billing_org__category', 'org__category').order_by('datetime_start'))
    pricing.load(events)  # the warnings read the prices, and a review changes none
    prefetch_related_objects([event for event in events if hasattr(event, 'crew_attendance')], 'crew_attendance')
    for event in events:
        if event.state in REVIEWABLE:
            found.append((event, warnings_for(event, State.REVIEWED)))
        elif event.state not in (State.REVIEWED, State.CLOSED, *OFF) and not event.not_ours:
            waiting.append(Caution("%s is only %s, so it can't be reviewed. Confirm, decline or cancel it first." % (
                event.event_name, event.get_state_display().lower()), False))
    return found, waiting


def review(group, user, note=''):
    """Review a Group for billing, in one step with its events. Events still to come are reviewed early and billed with
    the rest; canceled and declined ones are left out. If it all comes to $0, each event needs no bill."""
    from finance.billing import record_free_event

    events, waiting = to_review(group)
    if waiting:
        raise Refused(waiting[0].text)
    with transaction.atomic():
        said = 'Reviewed with the group "%s".%s' % (group, ' ' + note if note else '')
        for event, cautions in events:
            move(event, State.REVIEWED, user, note=said, cautions=cautions)
        group.reviewed_on, group.reviewed_by = timezone.now(), user
        group.save()
        reviewed = list(group.events.filter(state=State.REVIEWED))
        if total(reviewed) == 0:
            for event in reviewed:
                record_free_event(event, user, note)
    return [event for event, _ in events]


def bill_address(group):
    """Finance's new multi-bill page with this Group's unbilled events ticked, or None before it is reviewed or when none is
    left."""
    from finance.billing import billable_events

    if not group.reviewed_on:
        return None
    events = billable_events(include_unmarked=True).filter(group=group).values_list('pk', flat=True)
    return reverse('finance:multibill-new') + '?' + '&'.join('events=%d' % pk for pk in events) if events else None


def own_or_visible(user, queryset):
    """Filter Programs or Groups to the ones whose page this person can open from a list."""
    if user.has_perm('events.edit_event_groups') or user.has_perm('events.view_hidden_event'):
        return queryset
    return queryset.filter(events__in=visible_to(user, BaseEvent.objects.all())).distinct()


def edits_files(user, group):
    """Who may add and remove a group's own files: whoever may change any event's files, and a crew chief on the
    group's crew, as a chief may on their event."""
    return user.has_perm('events.event_attachments') or group.positions.filter(
        person_id=user.pk, tier=Position.CHIEF).exists()


def keeps_pull_list(user, group):
    """Who may change and tick off a group's own pull list: anyone on the group's crew, and whoever may change any
    event's crew or what clients pay, as on an event (``crew.on_crew``)."""
    return (user.has_perm('events.assign_positions') or user.has_perm('events.adjust_event_charges')
            or group.positions.filter(person_id=user.pk).exists())


class Part:
    """One line of a group's Schedule tab: an event's occurrence, or the event itself when it has none."""
    def __init__(self, event, start, end, name='', location=None):
        self.event, self.start, self.end, self.name = event, start, end, name
        self.location = location or event.location


def schedule(events):
    """A group's Schedule tab: every event's parts, or the event itself when it has none, under the day each starts, in
    time order. An event whose time isn't known yet and has no parts is left out: the Events table on Detail has it.
    Reads ``occurrences`` (with their location) as the page loaded them."""
    by_day = {}
    for event in events:
        if event.state in OFF:  # called off: Detail's Events table still has it
            continue
        parts = [Part(event, part.start, part.end, part.name, part.location) for part in event.occurrences.all()]
        if not parts and not event.time_unknown:
            parts = [Part(event, event.datetime_start, event.datetime_end)]
        for part in parts:
            by_day.setdefault(timezone.localtime(part.start).date(), []).append(part)
    return [{'date': day, 'parts': sorted(parts, key=lambda part: part.start)} for day, parts in sorted(by_day.items())]


def history(group, events):
    """A group's History tab, newest first: the group's own saved changes, and every status change of these events,
    each with ``event`` (None for the group's own) and ``change`` (the status change, or None)."""
    rows = [{'at': version.revision.date_created, 'by': version.revision.user, 'event': None, 'change': None,
             'comment': version.revision.comment}
            for version in Version.objects.get_for_object(group).select_related('revision__user').defer('serialized_data')]
    rows += [{'at': change.at, 'by': change.by, 'event': change.event, 'change': change, 'comment': change.note}
             for change in StatusChange.objects.filter(event__in=events).select_related('by', 'event')]
    return sorted(rows, key=lambda row: row['at'], reverse=True)


def resources(events):
    """A group's Resources tab: its events' files and pull list lines, each knowing its event, in the events' order."""
    order = {event.pk: index for index, event in enumerate(events)}
    files = EventAttachment.objects.filter(event__in=events).select_related('event', 'uploaded_by')
    lines = PullItem.objects.filter(event__in=events).select_related('event', 'source')
    return (sorted(files, key=lambda row: (order[row.event_id], row.pk)),
            sorted(lines, key=lambda row: (order[row.event_id], row.pk)))
