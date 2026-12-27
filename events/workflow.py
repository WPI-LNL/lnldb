"""How an event's status changes. Every change goes through ``move``: the pages, the Billing page's Close, and the
scheduled jobs. It checks the move is allowed and writes the change in the status log.

Who may make a move is up to the caller, who asks ``allowed`` first; ``move`` itself only knows which moves exist. Each
has its own permission, so one can be handed to someone without the rest. ``events/notices.py`` says who is told.

Warnings never stop a move. The page shows them and, for some, asks for a reason, which goes in the log.
"""
from collections import namedtuple

from django.db import transaction
from django.utils import timezone

from events import checkin
from events.models import BaseEvent, EventKind, StatusChange, loaded
from events.states import OFF, PATH, UNDECIDED, State
from events.visibility import Visibility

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
    skip = [event.state]
    if event.state == State.REVIEWED:
        # Reopening a closed event isn't a review; look for the review itself.
        skip += ['', State.CLOSED]
    elif event.state in OFF:
        # Nor is undoing the review of a canceled event's costs calling it off.
        skip.append(State.REVIEWED)
    entry = next((change for change in event.status_changes.all()
                  if change.to_state == event.state and change.from_state not in skip), None)
    if entry is not None and entry.from_state:
        return State(entry.from_state)
    if event.state == State.REVIEWED:
        return State.CANCELLED if event.costs_billed else State.HAPPENED
    return State.CONFIRMED if event.change_to(State.CONFIRMED) else State.REQUESTED


def reopen_choices(event):
    """What a canceled or declined event can be reopened to: the status it had, or any earlier one."""
    before = status_before(event)
    return list(reversed(PATH[:PATH.index(before) + 1]))


def is_billed(event):
    """Whether a bill or multi-bill covers the event. One that isn't saved yet has none."""
    return event.pk is not None and (event.billings.exists() or event.multibillings.exists())


def moves(event):
    """``{status: permission}`` for everything this event can become now."""
    found = dict(MOVES[event.state])
    if event.state == State.REVIEWED and not is_billed(event):
        found[status_before(event)] = REVIEW
    if event.state in OFF:
        found.update({state: REOPEN for state in reopen_choices(event)})
    return found


def allowed(user, event, to):
    """Whether this person may move this event to that status."""
    permission = moves(event).get(to)
    return permission is not None and user.has_perm(permission, event)


def warnings_for(event, to):
    """What to say before a move. It can always go ahead; some ask why."""
    found = []
    if to == State.CONFIRMED and event.state in (*UNDECIDED, *OFF):
        found += _before_confirming(event)
    if to == State.REVIEWED and event.state != State.CLOSED:
        found += _before_review(event)
    if to == State.CLOSED:
        found += _before_closing(event)
    if event.state == State.CLOSED and event.paid:
        found.append(Caution('It has a paid bill. Reopening unlocks the event but changes nothing about the bill.',
                             True))
    return found


def _before_confirming(event):
    from events import clients
    from events.documents import accepted_quote, stale_quote
    found = []
    if event.kind.billable and not event.billing_org_id and not event.lnl_own:
        # An empty payer means the first client pays (``org_to_be_billed``, and finance's ``client_of``), so only
        # an event with no client either has nobody to bill. With several, which one is first is worth a look.
        on_it = list(event.org.all()[:2])
        if not on_it:
            found.append(Caution('It has no payer and no client, so there is nobody to bill.', True))
        elif len(on_it) > 1:
            found.append(Caution('No payer is set, so %s, the first client, will be billed.' % event.org_to_be_billed,
                                 False))
    if event.time_unknown and event.kind.times_required:
        found.append(Caution("Its times aren't known yet.", True))
    if event.lnl_contact_id is None and event.kind.needs_crew:
        found.append(Caution('It has no LNL contact.', True))
    if event.kind.billable and not event.lnl_own and not accepted_quote(event):
        # A note is welcome but not required: until clients are used to accepting quotes, this is most confirmations.
        found.append(Caution("The client hasn't accepted a quote, so this is confirmed on an estimate. If you know how "
                             "they agreed, say so in the note.", False))
    sga = clients.sga_warning(event)
    if sga:
        found.append(Caution(sga, False))
    stale = event.kind.billable and stale_quote(event)
    if stale:
        quote, now = stale
        found.append(Caution("The price has changed since quote {} (${:,.2f}, now ${:,.2f}), so the client hasn't "
                             "seen it. Make a new quote.".format(quote.version, quote.total, now), False))
    return found


