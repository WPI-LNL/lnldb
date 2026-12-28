"""When crew can check in to an event, and how long they worked.

Check-in is on the event, never on one of its occurrences. It opens at the earliest start among the event and its
occurrences, and closes some hours after the latest end among them (``EventRules.check_in_hours``). There is no extra
time before the earliest start: for crew to check in at setup, the event needs a Setup occurrence.
"""
import datetime
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from events.models import Event2019, EventRules
from events.states import OFF, UNDER_WAY


def grace():
    """How long after the end crew can still check in or out."""
    return datetime.timedelta(hours=EventRules.load().check_in_hours)


def opens_at(event):
    """When check-in opens for this event."""
    return min([event.datetime_start, *(part.start for part in event.occurrences.all())])


def opened_by(event):
    """The occurrence check-in opens with, such as its setup, or None when the event's own start comes first."""
    first = min(event.occurrences.all(), key=lambda part: part.start, default=None)
    return first if first is not None and first.start < event.datetime_start else None


def next_open(events, now=None):
    """Of these events, the one whose check-in opens soonest after now, with when, or (None, None)."""
    now = now or timezone.now()
    found = [(opens_at(event), event) for event in events]
    found = [(at, event) for at, event in found if at > now]
    return min(found, key=lambda pair: pair[0], default=(None, None))[::-1]


def last_end(event):
    """The latest end among the event and its occurrences."""
    return max([event.datetime_end, *(part.end for part in event.occurrences.all())])


def closes_at(event):
    """When check-in closes for this event."""
    return last_end(event) + grace()


def _still_on(now):
    """``closes_at`` hasn't come yet, as a filter."""
    since = now - grace()
    return Q(datetime_end__gt=since) | Q(occurrences__end__gt=since)


def not_over(events, now=None):
    """Of these events, the ones still to come, still going, or whose crew can still check in. Closing one would stop that:
    a closed event takes no sign-ups and no check-ins, only check-outs. An event that was called off is over whatever its
    date."""
    return events.filter(_still_on(now or timezone.now()), costs_billed=False).exclude(state__in=OFF).distinct()


def open_events(now=None):
    """The events with check-in open now. The same rule as ``opens_at`` and ``closes_at``, in one query. Who can check in
    to each is ``events.crew.may_check_in``."""
    now = now or timezone.now()
    return Event2019.objects.filter(
        Q(datetime_start__lte=now) | Q(occurrences__start__lte=now),
        UNDER_WAY, kind__checkin_allowed=True,
    ).filter(_still_on(now)).distinct()


def hours_between(start, end):
    """Hours worked between two times, rounded down to the quarter hour. A shift past midnight, or longer than a day,
    counts in full."""
    quarters = int(max((end - start).total_seconds(), 0) // 900)
    return Decimal(quarters) / 4
