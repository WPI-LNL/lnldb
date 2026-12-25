"""An event's statuses. The workflow, the scheduled jobs and finance depend on exactly these, so they are fixed here
rather than edited in the admin. ``events/workflow.py`` says which can follow which."""
from django.db import models
from django.db.models import Q


class State(models.TextChoices):
    """The seven statuses of an event's life, in order, then the two that call it off."""
    EXPECTED = 'expected', 'Expected'      # we know it is coming; the client hasn't asked yet
    REQUESTED = 'requested', 'Requested'   # the client has asked; LNL hasn't committed
    ACCEPTED = 'accepted', 'Accepted'      # LNL will do it; the client hasn't committed yet
    CONFIRMED = 'confirmed', 'Confirmed'   # both sides are committed
    HAPPENED = 'happened', 'Happened'      # over; waiting on reports, hours and review
    REVIEWED = 'reviewed', 'Reviewed'      # reviewed for billing; finance takes over
    CLOSED = 'closed', 'Closed'            # paid, or nothing owed; locked except reports and hours
    DECLINED = 'declined', 'Declined'      # LNL said no, before saying yes
    CANCELLED = 'cancelled', 'Canceled'    # called off, by either side; the stored value keeps its old spelling


#: Before both sides are committed. Officers only, unless one was shown early by hand or is kept only for the calendar
#: (``BaseEvent.follow_kind``).
UNDECIDED = (State.EXPECTED, State.REQUESTED, State.ACCEPTED)
#: The ordinary path, in order.
PATH = (State.EXPECTED, State.REQUESTED, State.ACCEPTED, State.CONFIRMED, State.HAPPENED, State.REVIEWED, State.CLOSED)
#: LNL did it, or is about to.
AGREED = (State.CONFIRMED, State.HAPPENED, State.REVIEWED, State.CLOSED)
#: Called off.
OFF = (State.CANCELLED, State.DECLINED)
#: LNL did it and it is over, so its reports, hours and survey are due.
OVER = (State.HAPPENED, State.REVIEWED, State.CLOSED)
#: Takes no more changes, except hours and reports.
LOCKED = (State.CLOSED, State.DECLINED)
#: Nothing about it changes any more: closed, or called off. What a group's events share isn't copied onto one of these.
SETTLED = (State.CLOSED, *OFF)
#: Both sides are committed and it isn't reviewed for billing yet: what a review takes, and what the crew are going to.
REVIEWABLE = (State.CONFIRMED, State.HAPPENED)
#: Not over or called off yet, going by its status: its rain plan can still be called, and stagehands can sign up.
TO_COME = (*UNDECIDED, State.CONFIRMED)
#: Not reviewed for billing yet, and not called off.
BEFORE_REVIEW = (*UNDECIDED, State.CONFIRMED, State.HAPPENED)

# Filters on events. A canceled event whose costs were billed (``costs_billed``) is Reviewed or Closed like any other, but
# still counts as called off everywhere except billing.

#: Not called off.
NOT_OFF = ~Q(state__in=OFF) & Q(costs_billed=False)
#: LNL did it, or is going to.
WENT_AHEAD = Q(state__in=AGREED, costs_billed=False)
#: LNL did it or is going to, and it isn't closed yet.
UNDER_WAY = Q(state__in=(State.CONFIRMED, State.HAPPENED, State.REVIEWED), costs_billed=False)
