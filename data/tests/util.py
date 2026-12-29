"""The test case every app's view tests are built on (docs/develop/contribute.rst, "Views"), and ``grant`` to give
a user permissions, and ``sql_of`` to read the queries a test caught."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext


def grant(user, *codenames):
    """Gives ``user`` these permissions, by codename. A codename no model has, or two have, fails the test."""
    for codename in codenames:
        user.user_permissions.add(Permission.objects.get(codename=codename))


def sql_of(queries):
    """The SQL of each query a ``CaptureQueriesContext`` caught, with MySQL's backtick quotes made SQLite's double
    ones, so a test can look for ``FROM "events_event2019"`` on either database."""
    return [query['sql'].replace('`', '"') for query in queries]


class ViewTestCase(TestCase):
    """Signs in ``self.user``, who has no permissions until the test gives them some."""

    def setUp(self):
        # A throwaway login for tests; never a real account.
        self.credentials = {'username': 'testuser',
                            'password': '12345'}
        extra = {'email': 'abc@foo.com',
                 'is_staff': True,
                 'is_superuser': False,
                 'onboarded': True}
        extra.update(self.credentials)
        self.user = get_user_model().objects._create_user(**extra)
        self.user.save()

        self.client.force_login(self.user)

    def assertOk(self, response, status_code=200):
        """The page answered with this status, and nothing more: a test that cares what the page says checks that
        itself."""
        return self.assertEqual(response.status_code, status_code)

    # With DEBUG on, the permission library also looks up each permission it is asked about. Production doesn't.
    @override_settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False)
    def assertQueriesHold(self, url, add):
        """A page asks the database no more with five rows than with two. ``add(n)`` makes n more of its rows."""
        from events import terms
        from finance.models import reset_finance_cache
        from helpers.challenges import forget_roles

        def count():
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get(url))
            return len(queries)
        add(2)
        # These are kept for a minute. Begun here, it can't end between two counts and add a query to one of them.
        terms.forget()
        reset_finance_cache()
        forget_roles()
        count()  # the first look fills these and Django's own caches
        two = count()
        add(3)
        forget_roles()
        count()  # and fills them again, if the new rows emptied one
        self.assertEqual(count(), two)
