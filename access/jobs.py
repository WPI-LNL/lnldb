"""The access app's scheduled jobs (``data/jobs.py`` runs them): reminding whoever has a physical temp ID to bring it
back, and telling a key ring's owner who still has it."""
import datetime

from django.utils import timezone

from data.jobs import daily, each
from data.templatetags.lnldb_tags import short_day
from events.tell import tell_now, ways
from helpers.challenges import still_here

from .models import KeyRing, TempCard, TempIDSettings


def _report(sent):
    """What a job says it did; nothing when it sent nothing."""
    return '%d reminder%s sent.' % (sent, '' if sent == 1 else 's') if sent else ''


def _remind(row, person, today, subject, body):
    """Remind someone about a card or a ring, and note the day on it. It is noted before they are told, so a run cut
    short can't remind twice in a day, and put back when telling them fails, so the next run tries again. Someone who
    asked for neither email nor Slack still gets the email."""
    this = type(row).objects.filter(pk=row.pk)
    if not this.filter(reminded_on=row.reminded_on).update(reminded_on=today):
        return False
    try:
        tell_now({person: ways(person) or ['email']}, subject, body)
    except Exception:
        this.update(reminded_on=row.reminded_on)
        raise
    return True


@daily('remind-physical-temp-ids', hour=10)
def remind_physical_temp_ids():
    """Whoever has a physical temp ID is reminded once its request's end date is the set number of days past, and
    again every that many days until it's back. Not someone whose account is deactivated: the Physical temp IDs page still
    shows they have it."""
    days = TempIDSettings.load().card_reminder_days
    if not days:
        return ''
    gap, today = datetime.timedelta(days=days), timezone.localdate()

    def remind(card):
        loan = card.loan
        if loan is None or today < loan.ends + gap or (card.reminded_on and today < card.reminded_on + gap):
            return False
        return _remind(card, card.holder, today, 'Bring back physical temp ID %s' % card,
                       'You still have LNL\'s physical temp ID %s, which was for %s to %s. Give it back to an officer.' % (
                           card, short_day(loan.starts), short_day(loan.ends)))

    return _report(each(TempCard.objects.filter(still_here('holder__'), state=TempCard.OUT).select_related('holder'),
                        remind))


@daily('remind-key-rings', hour=10)
def remind_key_rings():
    """A key ring's owner is reminded who has it once it has been out the ring's set number of days, and again every
    that many days until it's back, so they can get it back. Not when the owner has it, and not for a ring with no
    owner (A16) or one whose account is deactivated."""
    today = timezone.localdate()

    def remind(ring):
        gap = datetime.timedelta(days=ring.remind_days)
        if today < ring.since + gap or (ring.reminded_on and today < ring.reminded_on + gap):
            return False
        if ring.owner_id == ring.holder_id:
            return False
        return _remind(ring, ring.owner, today, 'Key ring %s is still out' % ring,
                       "Your key ring %s has been out of the lockbox since %s and is with %s. It should be put back and "
                       "checked in on the Keys page." % (ring, short_day(ring.since), ring.holder))

    rings = KeyRing.objects.filter(still_here('owner__'), holder__isnull=False, since__isnull=False,
                                   remind_days__gt=0).select_related('holder', 'owner')
    return _report(each(rings, remind))
