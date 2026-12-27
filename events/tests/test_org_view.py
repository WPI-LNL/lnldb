"""Tests of the client pages: the list, one client's page and its people, hidden events on it, the officers' form, marking
its billing as checked, and handing a client to a new owner."""
import uuid
from unittest import mock

from django.test import override_settings
from django.core import mail
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth.models import Permission

from .. import models
from ..states import State
from .generators import OrgFactory, Event2019Factory, UserFactory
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


class ClientPeopleTests(ViewTestCase):
    def test_everyone_on_every_client_of_an_event_has_it(self):
        event = Event2019Factory.create(visibility='officers')
        people = [UserFactory.create(is_superuser=False) for _ in range(4)]
        for person in people:
            org = OrgFactory.create()
            org.associated_users.add(person)
            event.org.add(org)
        self.assertEqual([person.has_perm('events.edit_event_text', event) for person in people], [True] * 4)
        self.assertFalse(self.user.has_perm('events.edit_event_text', event))

    def test_a_clients_people_are_listed_for_who_may_see_them(self):
        org = OrgFactory.create(name='Drama')
        org.associated_users.add(UserFactory.create(first_name='Pat', last_name='Example'))
        self.user.user_permissions.add(Permission.objects.get(codename='view_org'))
        url = reverse('orgs:detail', args=[org.pk])
        self.assertNotContains(self.client.get(url), 'Pat Example')
        self.user.user_permissions.add(Permission.objects.get(codename='list_org_members'))
        self.assertContains(self.client.get(url), 'Pat Example')


class TransferTests(ViewTestCase):
    """ Handing a client over from the emailed link: who can accept it, when, and what ends it early. """

    def setUp(self):
        super().setUp()
        self.owner, self.friend = [UserFactory.create(is_superuser=False) for _ in range(2)]
        self.org = OrgFactory.create(name='Drama', user_in_charge=self.owner)
        self.org.associated_users.add(self.user, self.friend)
        self.start()

    def start(self, days_ago=0, **fields):
        self.transfer = models.OrganizationTransfer.objects.create(**dict(dict(
            org=self.org, initiator=self.user, new_user_in_charge=self.friend, old_user_in_charge=self.owner,
            uuid=uuid.uuid4(), expiry=timezone.now() + timezone.timedelta(days=5)), **fields))
        models.OrganizationTransfer.objects.filter(pk=self.transfer.pk).update(
            created=timezone.now() - timezone.timedelta(days=days_ago))

    def accept(self, person, method='post'):
        """What the page says, and who owns the client afterwards."""
        self.client.force_login(person)
        page = getattr(self.client, method)(reverse('my:org-accept', args=[self.transfer.uuid.hex]))
        self.org.refresh_from_db()
        return page.context.get('status'), self.org.user_in_charge

    def test_it_takes_signing_in(self):
        self.start(days_ago=2)
        self.client.logout()
        url = reverse('my:org-accept', args=[self.transfer.uuid.hex])
        self.assertRedirects(self.client.post(url), '/login/?next=%s' % url, fetch_redirect_response=False)
        self.org.refresh_from_db()
        self.assertEqual(self.org.user_in_charge, self.owner)

    def test_opening_the_link_only_asks(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse('my:org-accept', args=[self.transfer.uuid.hex]))
        self.assertContains(page, 'has asked to hand Drama over')
        self.assertContains(page, '>Accept</button>')
        self.assertEqual(self.accept(self.owner, 'get')[1], self.owner)
        self.assertEqual(self.accept(self.owner), ('Transferred', self.friend))

    def test_for_a_day_only_the_owner_or_an_officer_can_accept(self):
        for person in (self.user, self.friend):
            self.assertEqual(self.accept(person), ('On hold', self.owner))
        self.user.user_permissions.add(Permission.objects.get(codename='transfer_org_ownership'))
        self.assertEqual(self.accept(self.user), ('Transferred', self.friend))

    def test_after_a_day_whoever_has_the_link_can(self):
        self.start(days_ago=2)
        self.assertEqual(self.accept(self.friend), ('Transferred', self.friend))

    def test_it_ends_when_the_client_changes(self):
        for change in (lambda: self.org.associated_users.remove(self.user),
                       lambda: self.org.associated_users.remove(self.friend),
                       lambda: models.Organization.objects.filter(pk=self.org.pk).update(user_in_charge=self.user)):
            self.org.associated_users.set([self.user, self.friend])
            self.start(days_ago=2)
            change()
            self.org.refresh_from_db()
            owner = self.org.user_in_charge
            self.assertEqual(self.accept(self.friend), ('No longer valid', owner))

    def test_a_locked_client_is_for_officers(self):
        self.start(days_ago=2)
        models.Organization.objects.filter(pk=self.org.pk).update(locked=True)
        self.assertEqual(self.accept(self.owner), ('Locked', self.owner))
        page = reverse('my:org-transfer', args=[self.org.pk])
        self.assertOk(self.client.post(page, {'new_user_in_charge': self.user.pk}), 403)
        self.owner.user_permissions.add(Permission.objects.get(codename='transfer_org_ownership'))
        self.assertOk(self.client.get(page))
        self.assertEqual(self.accept(self.owner), ('Transferred', self.friend))

    def test_a_link_that_isnt_one(self):
        self.assertOk(self.client.get('/my/orgs/transfer/1/accept/'), 404)


