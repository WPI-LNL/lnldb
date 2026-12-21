"""Addresses production had before 2026-12-17 that someone may have saved: each still opens its page."""
from django.contrib.sites.models import Site
from django.test import TestCase

from data.models import ResizedRedirect


class OldAddressTests(TestCase):

    def test_each_sends_you_on(self):
        for old, new in [
                ('/db/events/mk/', '/db/events/new/'),
                ('/db/projection/mk/', '/db/projection/projectionists/new/'),
                ('/db/projection/list/', '/db/projection/projectionists/'),
                ('/db/projection/list/other/', '/db/projection/projectionists/simple/'),
                ('/db/projection/bulk/', '/db/projection/projectionists/bulk-update/'),
                ('/db/projection/bulkevents/?semester=A', '/db/projection/films/bulk-add/?semester=A'),
                ('/db/projection/list/detail/pdf/', '/db/projection/projectionists/pdf/'),
                ('/db/projection/update/3/', '/db/projection/projectionists/3/edit/'),
                ('/db/projection/rm/3/', '/db/projection/projectionists/3/delete/'),
                ('/db/projection/training/3/update/', '/db/projection/training/3/edit/'),
                ('/my/events/5/hours/mk/', '/my/events/5/hours/new/'),
                ('/db/members/3/set_password/', '/db/members/3/set-password/')]:
            with self.subTest(old):
                self.assertRedirects(self.client.get(old), new, status_code=301, fetch_redirect_response=False)

    def test_one_added_in_the_admin_answers_with_or_without_its_slash(self):
        ResizedRedirect.objects.create(site=Site.objects.get_current(), old_path='/old-page/', new_path='/db/')
        for old in ('/old-page/', '/old-page'):
            self.assertRedirects(self.client.get(old), '/db/', fetch_redirect_response=False)
        self.assertEqual(self.client.get('/other-page').status_code, 404)
