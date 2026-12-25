"""The scheduled jobs of meetings (``jobs.py``): what happens to a due notice or crew list that another run has, that
can't be sent, or whose meeting has started, and to a nudge that can't be sent; and which events a notice offers
(``notices.offered``). Written to pin the jobs before ``send_meeting_notices`` was reshaped: every test here passed on
the code as it was, but the one about crew lists, which then waited a run when a notice failed."""
import datetime
from smtplib import SMTPException
from unittest import mock

from django.conf import settings
from django.core import mail
from django.test import TestCase
from django.utils import timezone

from data.jobs import SomeFailed
from events.states import State
from events.tests.generators import Event2019Factory
from meetings import jobs, notices
from meetings.models import AnnounceSend, CCNoticeSend, Meeting, MeetingAnnounce, MeetingType, TargetEmailList


class DueNoticeTests(TestCase):
    def setUp(self):
        self.kind = MeetingType.objects.create(name='GBM', notice_required=True)
        self.meeting = Meeting.objects.create(meeting_type=self.kind, datetime=timezone.now() + datetime.timedelta(days=3))
        self.to = TargetEmailList.objects.create(name='News', email='news@example.com')
        self.due = timezone.now() - datetime.timedelta(minutes=1)
        self.notice = MeetingAnnounce.objects.create(meeting=self.meeting, subject='Invented', message='Come along.',
                                                     email_to=self.to, send_at=self.due)
        self.crew_list = CCNoticeSend.objects.create(meeting=self.meeting, email_to=self.to, send_at=self.due)

    def waiting(self):
        return (MeetingAnnounce.objects.get().send_at, CCNoticeSend.objects.get().send_at)

    def test_both_kinds_go_once_and_are_counted_together(self):
        self.assertEqual(jobs.send_meeting_notices(), '2 notices sent.')
        self.assertEqual(self.waiting(), (None, None))
        self.assertEqual(len(mail.outbox), 2)
        self.assertTrue(AnnounceSend.objects.get().sent_success)
        self.assertTrue(CCNoticeSend.objects.get().sent_success)
        self.assertEqual(jobs.send_meeting_notices(), '')
        self.assertEqual(len(mail.outbox), 2)

    def test_one_not_yet_due_waits(self):
        later = timezone.now() + datetime.timedelta(hours=1)
        MeetingAnnounce.objects.update(send_at=later)
        self.assertEqual(jobs.send_meeting_notices(), '1 notice sent.')
        self.assertEqual(self.waiting(), (later, None))

    def test_one_another_run_has_is_left_to_it(self):
        with mock.patch.object(jobs, '_claim', return_value=False):
            self.assertEqual(jobs.send_meeting_notices(), '')
        self.assertEqual((mail.outbox, self.waiting()), ([], (self.due, self.due)))
        # The claim is the time it was read with: one changed since is someone else's
        self.assertFalse(jobs._claim(MeetingAnnounce, MeetingAnnounce(pk=self.notice.pk, send_at=timezone.now())))
        self.assertTrue(jobs._claim(MeetingAnnounce, self.notice))
        self.assertIsNone(MeetingAnnounce.objects.get().send_at)

    def test_one_that_can_not_be_sent_goes_back_on_the_list_and_the_job_fails(self):
        with mock.patch.object(notices, 'send_notice', side_effect=SMTPException), \
                mock.patch.object(notices, 'send_crew_list', side_effect=SMTPException):
            with self.assertLogs('data.jobs', 'ERROR'), self.assertRaises(SomeFailed):
                jobs.send_meeting_notices()
        self.assertEqual(self.waiting()[0], self.due)
        self.assertFalse(AnnounceSend.objects.exists())
        self.assertEqual(jobs.send_meeting_notices(), '2 notices sent.')  # the next run

    def test_a_crew_list_that_can_not_be_sent_goes_back_on_the_list_too(self):
        with mock.patch.object(notices, 'send_crew_list', side_effect=SMTPException):
            with self.assertLogs('data.jobs', 'ERROR'), self.assertRaises(SomeFailed):
                jobs.send_meeting_notices()
        self.assertEqual(self.waiting(), (None, self.due))
        self.assertEqual(len(mail.outbox), 1)

    def test_when_a_notice_can_not_be_sent_the_crew_lists_still_go(self):
        with mock.patch.object(notices, 'send_notice', side_effect=SMTPException):
            with self.assertLogs('data.jobs', 'ERROR'), self.assertRaises(SomeFailed) as failed:
                jobs.send_meeting_notices()
        self.assertIn('1 worked and 1 failed. The first to fail was MeetingAnnounce', str(failed.exception))
        self.assertEqual(self.waiting(), (self.due, None))
        self.assertEqual([m.subject for m in mail.outbox], [self.crew_list.subject])
        self.assertTrue(CCNoticeSend.objects.get().sent_success)
        self.assertEqual(jobs.send_meeting_notices(), '1 notice sent.')  # the next run sends the notice, and only it
        self.assertEqual(len(mail.outbox), 2)

    def test_once_the_meeting_has_started_neither_is_sent_and_the_secretary_is_told_of_each(self):
        Meeting.objects.update(datetime=timezone.now() - datetime.timedelta(minutes=5))
        self.assertEqual(jobs.send_meeting_notices(), '')
        self.assertEqual(self.waiting(), (None, None))
        self.assertFalse(AnnounceSend.objects.get().sent_success)
        self.assertFalse(CCNoticeSend.objects.get().sent_success)
        name = Meeting.objects.get().name
        self.assertEqual([(m.subject, m.to) for m in mail.outbox],
                         [('Not sent: a notice for %s' % name, [settings.EMAIL_TARGET_S])] * 2)
        self.assertIn('The meeting notice "Invented" for %s wasn\'t sent before the meeting started' % name,
                      mail.outbox[0].body)
        self.assertIn('The crew list for %s wasn\'t sent before the meeting started' % name, mail.outbox[1].body)


