"""Helpers that several of events' test modules use. The factories are in ``generators.py``."""
import datetime

from django.contrib.auth.models import Permission
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.states import State

from .generators import Event2019Factory, UserFactory

DAY = datetime.timedelta(days=1)


class EventViewTestCase(ViewTestCase):
    def allow(self, *codenames):
        """Gives the signed-in user these permissions, from any app."""
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))


def person(**values):
    """Someone with no permissions of their own, as most people on a crew are."""
    return UserFactory.create(is_superuser=False, **values)


def over(days=1, **values):
    """An event that happened and ended at noon some days ago."""
    end = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0) - days * DAY
    return Event2019Factory.create(**dict(dict(event_name='Spring Gala', state=State.HAPPENED,
                                               datetime_start=end - DAY / 8, datetime_end=end), **values))


def day(n, hour=0, minute=0):
    """A local time ``n`` days from today, on the hour unless given a minute."""
    return (timezone.localtime() + datetime.timedelta(days=n)).replace(hour=hour, minute=minute, second=0, microsecond=0)
