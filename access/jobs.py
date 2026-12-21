"""The access app's scheduled jobs (``data/jobs.py`` runs them): reminding whoever has a physical temp card to bring it
back, and telling a key ring's owner who still has it."""
import datetime

from django.utils import timezone

from data.jobs import daily, each
from events.tell import tell_always as tell

from .models import KeyRing, TempCard, TempIDSettings


@daily('remind-temp-cards', hour=10)
def remind_temp_cards():
    """Whoever has a physical temp card is reminded once its request's end date is the set number of days past, and
    again every that many days until it's back."""
    days = TempIDSettings.load().card_reminder_days
    if not days:
        return ''
    gap, today = datetime.timedelta(days=days), timezone.localdate()

    def remind(card):
        loan = card.loan
        if loan is None or today < loan.ends + gap or (card.reminded_on and today < card.reminded_on + gap):
            return False
        # Claimed before telling, so a run cut short can't remind twice in a day.
        if not TempCard.objects.filter(pk=card.pk, reminded_on=card.reminded_on).update(reminded_on=today):
            return False
        tell([card.holder], 'Please bring back temp card %s' % card,
             'You still have LNL\'s temp card %s, which was for %s to %s. Please give it back to an officer.' % (
                 card, loan.starts, loan.ends))
        return True

    sent = each(TempCard.objects.filter(state=TempCard.OUT, holder__isnull=False).select_related('holder'), remind)
    return '%d reminder%s sent.' % (sent, '' if sent == 1 else 's') if sent else ''


@daily('remind-key-rings', hour=10)
def remind_key_rings():
    """A key ring's owner is reminded who has it once it has been out the ring's set number of days, and again every
    that many days until it's back, so they can get it back. Not when the owner has it, and not for a ring with no
    owner (A16)."""
    today = timezone.localdate()

    def remind(ring):
        gap = datetime.timedelta(days=ring.remind_days)
        if today < ring.since + gap or (ring.reminded_on and today < ring.reminded_on + gap):
            return False
        if ring.owner_id == ring.holder_id:
            return False
        if not KeyRing.objects.filter(pk=ring.pk, reminded_on=ring.reminded_on).update(reminded_on=today):
            return False
        tell([ring.owner], 'Key ring %s is still out' % ring,
             "Your key ring %s has been out of the lockbox since %s and is with %s. It should be put back and checked "
             "in on the Keys page." % (ring, ring.since, ring.holder))
        return True

    rings = KeyRing.objects.filter(holder__isnull=False, owner__isnull=False, since__isnull=False,
                                   remind_days__gt=0).select_related('holder', 'owner')
    sent = each(rings, remind)
    return '%d reminder%s sent.' % (sent, '' if sent == 1 else 's') if sent else ''
