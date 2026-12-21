"""The laptop pages: who may open the list, the passwords and the log, and that each look at a password is logged."""
import logging

from django.contrib.auth.models import Permission
from django.urls.base import reverse

from data.tests.util import ViewTestCase
from . import models


logging.disable(logging.WARNING)


class LaptopTestCase(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.laptop = models.Laptop.objects.create(name="Test Laptop", user_password="User", admin_password="Admin")
        self.retired = models.Laptop.objects.create(name="Old Laptop", user_password="x", admin_password="y",
                                                    retired=True)

    def test_laptops_list(self):
        # Make sure the user has proper permissions
        self.assertOk(self.client.get(reverse("laptops:list")), 403)

        permission = Permission.objects.get(codename="view_laptop")
        self.user.user_permissions.add(permission)

        resp = self.client.get(reverse("laptops:list"))
        self.assertOk(resp)
        self.assertContains(resp, "Test Laptop")
        self.assertNotContains(resp, "Old Laptop")

    def test_laptop_history(self):
        url = reverse("laptops:history", args=[self.laptop.pk])
        self.assertOk(self.client.get(url), 403)

        permission = Permission.objects.get(codename="view_laptop_history")
        self.user.user_permissions.add(permission)

        models.LaptopPasswordRetrieval.objects.create(laptop=self.laptop, user=self.user, admin=True)
        resp = self.client.get(url)
        self.assertOk(resp)
        self.assertContains(resp, "Administrator password retrieved by")
        self.assertOk(self.client.get(reverse("laptops:history", args=[self.retired.pk])), 404)

    def test_laptop_user_password(self):
        url = reverse("laptops:user-password", args=[self.laptop.pk])
        self.assertOk(self.client.get(url), 403)
        self.assertFalse(models.LaptopPasswordRetrieval.objects.exists())

        permission = Permission.objects.get(codename="retrieve_user_password")
        self.user.user_permissions.add(permission)

        resp = self.client.get(url)
        self.assertOk(resp)
        self.assertContains(resp, "User")
        self.assertIn('no-store', resp.headers['Cache-Control'])  # the Back button must not show it again, unlogged
        # Every lookup is logged
        retrieval = models.LaptopPasswordRetrieval.objects.get()
        self.assertEqual((retrieval.laptop, retrieval.user, retrieval.admin), (self.laptop, self.user, False))

    def test_laptop_admin_password(self):
        url = reverse("laptops:admin-password", args=[self.laptop.pk])
        self.assertOk(self.client.get(url), 403)

        permission = Permission.objects.get(codename="retrieve_admin_password")
        self.user.user_permissions.add(permission)

        resp = self.client.get(url)
        self.assertOk(resp)
        self.assertContains(resp, "Admin")
        self.assertIn('no-store', resp.headers['Cache-Control'])
        self.assertTrue(models.LaptopPasswordRetrieval.objects.get().admin)
