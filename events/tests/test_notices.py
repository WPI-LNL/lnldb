"""Who hears about each status change (``events/notices.py``)."""
from unittest import mock

from django.core import mail
from django.test import TestCase
from django.utils import timezone

from data.models import ClubDetails
from accounts.models import UserPreferences
from events import workflow
from events.models import BaseEvent, CrewSignup, EventKind
from events.states import State as S

from .generators import crew_row, Event2019Factory, UserFactory


class NoticeTests(TestCase):
    def setUp(self):
        self.officer = UserFactory.create(email='vp@example.com')
        self.chief, self.helper = (UserFactory.create(email=address, is_superuser=False)
                                   for address in ('cc@example.com', 'helper@example.com'))

    def event(self, state=S.REQUESTED, **values):
        now = timezone.now()
        event = Event2019Factory.create(**dict(dict(
            event_name='Gala', state=state, datetime_start=now, datetime_end=now,
            contact=UserFactory.create(email='client@example.com')), **values))
        crew_row(event=event, tier='chief', person=self.chief)
        CrewSignup.objects.create(event=event, person=self.helper)
        mail.outbox = []
        return event

    def prefer(self, person, **values):
        prefs, _ = UserPreferences.objects.get_or_create(user=person)
        for name, value in values.items():
            setattr(prefs, name, value)
        prefs.save()

    def told(self, event, *states, **details):
        """Who hears as the event goes through these statuses, as (address, subject)."""
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            for state in states:
                workflow.move(event, state, details.pop('by', self.officer), **details)
        return [(address, message.subject) for message in mail.outbox for address in (message.to or message.bcc)]

    def test_exec_hears_of_a_confirmation_once(self):
        self.assertEqual(self.told(self.event(), S.ACCEPTED, S.CONFIRMED, S.HAPPENED, S.CONFIRMED),
                         [(ClubDetails().vp_list_email, 'Event confirmed: Gala')])

    def test_the_crew_hear_it_is_off_and_back_on(self):
        crew = ['cc@example.com', 'helper@example.com']
        event = self.event(S.CONFIRMED)
        self.assertEqual(self.told(event, S.CANCELLED),
                         [(address, 'Event canceled: Gala') for address in (*crew, ClubDetails().vp_list_email)])
        self.assertEqual(self.told(event, S.CONFIRMED), [(address, 'Event back on: Gala') for address in crew])

    def test_the_client_is_never_emailed(self):
        # A decline tells the crew already on it (#721), and still not the client
        declined = self.told(self.event(), S.DECLINED, note='Fully booked')
        self.assertEqual({subject for _, subject in declined}, {'Event declined: Gala'})
        self.assertNotIn('client@example.com', [address for address, _ in declined])
        self.assertNotIn('client@example.com', [address for address, _ in self.told(self.event(S.CONFIRMED), S.CANCELLED)])

    def test_slack_for_those_who_prefer_it(self):
        self.prefer(self.chief, cc_add_subscriptions=['slack'])
        with mock.patch('slack.api.lookup_user', return_value='U1'), \
                mock.patch('slack.api.slack_post', return_value={'ok': True}) as post:
            told = self.told(self.event(S.CONFIRMED), S.CANCELLED)
        self.assertEqual([address for address, _ in told], ['helper@example.com', ClubDetails().vp_list_email])
        self.assertIn('has been canceled', post.call_args.kwargs['text'])

    def test_following_the_status(self):
        self.prefer(self.chief, event_edited_field_subscriptions=['location', 'event_status'])
        event = self.event(S.HAPPENED)
        self.assertEqual(self.told(event, S.REVIEWED, S.CLOSED),
                         [('cc@example.com', 'Gala is reviewed'), ('cc@example.com', 'Gala is closed')])
        self.assertEqual(len(self.told(self.event(S.CONFIRMED), S.CANCELLED)), 3)  # not twice
        self.prefer(self.chief, ignore_user_action=True)
        self.assertEqual(self.told(self.event(S.HAPPENED), S.REVIEWED, by=self.chief), [])

    def test_a_test_and_a_quiet_change_tell_nobody(self):
        test = self.event(S.CONFIRMED, kind=EventKind.for_purpose(EventKind.Purpose.TEST))
        self.assertEqual(self.told(test, S.CANCELLED), [])
        self.assertEqual(self.told(self.event(), S.CONFIRMED, quiet=True), [])

    def test_a_message_that_fails_undoes_nothing(self):
        event = self.event(S.CONFIRMED)
        with mock.patch('emails.generators.DefaultLNLEmailGenerator.send', side_effect=OSError('mail server unreachable')):
            self.told(event, S.CANCELLED)
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, S.CANCELLED)

    def test_slack_that_cant_find_them_sends_the_email(self):
        self.prefer(self.chief, cc_add_subscriptions=['slack'])
        with mock.patch('slack.api.lookup_user', return_value=None):
            told = self.told(self.event(S.CONFIRMED), S.CANCELLED)
        self.assertIn(('cc@example.com', 'Event canceled: Gala'), told)

    def test_the_crew_email_too(self):
        self.prefer(self.helper, cc_add_subscriptions=['slack'])
        event = self.event(S.CONFIRMED)
        with mock.patch('slack.api.lookup_user', return_value=None), \
                self.captureOnCommitCallbacks(execute=True):
            crew_row(event=event, person=self.helper, roles=['A1'])
        self.assertEqual([message.to for message in mail.outbox], [['helper@example.com']])

    def test_the_crew_email_not_when_slack_reached_them(self):
        self.prefer(self.helper, cc_add_subscriptions=['slack'])
        event = self.event(S.CONFIRMED)
        with mock.patch('slack.api.lookup_user', return_value='U1'), \
                mock.patch('slack.api.slack_post', return_value={'ok': True}) as post, \
                self.captureOnCommitCallbacks(execute=True):
            crew_row(event=event, person=self.helper, roles=['A1'])
        post.assert_called()
        self.assertEqual(mail.outbox, [])

    def test_a_missed_check_out_is_asked_by_email_when_both_are_off(self):
        from events.crew import leave_unanswered
        from events.models import CrewAttendanceRecord
        from events.tell import tell
        self.prefer(self.helper, cc_add_subscriptions=[])
        record = CrewAttendanceRecord.objects.create(user=self.helper, event=self.event(S.CONFIRMED),
                                                     checkin=timezone.now())
        with self.captureOnCommitCallbacks(execute=True):
            leave_unanswered(record, tell)
        self.assertEqual([(m.to, m.subject) for m in mail.outbox], [(['helper@example.com'], "You didn't check out of Gala")])

    def test_only_chiefs_follow_the_status(self):
        event = self.event(S.HAPPENED)
        crew_row(event=event, person=self.helper, roles=['A1'])
        self.prefer(self.helper, event_edited_field_subscriptions=['location', 'event_status'])
        self.assertEqual(self.told(event, S.REVIEWED), [])
