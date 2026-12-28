"""People: profiles and the member lists, radio IDs and radios, the repeater guidelines, the Secretary's suggestions,
Preferences, the people pickers, WPI's directory and WPI IDs, officer photos, the admin and the new member wizard."""
from django import test
from django.apps import apps
from django.test.client import RequestFactory
from django.urls.base import reverse
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, Permission
from django.conf import settings
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from django.utils.formats import date_format
from io import StringIO

from data.tests.util import ViewTestCase
from events.tests.generators import (UserFactory, OrgFactory, EventFactory, Event2019Factory, LeadFactory,
                                     ServiceFactory)
from events.models import Category, EventKind, Service
from helpers import challenges
from helpers.challenges import is_officer
from . import forms, graph, ldap, models, lookups, onboarding, perms, radios
import csv, datetime, importlib, os
from unittest import mock



class AccountsTestCase(ViewTestCase):
    def setup(self):
        self.user2 = UserFactory.create(password="123")
        self.associate = Group.objects.create(name="Associate")
        self.active = Group.objects.create(name="Active")
        self.officer = Group.objects.create(name="Officer")
        self.request_factory = RequestFactory()

    def test_user_add_view(self):
        self.setup()
        # By default, shouldn't have permission
        self.assertOk(self.client.get(reverse("accounts:add")), 403)

        change_user = Permission.objects.get(codename="add_user")
        read_user = Permission.objects.get(codename="view_user")  # Needed to view details on redirect
        self.user.user_permissions.add(change_user)
        self.user.user_permissions.add(read_user)

        self.assertOk(self.client.get(reverse("accounts:add")))

        data = {
            'username': 'chiefsupervisor',
            'email': 'chiefsupervisor@wpi.edu',
            'first_name': 'Chief',
            'last_name': 'Supervisor',
            'password1': 'Password.1',
            'password2': 'Password.1',
            'save': 'Save Changes'
        }

        # Password is optional
        no_pass = {
            'username': 'person',
            'email': 'example@wpi.edu',
            'first_name': 'Peter',
            'last_name': 'Erson',
            'password1': '',
            'password2': '',
            'save': 'Save Changes'
        }

        self.assertRedirects(self.client.post(reverse("accounts:add"), data), reverse("accounts:detail",
                                                                                      args=[3]))
        self.assertRedirects(self.client.post(reverse("accounts:add"), no_pass), reverse("accounts:detail",
                                                                                         args=[4]))
        # Only a superuser sets someone else's password; an account with none has an unusable one, not a blank one
        self.assertNotIn('password1', self.client.get(reverse("accounts:add")).context['form'].fields)
        for username in ('chiefsupervisor', 'person'):
            self.assertFalse(models.User.objects.get(username=username).has_usable_password())
        self.user.is_superuser = True
        self.user.save()
        self.client.post(reverse("accounts:add"), dict(data, username='outsider'))
        self.assertTrue(models.User.objects.get(username='outsider').check_password('Password.1'))

    def test_user_update_view(self):
        self.setup()
        # By default, shouldn't have permission
        self.assertOk(self.client.get(reverse("accounts:update", args=[2])), 403)

        change_user = Permission.objects.get(codename="change_user")
        read_user = Permission.objects.get(codename="view_user")  # Needed to view details on redirect
        self.user.user_permissions.add(change_user)
        self.user.user_permissions.add(read_user)

        self.assertOk(self.client.get(reverse("accounts:update", args=[2])))

        new_user = {
            'username': 'example',
            'email': 'example@wpi.edu',
            'first_name': 'Example',
            'last_name': 'User',
            'nickname': '',
            'groups': [],
            'addr': '',
            'save': 'Update Member and Return'
        }

        self.assertRedirects(self.client.post(reverse("accounts:update", args=[2]), new_user),
                             reverse("accounts:detail", args=[2]))

        # Class year is checked but not required when both users are LNL members
        self.associate.user_set.add(self.user)
        self.associate.user_set.add(self.user2)

        member_data = {
            'username': 'example',
            'email': 'example@wpi.edu',
            'first_name': 'Example',
            'last_name': 'User',
            'nickname': '',
            'groups': [self.associate.pk],
            'addr': '',
            'wpibox': 123,
            'mdc': 'CALLSGN',
            'phone': '1234567890',
            'class_year': '',
            'student_id': '123456789',
            'away_exp': '',
            'save': 'Update Member and Return'
        }

        self.assertOk(self.client.get(reverse("accounts:update", args=[2])))
        # Class year is optional, even for LNL members
        self.assertRedirects(self.client.post(reverse("accounts:update", args=[2]), member_data),
                             reverse("accounts:detail", args=[2]))
        self.user2.refresh_from_db()
        self.assertIsNone(self.user2.class_year)

        member_data['class_year'] = timezone.localdate().year + 7
        
        # max year is 6 years in the future
        self.assertContains(self.client.post(reverse("accounts:update", args=[2]), member_data),
                             "Class year must be no greater than 6 years in the future")

        member_data['class_year'] = '1962'

        self.assertRedirects(self.client.post(reverse("accounts:update", args=[2]), member_data),
                             reverse("accounts:detail", args=[2]))

        # Test with officer group change (this test should be skipped in production)
        change_group = Permission.objects.get(codename="change_membership")
        self.user.user_permissions.add(change_group)

        self.officer.user_set.add(self.user2)
        models.Officer.objects.create(user=self.user2, title="President")
        self.user2.save()

        if settings.SLACK_TOKEN in [None, '']:
            self.assertRedirects(self.client.post(reverse("accounts:update", args=[2]), member_data),
                                 reverse("accounts:detail", args=[2]))
            self.user2.refresh_from_db()
            self.assertFalse(models.Officer.objects.filter(user=self.user2).exists())

    def test_a_new_member_is_saved_when_their_welcome_cannot_be_sent(self):
        self.setup()
        self.associate.user_set.add(self.user)  # the form offers groups only to a member
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("change_membership", "change_user", "view_user")))
        self.user2.groups.clear()
        data = {'username': self.user2.username, 'email': 'new@example.test', 'first_name': 'Pat', 'last_name': 'Example',
                'groups': [self.associate.pk], 'save': 'Save changes'}
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('down')):
            response = self.client.post(reverse("accounts:update", args=[self.user2.pk]), data, follow=True)
        self.assertContains(response, "the welcome email couldn't be sent".replace("'", "&#x27;"))
        self.assertNotContains(response, "Welcome email sent")
        self.assertTrue(self.user2.groups.filter(name="Associate").exists())

    def edit(self, person, **changes):
        """Send someone's profile form as the page would, with some fields changed."""
        data = {'email': person.email, 'first_name': 'Pat', 'last_name': 'Example', 'phone': '', 'addr': '',
                'wpibox': '', 'class_year': '', 'student_id': person.student_id or '', 'save': 'Save changes'}
        page = self.client.post(reverse("accounts:update", args=[person.pk]), dict(data, **changes))
        person.refresh_from_db()
        return page

    def test_an_officers_or_superusers_email_is_theirs_or_a_superusers_to_change(self):
        self.setup()
        self.associate.user_set.add(self.user)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("change_user", "view_user")))
        officer, staff, member = (UserFactory.create(is_superuser=False, email='own@example.com', is_staff=staff, password=None)
                                  for staff in (False, True, False))
        self.officer.user_set.add(officer)
        self.user2.email = 'own@example.com'
        self.user2.set_unusable_password()
        self.user2.save()
        for person, email in ((self.user2, 'own@example.com'), (officer, 'own@example.com'),
                              (staff, 'own@example.com'), (member, 'new@example.com')):
            self.edit(person, email='new@example.com')
            self.assertEqual((person.email, person.first_name), (email, 'Pat'))  # the rest is still saved
        self.edit(self.user, email='mine@example.com')
        self.assertEqual(self.user.email, 'mine@example.com')

    def test_an_email_with_an_lnldb_password_is_its_persons_or_a_superusers_to_change(self):
        self.setup()
        self.associate.user_set.add(self.user)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("change_user", "view_user", "view_member")))
        why = "Only they or the Webmaster can change it."
        wpi = UserFactory.create(is_superuser=False, email='own@example.com', password=None)  # made by a WPI login
        local = UserFactory.create(is_superuser=False, email='own@example.com')
        self.assertNotContains(self.client.get(reverse("accounts:update", args=[wpi.pk])), why)
        self.edit(wpi, email='new@example.com')
        self.assertEqual(wpi.email, 'new@example.com')
        self.assertContains(self.client.get(reverse("accounts:update", args=[local.pk])), why)
        # Back with something to fix, the page still holds the email that is saved
        page = self.edit(local, email='new@example.com', class_year='soon')
        self.assertContains(page, 'own@example.com')
        self.assertNotContains(page, 'new@example.com')
        self.edit(local, email='new@example.com', phone='5085550199')
        self.assertEqual((local.email, local.phone), ('own@example.com', '(508) 555-0199'))
        self.client.force_login(local)
        self.edit(local, email='mine@example.com')
        self.assertEqual(local.email, 'mine@example.com')
        self.client.force_login(UserFactory.create())
        self.edit(local, username=local.username, email='new@example.com')
        self.assertEqual(local.email, 'new@example.com')

    def test_someone_who_changes_only_radio_ids_or_groups_gets_only_those_fields(self):
        self.setup()
        self.associate.user_set.add(self.user)
        person = UserFactory.create(is_superuser=False, email='own@example.com', student_id=123456789)
        self.active.user_set.add(person)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("edit_mdc", "view_member")))
        url = reverse("accounts:update", args=[person.pk])
        self.assertContains(self.client.get(reverse("accounts:detail", args=[person.pk])), url)
        page = self.client.get(url)
        self.assertEqual(list(page.context['form'].fields), ['mdc', 'repeater_agreement'])
        self.assertNotContains(page, '123456789')
        self.edit(person, mdc='0101', repeater_agreement='paper', email='new@example.com', groups=[self.officer.pk])
        self.assertEqual((person.mdc, person.repeater_agreement, person.email), ('0101', 'paper', 'own@example.com'))
        self.assertEqual(list(person.groups.all()), [self.active])
        self.user.user_permissions.set([Permission.objects.get(codename="change_membership")])
        self.assertEqual(set(self.client.get(url).context['form'].fields), {'groups', 'away_exp', 'title'})

    def test_a_wpi_id_is_on_one_account_and_an_officer_corrects_it(self):
        self.setup()
        self.associate.user_set.add(self.user)
        UserFactory.create(student_id=111111111)
        self.assertContains(self.edit(self.user, student_id='111111111'), 'already on another account')
        self.assertIsNone(self.user.student_id)
        self.edit(self.user, student_id='222222222')
        self.assertEqual(self.user.student_id, 222222222)
        self.edit(self.user, student_id='333333333')  # one on record stays
        self.assertEqual(self.user.student_id, 222222222)

        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("change_user", "view_user")))
        member = UserFactory.create(is_superuser=False, student_id=444444444)
        self.assertContains(self.edit(member, student_id='111111111'), 'already on another account')
        for typed in ('1234567890', '12345678'):
            self.assertContains(self.edit(member, student_id=typed), 'A WPI ID has nine digits.')
        self.edit(member, student_id=' 000123456 ')  # counted as typed, not as the number it becomes
        self.assertEqual(member.student_id, 123456)
        self.edit(member, student_id='123456', phone='5085550199')  # a shorter one on record, left as it was
        self.assertEqual((member.student_id, member.phone), (123456, '(508) 555-0199'))
        self.edit(member, student_id='555555555')
        self.assertEqual(member.student_id, 555555555)
        # Two accounts that already share one can still have the rest of their profile saved
        models.User.objects.filter(pk=member.pk).update(student_id=111111111)
        member.refresh_from_db()
        self.edit(member, phone='5085550100')
        self.assertEqual((member.phone, member.student_id), ('(508) 555-0100', 111111111))

    def test_a_member_list_in_pages_is_searched_on_every_page(self):
        self.setup()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "view_member")))
        UserFactory.reset_sequence(3000)  # no username of theirs holds the class year searched for below
        UserFactory.create_batch(101, first_name="Extra", last_name="Aardvark")
        UserFactory.create(first_name="Zoe", last_name="Zimmer", username="zzimmer", class_year=2031)
        for name in ("accounts:allmembers", "accounts:limbo"):
            url = reverse(name)
            if name == "accounts:allmembers":
                self.active.user_set.add(*models.User.objects.filter(last_name__in=("Aardvark", "Zimmer")))
            else:
                self.active.user_set.clear()
            page = self.client.get(url)
            self.assertEqual((len(page.context["users"]), page.context["page_obj"].paginator.num_pages), (100, 2))
            self.assertNotContains(page, "Zimmer")
            self.assertContains(self.client.get(url, {"page": "99"}), "Zimmer")  # past the last is the last
            for words in ("zoe zimmer", "zzimmer", "2031"):
                found = self.client.get(url, {"q": words})
                self.assertEqual([user.username for user in found.context["users"]], ["zzimmer"])
            nobody = self.client.get(url, {"q": "nobody here"})
            self.assertContains(nobody, "No matches.")
            self.assertContains(nobody, 'name="q"')  # the box stays, to search again
            self.assertQueriesHold(url, lambda n: UserFactory.create_batch(n))
        self.active.user_set.add(*models.User.objects.filter(last_name="Aardvark"))
        self.assertEqual(len(self.client.get(reverse("accounts:active")).context["users"]), 101)  # the others stay whole

    def test_a_members_own_form_leaves_out_what_only_others_may_change(self):
        """But for their away date, when they have one: the profile doesn't show it."""
        self.setup()
        self.active.user_set.add(self.user)
        url = reverse("accounts:update", args=[self.user.pk])
        fields = self.client.get(url).context['form'].fields
        self.assertFalse({'title', 'mdc', 'repeater_agreement', 'groups', 'away_exp'} & set(fields))
        self.user.away_exp = timezone.localdate()
        self.user.save()
        self.assertTrue(self.client.get(url).context['form'].fields['away_exp'].disabled)

    def test_a_locked_profile_stays_as_it_is(self):
        self.setup()
        self.associate.user_set.add(self.user)
        self.user.locked = True
        self.user.save()
        self.edit(self.user, email='new@example.com', student_id='222222222')
        self.assertEqual((self.user.email, self.user.student_id), ('abc@foo.com', None))
        self.assertRedirects(self.client.get(reverse("accounts:onboarding-wizard")), reverse("home"))
        self.assertRedirects(self.client.post(reverse("accounts:onboarding-wizard"), {
            'onboarding_wizard-current_step': '0', '0-first_name': 'New', '0-last_name': 'Name',
            '0-email': 'new@example.com'}), reverse("home"))

    def test_leaving_office_takes_staff_status_away(self):
        self.setup()
        self.associate.user_set.add(self.user)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("change_membership", "view_member")))
        officer = UserFactory.create(is_superuser=False, is_staff=True)
        boss = UserFactory.create(is_staff=True)
        helper = UserFactory.create(is_superuser=False, is_staff=True)  # staff without the office: left alone
        for person, staff in ((officer, False), (boss, True), (helper, True)):
            if person != helper:
                self.officer.user_set.add(person)
            self.edit(person, groups=[self.active.pk])
            self.assertEqual((person.is_staff, list(person.groups.all())), (staff, [self.active]))

    def test_people_of_one_client_see_no_phone_or_address(self):
        self.setup()
        client, other = (UserFactory.create(is_superuser=False, phone='5085550100', addr='1 Example St')
                         for _ in range(2))
        OrgFactory.create(name='Example Club', user_in_charge=client).associated_users.add(other)
        self.client.force_login(client)
        page = self.client.get(reverse("accounts:detail", args=[other.pk]))
        self.assertContains(page, other.email)
        self.assertNotContains(page, '555-0100')
        self.assertNotContains(page, '1 Example St')
        self.assertContains(self.client.get(reverse("accounts:detail", args=[client.pk])), '555-0100')
        self.client.force_login(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename="view_user"))
        self.assertContains(self.client.get(reverse("accounts:detail", args=[other.pk])), '555-0100')

    def test_user_detail_view(self):
        self.setup()
        # Should be allowed to view own profile
        self.assertOk(self.client.get(reverse("accounts:detail", args=[1])))

        # Should not be allowed to view user profile without view_user permission
        self.assertOk(self.client.get(reverse("accounts:detail", args=[self.user2.pk])), 403)

        permission = Permission.objects.get(codename="view_user")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("accounts:detail", args=[self.user2.pk])))

        # Same permissions currently apply for accessing member profiles
        # (To require view_member permissions for this as well, you would need to update the Mixin)
        self.associate.user_set.add(self.user2)

        # Make sure user has missing CC report
        event = Event2019Factory.create(event_name="Test Event")
        event.datetime_end = timezone.now() + timezone.timedelta(days=-1)
        LeadFactory.create(event=event, crew_chief=self.user2)

        self.assertOk(self.client.get(reverse("accounts:detail", args=[self.user2.pk])))

    def test_more_events_worked_take_no_more_queries(self):
        from events.models import Hours

        def worked(n):
            for _ in range(n):  # older hours name a service, and the profile shows its category
                Hours.objects.create(event=Event2019Factory.create(), user=self.user, hours=1, service=ServiceFactory.create())
        self.assertQueriesHold(reverse("accounts:detail", args=[self.user.pk]), worked)

    def queries_of(self, url, status=200):
        """The SQL a page ran."""
        with CaptureQueriesContext(connection) as asked:
            self.assertOk(self.client.get(url), status)
        return [query['sql'] for query in asked]

    def test_a_profile_asks_only_for_what_it_shows(self):
        """Stats are for members and office hours for people on exec, so a client's page looks for neither."""
        self.user.user_permissions.add(Permission.objects.get(codename='view_user'))
        client = UserFactory.create(password='x')
        page = self.client.get(reverse('accounts:detail', args=[client.pk]))
        self.assertOk(page)
        self.assertEqual(('filmsccd' in page.context, 'chiefed_count' in page.context, page.context['office_hours']),
                         (False, False, []))
        self.assertFalse([sql for sql in self.queries_of(reverse('accounts:detail', args=[client.pk]))
                          if 'events_officehour' in sql])

    def test_a_profile_still_shows_an_officers_hours_and_a_members_stats(self):
        from events.models import OfficeHour
        from events.tests.generators import LocationFactory, term_around
        self.user.groups.add(Group.objects.get_or_create(name='Officer')[0])
        models.Officer.objects.create(title='Secretary', user=self.user)
        OfficeHour.objects.create(officer=self.user, term=term_around(timezone.localdate(), test=self), day=2,
                                  location=LocationFactory.create(), hour_start=datetime.time(13),
                                  hour_end=datetime.time(14))
        Event2019Factory.create(kind=EventKind.for_purpose(EventKind.Purpose.FILM)).positions.create(
            person=self.user, tier='chief')
        page = self.client.get(reverse('accounts:detail', args=[self.user.pk]))
        self.assertContains(page, 'Office hours')
        self.assertEqual((page.context['office_hours'], page.context['filmsccd'], page.context['chiefed_count']),
                         ([('Tuesday', datetime.time(13), datetime.time(14))], 1, 1))

    def test_who_may_open_a_profile_reads_the_persons_clients_once(self):
        """The rules for people of the same client walk the person's clients seven ways."""
        stranger = UserFactory.create(password='x')
        asked = self.queries_of(reverse('accounts:detail', args=[stranger.pk]), 403)
        self.assertEqual(len([sql for sql in asked if 'FROM "events_organization" ' in sql]), 2)

    def test_edit_profile_reads_the_person_once(self):
        self.user.user_permissions.add(Permission.objects.get(codename='change_user'))
        person = UserFactory.create(password='x')
        person.groups.add(Group.objects.get_or_create(name='Active')[0])
        asked = self.queries_of(reverse('accounts:update', args=[person.pk]))
        self.assertEqual(len([sql for sql in asked if '"accounts_user"."id" = %d ' % person.pk in sql]), 1)
        # Their groups too: the form's boxes, and whether their login is theirs alone to change
        self.assertEqual(len([sql for sql in asked if '"accounts_user_groups"."user_id" = %d' % person.pk in sql
                              or '"accounts_user_groups"."user_id" IN (%d)' % person.pk in sql]), 1)

    def test_user_list(self):
        self.setup()
        # Test one and you've pretty much tested them all
        # Should not have permission by default
        self.assertOk(self.client.get(reverse("accounts:officers")), 403)

        permission = Permission.objects.get(codename="view_member")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("accounts:officers")))

    def test_me_direct_view(self):
        self.setup()

        # Will need view_user permission for redirect
        permission = Permission.objects.get(codename="view_user")
        self.user.user_permissions.add(permission)

        self.assertRedirects(self.client.get(reverse("accounts:me")), reverse("accounts:detail", args=[1]))

    def test_login(self):
        # Start logged in and check that it goes to the home page automatically
        self.assertRedirects(self.client.get(reverse("accounts:login")), reverse("home"))
        # It goes on to a page of this site, and never to another one
        self.assertRedirects(self.client.get(reverse("accounts:login"), {'next': reverse("accounts:preferences")}),
                             reverse("accounts:preferences"))
        for elsewhere in ('https://example.test/', '//example.test/', 'javascript:alert(1)'):
            self.assertRedirects(self.client.get(reverse("accounts:login"), {'next': elsewhere}), reverse("home"))

        # Logout and check that it goes to the login page
        self.client.logout()
        self.assertOk(self.client.get(reverse("accounts:login")))

    def test_logout_is_a_post(self):
        # Django 5 only logs out on a POST, so the account menu must offer a form and never a plain link
        logout_url = reverse("accounts:logout")
        shell = self.client.get(reverse("home")).content.decode()
        self.assertIn('<form method="post" action="%s"' % logout_url, shell)
        self.assertNotIn('href="%s"' % logout_url, shell)

        self.assertOk(self.client.post(logout_url))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_mdc(self):
        self.setup()

        # By default should not have permission
        self.assertOk(self.client.get(reverse("accounts:mdc")), 403)

        permission = Permission.objects.get(codename="view_member")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("accounts:mdc")))

    def test_mdc_raw(self):
        self.setup()

        # By default should not have permission
        self.assertOk(self.client.get(reverse("accounts:mdc_raw")), 403)

        permission = Permission.objects.get(codename="view_member")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("accounts:mdc_raw")))

    def test_mdc_xpr_raw(self):
        self.setup()

        # By default should not have permission
        self.assertOk(self.client.get(reverse("accounts:mdc_xpr_raw")), 403)

        permission = Permission.objects.get(codename="view_member")
        self.user.user_permissions.add(permission)

        # A comma in a name stays inside its cell, long names are cut to CPS2's 16 characters, and people without
        # an MDC are left out
        self.user.first_name, self.user.last_name, self.user.mdc = "Jo", "Example, Jr.", "1234"
        self.user.save()
        UserFactory.create(first_name="Alexandria", last_name="Longsurname", mdc="5678")
        UserFactory.create(first_name="Aaron", last_name="Nomdc", mdc="")

        response = self.client.get(reverse("accounts:mdc_xpr_raw"))
        self.assertOk(response)
        self.assertIn('lnl_xpr_mdc.csv', response['Content-Disposition'])
        rows = list(csv.reader(StringIO(response.content.decode())))
        self.assertEqual(rows[0][0], 'ContactName')
        self.assertEqual(rows[1][0], 'Contact Name')
        self.assertTrue(all(len(row) == len(rows[0]) for row in rows))
        contacts = rows[2:]
        self.assertEqual([row[0] for row in contacts], ["Alexandria Longs", "Jo Example, Jr."])
        self.assertEqual(contacts[0][8:14], ['0x5678', 'LNL MDC 1200', 'None', 'Selected', 'FALSE', 'Private Call'])
        self.assertEqual(contacts[1][8], '0x1234')

    def test_lnl_radios_follow_the_members_in_both_files(self):
        self.setup()
        self.user.user_permissions.add(Permission.objects.get(codename="view_member"))
        self.user.mdc = "1234"
        self.user.save()
        models.Radio.objects.create(name="Spare 3 (shop's)", mdc="0042")
        for name in ("Spare 4", "Spare 5"):  # saved in the admin with no MDC yet, so in neither file
            models.Radio.objects.create(name=name)
        xts = self.client.get(reverse("accounts:mdc_raw")).content.decode()
        self.assertIn('"0042","SPARE 3 SHOP"', xts)
        self.assertLess(xts.index('"1234"'), xts.index('"0042"'))
        rows = list(csv.reader(StringIO(self.client.get(reverse("accounts:mdc_xpr_raw")).content.decode())))
        self.assertEqual([(row[0], row[8]) for row in rows[2:]][-1], ("Spare 3 (shop's)", '0x0042'))
        page = self.client.get(reverse("accounts:mdc"))
        self.assertContains(page, "Spare 3 (shop&#x27;s)")
        self.assertEqual(page.context['shared'], [])

    def test_the_list_and_both_files_can_be_kept_to_a_group(self):
        """Active and officers, or alumni, with LNL's own radios in every one (#888)."""
        self.setup()
        self.user.user_permissions.add(Permission.objects.get(codename="view_member"))
        active, alumni = (Group.objects.get_or_create(name=name)[0] for name in ('Active', 'Alumni'))
        UserFactory.create(first_name="Here", last_name="Now", mdc="1111").groups.add(active)
        UserFactory.create(first_name="Gone", last_name="Since", mdc="2222").groups.add(alumni)
        models.Radio.objects.create(name="Spare 3", mdc="0042")
        for who, there, missing in (('active', '1111', '2222'), ('alumni', '2222', '1111')):
            for name in ('accounts:mdc', 'accounts:mdc_raw', 'accounts:mdc_xpr_raw'):
                with self.subTest(who=who, page=name):
                    found = self.client.get(reverse(name), {'who': who}).content.decode()
                    self.assertIn(there, found)
                    self.assertIn('0042', found)
                    self.assertNotIn(missing, found)
        page = self.client.get(reverse('accounts:mdc'), {'who': 'active'}).content.decode()
        self.assertIn(reverse('accounts:mdc_raw') + '?who=active', page)
        everyone = self.client.get(reverse('accounts:mdc_raw')).content.decode()
        self.assertTrue('1111' in everyone and '2222' in everyone)

    def test_radio_mdc_name(self):
        self.assertEqual(models.Radio(name="Spare radio #12, shop").mdc_name, "SPARE RADIO ")

    def test_lnl_radios_page(self):
        self.setup()
        url = reverse("accounts:mdc_radios")
        self.assertOk(self.client.get(url), 403)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=["edit_mdc", "view_member", "use_radio"]))
        self.assertOk(self.client.get(url))
        UserFactory.create(first_name="Sam", last_name="Member", mdc="ab12")

        def save(*rows, saved=0):
            data = {'radios-TOTAL_FORMS': len(rows), 'radios-INITIAL_FORMS': saved}
            for number, row in enumerate(rows):
                data.update({'radios-%d-%s' % (number, name): value for name, value in row.items()})
            return self.client.post(url, data)

        # Checking the MDCs against the members' reads the members once, however many radios the table has
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as asked:
            save(*({'name': 'Spare %d' % number, 'mdc': 'AB12', 'notes': ''} for number in range(4)))
        self.assertEqual(len([query for query in asked if '"mdc" IS NULL' in query['sql']]), 1)
        self.assertEqual(forms.RadioForm({'name': 'Spare 1', 'mdc': 'ab12x', 'notes': ''}).errors['mdc'],
                         ["Sam Member already has AB12. Change theirs first if it is moving to this radio."])
        # An MDC a member already sends is refused, by its first four characters and in any case
        page = save({'name': 'Spare 1', 'mdc': 'AB12', 'notes': ''})
        self.assertContains(page, "Sam Member already has AB12")
        self.assertFalse(models.Radio.objects.exists())
        self.assertRedirects(save({'name': 'Spare 1', 'mdc': '0101', 'checkout': 'on', 'notes': 'In the shop'}),
                             reverse("accounts:radio-checkout"))
        radio = models.Radio.objects.get()
        self.assertEqual((radio.name, radio.mdc, radio.checkout, radio.notes), ('Spare 1', '0101', True, 'In the shop'))
        # One the radio log has can't be removed, so the log keeps it; one with no log can
        self.user.groups.add(self.active)
        self.user.repeater_agreement = 'agreed'
        self.user.save()
        radios.move(radio, models.RadioMove.OUT, self.user, [])
        page = save({'id': radio.pk, 'name': 'Spare 1', 'mdc': '0101', 'notes': '', 'DELETE': 'on'}, saved=1)
        self.assertContains(page, "Spare 1 can&#x27;t be removed")
        self.assertTrue(models.Radio.objects.exists())
        # An MDC moves from one radio to another, or two swap, in one save; two radios given one MDC are refused
        a = models.Radio.objects.create(name="Spare A", mdc="0201")
        b = models.Radio.objects.create(name="Spare B", mdc="0202")
        rows = ({'id': radio.pk, 'name': 'Spare 1', 'mdc': '0101', 'checkout': 'on', 'notes': ''},)
        self.assertRedirects(save(*rows, {'id': a.pk, 'name': 'Spare A', 'mdc': '0202', 'notes': ''},
                                  {'id': b.pk, 'name': 'Spare B', 'mdc': '0201', 'notes': ''}, saved=3),
                             reverse("accounts:radio-checkout"))
        self.assertEqual([models.Radio.objects.get(pk=r.pk).mdc for r in (a, b)], ['0202', '0201'])
        self.assertRedirects(save(*rows, {'id': a.pk, 'name': 'Spare A', 'mdc': '0203', 'notes': ''},
                                  {'id': b.pk, 'name': 'Spare B', 'mdc': '0202', 'notes': ''}, saved=3),
                             reverse("accounts:radio-checkout"))
        self.assertEqual([models.Radio.objects.get(pk=r.pk).mdc for r in (a, b)], ['0203', '0202'])
        page = save(*rows, {'id': a.pk, 'name': 'Spare A', 'mdc': '0203', 'notes': ''},
                    {'id': b.pk, 'name': 'Spare B', 'mdc': '0203', 'notes': ''}, saved=3)
        self.assertContains(page, "Spare A has 0203 too")
        self.assertEqual(models.Radio.objects.get(pk=b.pk).mdc, '0202')
        a.delete()
        b.delete()
        spare = models.Radio.objects.create(name="Spare 2", mdc="0102")
        save({'id': radio.pk, 'name': 'Spare 1', 'mdc': '0101', 'checkout': 'on', 'notes': ''},
             {'id': spare.pk, 'name': 'Spare 2', 'mdc': '0102', 'notes': '', 'DELETE': 'on'}, saved=2)
        self.assertEqual(list(models.Radio.objects.all()), [radio])

    def test_radio_checkout(self):
        """Radios marked for it go out of the charger and back, each move ticking the radios in the charger (R1 to R5)."""
        self.setup()
        page = reverse("accounts:radio-checkout")
        self.assertOk(self.client.get(page), 403)
        self.user.groups.add(Group.objects.get_or_create(name="Active")[0])
        self.user.user_permissions.add(Permission.objects.get(codename="use_radio"))
        self.user.repeater_agreement = 'agreed'
        self.user.save()
        one = models.Radio.objects.create(name="Spare 1", mdc="0101", checkout=True)
        two = models.Radio.objects.create(name="Spare 2", mdc="0102", checkout=True)
        three = models.Radio.objects.create(name="Spare 3", mdc="0103", checkout=True)
        shop = models.Radio.objects.create(name="Shop", mdc="0104")
        self.assertEqual([radio for radio, missing in self.client.get(page).context['rows']], [one, two, three])

        def move(radio, kind, **data):
            return self.client.post(reverse("accounts:radio-move", args=[radio.pk, kind]), data)

        # Out: the other radios that should be in the charger are ticked; one not ticked shows missing
        self.assertRedirects(move(one, 'out', in_charger=[two.pk]), page)
        one.refresh_from_db()
        self.assertEqual((one.holder, one.since), (self.user, timezone.localdate()))
        entry = models.RadioMove.objects.get()
        self.assertEqual((list(entry.in_charger.all()), list(entry.missing.all())), ([two], [three]))
        self.assertEqual(radios.flagged(), {three})
        self.assertFalse(self.client.get(page, {'radio': '²', 'person': '²'}).context['narrowed'])  # nobody's number
        rows = self.client.get(page).context['rows']
        self.assertEqual(rows, [(one, False), (three, True), (two, False)])  # out, then missing, then the rest

        # Nor is one put back since the page was opened missing for want of a tick
        with transaction.atomic():
            entry = radios.move(one, 'in', self.user, [], shown=[str(two.pk)])
            self.assertEqual(list(entry.missing.all()), [two])
            transaction.set_rollback(True)
        self.assertEqual(forms.RadioMoveForm(one, 'in')['shown'].value(), '%d %d' % (two.pk, three.pk))

        # A radio not marked for checkout, or one already out, can't be taken
        move(shop, 'out')
        move(one, 'out')
        self.assertEqual(models.RadioMove.objects.count(), 1)

        # A hand-off checks nothing, and only to someone who may hold a radio
        other = UserFactory.create(first_name="Sam", last_name="Other", repeater_agreement='agreed', is_superuser=False)
        self.assertOk(move(one, 'hand-off', to=other.pk))
        self.assertEqual(models.Radio.objects.get(pk=one.pk).holder, self.user)
        other.user_permissions.add(Permission.objects.get(codename="use_radio"))
        self.assertRedirects(move(one, 'hand-off', to=other.pk), page)
        one.refresh_from_db()
        self.assertEqual((one.holder, one.since), (other, timezone.localdate()))
        self.assertEqual(radios.flagged(), {three})  # a hand-off is no charger check

        # In: everything ticked, so nothing is missing any more
        self.assertRedirects(move(one, 'in', in_charger=[two.pk, three.pk]), page)
        one.refresh_from_db()
        self.assertEqual((one.holder, one.since), (None, None))
        self.assertEqual(radios.flagged(), set())
        self.assertEqual([entry.kind for entry in models.RadioMove.objects.all()], ['in', 'hand-off', 'out'])

    def test_repeater_manager_is_told_of_newly_missing_radios(self):
        """Told once per radio, the first check that finds it missing, in the ways chosen in Preferences (R9)."""
        self.setup()
        manager = UserFactory.create(first_name="Rae", last_name="Manager", email="rae@example.com")
        manager.groups.add(Group.objects.get(name="Repeater Manager"))
        self.user.user_permissions.add(Permission.objects.get(codename="use_radio"))
        self.user.repeater_agreement = 'agreed'
        self.user.save()
        one, two, three = (models.Radio.objects.create(name="Spare %d" % n, mdc="010%d" % n, checkout=True)
                           for n in (1, 2, 3))

        def move(*args, **kwargs):
            mail.outbox = []
            with self.captureOnCommitCallbacks(execute=True):
                radios.move(*args, **kwargs)
            return mail.outbox

        sent = move(one, models.RadioMove.OUT, self.user, [two])
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].subject, "Radios missing from the charger: Spare 3")
        self.assertIn("rae@example.com", sent[0].to + sent[0].bcc)
        self.assertEqual(move(one, models.RadioMove.IN, self.user, [two]), [])  # still missing: already told
        self.assertEqual(move(two, models.RadioMove.OUT, self.user, [one, three]), [])  # all there
        models.UserPreferences.objects.update_or_create(user=manager, defaults={'cc_add_subscriptions': ['slack']})
        with mock.patch('events.tell.slack') as slack:
            self.assertEqual(move(two, models.RadioMove.IN, self.user, []), [])  # Slack only, as chosen
        self.assertEqual(slack.call_count, 1)

    def test_members_radios(self):
        """A member adds a radio, the Repeater Manager approves it, the owner asks to transfer it and then retires one
        (docs/plans/radios.md, R14 to R16)."""
        self.setup()
        mine = reverse("accounts:radio-mine")
        self.assertOk(self.client.get(mine), 403)  # only for people in LNL
        self.user.groups.add(self.active)
        self.user.email = "owner@example.com"
        self.user.save()
        manager = UserFactory.create(first_name="Rae", last_name="Manager", email="rae@example.com")
        manager.groups.add(Group.objects.get(name="Repeater Manager"))
        self.assertOk(self.client.get(mine))

        # Adding: the agreement is needed, and given here if it wasn't before; the Repeater Manager is told
        add = reverse("accounts:radio-mine-add")
        details = {'manufacturer': 'Motorola', 'radio_model': 'XPR 7550', 'serial': 'SN-1', 'needs_help': 'on',
                   'note': 'Bought used'}
        self.assertFormError(self.client.post(add, details).context['form'], 'agree', 'This field is required.')
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(add, dict(details, agree='on')), mine)
        radio = models.Radio.objects.get()
        self.assertEqual((radio.owner, radio.status, radio.mdc, radio.needs_help), (self.user, 'asked', None, True))
        self.user.refresh_from_db()
        self.assertTrue(self.user.repeater_ok)
        self.assertEqual(mail.outbox[-1].subject, "Radio to approve: Motorola XPR 7550")
        self.assertIn("Bought used", mail.outbox[-1].body)

        # Members' radios stay off the MDC page, its files and Checkout
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=["view_member", "use_radio"]))
        self.assertEqual(list(self.client.get(reverse("accounts:mdc")).context['radios']), [])
        self.assertEqual(self.client.get(reverse("accounts:radio-checkout")).context['rows'], [])

        # The Repeater Manager's queue, and only theirs
        self.assertOk(self.client.get(reverse("accounts:radio-requests")), 403)
        self.client.force_login(manager)
        self.assertEqual(list(self.client.get(reverse("accounts:radio-requests")).context['waiting']), [radio])
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("accounts:radio-decide", args=[radio.pk, 'approve']), {'note': 'Programmed'})
        radio.refresh_from_db()
        self.assertEqual(radio.status, 'active')
        self.assertEqual(mail.outbox[-1].subject, "Your radio Motorola XPR 7550 was approved")

        # A transfer waits for the Repeater Manager, and only to someone in LNL who has agreed
        self.client.force_login(self.user)
        other = UserFactory.create(first_name="Sam", last_name="Other")
        transfer = reverse("accounts:radio-mine-change", args=[radio.pk, 'transfer'])
        self.assertFormError(self.client.post(transfer, {'to': other.pk}).context['form'], 'to',
                             "They need to be in LNL and to have agreed to the repeater guidelines.")
        other.groups.add(self.active)
        other.repeater_agreement = 'agreed'
        other.save()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(transfer, {'to': other.pk, 'note': 'Graduating'}), mine)
        radio.refresh_from_db()
        self.assertEqual((radio.owner, radio.transfer_to), (self.user, other))
        with self.captureOnCommitCallbacks(execute=True):
            radios.decide(radio, manager, True, '')
        radio.refresh_from_db()
        self.assertEqual((radio.owner, radio.transfer_to), (other, None))
        self.assertEqual(self.client.get(reverse("accounts:radio-mine-change", args=[radio.pk, 'retire'])).status_code,
                         404)  # no longer theirs

        # Retiring is the owner's, at once
        self.client.force_login(other)
        self.assertRedirects(self.client.post(reverse("accounts:radio-mine-change", args=[radio.pk, 'retire']),
                                              {'note': 'Broken'}), mine)
        radio.refresh_from_db()
        self.assertEqual(radio.status, 'retired')
        self.assertRaises(ValueError, radios.decide, radio, manager, True)
        self.assertEqual([change.kind for change in models.RadioChange.objects.all()],
                         ['retired', 'transferred', 'transfer-asked', 'approved', 'added'])

    def test_revoked_repeater_access_is_the_repeater_managers_to_give_back(self):
        self.setup()
        self.user.groups.add(self.active)
        self.user.user_permissions.add(Permission.objects.get(codename="use_radio"))
        manager = UserFactory.create(is_superuser=False)
        manager.groups.add(self.active, Group.objects.get(name="Repeater Manager"))
        shop = models.Radio.objects.create(name="Spare 1", mdc="0101", checkout=True)
        asked = models.Radio.objects.create(owner=self.user, manufacturer="Motorola", radio_model="XPR 7550",
                                            status=models.Radio.ASKED)
        self.client.force_login(manager)
        self.edit(self.user, repeater_agreement='revoked')
        self.assertEqual((self.user.repeater_agreement, self.user.repeater_ok), ('revoked', False))
        page = self.client.get(reverse("accounts:mdc"))
        self.assertEqual(list(page.context['revoked']), [self.user])
        type(self.user).objects.create(username='gone', repeater_agreement='revoked', is_active=False)
        self.assertEqual(list(self.client.get(reverse('accounts:mdc')).context['revoked']), [self.user])
        self.assertNotIn(self.user, page.context['not_agreed'])
        page = self.client.post(reverse("accounts:radio-decide", args=[asked.pk, 'approve']), {'note': ''}, follow=True)
        self.assertContains(page, "repeater access is revoked")

        # Nothing they can do agrees again, takes a radio or adds one
        self.client.force_login(self.user)
        told = "Your repeater access was revoked. Ask the Repeater Manager."
        self.assertContains(self.client.get(reverse("accounts:radio-checkout")), told)
        page = self.client.get(reverse("accounts:radio-mine"))
        self.assertContains(page, told)
        self.assertNotContains(page, reverse("accounts:radio-mine-add"))
        for url, data in ((reverse("accounts:radio-agreement"), {'answer': 'agreed'}),
                          (reverse("accounts:radio-move", args=[shop.pk, 'out']), {}),
                          (reverse("accounts:radio-mine-add"), {'manufacturer': 'Motorola', 'radio_model': 'XPR 7550',
                                                                'serial': 'SN-1', 'agree': 'on'})):
            self.assertContains(self.client.post(url, data, follow=True), told)
        self.assertRaises(PermissionDenied, radios.record_agreement, self.user, 'agreed')
        self.user.refresh_from_db()
        shop.refresh_from_db()
        self.assertEqual((self.user.repeater_agreement, shop.holder), ('revoked', None))
        self.assertEqual(models.Radio.objects.members().count(), 1)
        models.Radio.objects.filter(pk=shop.pk).update(holder=manager)
        with self.assertRaisesMessage(ValueError, "so can't be handed one"):
            radios.move(shop, models.RadioMove.HAND_OFF, manager, [], self.user)

        # Their own answer isn't theirs to change even with the permission, and someone else's is
        self.user.groups.add(Group.objects.get(name="Repeater Manager"))
        self.client.force_login(self.user)
        self.edit(self.user, repeater_agreement='agreed')
        self.assertEqual(self.user.repeater_agreement, 'revoked')
        self.client.force_login(manager)
        self.edit(self.user, repeater_agreement='agreed')
        self.assertTrue(self.user.repeater_ok)
        asked.refresh_from_db()
        radios.decide(asked, manager, True)

    def test_deleting_a_radio_in_the_admin_takes_its_logs(self):
        """The admin is the deliberate way through; the logs themselves can't be deleted there."""
        admin_user = UserFactory.create(is_superuser=True, is_staff=True)
        self.client.force_login(admin_user)
        radio = models.Radio.objects.create(manufacturer="Motorola", radio_model="CP200d", owner=admin_user,
                                            status='asked')
        models.RadioChange.objects.create(radio=radio, kind='added', by=admin_user)
        delete = reverse("admin:accounts_radio_delete", args=[radio.pk])
        self.assertNotContains(self.client.get(delete), "doesn&#x27;t have permission to delete")
        self.client.post(delete, {'post': 'yes'})
        self.assertFalse(models.Radio.objects.exists())
        self.assertFalse(models.RadioChange.objects.exists())
        kept = models.RadioChange.objects.create(radio=models.Radio.objects.create(name="Spare", mdc="0101"),
                                                 kind='added', by=admin_user)
        self.assertOk(self.client.post(reverse("admin:accounts_radiochange_delete", args=[kept.pk]), {'post': 'yes'}),
                      403)
        self.assertTrue(models.RadioChange.objects.filter(pk=kept.pk).exists())

    def test_the_mdc_page_warns_of_a_shared_mdc(self):
        self.setup()
        self.user.user_permissions.add(Permission.objects.get(codename="view_member"))
        UserFactory.create(first_name="Sam", last_name="Member", mdc="ab12")
        models.Radio.objects.create(name="Spare 1", mdc="AB12")
        self.assertEqual(self.client.get(reverse("accounts:mdc")).context['shared'], [('AB12', ['Sam Member', 'Spare 1'])])

    def test_shared_mdcs_reads_names_and_ids_only(self):
        """Home asks this too, so it reads three columns of each person, never the whole account."""
        from .mdc import shared_mdcs
        for last_name in ('Member', 'Other'):
            UserFactory.create(first_name="Sam", last_name=last_name, mdc="ab12")
        with CaptureQueriesContext(connection) as asked:
            self.assertEqual(shared_mdcs(), [('AB12', ['Sam Member', 'Sam Other'])])
        self.assertEqual(len(asked), 2)
        self.assertFalse([query['sql'] for query in asked if '"password"' in query['sql']])

    def test_secretary_dashboard(self):
        self.setup()

        # By default should not have permission
        self.assertOk(self.client.get(reverse("accounts:secretary_dashboard")), 403)

        permission = Permission.objects.get(codename="change_membership")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("accounts:secretary_dashboard")))

        # test that with 3 active users, quorum is 2
        for _ in range(3):
            active_user = UserFactory.create()
            self.active.user_set.add(active_user)
        self.assertContains(self.client.get(reverse("accounts:secretary_dashboard")), '<div class="lnl-stat-label">Quorum</div><div class="lnl-stat-value">2</div>', html=True)

        # test that with 4 active users, quorum is 3
        active_user = UserFactory.create()
        self.active.user_set.add(active_user)
        self.assertContains(self.client.get(reverse("accounts:secretary_dashboard")), '<div class="lnl-stat-label">Quorum</div><div class="lnl-stat-value">3</div>', html=True)

        # test that with 5 active users, quorum is 3
        active_user = UserFactory.create()
        self.active.user_set.add(active_user)
        self.assertContains(self.client.get(reverse("accounts:secretary_dashboard")), '<div class="lnl-stat-label">Quorum</div><div class="lnl-stat-value">3</div>', html=True)

    def test_secretary_lists_active_members_short_of_both_hours_and_meetings(self):
        """Up for deactivation: fewer than 4 hours rows and fewer than 4 General meetings in 8 weeks. Either one saves
        them, old ones don't count, and someone Away isn't listed."""
        from events.models import Hours
        from meetings.models import Meeting, MeetingType

        self.setup()
        self.user.user_permissions.add(Permission.objects.get(codename="change_membership"))
        now = timezone.now()
        category = Category.objects.create(name="Lighting")
        events = [Event2019Factory.create(datetime_start=now - timezone.timedelta(days=i + 1),
                                          datetime_end=now - timezone.timedelta(days=i)) for i in range(4)]
        old_events = [Event2019Factory.create(datetime_start=now - timezone.timedelta(weeks=20 + i),
                                              datetime_end=now - timezone.timedelta(weeks=20 + i)) for i in range(4)]
        general, other = MeetingType.objects.create(name="General"), MeetingType.objects.create(name="Exec")
        meetings = [Meeting.objects.create(datetime=now - timezone.timedelta(days=i + 1), meeting_type=general)
                    for i in range(4)]
        other_meetings = [Meeting.objects.create(datetime=now - timezone.timedelta(days=i + 1), meeting_type=other)
                          for i in range(4)]

        def member(name, worked=(), came=(), away=False):
            user = UserFactory.create(first_name=name, last_name="Tester")
            self.active.user_set.add(user)
            if away:
                Group.objects.get_or_create(name="Away")[0].user_set.add(user)
            for event in worked:
                Hours.objects.create(event=event, user=user, category=category, hours=2)
            for meeting in came:
                meeting.attendance.add(user)
            return user

        idle = member("Idle")
        nearly = member("Nearly", events[:3], meetings[:3])
        member("Worker", events, meetings[:1])
        member("Regular", events[:1], meetings)
        member("Both", events, meetings)
        stale = member("Stale", old_events, other_meetings)
        member("Gone", away=True)
        models.MembershipSettings.objects.update_or_create(pk=1, defaults={'meeting_type': general})
        listed = self.client.get(reverse("accounts:secretary_dashboard")).context['members_to_deactivate']
        self.assertEqual([user for user in listed if user.last_name == "Tester"], [idle, nearly, stale])  # by name

        # The numbers and the kind of meeting are settings, and the page says the ones in use
        def deactivate(**changed):
            models.MembershipSettings.objects.filter(pk=1).update(**changed)
            page = self.client.get(reverse("accounts:secretary_dashboard"))
            return page, [user for user in page.context['members_to_deactivate'] if user.last_name == "Tester"]
        page, listed = deactivate(inactive_hours=3)
        self.assertEqual(listed, [idle, stale])
        self.assertContains(page, "fewer than 3 hour entries and fewer than 4 General meetings in the last 8 weeks")
        page, listed = deactivate(inactive_hours=4, meeting_type=None)  # every kind counts
        self.assertEqual(listed, [idle, nearly])
        self.assertContains(page, "fewer than 4 hour entries and fewer than 4 meetings in the last 8 weeks")
        self.assertEqual(deactivate(meeting_type=general, inactive_weeks=30)[1], [idle, nearly])

    def test_secretary_activation_requirements(self):
        """Activation needs 5 different events, 3 meetings and PIT 1 or higher; without the PIT they wait on it"""
        from events.models import Hours
        from meetings.models import Meeting, MeetingType
        from projection.models import PITLevel, PitInstance, Projectionist

        self.setup()
        self.user.user_permissions.add(Permission.objects.get(codename="change_membership"))
        now = timezone.now()
        events = [Event2019Factory.create(event_name="Event %d" % i, datetime_start=now - timezone.timedelta(days=i + 1),
                                          datetime_end=now - timezone.timedelta(days=i)) for i in range(5)]
        general = MeetingType.objects.create(name="General")
        meetings = [Meeting.objects.create(datetime=now - timezone.timedelta(days=i + 1), meeting_type=general)
                    for i in range(3)]
        pit1 = PITLevel.objects.create(name_short="P1", name_long="PIT1", ordering=0)
        pit2 = PITLevel.objects.create(name_short="P2", name_long="PIT2", ordering=1)
        service = Service.objects.create(longname="Lighting", base_cost=1,
                                         category=Category.objects.create(name="Lighting"))
        service2 = Service.objects.create(longname="Sound", base_cost=1,
                                          category=Category.objects.create(name="Sound"))

        def associate(name, n_events, pit=None, pit_valid=True):
            user = UserFactory.create(first_name=name, last_name="Tester")
            self.associate.user_set.add(user)
            for event in events[:n_events]:
                Hours.objects.create(event=event, user=user, service=service, hours=2)
            for meeting in meetings:
                meeting.attendance.add(user)
            if pit:
                PitInstance.objects.create(projectionist=Projectionist.objects.create(user=user), pit_level=pit,
                                           valid=pit_valid, created_on=now.date())
            return user

        ready = associate("Ready", 5, pit1)
        higher_pit = associate("Higher", 5, pit2)
        no_pit = associate("Nopit", 5)
        invalid_pit = associate("Invalid", 5, pit1, pit_valid=False)
        # Five hour entries, but only on three events: not enough.
        repeats = associate("Repeats", 3, pit1)
        for event in events[:2]:
            Hours.objects.create(event=event, user=repeats, service=service2, hours=1)

        rules = models.MembershipSettings.objects.update_or_create(pk=1, defaults={'activation_level': pit1})[0]
        page = self.client.get(reverse("accounts:secretary_dashboard"))
        context = page.context
        self.assertContains(page, "Associates with 5 different events and 3 meetings in the last 17 weeks, and PIT1 or higher.")
        self.assertEqual(context['members_to_activate'], [higher_pit, ready])  # by name
        self.assertEqual(context['members_waiting_on_pit'], [invalid_pit, no_pit])

        # Another level, fewer events, or no level at all
        def activate(**changed):
            for name, value in changed.items():
                setattr(rules, name, value)
            rules.save()
            return self.client.get(reverse("accounts:secretary_dashboard"))
        self.assertEqual(activate(activation_level=pit2).context['members_to_activate'], [higher_pit])
        self.assertIn(repeats, activate(activation_level=pit1, activation_events=3).context['members_to_activate'])
        page = activate(activation_level=None, activation_events=5)
        self.assertEqual(page.context['members_to_activate'], [higher_pit, invalid_pit, no_pit, ready])
        self.assertNotContains(page, "Waiting on")
        activate(activation_level=pit1)

        # With categories marked as required, all five events in lighting are no longer enough
        Category.objects.update(required_for_activation=True)
        Hours.objects.create(event=events[4], user=ready, category=service2.category, hours=1)
        # An empty row, left by a check-in, doesn't count
        Hours.objects.create(event=events[4], user=higher_pit, category=service2.category)
        response = self.client.get(reverse("accounts:secretary_dashboard"))
        context = response.context
        self.assertCountEqual(context['members_to_activate'], [ready])
        self.assertCountEqual(context['members_waiting_on_pit'], [])
        self.assertEqual({m.pk: m.activation_missing for m in context['members_missing_categories']},
                         {higher_pit.pk: ['Sound'], no_pit.pk: ['Sound', 'PIT1'], invalid_pit.pk: ['Sound', 'PIT1']})
        self.assertContains(response, "missing: sound")

    def test_who_is_missing_a_category_takes_no_more_queries_with_more_categories_required(self):
        from .membership import missing_activation_categories
        member = UserFactory.create()
        Category.objects.update(required_for_activation=False)
        Category.objects.create(name='Rigging', required_for_activation=True)

        def asked():
            with CaptureQueriesContext(connection) as queries:
                missing = missing_activation_categories([member], timezone.now())
            return len(queries), missing[member.pk]
        one, names = asked()
        self.assertEqual(names, ['Rigging'])
        Category.objects.create(name='Power', required_for_activation=True)
        Category.objects.create(name='Video', required_for_activation=True)
        self.assertEqual(asked(), (one, ['Power', 'Rigging', 'Video']))

    def test_who_the_secretary_is_told_to_deactivate_and_associate(self):
        """An Active member with neither 4 events' hours nor 4 general meetings in 8 weeks; and anyone in no group who
        came to something lately. Two of each are two of each, not four."""
        from events.models import Hours
        from meetings.models import Meeting, MeetingType
        self.setup()
        self.user.user_permissions.add(Permission.objects.get(codename="change_membership"))
        now = timezone.now()
        events = [Event2019Factory.create(datetime_start=now - timezone.timedelta(days=i + 1),
                                          datetime_end=now - timezone.timedelta(days=i)) for i in range(4)]
        general = MeetingType.objects.create(name="General")
        meetings = [Meeting.objects.create(datetime=now - timezone.timedelta(days=i + 1), meeting_type=general)
                    for i in range(4)]

        def person(n_events, n_meetings, group=None):
            user = UserFactory.create()
            if group:
                group.user_set.add(user)
            for event in events[:n_events]:
                Hours.objects.create(event=event, user=user, hours=2)
            for meeting in meetings[:n_meetings]:
                meeting.attendance.add(user)
            return user

        idle, some = person(0, 0, self.active), person(2, 2, self.active)
        person(4, 0, self.active), person(0, 4, self.active)
        worked, came = person(1, 0), person(2, 2)
        context = self.client.get(reverse("accounts:secretary_dashboard")).context
        self.assertCountEqual(context['members_to_deactivate'], [idle, some])
        self.assertCountEqual(context['members_to_associate'], [worked, came])

    def test_every_away_member_is_listed_with_or_without_an_end_date(self):
        self.setup()
        self.user.user_permissions.add(Permission.objects.get(codename="change_membership"))
        self.assertContains(self.client.get(reverse("accounts:secretary_dashboard")), 'Nobody is away.')
        away = Group.objects.get_or_create(name='Away')[0]
        dated, open_ended = UserFactory.create(away_exp=datetime.date(2030, 5, 1)), UserFactory.create()
        away.user_set.add(dated, open_ended)
        self.active.user_set.add(open_ended)  # Away keeps them off the list to deactivate, so this is their only list
        page = self.client.get(reverse("accounts:secretary_dashboard"))
        self.assertCountEqual(page.context['members_on_away'], [dated, open_ended])
        self.assertNotIn(open_ended, page.context['members_to_deactivate'])
        self.assertContains(page, 'until May 1, 2030')
        self.assertContains(page, 'no end date')
        self.assertNotContains(page, 'Nobody is away.')

    def test_the_membership_settings_start_from_the_level_and_meeting_found_by_name(self):
        from meetings.models import MeetingType
        from projection.models import PITLevel
        make_the_row = importlib.import_module('accounts.migrations.0036_membership_settings_row').make_the_row
        models.MembershipSettings.objects.all().delete()
        make_the_row(apps, None)
        rules = models.MembershipSettings.objects.get()
        self.assertEqual((rules.activation_level, rules.meeting_type), (None, None))
        level = PITLevel.objects.create(name_short="P1", name_long="PIT1", ordering=0)
        general = MeetingType.objects.create(name="General")
        make_the_row(apps, None)  # a row already there is kept
        self.assertIsNone(models.MembershipSettings.objects.get().activation_level)
        models.MembershipSettings.objects.all().delete()
        make_the_row(apps, None)
        rules = models.MembershipSettings.objects.get()
        self.assertEqual((rules.activation_level, rules.meeting_type), (level, general))
        self.assertEqual((rules.activation_events, rules.activation_meetings, rules.activation_weeks), (5, 3, 17))
        self.assertEqual((rules.inactive_hours, rules.inactive_meetings, rules.inactive_weeks), (4, 4, 8))

    def test_shame(self):
        self.setup()

        # By default should not have permission
        self.assertOk(self.client.get(reverse("accounts:shame")), 403)

        permission = Permission.objects.get(codename="view_member")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("accounts:shame")))

    def test_a_reset_link_refuses_a_weak_password_and_takes_a_good_one(self):
        person = UserFactory.create(email='local@example.com', is_superuser=False)
        person.set_password('Quiet-harbor-41')
        person.save()
        self.client.logout()
        self.client.post(reverse('accounts:reset:start'), {'email': person.email})
        link = next(word for word in mail.outbox[-1].body.split() if '/reset/confirm/' in word)
        form = self.client.get(link, follow=True).redirect_chain[-1][0]  # Django moves the token into the session
        for weak in ('a', '8675309123', 'password123'):
            page = self.client.post(form, {'new_password1': weak, 'new_password2': weak})
            self.assertTrue(page.context['form'].errors, weak)
        self.client.post(form, {'new_password1': 'Slow-river-88', 'new_password2': 'Slow-river-88'})
        person.refresh_from_db()
        self.assertTrue(person.check_password('Slow-river-88'))

    def test_the_password_page_sends_someone_signed_out_to_log_in(self):
        self.client.logout()
        url = reverse("accounts:password", args=[self.user.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('?next=' + url, response.url)
        # Whoever the address names, an account or nobody at all
        for address in (url, reverse("accounts:password", args=[self.user.pk + 1000])):
            for ask in (self.client.get, self.client.post):
                self.assertRedirects(ask(address), reverse("accounts:login") + "?next=" + address,
                                     fetch_redirect_response=False)

    def test_password_set_view(self):
        self.setup()

        # Change own password (superuser)
        self.assertOk(self.client.get(reverse("accounts:password", args=[1])))

        data = {
            'new_password1': 'Password.1',
            'new_password2': 'Password.1',
            'save': 'Set Password'
        }

        # A password that is too short, all numbers or a common one is refused
        for weak in ('a', '8675309123', 'password123'):
            page = self.client.post(reverse("accounts:password", args=[1]),
                                    {'new_password1': weak, 'new_password2': weak, 'save': 'Set Password'})
            self.assertTrue(page.context['form'].errors, weak)

        # Should send to login page on success (rendered as view - status should be 200)
        self.assertOk(self.client.post(reverse("accounts:password", args=[1]), data))

        # Their own, not being a superuser: the old one is asked for, but only of someone who has one
        for password, form in ((make_password('12345'), PasswordChangeForm), ('', SetPasswordForm),
                               (make_password(None), SetPasswordForm)):
            models.User.objects.filter(pk=self.user.pk).update(is_superuser=False, password=password)
            self.user.refresh_from_db()
            self.client.force_login(self.user)
            page = self.client.get(reverse("accounts:password", args=[1]))
            self.assertIs(type(page.context['form']), form)
        self.assertContains(page, '<a class="lnl-page-back" href="%s">' % reverse("accounts:detail", args=[1]))

        # Non-superuser should not be allowed to set password for someone else
        another_user = UserFactory.create(password="789")
        self.assertOk(self.client.get(reverse("accounts:password", args=[another_user.pk])), 403)

    def test_changing_your_own_password_keeps_you_signed_in(self):
        self.assertRedirects(self.client.post(reverse("accounts:password", args=[self.user.pk]), {
            'old_password': '12345', 'new_password1': 'Quite-long-1', 'new_password2': 'Quite-long-1'}),
            reverse("accounts:detail", args=[self.user.pk]))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Quite-long-1'))

    def test_someone_in_two_groups_is_listed_once_as_having_no_mdc(self):
        self.setup()
        self.user.user_permissions.add(Permission.objects.get(codename="view_member"))
        self.user2.groups.add(self.active, self.officer)
        page = self.client.get(reverse("accounts:mdc"))
        self.assertEqual(list(page.context['not_agreed']), [self.user2])
        self.assertEqual(list(page.context['waiting_for_mdc']), [])
        self.user2.repeater_agreement = 'not-now'
        self.user2.save()
        self.assertEqual(list(self.client.get(reverse("accounts:mdc")).context['not_agreed']), [])
        self.user2.repeater_agreement = 'agreed'
        self.user2.save()
        self.assertEqual(list(self.client.get(reverse("accounts:mdc")).context['waiting_for_mdc']), [self.user2])

    def test_repeater_agreement(self):
        """Agreeing later (R12), checkout needing it (R13), and the Repeater Manager's field on the profile (R10)."""
        self.setup()
        page = reverse("accounts:radio-agreement")
        self.assertOk(self.client.get(page), 403)  # only for people in LNL
        self.user.groups.add(self.active)
        self.user.user_permissions.add(Permission.objects.get(codename="use_radio"))
        radio = models.Radio.objects.create(name="Spare 1", mdc="0101", checkout=True)
        out = reverse("accounts:radio-move", args=[radio.pk, 'out'])
        self.assertRedirects(self.client.get(out), page)
        self.assertContains(self.client.get(reverse("accounts:radio-checkout")), "first agree to the LNL Repeater")
        self.assertRedirects(self.client.post(page, {'answer': 'agreed'}), reverse("accounts:radio-checkout"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.repeater_ok)
        self.assertContains(self.client.get(page), "You agreed on %s." % date_format(timezone.localdate()))
        # Saving the page again keeps the date; agreeing here after agreeing on paper is a new one
        first = datetime.date(2024, 9, 2)
        for answer, kept in (('agreed', first), ('paper', timezone.localdate())):
            models.User.objects.filter(pk=self.user.pk).update(repeater_agreement=answer, repeater_agreed_on=first)
            self.client.post(page, {'answer': 'agreed'})
            self.user.refresh_from_db()
            self.assertEqual((self.user.repeater_agreement, self.user.repeater_agreed_on), ('agreed', kept))
        self.assertRedirects(self.client.post(out), reverse("accounts:radio-checkout"))
        self.assertEqual(models.Radio.objects.get().holder, self.user)
        # Someone who hasn't agreed can't be handed one
        self.user2.groups.add(self.active)
        self.assertRaises(ValueError, radios.move, radio, models.RadioMove.HAND_OFF, self.user, [], to=self.user2)
        # The Repeater Manager sets it on the profile
        self.user.user_permissions.add(Permission.objects.get(codename="edit_mdc"))
        manager = models.User.objects.get(pk=self.user.pk)
        self.assertIn('repeater_agreement', forms.UserEditForm(request_user=manager, instance=self.user2).fields)

    def test_every_kind_of_meeting_stays_ticked_when_the_page_offers_no_kinds(self):
        """The page draws no "every kind" box then, so saving it must not read the missing box as unticked."""
        from meetings.models import MeetingType
        MeetingType.objects.update(public_calendar=False)
        MeetingType.objects.create(name='Example Board', public_calendar=False)
        prefs = models.UserPreferences.objects.get_or_create(user=self.user)[0]
        prefs.meeting_invites_all = True
        prefs.save()
        self.assertRedirects(self.client.post(reverse("accounts:preferences"), {
            'cc_report_email': 'on', 'event_edit_email': 'on'}), reverse("accounts:preferences"))
        prefs.refresh_from_db()
        self.assertTrue(prefs.meeting_invites_all)

    def test_user_preferences(self):
        self.setup()

        # Check that settings load ok
        self.assertOk(self.client.get(reverse("accounts:preferences")))

        # Check that user preferences object exists (if it didn't already)
        self.assertTrue(models.UserPreferences.objects.filter(user=self.user).exists())

        # Report reminders need email, Slack or both: nothing ticked is refused, and nothing is saved.
        invalid_user_data = {
            'cc_add_email': 'on', 'cc_add_slack': 'on',
            'event_edit_email': 'on',
            'event_edited_field_subscriptions': [],
            'ignore_user_action': 'on',
        }

        valid_user_data = {
            'cc_add_slack': 'on',
            'cc_report_slack': 'on',
            'event_edit_email': 'on', 'event_edit_slack': 'on',
            'event_edited_field_subscriptions': ['event_name'],
            'ignore_user_action': 'on',
        }

        prefs = models.UserPreferences.objects.get(user=self.user)

        self.associate.user_set.add(self.user)

        # Invalid submission
        response = self.client.post(reverse("accounts:preferences"), invalid_user_data)
        self.assertContains(response, 'Report reminders need email, Slack or both.')
        prefs.refresh_from_db()
        self.assertEqual(prefs.cc_report_reminders, 'email')

        # Valid submission: saved, and back on the same page
        self.assertRedirects(self.client.post(reverse("accounts:preferences"), valid_user_data),
                             reverse("accounts:preferences"))

        prefs.refresh_from_db()
        self.assertEqual(list(prefs.cc_add_subscriptions), ['slack'])
        self.assertEqual(prefs.cc_report_reminders, 'slack')
        self.assertEqual(prefs.event_edited_notification_methods, 'all')
        self.assertTrue(prefs.ignore_user_action)
        # Check that all required event edit fields are included
        self.assertEqual(
            prefs.event_edited_field_subscriptions,
            ['event_name', 'location', 'datetime_setup_complete', 'datetime_start', 'datetime_end']
        )

        # The page shows what was saved, and no theme setting
        response = self.client.get(reverse("accounts:preferences"))
        self.assertNotContains(response, 'name="theme"')
        self.assertContains(response, 'name="cc_report_slack" id="id_cc_report_slack" aria-label="Report reminders, on Slack" checked')
        self.assertNotContains(response, 'name="cc_report_email" id="id_cc_report_email" aria-label="Report reminders, by email" checked')

    def test_calendar_invites_follow_the_ticked_meetings(self):
        from meetings.models import MeetingType
        self.setup()
        general = MeetingType.objects.get_or_create(name='General')[0]
        data = {'cc_report_email': 'on', 'event_edit_email': 'on', 'meeting_invite_subscriptions': [general.pk]}
        self.client.post(reverse("accounts:preferences"), data)
        prefs = models.UserPreferences.objects.get(user=self.user)
        self.assertEqual(list(prefs.meeting_invite_subscriptions.all()), [general])
        # A kind archived since is kept, though the page no longer offers it
        MeetingType.objects.filter(pk=general.pk).update(archived=True)
        del data['meeting_invite_subscriptions']
        self.client.post(reverse("accounts:preferences"), data)
        prefs.refresh_from_db()
        self.assertEqual(list(prefs.meeting_invite_subscriptions.all()), [general])
        MeetingType.objects.filter(pk=general.pk).update(archived=False)
        self.client.post(reverse("accounts:preferences"), data)
        prefs.refresh_from_db()
        self.assertEqual(prefs.meeting_invite_subscriptions.count(), 0)

    def test_every_kind_of_meeting_is_off_at_first_and_keeps_the_ticked_kinds(self):
        from meetings.models import MeetingType
        self.setup()
        general = MeetingType.objects.get_or_create(name='General')[0]
        page = self.client.get(reverse("accounts:preferences"))
        self.assertContains(page, 'Every kind of meeting, new kinds too')
        self.assertNotContains(page, 'id="id_meeting_invites_all" checked')
        data = {'cc_report_email': 'on', 'event_edit_email': 'on', 'meeting_invites_all': 'on',
                'meeting_invite_subscriptions': [general.pk]}
        del data['meeting_invites_all']
        self.client.post(reverse("accounts:preferences"), data)  # General picked first
        data['meeting_invites_all'] = 'on'
        del data['meeting_invite_subscriptions']  # the page locks the kinds, so none are sent
        self.client.post(reverse("accounts:preferences"), data)
        prefs = models.UserPreferences.objects.get(user=self.user)
        self.assertTrue(prefs.meeting_invites_all)
        self.assertEqual(list(prefs.meeting_invite_subscriptions.all()), [general])  # kept for when it is unticked
        page = self.client.get(reverse("accounts:preferences"))
        self.assertContains(page, 'id="id_meeting_invites_all" checked')
        self.assertContains(page, 'js/meeting-invites.js')
        del data['meeting_invites_all']
        data['meeting_invite_subscriptions'] = [general.pk]
        self.client.post(reverse("accounts:preferences"), data)
        prefs.refresh_from_db()
        self.assertFalse(prefs.meeting_invites_all)
        self.assertEqual(list(prefs.meeting_invite_subscriptions.all()), [general])

    def test_kinds_off_the_public_calendar_are_offered_only_to_those_who_see_meetings(self):
        from meetings.models import MeetingType
        MeetingType.objects.create(name='Budget huddle', public_calendar=False)
        self.assertNotContains(self.client.get(reverse("accounts:preferences")), 'Budget huddle')
        self.user.user_permissions.add(Permission.objects.get(codename="view_mtg"))
        self.assertContains(self.client.get(reverse("accounts:preferences")), 'Budget huddle')

    def test_an_error_with_every_kind_ticked_keeps_the_saved_kinds(self):
        from meetings.models import MeetingType
        self.setup()
        general = MeetingType.objects.get_or_create(name='General')[0]
        base = {'cc_report_email': 'on', 'event_edit_email': 'on'}
        self.client.post(reverse("accounts:preferences"), dict(base, meeting_invite_subscriptions=[general.pk]))
        # No report reminder way ticked: the page comes back with an error, every kind ticked, the kinds not sent
        page = self.client.post(reverse("accounts:preferences"), {'event_edit_email': 'on', 'meeting_invites_all': 'on'})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['form']['meeting_invite_subscriptions'].value(), [str(general.pk)])

    def test_user_lookup(self):
        self.setup()
        self.officer.user_set.add(self.user)
        request = self.request_factory.get("/", {'term': 'test'})
        request.user = self.user
        lookup = lookups.UserLookup()
        # Allowed means "doesn't raise": ajax_select ignores what check_auth returns.
        self.assertIsNone(lookup.check_auth(request))

        # Test get_query with bogus query
        self.assertEqual(list(lookup.get_query('1234', request, False)), [])

        # Test get_query with valid query
        self.assertIn(self.user, list(lookup.get_query('test user', request, False)))

        # Test format_match with default user
        self.assertEqual(lookup.format_match(self.user), "&nbsp;<strong>[testuser]</strong> <i>(Officer)</i>")

        self.officer.user_set.remove(self.user)
        # Test format_match with non-associated member
        self.assertEqual(lookup.format_match(self.user), "&nbsp;<strong>[testuser]</strong>")
        
        # Test that active members show up before non-active members in the list
        inactive_user = UserFactory.create(username="alphabetically_first", first_name="Adam", last_name="Adamson")
        self.associate.user_set.add(inactive_user)
        active_user = UserFactory.create(username="last_alphabetically", first_name="Alice", last_name="Anderson")
        self.associate.user_set.add(active_user)
        # Before "active_user" becomes active, they should show up second
        self.assertEqual([inactive_user, active_user], list(lookup.get_query("A", request, False)))
        # After "active_user" becomes active, they should jump to the front
        self.associate.user_set.remove(active_user)
        self.active.user_set.add(active_user)
        self.assertEqual([active_user, inactive_user], list(lookup.get_query("A", request, False)))

    def test_specific_lookups(self):
        self.setup()
        self.officer.user_set.add(self.user)
        request = self.request_factory.get("/", {'term': 'test'})
        request.user = self.user
        officer_lookup = lookups.OfficerLookup()
        member_lookup = lookups.MemberLookup()
        assoc_lookup = lookups.AssocMemberLookup()

        # Check auth: allowed means "doesn't raise"
        self.assertIsNone(officer_lookup.check_auth(request))
        self.assertIsNone(member_lookup.check_auth(request))
        self.assertIsNone(assoc_lookup.check_auth(request))

        # Test get_query
        self.assertIn(self.user, list(officer_lookup.get_query('test user', request)))
        self.assertIn(self.user, list(member_lookup.get_query('test user', request)))
        self.assertIn(self.user, list(assoc_lookup.get_query('test user', request)))

        # Test format_match
        self.assertEqual(officer_lookup.format_match(self.user), "&nbsp;<strong>[testuser]</strong>")
        self.assertEqual(member_lookup.format_match(self.user), "&nbsp;<strong>[testuser]</strong>")
        self.assertEqual(assoc_lookup.format_match(self.user), "&nbsp;<strong>[testuser]</strong>")


class LookupEndpointPermissionTests(test.TestCase):
    """
    The people pickers over HTTP, the only way they are really called. ajax_select
    discards what check_auth returns, so only a raise refuses; calling the method
    directly can't show whether a refusal has any effect.
    """
    PEOPLE_CHANNELS = ('Users', 'Attendees', 'Officers', 'Members', 'AssocMembers')

    def setUp(self):
        self.officer = Group.objects.get_or_create(name='Officer')[0]
        self.target = UserFactory.create(username='zelda', first_name='Zelda', last_name='Quist')
        self.target.groups.add(self.officer)
        self.client_account = UserFactory.create(username='client', password='x', is_superuser=False)
        self.member = UserFactory.create(username='member', password='x', is_superuser=False)
        self.member.groups.add(Group.objects.get_or_create(name='Active')[0])

    def get(self, channel):
        return self.client.get('/db/lookups/ajax_lookup/%s' % channel, {'term': 'Zelda'})

    def test_a_picker_waits_for_two_letters_and_answers_with_thirty_people_at_most(self):
        self.member.groups.add(self.officer)
        for number in range(lookups.LIMIT + 5):
            UserFactory.create(first_name='Zane', last_name='Example%02d' % number).groups.add(self.officer)
        self.client.force_login(self.member)
        for channel in self.PEOPLE_CHANNELS:
            with self.subTest(channel=channel):
                address = '/db/lookups/ajax_lookup/%s' % channel
                self.assertEqual(self.client.get(address, {'term': 'z'}).json(), [])
                self.assertEqual(len(self.client.get(address, {'term': 'za'}).json()), lookups.LIMIT)
                found = self.client.get(address, {'term': 'zane example07'}).json()
                self.assertEqual([person['value'] for person in found], ['Zane Example07'])
        box = forms.RadioMoveForm.base_fields['to'].widget.render('to', None)
        self.assertIn('&quot;minLength&quot;: 2', box)  # the browser doesn't ask sooner either

    def test_a_search_is_a_few_queries(self):
        """A picker asks at every pause in the typing: the session, the person, whether they may search (a member is
        asked nothing about clients), the people, and for the pickers that show them, their groups."""
        self.client.force_login(self.member)
        challenges.missing_roles()  # which group is which is kept, not asked each time
        for channel, queries in (('Users', 5), ('Attendees', 5), ('Members', 4)):
            with self.subTest(channel=channel), self.assertNumQueries(queries):
                self.assertEqual(self.get(channel).json()[0]['pk'], str(self.target.pk))

    def test_the_directory_is_asked_only_about_three_letters_or_more(self):
        request = RequestFactory().get('/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        with mock.patch('accounts.lookups.graph.search_or_create_users', return_value=[]) as asked:
            for channel in (lookups.UserLookup(), lookups.AttendeeLookup()):
                self.assertEqual(list(channel.get_query('qx', request)), [])
                asked.assert_not_called()
                self.assertEqual(list(channel.get_query('qxj', request)), [])
                asked.assert_called_once_with('qxj')
                asked.reset_mock()

    def test_the_directory_is_asked_only_by_a_pickers_box(self):
        self.client.force_login(self.member)
        with mock.patch('accounts.lookups.graph.search_or_create_users', return_value=[]) as asked:
            for channel in ('Users', 'Attendees'):
                address = '/db/lookups/ajax_lookup/%s' % channel
                self.assertEqual(self.client.get(address, {'term': 'qxj'}).json(), [])
                asked.assert_not_called()
                self.assertEqual(self.client.get(address, {'term': 'zelda'}).json()[0]['pk'], str(self.target.pk))
                self.assertEqual(self.client.get(address, {'term': 'qxj'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest').json(), [])
                asked.assert_called_once_with('qxj')
                asked.reset_mock()

    def test_anyone_signed_out_is_refused(self):
        for channel in self.PEOPLE_CHANNELS:
            with self.subTest(channel=channel):
                response = self.get(channel)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(b'zelda', response.content.lower())

    def test_an_account_outside_lnl_is_refused(self):
        self.client.force_login(self.client_account)
        for channel in self.PEOPLE_CHANNELS:
            with self.subTest(channel=channel):
                self.assertEqual(self.get(channel).status_code, 403)

    def test_a_member_may_search(self):
        self.client.force_login(self.member)
        for channel in self.PEOPLE_CHANNELS:
            with self.subTest(channel=channel):
                response = self.get(channel)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'zelda', response.content.lower())

    def test_every_word_narrows_the_search_and_a_blank_one_finds_nobody(self):
        self.client.force_login(self.member)
        UserFactory.create(first_name='Zelda', last_name='Other').groups.add(self.officer)
        for channel in ('Officers', 'Members', 'AssocMembers'):
            with self.subTest(channel=channel):
                url = '/db/lookups/ajax_lookup/%s' % channel
                self.assertEqual([each['pk'] for each in self.client.get(url, {'term': 'zelda qui'}).json()],
                                 [str(self.target.pk)])
                self.assertEqual(self.client.get(url, {'term': ' '}).json(), [])

    def test_a_client_in_charge_of_an_organization_may_search_users_only(self):
        # They add their own organization's people on its edit page (events.views.orgs.orgedit).
        OrgFactory.create(name='Some Client', user_in_charge=self.client_account)
        self.client.force_login(self.client_account)
        self.assertEqual(self.get('Users').status_code, 200)
        for channel in ('Attendees', 'Officers', 'Members', 'AssocMembers'):
            with self.subTest(channel=channel):
                self.assertEqual(self.get(channel).status_code, 403)


class UserTestCase(test.TestCase):
    def setUp(self):
        self.user = models.User.objects.create(username="lnl", first_name="Test", last_name="User")
        self.org = OrgFactory.create(name="LNL")
        self.org2 = OrgFactory.create(name="Test Client")
        self.alumni = Group.objects.create(name="Alumni")
        self.officer = Group.objects.create(name="Officer")
        self.active = Group.objects.create(name="Active")
        self.associate = Group.objects.create(name="Associate")
        self.away = Group.objects.create(name="Away")
        self.inactive = Group.objects.create(name="Inactive")

    def test_user_name(self):
        self.assertEqual(self.user.name, "Test User")

    def test_a_new_account_with_no_email_gets_its_wpi_address(self):
        self.assertEqual(self.user.email, 'lnl@wpi.edu')
        self.user.email = ''
        self.user.save()  # one taken off later stays off
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, '')

    def test_group_str(self):
        self.assertEqual(self.user.group_str, "Unaffiliated")
        self.alumni.user_set.add(self.user)
        self.officer.user_set.add(self.user)
        self.active.user_set.add(self.user)
        self.associate.user_set.add(self.user)
        self.away.user_set.add(self.user)
        self.inactive.user_set.add(self.user)

        result = self.user.group_str.split()

        self.assertIn("Alum", result)
        self.assertIn("Officer", result)
        self.officer.user_set.remove(self.user)
        result = self.user.group_str.split()
        self.assertIn("Active", result)
        self.active.user_set.remove(self.user)
        result = self.user.group_str.split()
        self.assertIn("Associate", result)
        self.associate.user_set.remove(self.user)
        result = self.user.group_str.split()
        self.assertIn("Away", result)
        self.away.user_set.remove(self.user)
        result = self.user.group_str.split()
        self.assertIn("Inactive", result)

    def test_all_orgs(self):
        self.org2.user_in_charge = self.user
        self.org2.save()
        self.org.associated_users.add(self.user)

        self.assertIn(self.org, list(self.user.all_orgs))
        self.assertIn(self.org2, list(self.user.all_orgs))

    def test_mdc_name(self):
        self.user.first_name = "Test"
        self.user.last_name = "User"
        self.assertEqual(self.user.mdc_name, "USER,TEST")

        # Should truncate longer names
        self.user.first_name = "Tester"
        self.user.last_name = "Persons"
        self.assertEqual(self.user.mdc_name, "PERSONS,TEST")


class SubmitterProfileTests(test.TestCase):
    def test_having_submitted_an_event_opens_its_peoples_profiles_only_for_a_member(self):
        submitter, contact = UserFactory.create(is_superuser=False), UserFactory.create(is_superuser=False)
        Event2019Factory.create(submitted_by=submitter, contact=contact)
        self.assertFalse(submitter.has_perm('accounts.view_user', contact))
        self.assertTrue(contact.has_perm('accounts.view_user', submitter))
        submitter.groups.add(Group.objects.get_or_create(name='Alumni')[0])
        submitter = models.User.objects.get(pk=submitter.pk)
        self.assertTrue(submitter.has_perm('accounts.view_user', contact))


class DirectoryTests(test.TestCase):
    """ Finding people in WPI's directory, with Microsoft's answers made up. """

    def setUp(self):
        # A search that found nobody is remembered, and every test here searches for the same words.
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)

    def search(self, **answer):
        response = mock.Mock(**{'raise_for_status.side_effect': None, 'json.return_value': answer})
        with mock.patch('accounts.graph.acquire_graph_access_token', return_value='token'), \
                mock.patch('accounts.graph.requests.get', return_value=response) as asked:
            found = graph.search_or_create_users('pat "example')
        self.assertIsNotNone(asked.call_args.kwargs.get('timeout'))
        return found

    def test_a_miss_is_remembered_but_a_failure_is_not(self):
        from django.core.cache import cache
        cache.clear()
        self.addCleanup(cache.clear)
        with mock.patch('accounts.graph.acquire_graph_access_token', return_value='token'), \
                mock.patch('accounts.graph.requests.get', side_effect=OSError('unreachable')) as asked, \
                self.assertLogs('accounts.graph', 'ERROR'):
            self.assertEqual(graph.search_or_create_users('Nobody Here'), [])
        self.assertEqual(self.search(value=[]), [])  # another name: asked
        nobody = mock.Mock(**{'raise_for_status.side_effect': None, 'json.return_value': {'value': []}})
        with mock.patch('accounts.graph.acquire_graph_access_token', return_value='token'), \
                mock.patch('accounts.graph.requests.get', return_value=nobody) as asked:
            self.assertEqual(graph.search_or_create_users('Nobody Here'), [])  # the failure wasn't remembered
            self.assertEqual(graph.search_or_create_users(' nobody here'), [])
        self.assertEqual(asked.call_count, 1)

    def test_someone_with_no_address_on_file_gets_their_own(self):
        person, = self.search(value=[{'givenName': 'Pat', 'surname': 'Example', 'mail': None, 'onPremisesSamAccountName': 'pexample'}])
        self.assertEqual((person.email, person.class_year), ('pexample@wpi.edu', None))
        self.assertFalse(person.has_usable_password())  # they log in with WPI

    def test_the_two_digit_class_year_is_read_as_the_century_it_can_be(self):
        coming = timezone.localdate().year + 4
        for digits, year in (('92', 1992), ('%02d' % (coming % 100), coming)):
            person, = self.search(value=[{
                'givenName': 'Pat', 'surname': 'Example', 'mail': None, 'onPremisesSamAccountName': 'pexample' + digits,
                'onPremisesExtensionAttributes': {'extensionAttribute2': digits}}])
            self.assertEqual(person.class_year, year)

    def test_accounts_with_a_blank_password_are_given_an_unusable_one(self):
        blank, local = models.User.objects.create(username='pexample'), UserFactory.create()
        importlib.import_module('accounts.migrations.0033_unusable_passwords').forward(apps, None)
        blank.refresh_from_db()
        local.refresh_from_db()
        self.assertFalse(blank.has_usable_password())
        self.assertTrue(local.check_password('12345'))

    def test_a_username_is_never_run_as_a_command(self):
        with mock.patch('subprocess.run') as run, mock.patch('os.popen') as shell:
            run.return_value.stdout = '123456\n'
            self.assertEqual(ldap.get_student_id('pat; echo hello'), '123456')
        run.assert_called_once_with(['id', '-u', '--', 'pat; echo hello'], capture_output=True, text=True)
        shell.assert_not_called()

    def test_the_username_is_the_logins_and_someone_without_one_is_left_out(self):
        models.User.objects.create(username='PExample')
        found = self.search(value=[{'givenName': 'Pat', 'surname': 'Example', 'mail': 'pat@wpi.edu', 'mailNickname': 'pat',
                                    'onPremisesSamAccountName': 'pexample'},
                                   {'givenName': 'Guest', 'surname': 'Person', 'mail': 'guest@example.com'}])
        self.assertEqual([person.username for person in found], ['PExample'])  # the account it had, found ignoring case
        self.assertEqual(models.User.objects.filter(username__iexact='pexample').count(), 1)

    def test_a_refusal_finds_nobody(self):
        with self.assertLogs('accounts.graph', 'ERROR'):
            self.assertEqual(self.search(error={'code': 'InvalidAuthenticationToken'}), [])

    def test_nothing_is_asked_until_someone_searches(self):
        with mock.patch('msal.ConfidentialClientApplication', side_effect=OSError('unreachable')):
            importlib.reload(graph)


class WpiIdTests(test.TestCase):
    """ WPI IDs from the directory's employeeId: at login, from a picker, and from Entra's list of users (made up). """

    def answer(self, *people):
        return mock.Mock(**{'raise_for_status.side_effect': None, 'json.return_value': {'value': list(people)}})

    def test_a_new_account_gets_its_id_and_a_failure_never_stops_the_login(self):
        person = models.User.objects.create(username='PExample', email='pexample@wpi.edu')
        with mock.patch('accounts.graph.acquire_graph_access_token', return_value='token'), \
                mock.patch('accounts.graph.requests.get', return_value=self.answer({'employeeId': '123456789'})) as asked, \
                self.settings(GRAPH_API_ENDPOINT='https://graph.example/users'):
            graph.fill_wpi_id({'username': 'pexample'})
            person.refresh_from_db()
            self.assertEqual(person.student_id, 123456789)
            graph.fill_wpi_id({'username': 'pexample'})  # has one now, so the directory isn't asked again
        self.assertEqual(asked.call_count, 1)
        self.assertIn("onPremisesSamAccountName eq 'PExample'", asked.call_args.kwargs['params']['$filter'])  # found ignoring case
        self.assertEqual(asked.call_args.kwargs['headers']['ConsistencyLevel'], 'eventual')
        other = models.User.objects.create(username='other')
        with mock.patch('accounts.graph.acquire_graph_access_token', side_effect=OSError('unreachable')), \
                self.settings(GRAPH_API_ENDPOINT='https://graph.example/users'), self.assertLogs('accounts.graph', 'ERROR'):
            graph.fill_wpi_id({'username': 'other'})
        other.refresh_from_db()
        self.assertIsNone(other.student_id)

    def test_a_database_error_leaves_the_login_able_to_go_on(self):
        models.User.objects.create(username='pexample')

        def fails(user, number):  # a save that breaks a rule: a second account with the same username
            models.User.objects.create(username='pexample')
        with mock.patch('accounts.graph.employee_id', return_value=123456789), \
                mock.patch('accounts.graph._keep_wpi_id', side_effect=fails), \
                self.assertLogs('accounts.graph', 'ERROR'):
            graph.fill_wpi_id({'username': 'pexample'})
        self.assertTrue(models.User.objects.filter(username='pexample').exists())  # the login's queries still work

    def test_an_id_on_another_account_is_left_off(self):
        models.User.objects.create(username='first', student_id=123456789)
        second = models.User.objects.create(username='second')
        graph._keep_wpi_id(second, 123456789)  # logged as a warning, which these tests silence
        second.refresh_from_db()
        self.assertIsNone(second.student_id)

    def test_a_picker_keeps_the_id_it_finds(self):
        found = {'givenName': 'Pat', 'surname': 'Example', 'mail': None, 'onPremisesSamAccountName': 'pexample', 'employeeId': '987654321'}
        with mock.patch('accounts.graph.acquire_graph_access_token', return_value='token'), \
                mock.patch('accounts.graph.requests.get', return_value=self.answer(found)):
            person, = graph.search_or_create_users('pat')
        self.assertEqual(person.student_id, 987654321)

    def test_a_picker_leaves_an_existing_account_alone(self):
        """ An account that already has the username may be someone else's, so it isn't given the directory's ID. """
        models.User.objects.create(username='pexample')
        found = {'givenName': 'Pat', 'surname': 'Example', 'mail': None, 'onPremisesSamAccountName': 'pexample', 'employeeId': '987654321'}
        with mock.patch('accounts.graph.acquire_graph_access_token', return_value='token'), \
                mock.patch('accounts.graph.requests.get', return_value=self.answer(found)):
            person, = graph.search_or_create_users('pat')
        self.assertIsNone(person.student_id)

    def test_a_new_account_is_looked_up_at_its_first_login(self):
        from django.conf import settings
        self.assertEqual(settings.SAML2_AUTH['TRIGGER'], {'CREATE_USER': 'accounts.graph.fill_wpi_id'})

    def test_only_digits_are_an_id(self):
        self.assertEqual([graph.wpi_id(value) for value in ('123456789', ' 012345678 ', '', None, 'n/a', '0', '\u00b2',
                                                            '1234567890')],
                         [123456789, 12345678, None, None, None, None, None, None])  # a superscript or a tenth digit too

    def run_import(self, people, *flags):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        with mock.patch('accounts.graph.everyone', return_value=people):
            call_command('import_wpi_ids', *flags, stdout=out)
        return out.getvalue()

    def person(self, login, surname, employee_id, mail=None, nickname=None):
        return {'onPremisesSamAccountName': login, 'mailNickname': nickname or login, 'mail': mail or login + '@wpi.edu',
                'givenName': 'Pat', 'surname': surname, 'employeeId': employee_id}

    def test_the_import_saves_only_plain_matches_and_only_when_asked(self):
        make = models.User.objects.create
        plain = make(username='plain', email='plain@wpi.edu', last_name='Example')
        by_mail = make(username='oddname', email='pat.example@wpi.edu', last_name='Example')
        own = make(username='own', email='own@wpi.edu', student_id=111111111)
        make(username='holder', email='holder@wpi.edu', student_id=222222222)
        clash = make(username='clash', email='clash@wpi.edu')
        reused = make(username='reused', email='reused@wpi.edu', last_name='Older')  # WPI gave the name to someone new
        crossed = make(username='crossed', email='someone@wpi.edu')  # its email is another person's
        nick = make(username='nick', email='nick-old@example.com')
        people = [self.person('plain', 'example', '333333333'),
                  self.person('pexample', 'Example', '444444444', mail='pat.example@wpi.edu'),
                  self.person('own', 'Own', '555555555'),
                  self.person('clash', 'Clash', '222222222'),
                  self.person('reused', 'Newer', '666666666'),
                  self.person('crossed', 'Crossed', '777777777'),
                  self.person('someone', 'Someone', '888888888'),
                  self.person('nlogin', 'Nick', '999999999', nickname='nick'),
                  self.person('noid', 'None', 'n/a')]
        said = self.run_import(people)
        self.assertIn('Would fill: plain -> plain@wpi.edu', said)
        self.assertIn('Would fill: oddname -> pat.example@wpi.edu', said)
        self.assertNotIn('333333333', said)  # IDs are never printed
        self.assertIn('Nothing saved', said)
        plain.refresh_from_db()
        self.assertIsNone(plain.student_id)

        said = self.run_import(people, '--save')
        self.assertIn('Filled 2, replaced 0, same 0, kept 1,', said)
        self.assertIn('ID on another account 1, doubtful 2,', said)
        self.assertIn('Doubtful, last name differs from reused@wpi.edu: reused', said)
        self.assertIn("Doubtful, the username is crossed@wpi.edu's, but the email is someone@wpi.edu's: crossed", said)
        self.assertIn('a directory nickname, not a login name: nick', said)
        for person, number in ((plain, 333333333), (by_mail, 444444444), (own, 111111111), (clash, None),
                               (reused, None), (crossed, None), (nick, None)):
            person.refresh_from_db()
            self.assertEqual(person.student_id, number, person.username)
        self.assertIn('replaced 1', self.run_import(people, '--save', '--replace'))
        own.refresh_from_db()
        self.assertEqual(own.student_id, 555555555)

    def test_two_accounts_reaching_one_person_are_both_left(self):
        make = models.User.objects.create
        first = make(username='pat', email='old@example.com')
        second = make(username='pat2', email='pat@wpi.edu')
        said = self.run_import([self.person('pat', 'Example', '123456789')], '--save')
        self.assertEqual(said.count('reached by more than one account'), 2)
        for person in (first, second):
            person.refresh_from_db()
            self.assertIsNone(person.student_id)

    def test_a_directory_that_cant_be_read_changes_nothing(self):
        from io import StringIO
        from django.core.management import CommandError, call_command
        with mock.patch('accounts.graph.everyone', side_effect=OSError('down')), \
                self.assertRaisesMessage(CommandError, 'could not be read'):
            call_command('import_wpi_ids', '--save', stdout=StringIO())

    def test_the_whole_directory_is_read_page_by_page(self):
        pages = [self.answer(self.person('a', 'A', '1')), self.answer(self.person('b', 'B', '2'))]
        pages[0].json.return_value['@odata.nextLink'] = 'https://graph.example/users?page=2'
        with mock.patch('accounts.graph.acquire_graph_access_token', return_value='token'), \
                mock.patch('accounts.graph.requests.get', side_effect=pages) as asked, \
                self.settings(GRAPH_API_ENDPOINT='https://graph.example/users'):
            people = graph.everyone()
        self.assertEqual([person['onPremisesSamAccountName'] for person in people], ['a', 'b'])
        self.assertEqual(asked.call_args_list[1].args[0], 'https://graph.example/users?page=2')
        self.assertIsNone(asked.call_args_list[1].kwargs['params'])


class OfficerImgTestCase(test.TestCase):
    def setup(self):
        self.user = models.User.objects.create(username="tester")
        img = SimpleUploadedFile(name="test.jpg", content=b"file data", content_type="image/jpeg")
        self.img = models.ProfilePhoto.objects.create(officer=self.user, img=img)
        self.img.save()

    def test_officer_img_cleanup(self):
        self.setup()

        models.ProfilePhoto.objects.get(officer=self.user).delete()

        self.assertFalse(os.path.exists(os.path.join(settings.MEDIA_ROOT, "officers", "tester.jpg")))

    def test_path_and_rename(self):
        self.setup()

        self.assertEqual(models.path_and_rename(self.img, self.img.img.name), "officers/tester.jpg")

        os.remove(os.path.join(settings.MEDIA_ROOT, "officers", "tester.jpg"))


class OfficerImgViewTestCase(ViewTestCase):
    def test_officer_photos(self):
        # General members should not have access to these pages
        self.assertOk(self.client.get(reverse("accounts:officer-photo", args=[self.user.pk])), 403)

        permission = Permission.objects.get(codename="change_membership")
        self.user.user_permissions.add(permission)

        # Not an officer, should redirect
        self.assertOk(self.client.get(reverse("accounts:officer-photo", args=[self.user.pk])), 302)

        officer_group = Group.objects.create(name="Officer")
        self.user.groups.add(officer_group)

        # The other view (for the current user) - behaves almost exactly the same
        self.assertOk(self.client.get(reverse("accounts:photo")))

        # Test with new file
        img = open('static/img/ms_signin_dark.png', 'rb')
        img2 = open('static/img/pdf-lnl-logo.png', 'rb')
        invalid_data = {
            'img': '',
            'save': 'Save Changes'
        }
        valid_data = {
            'img': img,
            'save': 'Save Changes'
        }

        update = {
            'img': img2,
            'save': 'Save Changes'
        }

        remove = {
            'img': img2,
            'save': 'Remove'
        }

        remove_none = {
            'img': '',
            'save': 'Remove'
        }

        # Returns form on invalid entry
        self.assertOk(self.client.post(reverse("accounts:photo"), invalid_data))

        # Redirects to user detail page if remove is clicked and there is no file in the database
        self.assertRedirects(self.client.post(reverse("accounts:photo"), remove_none),
                             reverse("accounts:detail", args=[self.user.pk]))

        # Test with valid data
        self.assertRedirects(self.client.post(reverse("accounts:photo"), valid_data),
                             reverse("accounts:detail", args=[self.user.pk]))

        # Test replacing previous file
        self.assertRedirects(self.client.post(reverse("accounts:photo"), update),
                             reverse("accounts:detail", args=[self.user.pk]))

        # Test removing the file
        self.assertContains(self.client.get(reverse("accounts:photo")), 'data-confirm="Remove this photo?"')
        self.assertRedirects(self.client.post(reverse("accounts:photo"), remove),
                             reverse("accounts:detail", args=[self.user.pk]))
        self.assertNotContains(self.client.get(reverse("accounts:photo")), 'value="Remove"')

        # Ensure file has been deleted from server
        self.assertFalse(os.path.exists(os.path.join(settings.MEDIA_ROOT, "officers", "testuser.png")))


class HelpersTestCase(ViewTestCase):
    def test_is_officer(self):
        # Test that failing to provide a user results in False
        self.assertFalse(is_officer(None))

        # Test with non-officer
        self.assertFalse(is_officer(self.user))

        # Test with officer
        Group.objects.create(name="Officer").user_set.add(self.user)
        self.assertTrue(is_officer(self.user))

class AdminTestCase(ViewTestCase):
    def test_an_officer_position_doesnt_list_everyone(self):
        self.user.is_superuser = True
        self.user.save()
        holder = UserFactory.create(first_name='Pat', last_name='Holder')
        models.ProfilePhoto.objects.create(officer=holder, img='officers/pholder.jpg')
        position = models.Officer.objects.create(title='Treasurer', user=holder)
        url = reverse('admin:accounts_officer_change', args=[position.pk])

        def add(n):
            for _ in range(n):
                person = UserFactory.create(first_name='Extra', last_name='Person')
                models.ProfilePhoto.objects.create(officer=person, img='officers/%s.jpg' % person.username)
        self.assertQueriesHold(url, add)
        page = self.client.get(url)
        # Picked by typing a name: the box holds only who has it now
        box = str(page.context['adminform'].form['user'])
        self.assertInHTML('<option value="%d" selected>Pat Holder</option>' % holder.pk, box)
        self.assertNotIn('Extra', box)
        self.assertContains(page, '<option value="%d">Extra Person</option>' % models.ProfilePhoto.objects.last().pk)
        self.assertQueriesHold(reverse('admin:accounts_officer_changelist'), lambda n: [
            models.Officer.objects.create(title='Position', user=UserFactory.create()) for _ in range(n)])
        self.client.post(url, {'title': 'Treasurer', 'user': self.user.pk, 'order': 100})
        position.refresh_from_db()
        self.assertEqual(position.user, self.user)

    def test_a_password_is_set_by_the_person_or_a_superuser(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "change_user")))
        boss, member = UserFactory.create(password='x', is_staff=True), UserFactory.create(password='x', is_superuser=False)
        data = {'password1': 'Quite-long-1', 'password2': 'Quite-long-1', 'usable_password': 'true'}

        def send(person):
            status = self.client.post(reverse('admin:auth_user_password_change', args=[person.pk]), data).status_code
            person.refresh_from_db()
            return status, person.check_password('Quite-long-1')

        def boxes(person):
            page = self.client.get(reverse('admin:accounts_user_change', args=[person.pk]))
            return [name for _, options in page.context['adminform'].fieldsets for name in options['fields']]
        self.assertEqual(send(boss), (403, False))
        self.assertEqual(send(member), (403, False))
        self.assertNotIn('password', boxes(member))
        self.assertIn('password', boxes(self.user))
        self.client.force_login(boss)
        self.assertIn('password', boxes(member))
        self.assertEqual(send(member), (302, True))

    def test_only_a_superuser_uses_add_user(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "add_user", "change_user")))
        url = reverse('admin:accounts_user_add')
        self.assertOk(self.client.get(url), 403)
        self.client.force_login(UserFactory.create(is_staff=True))
        self.assertOk(self.client.get(url))

    def test_there_is_one_row_of_membership_settings(self):
        self.client.force_login(UserFactory.create(is_staff=True))
        rules = models.MembershipSettings.load()
        self.assertOk(self.client.get(reverse('admin:accounts_membershipsettings_add')), 403)
        url = reverse('admin:accounts_membershipsettings_change', args=[rules.pk])
        page = self.client.get(url)
        data = {name: value if value is not None else '' for name, value in page.context['adminform'].form.initial.items()}
        self.client.post(url, dict(data, activation_events='6'))
        self.assertEqual(models.MembershipSettings.load().activation_events, 6)
        self.assertContains(self.client.post(url, dict(data, activation_events='0')), 'greater than or equal to 1')

    def change(self, person, **changes):
        """Send someone's admin page as it stands, with some fields changed; answers the response's status."""
        data = {'username': person.username, 'email': person.email, 'first_name': 'Pat', 'last_name': 'Example',
                'is_active': 'on', 'date_joined_0': '2030-01-01', 'date_joined_1': '12:00:00'}
        if person.is_staff:
            data['is_staff'] = 'on'
        status = self.client.post(reverse('admin:accounts_user_change', args=[person.pk]), dict(data, **changes)).status_code
        person.refresh_from_db()
        return status

    def test_only_a_superuser_changes_or_deletes_a_superuser(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "change_user", "delete_user")))
        boss = UserFactory.create(username='boss')
        self.assertOk(self.client.get(reverse('admin:accounts_user_change', args=[boss.pk])))
        self.assertEqual(self.change(boss, username='other', email='new@example.com', is_active=''), 403)
        self.assertEqual((boss.username, boss.is_active), ('boss', True))
        self.assertEqual(self.client.post(reverse('admin:accounts_user_delete', args=[boss.pk]), {'post': 'yes'}).status_code, 403)
        self.client.post(reverse('admin:accounts_user_changelist'), {
            'action': 'delete_selected', '_selected_action': [boss.pk], 'post': 'yes'})
        self.assertTrue(models.User.objects.filter(pk=boss.pk).exists())
        self.user.is_superuser = True
        self.user.save()
        self.assertEqual(self.change(boss, email='new@example.com'), 302)
        self.assertEqual(boss.email, 'new@example.com')

    def test_an_officers_login_is_theirs_or_a_superusers_to_change(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "change_user")))
        officer = UserFactory.create(username='officer', email='own@example.com', is_superuser=False, is_staff=True,
                                     password=None)
        member = UserFactory.create(username='member', is_superuser=False, password=None)
        for person, login in ((officer, ('officer', 'own@example.com')), (member, ('member', 'new@example.com'))):
            self.assertEqual(self.change(person, username='renamed', email='new@example.com'), 302)
            self.assertEqual((person.username, person.email, person.first_name), (*login, 'Pat'))
        password = {'password1': 'Quite-long-1', 'password2': 'Quite-long-1', 'usable_password': 'true'}
        for person, status in ((officer, 403), (self.user, 302)):
            for number in (person.pk, '%d_0A' % person.pk):  # however the address writes it
                url = reverse('admin:auth_user_password_change', args=[number])
                self.assertEqual(self.client.post(url, password).status_code, status)

    def test_only_a_superuser_changes_a_username(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "change_user")))
        member = UserFactory.create(username='member', is_superuser=False, password=None)
        for person in (member, self.user):  # their own too
            name = person.username
            self.assertEqual(self.change(person, username='renamed'), 302)
            self.assertEqual((person.username, person.first_name), (name, 'Pat'))
        self.client.force_login(UserFactory.create(is_staff=True))
        self.assertEqual(self.change(member, username='renamed'), 302)
        self.assertEqual(member.username, 'renamed')

    def test_an_email_with_an_lnldb_password_is_its_persons_or_a_superusers_to_change(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "change_user")))
        member = UserFactory.create(username='member', email='own@example.com', is_superuser=False)
        # Back with a mistake elsewhere, the page still shows the email that is saved, and then the rest saves
        page = self.client.post(reverse('admin:accounts_user_change', args=[member.pk]), {
            'username': 'member', 'email': 'new@example.com', 'class_year': 'soon'})
        self.assertContains(page, 'own@example.com')
        self.assertNotContains(page, 'new@example.com')
        self.assertEqual(self.change(member, email='new@example.com', class_year='2030'), 302)
        self.assertEqual((member.email, member.class_year), ('own@example.com', 2030))
        self.assertEqual(self.change(self.user, email='mine@example.com'), 302)
        self.assertEqual(self.user.email, 'mine@example.com')
        self.client.force_login(UserFactory.create(is_staff=True))
        self.assertEqual(self.change(member, email='new@example.com'), 302)
        self.assertEqual(member.email, 'new@example.com')

    def test_a_superuser_adds_someone_with_a_username_and_email(self):
        self.client.force_login(UserFactory.create(is_staff=True))
        url = reverse('admin:accounts_user_add')
        self.assertContains(self.client.get(url), 'name="username"')
        self.client.post(url, {'username': 'newcomer', 'usable_password': 'false'})
        person = models.User.objects.get(username='newcomer')
        self.assertEqual(self.change(person, email='new@example.com'), 302)
        self.assertEqual(person.email, 'new@example.com')

    def test_someone_with_a_log_in_the_admin_can_be_deleted(self):
        boss, member = UserFactory.create(is_staff=True), UserFactory.create()
        LogEntry.objects.log_actions(member.pk, [boss], CHANGE, 'Changed something.')
        self.client.force_login(boss)
        self.client.post(reverse('admin:accounts_user_delete', args=[member.pk]), {'post': 'yes'})
        self.assertFalse(models.User.objects.filter(pk=member.pk).exists())

    def test_groups_and_staff_status_need_change_membership(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "change_user")))
        officer = Group.objects.create(name="Officer")
        member = UserFactory.create(is_superuser=False)
        self.assertEqual(self.change(member, groups=[officer.pk], is_staff='on'), 302)
        self.assertEqual((member.is_staff, member.groups.count()), (False, 0))
        self.user.user_permissions.add(Permission.objects.get(codename="change_membership"))
        self.assertEqual(self.change(member, groups=[officer.pk], is_staff='on'), 302)
        self.assertEqual((member.is_staff, list(member.groups.all())), (True, [officer]))

    def test_a_staff_accounts_page_comes_back_with_its_mistake(self):
        # Unticking Staff status with a mistake elsewhere draws the page again, the login fields still read only.
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=("view_user", "change_user", "change_membership")))
        staff = UserFactory.create(username='staff', email='own@example.com', is_superuser=False, is_staff=True)
        self.assertEqual(self.change(staff, is_staff='', class_year='soon', username='renamed'), 200)
        self.assertEqual((staff.username, staff.is_staff), ('staff', True))
        self.assertEqual(self.change(staff, is_staff=''), 302)  # and without the mistake it still saves
        self.assertFalse(staff.is_staff)

    def test_a_wpi_id_is_on_one_account(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_user", "change_user")))
        UserFactory.create(student_id=111111111)
        member = UserFactory.create(is_superuser=False)
        self.assertEqual(self.change(member, student_id='111111111'), 200)  # back with an error
        self.assertIsNone(member.student_id)
        self.assertEqual(self.change(member, student_id='222222222'), 302)
        self.assertEqual(member.student_id, 222222222)

    def test_only_a_superuser_changes_a_group(self):
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='auth', content_type__model='group'))
        group = Group.objects.create(name="Officer")
        page = reverse('admin:auth_group_change', args=[group.pk])
        self.assertOk(self.client.get(page))
        for url in (page, reverse('admin:auth_group_add'), reverse('admin:auth_group_delete', args=[group.pk])):
            self.assertEqual(self.client.post(url, {'name': 'Renamed', 'post': 'yes'}).status_code, 403)
        self.user.is_superuser = True
        self.user.save()
        self.assertEqual(self.client.post(page, {'name': 'Renamed'}).status_code, 302)
        self.assertTrue(Group.objects.filter(pk=group.pk, name='Renamed').exists())

    def test_a_superuser_is_allowed_without_reading_every_permission(self):
        """Where permission names are not checked (production), nothing is read for a superuser. A deactivated one
        is asked about like anyone else, and where names are checked a typo still fails."""
        from django.core.exceptions import ObjectDoesNotExist
        boss, gone = UserFactory.create(is_superuser=True), UserFactory.create(is_superuser=True, is_active=False)
        with self.settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False):
            with self.assertNumQueries(0):
                self.assertTrue(boss.has_perm('accounts.view_user') and boss.has_perm('accounts.view_user', self.user)
                                and boss.has_perm('accounts.no_such_permission'))
            self.assertFalse(gone.has_perm('accounts.view_user') or gone.has_perm('accounts.view_user', self.user))
            self.assertFalse(self.user.has_perm('accounts.view_user'))
        with self.settings(PERMISSION_CHECK_PERMISSION_PRESENCE=True):
            self.assertTrue(boss.has_perm('accounts.view_user'))
            with self.assertRaises(ObjectDoesNotExist):
                boss.has_perm('accounts.no_such_permission')

    def test_superuser_permissions(self):
        self.user.is_staff = False
        self.user.user_permissions.add(Permission.objects.get(codename="view_user"))
        self.user.save()

        # normal users can't access any admin pages
        self.assertOk(self.client.get(reverse("admin:accounts_user_changelist")), 302)

        # staff can access the "User" admin page
        self.user.is_staff = True
        self.user.save()
        self.assertOk(self.client.get(reverse("admin:accounts_user_changelist")))

        # but not the "Superuser" page
        self.assertOk(self.client.get(reverse("admin:accounts_superuser_changelist")), 403)
        
        # superusers can access the "Superuser" page
        self.user.is_superuser = True
        self.user.save()
        self.assertOk(self.client.get(reverse("admin:accounts_superuser_changelist")))
        
        # superusers can't change their own superuser status
        self.assertOk(self.client.post(reverse("admin:accounts_superuser_change", args=(self.user.pk,)), {}), 403)
        
        # but they can change other people's
        user2 = UserFactory.create()
        self.assertOk(self.client.post(reverse("admin:accounts_superuser_change", args=(user2.pk,)), {}), 302)


