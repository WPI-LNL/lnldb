"""How an event's status changes. Every change goes through ``move``: the pages, the Billing page's Close, and the
scheduled jobs. It checks the move is allowed and writes the change in the status log.

Who may make a move is up to the caller, who asks ``allowed`` first; ``move`` itself only knows which moves exist. Each
has its own permission, so one can be handed to someone without the rest. ``events/notices.py`` says who is told.

Warnings never stop a move. The page shows them and asks for a reason, which goes in the log.
"""
from collections import namedtuple

from django.db import transaction
from django.utils import timezone

from events.models import BaseEvent, EventKind, StatusChange
from events.states import PATH, UNDECIDED, State

APPROVE, ACCEPT, DECLINE = 'events.approve_event', 'events.accept_event', 'events.decline_event'
CANCEL, REVIEW, CLOSE = 'events.cancel_event', 'events.review_event', 'events.close_event'
REOPEN, ADJUST = 'events.reopen_event', 'events.edit_event_status'

#: From each status, the ones it can go to and the permission each takes. The moves that go back to an earlier status
#: read from the log (Unreview, Reopen) are added by ``moves``.
MOVES = {
    State.EXPECTED: {State.REQUESTED: ADJUST, State.ACCEPTED: ACCEPT, State.CONFIRMED: APPROVE,
                     State.CANCELLED: CANCEL},
    State.REQUESTED: {State.ACCEPTED: ACCEPT, State.CONFIRMED: APPROVE, State.DECLINED: DECLINE,
                      State.CANCELLED: CANCEL},
    State.ACCEPTED: {State.CONFIRMED: APPROVE, State.CANCELLED: CANCEL, State.REQUESTED: ADJUST},
    State.CONFIRMED: {State.HAPPENED: ADJUST, State.REVIEWED: REVIEW, State.CANCELLED: CANCEL,
                      State.ACCEPTED: ADJUST},
    State.HAPPENED: {State.REVIEWED: REVIEW, State.CONFIRMED: ADJUST},
    State.REVIEWED: {State.CLOSED: CLOSE},
    State.CLOSED: {State.REVIEWED: REOPEN},
    State.CANCELLED: {State.REVIEWED: REVIEW},
    State.DECLINED: {},
}

#: Something worth saying before a move. ``reason`` is True when going ahead needs one.
Caution = namedtuple('Caution', 'text reason')


class Refused(Exception):
    """The move isn't one an event in this status can make. The message is for the person who asked."""


def status_before(event):
    """The status an event had before the one it has now, from the log. What Reopen and Unreview go back to."""
    entry = event.status_changes.filter(to_state=event.state).exclude(from_state=event.state).first()
    if event.state == State.REVIEWED:
        # Reopening a closed event isn't a review; look for the review itself.
        entry = event.status_changes.filter(to_state=State.REVIEWED).exclude(from_state__in=('', State.CLOSED)).first()
    if entry is not None and entry.from_state:
        return State(entry.from_state)
    if event.state == State.REVIEWED:
        return State.CANCELLED if event.costs_billed else State.HAPPENED
    return State.CONFIRMED if event.change_to(State.CONFIRMED) else State.REQUESTED


def reopen_choices(event):
    """What a cancelled or declined event can be reopened to: the status it had, or any earlier one."""
    before = status_before(event)
    return [state for state in reversed(PATH[:PATH.index(before) + 1])]


def is_billed(event):
    """Whether a bill or multi-bill covers the event."""
    return event.billings.exists() or event.multibillings.exists()


def moves(event):
    """``{status: permission}`` for everything this event can become now."""
    found = dict(MOVES[event.state])
    if event.state == State.REVIEWED and not is_billed(event):
        found[status_before(event)] = REVIEW
    if event.state in (State.CANCELLED, State.DECLINED):
        found.update({state: REOPEN for state in reopen_choices(event)})
    return found


def allowed(user, event, to):
    """Whether this person may move this event to that status."""
    permission = moves(event).get(to)
    return permission is not None and user.has_perm(permission, event)


