"""The test case every app's view tests are built on (docs/develop/contribute.rst, "Views")."""
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext


@override_settings(TEMPLATE_STRING_IF_INVALID='TEMPLATE_WARNING [%s]')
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

    def assertOk(self, response, status_code=200, binary=False):
        """The page answered with this status. ``binary`` is for a file, whose text isn't read.

        It was also meant to fail when a template used a variable it wasn't given, and never does:
        ``TEMPLATE_STRING_IF_INVALID`` above is a setting Django dropped in 1.10, so no page ever says
        ``TEMPLATE_WARNING``."""
        if binary:
            return self.assertEqual(response.status_code, status_code)
        else:
            return self.assertNotContains(response, "TEMPLATE_WARNING", status_code)

    # With DEBUG on, the permission library also looks up each permission it is asked about. Production doesn't.
    @override_settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False)
    def assertQueriesHold(self, url, add):
        """A page asks the database no more with five rows than with two. ``add(n)`` makes n more of its rows."""
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get(url))
            return len(queries)
        add(2)
        count()  # the first look fills Django's own caches
        two = count()
        add(3)
        self.assertEqual(count(), two)
