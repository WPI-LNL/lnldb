"""LNL's radios and members' own (``docs/plans/radios.md``).

LNL's are checked out of the multi unit charger (MUC) and back, as key rings are in the lockbox
(``access/lockbox.py``). Checking out or in ticks the radios in the charger; a hand-off happens away from
it, so it checks nothing. LNL's radios have no owner, so nobody is told of a move and nothing is sent however long one
is out (R3). A radio not ticked shows *Missing* until a later check ticks it, and the Repeater Manager group is told the
first time a check finds it missing, each in the ways they chose in Preferences, as the lockbox tells the President (R9)."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from events.models import get_host
from events.tell import tell_always
from helpers.challenges import still_here
from helpers.moves import missing_from

from .models import Radio, RadioChange, RadioMove

#: The groups whose members may take a radio or be handed one. ``accounts.use_radio``, which opens the Checkout page, is
#: granted to these and to Repeater Manager.
GROUPS = ('Active', 'Officer', 'Alumni')

#: The group told of radios missing from the charger.
MANAGERS = 'Repeater Manager'


#: What someone whose repeater access was revoked is told where they would agree to the guidelines or use a radio.
REVOKED = "Your repeater access was revoked. Ask the Repeater Manager."


def may_hold(user):
    """Whether they may take one of LNL's radios or be handed one: Active, an officer or an alum, and agreed to the
    repeater guidelines (R13)."""
    return user.is_active and user.repeater_ok and user.groups.filter(name__in=GROUPS).exists()


def record_agreement(user, answer):
    """Save someone's answer to the repeater guidelines: ``User.AGREED`` (dated today) or ``User.NOT_NOW``. Someone
    whose access was revoked can't answer again: the Repeater Manager gives it back on their profile."""
    if user.repeater_agreement == user.REVOKED:
        raise PermissionDenied(REVOKED)
    user.repeater_agreement = answer
    user.repeater_agreed_on = timezone.localdate() if answer == user.AGREED else None
    user.save(update_fields=['repeater_agreement', 'repeater_agreed_on'])


def expected_in_charger(radio):
    """The other radios that should be in the charger, to be ticked."""
    return Radio.objects.lnl().filter(checkout=True, holder__isnull=True).exclude(pk=radio.pk)


def allowed(radio, kind):
    """Whether the radio is where the move needs it: in the charger to go out, out to come back or change hands. Only
    a radio that can be checked out goes out; one that is out can always come back."""
    if kind == RadioMove.OUT:
        return radio.checkout and radio.holder_id is None
    return radio.holder_id is not None


def where_it_is(radio):
    """What to say when ``allowed`` refuses a move."""
    return "%s is %s." % (radio, "out" if radio.holder_id else "in the charger" if radio.checkout
                          else "not one that can be checked out")


@transaction.atomic
def move(radio, kind, by, in_charger, to=None, shown=None):
    """Check ``radio`` out to ``by``, in, or hand it off to ``to``, with ``in_charger`` the radios ticked as in the
    charger (ignored for a hand-off). ``shown`` is the pks (as text) the page asked about: a radio put back since isn't
    missing for want of a tick. Raises ValueError if the radio isn't where that needs it to be."""
    radio = Radio.objects.select_for_update().get(pk=radio.pk)
    if not allowed(radio, kind):
        raise ValueError(where_it_is(radio))
    if kind == RadioMove.OUT and not may_hold(by):
        raise ValueError("Only an Active member, officer or alum who has agreed to the repeater guidelines can take "
                         "a radio.")
    if kind == RadioMove.HAND_OFF and (to is None or to.pk == radio.holder_id):
        raise ValueError("Hand it off to someone other than who has it.")
    if kind == RadioMove.HAND_OFF and not may_hold(to):
        raise ValueError("%s isn't an Active member, officer or alum who has agreed to the repeater guidelines, so "
                         "can't be handed a radio." % to)
    if kind == RadioMove.HAND_OFF:
        in_charger, missing = [], set()
    else:
        missing = missing_from(expected_in_charger(radio), in_charger, shown)
    news = missing - flagged()  # already reported at the last check otherwise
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
    if news:
        _tell_missing(entry, news)
    return entry


def _tell_missing(entry, missing):
    managers = _managers()
    names = sorted(str(gone) for gone in missing)
    tell_always(managers, 'Radios missing from the charger: %s' % ', '.join(names),
                "When %s %s %s, on %s, these weren't in the charger:\n\n%s\n\nThe radio log: %s" % (
                    entry.by, entry.get_kind_display().lower(), entry.radio,
                    timezone.localtime(entry.on).strftime('%b %d %Y'), '\n'.join('- %s' % name for name in names),
                    get_host() + reverse('accounts:radio-checkout')))


def flagged():
    """Radios the last charger check found missing that are still meant to be in the charger."""
    last = RadioMove.objects.exclude(kind=RadioMove.HAND_OFF).first()
    return set(last.missing.filter(holder__isnull=True, checkout=True)) if last else set()


