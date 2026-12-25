"""Words and counts the access app's shared pieces must keep: what a job reports when it sends several reminders, what
a key ring in the wrong place is called, and that reminding a new crew chief reads the temp ID settings and the event's
days once. Every name and ring here is invented."""
import datetime
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.contrib.messages import get_messages
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.tests.generators import Event2019Factory, LeadFactory, UserFactory

from . import jobs, lockbox, reminders, tempids
from .forms import TempIDForm
from .models import AccessLevel, BoxEvent, KeyRing, TempCard, TempIDRequest, TempIDSettings


class JobReportTests(ViewTestCase):
    def run_job(self, job, day):
        with mock.patch('access.jobs.timezone.localdate', return_value=day), \
                self.captureOnCommitCallbacks(execute=True):
            return job()

    def test_several_reminders_are_counted_in_the_plural(self):
        owner = UserFactory.create(is_superuser=False, email='owner@example.com')
        for label in ('Ring A', 'Ring B'):
            KeyRing.objects.create(label=label, owner=owner, holder=self.user, since=datetime.date(2030, 4, 1),
                                   remind_days=3)
        self.assertEqual(self.run_job(jobs.remind_key_rings, datetime.date(2030, 4, 4)), '2 reminders sent.')
        self.assertEqual(self.run_job(jobs.remind_key_rings, datetime.date(2030, 4, 4)), '')

        TempIDSettings.objects.update_or_create(pk=1, defaults={'card_reminder_days': 3})
        for label in ('Card 1', 'Card 2', 'Card 3'):
            card = TempCard.objects.create(label=label, state=TempCard.OUT, holder=self.user)
            TempIDRequest.objects.create(person=self.user, asked_by=self.user, starts=datetime.date(2030, 4, 3),
                                         ends=datetime.date(2030, 4, 14), status=TempIDRequest.DONE, physical=True,
                                         card=card)
        self.assertEqual(self.run_job(jobs.remind_temp_cards, datetime.date(2030, 4, 17)), '3 reminders sent.')
        self.assertEqual(self.run_job(jobs.remind_temp_cards, datetime.date(2030, 4, 18)), '')


class WrongPlaceTests(ViewTestCase):
    """A ring that isn't where the move needs it: the page and ``lockbox.move`` say where it is, in the same words."""

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='use_keyring'))
        self.ring = KeyRing.objects.create(label='Ring A')

    def said(self, kind, **data):
        response = self.client.post(reverse('access:key-move', args=[self.ring.pk, kind]), data)
        return [str(message) for message in get_messages(response.wsgi_request)][-1]

    def test_the_page_and_the_rule_name_the_place_alike(self):
        self.assertEqual(self.said('in'), 'Key ring Ring A is in the box.')
        self.assertEqual(self.said('hand-off', to=self.user.pk), 'Key ring Ring A is in the box.')
        with self.assertRaisesMessage(ValueError, 'Key ring Ring A is in the box.'):
            lockbox.move(self.ring, BoxEvent.IN, self.user, [])
        KeyRing.objects.filter(pk=self.ring.pk).update(holder=self.user, since=timezone.localdate())
        self.ring.refresh_from_db()
        self.assertEqual(self.said('out'), 'Key ring Ring A is out.')
        with self.assertRaisesMessage(ValueError, 'Key ring Ring A is out.'):
            lockbox.move(self.ring, BoxEvent.OUT, self.user, [])
        self.assertFalse(BoxEvent.objects.exists())


class ReadOnceTests(ViewTestCase):
    """The temp ID settings are one row and an event's days one answer: neither is read again for the same question."""

    def setUp(self):
        super().setUp()
        settings = TempIDSettings.load()
        settings.level = AccessLevel.objects.create(name='Student Org - Example - Loaner', short_name='Event Card')
        settings.days_before, settings.days_after = 2, 1
        settings.save()
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)
        day = timezone.localdate() + datetime.timedelta(days=10)
        start = timezone.make_aware(datetime.datetime(day.year, day.month, day.day, 12))
        self.show = Event2019Factory.create(event_name='Spring Show', datetime_start=start,
                                            datetime_end=start + datetime.timedelta(hours=3))
        self.day = timezone.localtime(start).date()
        with self.captureOnCommitCallbacks(execute=True):
            self.position = LeadFactory.create(event=self.show, crew_chief=self.user)

    def counted(self, do):
        """How often ``do`` loads the settings and works out a span of days."""
        real = tempids.span
        with mock.patch.object(TempIDSettings, 'load', side_effect=TempIDSettings.load) as load, \
                mock.patch.object(tempids, 'span', side_effect=real) as span, \
                mock.patch.object(reminders, 'span', side_effect=real) as reminder_span:
            do()
        return load.call_count, span.call_count + reminder_span.call_count

    def test_reminding_a_new_chief_reads_the_settings_and_the_days_once(self):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.counted(lambda: self.assertTrue(reminders.remind(self.position))), (1, 1))
        told = [m for m in mail.outbox if m.subject == 'Ask for a temp ID for Spring Show']
        self.assertEqual(len(told), 1)
        self.assertIn(reminders.ask_url(self.show), told[0].body)

    def test_a_form_left_without_dates_works_them_out_from_the_settings_it_has(self):
        form = TempIDForm({'events': [self.show.pk]}, person=self.user)
        self.assertEqual(self.counted(form.is_valid)[0], 0)
        self.assertEqual((form.cleaned_data['starts'], form.cleaned_data['ends']),
                         (self.day - datetime.timedelta(days=2), self.day + datetime.timedelta(days=1)))
        self.assertEqual(tempids.suggest([self.show]), (form.cleaned_data['starts'], form.cleaned_data['ends']))
        self.assertIsNone(tempids.suggest([]))
