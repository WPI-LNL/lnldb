"""
Where an event is in its life, said in one sentence, for the top of its page.

The event page used to say only "Status: Awaiting Review" and leave the reader
to know what that asked of whom. This says what happens next and who it is
waiting on, using the same words the lists and the Billing page use.
"""
from django.utils import timezone
from django.utils.timesince import timesince, timeuntil

from events.checkin import closes_at
from events.states import State


def _plural(n, word):
    return '%d %s%s' % (n, word, '' if n == 1 else 's')


def chiefs_missing(event):
    """
    How many crew chiefs the event still needs, by the Needs a chief list's rule
    (events.lists.needs_chief): its open lead positions, or one if it has no
    lead position at all. A kind that needs no crew, such as a rental, needs none.
    """
    if not event.kind.needs_crew:
        return 0
    people = [person for person in event.positions.filter(role__is_lead=True).values_list('person', flat=True)]
    return people.count(None) if people else 1


def tab_flags(event, now=None):
    """
    What is missing on the event page's tabs, as short words for the tab: ``{'crew': '1 needed'}`` while an approved
    event is still to come, ``{'reports': '2 due'}`` from its end until it is reviewed. The same things, at the same
    times, as ``next_step`` says in its sentence.
    """
    now = now or timezone.now()
    if event.state not in (State.CONFIRMED, State.HAPPENED):
        return {}
    if event.datetime_end > now:
        missing = chiefs_missing(event)
        return {'crew': '%d needed' % missing} if missing else {}
    missing = event.num_crew_needing_reports
    return {'reports': '%d due' % missing} if missing else {}


def next_step(event, now=None):
    """ ``(tone, sentence)``; tone is one of done, waiting, attention, for the label's colour. """
    now = now or timezone.now()
    if event.state == State.CANCELLED:
        return 'done', 'Cancelled.'
    if event.state == State.DECLINED:
        return 'done', 'Declined.'
    if event.state == State.CLOSED:
        return 'done', 'Closed. Nothing is left to do.'
    if event.not_ours:
        return 'done', "LNL isn't doing this one. It stays on the calendar."
    if event.state == State.EXPECTED:
        return 'waiting', "Expected. The client hasn't asked yet."
    if event.state == State.REQUESTED:
        return 'attention', 'Requested. Waiting for an officer to answer.'
    if event.state == State.ACCEPTED:
        return 'waiting', 'Accepted. Waiting for the client to commit.'
    if event.state == State.CONFIRMED and event.datetime_end > now:
        sentence = ('Confirmed. On now.' if event.datetime_start <= now
                    else 'Confirmed. Starts in %s.' % timeuntil(event.datetime_start, now))
        missing = chiefs_missing(event)
        if missing:
            sentence += ' Needs %s.' % _plural(missing, 'more crew chief')
            return 'attention', sentence
        return 'waiting', sentence
    if event.state in (State.CONFIRMED, State.HAPPENED):
        missing = event.num_crew_needing_reports
        sentence = ('Ended %s ago. Waiting for billing review.' % timesince(event.datetime_end, now)
                    if event.datetime_end < now else 'Over. Waiting for billing review.')
        if missing:
            sentence += ' %s still to come.' % _plural(missing, 'crew chief report')
        return 'attention', sentence
    from finance.billing import NO_BILL_NEEDED, STAGE_HELP, WAITING_ON_APPROVAL, WAITING_ON_CLIENT, stage_of
    stage = stage_of(event)
    if stage == NO_BILL_NEEDED or not event.kind.billable:
        # Closed by a scheduled job (events.jobs.close_unbilled) once its crew have checked out.
        return 'waiting', "Reviewed. No bill is needed, so %s" % (
            "it can be closed." if closes_at(event) < now else "it closes by itself once it's over.")
    if stage:
        # Waiting on the client or on Workday is out of the club's hands; every
        # other stage is the club's next move.
        tone = 'waiting' if stage in (WAITING_ON_CLIENT, WAITING_ON_APPROVAL) else 'attention'
        return tone, STAGE_HELP[stage]
    return 'waiting', 'Reviewed for billing.'