class OrgViewTest(ViewTestCase):
    def setUp(self):
        super().setUp()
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

        # The client's own people see its events, with no permission
        self.o1.associated_users.add(self.user)

        response = self.client.get(reverse("orgs:detail", args=[self.o1.pk]))
        self.assertContains(response, "Test Event")

    def test_an_empty_client_has_no_table_headings_over_nothing(self):
        self.o1.associated_users.add(self.user)
        page = self.client.get(reverse("orgs:detail", args=[self.o1.pk]))
        self.assertContains(page, 'No events yet.')
        self.assertContains(page, 'No changes yet.')
        self.assertNotContains(page, '<thead')

    def test_the_way_back_is_a_page_the_reader_can_open(self):
        self.o1.associated_users.add(self.user)
        url = reverse("orgs:detail", args=[self.o1.pk])
        self.assertContains(self.client.get(url), '<a class="lnl-page-back" href="%s">&larr; My organizations</a>'
                            % reverse("my:orgs"), html=True)
        self.user.user_permissions.add(Permission.objects.get(codename="view_org"))
        self.assertContains(self.client.get(url), '<a class="lnl-page-back" href="%s">&larr; Clients</a>'
                            % reverse("orgs:list"), html=True)

    def test_a_long_list_of_people_folds_after_ten(self):
        self.o1.associated_users.add(self.user, self.o1.user_in_charge)
        url = reverse("orgs:detail", args=[self.o1.pk])
        self.assertNotContains(self.client.get(url), '<summary>')
        self.o1.associated_users.add(*(UserFactory.create(is_superuser=False) for _ in range(9)))
        page = self.client.get(url)
        self.assertContains(page, '<summary>All 11 people</summary>')
        for person in self.o1.associated_users.all():
            self.assertContains(page, str(person))

    def test_no_heading_stands_over_nothing(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_org', 'view_org_notes')))
        url = reverse("orgs:detail", args=[self.o1.pk])
        for heading in ('Internal notes', 'Related clients'):
            self.assertNotContains(self.client.get(url), heading)
        self.o1.notes = 'Pays late'
        self.o1.save()
        self.o1.associated_orgs.add(OrgFactory.create())
        for heading in ('Internal notes', 'Related clients'):
            self.assertContains(self.client.get(url), heading)

    def test_an_address_keeps_its_lines(self):
        self.o1.address = "Campus Center 339\n100 Institute Road"
        self.o1.save()
        self.o1.associated_users.add(self.user)
        self.assertContains(self.client.get(reverse("orgs:detail", args=[self.o1.pk])),
                            'Campus Center 339<br>100 Institute Road')

    def test_a_called_off_event_is_marked_as_the_event_list_marks_it(self):
        Event2019Factory(event_name="Off Show", state=State.CANCELLED).org.add(self.o1)
        Event2019Factory(event_name="On Show").org.add(self.o1)
        self.o1.associated_users.add(self.user)
        for url in (reverse("orgs:detail", args=[self.o1.pk]), reverse("my:workorders"), reverse("my:events")):
            page = self.client.get(url)
            self.assertContains(page, 'lnl-stack-table event-list', msg_prefix=url)
            # Its name is struck through by the row's class and the name's column (local_styles.css)
            self.assertEqual(page.content.decode().count('<tr class="event-status-canceled '), 1, url)
            self.assertContains(page, 'data-col="event_name"><a href="%s">Off Show</a>'
                                % reverse('events:detail', args=[models.BaseEvent.objects.get(event_name="Off Show").pk]))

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
        # Should not have permission by default
        self.assertOk(self.client.get(reverse("orgs:edit", args=[self.o1.pk])), 403)

        permission = Permission.objects.get(codename="view_org")
        self.user.user_permissions.add(permission)

        # Editing takes edit_org as well. transfer_org_ownership only opens the owner box.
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
        page = self.client.post(reverse("orgs:edit", args=[self.o1.pk]), invalid_data)
        self.assertContains(page, "The client isn't saved yet.")
        self.assertContains(page, '<a href="#contact" class="alert-link">Contact</a>')
        # ie. with invalid data, it says at its top that nothing was saved and where the errors are.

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

    def test_the_forms_ask_the_database_no_more_as_the_people_grow(self):
        from django.contrib.auth.models import Group
        active = Group.objects.get_or_create(name='Active')[0]
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_org', 'edit_org', 'transfer_org_ownership', 'list_org_members')))
        self.o1.user_in_charge = self.user
        self.o1.save()

        def add(n):
            for _ in range(n):
                person = UserFactory.create()
                person.groups.add(active)
                self.o1.associated_users.add(person)
        self.assertQueriesHold(reverse("orgs:edit", args=[self.o1.pk]), add)
        self.assertQueriesHold(reverse("my:org-edit", args=[self.o1.pk]), add)

    def test_a_locked_clients_name_and_owner_stay(self):
        self.o1.locked = True
        self.o1.save()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_org', 'edit_org', 'transfer_org_ownership', 'list_org_members')))
        url = reverse("orgs:edit", args=[self.o1.pk])
        self.assertEqual(self.client.post(url, {'name': 'Mine now', 'user_in_charge': self.user.pk,
                                                'phone': '(800) 123-4567', 'exec_email': 'club@example.com'}).status_code, 302)
        org = models.Organization.objects.get(pk=self.o1.pk)
        self.assertEqual((org.name, org.user_in_charge, org.exec_email),
                         ('ababab', self.o1.user_in_charge, 'club@example.com'))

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
