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
