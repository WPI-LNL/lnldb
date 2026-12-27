"""Calendar invites and the two notice forms, where they met something odd: an invite to an address that can't be
written, the times in a calendar file for a meeting just saved, a meeting in a year typed wrong, the 24
hours' notice that is asked of a meeting notice and not of a crew list, a time too near the meeting, and the two weeks
of events on a meeting's page."""
import datetime
from unittest import mock

import icalendar
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.mail.message import sanitize_address
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events.cal import generate_ics
from events.tests.generators import Event2019Factory, UserFactory
from meetings.forms import AnnounceCCSendForm, AnnounceSendForm
from meetings.models import CCNoticeSend, Meeting, MeetingAnnounce, MeetingType, TargetEmailList
from meetings.views import send_invites


class StrictServer:
    """A mail connection that refuses what Django's SMTP one refuses before it asks the server: an address it can't
    write out."""

    def __init__(self):
        self.sent = []

    def open(self):
        return True

    def close(self):
        pass

    def send_messages(self, messages):
        for message in messages:
            for address in message.recipients():
                sanitize_address(address, 'utf-8')
        self.sent += messages
        return len(messages)


class InviteTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.kind = MeetingType.objects.create(name='GBM')
        self.meeting = Meeting.objects.create(meeting_type=self.kind, datetime=timezone.now() + datetime.timedelta(days=3))

    def subscribe(self, *emails):
        for email in emails:
            person = UserFactory(password='x', email=email, is_superuser=True)
            UserPreferences.objects.update_or_create(user=person, defaults={'meeting_invites_all': True})

    def test_an_address_that_can_not_be_written_stops_no_one_elses_invite(self):
        self.subscribe('ann@example.com', 'bob@example.com@example.com', 'cat@example.com.', 'dee@example.com')
        server = StrictServer()
        with mock.patch('meetings.views.get_connection', return_value=server), \
                self.assertLogs('meetings.views', 'ERROR') as logged:
            self.assertEqual(send_invites([self.meeting]), [])  # the meeting's invites went, so nothing to warn of
        self.assertEqual(sorted(message.to[0] for message in server.sent), ['ann@example.com', 'dee@example.com'])
        self.assertEqual(len(logged.records), 2)

    def test_a_meeting_just_saved_has_the_same_times_in_its_calendar_file_as_one_read_back(self):
        self.user.user_permissions.add(Permission.objects.get(codename='create_mtg'))
        self.subscribe('ann@example.com')
        mail.outbox = []
        # A winter and a summer one: the form gives local times, an hour apart in UTC
        self.client.post(reverse('meetings:new'), {'meeting_type': self.kind.pk, 'date': '2031-01-15', 'start': '17:00',
                                                   'end': '18:30'})
        self.client.post(reverse('meetings:new'), {'meeting_type': self.kind.pk, 'date': '2031-07-16', 'start': '17:00',
                                                   'end': '18:30'})
        files = [part.get_payload(decode=True) for message in mail.outbox for part in message.attachments
                 if hasattr(part, 'get_payload')]
        self.assertEqual(len(files), 2)
        for sent, start, end in zip(files, ('20310115T220000Z', '20310716T210000Z'),
                                    ('20310115T233000Z', '20310716T223000Z')):
            event = icalendar.Calendar.from_ical(sent).walk('VEVENT')[0]
            # In UTC, so the file names no time zone it would then have to describe
            self.assertEqual((event['dtstart'].to_ical(), event['dtend'].to_ical()), (start.encode(), end.encode()))
            self.assertNotIn(b'TZID', sent)
            saved = Meeting.objects.get(datetime=event.decoded('dtstart'))
            again = icalendar.Calendar.from_ical(generate_ics([saved], None)).walk('VEVENT')[0]
            self.assertEqual((again['dtstart'].to_ical(), again['dtend'].to_ical(), again['uid']),
                             (event['dtstart'].to_ical(), event['dtend'].to_ical(), event['uid']))


