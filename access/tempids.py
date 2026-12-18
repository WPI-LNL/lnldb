"""
Temp IDs: someone's WPI ID added to the loaner level for some dates, usually to crew chief events. A member asks,
exec approve or decline, and whoever puts it into WPI's system marks it done, which makes or extends their access on
the level. Who is told of what is set by position in ``TempIDSettings``.

Dates are only suggested, never limited, since a person reads every request (``docs/plans/access.md``, A7).
"""
import datetime

from django.db import transaction
from django.utils import timezone

from events.tell import link_to, tell

from .models import Access, TempIDRequest, TempIDSettings

#: Before the first occurrence, for setup and for the time it takes to be put in; after the last, for strike.
BEFORE, AFTER = datetime.timedelta(days=7), datetime.timedelta(days=2)


def may_ask(user):
    """Active members and officers may ask for a temp ID, for themselves."""
    return user.is_authenticated and (user.is_superuser or user.groups.filter(name__in=('Active', 'Officer')).exists())


def may_ask_for_others(user):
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


def suggest(events):
    """The dates to suggest for ``events``: a week before the first occurrence to two days after the last."""
    days = span(events)
    return (days[0] - BEFORE, days[1] + AFTER) if days else None


def held(person, level):
    """The person's access on ``level`` that is held now (not removed, not past its end date), or None."""
    today = datetime.date.today()
    access = Access.objects.filter(person=person, level=level, status__in=Access.HOLDING).first()
    if access and (access.ends is None or access.ends >= today):
        return access
    return None


def what_it_does(request, level):
    """('new', None), ('extend', the end date now) or ('covered', the end date now): what putting it in means."""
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
        request.person, request.starts, request.ends,
        (' Why: %s' % request.why) if request.why else '', link_to(request))


def asked(request):
    """Tell the positions that approve of a new request."""
    tell(_holders(TempIDSettings.load().told_of_requests.all()), 'Temp ID request: %s' % request.person,
         'A temp ID was asked for: %s' % _describe(request))


@transaction.atomic
def approve(request, user):
    request.status, request.decided_by, request.decided_on = TempIDRequest.APPROVED, user, timezone.now()
    request.save()
    tell(_holders(TempIDSettings.load().told_to_put_in.all()), 'Temp ID to put in: %s' % request.person,
         'A temp ID was approved and is ready to put in: %s' % _describe(request))
    tell([request.person], 'Your temp ID was approved',
         'Your temp ID for %s to %s was approved. You will hear again once it is put in.\n%s' % (
             request.starts, request.ends, link_to(request)))


@transaction.atomic
def decline(request, user, because):
    request.status, request.decided_by, request.decided_on = TempIDRequest.DECLINED, user, timezone.now()
    request.declined_because = because
    request.save()
    tell([request.person], 'Your temp ID was declined',
         'Your temp ID for %s to %s was declined: %s\n%s' % (request.starts, request.ends, because, link_to(request)))


@transaction.atomic
def put_in(request, user):
    """Mark it put into WPI's system, and make or extend the person's access on the loaner level, active until its end
    date (or later, if they already had it longer)."""
    settings = TempIDSettings.load()
    access, made = Access.objects.select_for_update().get_or_create(
        person=request.person, level=settings.level,
        defaults={'status': Access.ACTIVE, 'ends': request.ends})
    if not made:
        still = access.status in Access.HOLDING and (access.ends is None or access.ends >= datetime.date.today())
        access.ends = max(access.ends, request.ends) if still and access.ends else (None if still else request.ends)
        access.status = Access.ACTIVE
        access.save()
    if settings.reason:
        access.reasons.add(settings.reason)
    request.status, request.put_in_by, request.put_in_on = TempIDRequest.DONE, user, timezone.now()
    request.access = access
    request.save()
    tell([request.person], 'Your temp ID is in',
         'Your temp ID is in WPI\'s system: your WPI ID opens the loaner level\'s doors from %s to %s.\n%s' % (
             request.starts, request.ends, link_to(request)))
    return access
