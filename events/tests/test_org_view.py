from unittest import mock

from django.test import override_settings
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth.models import Permission

from .. import models
from .generators import OrgFactory, Event2019Factory
from data.tests.util import ViewTestCase
import logging


logging.disable(logging.WARNING)


class HiddenEventTests(ViewTestCase):
    def test_a_clients_page_lists_the_events_its_reader_may_see(self):
        org = OrgFactory.create(name='Drama')
        for name, visibility in (('Open Show', 'members'), ('Quiet Show', 'officers')):
            Event2019Factory.create(event_name=name, visibility=visibility).org.add(org)
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_org', 'list_org_events', 'view_events')))
        url = reverse('orgs:detail', args=[org.pk])
        page = self.client.get(url)
        self.assertContains(page, 'Open Show')
        self.assertNotContains(page, 'Quiet Show')
        org.associated_users.add(self.user)
        self.assertContains(self.client.get(url), 'Quiet Show')


class OrgViewTest(ViewTestCase):
    def setUp(self):
        super(OrgViewTest, self).setUp()
        self.o1 = OrgFactory.create(name="ababab")

    def test_list(self):
        # Should not have permission by default
        self.assertOk(self.client.get(reverse("orgs:list")), 403)

        permission = Permission.objects.get(codename="view_org")
        self.user.user_permissions.add(permission)

        response = self.client.get(reverse("orgs:list"))
        self.assertContains(response, self.o1.name)

    def test_detail(self):
        # Set up an event to be displayed on the detail page
        event = Event2019Factory(event_name="Test Event")
        self.o1.events.add(event)

        # Should not have permission by default
        self.assertOk(self.client.get(reverse("orgs:detail", args=[self.o1.pk])), 403)

        permission = Permission.objects.get(codename="view_org")
        self.user.user_permissions.add(permission)

        # Make sure everything loads ok
        response = self.client.get(reverse("orgs:detail", args=[self.o1.pk]))
        self.assertContains(response, self.o1.name)
        self.assertNotContains(response, "Test Event")

        # Will need permission to view events
        self.o1.associated_users.add(self.user)

        response = self.client.get(reverse("orgs:detail", args=[self.o1.pk]))
        self.assertContains(response, "Test Event")

    def test_a_long_list_of_events_comes_in_pages(self):
        for number in range(51):
            Event2019Factory(event_name="Show %02d" % number).org.add(self.o1)
        self.o1.associated_users.add(self.user)
        url = reverse("orgs:detail", args=[self.o1.pk])
        first, second = self.client.get(url), self.client.get(url + "?page=2")
        shown = [{event.pk for event in response.context["events"]} for response in (first, second)]
        self.assertEqual([len(pks) for pks in shown], [50, 1])
        self.assertFalse(shown[0] & shown[1])
        self.assertContains(first, "?page=2")

    def test_add_org(self):
        # Should not have permission by default
        self.assertOk(self.client.get(reverse("orgs:add")), 403)

        permission = Permission.objects.get(codename="view_org")
        self.user.user_permissions.add(permission)

        # Will need transfer_org_ownership, list_org_members, and edit_org permissions
        permission = Permission.objects.get(codename="transfer_org_ownership")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="list_org_members")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="edit_org")
        self.user.user_permissions.add(permission)

        # Show and edit org billing permissions are required to update workday info
        permission = Permission.objects.get(codename="edit_org_billing")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="show_org_billing")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("orgs:add")))

        self.assertOk(self.client.post(reverse("orgs:add")))
        # ie. with invalid data, it still reports the errors back with a valid page.

        # Test invalid worktag
        sample_data = {'name': "SAMPLE",
                       "user_in_charge": str(self.user.pk),
                       "phone": "(800) 123-4567",
                       'exec_email': 'lnl-w@wpi.edu',
                       "worktag": "test"}
        self.assertOk(self.client.post(reverse("orgs:add"), sample_data))

        sample_data['worktag'] = "1234-AB"
        self.assertRedirects(self.client.post(reverse("orgs:add"), sample_data), reverse("orgs:detail", args=[2]))
        # ie. it is valid and redirects to the detail page

        self.assertTrue(models.Organization.objects.filter(**sample_data).exists())
        # successfully created it

    def test_edit_org(self):
        # Will not have view_org permission by permission
        self.assertOk(self.client.get(reverse("orgs:edit", args=[self.o1.pk])), 403)

        permission = Permission.objects.get(codename="view_org")
        self.user.user_permissions.add(permission)

        # Will need at least edit_org and transfer_org_ownership
        permission = Permission.objects.get(codename="edit_org")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="transfer_org_ownership")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("orgs:edit", args=[self.o1.pk])))

        invalid_data = {
            "name": "",
            "user_in_charge": str(self.user.pk),
            "phone": "(800) 123-4567",
            "exec_email": "",
        }
        self.assertOk(self.client.post(reverse("orgs:edit", args=[self.o1.pk]), invalid_data))
        # ie. with invalid data, it still reports the errors back with a valid page.

        # Show and edit org billing permissions are required to update workday info
        permission = Permission.objects.get(codename="edit_org_billing")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="show_org_billing")
        self.user.user_permissions.add(permission)

        # Test with invalid worktag
        invalid_data = {
            "name": "SAMPLE",
            "user_in_charge": str(self.user.pk),
            "phone": "(800) 123-4567",
            "exec_email": "lnl-w@wpi.edu",
            "worktag": "test"
        }

        self.assertOk(self.client.post(reverse("orgs:edit", args=[self.o1.pk]), invalid_data))

        sample_data = {'name': "SAMPLE",
                       "user_in_charge": str(self.user.pk),
                       "phone": "(800) 123-4567",
                       'exec_email': 'lnl-w@wpi.edu',
                       "worktag": "1234-AB"}
        self.assertRedirects(self.client.post(reverse("orgs:edit", args=[self.o1.pk]), sample_data),
                             reverse("orgs:detail", args=[self.o1.pk]))
        # ie. it is valid and redirects to the detail page

        self.assertEqual(models.Organization.objects.filter(pk=self.o1.pk).first().name, "SAMPLE")
        # successfully edited it

    def test_verify(self):
        # Should not have permission by default
        self.assertOk(self.client.get(reverse("orgs:verify", args=[self.o1.pk])), 403)

        permission = Permission.objects.get(codename="create_verifications")
        self.user.user_permissions.add(permission)

        # Will also need view_org permission for redirect
        permission = Permission.objects.get(codename="view_org")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("orgs:verify", args=[self.o1.pk])))

        valid_data = {
            "date": timezone.localdate(),
            "verified_by": str(self.user.pk),
            "note": "",
            "save": "Verify"
        }

        self.assertRedirects(self.client.post(reverse("orgs:verify", args=[self.o1.pk]), valid_data),
                             reverse("orgs:detail", args=[self.o1.pk]))

    def start_transfer(self, **data):
        self.user.user_permissions.add(Permission.objects.get(codename="transfer_org_ownership"))
        self.user.user_permissions.add(Permission.objects.get(codename="view_org"))
        self.o1.associated_users.add(self.user)
        return self.client.post(reverse("my:org-transfer", args=[self.o1.pk]), data, follow=True)

    def test_a_clients_name_is_shown_as_it_is_written(self):
        self.user.is_superuser = True
        self.user.save()
        self.o1.name = "Arts & <i>Crafts</i>"
        self.o1.save()
        for name in ("my:org-transfer", "orgs:edit"):
            page = self.client.get(reverse(name, args=[self.o1.pk]))
            self.assertContains(page, "Arts &amp; &lt;i&gt;Crafts&lt;/i&gt;")
            self.assertNotContains(page, "<i>Crafts</i>")

    @override_settings(SEND_EMAIL_ORG_TRANSFER=False)
    def test_org_mkxfer_with_email_off(self):
        """ The transfer is still made, and the message doesn't claim a link was emailed. """
        response = self.start_transfer(new_user_in_charge=self.user.pk)
        self.assertContains(response, "email is off")
        self.assertNotContains(response, "just emailed")
        self.assertTrue(models.OrganizationTransfer.objects.filter(org=self.o1).exists())
        self.assertEqual(mail.outbox, [])

    def test_org_mkxfer_when_the_mail_server_is_down(self):
        """ The link is the only way to finish one, so none is left behind, and the form comes back to try again. """
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('down')):
            response = self.start_transfer(new_user_in_charge=self.user.pk)
        self.assertContains(response, "nothing was started")
        self.assertContains(response, 'name="new_user_in_charge"')
        self.assertFalse(models.OrganizationTransfer.objects.exists())

    def test_org_mkxfer_refused_shows_the_form_again(self):
        response = self.start_transfer(new_user_in_charge="")
        self.assertContains(response, "This field is required")
        self.assertFalse(models.OrganizationTransfer.objects.exists())

    def test_org_mkxfer(self):
        # By default, should not have permission
        self.assertOk(self.client.get(reverse("my:org-transfer", args=[self.o1.pk])), 403)

        permission = Permission.objects.get(codename="transfer_org_ownership")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("my:org-transfer", args=[self.o1.pk])))

        self.o1.associated_users.add(self.user)
        valid_data = {
            "new_user_in_charge": self.user.pk,
            "save": "Submit Transfer"
        }

        self.assertRedirects(self.client.post(reverse("my:org-transfer", args=[self.o1.pk]), valid_data),
                             reverse("orgs:detail", args=[self.o1.pk]))
