"""What people were already told about a meeting: a notice that went out before it moved or was deleted, invites when its
type changes, and the calendar file on a notice's public page. Every name here is invented."""
import datetime
from unittest import mock

import icalendar
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.mail.backends import locmem
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events.tests.generators import LocationFactory, UserFactory

from .models import AnnounceSend, Meeting, MeetingAnnounce, MeetingType, TargetEmailList


class MeetingCase(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('edit_mtg', 'view_mtg_attendance', 'send_mtg_notice', 'list_mtgs')))
        self.general, self.other = (MeetingType.objects.create(name=name) for name in ('Example General', 'Example Other'))
        noon = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0)
        self.meeting = Meeting.objects.create(
            meeting_type=self.general, datetime=noon + datetime.timedelta(days=5), agenda='Closed talk',
            location=LocationFactory.create(name='Example Room', available_for_meetings=True))
        self.edit = reverse('meetings:edit', args=[self.meeting.pk])
        self.write = reverse('meetings:email', args=[self.meeting.pk])

    def save(self, **changed):
        self.meeting.refresh_from_db()
        start, end = map(timezone.localtime, (self.meeting.datetime, self.meeting.endtime))
        return self.client.post(self.edit, {
            'meeting_type': self.meeting.meeting_type_id, 'location': self.meeting.location_id, 'date': start.date().isoformat(),
            'start': start.strftime('%H:%M'), 'end': end.strftime('%H:%M'), 'agenda': self.meeting.agenda, **changed}, follow=True)


class NoticeWentOutTests(MeetingCase):
    def setUp(self):
        super().setUp()
        self.notice = MeetingAnnounce.objects.create(
            meeting=self.meeting, subject='Come', message='Come along.',
            email_to=TargetEmailList.objects.create(name='Example list', email='list@example.com'))
        AnnounceSend.objects.create(announce=self.notice, sent_success=True)
        self.tomorrow = (timezone.localdate() + datetime.timedelta(days=6)).isoformat()

    def test_moving_the_meeting_says_so_with_a_link_to_write_another(self):
        page = self.save(date=self.tomorrow)
        self.assertContains(page, 'already went to Example list. It has the old day, time or place. '
                                  '<a href="%s">Write a new one</a>' % self.write)
        self.assertNotContains(self.save(agenda='Another'), 'already went to')
        self.user.user_permissions.remove(Permission.objects.get(codename='send_mtg_notice'))
        page = self.save(date=(timezone.localdate() + datetime.timedelta(days=7)).isoformat())
        self.assertContains(page, 'already went to')
        self.assertNotContains(page, 'Write a new one')

    def test_one_that_never_arrived_warns_of_nothing(self):
        AnnounceSend.objects.update(sent_success=False)
        self.assertNotContains(self.save(date=self.tomorrow), 'already went to')

    def test_deleting_the_meeting_asks_on_its_page_which_says_so(self):
        delete = reverse('meetings:delete', args=[self.meeting.pk])
        self.assertNotContains(self.client.get(reverse('meetings:detail', args=[self.meeting.pk])), 'data-confirm-post')
        self.assertContains(self.client.get(delete), 'Write a new one first')
        # Nobody needs telling about a meeting that is over
        Meeting.objects.update(datetime=timezone.now() - datetime.timedelta(days=5))
        self.assertContains(self.client.get(reverse('meetings:detail', args=[self.meeting.pk])), 'data-confirm-post')
        self.assertNotContains(self.client.get(delete), 'already went to')

    def test_the_public_notice_gives_anyone_the_meeting_and_nothing_else(self):
        self.client.logout()
        page = reverse('emails:pre-meeting', args=[self.notice.uuid])
        link = reverse('emails:pre-meeting-calendar', args=[self.notice.uuid])
        self.assertContains(self.client.get(page), link)
        answer = self.client.get(link)
        self.assertEqual((answer.status_code, answer['Content-Type']), (200, 'text/calendar'))
        entry, = icalendar.Calendar.from_ical(answer.content).walk('VEVENT')
        self.assertIn('Example General', str(entry['summary']))
        self.assertIn('Example Room', str(entry['location']))
        self.assertEqual(entry['dtstart'].dt, self.meeting.datetime)
        self.assertNotIn(b'Closed talk', answer.content)
        self.assertNotIn(reverse('meetings:detail', args=[self.meeting.pk]).encode(), answer.content.replace(b'\r\n ', b''))
        # A name that would end its line or start another one stays in its place
        self.meeting.location.name = 'Room, A; B\r\nX-NOTE:1 ' + 'é' * 40
        self.meeting.location.save()
        answer = self.client.get(link).content
        self.assertLessEqual(max(map(len, answer.split(b'\r\n'))), 75)
        entry, = icalendar.Calendar.from_ical(answer).walk('VEVENT')
        self.assertNotIn('X-NOTE', entry)
        self.assertIn('Room, A; B', str(entry['location']))
        self.assertEqual(self.client.get(link.replace(str(self.notice.uuid), '0' * 8 + '-0000-0000-0000-' + '0' * 12)).status_code, 404)