# --- Members' own radios (Phase 4, R15 and R16) -------------------------------------------------------------------

def _managers():
    return get_user_model().objects.filter(still_here(), groups__name=MANAGERS).distinct()


def _log(radio, kind, by, note='', to=None):
    return RadioChange.objects.create(radio=radio, kind=kind, by=by, to=to, note=note)


def _with_note(text, note):
    return text + ('\n\nNote: %s' % note if note else '')


def add(radio, owner, note=''):
    """Save a member's new radio, waiting for the Repeater Manager's approval, and tell them."""
    radio.owner, radio.status = owner, Radio.ASKED
    radio.save()
    _log(radio, RadioChange.ADDED, owner, note)
    tell_always(_managers(), 'Radio to approve: %s' % radio, _with_note(
        "%s added a radio: %s, serial %s.%s\n\nApprove or turn it down: %s" % (
            owner, radio, radio.serial or 'not given',
            ' They need help programming it.' if radio.needs_help else '',
            get_host() + reverse('accounts:radio-requests')), note))
    return radio


def may_transfer_to(person, radio):
    """Someone in LNL who has agreed to the repeater guidelines, other than the owner."""
    return person is not None and person.is_active and person.pk != radio.owner_id and person.is_lnl \
        and person.repeater_ok


@transaction.atomic
def ask_transfer(radio, by, to, note=''):
    """The owner asks to give their radio to another member; it waits for the Repeater Manager."""
    radio = Radio.objects.select_for_update().get(pk=radio.pk)
    if radio.status != Radio.ACTIVE or radio.transfer_to_id:
        raise ValueError("%s can't be transferred now." % radio)
    if not may_transfer_to(to, radio):
        raise ValueError("%s isn't in LNL or hasn't agreed to the repeater guidelines." % to)
    radio.transfer_to = to
    radio.save()
    _log(radio, RadioChange.TRANSFER_ASKED, by, note, to=to)
    tell_always(_managers(), 'Radio transfer to approve: %s' % radio, _with_note(
        "%s asked to transfer %s to %s. It needs reprogramming with %s's MDC.\n\nApprove or turn it down: %s" % (
            by, radio, to, to, get_host() + reverse('accounts:radio-requests')), note))
    return radio


@transaction.atomic
def retire(radio, by, note=''):
    """The owner takes their radio off the repeater, at once; a transfer waiting is dropped."""
    radio = Radio.objects.select_for_update().get(pk=radio.pk)
    if radio.status not in (Radio.ASKED, Radio.ACTIVE):
        raise ValueError("%s is already %s." % (radio, radio.get_status_display().lower()))
    radio.status, radio.transfer_to = Radio.RETIRED, None
    radio.save()
    _log(radio, RadioChange.RETIRED, by, note)
    return radio


@transaction.atomic
def decide(radio, by, approve, note=''):
    """The Repeater Manager approves or turns down a radio waiting to be added, or a transfer waiting; the owner is told,
    and for a transfer the new owner too."""
    radio = Radio.objects.select_for_update().get(pk=radio.pk)
    owner, to = radio.owner, radio.transfer_to
    taker = to or owner
    if approve and taker.repeater_agreement == taker.REVOKED:
        raise ValueError("%s's repeater access is revoked." % taker)
    if approve and not taker.is_active:
        raise ValueError("%s's account is deactivated." % taker)
    if radio.status == Radio.ASKED:
        radio.status = Radio.ACTIVE if approve else Radio.TURNED_DOWN
        kind = RadioChange.APPROVED if approve else RadioChange.TURNED_DOWN
        told, what = [owner], "Your radio %s was %s" % (radio, 'approved' if approve else 'turned down')
    elif to is not None:
        if approve:
            radio.owner = to
        radio.transfer_to = None
        kind = RadioChange.TRANSFERRED if approve else RadioChange.TRANSFER_TURNED_DOWN
        told = [owner, to]
        what = "The transfer of %s from %s to %s was %s" % (radio, owner, to, 'approved' if approve else 'turned down')
    else:
        raise ValueError("%s isn't waiting for a decision." % radio)
    radio.save()
    _log(radio, kind, by, note, to=to if kind in (RadioChange.TRANSFERRED, RadioChange.TRANSFER_TURNED_DOWN) else None)
    tell_always(told, what, _with_note("%s by %s.\n\nYour radios: %s" % (
        what, by, get_host() + reverse('accounts:radio-mine')), note))
    return radio


def waiting():
    """Members' radios waiting for the Repeater Manager: new ones, then transfers."""
    return Radio.objects.members().filter(Q(status=Radio.ASKED) | Q(status=Radio.ACTIVE, transfer_to__isnull=False))\
        .select_related('owner', 'transfer_to').order_by('pk')
