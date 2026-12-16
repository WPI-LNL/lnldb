from django.contrib.auth.models import Group, Permission
import logging
import json
from django.shortcuts import reverse
from django.utils import timezone
from .util import ViewTestCase
from events.tests.generators import UserFactory, LocationFactory, OrgFactory, ServiceFactory, CategoryFactory, \
    Event2019Factory
from events.models import Extra, ServiceInstance


logging.disable(logging.WARNING)


class DataViewsTestCase(ViewTestCase):
    def test_maintenance(self):
        self.assertOk(self.client.get(reverse("maintenance")))

    def test_search(self):
        self.assertOk(self.client.get(reverse("search")))

        ellen = UserFactory.create(password="123", first_name="Ellen")
        ellen.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))

        self.assertContains(self.client.get(reverse("search"), {'q': 'ell'}), "Ellen")

    def test_search_shows_only_what_you_may_open(self):
        """ The old search listed every member, client and event to anyone signed in. """
        ellen = UserFactory.create(password="123", first_name="Ellen")
        ellen.groups.add(Group.objects.get_or_create(name='Active')[0])
        response = self.client.get(reverse("search"), {'q': 'ell'})
        self.assertOk(response)
        self.assertNotContains(response, "Ellen")

    def test_members_cannot_find_non_members_without_view_user(self):
        UserFactory.create(password="123", first_name="Ellery")
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))
        self.assertNotContains(self.client.get(reverse("search"), {'q': 'ellery'}), "Ellery")


class ErrorPreviewTests(ViewTestCase):
    """The error pages on purpose, for looking at in development (``data.views.error_preview``)."""

    def test_each_page_with_its_status(self):
        from django.test import RequestFactory
        from data.views import error_preview
        request = RequestFactory().get('/')
        request.user = self.user
        for code, words in (('403', 'Please take a step back'), ('404', 'What are you looking for?'),
                            ('405', "That can't be done here"), ('500', "I don't know what went wrong!")):
            response = error_preview(request, code)
            self.assertEqual(response.status_code, int(code))
            self.assertIn(words, response.content.decode())

    def test_only_while_debug_is_on(self):
        # The test runner turns DEBUG off before the URLs load, as production has it
        from django.urls import NoReverseMatch
        with self.assertRaises(NoReverseMatch):
            reverse('error-preview', args=['404'])
