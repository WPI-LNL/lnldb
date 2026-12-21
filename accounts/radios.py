"""Checking LNL's radios out of the multi unit charger (MUC) and back (``docs/plans/radios.md``), as key rings are in
the lockbox (``access/lockbox.py``). Checking out or in ticks the radios in the charger; a hand-off happens away from
it, so it checks nothing. Radios have no owner, so nobody is told and nothing is sent however long one is out (R3); a
radio not ticked shows *Missing* until a later check ticks it."""
from django.db import transaction
from django.utils import timezone

from .models import Radio, RadioMove

#: The groups whose members may take a radio or be handed one (``accounts.use_radio`` is granted to the same ones).
GROUPS = ('Active', 'Officer', 'Alumni')

#: The button and page title for each move.
VERBS = {RadioMove.OUT: "Check out", RadioMove.IN: "Check in", RadioMove.HAND_OFF: "Hand off"}


def may_hold(user):
    return user.groups.filter(name__in=GROUPS).exists()


def expected_in_charger(radio):
    """The other radios that should be in the charger, to be ticked."""
    return Radio.objects.filter(checkout=True, holder__isnull=True).exclude(pk=radio.pk)


def allowed(radio, kind):
    """Whether the radio is where the move needs it: in the charger to go out, out to come back or change hands. Only
    a radio that can be checked out goes out; one that is out can always come back."""
    if kind == RadioMove.OUT:
        return radio.checkout and radio.holder_id is None
    return radio.holder_id is not None


@transaction.atomic
def move(radio, kind, by, in_charger, to=None):
    """Check ``radio`` out to ``by``, in, or hand it off to ``to``, with ``in_charger`` the radios ticked as in the
    charger (ignored for a hand-off). Raises ValueError if the radio isn't where that needs it to be."""
    radio = Radio.objects.select_for_update().get(pk=radio.pk)
    if not allowed(radio, kind):
        raise ValueError("%s is %s." % (radio, "out" if radio.holder_id else "in the charger" if radio.checkout
                                        else "not one that can be checked out"))
    if kind == RadioMove.HAND_OFF and (to is None or to.pk == radio.holder_id):
        raise ValueError("Hand it off to someone other than who has it.")
    if kind == RadioMove.HAND_OFF and not may_hold(to):
        raise ValueError("%s isn't an Active member, officer or alum, so can't be handed a radio." % to)
    if kind == RadioMove.HAND_OFF:
        in_charger, missing = [], set()
    else:
        missing = set(expected_in_charger(radio)) - set(in_charger)
    to = by if kind == RadioMove.OUT else None if kind == RadioMove.IN else to
    entry = RadioMove.objects.create(kind=kind, radio=radio, by=by, to=to)
    entry.in_charger.set(in_charger)
    entry.missing.set(missing)

    radio.holder = to
    if kind == RadioMove.OUT:
        radio.since = timezone.localdate()
    elif kind == RadioMove.IN:
        radio.since = None
    # A hand-off keeps ``since``: the radio is still out of the charger.
    radio.save()
    return entry


def flagged():
    """Radios the last charger check found missing that are still meant to be in the charger."""
    last = RadioMove.objects.exclude(kind=RadioMove.HAND_OFF).first()
    return set(last.missing.filter(holder__isnull=True, checkout=True)) if last else set()
