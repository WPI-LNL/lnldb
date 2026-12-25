"""
Home's quick links (data.QuickLink): edited in the admin, each shown to its groups.
"""
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import ValidationError
from django.test import TestCase

from data.models import QuickLink
from events.tests.generators import UserFactory


def _person(*groups, perms=()):
    user = UserFactory.create(password='x', is_superuser=False, onboarded=True)
    for name in groups:
        user.groups.add(Group.objects.get_or_create(name=name)[0])
    for codename in perms:
        user.user_permissions.add(Permission.objects.get(codename=codename))
    return type(user).objects.get(pk=user.pk)   # drop cached permissions


class QuickLinkTests(TestCase):
    def setUp(self):
        QuickLink.objects.all().delete()        # the migration's seed
        self.officers = Group.objects.get_or_create(name='Officer')[0]
        self.wiki = QuickLink.objects.create(name='Wiki', url='https://wiki.example.org/', order=2)
        self.exec = QuickLink.objects.create(name='Exec files', url='https://files.example.org/', order=1)
        self.exec.groups.add(self.officers)
        self.hidden = QuickLink.objects.create(name='Old link', url='/db/', active=False)

    def test_member_sees_links_for_everyone_only(self):
        self.assertEqual(list(QuickLink.objects.visible_to(_person('Active'))), [self.wiki])

    def test_group_sees_its_own_links_in_order(self):
        self.assertEqual(list(QuickLink.objects.visible_to(_person('Officer'))), [self.exec, self.wiki])

    def test_link_for_two_of_your_groups_shows_once(self):
        self.exec.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.assertEqual(list(QuickLink.objects.visible_to(_person('Officer', 'Active'))), [self.exec, self.wiki])

    def test_clients_see_no_links(self):
        self.assertEqual(list(QuickLink.objects.visible_to(_person('Contact'))), [])

    def test_address_icon_and_color_are_checked(self):
        for field, bad in (('url', 'wiki.example.org'), ('url', 'javascript:alert(1)'), ('icon', 'Book'),
                           ('colour', 'red'), ('colour', '#fff;}')):
            link = QuickLink(name='Bad', url='https://ok.example.org/')
            setattr(link, field, bad)
            with self.assertRaises(ValidationError, msg=bad):
                link.full_clean()

    def test_pasted_icon_class_is_trimmed_to_its_name(self):
        link = QuickLink(name='Wiki', url='https://ok.example.org/', icon='bi bi-book')
        link.full_clean()
        self.assertEqual(link.icon, 'book')

    def test_outside_links_open_in_a_new_tab(self):
        self.assertTrue(self.wiki.external)
        self.assertFalse(self.hidden.external)
        # An address with no "https:" before its two slashes is still another site's
        self.assertTrue(QuickLink(name='Wiki', url='//wiki.example.org/page').external)

    def test_home_draws_the_links(self):
        self.client.force_login(_person('Officer'))
        response = self.client.get('/db/')
        self.assertContains(response, 'Exec files')
        self.assertContains(response, 'href="https://wiki.example.org/"')
        self.assertNotContains(response, 'Old link')
        self.assertNotContains(response, 'Edit links')

    def test_editors_get_no_edit_link(self):
        self.client.force_login(_person('Active', perms=['change_quicklink']))
        self.assertNotContains(self.client.get('/db/'), '/admin/data/quicklink/')


class QuickLinkSeedTests(TestCase):
    def test_migration_seeds_the_old_links(self):
        names = list(QuickLink.objects.values_list('name', flat=True))
        self.assertEqual(names, ['Wiki', 'SharePoint', 'Exec SharePoint', 'Slack', 'Snipe-IT'])
        exec_link = QuickLink.objects.get(name='Exec SharePoint')
        # Shown only to its group, or switched off when that group didn't exist.
        self.assertTrue(exec_link.groups.exists() or not exec_link.active)