class SharedEventTests(test.TestCase):
    """Whose profile opens through an event two people share (``perms.EventUserPermLogic``)."""

    def setUp(self):
        self.submitter, self.contact, self.lnl_contact, self.chief, self.assigned, self.stranger = (
            UserFactory.create(is_superuser=False) for _ in range(6))
        # Having submitted an event lets only a member see (SubmitterProfileTests)
        self.submitter.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.event = Event2019Factory.create(submitted_by=self.submitter, contact=self.contact,
                                             lnl_contact=self.lnl_contact)
        self.event.positions.create(person=self.chief, tier='chief')
        self.event.positions.create(person=self.assigned)

    def sees(self, viewer, person):
        # Read again, as each request reads the person signed in
        return perms.EventUserPermLogic().has_perm(models.User.objects.get(pk=viewer.pk), 'accounts.view_user', person)

    def test_whoever_submitted_asked_for_or_leads_an_event_sees_the_others(self):
        named = [self.submitter, self.contact, self.chief]
        self.assertTrue(all(self.sees(viewer, person) for viewer in named for person in named))
        for outsider in (self.stranger, self.assigned):
            self.assertFalse(any(self.sees(viewer, outsider) or self.sees(outsider, viewer) for viewer in named))
        # A row with nobody in it yet, and a chief on another event, tie nobody to this one
        self.event.positions.create(tier='chief')
        Event2019Factory.create().positions.create(person=self.stranger, tier='chief')
        self.assertFalse(self.sees(self.stranger, self.contact) or self.sees(self.contact, self.stranger))

    def test_the_lnl_contact_sees_and_is_not_seen(self):
        self.assertTrue(all(self.sees(self.lnl_contact, person) for person in (self.submitter, self.contact, self.chief)))
        self.assertFalse(any(self.sees(viewer, self.lnl_contact) for viewer in (self.submitter, self.contact, self.chief)))

    def test_a_2012_events_crew_are_seen_and_see_nobody(self):
        old = EventFactory.create(submitted_by=self.submitter)
        old.crew_chief.add(self.chief)
        old.crew.add(self.stranger)
        self.assertTrue(self.sees(self.chief, self.stranger) and self.sees(self.submitter, self.stranger))
        self.assertFalse(self.sees(self.stranger, self.chief) or self.sees(self.stranger, self.submitter))
        old.crew_chief.add(self.assigned)
        self.assertTrue(self.sees(self.assigned, self.submitter) and self.sees(self.submitter, self.assigned))

    def test_someone_deactivated_sees_nobody_and_is_still_seen(self):
        models.User.objects.filter(pk=self.contact.pk).update(is_active=False)
        self.assertFalse(self.sees(self.contact, self.submitter))
        self.assertTrue(self.sees(self.submitter, models.User.objects.get(pk=self.contact.pk)))

    def test_a_list_of_names_reads_the_viewers_events_once(self):
        """One query for the viewer's events, one for whether they are a member (a page has read their groups already) and
        one for each name. Someone with no events of their own asks about nobody."""
        rule, names = perms.EventUserPermLogic(), [self.submitter, self.chief, self.stranger]
        viewer = models.User.objects.get(pk=self.stranger.pk)
        challenges.missing_roles()  # which group is which is kept, not asked each time
        with self.assertNumQueries(2):
            self.assertFalse(any(rule.has_perm(viewer, 'accounts.view_user', person) for person in names))
        viewer = models.User.objects.get(pk=self.contact.pk)
        with self.assertNumQueries(2 + len(names)):
            self.assertEqual([rule.has_perm(viewer, 'accounts.view_user', person) for person in names], [True, True, False])

    def test_an_event_saved_since_counts_for_the_same_viewer(self):
        """What is kept on the viewer is read again once an event is saved, as an event's own rows are."""
        rule, viewer = perms.EventUserPermLogic(), models.User.objects.get(pk=self.stranger.pk)
        self.assertFalse(rule.has_perm(viewer, 'accounts.view_user', self.contact))
        Event2019Factory.create(submitted_by=self.assigned, contact=viewer)
        self.assertTrue(rule.has_perm(viewer, 'accounts.view_user', self.assigned))