def warnings_for(event, to):
    """What to say before a move. It can always go ahead; some ask why."""
    from events import pricing
    from events.documents import accepted_quote
    found = []
    if to == State.CONFIRMED and event.state in (*UNDECIDED, State.CANCELLED, State.DECLINED):
        if event.kind.billable and not event.billing_org_id and not event.lnl_own:
            found.append(Caution('It has no payer, so there is nobody to bill.', True))
        if event.time_unknown and event.kind.times_required:
            found.append(Caution("Its times aren't known yet.", True))
        if event.lnl_contact_id is None and event.kind.needs_crew:
            found.append(Caution('It has no LNL contact.', True))
        if event.kind.billable and not event.lnl_own and not accepted_quote(event):
            found.append(Caution("The client hasn't accepted a quote, so this is confirmed on an estimate.", False))
    if to == State.REVIEWED and event.state != State.CLOSED:
        found += [Caution(problem, True) for problem in pricing.problems(event)]
        if event.state == State.CANCELLED:
            found.append(Caution("It was cancelled. Only what is still owed belongs on the bill: remove the rest "
                                 "first.", True))
        elif event.datetime_end > timezone.now():
            found.append(Caution("This event hasn't happened yet.", True))
        missing = event.num_crew_needing_reports if event.state != State.CANCELLED else 0
        if missing:
            found.append(Caution('%d crew chief report%s still missing.' % (missing, ' is' if missing == 1 else 's are'),
                                 False))
        if event.kind.needs_crew and event.state != State.CANCELLED and not event.hours.filter(hours__gt=0).exists():
            found.append(Caution('No hours have been entered.', False))
        if hasattr(event, 'crew_attendance'):
            forgot = event.crew_attendance.filter(checkout__isnull=True).count()
            if forgot:
                found.append(Caution('%d %s never checked out, so their hours are missing.' % (
                    forgot, 'person' if forgot == 1 else 'people'), False))
    if event.state == State.CLOSED and event.paid:
        found.append(Caution('It has a paid bill. Reopening unlocks the event but changes nothing about the bill.',
                             True))
    return found


def move(event, to, user=None, note='', called_off_by='', keep_hidden=False, tell_contact=False, quiet=False):
    """Give ``event`` the status ``to`` and log it. ``user`` is None for a scheduled job. Saves the event, with any
    other change already made to it. Raises ``Refused`` if the event can't go there from where it is.

    ``called_off_by`` is ``client`` or ``lnl``, for a cancelled event. ``keep_hidden`` confirms an event but leaves it
    for officers only. Whoever should hear about it is told (``events/notices.py``), the client only with
    ``tell_contact``. ``quiet`` tells nobody, for one person making many events at once."""
    from events import notices
    to = State(to)
    with transaction.atomic():
        now_at = (BaseEvent.objects.non_polymorphic().select_for_update().filter(pk=event.pk)
                  .values_list('state', flat=True).get())
        if now_at != event.state:
            raise Refused("Someone else has just made it %s." % State(now_at).label.lower())
        before = State(event.state)
        if to not in moves(event):
            if before == State.REVIEWED and is_billed(event):
                raise Refused("It has a bill. Deal with the bill first.")
            raise Refused("An event that is %s can't become %s." % (before.label.lower(), to.label.lower()))

        if before == State.CANCELLED and to == State.REVIEWED:
            event.costs_billed = True
        elif to == State.CANCELLED or before == State.CANCELLED:
            event.costs_billed = False
        if to in (State.CANCELLED, State.DECLINED) and before != State.REVIEWED:
            event.cancelled_reason = note or event.cancelled_reason
        if to == State.CONFIRMED and keep_hidden:
            event.set_visibility('officers')
        elif to == State.CONFIRMED and (before in UNDECIDED or event.visibility == 'officers'):
            event.publish()

        event.state = to
        event.save()
        StatusChange.objects.create(event=event, by=user, from_state=before, to_state=to, note=note,
                                    called_off_by=called_off_by)
        if to == State.REVIEWED and before != State.CLOSED:
            _after_review(event, user, note)
        elif before == State.REVIEWED and to != State.CLOSED:
            _undo_review(event)
        if not quiet:
            notices.announce(notices.Change(event, before, to, user, note, called_off_by, tell_contact))
    return event


def _after_review(event, user, note):
    """Tidy up what a reviewed event no longer needs, and settle one that comes to $0."""
    from finance.billing import record_free_event

    event.hours.filter(hours__isnull=True).delete()
    if hasattr(event, 'crew_attendance'):
        # Anyone still checked in forgot; they or a lead can say when they left.
        event.crew_attendance.filter(active=True).update(active=False, forgot=True)
    if event.group_id is None:
        record_free_event(event, user, note)  # a group's review looks at what all its events come to


def _undo_review(event):
    """Take back the No bill needed a review recorded by itself. One the Treasurer made stays, and so does the one that
    goes with "LNL's own event"."""
    from finance.models import NoBillNeeded

    if not event.lnl_own:
        NoBillNeeded.objects.filter(event=event, automatic=True).delete()
    if event.group_id and event.group.reviewed_on:
        event.group.reviewed_on = event.group.reviewed_by = None
        event.group.save()


def can_become_not_ours(event):
    return event.state in (State.EXPECTED, State.REQUESTED) and event.kind.purpose != EventKind.Purpose.NOT_OURS


def not_ours(event, user, reason):
    """The client is having someone else do it, but it still happens, so it stays on the calendar. The event keeps its
    row, history and status, and becomes a Placeholder."""
    if not can_become_not_ours(event):
        raise Refused("Only an event LNL hasn't agreed to can be marked as not ours.")
    old = event.kind
    with transaction.atomic():
        event.kind, event.subtype = EventKind.for_purpose(EventKind.Purpose.NOT_OURS), None
        event.publish()
        event.save()
        StatusChange.objects.create(event=event, by=user, from_state=event.state, to_state=event.state,
                                    note='Not ours (was %s): %s' % (old, reason))
    return event
