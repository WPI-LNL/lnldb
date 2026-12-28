"""
Temp IDs: someone's WPI ID added to the loaner level for some dates, usually to crew chief events. A member asks,
exec approve or decline, and whoever puts it into WPI's system marks it done, which makes or extends their access on
the level; or, for a physical temp ID, the approver hands one over (``hand_over``). Who is told of what is set by
position in ``TempIDSettings``.

Dates are only suggested, never limited, since a person reads every request (``docs/plans/access.md``, A7).
"""
import datetime

from django.db import transaction
from django.utils import timezone

from data.templatetags.lnldb_tags import short_day
from events.tell import link_to, tell_always as tell
from helpers.challenges import Role, has_role

from .models import Access, TempCard, TempCardLog, TempIDRequest, TempIDSettings


def may_ask(user):
    """Active members, officers and alumni may ask for a temp ID, for themselves."""
    return user.is_active and (
        user.is_superuser or has_role(user, Role.ACTIVE, Role.OFFICER, Role.ALUMNI))


def needs_card(person):
    """Alumni have no working WPI ID, so theirs is always a physical temp ID (A14)."""
    return has_role(person, Role.ALUMNI) and not has_role(person, Role.ACTIVE, Role.OFFICER)


def may_ask_for_others(user):
    """Whoever approves temp IDs may ask for one for someone else."""
    return user.has_perm('access.approve_tempidrequest')


def span(events):
    """The first and last day of ``events``, their occurrences included, in local time; None with no events."""
    moments = []
    for event in events:
        moments += [event.datetime_start, event.datetime_end]
        for part in event.occurrences.all():
            moments += [part.start, part.end]
    moments = [timezone.localtime(moment).date() for moment in moments if moment]
    return (min(moments), max(moments)) if moments else None


def suggest(events, settings=None):
    """The dates to suggest for ``events``: the set days before the first occurrence to the set days after the last
    (``TempIDSettings.days_before`` and ``days_after``)."""
    return around(span(events), settings)


def around(days, settings=None):
    """The dates to suggest for a ``span`` of days worked out already; None for no days."""
    if not days:
        return None
    settings = settings or TempIDSettings.load()
    return (days[0] - datetime.timedelta(days=settings.days_before),
            days[1] + datetime.timedelta(days=settings.days_after))


def held_by(people, level):
    """The access on ``level`` that each of ``people`` holds now (not removed, not past its end date), by person, in
    one query. Someone who holds none is left out."""
    return {access.person_id: access for access in Access.objects.held().filter(person__in=people, level=level)}


def held(person, level):
    """The person's access on ``level`` that is held now, or None."""
    return held_by([person], level).get(person.pk)


def what_it_does(request, level, known=None):
    """('new', None), ('extend', the end date now) or ('covered', the end date now): what putting it in means.
    ``known`` is ``held_by`` read already, for a list of requests."""
    if known is not None:
        access = known.get(request.person_id)
    else:
        access = held(request.person, level) if level else None
    if access is None:
        return 'new', None
    if access.ends is not None and access.ends < request.ends:
        return 'extend', access.ends
    return 'covered', access.ends


def _holders(positions):
    people = [position.acting() for position in positions]
    return list({person.pk: person for person in people if person}.values())


def _describe(request):
    return '%s, %s to %s%s.\n%s' % (
        request.person, short_day(request.starts), short_day(request.ends),
        (' Why: %s' % request.why) if request.why else '', link_to(request))


#: The statuses each step can be taken from.
STEPS = {
    'approve': (TempIDRequest.ASKED,),
    'decline': (TempIDRequest.ASKED,),
    'put-in': (TempIDRequest.APPROVED,),
    'hand-over': (TempIDRequest.APPROVED,),
    'withdraw': TempIDRequest.OPEN,
}


def whose(user, request, step):
    """Whether ``step`` is ``user``'s to take, wherever the request stands: it belongs to whoever approves, whoever puts
    temp IDs in, or the person asking."""
    if step == 'withdraw':
        return user in (request.person, request.asked_by)
    if step == 'put-in':
        return not request.physical and user.has_perm('access.put_in_tempidrequest')
    return step in STEPS and (request.physical or step != 'hand-over') and \
        user.has_perm('access.approve_tempidrequest')


def may(user, request, step):
    """Whether ``user`` may take ``step`` on ``request`` now: 'approve', 'decline', 'put-in', 'hand-over' or 'withdraw'.
    The request's page shows a button for each step this allows, and each press asks it again."""
    return whose(user, request, step) and request.status in STEPS[step]


def moved_on(request):
    """What to say when a step comes after someone else's answer."""
    return 'Nothing changed. This request now says: %s.' % request.stage


def _take(request, before, after):
    """Whether to take a step now: the request, read again with its row locked, is still at one of ``before``. False
    when it is already at ``after``, which is the same button pressed twice at once: the second press changes nothing
    and tells nobody again. Anything else is another answer that got there first, a ``ValueError`` with what to say."""
    now = TempIDRequest.objects.select_for_update().get(pk=request.pk)
    if now.status == after:
        return False
    if now.status not in before:
        raise ValueError(moved_on(now))
    return True


