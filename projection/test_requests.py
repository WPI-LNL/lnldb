"""A trainee's own PIT requests: seeing them, who is emailed when one is canceled, and one changed while the other side has
it open."""
import datetime

from django.contrib.auth.models import Permission
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from data.models import ClubDetails
from data.tests.util import ViewTestCase
from events.tests.generators import UserFactory
from events.tests.test_stale_pages import filled

from .models import PITLevel, PitRequest, Projectionist


class OwnRequestsTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        self.level = PITLevel.objects.create(name_short='PX', name_long='PIT Example', ordering=1)
        self.mine = self.ask(self.user)
        self.page = reverse('projection:pit-request')

    def ask(self, person, **values):
        return PitRequest.objects.create(level=self.level, projectionist=Projectionist.objects.get_or_create(user=person)[0],
                                         **values)

    def cancel(self, request):
        with self.captureOnCommitCallbacks(execute=True):
            page = self.client.post(reverse('projection:cancel-request', args=[request.pk]), follow=True)
        self.assertFalse(PitRequest.objects.filter(pk=request.pk).exists())
        self.assertContains(page, 'Canceled.')
        message, = mail.outbox
        return message

    def test_the_page_lists_their_own_with_edit_and_cancel(self):
        theirs = self.ask(UserFactory.create(email='sam@example.com'))
        page = self.client.get(self.page)
        self.assertContains(page, 'Waiting for approval')
        for name in ('edit-request', 'cancel-request'):
            self.assertContains(page, reverse('projection:' + name, args=[self.mine.pk]))
            self.assertNotContains(page, reverse('projection:' + name, args=[theirs.pk]))
        PitRequest.objects.filter(pk=self.mine.pk).update(approved=True)
        self.assertContains(self.client.get(self.page), 'Approved')
        PitRequest.objects.all().delete()
        self.assertNotContains(self.client.get(self.page), 'Your open requests')

    def test_the_head_projectionist_is_told_when_the_trainee_cancels(self):
        PitRequest.objects.filter(pk=self.mine.pk).update(scheduled_for=timezone.now())
        message = self.cancel(self.mine)
        hp = ClubDetails().hp_email
        self.assertEqual(message.to, [hp] if isinstance(hp, str) else list(hp))
        self.assertIn('canceled their PIT request: PIT Example on ', message.body)

    def test_the_trainee_is_told_when_the_head_projectionist_cancels(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_pits'))
        message = self.cancel(self.ask(UserFactory.create(email='sam@example.com')))
        self.assertEqual(message.to, ['sam@example.com'])
        self.assertIn('canceled your PIT request: PIT Example.', message.body)

    def test_saving_a_request_as_it_was_emails_nobody(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_pits'))
        day = timezone.now().replace(second=0, microsecond=0) + datetime.timedelta(days=5)
        asked = self.ask(UserFactory.create(email='sam@example.com'), scheduled_for=day, approved=True)
        for name in ('edit-request', 'manage-request'):
            url = reverse('projection:' + name, args=[asked.pk])
            page = filled(self.client.get(url))
            with self.captureOnCommitCallbacks(execute=True):
                self.assertRedirects(self.client.post(url, page), reverse('projection:pit-schedule'))
            self.assertEqual(mail.outbox, [])

    def test_an_old_page_does_not_approve_what_the_trainee_changed_since(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_pits'))
        day = timezone.now().replace(second=0, microsecond=0) + datetime.timedelta(days=5)
        later = day + datetime.timedelta(days=1)
        asked = self.ask(UserFactory.create(email='sam@example.com'), scheduled_for=day)
        url = reverse('projection:manage-request', args=[asked.pk])
        page = {**filled(self.client.get(url)), 'main-approved': 'on'}
        PitRequest.objects.filter(pk=asked.pk).update(scheduled_for=later)
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.client.post(url, page)
        self.assertContains(answer, 'Not saved yet. This changed while you had the page open.', status_code=409)
        asked.refresh_from_db()
        self.assertEqual((asked.approved, asked.scheduled_for, mail.outbox), (False, later, []))
        again = filled(answer)
        self.assertEqual(again['main-approved'], ['on'])  # what was typed is kept, and saving again goes through
        self.assertEqual(self.client.post(url, again).status_code, 302)
        asked.refresh_from_db()
        self.assertTrue(asked.approved)

    def test_a_trainee_changing_the_level_keeps_the_time_set_meanwhile(self):
        other = PITLevel.objects.create(name_short='PY', name_long='PIT Other', ordering=2)
        url = reverse('projection:edit-request', args=[self.mine.pk])
        page = filled(self.client.get(url))
        when = timezone.now().replace(second=0, microsecond=0) + datetime.timedelta(days=5)
        PitRequest.objects.filter(pk=self.mine.pk).update(scheduled_for=when, approved=True)
        self.assertEqual(self.client.post(url, {**page, 'main-level': other.pk}).status_code, 302)
        self.mine.refresh_from_db()
        self.assertEqual((self.mine.level, self.mine.scheduled_for, self.mine.approved), (other, when, False))
