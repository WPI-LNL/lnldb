"""
Where an event is in its life, said in one sentence, for the top of its page.

The event page used to say only "Status: Awaiting Review" and leave the reader
to know what that asked of whom. This says what happens next and who it is
waiting on, using the same words the lists and the Billing page use.
"""
from django.utils import timezone
from django.utils.timesince import timesince, timeuntil

from events.checkin import closes_at
from events.crew import still_out
from events.states import State


def plural(n, word):
    """How many of something, in words: ``1 event``, ``3 events``. The scheduled jobs count with it too."""
    return '%d %s%s' % (n, word, '' if n == 1 else 's')


def chiefs_missing(event):
    """
    Why the event still needs a crew chief, as short sentences, by the Needs a chief list's rule
    (``events.crew.chief_gaps``): none at all, a booked department no chief covers, or one still wanted.
    """
    from events.crew import chief_gaps
    return chief_gaps(event)


def tab_flags(event, now=None):
    """
    What is missing on the event page's tabs, as short words for the tab: ``{'crew': '1 needed'}`` while an approved
    event is still to come, ``{'reports': '2 due'}`` from its end until it is reviewed, and on a rental of LNL's gear
    ``{'gear': '3 not back'}`` once it is past its return. The same things, at the same
    times, as ``next_step`` says in its sentence.
    """
    now = now or timezone.now()
    # A rental of LNL's gear past its return with something not back, at any stage until it is closed or called off
    if event.datetime_end <= now and event.state not in (State.CLOSED, State.CANCELLED, State.DECLINED):
        out = sum(row.quantity for row in still_out(event))
        if out:
            return {'gear': '%d not back' % out}
    if event.state not in (State.CONFIRMED, State.HAPPENED):
        return {}
    if event.datetime_end > now:
        missing = chiefs_missing(event)
        return {'crew': 'chief needed'} if missing else {}
    missing = event.num_crew_needing_reports
    return {'reports': '%d due' % missing} if missing else {}


def next_step(event, now=None):
    """ ``(tone, sentence)``; tone is one of done, waiting, attention, for the label's color, or off for an event
    called off, whose label is hollow so it never reads as closed. """
    now = now or timezone.now()
    if event.state == State.CANCELLED:
        return 'off', 'Canceled.'
    if event.state == State.DECLINED:
        return 'off', 'Declined.'
    if event.state == State.CLOSED:
        return 'done', 'Closed.'
    if event.not_ours:
        return 'done', "Not LNL's. On the calendar only."
    if event.state == State.EXPECTED:
        return 'waiting', 'Expected. Not requested yet.'
    if event.state == State.REQUESTED:
        return 'attention', 'Requested. Needs an officer to answer.'
    if event.state == State.ACCEPTED:
        return 'waiting', 'Accepted. Waiting on the client to confirm.'
    if event.state == State.CONFIRMED and event.datetime_end > now:
        sentence = ('Confirmed. On now.' if event.datetime_start <= now
                    else 'Confirmed. Starts in %s.' % timeuntil(event.datetime_start, now))
        missing = chiefs_missing(event)
        if missing:
            sentence += ' Needs a CC: %s.' % '; '.join(missing)
            return 'attention', sentence
        return 'waiting', sentence
    if event.state in (State.CONFIRMED, State.HAPPENED):
        missing = event.num_crew_needing_reports
        sentence = ('Ended %s ago. Needs billing review.' % timesince(event.datetime_end, now)
                    if event.datetime_end < now else 'Over. Needs billing review.')
        if missing:
            sentence += ' %s missing.' % plural(missing, 'CC report')
        return 'attention', sentence
    from finance.billing import NO_BILL_NEEDED, STAGE_HELP, WAITING_ON_APPROVAL, WAITING_ON_CLIENT, stage_of
    stage = stage_of(event)
    if stage == NO_BILL_NEEDED or not event.kind.billable:
        # Closed by a scheduled job (events.jobs.close_unbilled) once its crew have checked out.
        return 'waiting', "Reviewed. No bill needed; %s" % (
            "ready to close." if closes_at(event) < now else "closes by itself once over.")
    if stage:
        # Waiting on the client or on Workday is out of the club's hands; every
        # other stage is the club's next move.
        tone = 'waiting' if stage in (WAITING_ON_CLIENT, WAITING_ON_APPROVAL) else 'attention'
        return tone, STAGE_HELP[stage]
    return 'waiting', 'Reviewed for billing.'
