"""Days and moments. Times are stored in UTC, and a day here is a day where LNL is."""
import datetime

from django.utils import timezone


def midnight(day):
    """The moment a day begins where LNL is. Compare a stored time with it, never with a ``__date`` lookup: on a MySQL
    without its time-zone tables that lookup matches nothing and raises no error, and it can't use an index."""
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))
