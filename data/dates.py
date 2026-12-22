"""Days and moments. Times are stored in UTC, and a day here is a day where LNL is."""
import datetime

from django.utils import timezone


def midnight(day):
    """The moment a day begins where LNL is. Compare a stored time with it, never with a ``__date`` lookup: on a MySQL
    without its time-zone tables that lookup matches nothing and raises no error, and it can't use an index."""
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


def day_end(day):
    """The moment a day is over, which is the next day's midnight: what starts before it starts by the end of the day.
    The last day there is (9999-12-31, which people type for "no end") has no next one, so its own midnight stands."""
    return midnight(day + datetime.timedelta(days=1) if day < datetime.date.max else day)
