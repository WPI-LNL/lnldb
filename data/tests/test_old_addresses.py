"""Addresses production had before 2026-12-17 that someone may have saved: each still opens its page."""
from django.test import TestCase


class OldAddressTests(TestCase):

    def test_each_sends_you_on(self):
        for old, new in [
                ('/db/events/mk/', '/db/events/new/'),
                ('/db/projection/mk/', '/db/projection/projectionists/new/'),
                ('/db/projection/list/', '/db/projection/projectionists/'),
                ('/db/projection/list/other/', '/db/projection/projectionists/simple/'),
                ('/db/projection/bulk/', '/db/projection/projectionists/bulk-update/'),
                ('/db/projection/bulkevents/?semester=A', '/db/projection/films/bulk-add/?semester=A'),
                ('/my/events/5/hours/mk/', '/my/events/5/hours/new/'),
                ('/db/members/3/set_password/', '/db/members/3/set-password/')]:
            with self.subTest(old):
                self.assertRedirects(self.client.get(old), new, status_code=301, fetch_redirect_response=False)
