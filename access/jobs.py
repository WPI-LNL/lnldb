"""The access app's scheduled jobs (``data/jobs.py`` runs them): reminding whoever has a physical temp card or a key
ring to bring it back."""
import datetime

from django.utils import timezone

from data.jobs import daily, each
from events.tell import tell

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
    """Whoever has a key ring is reminded once it has been out its ring's set number of days, and again every that many
    days until it's back. Never its own officer (A16)."""
    today = timezone.localdate()

    def remind(ring):
        gap = datetime.timedelta(days=ring.remind_days)
        if today < ring.since + gap or (ring.reminded_on and today < ring.reminded_on + gap):
            return False
        if ring.officer is not None and ring.officer.acting() == ring.holder:
            return False
        if not KeyRing.objects.filter(pk=ring.pk, reminded_on=ring.reminded_on).update(reminded_on=today):
            return False
        tell([ring.holder], 'Please bring back key ring %s' % ring,
             "You have had LNL's key ring %s since %s. Please put it back in the lockbox, and check it in on the "
             "Keys page." % (ring, ring.since))
        return True

    rings = KeyRing.objects.filter(holder__isnull=False, since__isnull=False, remind_days__gt=0).select_related(
        'holder', 'officer')
    sent = each(rings, remind)
    return '%d reminder%s sent.' % (sent, '' if sent == 1 else 's') if sent else ''