class OfferedEventsTests(TestCase):
    def test_a_notice_offers_events_from_four_days_before_the_meeting_to_its_days_after(self):
        kind = MeetingType.objects.create(name='GBM')
        meeting = Meeting.objects.create(meeting_type=kind, datetime=timezone.now() + datetime.timedelta(days=30))
        minute, day = datetime.timedelta(minutes=1), datetime.timedelta(days=1)
        shows = {}
        for name, start in (('too early', -4 * day - minute), ('first', -4 * day), ('last on a notice', 9 * day),
                            ('crew list only', 9 * day + minute), ('last on a crew list', 17 * day),
                            ('too late', 17 * day + minute)):
            shows[name] = Event2019Factory.create(event_name=name, state=State.CONFIRMED,
                                                  datetime_start=meeting.datetime + start,
                                                  datetime_end=meeting.datetime + start + datetime.timedelta(hours=2))
        self.assertEqual([event.event_name for event in notices.offered(meeting, notices.NOTICE_DAYS)],
                         ['first', 'last on a notice'])
        self.assertEqual([event.event_name for event in notices.offered(meeting, notices.CREW_LIST_DAYS)],
                         ['first', 'last on a notice', 'crew list only', 'last on a crew list'])


class NudgeTests(TestCase):
    def setUp(self):
        kind = MeetingType.objects.create(name='GBM', notice_required=True)
        self.meeting = Meeting.objects.create(meeting_type=kind, datetime=timezone.now() + datetime.timedelta(hours=40))

    def test_a_nudge_that_can_not_be_sent_is_tried_again(self):
        with mock.patch('emails.generators.DefaultLNLEmailGenerator.send', side_effect=SMTPException):
            with self.assertLogs('data.jobs', 'ERROR'), self.assertRaises(SomeFailed):
                jobs.nudge_meeting_notices()
        self.assertFalse(Meeting.objects.get().notice_nudged)
        self.assertEqual(jobs.nudge_meeting_notices(), 'Nudged about 1 meeting.')
        self.assertTrue(Meeting.objects.get().notice_nudged)
        self.assertEqual([m.subject for m in mail.outbox], ['No notice yet for %s' % self.meeting.name])
        self.assertEqual(jobs.nudge_meeting_notices(), '')