class NameTests(test.TestCase):
    """ One way to print a person (``User.__str__``): First "Nickname" Last, without a nickname that only repeats. """

    def name(self, **values):
        return str(models.User(username='pexample', **values))

    def test_a_nickname_goes_between_the_names(self):
        self.assertEqual(self.name(first_name='Pat', last_name='Example', nickname='Sparky'), 'Pat "Sparky" Example')

    def test_a_nickname_that_repeats_the_name_is_left_out(self):
        for nickname in ('Pat', 'example', 'Pat Example', ' pat '):
            with self.subTest(nickname=nickname):
                self.assertEqual(self.name(first_name='Pat', last_name='Example', nickname=nickname), 'Pat Example')

    def test_no_name_is_the_username_and_one_name_has_no_stray_space(self):
        self.assertEqual(self.name(), '[pexample]')
        self.assertEqual(self.name(first_name='Pat'), 'Pat')
        self.assertEqual(self.name(last_name='Example', nickname='Sparky'), '"Sparky" Example')


class NamePageTests(ViewTestCase):

    def test_member_list_and_page_print_the_name_the_one_way(self):
        self.user.is_superuser = True
        self.user.save()
        member = UserFactory.create(first_name='Pat', last_name='Example', nickname='Sparky', password='x')
        member.groups.add(Group.objects.get_or_create(name='Active')[0])
        page = self.client.get(reverse('accounts:active'))
        self.assertContains(page, 'Pat &quot;Sparky&quot; Example')
        self.assertNotContains(page, 'Example, Pat')

    def test_the_associate_list_can_leave_out_those_who_graduated(self):
        """Still a student keeps a class year not passed yet and anyone with none (#873)."""
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))
        year, associate = timezone.localdate().year, Group.objects.get_or_create(name='Associate')[0]
        for last_name, class_year in (('Leftlong', year - 2), ('Stillhere', year + 2), ('Noyear', None)):
            UserFactory.create(last_name=last_name, class_year=class_year, password='x').groups.add(associate)
        self.assertContains(self.client.get(reverse('accounts:associate')), 'Leftlong')
        page = self.client.get(reverse('accounts:associate'), {'student': '1'})
        self.assertNotContains(page, 'Leftlong')
        self.assertContains(page, 'Stillhere')
        self.assertContains(page, 'Noyear')

    def test_a_page_names_only_the_events_its_reader_may_see(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_member', 'view_events')))
        member = UserFactory.create(first_name='Pat', last_name='Example', password='x', is_superuser=False)
        member.groups.add(Group.objects.get_or_create(name='Active')[0])
        for name, visibility in (('Open Show', 'members'), ('Quiet Show', 'officers')):
            event = Event2019Factory.create(event_name=name, visibility=visibility)
            event.hours.create(user=member, hours=2)
            event.positions.create(person=member, tier='chief')
        event.positions.create(person=member, tier='chief')  # of a second department: still one event
        url = reverse('accounts:detail', args=[member.pk])
        page = self.client.get(url)
        self.assertContains(page, 'Open Show', count=2)
        self.assertNotContains(page, 'Quiet Show')
        self.assertEqual((page.context['chiefed_count'], page.context['hour_total']['hours']), (2, 4))
        self.client.force_login(member)
        self.assertContains(self.client.get(url), 'Quiet Show')

    def test_an_event_whose_report_is_the_groups_names_the_group(self):
        from events import crew, groups
        from events.models import EventGroup
        from events.tests.generators import crew_row
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_member', 'view_events')))
        member = UserFactory.create(password='x', is_superuser=False)
        member.groups.add(Group.objects.get_or_create(name='Active')[0])
        group = EventGroup.objects.create(name='Orientation Week', payer=OrgFactory.create())
        crew.save_group_position(crew_row(tier='chief', person=member, group=group), new=True)
        url = reverse('accounts:detail', args=[member.pk])

        def add(n):
            for _ in range(n):
                groups.join(Event2019Factory.create(), group, self.user)
        add(1)
        Event2019Factory.create(event_name='Own Night').positions.create(person=member, tier='chief')
        page = self.client.get(url)
        self.assertContains(page, 'group crew chief', count=1)
        self.assertContains(page, group.get_absolute_url())
        self.assertQueriesHold(url, add)

    def test_events_worked_counts_events_not_hour_entries(self):
        one, two = Event2019Factory.create(), Event2019Factory.create()
        for event, hours in ((one, 2), (one, 3), (two, None)):  # two kinds of work on one; only checked in to the other
            event.hours.create(user=self.user, hours=hours, category=Category.objects.create(name='Kind %s' % hours))
        page = self.client.get(reverse('accounts:detail', args=[self.user.pk]))
        self.assertEqual(page.context['hour_total'], {'hours': 5, 'events': 1})

    def test_the_photo_button_is_for_those_who_can_open_its_page(self):
        self.user.groups.add(Group.objects.get_or_create(name='Officer')[0])
        models.Officer.objects.create(title='Secretary', user=self.user)
        url, button = reverse('accounts:detail', args=[self.user.pk]), reverse('accounts:officer-photo', args=[self.user.pk])
        self.user.user_permissions.add(Permission.objects.get(codename='change_user'))
        self.assertNotContains(self.client.get(url), button)
        self.user.user_permissions.add(Permission.objects.get(codename='change_membership'))
        self.assertContains(self.client.get(url), button)

    def test_a_profile_marks_films_and_events_called_off(self):
        self.user.groups.add(Group.objects.get_or_create(name='Active')[0])
        for name, details in (('Film Night', {'kind': EventKind.for_purpose(EventKind.Purpose.FILM)}),
                              ('Lost Show', {'state': 'cancelled'})):
            Event2019Factory.create(event_name=name, **details).positions.create(person=self.user, tier='chief')
        page = self.client.get(reverse('accounts:detail', args=[self.user.pk]))
        self.assertContains(page, '<li class="lnl-row-projection">', count=1)
        self.assertContains(page, '&nbsp;Canceled', count=1)
        self.assertNotContains(page, '<td>None</td>')  # no class year

    def test_a_clients_page_has_no_empty_stats_and_dashes_for_nothing(self):
        self.user.is_superuser = True
        self.user.save()
        client = UserFactory.create(first_name='Casey', last_name='Client', password='x')
        page = self.client.get(reverse('accounts:detail', args=[client.pk]))
        self.assertNotContains(page, '>Stats</h2>')
        self.assertNotContains(page, '<li class="text-body-secondary">None</li>')
        self.assertNotContains(page, '>Organizations</h2>')


class OnboardingTestCase(ViewTestCase):
    """The new member's welcome page and profile wizard (``accounts/onboarding.py``)."""

    def setUp(self):
        super().setUp()
        self.user.onboarded = False
        self.user.save()

    def test_new_member_welcome(self):
        # Users not associated with LNL should not be onboarded
        self.assertOk(self.client.get(reverse("home")))

        # Associate user
        group = Group.objects.create(name="Associate")
        group.user_set.add(self.user)

        # If user has not yet been onboarded, redirect to the onboarding system
        self.assertRedirects(self.client.get(reverse("home")), reverse('accounts:new-member'))

        # Repeating this should now redirect to the actual home page (this should only be displayed once upon login)
        self.assertOk(self.client.get(reverse("home")))

    def test_the_welcome_comes_back_at_the_next_login_and_leaves_last_login_as_it_was(self):
        Group.objects.create(name="Associate").user_set.add(self.user)
        self.assertRedirects(self.client.get(reverse("home")), reverse('accounts:new-member'))
        logged_in = type(self.user).objects.get(pk=self.user.pk).last_login
        self.assertOk(self.client.get(reverse("home")))
        self.assertEqual(type(self.user).objects.get(pk=self.user.pk).last_login, logged_in)
        self.client.logout()
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(reverse("home")), reverse('accounts:new-member'))

    def test_the_wizard_is_for_members(self):
        """A client is sent Home and nothing is saved: class year, WPI ID and the guidelines are a member's."""
        self.assertRedirects(self.client.get(reverse("accounts:new-member")), reverse("home"))
        self.assertRedirects(self.client.get(reverse("accounts:onboarding-wizard")), reverse("home"))
        self.assertRedirects(self.client.post(reverse("accounts:onboarding-wizard"), {
            'onboarding_wizard-current_step': '0', '0-first_name': 'New', '0-last_name': 'Name',
            '0-email': 'new@example.com', '0-class_year': '2030', '0-student_id': '123456789'}), reverse("home"))
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.class_year, self.user.student_id, self.user.onboarded),
                         ('', None, None, False))

    def test_both_pages_name_themselves_on_the_tab(self):
        Group.objects.create(name="Associate").user_set.add(self.user)
        self.assertContains(self.client.get(reverse("accounts:new-member")), '<title>Welcome | WPI Lens and Lights</title>')
        wizard = self.client.get(reverse("accounts:onboarding-wizard"))
        self.assertContains(wizard, '<title>Set up your profile | WPI Lens and Lights</title>')
        self.assertContains(wizard, 'Step 1 of %d' % wizard.context['wizard']['steps'].count)

    def test_onboarding_forms(self):
        # Someone signed out is sent to log in, not shown an error
        self.client.logout()
        self.assertEqual(self.client.get(reverse("accounts:onboarding-wizard")).status_code, 302)
        self.client.force_login(self.user)
        Group.objects.create(name="Associate").user_set.add(self.user)

        # Check that forms in wizard handle data properly
        self.assertOk(self.client.get(reverse("accounts:onboarding-wizard")))

        valid_user_info = {
            'first_name': 'Peter',
            'last_name': 'Peters',
            'nickname': 'Peterboy',
            'email': 'example@wpi.edu',
            'class_year': '2020',
            'student_id': '',
            'wpibox': ''
        }

        contact_info = {
            'address': '123 Main St',
            'line_2': 'Apt. 4B',
            'city': 'Worcester',
            'state': 'Massachusetts',
            'phone': '1234567890'
        }

        user_info = onboarding.OnboardingUserInfoForm(data=valid_user_info)
        contact_form = onboarding.OnboardingContactInfoForm(data=contact_info, has_address=False)
        self.assertTrue(user_info.is_valid())
        self.assertTrue(contact_form.is_valid())

        # The phone is written as lnl.js tidies it, so the box is text, not a number box that would empty it
        tidied = onboarding.OnboardingContactInfoForm(data=dict(contact_info, phone='(508) 555-0100'), has_address=False)
        self.assertTrue(tidied.is_valid())
        self.assertNotIn('type="number"', str(tidied['phone']))

        # Class year is optional
        no_year = onboarding.OnboardingUserInfoForm(data=dict(valid_user_info, class_year=''), instance=self.user)
        self.assertTrue(no_year.is_valid())
        self.assertIsNone(no_year.cleaned_data['class_year'])
        for wrong in ('1207', '1950', '20.5'):
            wrong_year = onboarding.OnboardingUserInfoForm(data=dict(valid_user_info, class_year=wrong), instance=self.user)
            self.assertIn('class_year', wrong_year.errors)

    def test_onboarding_keeps_the_wpi_id_on_record_and_refuses_another_accounts(self):
        UserFactory.create(student_id=111111111)
        info = {'first_name': 'Pat', 'last_name': 'Example', 'email': 'pat@example.com', 'student_id': '111111111'}
        self.assertIn('student_id', onboarding.OnboardingUserInfoForm(data=info, instance=self.user).errors)
        self.user.refresh_from_db()
        form = onboarding.OnboardingUserInfoForm(data=dict(info, student_id='222222222'), instance=self.user)
        self.assertTrue(form.is_valid())
        form.save()
        form = onboarding.OnboardingUserInfoForm(data=dict(info, student_id='333333333'), instance=self.user)
        self.assertNotIn('student_id', form.fields)
        form.save()
        self.user.refresh_from_db()
        self.assertEqual(self.user.student_id, 222222222)

    def test_onboarding_flow(self):
        Group.objects.create(name="Associate").user_set.add(self.user)
        step1 = {
            'onboarding_wizard-current_step': ['0'],
            '0-first_name': ['Sally'],
            '0-last_name': ['Supervisor'],
            '0-nickname': ['Chief'],
            '0-email': ['lnl-w@wpi.edu'],
            '0-class_year': ['2022'],
            '0-student_id': [''],
            '0-wpibox': ['']
        }

        step2 = {
            'onboarding_wizard-current_step': ['1'],
            '1-address': ['123 Main St'],
            '1-line_2': ['Apt 1'],
            '1-city': ['Worcester'],
            '1-state': ['MA'],
            '1-phone': ['5085550100']
        }

        resp = self.client.post(reverse("accounts:onboarding-wizard"), step1)
        self.assertOk(resp)
        self.assertContains(resp, "Contact information")
        self.assertContains(resp, "Step 2 of 3")
        self.assertContains(resp, "Next <i")

        # Then the repeater guidelines (R12), here agreed to. The last step's button says it is the last
        resp = self.client.post(reverse("accounts:onboarding-wizard"), step2)
        self.assertContains(resp, "LNL Repeater Guidelines")
        self.assertContains(resp, "Finish")
        self.assertNotContains(resp, "Next <i")
        step3 = {'onboarding_wizard-current_step': ['2'], '2-answer': ['agreed']}
        self.assertRedirects(self.client.post(reverse("accounts:onboarding-wizard"), step3), reverse("home"))
        self.user.refresh_from_db()
        self.assertEqual((self.user.repeater_agreement, self.user.repeater_agreed_on), ('agreed', timezone.localdate()))
        self.assertEqual(self.user.nickname, 'Chief')
        self.assertEqual(self.user.phone, '(508) 555-0100')  # typed 5085550100, stored tidied
        self.assertEqual(self.user.addr, '123 Main St, Apt 1\nWorcester, MA')
        self.assertTrue(self.user.onboarded)
        self.assertEqual(mail.outbox, [])  # it used to text a code to the phone

        # Again, with an address on file: it is kept
        self.user.address = "123 Main St"
        self.user.save()

        resp = self.client.post(reverse("accounts:onboarding-wizard"), step1)
        self.assertContains(resp, "Already complete")

        step2.update({'1-address': [''], '1-line_2': [''], '1-city': [''], '1-state': [''], '1-phone': ['5555555555']})
        # Someone who has agreed isn't asked again
        self.assertRedirects(self.client.post(reverse("accounts:onboarding-wizard"), step2), reverse("home"))
        self.user.refresh_from_db()
        self.assertEqual((self.user.phone, self.user.addr), ('(555) 555-5555', '123 Main St, Apt 1\nWorcester, MA'))

    def test_a_building_typed_alone_is_kept(self):
        Group.objects.create(name="Associate").user_set.add(self.user)
        self.user.repeater_agreement = self.user.AGREED  # so the wizard ends at the contact step
        self.user.save()
        url = reverse("accounts:onboarding-wizard")
        self.client.post(url, {'onboarding_wizard-current_step': '0', '0-first_name': 'Pat', '0-last_name': 'Example',
                               '0-email': 'pat@example.com'})
        self.assertRedirects(self.client.post(url, {'onboarding_wizard-current_step': '1', '1-line_2': 'Apt 2'}),
                             reverse("home"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.addr, 'Apt 2')


class WordsAndPiecesTests(ViewTestCase):
    """One name for a thing on every page, and the shared pieces where a page needs them."""

    def test_the_wpi_id_and_the_lnldb_password_have_one_name_each(self):
        Group.objects.create(name="Active").user_set.add(self.user)
        self.user.is_superuser = True
        self.user.save()
        page = self.client.get(reverse("accounts:update", args=[self.user.pk]))
        self.assertEqual(page.context['form'].fields['student_id'].label, "WPI ID")
        self.assertContains(page, "Set an LNLDB password")
        self.assertNotContains(page, "A user will get all permissions")
        self.assertContains(page, "are memberships")
        self.assertContains(self.client.get(reverse("accounts:password", args=[self.user.pk])), "Set an LNLDB password")
        self.user.student_id = 123456789
        self.user.save()
        profile = self.client.get(reverse("accounts:detail", args=[self.user.pk]))
        self.assertContains(profile, '<th scope="row">WPI ID</th>', html=True)
        self.assertNotContains(profile, "Student ID")

    def test_every_box_of_the_wizard_has_a_label_of_its_own(self):
        self.user.onboarded = False
        self.user.save()
        Group.objects.get_or_create(name="Associate")[0].user_set.add(self.user)  # the wizard is a member's
        info = onboarding.OnboardingUserInfoForm(instance=self.user)
        contact = onboarding.OnboardingContactInfoForm(False)
        for form in (info, contact):
            self.assertEqual([name for name, field in form.fields.items() if not field.label and field.label is not None],
                             [])
        self.assertEqual((info.fields['student_id'].label, info.fields['wpibox'].label), ("WPI ID", "WPI box number"))
        page = self.client.get(reverse("accounts:onboarding-wizard"))
        self.assertContains(page, "First name")
        self.assertNotContains(page, '<label class="form-label">Name')

    def test_a_member_list_keeps_its_names_on_screen_on_a_phone(self):
        Group.objects.create(name="Active").user_set.add(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename="view_member"))
        self.assertContains(self.client.get(reverse("accounts:active")), "lnl-pin-first")

    def test_the_radio_queue_has_one_main_button(self):
        self.user.user_permissions.add(Permission.objects.get(codename="edit_mdc"))
        radio = models.Radio.objects.create(owner=self.user, manufacturer="Motorola", radio_model="XPR 7550",
                                            status=models.Radio.ASKED)
        page = self.client.get(reverse("accounts:radio-requests"))
        self.assertContains(page, '<a href="%s" class="btn btn-primary">Approve</a>'
                            % reverse("accounts:radio-decide", args=[radio.pk, 'approve']), html=True)
        decline = reverse("accounts:radio-decide", args=[radio.pk, 'turn-down'])
        self.assertContains(page, '<a href="%s" class="btn btn-outline-danger">Decline</a>' % decline, html=True)
        self.assertNotContains(self.client.get(decline), 'btn-primary')

    def test_the_secretary_is_told_what_puts_someone_on_each_list(self):
        self.user.user_permissions.add(Permission.objects.get(codename="change_membership"))
        page = self.client.get(reverse("accounts:secretary_dashboard"))
        self.assertContains(page, "fewer than 4 hour entries and fewer than 4 meetings in the last 8 weeks")
        self.assertContains(page, "In no group, with hours or a meeting in the last 8 weeks.")


