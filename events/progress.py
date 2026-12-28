"""
Where an event is in its life, said in one sentence, for the top of its page: what happens next and who it is waiting
on, in the words the lists and the Billing page use. Also what is missing on each of the page's tabs (``tab_flags``).
"""
from django.contrib.humanize.templatetags.humanize import apnumber
from django.utils import timezone
from django.utils.timesince import timesince, timeuntil

from events.checkin import closes_at, last_end
from events.crew import chief_gaps, still_out
from events.states import REVIEWABLE, SETTLED, State


def plural(n, word):
    """How many of something, in words: ``1 event``, ``3 events``. The scheduled jobs count with it too."""
    return '%d %s%s' % (n, word, '' if n == 1 else 's')


def span(days):
    """How far ahead something looks, to follow "in the next": ``week``, ``three weeks`` or ``10 days``."""
    n, word = (days // 7, 'week') if days % 7 == 0 else (days, 'day')
    return word if n == 1 else '%s %ss' % (apnumber(n), word)


def tab_flags(event, now=None):
    """
    What is missing on the event page's tabs, as short words for the tab: ``{'crew': 'chief needed'}`` while a
    confirmed event is still to come, ``{'reports': '2 due'}`` from its end (its last part's) until it is reviewed,
    and on a rental of LNL's gear ``{'gear': '3 not back'}`` once it is past its return. The first two are the same
    things, at the same times, as ``next_step`` says in its sentence.
    """
    now = now or timezone.now()
    ends = last_end(event)
    # A rental of LNL's gear past its return with something not back, at any stage until it is closed or called off
    if ends <= now and event.state not in SETTLED:
        out = sum(row.quantity for row in still_out(event))
        if out:
            return {'gear': '%d not back' % out}
    if event.state not in REVIEWABLE:
        return {}
    if ends > now:
        missing = chief_gaps(event)
        return {'crew': 'chief needed'} if missing else {}
    missing = event.num_crew_needing_reports
    return {'reports': '%d due' % missing} if missing else {}


def clients_next_step(event, now=None):
    """``next_step`` until the review, in words for its client: where it stands and what LNL needs from them, never what
    officers still have to do. From the review on it goes by the bill (``views.event_page._clients_step``)."""
    now = now or timezone.now()
    if event.state in SETTLED or event.not_ours:
        return next_step(event, now)
    if event.state == State.EXPECTED:
        return 'waiting', "Expected. LNL hasn't agreed to it yet."
    if event.state == State.REQUESTED:
        return 'waiting', 'Requested. LNL will get back to you.'
    if event.state == State.ACCEPTED:
        return 'attention', 'LNL can do it. Tell us if you want to go ahead.'
    if last_end(event) > now:
        return 'waiting', ('Confirmed. On now.' if event.datetime_start <= now
                           else 'Confirmed. Starts in %s.' % timeuntil(event.datetime_start, now))
    if event.kind.billable and not event.lnl_own and event.cost_total:
        return 'waiting', 'Over. LNL works out the bill next.'
    return 'done', 'Over.'


def next_step(event, now=None):
    """ ``(tone, sentence)``; tone is one of done, waiting, attention, for the label's color, or off for an event
    called off, whose label is hollow so it never reads as closed. A canceled event whose costs are billed says so first.
    An event ends with its last part, such as a strike. """
    now = now or timezone.now()
    if event.costs_billed:
        tone, sentence = _next_step(event, now)
        return tone, 'Canceled. ' + sentence
    return _next_step(event, now)


def _next_step(event, now):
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
    ends = last_end(event)
    if event.state == State.CONFIRMED and ends > now:
        sentence = ('Confirmed. On now.' if event.datetime_start <= now
                    else 'Confirmed. Starts in %s.' % timeuntil(event.datetime_start, now))
        missing = chief_gaps(event)
        if missing:
            sentence += ' Needs a CC: %s.' % '; '.join(missing)
            return 'attention', sentence
        return 'waiting', sentence
    if event.state in REVIEWABLE:
        missing = event.num_crew_needing_reports
        sentence = ('Ended %s ago. Needs billing review.' % timesince(ends, now)
                    if ends < now else 'Over. Needs billing review.')
        if missing:
            sentence += ' %s missing.' % plural(missing, 'CC report')
        return 'attention', sentence
    from finance.billing import NO_BILL_NEEDED, READY, STAGE_HELP, WAITING_ON_APPROVAL, WAITING_ON_CLIENT, stage_of
    from finance.calculators import latest_bill
    stage = stage_of(event)
    if stage == NO_BILL_NEEDED or not event.kind.billable:
        # Closed by a scheduled job (events.jobs.close_unbilled) once its crew have checked out.
        return 'waiting', "Reviewed. No bill needed; %s" % (
            "ready to close." if event.costs_billed or closes_at(event) < now else "closes by itself once over.")
    if stage == READY and latest_bill(event):
        return 'attention', 'Bill made. Not sent yet.'
    if stage:
        # Waiting on the client or on Workday is out of the club's hands; every
        # other stage is the club's next move.
        tone = 'waiting' if stage in (WAITING_ON_CLIENT, WAITING_ON_APPROVAL) else 'attention'
        return tone, STAGE_HELP[stage]
    return 'waiting', 'Reviewed for billing.'
