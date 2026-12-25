"""
Reminding crew chiefs to ask for a temp ID. A chief is covered for an event when, through all its days, they hold a
level that needs no temp ID (``TempIDSettings.covering``: Current Executive Board) or the temp ID level, or have a temp
ID asked for, approved or put in for those days (one put in stops counting when its access is taken away early). Someone made chief of a coming event who isn't covered is told once,
when they are put on (``signals.py``); the Temp IDs page lists the rest (``uncovered``).
"""
import datetime
from collections import defaultdict

from django.urls import reverse
from django.utils import timezone

from events.models import Position, get_host
from events.states import OFF
from events.tell import tell_always as tell

from .models import Access, TempIDRequest, TempIDSettings
from .tempids import around, held, held_by, may_ask, span, what_it_does

#: How far ahead the list of chiefs with no temp ID looks.
AHEAD = datetime.timedelta(days=60)
#: Access that still counts while it waits to go in; not access on its way out.
COUNTS = (Access.TO_REQUEST, Access.REQUESTED, Access.ACTIVE)
#: Access taken away early, or on its way out.
GONE = (Access.TO_REMOVE, Access.REMOVAL_REQUESTED, Access.REMOVED)


def cover(people, settings):
    """What decides cover for ``people``, read in three queries however many they are: by person, the end dates of
    their access that counts, and the days of their temp IDs."""
    levels = list(settings.covering.all()) + ([settings.level] if settings.level else [])
    access, asked = defaultdict(list), defaultdict(list)
    for person, ends in Access.objects.filter(person__in=people, level__in=levels, status__in=COUNTS).values_list(
            'person_id', 'ends'):
        access[person].append(ends)
    for person, starts, ends in TempIDRequest.objects.filter(
            person__in=people, status__in=TempIDRequest.OPEN + (TempIDRequest.DONE,)).exclude(
            # One put in whose access was taken away early covers nothing. A physical card has no access row.
            status=TempIDRequest.DONE, access__status__in=GONE).values_list(
            'person_id', 'starts', 'ends'):
        asked[person].append((starts, ends))
    return access, asked


def covered(person, days, settings, known=None):
    """Whether ``person`` is covered from ``days[0]`` to ``days[1]``. ``known`` is ``cover`` read already, for a
    list of people."""
    first, last = days
    access, asked = known or cover([person], settings)
    return any(ends is None or ends >= last for ends in access[person.pk]) or \
        any(starts <= first and ends >= last for starts, ends in asked[person.pk])


def ask_url(event, person=None):
    """The address of the form to ask for a temp ID for ``event``, filled in, for ``person`` when it isn't you."""
    return '%s?event=%d%s' % (reverse('access:temp-id-new'), event.pk, '&person=%d' % person.pk if person else '')


def remind(position):
    """Tell a newly made crew chief of a coming event to ask for a temp ID, unless they are covered or can't ask. Says
    whether it would be new or an extension, and when they hold the office level."""
    event, person = position.event, position.person
    settings = TempIDSettings.load()
    days = span([event])
    if settings.level is None or days is None or days[1] < timezone.localdate() or not may_ask(person) \
            or covered(person, days, settings):
        return False
    starts, ends = around(days, settings)
    does, now = what_it_does(TempIDRequest(person=person, starts=starts, ends=ends), settings.level)
    lines = ["You're crew chief of %s (%s). Your WPI ID doesn't open LNL's doors for it yet, so ask for a temp ID:"
             % (event.event_name, event.datetime_nice),
             get_host() + ask_url(event)]
    if does == 'extend':
        lines.append("You have one until %s; this would extend it." % now)
    if settings.office and held(person, settings.office):
        lines.append("You have %s, so if this event only needs the office, you don't need one." % settings.office)
    tell([person], 'Ask for a temp ID for %s' % event.event_name, '\n\n'.join(lines))
    return True


def uncovered(settings=None):
    """Crew chiefs of events in the next two months who aren't covered for them, as (position, holds the office level),
    soonest first. Empty until temp IDs are set up."""
    settings = settings or TempIDSettings.load()
    if settings.level is None:
        return []
    now = timezone.now()
    positions = Position.objects.filter(
        tier=Position.CHIEF, event__isnull=False, person__isnull=False, event__datetime_end__gte=now,
        event__datetime_start__lte=now + AHEAD).exclude(event__state__in=OFF).exclude(
        event__costs_billed=True).select_related(
        'event__kind', 'person').prefetch_related('event__occurrences').order_by('event__datetime_start')
    positions = list(positions)
    people = {position.person_id for position in positions}
    known = cover(people, settings)
    office = held_by(people, settings.office) if settings.office else {}
    rows, seen = [], set()
    for position in positions:
        if (position.person_id, position.event_id) in seen or position.event.is_test:
            continue
        seen.add((position.person_id, position.event_id))
        days = span([position.event])
        if days and not covered(position.person, days, settings, known):
            rows.append((position, position.person_id in office))
    return rows