class SharedPieceTests(ViewTestCase):
    """Pieces several pages share: the profile's folded lists, the radio log, the WPI ID a form takes, and an officer
    position changing hands."""

    def test_a_profile_shows_ten_of_a_long_list_and_folds_the_rest(self):
        from meetings.models import Meeting, MeetingType
        general = MeetingType.objects.create(name="General")
        for days in range(12):
            Meeting.objects.create(datetime=timezone.now() - timezone.timedelta(days=days + 1),
                                   meeting_type=general).attendance.add(self.user)
        page = self.client.get(reverse("accounts:detail", args=[self.user.pk]))
        self.assertContains(page, "<summary>All 12 meetings</summary>", html=True)
        shown, folded = page.content.decode().split('<details class="lnl-more mt-3">')
        self.assertEqual((shown.count("General meeting</a>"), folded.count("General meeting</a>")), (10, 2))

    def test_the_radio_log_names_each_move_and_what_the_check_found(self):
        Group.objects.get_or_create(name="Active")[0].user_set.add(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename="use_radio"))
        self.user.repeater_agreement = 'agreed'
        self.user.save()
        one = models.Radio.objects.create(name="Spare 1", mdc="0101", checkout=True)
        models.Radio.objects.create(name="Spare 2", mdc="0102", checkout=True)
        radios.move(one, 'out', self.user, [])
        url = reverse("accounts:radio-checkout")
        page = self.client.get(url)
        self.assertContains(page, '<h2 class="lnl-section-title" id="log">Radio log</h2>', html=True)
        self.assertContains(page, '<th scope="col">Charger check</th>', html=True)
        self.assertContains(page, '<td data-label="Radio"><a href="?radio=%d#log">Spare 1</a></td>' % one.pk, html=True)
        self.assertContains(page, '<a href="?person=%d#log">%s</a>' % (self.user.pk, self.user), html=True)
        self.assertContains(page, 'Spare 2 missing')
        self.assertNotContains(page, 'Show all')
        page = self.client.get(url, {'radio': one.pk})
        self.assertContains(page, '<a href="%s#log" class="lnl-section-more">Show all</a>' % url, html=True)
        for name in ('radio', 'person'):  # a number longer than any id is no id
            self.assertNotContains(self.client.get(url, {name: '9' * 30}), 'Show all')
        self.assertEqual(list(forms.RadioMoveForm(one, 'in').fields), ['in_charger', 'shown'])
        self.assertEqual(list(forms.RadioMoveForm(one, 'hand-off').fields), ['to', 'shown'])

    def test_a_blank_wpi_id_is_looked_up_only_when_asked_and_no_one_else_has_it(self):
        with mock.patch('accounts.graph.get_student_id', return_value='123456789'):
            with self.settings(SYNC_STUDENT_ID=False):
                self.assertIsNone(graph.wpi_id_for_form(self.user, ''))
            with self.settings(SYNC_STUDENT_ID=True):
                self.assertEqual(graph.wpi_id_for_form(self.user, ''), 123456789)
                self.assertIsNone(graph.wpi_id_for_form(self.user, '', lookup=False))
                self.assertEqual(graph.wpi_id_for_form(self.user, '987654321'), 987654321)
                UserFactory.create(student_id=123456789)
                self.assertIsNone(graph.wpi_id_for_form(self.user, ''))

    def test_a_refused_graph_token_goes_to_the_error_log(self):
        refused = {'error': 'invalid_client', 'error_description': 'An example refusal', 'correlation_id': 'abc-123'}
        app = mock.Mock(**{'acquire_token_silent.return_value': None, 'acquire_token_for_client.return_value': refused})
        with mock.patch('accounts.graph._app', return_value=app), self.assertLogs('accounts.graph', 'ERROR') as logs:
            self.assertIsNone(graph.acquire_graph_access_token())
        self.assertIn('invalid_client: An example refusal (correlation id abc-123)', logs.output[0])

    def test_a_position_is_given_and_vacated_in_one_step(self):
        position = models.Officer.objects.create(title="Example Officer")
        position.give_to(self.user)
        position.refresh_from_db()
        self.assertEqual((position.user, position.img), (self.user, None))
        position.vacate()
        position.refresh_from_db()
        self.assertEqual((position.user, position.img), (None, None))


