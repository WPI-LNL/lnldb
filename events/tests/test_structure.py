"""Tests that hold still what the second deep review's structure sweep moved: the client's files page, the Add bill
button, the survey's last page and the helper that says whether a relation was loaded."""
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import BaseEvent, EventAttachment, loaded
from events.views.steps import buttons

from .generators import Event2019Factory, OrgFactory, UserFactory, mark


class ClientFilesPageTests(ViewTestCase):
    def test_the_old_address_still_opens_it(self):
        self.assertRedirects(self.client.get('/my/workorders/?page=2'), reverse('my:requests') + '?page=2', status_code=301)

    def test_a_client_file_is_marked_and_nobody_is_emailed(self):
        """A file added from My requests counts as the client's, goes back to My requests and emails nobody, whoever
        adds it. The event page's own files page emails the VP."""
        event = Event2019Factory.create(event_name="Spring concert", submitted_by=self.user)
        self.user.user_permissions.add(Permission.objects.get(codename='event_attachments'),
                                       Permission.objects.get(codename='view_events'))

        def post(address):
            with self.captureOnCommitCallbacks(execute=True):
                return self.client.post(reverse(address, args=[event.pk]), {
                    'attachments-TOTAL_FORMS': 1, 'attachments-INITIAL_FORMS': 0, 'attachments-MIN_NUM_FORMS': 0,
                    'attachments-MAX_NUM_FORMS': 1000, 'attachments-0-for_service': '', 'attachments-0-note': '',
                    'attachments-0-attachment': SimpleUploadedFile('plot.txt', b'a stage plot')})

        self.assertRedirects(post('my:event-attach'), reverse('my:requests'))
        self.assertTrue(EventAttachment.objects.get(event=event).externally_uploaded)
        self.assertEqual(mail.outbox, [])

        self.assertRedirects(post('events:files'), reverse('events:detail', args=[event.pk]) + '#files')
        self.assertEqual(EventAttachment.objects.filter(event=event, externally_uploaded=False).count(), 1)
        self.assertEqual([message.subject for message in mail.outbox], [])  # the VP's list gets it in the daily summary


class CreateBillButtonTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = Event2019Factory.create(event_name="Fall show")
        mark(self.event, approved=True, reviewed=True)
        self.event.save()
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_start=timezone.now() - timezone.timedelta(days=2))
        self.event = BaseEvent.objects.get(pk=self.event.pk)

    def treasurer(self):
        person = UserFactory.create(is_superuser=False)
        person.user_permissions.add(Permission.objects.get(codename='bill_event'))
        return person

    def labels(self, user):
        return [step['label'] for step in buttons(user, self.event)['main']]

    def test_only_for_the_site_wide_permission(self):
        """Add bill is the last main step of a reviewed event, for someone who may bill any event. The payer's own
        people, who hold the permission on their event alone, aren't offered it."""
        self.event.billing_org = OrgFactory.create(user_in_charge=self.user)
        self.event.save()
        self.event = BaseEvent.objects.get(pk=self.event.pk)
        self.assertTrue(self.user.has_perm('events.bill_event', self.event))
        self.assertNotIn('Add bill', self.labels(self.user))
        self.assertEqual(self.labels(self.treasurer())[-1], 'Add bill')

    def test_not_before_review(self):
        mark(self.event, approved=True, reviewed=False)
        self.event.save()
        self.assertNotIn('Add bill', self.labels(self.treasurer()))


class SurveyLastPageTests(ViewTestCase):
    def test_thanks_and_a_way_out(self):
        page = self.client.get(reverse('my:survey-success'))
        self.assertContains(page, "Thank you!")
        self.assertContains(page, 'href="mailto:lnl@wpi.edu"')


class LoadedTests(ViewTestCase):
    def test_none_until_the_page_loads_the_rows(self):
        event = Event2019Factory.create(event_name="Winter show")
        self.assertIsNone(loaded(event.hours))
        event = BaseEvent.objects.prefetch_related('hours').get(pk=event.pk)
        with self.assertNumQueries(0):
            self.assertEqual(loaded(event.hours), [])
