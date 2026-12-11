"""The yearly check of a client's details."""
import datetime
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from data.jobs import SomeFailed
from data.tests.util import ViewTestCase
from events import clients, jobs
from events.models import Organization, OrgBillingVerificationEvent
from events.states import State

from .generators import Event2019Factory, OrgFactory, UserFactory


class ClientCheckTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.org = OrgFactory.create(name='Masque', user_in_charge=self.user, exec_email='masque@example.com',
                                     phone='5085551234', workday_fund=810, worktag='123-AG')
        self.org.associated_users.add(self.user)
        self.url = reverse('orgs:check', args=[self.org.pk])

    def checked(self, date, org=None):
        return OrgBillingVerificationEvent.objects.create(org=org or self.org, date=date, verified_by=self.user)

    def test_the_year_starts_in_august(self):
        for today, start in ((datetime.date(2026, 7, 31), 2025), (datetime.date(2026, 8, 1), 2026),
                             (datetime.date(2027, 1, 5), 2026)):
            self.assertEqual(clients.year_start(today), datetime.date(start, 8, 1))

    def test_due(self):
        self.assertTrue(clients.is_due(self.org))
        self.checked(clients.year_start() - datetime.timedelta(days=1))
        self.assertTrue(clients.is_due(self.org))
        self.checked(clients.year_start())
        self.assertFalse(clients.is_due(self.org))
        self.assertFalse(clients.is_due(OrgFactory.create(personal=True)))

    def details(self, **values):
        return dict({'exec_email': 'new@example.com', 'phone': '5085551234', 'address': '',
                     'associated_users': '|%d|' % self.user.pk, 'workday_fund': 810, 'worktag': '456-AG'}, **values)

    def test_checking(self):
        self.assertContains(self.client.get(self.org.get_absolute_url()), self.url)
        self.assertContains(self.client.get(self.url), 'This is right')
        self.assertRedirects(self.client.post(self.url, self.details()), self.org.get_absolute_url())
        self.org.refresh_from_db()
        self.assertEqual((self.org.exec_email, self.org.worktag), ('new@example.com', '456-AG'))
        self.assertEqual(clients.last_check(self.org).verified_by, self.user)
        self.assertNotContains(self.client.get(self.org.get_absolute_url()), self.url)

    def test_the_kind_of_client_is_the_treasurers_to_change(self):
        self.assertContains(self.client.post(self.url, self.details(workday_fund=110)), 'Email the Treasurer')
        self.assertFalse(self.org.verifications.exists())

    def test_only_whoever_is_in_charge(self):
        member = UserFactory.create(is_superuser=False)
        self.org.associated_users.add(member)
        self.client.force_login(member)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_asked_once_while_something_is_coming_up(self):
        coming = timezone.now() + datetime.timedelta(days=20)
        for org, values in ((self.org, {}), (OrgFactory.create(name='Over'), {'datetime_start': timezone.now()}),
                            (OrgFactory.create(name='Off'), {'state': State.CANCELLED}),
                            (OrgFactory.create(name='A person', personal=True), {})):
            event = Event2019Factory.create(**dict({'datetime_start': coming, 'datetime_end': coming}, **values))
            event.org.add(org)
        done = OrgFactory.create(name='Done')
        Event2019Factory.create(datetime_start=coming, datetime_end=coming, billing_org=done)
        self.checked(timezone.localdate(), done)
        mail.outbox = []
        self.assertEqual(jobs.client_checks(), '1 client asked.')
        self.assertIn('masque@example.com', mail.outbox[0].to)
        self.assertIn(self.url, mail.outbox[0].body)
        self.assertEqual(jobs.client_checks(), '')
        Organization.objects.update(asked_to_check_on=timezone.localdate() - datetime.timedelta(days=31))
        self.assertEqual(jobs.client_checks(), '1 client asked.')

    def test_one_that_fails_is_tried_again(self):
        event = Event2019Factory.create(datetime_start=timezone.now() + datetime.timedelta(days=2))
        event.org.add(self.org)
        with mock.patch('events.jobs.DefaultLNLEmailGenerator.send', side_effect=OSError('mail server unreachable')):
            with self.assertRaises(SomeFailed):
                jobs.client_checks()
        self.org.refresh_from_db()
        self.assertIsNone(self.org.asked_to_check_on)

    def test_the_event_page_says_when(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'view_event_billing')))
        event = Event2019Factory.create(billing_org=self.org)
        page = reverse('events:detail', args=[event.pk])
        self.assertContains(self.client.get(page), 'Its details checked')
        self.assertContains(self.client.get(page), 'Never')