class LongerListTests(ViewTestCase):
    """A list of people or radios asks the database no more as it grows."""

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_member', 'view_user', 'edit_mdc', 'use_radio', 'change_membership')))
        self.active = Group.objects.get_or_create(name="Active")[0]
        self.user.groups.add(self.active)

    def members(self, n, **fields):
        made = [UserFactory.create(**fields) for _ in range(n)]
        self.active.user_set.add(*made)
        return made

    def test_the_member_lists(self):
        for name in ('active', 'allmembers'):
            with self.subTest(name=name):
                self.assertQueriesHold(reverse('accounts:' + name), self.members)
        self.assertQueriesHold(reverse('accounts:limbo'), lambda n: [UserFactory.create() for _ in range(n)])
        officers = Group.objects.get_or_create(name="Officer")[0]

        def officer(n):
            for person in self.members(n):
                officers.user_set.add(person)
                models.Officer.objects.create(title="Example Officer %d" % person.pk, user=person)
        self.assertQueriesHold(reverse('accounts:officers'), officer)

    def test_the_radio_ids_page_and_its_files(self):
        def more(n):
            number = models.User.objects.count()
            for index, person in enumerate(self.members(n, mdc=None)):
                person.mdc = '%04d' % (number + index)
                person.save()
                models.Radio.objects.create(name="Spare %d" % person.pk, mdc='9%03d' % (number + index))
            self.members(n, repeater_agreement=models.User.AGREED)  # agreed, and waiting for an MDC
            self.members(n)  # haven't answered
        for name in ('mdc', 'mdc_raw', 'mdc_xpr_raw', 'mdc_radios'):
            with self.subTest(name=name):
                self.assertQueriesHold(reverse('accounts:' + name), more)

    def test_checkout_and_the_radio_log(self):
        def more(n):
            for person in self.members(n, repeater_agreement=models.User.AGREED):
                radio = models.Radio.objects.create(name="Radio %d" % person.pk, mdc='8%03d' % person.pk, checkout=True)
                radios.move(radio, models.RadioMove.OUT, person, models.Radio.objects.lnl().filter(holder=None))
        self.assertQueriesHold(reverse('accounts:radio-checkout'), more)

    def test_members_radios_waiting_and_my_own(self):
        def more(n):
            for person in self.members(n):
                models.Radio.objects.create(owner=person, manufacturer="Motorola", radio_model="XPR 7550",
                                            status=models.Radio.ASKED)
                models.Radio.objects.create(owner=self.user, manufacturer="Motorola", radio_model="XPR 7550",
                                            status=models.Radio.ACTIVE, transfer_to=person)
        for name in ('radio-requests', 'radio-mine'):
            with self.subTest(name=name):
                self.assertQueriesHold(reverse('accounts:' + name), more)

    def test_the_secretarys_lists(self):
        away = Group.objects.get_or_create(name="Away")[0]

        def more(n):
            self.members(n)  # nothing worked lately, so each is one to deactivate
            for person in self.members(n):
                away.user_set.add(person)
        self.assertQueriesHold(reverse('accounts:secretary_dashboard'), more)
