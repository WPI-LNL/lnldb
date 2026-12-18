"""The access app's scheduled jobs (``data/jobs.py`` runs them): reminding whoever has a physical temp card to bring it
back."""
import datetime

from django.utils import timezone

from data.jobs import daily, each
from events.tell import tell

from .models import TempCard, TempIDSettings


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
