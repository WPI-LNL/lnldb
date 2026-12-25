"""A training form sent back with nothing in it is checked, not shown fresh: each page that asks for something says what
is missing, and saves nothing."""
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.tests.generators import UserFactory

from . import models


class EmptyPostTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        kind = models.TrainingType.objects.create(name="Truss Training", description="It's in the name")
        self.training = models.Training.objects.create(
            training_type=kind, date=timezone.localdate(), trainer=self.user, recorded_by=self.user)
        self.trainee = models.Trainee.objects.create(training=self.training, person=UserFactory.create())
        self.revoked = models.Trainee.objects.create(training=self.training, person=UserFactory.create(), revoked=True)

    def test_each_form_sent_empty_comes_back_with_what_is_missing(self):
        pages = {
            reverse('members:training:entry'): 3,  # the type, the date and the people trained
            reverse('members:training:session-edit', args=[self.training.pk]): 1,  # the date: the type is only shown
            reverse('members:training:session-add', args=[self.training.pk]): 1,
            reverse('members:training:revoke', args=[self.trainee.pk]): 1,
            reverse('members:training:restore', args=[self.revoked.pk]): 1,
        }
        for page, missing in pages.items():
            shown = self.client.get(page)
            self.assertOk(shown)
            self.assertFalse(shown.context['form'].is_bound, page)
            self.assertNotContains(shown, 'This field is required')
            sent = self.client.post(page)
            self.assertOk(sent)
            self.assertTrue(sent.context['form'].is_bound, page)
            self.assertContains(sent, 'This field is required', count=missing, msg_prefix=page)
        self.assertEqual(models.Training.objects.count(), 1)
        self.assertEqual(list(models.Trainee.objects.values_list('revoked', flat=True).order_by('pk')), [False, True])

    def test_a_record_with_nothing_asked_of_it_saves_empty(self):
        """Expiry and notes are both optional, so an empty form clears them."""
        self.trainee.notes = 'Shadowed twice.'
        self.trainee.save()
        page = reverse('members:training:trainee-edit', args=[self.trainee.pk])
        self.assertFalse(self.client.get(page).context['form'].is_bound)
        self.assertRedirects(self.client.post(page), reverse('members:training:session', args=[self.training.pk]))
        self.trainee.refresh_from_db()
        self.assertEqual((self.trainee.notes, self.trainee.expiration_date), ('', None))
