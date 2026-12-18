"""The lockbox (``docs/plans/access.md``, A10, A11, A13, A16): checking a key ring out, in or handing it off. Each move
ticks the rings in the box, tells the ring's officer, and tells exec of a ring missing from the box or a seal gone."""
from django.db import transaction
from django.utils import timezone

from events.tell import tell, tell_exec

from .models import BoxEvent, KeyRing

#: The button and page title for each move.
VERBS = {BoxEvent.OUT: "Check out", BoxEvent.IN: "Check in", BoxEvent.HAND_OFF: "Hand off"}


def may_set_reminder(user, ring):
    """The ring's officer sets its reminder (A16); whoever may change rings can too."""
    return user.has_perm('access.change_keyring') or (ring.officer is not None and ring.officer.acting() == user)


def expected_in_box(ring):
    """The other rings that should be in the box, to be ticked."""
    return KeyRing.objects.filter(holder__isnull=True).exclude(pk=ring.pk)


def allowed(ring, kind):
    return (ring.holder is None) == (kind == BoxEvent.OUT)


@transaction.atomic
def move(ring, kind, by, in_box, to=None, seal_there=None):
    """Check ``ring`` out to ``by``, in, or hand it off to ``to``, with ``in_box`` the rings ticked as in the box.
    Raises ValueError if the ring isn't where that needs it to be."""
    ring = KeyRing.objects.select_for_update().select_related('officer').get(pk=ring.pk)
    if not allowed(ring, kind):
        raise ValueError("Key ring %s is %s." % (ring, "in the box" if ring.holder is None else "out"))
    if kind == BoxEvent.HAND_OFF and (to is None or to == ring.holder):
        raise ValueError("Hand it off to someone other than who has it.")
    missing = set(expected_in_box(ring)) - set(in_box)
    to = by if kind == BoxEvent.OUT else None if kind == BoxEvent.IN else to
    event = BoxEvent.objects.create(kind=kind, ring=ring, by=by, to=to,
                                    seal_there=seal_there if kind == BoxEvent.IN and ring.sealed else None)
    event.in_box.set(in_box)
    event.missing.set(missing)

    ring.holder = to
    if kind == BoxEvent.OUT:
        ring.since, ring.reminded_on = timezone.localdate(), None
    elif kind == BoxEvent.IN:
        ring.since = ring.reminded_on = None
    # A hand-off keeps ``since``: the ring is still out of the box, so its reminders carry on to the new holder.
    ring.save()

    officer = ring.officer.acting() if ring.officer else None
    if kind != BoxEvent.IN and officer is not None and officer not in (by, to):
        tell([officer], 'Key ring %s %s' % (ring, event.get_kind_display().lower()),
             "%s %s." % (by, "took key ring %s out of the lockbox" % ring if kind == BoxEvent.OUT
                         else "handed key ring %s to %s" % (ring, to)))
    problems = ["%s should have been in the box and wasn't ticked." % gone for gone in sorted(missing, key=str)]
    if event.seal_there is False:
        problems.append("The seal on %s (No. %s) wasn't there when it was checked in." % (ring, ring.seal))
    if problems:
        tell_exec('Lockbox: %s' % ('rings missing' if missing else 'seal gone'),
                  "When %s %s key ring %s, on %s:\n\n%s" % (
                      by, event.get_kind_display().lower(), ring, timezone.localtime(event.on).strftime('%b %d %Y'),
                      '\n'.join(problems)))
    return event


def flagged():
    """Rings the last box check found missing that are still meant to be in the box."""
    last = BoxEvent.objects.first()
    return set(last.missing.filter(holder__isnull=True)) if last else set()