def _before_review(event):
    from events import clients, pricing
    cancelled = event.state == State.CANCELLED
    found = [Caution(problem, True) for problem in pricing.problems(event)]
    if cancelled:
        found.append(Caution("It was canceled. Only what is still owed belongs on the bill: remove the rest first.",
                             True))
    elif event.datetime_end > timezone.now():
        found.append(Caution("This event hasn't happened yet.", True))
    elif checkin.last_end(event) > timezone.now():
        found.append(Caution("This event isn't over yet: its last occurrence is still to come or still going.", True))
    sga = clients.sga_warning(event)
    if sga:
        found.append(Caution(sga, False))
    missing = 0 if cancelled else event.num_crew_needing_reports
    if missing:
        found.append(Caution('%d CC report%s missing.' % (missing, '' if missing == 1 else 's'), False))
    # A page of events (a group's review) loads both of these for all of them; one event asks for just what it needs.
    hours = loaded(event.hours)
    worked = (any(row.hours and row.hours > 0 for row in hours) if hours is not None
              else event.hours.filter(hours__gt=0).exists())
    if event.kind.needs_crew and not cancelled and not worked:
        found.append(Caution('No hours entered.', False))
    if hasattr(event, 'crew_attendance'):
        records = loaded(event.crew_attendance)
        forgot = (sum(record.checkout is None for record in records) if records is not None
                  else event.crew_attendance.filter(checkout__isnull=True).count())
        if forgot:
            found.append(Caution('%d %s never checked out, so their hours are missing.' % (
                forgot, 'person' if forgot == 1 else 'people'), False))
    return found


def _before_closing(event):
    from finance.billing import money_left
    found = []
    left = money_left(event)
    if left:
        found.append(Caution(left, True))
    if checkin.not_over(BaseEvent.objects.filter(pk=event.pk)).exists():
        found.append(Caution("It isn't over yet. Once it's closed, nobody can sign up for it or check in. Hours, "
                             "reports and checking out still work.",
                             True))
    return found


def logged(note, cautions):
    """What the log keeps when someone goes ahead: their reason, and what they were warned about."""
    warned = 'Warned: ' + ' '.join(caution.text for caution in cautions) if cautions else ''
    return '\n'.join(part for part in (note, warned) if part)


def move(event, to, user=None, note='', called_off_by='', keep_hidden=False, quiet=False,
         cautions=()):
    """Give ``event`` the status ``to`` and log it. ``user`` is None for a scheduled job. Saves the event, with any
    other change already made to it. Raises ``Refused`` if the event can't go there from where it is.

    ``called_off_by`` is ``client`` or ``lnl``, for a canceled event. ``keep_hidden`` confirms an event but leaves it
    for officers only. ``cautions`` are the warnings the person went past. Whoever should hear about it is told
    (``events/notices.py``); the client never is. ``quiet`` tells nobody, for one person making many
    events at once."""
    from events import groups, notices, surveys
    from finance.billing import sync_lnl_own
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
        if to in OFF and before != State.REVIEWED:
            event.cancelled_reason = note or event.cancelled_reason
        if to == State.CONFIRMED and keep_hidden:
            event.set_visibility(Visibility.OFFICERS)
        elif to == State.CONFIRMED and (before in UNDECIDED or event.visibility == Visibility.OFFICERS):
            event.publish()

        reopened = before in OFF and to not in OFF and event.group_id is not None
        if reopened:
            groups.share_payment(event, event.group)  # it may have changed while the event was called off
        event.state = to
        if to == State.CONFIRMED and getattr(event, 'survey_sent', False) and not surveys.answered(event):
            event.survey_sent = False  # it goes ahead another day, and nobody has said yet how the first time went
        event.save()
        if reopened:
            sync_lnl_own(event, user)
        StatusChange.objects.create(event=event, by=user, from_state=before, to_state=to, note=logged(note, cautions),
                                    called_off_by=called_off_by)
        if to == State.REVIEWED and before != State.CLOSED:
            _after_review(event, user, note)
        elif before == State.REVIEWED and to != State.CLOSED:
            _undo_review(event)
        if not quiet:
            notices.announce(notices.Change(event, before, to, user, note))
    return event


def _after_review(event, user, note):
    """Tidy up what a reviewed event no longer needs, and settle one that comes to $0."""
    from finance.billing import record_free_event

    # Anyone still checked in can still check out; jobs.close_check_ins asks whoever doesn't
    event.hours.filter(hours__isnull=True).delete()
    if event.group_id is None:
        record_free_event(event, user, note)  # a group's review looks at what all its events come to


def _undo_review(event):
    """Take back the No bill needed a review recorded by itself. One the Treasurer made stays, and so does the one that
    goes with "LNL's own event"."""
    from finance.models import NoBillNeeded

    if not event.lnl_own:
        NoBillNeeded.objects.filter(event=event, automatic=True).delete()
    if event.group_id:
        event.group.forget_review()


def can_become_not_ours(event):
    """Only while LNL hasn't agreed to it. After that it is canceled instead."""
    return event.state in (State.EXPECTED, State.REQUESTED) and event.kind.purpose != EventKind.Purpose.NOT_OURS


def not_ours(event, user, reason):
    """The client is having someone else do it, but it still happens, so it stays on the calendar. The event keeps its
    row, history and status, and becomes a Placeholder."""
    if not can_become_not_ours(event):
        raise Refused("Only an event LNL hasn't agreed to can be marked as not ours.")
    old = event.kind
    with transaction.atomic():
        event.kind, event.subtype = EventKind.for_purpose(EventKind.Purpose.NOT_OURS), None
        event.follow_kind()
        event.save()
        StatusChange.objects.create(event=event, by=user, from_state=event.state, to_state=event.state,
                                    note='Not ours (was %s): %s' % (old, reason))
    return event
