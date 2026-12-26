"""The lockbox (``docs/plans/access.md``, A11, A13, A16): checking a key ring out, in or handing it off. Checking out or
in ticks the rings in the box and tells the President of a ring missing from it; a hand-off happens away from the box, so
it checks nothing. The ring's owner is told when it goes out or changes hands."""
from django.db import transaction
from django.utils import timezone

from events.tell import tell_always as tell, tell_president
from helpers.moves import missing_from

from .models import BoxEvent, KeyRing

#: The groups whose members may take a ring or be handed one (``access.use_keyring`` is granted to the same ones).
GROUPS = ('Active', 'Officer', 'Alumni')


def may_set_reminder(user, ring):
    """The ring's owner sets its reminder (A16); whoever may change rings can too."""
    return user.has_perm('access.change_keyring') or (ring.owner_id is not None and ring.owner_id == user.pk)


def may_hold(user):
    """Whether they are in a group whose members may take a ring."""
    return user.is_active and user.groups.filter(name__in=GROUPS).exists()


def expected_in_box(ring):
    """The other rings that should be in the box, to be ticked."""
    return KeyRing.objects.filter(holder__isnull=True).exclude(pk=ring.pk)


def allowed(ring, kind):
    """Whether the ring is where the move needs it: in the box to go out, out to come back or change hands."""
    return (ring.holder is None) == (kind == BoxEvent.OUT)


def where_it_is(ring):
    """What to say when ``allowed`` refuses a move."""
    return "Key ring %s is %s." % (ring, "in the box" if ring.holder is None else "out")


@transaction.atomic
def move(ring, kind, by, in_box, to=None, shown=None):
    """Check ``ring`` out to ``by``, in, or hand it off to ``to``, with ``in_box`` the rings ticked as in the box
    (ignored for a hand-off). ``shown`` is the pks (as text) the page asked about: a ring put back since isn't missing
    for want of a tick. Raises ValueError if the ring isn't where that needs it to be."""
    ring = KeyRing.objects.select_for_update().select_related('owner').get(pk=ring.pk)
    if not allowed(ring, kind):
        raise ValueError(where_it_is(ring))
    if kind == BoxEvent.HAND_OFF and (to is None or to == ring.holder):
        raise ValueError("Hand it off to someone other than who has it.")
    if kind == BoxEvent.HAND_OFF and not may_hold(to):
        raise ValueError("%s isn't an Active member, officer or alum, so can't be handed a ring." % to)
    if kind == BoxEvent.HAND_OFF:
        in_box, missing = [], set()
    else:
        missing = missing_from(expected_in_box(ring), in_box, shown)
    to = by if kind == BoxEvent.OUT else None if kind == BoxEvent.IN else to
    event = BoxEvent.objects.create(kind=kind, ring=ring, by=by, to=to)
    event.in_box.set(in_box)
    event.missing.set(missing)

    ring.holder = to
    if kind == BoxEvent.OUT:
        ring.since, ring.reminded_on = timezone.localdate(), None
    elif kind == BoxEvent.IN:
        ring.since = ring.reminded_on = None
    # A hand-off keeps ``since``: the ring is still out of the box, so its reminders carry on to the new holder.
    ring.save()

    owner = ring.owner
    if kind != BoxEvent.IN and owner is not None and owner not in (by, to):
        tell([owner], 'Key ring %s %s' % (ring, event.get_kind_display().lower()),
             "%s %s." % (by, "took key ring %s out of the lockbox" % ring if kind == BoxEvent.OUT
                         else "handed key ring %s to %s" % (ring, to)))
    problems = ["%s should have been in the box and wasn't ticked." % gone for gone in sorted(missing, key=str)]
    if problems:
        tell_president('Lockbox: rings missing',
                       "When %s %s key ring %s, on %s:\n\n%s" % (
                           by, event.get_kind_display().lower(), ring,
                           timezone.localtime(event.on).strftime('%b %d %Y'), '\n'.join(problems)))
    return event


def flagged():
    """Rings the last box check found missing that are still meant to be in the box."""
    last = BoxEvent.objects.exclude(kind=BoxEvent.HAND_OFF).first()
    return set(last.missing.filter(holder__isnull=True)) if last else set()