class ChangedTypeTests(MeetingCase):
    def setUp(self):
        super().setUp()
        for name, kinds in (('old', [self.general]), ('new', [self.other]), ('both', [self.general, self.other])):
            person = UserFactory.create(email='%s@example.com' % name)
            prefs = UserPreferences.objects.update_or_create(user=person, defaults={'meeting_invites': True})[0]
            prefs.meeting_invite_subscriptions.set(kinds)

    def sent(self):
        return {message.to[0].split('@')[0]: message.subject.split(' meeting')[0] for message in mail.outbox}

    def test_nobody_is_emailed_unless_it_is_ticked(self):
        self.save(meeting_type=self.other.pk)
        self.assertEqual((self.sent(), Meeting.objects.get().meeting_type), ({}, self.other))

    def test_moved_too_and_unticked_only_those_who_had_the_old_types_invite_hear(self):
        sixth = (timezone.localdate() + datetime.timedelta(days=6)).isoformat()
        self.save(meeting_type=self.other.pk, date=sixth)
        self.assertEqual({name: subject.split(':')[0] for name, subject in self.sent().items()},
                         {'old': 'Updated', 'both': 'Updated'})
        # To a type off the public calendar, those who may not see meetings are only told theirs is off
        mail.outbox = []
        Meeting.objects.update(meeting_type=self.general)
        get_user_model().objects.exclude(pk=self.user.pk).update(is_superuser=False)
        MeetingType.objects.filter(pk=self.other.pk).update(public_calendar=False)
        self.save(meeting_type=self.other.pk, date=(timezone.localdate() + datetime.timedelta(days=7)).isoformat())
        self.assertEqual({name: subject.split(' Meeting')[0] for name, subject in self.sent().items()},
                         {'old': 'Canceled: Example General', 'both': 'Canceled: Example General'})

    def test_ticked_it_invites_updates_and_cancels_each_person_once(self):
        self.save(meeting_type=self.other.pk, tell_types='on', date=(timezone.localdate() + datetime.timedelta(days=6)).isoformat())
        self.assertEqual(len(mail.outbox), 3)
        sent = self.sent()
        self.assertTrue(sent['new'].startswith('Example Other'), sent)
        self.assertTrue(sent['both'].startswith('Updated: Example Other'), sent)
        self.assertTrue(sent['old'].startswith('Canceled: Example General'), sent)

    def test_one_that_fails_stops_none_of_the_others(self):
        send = locmem.EmailBackend.send_messages

        def down_for_new(backend, messages):
            if messages[0].to == ['new@example.com']:
                raise OSError('down')
            return send(backend, messages)
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', down_for_new):
            page = self.save(meeting_type=self.other.pk, tell_types='on')
        self.assertContains(page, 'some of the emails about its new type could not be sent')
        self.assertEqual((set(self.sent()), Meeting.objects.get().meeting_type), ({'both', 'old'}, self.other))

    def test_a_new_type_off_the_public_calendar_is_told_only_to_those_who_may_see_meetings(self):
        MeetingType.objects.filter(pk=self.other.pk).update(public_calendar=False)
        get_user_model().objects.exclude(pk=self.user.pk).update(is_superuser=False)
        self.save(meeting_type=self.other.pk, tell_types='on')
        self.assertEqual({name: subject.split(':')[0] for name, subject in self.sent().items()},
                         {'old': 'Canceled', 'both': 'Canceled'})

    def test_ticked_with_the_type_as_it_was_it_changes_nothing(self):
        self.save(tell_types='on')
        self.assertEqual(self.sent(), {})
        self.save(tell_types='on', date=(timezone.localdate() + datetime.timedelta(days=6)).isoformat())
        self.assertEqual({name: subject.split(':')[0] for name, subject in self.sent().items()},
                         {'old': 'Updated', 'both': 'Updated'})

    def test_it_is_offered_on_edit_only_and_not_once_the_meeting_is_over(self):
        self.assertContains(self.client.get(self.edit), 'name="tell_types"')
        Meeting.objects.update(datetime=timezone.now() - datetime.timedelta(days=5))
        self.assertNotContains(self.client.get(self.edit), 'name="tell_types"')
        self.user.user_permissions.add(Permission.objects.get(codename='create_mtg'))
        self.assertNotContains(self.client.get(reverse('meetings:new')), 'name="tell_types"')
