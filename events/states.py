"""An event's statuses. The workflow, the scheduled jobs and finance depend on exactly these, so they are fixed here
rather than edited in the admin. ``events/workflow.py`` says which can follow which."""
from django.db import models


class State(models.TextChoices):
    EXPECTED = 'expected', 'Expected'      # we know it is coming; the client hasn't asked yet
    REQUESTED = 'requested', 'Requested'   # the client has asked; LNL hasn't committed
    ACCEPTED = 'accepted', 'Accepted'      # LNL will do it; the client hasn't committed yet
    CONFIRMED = 'confirmed', 'Confirmed'   # both sides are committed
    HAPPENED = 'happened', 'Happened'      # over; waiting on reports, hours and review
    REVIEWED = 'reviewed', 'Reviewed'      # reviewed for billing; finance takes over
    CLOSED = 'closed', 'Closed'            # paid, or nothing owed; locked except reports and hours
    DECLINED = 'declined', 'Declined'      # LNL said no, before saying yes
    CANCELLED = 'cancelled', 'Cancelled'   # called off, by either side


#: Before both sides are committed. Officers only, unless one was shown early by hand.
UNDECIDED = (State.EXPECTED, State.REQUESTED, State.ACCEPTED)
#: The ordinary path, in order.
PATH = (State.EXPECTED, State.REQUESTED, State.ACCEPTED, State.CONFIRMED, State.HAPPENED, State.REVIEWED, State.CLOSED)
#: LNL did it, or is about to.
AGREED = (State.CONFIRMED, State.HAPPENED, State.REVIEWED, State.CLOSED)

#: The old status word each state goes with, kept up to date until ``event_status`` is removed.
OLD_WORDS = {
    State.EXPECTED: 'Pre-Request', State.REQUESTED: 'Prospective', State.ACCEPTED: 'Incoming',
    State.CONFIRMED: 'Confirmed', State.HAPPENED: 'Post Event', State.REVIEWED: 'Post Event',
    State.CLOSED: 'Post Event',
}


def from_old_fields(event, ended):
    """The status an event's old flags and word come to. The flags decide, and the word is read only with none set,
    as in the migration that first filled the statuses in."""
    if event.cancelled:
        if getattr(event, 'costs_billed', False) and event.reviewed:
            return State.CLOSED if event.closed else State.REVIEWED
        return State.DECLINED if event.closed and not event.approved else State.CANCELLED
    if event.closed:
        return State.CLOSED
    if event.reviewed:
        return State.REVIEWED
    if event.approved:
        return State.HAPPENED if ended else State.CONFIRMED
    return {'Pre-Request': State.EXPECTED, 'Incoming': State.ACCEPTED, 'Confirmed': State.CONFIRMED,
            'Post Event': State.HAPPENED}.get(event.event_status, State.REQUESTED)


def set_old_fields(event, state, user, now):
    """Bring the old flags and word into line with a status. A flag that is already right keeps who set it and when."""
    def flag(name, on):
        if getattr(event, name) != on:
            setattr(event, name, on)
            setattr(event, name + '_on', now if on else None)
            setattr(event, name + '_by', user if on else None)

    if state in UNDECIDED:
        approved = reviewed = closed = cancelled = False
    elif state == State.DECLINED:
        approved, reviewed, closed, cancelled = False, False, True, True
    elif state == State.CANCELLED:
        approved, reviewed, closed, cancelled = event.approved, False, False, True
    else:
        # Cancelled, with its costs billed, is still a cancelled event.
        approved = event.approved if event.costs_billed else True
        reviewed = state in (State.REVIEWED, State.CLOSED)
        closed, cancelled = state == State.CLOSED, event.costs_billed
    flag('approved', approved)
    flag('reviewed', reviewed)
    flag('closed', closed)
    flag('cancelled', cancelled)
    event.event_status = OLD_WORDS.get(state, event.event_status)
