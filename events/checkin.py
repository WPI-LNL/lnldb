"""When crew can check in to an event, and how long they worked.

Check-in is on the event, never on one of its occurrences. It opens at the earliest start among the event, its
occurrences and any chief setup time still recorded, and closes five hours after the latest end among them. There is no
extra time before the earliest start: for crew to check in at setup, the event needs a Setup occurrence.
"""
import datetime
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from events.models import Event2019
from events.visibility import LISTED

#: How long after the end crew can still check in or out.
GRACE = datetime.timedelta(hours=5)


def opens_at(event):
    """When check-in opens for this event."""
    starts = [event.datetime_start]
    starts += event.occurrences.values_list('start', flat=True)
    starts += event.ccinstances.filter(setup_start__isnull=False).values_list('setup_start', flat=True)
    return min(starts)


def last_end(event):
    """The latest end among the event and its occurrences."""
    return max([event.datetime_end, *event.occurrences.values_list('end', flat=True)])


def closes_at(event):
    """When check-in closes for this event."""
    return last_end(event) + GRACE


def open_events(now=None):
    """The events crew can check in to now, whoever is asking. The same rule as ``opens_at`` and ``closes_at``, in one
    query."""
    now = now or timezone.now()
    return Event2019.objects.filter(
        Q(datetime_start__lte=now) | Q(occurrences__start__lte=now) | Q(ccinstances__setup_start__lte=now),
        approved=True, kind__checkin_allowed=True, visibility__in=LISTED, closed=False, cancelled=False,
    ).filter(
        Q(datetime_end__gt=now - GRACE) | Q(occurrences__end__gt=now - GRACE)
    ).distinct()


def hours_between(start, end):
    """Hours worked between two times, rounded down to the quarter hour. A shift past midnight, or longer than a day,
    counts in full."""
    quarters = int(max((end - start).total_seconds(), 0) // 900)
    return Decimal(quarters) / 4