class WrongYearTests(ViewTestCase):
    def test_a_year_typed_wrong_is_an_error_on_the_date(self):
        self.user.user_permissions.add(Permission.objects.get(codename='create_mtg'))
        kind = MeetingType.objects.create(name='Exec')
        for day in ('0026-09-01', '9999-12-31'):
            page = self.client.post(reverse('meetings:new'), {'meeting_type': kind.pk, 'date': day, 'start': '17:00',
                                                              'end': '18:00'})
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.context['form'].errors.get('date'), ['Check the year.'])
        self.assertFalse(Meeting.objects.exists())


class EventsTabTests(ViewTestCase):
    def test_an_event_where_the_two_weeks_meet_is_listed_once(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_mtg_attendance', 'view_hidden_event')))
        meeting = Meeting.objects.create(meeting_type=MeetingType.objects.create(name='GBM'),
                                         datetime=timezone.make_aware(datetime.datetime(2031, 5, 5, 8, 0)))
        start = meeting.datetime + datetime.timedelta(days=7, hours=12)  # 8 PM a week later
        event = Event2019Factory(datetime_start=start, datetime_end=start + datetime.timedelta(hours=2))
        page = self.client.get(meeting.get_absolute_url()).context
        self.assertEqual((page['events'], page['future']), ([event], []))


class CrewListNoticeTests(ViewTestCase):
    """The bylaws ask 24 hours' notice of a meeting, which is the meeting notice. A crew list often goes after it."""

    def setUp(self):
        super().setUp()
        self.kind = MeetingType.objects.create(name='GBM', notice_hours=24)
        self.meeting = Meeting.objects.create(meeting_type=self.kind, datetime=timezone.now() + datetime.timedelta(hours=5))
        self.to = TargetEmailList.objects.create(name='News', email='news@example.com')
        for codename in ('send_mtg_notice', 'view_mtg_attendance'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

    def test_only_the_meeting_notice_is_asked_for_24_hours(self):
        self.assertIn('24 hours', AnnounceSendForm(self.meeting).fields['send_at'].help_text)
        self.assertEqual(AnnounceCCSendForm(self.meeting).fields['send_at'].help_text, 'Only used by the Schedule button.')

        page = self.client.post(reverse('meetings:cc-email', args=[self.meeting.pk]),
                                {'email_to': self.to.pk, 'addtl_message': 'Thanks, all.', 'no_events': 'on', 'save': 'x'}, follow=True)
        self.assertTrue(CCNoticeSend.objects.get().sent_success)
        self.assertNotContains(page, '24 hours')
        self.assertNotContains(page, 'bylaws')

        page = self.client.post(reverse('meetings:email', args=[self.meeting.pk]),
                                {'email_to': self.to.pk, 'subject': 'GBM', 'message': 'Come along.', 'save': 'x'},
                                follow=True)
        self.assertTrue(MeetingAnnounce.objects.exists())
        self.assertContains(page, 'less than 24 hours before the meeting')

    def test_a_time_the_job_may_miss_is_refused(self):
        # The job runs every 15 minutes and sends no notice once the meeting has started. A crew list can go after it.
        for form_class, words in ((AnnounceSendForm, {'subject': 'GBM', 'message': 'Come.'}),
                                  (AnnounceCCSendForm, {'no_events': 'on'})):
            for minutes, taken in ((-60, False), (14, False), (15, True)):
                taken = taken or form_class is AnnounceCCSendForm
                when = timezone.localtime(self.meeting.datetime - datetime.timedelta(minutes=minutes))
                form = form_class(self.meeting, data=dict(words, email_to=self.to.pk, schedule='x', send_at_0=when.date(),
                                                          send_at_1=when.strftime('%H:%M')))
                self.assertEqual('send_at' not in form.errors, taken, (form_class, minutes, form.errors))