@transaction.atomic
def withdraw(request):
    """The person, or whoever asked for them, takes an open request back. Nobody is told."""
    if not _take(request, TempIDRequest.OPEN, TempIDRequest.WITHDRAWN):
        return
    request.status = TempIDRequest.WITHDRAWN
    request.save()


def asked(request):
    """Tell the positions that approve of a new request. Returns who was told: nobody while the positions are empty."""
    told = _holders(TempIDSettings.load().told_of_requests.all())
    tell(told, 'Temp ID request: %s' % request.person, 'A temp ID was asked for: %s' % _describe(request))
    return told


@transaction.atomic
def approve(request, user):
    """Approve a request, and tell the person and, unless it is a physical temp ID, whoever puts temp IDs in. Returns who
    was told to put it in or hand it over: nobody while the positions are empty, None when it was approved already."""
    if not _take(request, (TempIDRequest.ASKED,), TempIDRequest.APPROVED):
        return None
    request.status, request.decided_by, request.decided_on = TempIDRequest.APPROVED, user, timezone.now()
    request.save()
    if request.physical:
        # The approver hands the card over (A9), so no one else is told.
        tell([request.person], 'Your physical temp ID was approved',
             'Your physical temp ID for %s to %s was approved. %s will hand it to you.\n%s' % (
                 short_day(request.starts), short_day(request.ends), user, link_to(request)))
        return [user]
    told = _holders(TempIDSettings.load().told_to_put_in.all())
    tell(told, 'Temp ID to put in: %s' % request.person,
         'A temp ID was approved and is ready to put in: %s' % _describe(request))
    tell([request.person], 'Your temp ID was approved',
         'Your temp ID for %s to %s was approved. You will hear again once it is put in.\n%s' % (
             short_day(request.starts), short_day(request.ends), link_to(request)))
    return told


@transaction.atomic
def decline(request, user, because):
    """Turn a request down, and tell the person why."""
    if not _take(request, (TempIDRequest.ASKED,), TempIDRequest.DECLINED):
        return
    request.status, request.decided_by, request.decided_on = TempIDRequest.DECLINED, user, timezone.now()
    request.declined_because = because
    request.save()
    tell([request.person], 'Your temp ID was declined',
         'Your temp ID for %s to %s was declined: %s\n%s' % (short_day(request.starts), short_day(request.ends), because, link_to(request)))


@transaction.atomic
def put_in(request, user):
    """Mark it put into WPI's system, and make or extend the person's access on the loaner level, active until its end
    date (or later, if they already had it longer)."""
    if not _take(request, (TempIDRequest.APPROVED,), TempIDRequest.DONE):
        return TempIDRequest.objects.get(pk=request.pk).access
    settings = TempIDSettings.load()
    access, made = Access.objects.select_for_update().get_or_create(
        person=request.person, level=settings.level,
        defaults={'status': Access.ACTIVE, 'ends': request.ends})
    if not made:
        # Held access with no end date keeps none
        if not access.held:
            access.ends = request.ends
        elif access.ends:
            access.ends = max(access.ends, request.ends)
        access.status = Access.ACTIVE
        access.save()
    if settings.reason:
        access.reasons.add(settings.reason)
    request.status, request.put_in_by, request.put_in_on = TempIDRequest.DONE, user, timezone.now()
    request.access = access
    request.save()
    tell([request.person], 'Your temp ID is in',
         'Your temp ID is in WPI\'s system: your WPI ID opens LNL\'s doors from %s to %s.\n%s' % (
             short_day(request.starts), short_day(request.ends), link_to(request)))
    return access


@transaction.atomic
def hand_over(request, card, user):
    """Give the person a stored physical temp ID for an approved request, which finishes it."""
    if not _take(request, (TempIDRequest.APPROVED,), TempIDRequest.DONE):
        raise ValueError('%s already has a card for this request.' % request.person)
    card = TempCard.objects.select_for_update().get(pk=card.pk)
    if card.state != TempCard.STORED:
        raise ValueError('%s is not stored.' % card)
    card.state, card.holder, card.since, card.reminded_on = TempCard.OUT, request.person, timezone.localdate(), None
    card.save()
    TempCardLog.objects.create(card=card, by=user, state=card.state, holder=card.holder)
    request.status, request.put_in_by, request.put_in_on, request.card = TempIDRequest.DONE, user, timezone.now(), card
    request.save()
    tell([request.person], 'Your physical temp ID: %s' % card,
         'You have physical temp ID %s for %s to %s. Give it back to an officer once you are done.\n%s' % (
             card, short_day(request.starts), short_day(request.ends), link_to(request)))


#: What each change to a card does: the states it can come from, and the state it goes to.
CARD_CHANGES = {
    'returned': ((TempCard.OUT,), TempCard.STORED),
    'lost': ((TempCard.OUT, TempCard.STORED), TempCard.LOST),
    'found': ((TempCard.LOST,), TempCard.STORED),
}


@transaction.atomic
def change_card(card, change, user):
    """Mark a card returned, lost or found, and log it. False if it can't from the state it is in."""
    card = TempCard.objects.select_for_update().get(pk=card.pk)
    sources, state = CARD_CHANGES[change]
    if card.state not in sources:
        return False
    card.state, card.holder, card.reminded_on = state, None, None
    card.since = timezone.localdate() if state == TempCard.LOST else None
    card.save()
    TempCardLog.objects.create(card=card, by=user, state=state)
    return True
