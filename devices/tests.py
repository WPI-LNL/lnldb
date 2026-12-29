"""The laptop pages: who may open the list, the passwords and the log, and that each look at a password is logged."""
import importlib
from io import StringIO

from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.urls.base import reverse

from data.tests.util import ViewTestCase
from events.tests.generators import UserFactory
from . import models



class LaptopTestCase(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.laptop = models.Laptop.objects.create(name="Test Laptop", user_password="User", admin_password="Admin")
        self.retired = models.Laptop.objects.create(name="Old Laptop", user_password="x", admin_password="y",
                                                    retired=True)

    def test_the_list_needs_its_permission_and_leaves_out_retired_laptops(self):
        self.assertOk(self.client.get(reverse("laptops:list")), 403)

        permission = Permission.objects.get(codename="view_laptop")
        self.user.user_permissions.add(permission)

        resp = self.client.get(reverse("laptops:list"))
        self.assertOk(resp)
        self.assertContains(resp, "Test Laptop")
        self.assertNotContains(resp, "Old Laptop")

    def test_the_log_needs_its_permission_and_says_which_password(self):
        url = reverse("laptops:history", args=[self.laptop.pk])
        self.assertOk(self.client.get(url), 403)

        permission = Permission.objects.get(codename="view_laptop_history")
        self.user.user_permissions.add(permission)

        models.LaptopPasswordRetrieval.objects.create(laptop=self.laptop, user=self.user, admin=True)
        resp = self.client.get(url)
        self.assertOk(resp)
        self.assertContains(resp, '<td data-label="Password">Admin</td>', html=True)
        self.assertOk(self.client.get(reverse("laptops:history", args=[self.retired.pk])), 404)

    def test_the_log_comes_in_pages_and_finds_a_person_on_any(self):
        self.user.user_permissions.add(Permission.objects.get(codename="view_laptop_history"))
        url = reverse("laptops:history", args=[self.laptop.pk])
        first = models.LaptopPasswordRetrieval.objects.create(
            laptop=self.laptop, user=UserFactory.create(first_name="Zoe", last_name="Zimmer"), admin=False)

        def add(n):
            for _ in range(n):
                models.LaptopPasswordRetrieval.objects.create(
                    laptop=self.laptop, user=UserFactory.create(first_name="Extra", last_name="Person"), admin=False)
        self.assertQueriesHold(url, add)
        add(50)
        page = self.client.get(url)
        self.assertEqual((len(page.context['retrievals']), page.context['retrievals'].paginator.num_pages), (50, 2))
        self.assertNotContains(page, "Zimmer")
        self.assertEqual(list(self.client.get(url, {'q': 'zoe zim'}).context['retrievals']), [first])

    def test_active_members_may_see_the_admin_password(self):
        grant = importlib.import_module('devices.migrations.0015_active_members_see_the_admin_password').grant_to_active
        grant(apps, None)  # no Active group: nothing to do
        active = Group.objects.create(name="Active")
        for _ in range(2):  # safe to run again
            grant(apps, None)
        self.assertEqual([permission.codename for permission in active.permissions.all()], ['retrieve_admin_password'])
        # The fixture's Active has a pk of its own, which this one may not have, and names are unique
        Group.objects.filter(pk=active.pk).update(name="Active before the fixture")
        call_command('loaddata', 'fixtures/groups.json', stdout=StringIO())
        self.assertTrue(Group.objects.get(name="Active").permissions.filter(codename='retrieve_admin_password').exists())

    def test_more_laptops_and_lookups_ask_the_database_no_more(self):
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=("view_laptop", "view_laptop_history", "retrieve_user_password", "retrieve_admin_password")))

        def more(n):
            for number in range(n):
                models.Laptop.objects.create(name="Laptop %d" % number, user_password="User", admin_password="Admin")
                models.LaptopPasswordRetrieval.objects.create(laptop=self.laptop, user=self.user, admin=bool(number % 2))
        self.assertQueriesHold(reverse("laptops:list"), more)
        self.assertQueriesHold(reverse("laptops:history", args=[self.laptop.pk]), more)

    def test_the_user_password_needs_its_permission_and_each_look_is_logged(self):
        url = reverse("laptops:user-password", args=[self.laptop.pk])
        self.assertOk(self.client.post(url), 403)
        self.assertFalse(models.LaptopPasswordRetrieval.objects.exists())

        permission = Permission.objects.get(codename="retrieve_user_password")
        self.user.user_permissions.add(permission)

        resp = self.client.post(url)
        self.assertOk(resp)
        self.assertContains(resp, "User")
        self.assertIn('no-store', resp.headers['Cache-Control'])  # the Back button must not show it again, unlogged
        # Every lookup is logged
        retrieval = models.LaptopPasswordRetrieval.objects.get()
        self.assertEqual((retrieval.laptop, retrieval.user, retrieval.admin), (self.laptop, self.user, False))

    def test_only_the_lists_buttons_show_a_password(self):
        for codename in ('view_laptop', 'retrieve_user_password', 'retrieve_admin_password'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        page = self.client.get(reverse("laptops:list"))
        for name in ('user-password', 'admin-password'):
            url = reverse('laptops:' + name, args=[self.laptop.pk])
            self.assertContains(page, '<form method="post" action="%s"' % url)
            self.assertRedirects(self.client.get(url), reverse('laptops:list'))  # back to the list, nothing shown
        self.assertFalse(models.LaptopPasswordRetrieval.objects.exists())

    def test_the_admin_sets_passwords_but_never_shows_them(self):
        self.laptop.user_password, self.laptop.admin_password = 'Quiet-harbor', 'Slow-river'
        self.laptop.save()
        url = reverse('admin:devices_laptop_change', args=[self.laptop.pk])
        self.user.user_permissions.add(Permission.objects.get(codename="view_laptop"))
        page = self.client.get(url)
        self.assertContains(page, 'Test Laptop')
        self.assertNotContains(page, 'Quiet-harbor')
        self.assertNotContains(page, 'Slow-river')
        self.user.user_permissions.add(Permission.objects.get(codename="change_laptop"))
        page = self.client.get(url)
        self.assertContains(page, 'name="admin_password"')
        self.assertNotContains(page, 'Quiet-harbor')
        self.assertNotContains(page, 'Slow-river')
        self.assertOk(self.client.get(reverse('admin:devices_laptop_changelist'), {'admin_password': 'Slow-river'}), 400)
        # One left blank is kept
        self.client.post(url, {'name': 'Test Laptop', 'user_password': '', 'admin_password': 'New-river'})
        self.laptop.refresh_from_db()
        self.assertEqual((self.laptop.user_password, self.laptop.admin_password), ('Quiet-harbor', 'New-river'))
        # A new laptop needs both
        self.user.user_permissions.add(Permission.objects.get(codename="add_laptop"))
        page = self.client.post(reverse('admin:devices_laptop_add'), {'name': 'Another', 'user_password': 'x'})
        self.assertEqual(list(page.context['adminform'].form.errors), ['admin_password'])

    def test_a_laptop_someone_looked_up_cannot_be_deleted_in_the_admin(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_laptop', 'delete_laptop')))
        models.LaptopPasswordRetrieval.objects.create(laptop=self.laptop, user=self.user, admin=False)
        self.assertOk(self.client.post(reverse('admin:devices_laptop_delete', args=[self.laptop.pk]), {'post': 'yes'}),
                      403)
        # Nor with the list's "delete selected", which would take the log with it
        self.client.post(reverse('admin:devices_laptop_changelist'), {
            'action': 'delete_selected', '_selected_action': [self.laptop.pk], 'post': 'yes'})
        self.assertTrue(models.LaptopPasswordRetrieval.objects.exists())
        # One nobody looked up still can be
        self.client.post(reverse('admin:devices_laptop_delete', args=[self.retired.pk]), {'post': 'yes'})
        self.assertEqual(list(models.Laptop.objects.all()), [self.laptop])

    def test_the_admin_password_needs_its_permission_and_is_logged_as_admin(self):
        url = reverse("laptops:admin-password", args=[self.laptop.pk])
        self.assertOk(self.client.post(url), 403)

        permission = Permission.objects.get(codename="retrieve_admin_password")
        self.user.user_permissions.add(permission)

        resp = self.client.post(url)
        self.assertOk(resp)
        self.assertContains(resp, "Admin")
        self.assertIn('no-store', resp.headers['Cache-Control'])
        self.assertTrue(models.LaptopPasswordRetrieval.objects.get().admin)
