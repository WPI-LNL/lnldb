"""
Where an event is in its life, said in one sentence, for the top of its page.

The event page used to say only "Status: Awaiting Review" and leave the reader
to know what that asked of whom. This says what happens next and who it is
waiting on, using the same words the lists and the Billing page use.
"""
from django.db.models import Count
from django.utils import timezone
from django.utils.timesince import timesince, timeuntil


def _plural(n, word):
    return '%d %s%s' % (n, word, '' if n == 1 else 's')


def chiefs_needed(event):
    """
    How many crew chiefs the event needs, by the Needs a chief list's rule
    (events.views.list.needs_chief): ``ccs_needed`` on a pre-2019 event, and one
    per service category on any event. Only the pre-2019 model has
    ``ccs_needed``, so reading it alone said every event since 2019 needed none.
    """
    categories = event.serviceinstance_set.aggregate(n=Count('service__category', distinct=True))['n'] or 0
    return max(getattr(event, 'ccs_needed', 0) or 0, categories)


def next_step(event, now=None):
    """ ``(tone, sentence)``; tone is one of done, waiting, attention, for the label's colour. """
    now = now or timezone.now()
    if event.cancelled:
        return 'done', 'Cancelled.'
    if event.closed:
        return 'done', 'Closed. Nothing is left to do.'
    if not event.approved:
        return 'attention', 'Waiting for an officer to approve it.'
    if event.datetime_end > now:
        sentence = ('Approved. On now.' if event.datetime_start <= now
                    else 'Approved. Starts in %s.' % timeuntil(event.datetime_start, now))
        needed = chiefs_needed(event)
        have = event.ccinstances.count()
        if needed > have:
            sentence += ' Needs %s.' % _plural(needed - have, 'more crew chief')
            return 'attention', sentence
        return 'waiting', sentence
    if not event.reviewed:
        missing = len(event.crew_needing_reports)
        sentence = 'Ended %s ago. Waiting for billing review.' % timesince(event.datetime_end, now)
        if missing:
            sentence += ' %s still to come.' % _plural(missing, 'crew chief report')
        return 'attention', sentence
    from finance.billing import STAGE_HELP, WAITING_ON_APPROVAL, WAITING_ON_CLIENT, stage_of
    stage = stage_of(event)
    if stage:
        # Waiting on the client or on Workday is out of the club's hands; every
        # other stage is the club's next move.
        tone = 'waiting' if stage in (WAITING_ON_CLIENT, WAITING_ON_APPROVAL) else 'attention'
        return tone, STAGE_HELP[stage]
    return 'waiting', 'Reviewed for billing.'
