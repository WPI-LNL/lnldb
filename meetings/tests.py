"""Meetings: the pages and who may open them, the form with its repeats, attendance, files, notices sent now or later,
crew lists and calendar invites. The term's weekly meetings are in ``test_terms.py``."""
import datetime

from django.test import TestCase
from data.models import ClubDetails
from data.tests.util import ViewTestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.utils import timezone
from . import forms, models
from meetings.models import get_default_email, mtg_attachment_file_name
from events.models import get_host
from events import models as eventmodels
from events.tests.generators import (Event2019Factory, LeadFactory, LocationFactory, ServiceFactory,
                                     ServiceInstanceFactory, UserFactory)
from accounts.models import UserPreferences
from django.urls.base import reverse
import logging

logging.disable(logging.WARNING)


class MeetingsModelTest(TestCase):
    def setUp(self):
        self.meeting_type1 = models.MeetingType.objects.create(name='Exec')
        self.meeting = models.Meeting.objects.create(datetime=timezone.now(), meeting_type=self.meeting_type1)

    def test_name(self):
        self.assertEqual(self.meeting.name, "Exec Meeting on %s" % timezone.localtime(timezone.now()).date())

    def test_cal_name(self):
        self.assertEqual("LNL Meeting - %s" % self.meeting_type1.name, self.meeting.cal_name())

    def test_cal_location(self):
        self.assertEqual("", self.meeting.cal_location())
        test_building = eventmodels.Building(name="Some Building", shortname="SB")
        test_location = eventmodels.Location(name="Test Location", building=test_building)
        self.meeting.location = test_location
        self.assertEqual(test_location.name, self.meeting.cal_location())

    def test_cal_link(self):
        path = "http://lnl.wpi.edu" + reverse('meetings:detail', args=[self.meeting.pk])
        self.assertEqual(path, self.meeting.cal_link())

    def test_cal_guid(self):
        guid = "mtg" + str(self.meeting.id) + "@lnldb"
        self.assertEqual(guid, self.meeting.cal_guid())

    def test_get_default_email(self):
        """The list ticked Default, or none; never a list made up by code."""
        self.assertIsNone(get_default_email())
        models.TargetEmailList.objects.create(name='Execs', email='execs@example.com')
        news = models.TargetEmailList.objects.create(name='General Body', email='news@example.com', is_default=True)
        self.assertEqual(get_default_email(), news.pk)
        self.assertEqual(models.TargetEmailList.objects.count(), 2)

    def test_a_meeting_is_indexed_without_its_closed_minutes(self):
        from watson import search
        with search.update_index():
            models.Meeting.objects.create(datetime=timezone.now(), meeting_type=self.meeting_type1,
                                          agenda="Budget", minutes="Quorum met", minutes_private="Personnel matter")
        self.assertEqual(search.search("Quorum").count(), 1)
        self.assertEqual(search.search("Budget").count(), 1)
        self.assertEqual(search.search("Personnel").count(), 0)

    def test_mtg_attachment_file_name(self):
        f = "someFileName.png"
        # The stored name is random, so the address can't be guessed, and nothing of the uploaded name is kept
        url = mtg_attachment_file_name(self, f)
        self.assertRegex(url, r'^meeting_uploads/%d/[A-Za-z0-9]{32}$' % self.meeting.pk)


class MeetingsViewTest(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.meeting_type1 = models.MeetingType.objects.create(name='Exec')
        self.meeting = models.Meeting.objects.create(datetime=timezone.now(), meeting_type=self.meeting_type1)
        self.meeting2 = models.Meeting.objects.create(datetime=timezone.now(), meeting_type=self.meeting_type1)
        path = models.mtg_attachment_file_name(self, "TotallyAFile.png")
        f = SimpleUploadedFile(path, b"some content")
        self.attachment = models.MtgAttachment.objects.create(name="Attachment1", file=f, author=self.user,
                                                              meeting=self.meeting)

    def test_download_att(self):
        # By default, should not have permission to download attachments
        self.assertOk(self.client.get(reverse("meetings:att-dl", args=[self.meeting.pk, self.attachment.pk])), 403)

        permission = Permission.objects.get(codename="view_mtg")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:att-dl", args=[self.meeting.pk, self.attachment.pk])))

        # A file of another meeting is refused
        self.assertOk(self.client.get(reverse("meetings:att-dl", args=[self.meeting2.pk, self.attachment.pk])), 403)

        self.attachment.private = True
        self.attachment.save()

        # If file is protected, ensure user has permission
        self.assertOk(self.client.get(reverse("meetings:att-dl", args=[self.meeting.pk, self.attachment.pk])), 403)

        permission = Permission.objects.get(codename="view_mtg_closed")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:att-dl", args=[self.meeting.pk, self.attachment.pk])))

    def test_a_closed_file_says_so_on_the_meetings_page(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_mtg_attendance", "view_mtg_closed")))
        page = reverse("meetings:detail", args=[self.meeting.pk])
        tag = '<span class="lnl-tag">Closed</span>'
        self.assertNotContains(self.client.get(page), tag)
        models.MtgAttachment.objects.update(private=True)
        self.assertContains(self.client.get(page), tag, count=1)

    def test_rm_att(self):
        # By default, should not have permission to delete attachments
        self.assertOk(self.client.post(reverse("meetings:att-rm", args=[self.meeting.pk, self.attachment.pk])), 403)
        # Following a link never deletes
        self.assertEqual(self.client.get(
            reverse("meetings:att-rm", args=[self.meeting.pk, self.attachment.pk])).status_code, 405)

        permission = Permission.objects.get(codename="edit_mtg")
        self.user.user_permissions.add(permission)

        # The meeting's page, where it goes next, takes view_mtg_attendance
        permission = Permission.objects.get(codename="view_mtg_attendance")
        self.user.user_permissions.add(permission)

        # A file of another meeting is refused
        self.assertOk(self.client.post(reverse("meetings:att-rm", args=[self.meeting2.pk, self.attachment.pk])), 403)

        # A closed one also takes view_mtg_closed
        models.MtgAttachment.objects.update(private=True)
        self.assertOk(self.client.post(reverse("meetings:att-rm", args=[self.meeting.pk, self.attachment.pk])), 403)
        self.user.user_permissions.add(Permission.objects.get(codename="view_mtg_closed"))

        self.assertRedirects(self.client.post(reverse("meetings:att-rm", args=[self.meeting.pk, self.attachment.pk])),
                             reverse("meetings:detail", args=[self.meeting.pk]))
        self.assertFalse(models.MtgAttachment.objects.filter(pk=self.attachment.pk).exists())

    def test_modify_att(self):
        # By default, should not have permission to modify attachments
        self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])), 403)

        permission = Permission.objects.get(codename="edit_mtg")
        self.user.user_permissions.add(permission)

        # The meeting's page, where it goes next, takes view_mtg_attendance
        permission = Permission.objects.get(codename="view_mtg_attendance")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])))

        # A file of another meeting is refused
        self.assertOk(self.client.get(reverse("meetings:att-edit", args=[self.meeting2.pk, self.attachment.pk])), 403)

        path = models.mtg_attachment_file_name(self, "TotallyAFile.png")
        f = SimpleUploadedFile(path, b"some content")
        valid_data = {
            "name": "Test File",
            "file": f,
            "private": True,
            "submit": "Submit"
        }

        self.assertRedirects(
            self.client.post(reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk]), valid_data),
            reverse("meetings:detail", args=[self.meeting.pk]) + "#attachments"
        )

        # Closed now, so it takes view_mtg_closed
        url = reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])
        self.assertOk(self.client.get(url), 403)
        self.assertOk(self.client.post(url, {"name": "Test File"}), 403)
        self.user.user_permissions.add(Permission.objects.get(codename="view_mtg_closed"))
        self.assertOk(self.client.get(url))

    def test_the_attachment_form_names_the_file_as_it_was_uploaded(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("edit_mtg", "view_mtg_attendance")))
        models.MtgAttachment.objects.filter(pk=self.attachment.pk).update(original_name="Budget slides.pdf")
        url = reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])
        page = self.client.get(url)
        # Its own name, as a link to its download page, and never where it is stored
        self.assertContains(page, '<a href="%s">Budget slides.pdf</a>' % reverse(
            "meetings:att-dl", args=[self.meeting.pk, self.attachment.pk]), html=True)
        self.assertNotContains(page, self.attachment.file.name)
        self.assertNotContains(page, 'Currently')
        self.assertNotContains(page, 'file-clear')  # the row always has a file, so it can't be taken off here
        # "Closed", the word the meeting's page uses
        self.assertEqual(page.context['form'].fields['private'].label, "Closed")
        # An empty file box keeps the file
        self.assertRedirects(self.client.post(url, {"name": "Renamed"}),
                             reverse("meetings:detail", args=[self.meeting.pk]) + "#attachments")
        self.attachment.refresh_from_db()
        self.assertEqual((self.attachment.name, bool(self.attachment.file)), ("Renamed", True))

    def test_a_file_closed_meanwhile_stays_closed_when_it_is_renamed(self):
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=("edit_mtg", "view_mtg_attendance", "view_mtg_closed")))
        url = reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])
        opened = self.client.get(url).context['form'].opened_with
        models.MtgAttachment.objects.filter(pk=self.attachment.pk).update(private=True)
        self.assertEqual(self.client.post(url, {"name": "Renamed", "opened": opened}).status_code, 302)
        self.attachment.refresh_from_db()
        self.assertEqual((self.attachment.name, self.attachment.private), ("Renamed", True))
        # Both named it: the second is asked first, and a file they chose has to be chosen again
        opened = self.client.get(url).context['form'].opened_with
        models.MtgAttachment.objects.filter(pk=self.attachment.pk).update(name="Theirs")
        page = self.client.post(url, {"name": "Mine", "private": "on", "opened": opened,
                                      "file": SimpleUploadedFile("new.pdf", b"new")})
        self.assertContains(page, "Not saved yet.", status_code=409)
        self.assertContains(page, "Choose it again", status_code=409)
        self.attachment.refresh_from_db()
        self.assertEqual(self.attachment.name, "Theirs")

    def test_a_replacement_file_can_be_as_large_as_a_new_one_and_no_larger(self):
        from unittest import mock
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("edit_mtg", "view_mtg_attendance")))
        url = reverse("meetings:att-edit", args=[self.meeting.pk, self.attachment.pk])
        with mock.patch.object(forms.MeetingAdditionForm.base_fields['attachments'], 'maximum_file_size', 1024 * 1024):
            page = self.client.post(url, {"name": "Slides", "file": SimpleUploadedFile("big.pdf", b"0" * (1024 * 1024 + 1))})
            self.assertContains(page, "That file is too large. The most is 1 MB.")
            stored = self.attachment.file.name
            self.attachment.refresh_from_db()
            self.assertEqual(self.attachment.file.name, stored)
            self.assertRedirects(
                self.client.post(url, {"name": "Slides", "file": SimpleUploadedFile("fits.pdf", b"0" * (1024 * 1024))}),
                reverse("meetings:detail", args=[self.meeting.pk]) + "#attachments")
        self.attachment.refresh_from_db()
        self.assertEqual(self.attachment.original_name, "fits.pdf")

    def test_the_admin_shows_closed_minutes_and_files_only_to_those_who_may_see_them(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            "view_meeting", "change_meeting", "view_mtgattachment", "change_mtgattachment")))
        models.Meeting.objects.update(minutes="Open words", minutes_private="Closed words")
        models.MtgAttachment.objects.update(name="Closed file", private=True)
        meeting = reverse("admin:meetings_meeting_change", args=[self.meeting.pk])
        files = reverse("admin:meetings_mtgattachment_changelist")
        file = reverse("admin:meetings_mtgattachment_change", args=[self.attachment.pk])
        self.assertContains(self.client.get(meeting), "Open words")
        self.assertNotContains(self.client.get(meeting), "Closed words")
        narrowed = {"minutes_private__contains": "Closed"}
        self.assertOk(self.client.get(reverse("admin:meetings_meeting_changelist"), narrowed), 400)
        self.assertContains(self.client.get(files), "0 meeting files")
        self.assertOk(self.client.get(file), 302)
        self.user.user_permissions.add(Permission.objects.get(codename="view_mtg_closed"))
        self.assertContains(self.client.get(meeting), "Closed words")
        self.assertOk(self.client.get(reverse("admin:meetings_meeting_changelist"), narrowed))
        self.assertContains(self.client.get(file), "Closed file")

    def test_the_admin_forms_do_not_list_every_account_event_and_meeting(self):
        """ They take row numbers, so the forms stay small however much the club has on record. """
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True)
        UserFactory.create(first_name="Zebedee", last_name="Absent")
        Event2019Factory.create(event_name="Unlisted Gala", approved=True)
        recipient = models.TargetEmailList.objects.create(name="Test", email="test@wpi.edu")
        notice = models.MeetingAnnounce.objects.create(meeting=self.meeting, subject="Hi", message="x", email_to=recipient)
        crew_list = models.CCNoticeSend.objects.create(meeting=self.meeting, email_to=recipient)
        for name, row in (('meeting', self.meeting), ('meetingannounce', notice), ('ccnoticesend', crew_list)):
            page = self.client.get(reverse('admin:meetings_%s_change' % name, args=[row.pk]))
            self.assertNotContains(page, "Zebedee")
            self.assertNotContains(page, "Unlisted Gala")

    def test_what_is_added_to_a_meeting_is_a_file(self):
        from meetings.forms import MeetingAdditionForm
        self.assertEqual([MeetingAdditionForm.base_fields[name].label for name in ('attachments', 'attachments_private')],
                         ["Open files", "Closed files"])

    def test_viewattendance(self):
        # By default, should not have permission to view attendance
        self.assertOk(self.client.get(reverse("meetings:detail", args=[self.meeting.pk])), 403)

        permission = Permission.objects.get(codename="view_mtg_attendance")
        self.user.user_permissions.add(permission)

        page = reverse("meetings:detail", args=[self.meeting.pk])
        self.assertContains(self.client.get(page), "Attachment1")

        # A closed file is there only for those who may read closed minutes, and never a heading over nothing
        models.MtgAttachment.objects.update(private=True)
        self.assertContains(self.client.get(page), "No files yet.")
        self.user.user_permissions.add(Permission.objects.get(codename="view_mtg_closed"))
        self.assertContains(self.client.get(page), "Attachment1")

    def test_crew_button_is_for_those_who_can_fill_positions(self):
        """ Positions belong to the event, so the button follows the event's permission, not the meeting's. """
        event = Event2019Factory.create(approved=True, datetime_start=timezone.now() + timezone.timedelta(days=2),
                                        datetime_end=timezone.now() + timezone.timedelta(days=2, hours=2))
        for codename in ('view_mtg', 'edit_mtg', 'view_mtg_attendance', 'view_events'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        page, crew = reverse("meetings:detail", args=[self.meeting.pk]), reverse("events:chiefs", args=[event.pk])
        self.assertNotContains(self.client.get(page), crew)
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        self.assertContains(self.client.get(page), crew)

    def test_edit_attendance(self):
        office = LocationFactory(name="Office", setup_only=False, available_for_meetings=True)

        # By default, should not have permission to edit attendance
        self.assertOk(self.client.get(reverse("meetings:edit", args=[self.meeting.pk])), 403)

        permission = Permission.objects.get(codename="edit_mtg")
        self.user.user_permissions.add(permission)

        # The meeting's page, where it goes next, takes view_mtg_attendance
        permission = Permission.objects.get(codename="view_mtg_attendance")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:edit", args=[self.meeting.pk])))

        path = models.mtg_attachment_file_name(self, "TotallyAFile.png")
        f = SimpleUploadedFile(path, b"some content")
        valid_data = {
            "meeting_type": str(self.meeting_type1.pk),
            "location": str(office.pk),
            "date": timezone.localdate().isoformat(),
            "start": "19:00",
            "end": "20:00",
            "attendance": [str(self.user.pk)],
            "agenda": "",
            "minutes": "",
            "minutes_private": "",
            "attachments": f,
            "attachments_private": "",
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse("meetings:edit", args=[self.meeting.pk]), valid_data),
                             reverse("meetings:detail", args=[self.meeting.pk]) + "#attendance")

    def test_list_attendance(self):
        # User should not have permission by default
        self.assertOk(self.client.get(reverse("meetings:list")), 403)

        permission = Permission.objects.get(codename="list_mtgs")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:list")))

    def test_the_list_counts_who_came_and_how_many_are_active(self):
        self.user.user_permissions.add(Permission.objects.get(codename="list_mtgs"))
        members = UserFactory.create_batch(3)
        for name in ('Active', 'Alumni'):  # someone in two groups is still one person
            Group.objects.create(name=name).user_set.add(members[0])
        self.meeting.attendance.add(*members)
        models.Meeting.objects.update(datetime=timezone.now() - timezone.timedelta(days=1))
        shown = {m.pk: (m.num_attendees, m.num_active)
                 for m in self.client.get(reverse("meetings:list")).context['past']}
        self.assertEqual(shown, {self.meeting.pk: (3, 1), self.meeting2.pk: (0, 0)})

    def test_a_meeting_under_way_is_with_those_to_come_until_it_ends(self):
        self.user.user_permissions.add(Permission.objects.get(codename="list_mtgs"))
        kind, now = self.meeting.meeting_type, timezone.now()
        under_way, over = (models.Meeting.objects.create(
            meeting_type=kind, datetime=now - timezone.timedelta(minutes=50), duration=timezone.timedelta(minutes=length))
            for length in (60, 45))
        page = self.client.get(reverse("meetings:list")).context
        self.assertIn(under_way, page['future'])
        self.assertNotIn(under_way, page['past'])
        self.assertIn(over, page['past'])
        self.assertNotIn(over, page['future'])

    def test_the_list_asks_no_more_for_more_meetings_or_people(self):
        self.user.user_permissions.add(Permission.objects.get(codename="list_mtgs"))
        active = Group.objects.create(name='Active')
        room = LocationFactory(name="Office", setup_only=False, available_for_meetings=True)
        models.Meeting.objects.update(datetime=timezone.now() - timezone.timedelta(days=1))

        def add(n):
            for number in range(n):
                for days in (-1 - number, 1 + number):  # one past and one to come
                    meeting = models.Meeting.objects.create(datetime=timezone.now() + timezone.timedelta(days=days),
                                                            meeting_type=self.meeting.meeting_type, location=room)
                    people = UserFactory.create_batch(2)
                    active.user_set.add(people[0])
                    meeting.attendance.add(*people)
        self.assertQueriesHold(reverse("meetings:list"), add)
        page = self.client.get(reverse("meetings:list")).context
        # The two meetings every test here starts with, which nobody came to, and the five made above
        self.assertEqual((len(page['future']), sorted((m.num_attendees, m.num_active) for m in page['past'])),
                         (5, [(0, 0)] * 2 + [(2, 1)] * 5))

    def test_the_week_after_is_soonest_first(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_mtg_attendance', 'view_hidden_event')))
        starts = [self.meeting.datetime + datetime.timedelta(days=days) for days in (10, 9, 9, 10)]
        events = [Event2019Factory.create(datetime_start=start, datetime_end=start) for start in starts]
        future = self.client.get(reverse("meetings:detail", args=[self.meeting.pk])).context['future']
        self.assertEqual(future, [events[1], events[2], events[0], events[3]])

    def test_more_people_or_events_take_no_more_queries(self):
        for codename in ('view_mtg_attendance', 'edit_mtg', 'view_member'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        sound = ServiceFactory.create()
        notice = models.MeetingAnnounce.objects.create(
            meeting=self.meeting, subject="Hi", message="x",
            email_to=models.TargetEmailList.objects.create(name="Test", email="test@example.com"))

        def add(n):
            for person in UserFactory.create_batch(n):
                self.meeting.attendance.add(person)
                event = Event2019Factory.create(approved=True)
                ServiceInstanceFactory.create(event=event, service=sound)
                LeadFactory.create(event=event, crew_chief=person)
                notice.events.add(event)
        for url in (reverse("meetings:detail", args=[self.meeting.pk]), reverse("meetings:edit", args=[self.meeting.pk]),
                    reverse("emails:pre-meeting", args=[notice.uuid])):
            with self.subTest(url=url):
                self.assertQueriesHold(url, add)

    def test_new_attendance(self):
        office = LocationFactory(name="Office", setup_only=False, available_for_meetings=True)
        UserFactory()

        # Create calendar invite subscription
        prefs, created = UserPreferences.objects.get_or_create(user=self.user)
        prefs.meeting_invite_subscriptions.add(self.meeting_type1)

        # User should not have permission to create meetings by default
        self.assertOk(self.client.get(reverse("meetings:new")), 403)

        permission = Permission.objects.get(codename="create_mtg")
        self.user.user_permissions.add(permission)

        # The meeting's page, where it goes next, takes view_mtg_attendance
        permission = Permission.objects.get(codename="view_mtg_attendance")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:new")))

        valid_data = {
            "meeting_type": str(self.meeting_type1.pk),
            "location": str(office.pk),
            "date": timezone.localdate().isoformat(),
            "start": "19:00",
            "end": "20:00",
            "agenda": "This is an example of an agenda",
            "minutes": "",
            "minutes_private": "",
            "attachments": "",
            "attachments_private": "",
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse("meetings:new"), valid_data),
                             reverse("meetings:detail", args=[3]))

    def test_mknotice(self):
        recipient = models.TargetEmailList.objects.create(name="Test", email="test@wpi.edu")

        # By default user should not have permission to send notice
        self.assertOk(self.client.get(reverse("meetings:email", args=[self.meeting.pk])), 403)

        permission = Permission.objects.get(codename="send_mtg_notice")
        self.user.user_permissions.add(permission)

        # The meeting's page, where it goes next, takes view_mtg_attendance
        permission = Permission.objects.get(codename="view_mtg_attendance")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:email", args=[self.meeting.pk])))

        valid_data = {
            "events": [],
            "subject": "Meeting Today",
            "message": "Hello people. Come to meeting please.",
            "email_to": str(recipient.pk),
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse("meetings:email", args=[self.meeting.pk]), valid_data),
                             reverse("meetings:detail", args=[self.meeting.pk]) + "#emails")

    def test_mkcc_notice(self):
        recipient = models.TargetEmailList.objects.create(name="Test", email="test@wpi.edu")

        # By default, user should not have permission to send notice
        self.assertOk(self.client.get(reverse("meetings:cc-email", args=[self.meeting.pk])), 403)

        permission = Permission.objects.get(codename="send_mtg_notice")
        self.user.user_permissions.add(permission)

        # The meeting's page, where it goes next, takes view_mtg_attendance
        permission = Permission.objects.get(codename="view_mtg_attendance")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:cc-email", args=[self.meeting.pk])))

        valid_data = {
            "events": [],
            "no_events": "on",
            "addtl_message": "Hello again. Please come.",
            "email_to": str(recipient.pk),
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse("meetings:cc-email", args=[self.meeting.pk]), valid_data),
                             reverse("meetings:detail", args=[self.meeting.pk]) + "#emails")

    def test_download_invite(self):
        # Only for those with view_mtg, which the meeting's files take too
        self.assertOk(self.client.get(reverse("meetings:invite", args=[self.meeting.pk])), 403)
        self.user.user_permissions.add(Permission.objects.get(codename="view_mtg"))
        resp = self.client.get(reverse("meetings:invite", args=[self.meeting.pk]))
        self.assertEqual(resp.get('Content-Disposition'), "attachment; filename=invite.ics")

    def test_delete_event(self):
        # By default, user should not have permission to delete a meeting
        self.assertOk(self.client.get(reverse("meetings:delete", args=[self.meeting.pk])), 403)

        permission = Permission.objects.get(codename="edit_mtg")
        self.user.user_permissions.add(permission)

        # Will also need list_mtgs permission for redirect
        permission = Permission.objects.get(codename="list_mtgs")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("meetings:delete", args=[self.meeting.pk])))

        pk = self.meeting.pk
        # Confirm that the user wants to delete the meeting, then redirect to the meeting list
        self.assertRedirects(self.client.post(reverse("meetings:delete", args=[self.meeting.pk])),
                             reverse("meetings:list"))

        # Check that the meeting was deleted
        self.assertFalse(models.Meeting.objects.filter(pk=pk).exists())


class SensitiveEventsInNoticesTest(ViewTestCase):
    """ Events that aren't Public, and tests, never reach a meeting notice, nor the meeting page's events tab unless
    the reader may see hidden events (#732). """

    def setUp(self):
        super().setUp()
        from events.tests.generators import Event2019Factory
        self.meeting = models.Meeting.objects.create(
            datetime=timezone.now(), meeting_type=models.MeetingType.objects.create(name='Exec'))
        self.open_event = Event2019Factory.create(event_name="Open Gala", approved=True)
        self.secret = Event2019Factory.create(event_name="Secret Summit", approved=True, sensitive=True)
        self.testing = Event2019Factory.create(event_name="Pretend Party", approved=True, test_event=True)
        for codename in ('send_mtg_notice', 'view_mtg_attendance'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

    def test_pickers_leave_them_out(self):
        from meetings.forms import AnnounceCCSendForm, AnnounceSendForm
        for form in (AnnounceSendForm(self.meeting), AnnounceCCSendForm(self.meeting)):
            offered = list(form.fields['events'].queryset)
            self.assertIn(self.open_event, offered)
            self.assertNotIn(self.secret, offered)
            self.assertNotIn(self.testing, offered)

    def test_old_notices_do_not_list_them(self):
        recipient = models.TargetEmailList.objects.create(name="Test", email="test@wpi.edu")
        notice = models.MeetingAnnounce.objects.create(meeting=self.meeting, subject="Hi", message="x",
                                                       email_to=recipient)
        notice.events.add(self.open_event, self.secret, self.testing)
        cc = models.CCNoticeSend.objects.create(meeting=self.meeting, email_to=recipient)
        cc.events.add(self.open_event, self.secret, self.testing)
        for sent in (notice, cc):
            self.assertEqual(list(sent.reverse_ordered_events), [self.open_event])

        from emails.generators import generate_notice_cc_email, generate_notice_email
        for email in (generate_notice_email(notice), generate_notice_cc_email(cc)):
            bodies = email.body + ''.join(content for content, _ in email.alternatives)
            self.assertIn("Open Gala", bodies)
            self.assertNotIn("Secret Summit", bodies)
            self.assertNotIn("Pretend Party", bodies)

        page = self.client.get(reverse("meetings:detail", args=[self.meeting.pk])).content.decode()
        self.assertIn("Open Gala", page)
        self.assertNotIn("Secret Summit", page)

    def test_the_meeting_page_asks_no_more_for_more_notices(self):
        recipient = models.TargetEmailList.objects.create(name="Test", email="test@wpi.edu")

        def add(n):
            for number in range(n):
                notice = models.MeetingAnnounce.objects.create(meeting=self.meeting, subject="Notice %d" % number,
                                                               message="x", email_to=recipient)
                notice.events.add(self.open_event, Event2019Factory.create(event_name="Ball %d" % number, approved=True))
                models.AnnounceSend.objects.create(announce=notice, sent_success=False)
                models.AnnounceSend.objects.create(announce=notice, sent_success=True)
                models.CCNoticeSend.objects.create(meeting=self.meeting, email_to=recipient,
                                                   sent_success=True).events.add(self.open_event)
        url = reverse("meetings:detail", args=[self.meeting.pk])
        self.assertQueriesHold(url, add)
        page = self.client.get(url)
        self.assertContains(page, "<br/>Open Gala", count=10)
        self.assertContains(page, "<br/>Ball 1", count=2)
        self.assertNotContains(page, "Not sent")  # the last send of each went out

    def test_a_notice_of_old_events_asks_no_more_for_more_of_them(self):
        """ A 2012 event keeps its services on itself, and they are loaded for the whole notice at once. """
        notice = models.MeetingAnnounce.objects.create(
            meeting=self.meeting, subject="Hi", message="x",
            email_to=models.TargetEmailList.objects.create(name="Test", email="test@wpi.edu"))
        lighting = eventmodels.Lighting.objects.create(
            longname="Basic Lighting", base_cost=10, addtl_cost=5,
            category=eventmodels.Category.objects.create(name="Lighting"))

        def add(n):
            from events.tests.generators import EventFactory
            notice.events.add(*(EventFactory.create(approved=True, lighting=lighting) for _ in range(n)))
        url = reverse("emails:pre-meeting", args=[notice.uuid])
        self.assertQueriesHold(url, add)
        self.assertContains(self.client.get(url), "Lighting", count=5)

    def test_events_tab_needs_permission(self):
        page = self.client.get(reverse("meetings:detail", args=[self.meeting.pk])).content.decode()
        self.assertIn("Open Gala", page)
        self.assertNotIn("Secret Summit", page)
        self.assertNotIn("Pretend Party", page)

        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        self.user = type(self.user).objects.get(pk=self.user.pk)  # drop the permission cache
        page = self.client.get(reverse("meetings:detail", args=[self.meeting.pk])).content.decode()
        self.assertIn("Secret Summit", page)



class MeetingPageFixesTest(ViewTestCase):
    """What the meeting page, form and admin do with rooms, kinds, files and times that are out of the ordinary."""

    def setUp(self):
        super().setUp()
        self.kind = models.MeetingType.objects.create(name='Exec')
        self.room = LocationFactory(name='Office', available_for_meetings=True)
        self.meeting = models.Meeting.objects.create(
            meeting_type=self.kind, location=self.room,
            datetime=timezone.make_aware(datetime.datetime(2026, 3, 4, 18)))
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            'edit_mtg', 'list_mtgs', 'view_mtg_attendance')))
        self.url = reverse('meetings:edit', args=[self.meeting.pk])

    def shown(self, **changes):
        """The edit form's answers just as the page shows them, with ``changes``."""
        form = self.client.get(self.url).context['form']
        data = {name: form[name].value() for name in form.fields if form[name].value() not in (None, [])}
        return dict(data, **changes)

    def subscribe(self):
        prefs, _ = UserPreferences.objects.get_or_create(user=self.user)
        prefs.meeting_invites_all = True
        prefs.save()

    def test_a_room_and_a_kind_no_longer_offered_stay_on_the_meeting(self):
        eventmodels.Location.objects.filter(pk=self.room.pk).update(available_for_meetings=False)
        models.MeetingType.objects.filter(pk=self.kind.pk).update(archived=True)
        # Still to come, since a meeting that is over sends nothing whatever changed
        models.Meeting.objects.update(datetime=timezone.now() + datetime.timedelta(days=7))
        self.subscribe()
        self.assertEqual(self.client.post(self.url, self.shown(agenda='Budget')).status_code, 302)
        self.meeting.refresh_from_db()
        self.assertEqual((self.meeting.location, self.meeting.meeting_type, self.meeting.agenda),
                         (self.room, self.kind, 'Budget'))
        self.assertEqual(mail.outbox, [])

    def test_a_meeting_past_midnight_can_still_be_given_minutes(self):
        start = timezone.make_aware(datetime.datetime(2026, 3, 4, 23))
        models.Meeting.objects.update(datetime=start, duration=datetime.timedelta(hours=2))
        self.assertEqual(self.client.post(self.url, self.shown(minutes='Notes')).status_code, 302)
        self.meeting.refresh_from_db()
        self.assertEqual((self.meeting.minutes, self.meeting.datetime, self.meeting.duration),
                         ('Notes', start, datetime.timedelta(hours=2)))

    def test_minutes_save_themselves_as_they_are_typed(self):
        import json
        save = reverse('meetings:autosave', args=[self.meeting.pk])

        class Page:
            """An open Edit page, as its script keeps it: each save's mark goes into the hidden opened box."""
            def __init__(page):
                page.opened = json.loads(self.client.get(self.url).context['form'].opened_with)

            def typed(page, name, text, **more):
                answer = self.client.post(save, {'field': name, 'text': text, 'opened': json.dumps(page.opened), **more})
                if answer.status_code == 200:
                    page.opened[name] = answer.json()['mark']
                return answer

        first = Page()
        self.assertTrue(first.typed('minutes', 'Called to order').json()['saved'])
        self.assertEqual(first.typed('minutes', 'Called to order at 6').status_code, 200)  # its own save isn't someone else's
        self.meeting.refresh_from_db()
        self.assertEqual(self.meeting.minutes, 'Called to order at 6')
        # Another page open at once, in another tab, doesn't make the first take its own saves for someone else's
        other = Page()
        self.assertEqual(other.typed('agenda', 'Budget').status_code, 200)
        self.assertEqual(first.typed('minutes', 'Called to order at 6. Quorum.').status_code, 200)
        # A save whose answer was lost still counts as the page's own, going by what it last sent
        lost = dict(first.opened)
        self.client.post(save, {'field': 'minutes', 'text': 'Lost answer', 'opened': json.dumps(lost)})
        first.opened = lost
        self.assertEqual(first.typed('minutes', 'After it', tried='Lost answer').status_code, 200)
        # Save changes afterwards goes through, with no "changed since" over what the page saved itself
        shown = dict(self.shown(), opened=json.dumps(first.opened), agenda='Budget')
        self.assertEqual(self.client.post(self.url, dict(shown, minutes='After it. Adjourned.')).status_code, 302)
        self.meeting.refresh_from_db()
        self.assertEqual(self.meeting.minutes, 'After it. Adjourned.')
        # Someone else's change since this page was opened stops it, saving nothing
        late = Page()
        models.Meeting.objects.update(agenda='Their agenda')
        answer = late.typed('agenda', 'Mine')
        self.assertEqual(answer.status_code, 409)
        self.assertIn('Someone else changed agenda', answer.json()['error'])
        self.assertEqual(models.Meeting.objects.get().agenda, 'Their agenda')
        # Closed minutes take the closed permission; nothing else on the page is saved this way
        self.assertEqual(late.typed('minutes_private', 'Secret').status_code, 403)
        self.assertEqual(late.typed('location', '').status_code, 403)
        self.assertEqual(self.client.get(save).status_code, 405)
        self.client.logout()
        self.assertEqual(late.typed('minutes', 'x').status_code, 302)  # to sign in

    def test_the_page_fetches_the_minutes_again_as_they_are_typed(self):
        models.Meeting.objects.update(agenda='**Budget**', minutes='See #general', minutes_private='Closed words')
        url = reverse('meetings:notes', args=[self.meeting.pk])
        page = self.client.get(reverse('meetings:detail', args=[self.meeting.pk]))
        self.assertContains(page, 'data-meeting-notes="%s"' % url)
        notes = self.client.get(url).json()
        self.assertEqual(set(notes), {'agenda', 'minutes'})  # closed minutes only for those who may read them
        self.assertIn('<strong>Budget</strong>', notes['agenda'])
        self.assertIn('#general</a>', notes['minutes'])
        self.assertInHTML(notes['minutes'], page.content.decode())  # the same as the page draws it
        self.user.user_permissions.add(Permission.objects.get(codename='view_mtg_closed'))
        self.assertIn('Closed words', self.client.get(url).json()['minutes_private'])
        models.Meeting.objects.update(minutes='')
        self.assertIn('Nothing written yet', self.client.get(url).json()['minutes'])
        self.user.user_permissions.clear()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_a_meeting_that_is_over_sends_nothing(self):
        self.subscribe()
        self.client.post(self.url, self.shown(start='19:00', end='20:00'))
        self.meeting.refresh_from_db()
        self.assertEqual(timezone.localtime(self.meeting.datetime).hour, 19)
        self.assertEqual(mail.outbox, [])
        page = reverse('meetings:detail', args=[self.meeting.pk])
        self.assertNotContains(self.client.get(page), 'is sent a cancellation')
        # Put off to a day still to come, everyone is told
        day = timezone.localdate() + datetime.timedelta(days=5)
        self.client.post(self.url, self.shown(date=day.isoformat()))
        self.assertContains(self.client.get(page), 'is sent a cancellation')
        self.assertEqual([m.subject.split(':')[0] for m in mail.outbox], ['Updated'])
        mail.outbox.clear()
        models.Meeting.objects.update(datetime=timezone.now() - datetime.timedelta(days=9))
        self.client.post(reverse('meetings:delete', args=[self.meeting.pk]))
        self.assertFalse(models.Meeting.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_a_long_file_name_is_cut_to_fit_and_keeps_its_extension(self):
        self.client.post(self.url, self.shown(attachments=SimpleUploadedFile('a' * 90 + '.pdf', b'x')))
        self.assertEqual(models.MtgAttachment.objects.get().name, 'a' * 54 + '.pdf')

    def test_files_and_the_calendar_file_are_links_only_for_those_who_can_open_them(self):
        file = models.MtgAttachment.objects.create(name='Slides', file=SimpleUploadedFile('a.txt', b'x'),
                                                   author=self.user, meeting=self.meeting)
        page = reverse('meetings:detail', args=[self.meeting.pk])
        links = (reverse('meetings:att-dl', args=[self.meeting.pk, file.pk]), reverse('meetings:invite', args=[self.meeting.pk]))
        response = self.client.get(page)
        self.assertContains(response, 'Slides')
        for link in links:
            self.assertNotContains(response, link)
        self.user.user_permissions.add(Permission.objects.get(codename='view_mtg'))
        response = self.client.get(page)
        for link in links:
            self.assertContains(response, link)

    def test_a_file_added_in_the_admin_is_by_whoever_adds_it(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('add_mtgattachment', 'view_mtgattachment')))
        self.client.post(reverse('admin:meetings_mtgattachment_add'), {
            'name': 'Slides', 'file': SimpleUploadedFile('a.txt', b'x'), 'meeting': self.meeting.pk})
        self.assertEqual(models.MtgAttachment.objects.get().author, self.user)


class MeetingFormTest(ViewTestCase):
    """ The meeting form: a date, a start and an end; repeats (#994); attendance counts (#1006) and names (#1007). """

    def setUp(self):
        super().setUp()
        self.gbm = models.MeetingType.objects.create(name='GBM')
        self.room = LocationFactory(name="AK 219", setup_only=False, available_for_meetings=True)
        for codename in ('create_mtg', 'edit_mtg', 'view_mtg_attendance', 'list_mtgs'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

    def data(self, **extra):
        d = {"meeting_type": str(self.gbm.pk), "location": str(self.room.pk), "date": "2027-01-13",
             "start": "20:00", "end": "21:30", "agenda": ""}
        d.update(extra)
        return d

    def test_start_and_end_become_datetime_and_duration(self):
        self.client.post(reverse("meetings:new"), self.data())
        m = models.Meeting.objects.get()
        self.assertEqual(timezone.localtime(m.datetime).strftime('%Y-%m-%d %H:%M'), '2027-01-13 20:00')
        self.assertEqual(m.duration, datetime.timedelta(minutes=90))

    def test_end_before_start_is_refused_in_words(self):
        response = self.client.post(reverse("meetings:new"), self.data(end="19:00"))
        self.assertContains(response, "The end has to be after the start")
        self.assertFalse(models.Meeting.objects.exists())

    def test_repeat_weekly_until_a_date(self):
        response = self.client.post(reverse("meetings:new"), self.data(repeat="1", until="2027-02-03"))
        self.assertRedirects(response, reverse("meetings:list"))
        days = [timezone.localtime(m.datetime).strftime('%m-%d %H:%M') for m in models.Meeting.objects.order_by('datetime')]
        self.assertEqual(days, ['01-13 20:00', '01-20 20:00', '01-27 20:00', '02-03 20:00'])

    def test_repeat_skips_unticked_dates(self):
        self.client.post(reverse("meetings:new"), self.data(repeat="2", until="2027-03-10", dates_listed="1",
                                                             also_on=["2027-02-10", "2027-03-10"]))
        days = [timezone.localtime(m.datetime).strftime('%m-%d') for m in models.Meeting.objects.order_by('datetime')]
        self.assertEqual(days, ['01-13', '02-10', '03-10'])

    def test_repeat_needs_an_end_and_a_limit(self):
        refused = self.client.post(reverse("meetings:new"), self.data(repeat="1"))
        self.assertContains(refused, "Say when the repeats stop")
        self.assertContains(refused, '<a href="#repeat" class="alert-link">Repeat it</a>')  # the red summary's way there
        self.assertContains(self.client.post(reverse("meetings:new"), self.data(repeat="1", until="2028-06-01")),
                            "more than 30 meetings")
        # 30 counts the first one: Aug 4 is the 30th Wednesday
        self.assertContains(self.client.post(reverse("meetings:new"), self.data(repeat="1", until="2027-08-11")),
                            "more than 30 meetings")
        self.assertFalse(models.Meeting.objects.exists())
        self.client.post(reverse("meetings:new"), self.data(repeat="1", until="2027-08-04"))
        self.assertEqual(models.Meeting.objects.count(), 30)

    def test_a_run_sent_twice_is_refused_unless_added_anyway(self):
        data = self.data(repeat="1", until="2027-01-27")
        self.client.post(reverse("meetings:new"), data)
        self.assertEqual(models.Meeting.objects.count(), 3)
        response = self.client.post(reverse("meetings:new"), data)
        self.assertContains(response, "There are already GBM meetings at 8:00\u00a0PM on Jan 13, Jan 20 and Jan 27")
        self.assertContains(response, "The meeting isn't saved yet.")
        self.assertContains(response, 'name="add_anyway"')
        self.assertEqual(models.Meeting.objects.count(), 3)
        self.client.post(reverse("meetings:new"), dict(data, add_anyway="1"))
        self.assertEqual(models.Meeting.objects.count(), 6)

    def test_another_time_the_same_day_is_not_a_clash(self):
        self.client.post(reverse("meetings:new"), self.data())
        self.assertRedirects(self.client.post(reverse("meetings:new"), self.data(start="18:00", end="19:00")),
                             reverse("meetings:detail", args=[models.Meeting.objects.latest('pk').pk]))

    def test_the_page_lists_as_many_dates_as_the_form_allows(self):
        self.assertContains(self.client.get(reverse("meetings:new")),
                            'data-repeat-most="%d"' % (forms.REPEAT_LIMIT - 1))
        first = datetime.date(2027, 1, 13)
        dates = forms.MeetingAdditionForm.repeat_dates(first, 1, first + datetime.timedelta(weeks=200))
        self.assertEqual(len(dates), forms.REPEAT_LIMIT)

    def test_unticked_dates_stay_unticked_after_an_error(self):
        response = self.client.post(reverse("meetings:new"), self.data(
            end="19:00", repeat="1", until="2027-02-03", dates_listed="1", also_on=["2027-01-20", "2027-02-03"]))
        self.assertContains(response, "The end has to be after the start")
        self.assertEqual(response.context['repeat_ticked'], ["2027-01-20", "2027-02-03"])
        self.assertContains(response, '<script id="meeting-ticked" type="application/json">["2027-01-20", "2027-02-03"]')

    def test_invites_that_fail_still_save_and_go_on_to_the_meetings(self):
        from unittest import mock
        prefs, _ = UserPreferences.objects.get_or_create(user=self.user)
        prefs.save()
        prefs.meeting_invite_subscriptions.add(self.gbm)
        days = [timezone.localdate() + datetime.timedelta(days=7 * n) for n in (1, 2, 3)]  # one that is over sends none
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages',
                        side_effect=OSError('mail server unreachable')):
            response = self.client.post(reverse("meetings:new"), self.data(
                date=days[0].isoformat(), repeat="1", until=days[2].isoformat()), follow=True)
        self.assertRedirects(response, reverse("meetings:list"))
        self.assertEqual(models.Meeting.objects.count(), 3)
        self.assertContains(response, "The calendar invites for %s, %s and %s could not be sent." % tuple(
            '%s %d' % (day.strftime('%b'), day.day) for day in days))
        self.assertContains(response, "All 3 meetings are saved, so don&#x27;t add them again.")

    def test_new_meeting_asks_only_what_a_new_meeting_has(self):
        response = self.client.get(reverse("meetings:new"))
        self.assertContains(response, 'name="repeat"')
        self.assertNotContains(response, 'name="minutes"')
        self.assertNotContains(response, 'name="attendance"')

    def test_type_defaults_come_from_its_last_meeting(self):
        from meetings.forms import meeting_defaults
        models.Meeting.objects.create(meeting_type=self.gbm, location=self.room, duration=datetime.timedelta(minutes=45),
                                      datetime=timezone.make_aware(datetime.datetime(2026, 12, 2, 20, 0)))
        self.assertEqual(meeting_defaults()[str(self.gbm.pk)],
                         {'start': '20:00', 'minutes': 45, 'location': str(self.room.pk), 'terms': []})

    def test_edit_shows_times_and_keeps_them(self):
        m = models.Meeting.objects.create(meeting_type=self.gbm, duration=datetime.timedelta(hours=2),
                                          datetime=timezone.make_aware(datetime.datetime(2027, 1, 13, 18, 30)))
        response = self.client.get(reverse("meetings:edit", args=[m.pk]))
        self.assertContains(response, 'value="18:30"')
        self.assertContains(response, 'value="20:30"')
        self.assertNotContains(response, 'name="repeat"')

    def test_active_members_count(self):
        from django.contrib.auth.models import Group
        active = Group.objects.get_or_create(name='Active')[0]
        m = models.Meeting.objects.create(meeting_type=self.gbm, datetime=timezone.now())
        a, b, c = UserFactory(password='x'), UserFactory(password='x'), UserFactory(password='x')
        for u in (a, b, c):
            u.groups.add(active)
        alum = UserFactory(password='x')
        m.attendance.add(a, b, alum)
        response = self.client.get(reverse("meetings:detail", args=[m.pk]))
        self.assertEqual((response.context['active_present'], response.context['active_total']), (2, 3))
        self.assertContains(response, "2 of 3 active members")

    def test_no_count_of_who_came_while_nobody_has_signed_in(self):
        active = Group.objects.get_or_create(name='Active')[0]
        UserFactory(password='x').groups.add(active)
        meeting = models.Meeting.objects.create(meeting_type=self.gbm,
                                                datetime=timezone.now() + timezone.timedelta(days=3))
        page = self.client.get(reverse("meetings:detail", args=[meeting.pk]))
        self.assertContains(page, "Nobody signed in yet.")
        self.assertNotContains(page, "active member came")

    def test_who_came_is_linked_only_to_a_profile_that_opens(self):
        # Someone new signs in before they are a member, and "View LNL members" doesn't open their profile
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))
        member, newcomer = UserFactory(password='x'), UserFactory(password='x')
        member.groups.add(Group.objects.get_or_create(name='Active')[0])
        meeting = models.Meeting.objects.create(meeting_type=self.gbm, datetime=timezone.now())
        meeting.attendance.add(member, newcomer)
        page = self.client.get(reverse("meetings:detail", args=[meeting.pk]))
        self.assertContains(page, '<a href="%s">%s</a>' % (reverse('accounts:detail', args=[member.pk]), member), html=True)
        self.assertContains(page, '<li>%s</li>' % newcomer, html=True)
        self.assertNotContains(page, reverse('accounts:detail', args=[newcomer.pk]))
        self.assertOk(self.client.get(reverse('accounts:detail', args=[newcomer.pk])), 403)
        # A longer list asks the database no more
        self.assertQueriesHold(reverse("meetings:detail", args=[meeting.pk]),
                               lambda n: meeting.attendance.add(*[UserFactory(password='x') for _ in range(n)]))

    def test_attendance_search_matches_real_names_only(self):
        """ #1007: typing Rory put Ezra (nicknamed Rory) first. """
        from accounts.lookups import AttendeeLookup
        rory = UserFactory(password='x', first_name='Rory', last_name='Ng')
        ezra = UserFactory(password='x', first_name='Ezra', last_name='Park', nickname='Rory')
        found = list(AttendeeLookup().get_query('rory', None, search_ldap=False))
        self.assertEqual(found, [rory])
        # Nobody's real name matches: the wider search still finds by nickname.
        found = list(AttendeeLookup().get_query('ror park', None, search_ldap=False))
        self.assertEqual(found, [ezra])

    def test_attendee_display_is_escaped(self):
        from accounts.lookups import AttendeeLookup
        u = UserFactory(password='x', first_name='<b>Bo</b>', last_name='X')
        self.assertNotIn('<b>Bo', AttendeeLookup().format_item_display(u))


class MeetingEmailTest(ViewTestCase):
    """ Invites (#598, #1001, #1010, #602) and how the notice email renders (#555, #605, #904, #995). """

    def setUp(self):
        super().setUp()
        from django.core import mail
        self.mail = mail
        self.gbm = models.MeetingType.objects.create(name='GBM')
        self.meeting = models.Meeting.objects.create(meeting_type=self.gbm, datetime=timezone.now(),
                                                     agenda='Vote on the console')
        self.ann, self.bob = UserFactory(password='x', email='ann@wpi.edu'), UserFactory(password='x', email='bob@wpi.edu')

    def subscribe(self, *users):
        for u in users:
            prefs, _ = UserPreferences.objects.get_or_create(user=u)
            prefs.save()
            prefs.meeting_invite_subscriptions.add(self.gbm)

    def ics(self, message):
        import base64
        for part in message.attachments:
            payload = part.get_payload() if hasattr(part, 'get_payload') else part[1]
            return base64.b64decode(payload).decode() if isinstance(payload, str) else payload.decode()

    def test_nobody_subscribed_sends_nothing(self):
        """ #1001 """
        from meetings.views import send_invite
        self.assertEqual(send_invite(self.meeting), 0)
        self.assertEqual(len(self.mail.outbox), 0)

    def test_a_run_of_meetings_shares_one_connection_and_reports_what_failed(self):
        from unittest import mock
        from meetings.views import send_invites
        self.subscribe(self.ann)
        second = models.Meeting.objects.create(meeting_type=self.gbm, datetime=timezone.now())
        self.assertEqual(send_invites([self.meeting, second]), [])
        self.assertEqual(len(self.mail.outbox), 2)
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages',
                        side_effect=[OSError('refused'), 1]):
            self.assertEqual(send_invites([self.meeting, second]), [self.meeting])

    def test_a_run_of_meetings_asks_who_is_subscribed_once(self):
        """ Fifteen weekly meetings of one kind ask about each subscriber's permissions once, not fifteen times. """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from helpers.settings_row import read_once
        from meetings.views import send_invites
        self.subscribe(self.ann, self.bob)

        def count(meetings):
            run = [models.Meeting.objects.create(meeting_type=self.gbm, datetime=timezone.now()) for _ in range(meetings)]
            with CaptureQueriesContext(connection) as queries, read_once():
                self.assertEqual(send_invites(run), [])
            return len(queries)
        two, five = count(2), count(5)
        self.assertEqual(len(self.mail.outbox), 14)
        self.assertEqual(five - two, 3)  # one more each: who is at that meeting already

    def test_a_refused_address_stops_no_one_elses_invite(self):
        import smtplib
        from unittest import mock
        from meetings.views import send_invites
        self.subscribe(self.ann, self.bob)
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages',
                        side_effect=[smtplib.SMTPRecipientsRefused({}), 1]) as sent:
            self.assertEqual(send_invites([self.meeting]), [])
        self.assertEqual(sent.call_count, 2)

    def test_each_subscriber_gets_an_invite_naming_only_them(self):
        """ #598: one invite listing everyone made Outlook show the whole list. """
        from meetings.views import send_invite
        self.subscribe(self.ann, self.bob)
        self.meeting.attendance.add(UserFactory(password='x', email='carl@wpi.edu'))
        self.assertEqual(send_invite(self.meeting), 2)
        self.assertEqual(sorted(m.to[0] for m in self.mail.outbox), ['ann@wpi.edu', 'bob@wpi.edu'])
        for message in self.mail.outbox:
            ics = self.ics(message).replace('\r\n ', '')
            self.assertEqual(ics.count('ATTENDEE'), 1)
            self.assertIn(message.to[0].upper(), ics.upper())
            self.assertNotIn('CARL@', ics.upper())
            self.assertEqual(message.bcc, [])
            # #602: the link to the meeting is in the description, which calendars show.
            self.assertIn(reverse('meetings:detail', args=[self.meeting.pk]), ics.split('DESCRIPTION')[1])

    def test_invites_follow_who_may_see_the_meeting(self):
        """ Outside LNL, only kinds on the public calendar are sent, without the agenda; a deactivated account gets none. """
        from meetings.views import send_invite
        client = UserFactory(password='x', email='client@example.com', is_superuser=False)
        gone = UserFactory(password='x', email='gone@example.com', is_active=False)
        self.subscribe(self.ann, client, gone)
        send_invite(self.meeting)
        self.assertEqual({m.to[0]: 'Vote on the console' in m.body for m in self.mail.outbox},
                         {'ann@wpi.edu': True, 'client@example.com': False})
        self.gbm.public_calendar = False
        self.gbm.save()
        self.mail.outbox.clear()
        self.assertEqual(send_invite(models.Meeting.objects.get()), 1)
        self.assertEqual(self.mail.outbox[0].to, ['ann@wpi.edu'])

    def test_who_may_see_meetings_is_asked_once_for_every_subscriber(self):
        """ Through a group, by hand or as a superuser, as has_perm answers for each, in one query for all of them. """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from meetings.views import invite_subscribers
        view = Permission.objects.get(codename='view_mtg')
        by_group, by_hand, outsider = (UserFactory(password='x', email='%s@wpi.edu' % name, is_superuser=False)
                                       for name in ('group', 'hand', 'outsider'))
        group = Group.objects.create(name='Invited Testers')
        group.permissions.add(view)
        by_group.groups.add(group)
        by_hand.user_permissions.add(view)
        self.subscribe(self.ann, by_group, by_hand, outsider)

        def ask():
            with CaptureQueriesContext(connection) as queries:
                found = invite_subscribers(self.meeting)
            return len(queries), {user.email: member for user, member in found}
        first, found = ask()
        self.assertEqual(found, {'ann@wpi.edu': True, 'group@wpi.edu': True, 'hand@wpi.edu': True,
                                 'outsider@wpi.edu': False})
        self.assertEqual(found, {user.email: user.has_perm('meetings.view_mtg', self.meeting)
                                 for user in (self.ann, by_group, by_hand, outsider)})
        self.subscribe(*(UserFactory(password='x', email='more%d@wpi.edu' % n, is_superuser=False) for n in range(5)))
        again, found = ask()
        self.assertEqual((again, len(found)), (first, 9))

    def test_every_kind_takes_in_a_kind_made_later(self):
        from meetings.views import send_invite
        prefs, _ = UserPreferences.objects.get_or_create(user=self.ann)
        prefs.meeting_invites_all = True
        prefs.save()
        UserPreferences.objects.get_or_create(user=self.bob)  # off, as everyone starts
        later = models.Meeting.objects.create(meeting_type=models.MeetingType.objects.create(name='Retreat'),
                                              datetime=timezone.now())
        self.assertEqual(send_invite(later), 1)
        self.assertEqual(self.mail.outbox[0].to, ['ann@wpi.edu'])

    def test_a_mail_server_that_is_down_stops_no_change(self):
        from unittest import mock
        self.subscribe(self.ann)
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('edit_mtg', 'list_mtgs', 'view_mtg', 'view_mtg_attendance')))
        start = timezone.localtime(self.meeting.datetime) + datetime.timedelta(days=1)
        data = {'meeting_type': self.gbm.pk, 'date': start.date(), 'start': '17:00', 'end': '18:00', 'attendance': '',
                'agenda': 'Vote'}
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('refused')), \
                self.assertLogs('meetings.views', 'ERROR'):
            page = self.client.post(reverse('meetings:edit', args=[self.meeting.pk]), data, follow=True)
            self.assertContains(page, 'updated calendar invites could not be sent')
            page = self.client.post(reverse('meetings:delete', args=[self.meeting.pk]), follow=True)
            self.assertContains(page, 'cancellations could not be sent')
        self.assertFalse(models.Meeting.objects.filter(pk=self.meeting.pk).exists())

    def test_deleting_one_with_closed_minutes_or_files_takes_the_closed_permission(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            'edit_mtg', 'list_mtgs', 'view_mtg_attendance', 'view_meeting', 'delete_meeting')))
        self.user.is_staff = True
        self.user.save()
        closed = models.Meeting.objects.create(meeting_type=self.gbm, datetime=timezone.now(), minutes_private='Closed')
        filed = models.Meeting.objects.create(meeting_type=self.gbm, datetime=timezone.now())
        models.MtgAttachment.objects.create(meeting=filed, name='Closed', file='x.pdf', author=self.user, private=True)
        models.Meeting.objects.filter(pk=self.meeting.pk).update(minutes_private='')

        def deletes(meeting):
            """What the page offers, then what the site's page and the admin's answer."""
            page = self.client.get(reverse('meetings:detail', args=[meeting.pk]))
            return (reverse('meetings:delete', args=[meeting.pk]) in page.content.decode(),
                    self.client.get(reverse('meetings:delete', args=[meeting.pk])).status_code,
                    self.client.get(reverse('admin:meetings_meeting_delete', args=[meeting.pk])).status_code)
        self.assertEqual(deletes(self.meeting), (True, 200, 200))
        for meeting in (closed, filed):
            self.assertEqual(deletes(meeting), (False, 403, 403))
        self.client.post(reverse('meetings:delete', args=[closed.pk]))
        self.client.post(reverse('admin:meetings_meeting_changelist'), {
            'action': 'delete_selected', '_selected_action': [closed.pk, filed.pk], 'post': 'yes'})
        self.assertEqual(models.Meeting.objects.filter(pk__in=[closed.pk, filed.pk]).count(), 2)
        self.user.user_permissions.add(Permission.objects.get(codename='view_mtg_closed'))
        for meeting in (closed, filed):
            self.assertEqual(deletes(meeting)[:2], (True, 200))

    def test_the_form_lists_its_sections_at_the_left(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_mtg', 'create_mtg')))
        new = self.client.get(reverse('meetings:new'))
        self.assertEqual([section['key'] for section in new.context['sections']], ['when', 'repeat', 'agenda-section'])
        page = self.client.post(reverse('meetings:edit', args=[self.meeting.pk]), {'meeting_type': self.gbm.pk})
        self.assertEqual([(section['key'], section['errors']) for section in page.context['sections']],
                         [('when', 3), ('attendance', 0), ('agenda-section', 0), ('minutes-section', 0), ('files', 0)])
        self.assertContains(page, '3 to fix')
        for response in (new, page):
            for section in response.context['sections']:
                self.assertContains(response, '<a href="#%s"' % section['key'])
                self.assertContains(response, 'id="%s"' % section['key'])

    def test_deleting_sends_the_cancellation(self):
        """ #1010: the cancellation moved from delete() to form_valid(). """
        import warnings
        self.subscribe(self.ann)
        for codename in ('edit_mtg', 'list_mtgs'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            self.client.post(reverse('meetings:delete', args=[self.meeting.pk]))
        self.assertFalse(models.Meeting.objects.filter(pk=self.meeting.pk).exists())
        self.assertEqual([m.subject.split(':')[0] for m in self.mail.outbox], ['Canceled'])
        self.assertFalse([w for w in caught if 'DeleteView' in str(w.message)])

    def test_a_meeting_is_deleted_only_from_its_form(self):
        # The form's POST is what sends the cancellation, so no other method deletes.
        self.subscribe(self.ann)
        for codename in ('edit_mtg', 'list_mtgs'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        self.assertEqual(self.client.delete(reverse('meetings:delete', args=[self.meeting.pk])).status_code, 405)
        self.assertTrue(models.Meeting.objects.filter(pk=self.meeting.pk).exists())
        self.assertEqual(self.mail.outbox, [])

    def test_the_crew_list_email(self):
        from emails.generators import generate_notice_cc_email
        # 9 PM here is already the next day in UTC, which is what is stored
        self.meeting.datetime = timezone.make_aware(datetime.datetime(2027, 1, 14, 21))
        self.meeting.save()
        notice = models.CCNoticeSend.objects.create(
            meeting=self.meeting, addtl_message='Bring gloves',
            email_to=models.TargetEmailList.objects.create(name='All', email='crew@example.test'))
        notice.events.add(Event2019Factory.create(event_name='Spring Fling', approved=True))
        self.assertTrue(notice.subject.endswith('Thursday, January 14'))  # in words, as the notice has it
        email = generate_notice_cc_email(notice)
        self.assertIn('href="%s"' % (get_host() + reverse('emails:post-meeting', args=[notice.uuid])),
                      email.alternatives[0][0])
        self.assertIn('Thursday, January 14', email.body)
        self.assertIn('Spring Fling', email.body)
        self.assertIn('Bring gloves', email.body)
        self.assertNotIn(r'\t', email.body)

    def test_notice_email_renders(self):
        """ #555: render the notice as it is sent, and check the parts people complained about. """
        from emails.generators import generate_notice_email
        from events.tests.generators import Event2019Factory
        target = models.TargetEmailList.objects.create(name='All', email='lnl@wpi.edu')
        notice = models.MeetingAnnounce.objects.create(meeting=self.meeting, subject='GBM tonight', message='Come!',
                                                       email_to=target)
        notice.events.add(Event2019Factory.create(event_name='Spring Fling', approved=True))
        email = generate_notice_email(notice)
        html = email.alternatives[0][0]
        self.assertIn('Spring Fling', html)
        self.assertIn('>When</th>', html)                                   # #904: a table with headings
        self.assertNotIn('width="960"', html)                                # #605: no fixed 960px
        self.assertIn('max-width:680px', html)
        self.assertIn('https://lnl.wpi.edu/legal/opt-out"', html)            # #995: no trailing slash
        self.assertNotIn('legal/opt-out/', html)
        self.assertIn('Spring Fling', email.body)
        self.assertNotIn('&nbsp;', email.body)
        self.assertNotIn(r'\t', email.body)


class ScheduledNoticeTest(ViewTestCase):
    """Notices sent at a set time, the warning for a type of meeting that needs 24 hours' notice (General and Exec
    as seeded), and the nudge to the Secretary (Phase 4 of docs/plans/emails.md)."""

    def setUp(self):
        super().setUp()
        from events.tests.generators import Event2019Factory
        self.gbm = models.MeetingType.objects.create(name='GBM', notice_hours=24)
        self.meeting = models.Meeting.objects.create(datetime=timezone.now() + timezone.timedelta(days=3),
                                                     meeting_type=self.gbm)
        self.recipient = models.TargetEmailList.objects.create(name="News", email="news@example.com")
        self.kept = Event2019Factory.create(event_name="Spring Show", approved=True,
                                            datetime_start=self.meeting.datetime + timezone.timedelta(days=1),
                                            datetime_end=self.meeting.datetime + timezone.timedelta(days=1, hours=2))
        for codename in ('send_mtg_notice', 'view_mtg_attendance'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

    def post(self, button='schedule', when=None, notice=None, **extra):
        url = reverse('meetings:email-edit', args=[self.meeting.pk, notice.pk]) if notice else \
            reverse('meetings:email', args=[self.meeting.pk])
        when = when or self.meeting.datetime - timezone.timedelta(hours=32)
        day, time = timezone.localtime(when).strftime('%Y-%m-%d %H:%M').split()
        data = dict({'subject': 'GBM', 'message': 'Come along.', 'email_to': self.recipient.pk,
                     'events': [self.kept.pk], 'send_at_0': day, 'send_at_1': time, button: 'x'}, **extra)
        return self.client.post(url, data, follow=True)

    def run_jobs(self):
        from meetings import jobs
        return jobs.send_meeting_notices(), jobs.nudge_meeting_notices()

    def test_the_form_starts_32_hours_before(self):
        from meetings.forms import AnnounceSendForm
        self.assertEqual(AnnounceSendForm(self.meeting).fields['send_at'].initial,
                         self.meeting.datetime - timezone.timedelta(hours=32))

    def test_the_form_asks_for_24_hours_only_of_a_type_that_needs_them(self):
        from meetings.forms import AnnounceSendForm
        self.assertIn('24 hours', AnnounceSendForm(self.meeting).fields['send_at'].help_text)
        self.gbm.notice_hours = None
        self.assertEqual(AnnounceSendForm(self.meeting).fields['send_at'].help_text, 'Only used by the Schedule button.')

    def test_a_type_that_asks_for_72_hours_is_held_to_them(self):
        from meetings import notices
        from meetings.forms import AnnounceSendForm
        self.gbm.notice_hours = 72
        self.gbm.save()
        self.meeting.datetime = timezone.now() + timezone.timedelta(hours=97)
        self.meeting.save()
        field = AnnounceSendForm(self.meeting).fields['send_at']
        self.assertEqual(field.initial, self.meeting.datetime - timezone.timedelta(hours=80))
        self.assertIn('72 hours', field.help_text)
        self.assertEqual(self.run_jobs()[1], '')  # an hour early for the reminder, a day before it is due
        self.meeting.datetime -= timezone.timedelta(hours=2)
        self.meeting.save()
        self.run_jobs()
        self.assertIn('72 hours', mail.outbox[0].body)
        self.assertFalse(notices.is_late(self.meeting, self.meeting.datetime - timezone.timedelta(hours=73)))
        self.assertContains(self.post(when=self.meeting.datetime - timezone.timedelta(hours=71)), '72 hours')

    def test_a_notice_someone_else_reworded_is_not_sent_from_an_older_page(self):
        self.post()
        notice = models.MeetingAnnounce.objects.get()
        opened = self.client.get(reverse('meetings:email-edit', args=[self.meeting.pk, notice.pk])).context['form'].opened_with
        models.MeetingAnnounce.objects.update(message='The room changed.')
        page = self.post('save', notice=notice, opened=opened)
        self.assertContains(page, 'Not saved yet.', status_code=409)
        notice.refresh_from_db()
        self.assertEqual((notice.message, notice.send_at is None, mail.outbox), ('The room changed.', False, []))
        self.post('save', notice=notice, opened=page.context['form'].opened_with)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_scheduled_notice_waits_then_goes_once(self):
        self.post()
        notice = models.MeetingAnnounce.objects.get()
        self.assertIsNotNone(notice.send_at)
        self.assertEqual(mail.outbox, [])
        self.assertContains(self.client.get(reverse('meetings:detail', args=[self.meeting.pk])), 'Scheduled')

        models.MeetingAnnounce.objects.update(send_at=timezone.now() - timezone.timedelta(minutes=1))
        self.assertEqual(self.run_jobs()[0], '1 notice sent.')
        self.assertEqual(self.run_jobs()[0], '')
        self.assertEqual([m.subject for m in mail.outbox], ['GBM'])
        self.assertTrue(models.AnnounceSend.objects.get(announce=notice).sent_success)
        self.assertIsNone(models.MeetingAnnounce.objects.get().send_at)

    def test_a_notice_whose_meeting_has_started_is_not_sent_and_the_secretary_is_told(self):
        self.post()
        notice = models.MeetingAnnounce.objects.get()
        past = timezone.now() - timezone.timedelta(hours=1)
        models.Meeting.objects.filter(pk=self.meeting.pk).update(datetime=past)
        models.MeetingAnnounce.objects.update(send_at=past - timezone.timedelta(days=1))
        self.assertEqual(self.run_jobs()[0], '')
        self.meeting.refresh_from_db()
        self.assertEqual([m.subject for m in mail.outbox], ['Not sent: a notice for %s' % self.meeting.name])
        self.assertFalse(models.AnnounceSend.objects.get(announce=notice).sent_success)
        self.assertIsNone(models.MeetingAnnounce.objects.get().send_at)
        self.run_jobs()
        self.assertEqual(len(mail.outbox), 1)  # given up on, not tried again

    def test_moving_a_meeting_warns_of_a_notice_still_waiting(self):
        # At noon, so its end time can't cross midnight whenever the test runs
        models.Meeting.objects.filter(pk=self.meeting.pk).update(
            datetime=timezone.localtime(self.meeting.datetime).replace(hour=12, minute=0))
        self.meeting.refresh_from_db()
        self.post()
        notice = models.MeetingAnnounce.objects.get()
        self.user.user_permissions.add(Permission.objects.get(codename='edit_mtg'))
        page = self.client.get(reverse('meetings:edit', args=[self.meeting.pk]))
        data = {name: value for name, value in page.context['form'].initial.items() if value is not None}
        moved = timezone.localtime(self.meeting.datetime + timezone.timedelta(days=1))
        data.update(meeting_type=self.gbm.pk, date=moved.strftime('%Y-%m-%d'))
        response = self.client.post(reverse('meetings:edit', args=[self.meeting.pk]), data, follow=True)
        self.assertContains(response, 'still scheduled, written for the old day and time. <a href="%s">'
                            % reverse('meetings:email-edit', args=[self.meeting.pk, notice.pk]))

    def test_only_those_who_may_send_a_notice_are_offered_to(self):
        page = reverse('meetings:detail', args=[self.meeting.pk])
        self.assertContains(self.client.get(page), 'Write crew list')  # before any email too
        self.post()
        edit = reverse('meetings:email-edit', args=[self.meeting.pk, models.MeetingAnnounce.objects.get().pk])
        for wanted in ('Write meeting notice', edit):
            self.assertContains(self.client.get(page), wanted)
        self.assertContains(self.client.get(page), 'Meeting notice · %s' % models.MeetingAnnounce.objects.get().subject)
        self.user.user_permissions.remove(Permission.objects.get(codename='send_mtg_notice'))
        for wanted in ('Write meeting notice', edit):
            self.assertNotContains(self.client.get(page), wanted)

    def test_a_crew_chief_on_the_events_tab_is_linked_only_to_a_profile_that_opens(self):
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_mtg_attendance', 'view_events', 'view_member')))
        member, former = UserFactory.create(), UserFactory.create()
        member.groups.add(Group.objects.get_or_create(name='Active')[0])
        event = Event2019Factory.create(event_name='Gala', state='confirmed', datetime_start=self.meeting.datetime,
                                        datetime_end=self.meeting.datetime + datetime.timedelta(hours=1))
        for person in (member, former):
            LeadFactory.create(event=event, crew_chief=person)
        page = self.client.get(reverse('meetings:detail', args=[self.meeting.pk]))
        self.assertContains(page, str(former))
        self.assertContains(page, reverse('accounts:detail', args=[member.pk]))
        self.assertNotContains(page, reverse('accounts:detail', args=[former.pk]))

    def test_the_events_tab_folds_a_description_from_a_button_so_the_rows_links_work(self):
        self.kept.description = 'Bring gloves.'
        self.kept.save()
        page = self.client.get(reverse('meetings:detail', args=[self.meeting.pk]))
        self.assertContains(page, '<button class="btn btn-link" type="button" data-bs-toggle="collapse"', count=1)
        self.assertNotContains(page, '<tr data-bs-toggle')

    def test_both_weeks_of_the_events_tab_run_in_date_order(self):
        from events.tests.generators import Event2019Factory
        for start in (2, 9, 10):  # days after the meeting
            Event2019Factory.create(event_name='Day %d' % start, approved=True,
                                    datetime_start=self.meeting.datetime + timezone.timedelta(days=start),
                                    datetime_end=self.meeting.datetime + timezone.timedelta(days=start, hours=2))
        page = self.client.get(reverse('meetings:detail', args=[self.meeting.pk]))
        self.assertEqual([e.event_name for e in page.context['events']], ['Spring Show', 'Day 2'])
        self.assertEqual([e.event_name for e in page.context['future']], ['Day 9', 'Day 10'])

    def test_it_goes_with_the_events_that_were_ticked(self):
        from events.tests.generators import Event2019Factory
        self.post()
        models.MeetingAnnounce.objects.update(send_at=timezone.now() - timezone.timedelta(minutes=1))
        Event2019Factory.create(event_name="Late Addition", approved=True,
                                datetime_start=self.meeting.datetime + timezone.timedelta(days=2),
                                datetime_end=self.meeting.datetime + timezone.timedelta(days=2, hours=1))
        self.run_jobs()
        self.assertEqual(list(models.MeetingAnnounce.objects.get().events.all()), [self.kept])
        self.assertIn('Spring Show', mail.outbox[0].body)
        self.assertNotIn('Late Addition', mail.outbox[0].body)

    def test_a_crew_list_can_wait_too(self):
        day, time = timezone.localtime(timezone.now() + timezone.timedelta(hours=1)).strftime('%Y-%m-%d %H:%M').split()
        self.client.post(reverse('meetings:cc-email', args=[self.meeting.pk]), {
            'events': [], 'no_events': 'on', 'addtl_message': 'Crew list.', 'email_to': self.recipient.pk, 'schedule': 'x',
            'send_at_0': day, 'send_at_1': time})
        self.assertEqual(mail.outbox, [])
        row = 'Crew list <span class="lnl-tag lnl-tag-warn">Scheduled</span>'  # the row says which email it is
        self.assertContains(self.client.get(reverse('meetings:detail', args=[self.meeting.pk])), row)
        models.CCNoticeSend.objects.update(send_at=timezone.now())
        self.run_jobs()
        cc = models.CCNoticeSend.objects.get()
        self.assertTrue(cc.sent_success)
        self.assertIsNone(cc.send_at)
        self.assertEqual(len(mail.outbox), 1)

    def test_edit_and_cancel_only_while_it_waits(self):
        self.post()
        notice = models.MeetingAnnounce.objects.get()
        self.post(notice=notice, subject='GBM, new room')
        self.assertEqual(models.MeetingAnnounce.objects.get().subject, 'GBM, new room')
        self.client.post(reverse('meetings:email-cancel', args=[self.meeting.pk, 'notice', notice.pk]))
        self.assertFalse(models.MeetingAnnounce.objects.exists())

        self.post(button='save')
        sent = models.MeetingAnnounce.objects.get()
        self.assertEqual(len(mail.outbox), 1)
        self.assertOk(self.client.get(reverse('meetings:email-edit', args=[self.meeting.pk, sent.pk])), 404)
        self.assertOk(self.client.post(reverse('meetings:email-cancel', args=[self.meeting.pk, 'notice', sent.pk])), 404)

    def test_a_waiting_notice_goes_once_whether_its_page_or_the_job_sends_it(self):
        from unittest import mock
        from meetings.forms import AnnounceSendForm
        self.post()
        notice = models.MeetingAnnounce.objects.get()
        # Send now from its page: the job then finds nothing to send
        self.post(button='save', notice=notice)
        self.assertEqual(([m.subject for m in mail.outbox], self.run_jobs()[0]), (['GBM'], ''))
        self.assertEqual(models.AnnounceSend.objects.filter(announce=notice).count(), 1)

        # The job takes a due one while its page is being sent back: the page finds it gone
        mail.outbox = []
        models.MeetingAnnounce.objects.update(send_at=timezone.now() - timezone.timedelta(minutes=1))
        checked = AnnounceSendForm.is_valid

        def the_job_runs_first(form):
            self.run_jobs()
            return checked(form)
        with mock.patch.object(AnnounceSendForm, 'is_valid', the_job_runs_first):
            self.assertOk(self.post(button='save', notice=notice), 404)
        self.assertEqual([m.subject for m in mail.outbox], ['GBM'])
        self.assertEqual(models.AnnounceSend.objects.filter(announce=notice).count(), 2)

    def test_a_notice_the_job_has_taken_is_not_canceled(self):
        from unittest import mock
        from meetings import views
        self.post()
        notice = models.MeetingAnnounce.objects.get()
        models.MeetingAnnounce.objects.update(send_at=timezone.now() - timezone.timedelta(minutes=1))
        found = views.get_object_or_404

        def the_job_runs_next(model, *args, **kwargs):
            row = found(model, *args, **kwargs)
            if model is models.MeetingAnnounce:
                self.run_jobs()
            return row
        with mock.patch.object(views, 'get_object_or_404', the_job_runs_next):
            self.assertOk(self.client.post(reverse('meetings:email-cancel', args=[self.meeting.pk, 'notice', notice.pk])), 404)
        self.assertEqual([m.subject for m in mail.outbox], ['GBM'])
        self.assertTrue(models.AnnounceSend.objects.get(announce=notice).sent_success)
        # One still waiting is canceled as before, and never sent
        self.post(subject='Second')
        waiting = models.MeetingAnnounce.objects.get(send_at__isnull=False)
        self.client.post(reverse('meetings:email-cancel', args=[self.meeting.pk, 'notice', waiting.pk]))
        self.assertFalse(models.MeetingAnnounce.objects.filter(pk=waiting.pk).exists())
        self.assertEqual((self.run_jobs()[0], len(mail.outbox)), ('', 1))

    def test_a_past_time_is_refused(self):
        response = self.post(when=timezone.now() - timezone.timedelta(hours=1))
        self.assertContains(response, 'That time has passed')
        self.assertFalse(models.MeetingAnnounce.objects.exists())

    def test_a_time_after_the_meeting_starts_is_refused(self):
        response = self.post(when=self.meeting.datetime + timezone.timedelta(days=1))
        self.assertContains(response, 'The meeting has started by then')
        self.assertFalse(models.MeetingAnnounce.objects.exists())

    def test_a_notice_the_mail_server_did_not_take_waits_to_be_tried_again(self):
        from unittest import mock
        crew = {'events': [], 'no_events': 'on', 'addtl_message': 'Crew list.', 'email_to': self.recipient.pk, 'save': 'x'}
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('down')):
            self.assertContains(self.post(button='save'), 'tried again every 15 minutes')
            response = self.client.post(reverse('meetings:cc-email', args=[self.meeting.pk]), crew, follow=True)
            self.assertContains(response, 'tried again every 15 minutes')
        self.assertIsNotNone(models.MeetingAnnounce.objects.get().send_at)
        self.assertEqual(self.run_jobs()[0], '2 notices sent.')
        self.assertEqual(len(mail.outbox), 2)
        page = self.client.get(reverse('meetings:detail', args=[self.meeting.pk]))
        self.assertNotContains(page, 'Not sent')

    def test_one_that_can_not_be_sent_once_the_meeting_started_shows_as_not_sent(self):
        from unittest import mock
        models.Meeting.objects.update(datetime=timezone.now() - timezone.timedelta(hours=1))
        crew = {'events': [], 'no_events': 'on', 'addtl_message': 'Crew list.', 'email_to': self.recipient.pk, 'save': 'x'}
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('down')):
            self.assertContains(self.post(button='save', events=[]), 'could not be sent')
            page = self.client.post(reverse('meetings:cc-email', args=[self.meeting.pk]), crew, follow=True)
        self.assertContains(page, '>Not sent</span>', count=1)
        # A crew list often goes after the meeting, so it is tried for a day
        self.assertContains(page, 'tried again every 15 minutes for a day')
        self.assertIsNotNone(models.CCNoticeSend.objects.get().send_at)
        models.CCNoticeSend.objects.update(send_at=timezone.now() - timezone.timedelta(hours=25))
        self.assertEqual(self.run_jobs()[0], '')
        self.assertIn("within a day of the time set for it", mail.outbox[0].body)
        self.assertIsNone(models.CCNoticeSend.objects.get().send_at)

    def test_a_crew_list_goes_after_its_meeting_and_asks_when_no_event_is_ticked(self):
        models.Meeting.objects.update(datetime=timezone.now() - timezone.timedelta(hours=3))
        day, time = timezone.localtime(timezone.now() + timezone.timedelta(hours=1)).strftime('%Y-%m-%d %H:%M').split()
        url = reverse('meetings:cc-email', args=[self.meeting.pk])
        self.assertNotContains(self.client.get(url), 'no_events')
        crew = {'addtl_message': 'Crew list.', 'email_to': self.recipient.pk, 'send_at_0': day, 'send_at_1': time}
        for button in ('save', 'schedule'):
            page = self.client.post(url, {**crew, button: 'x'})
            self.assertContains(page, 'No events are ticked. Tick this to send it anyway.')
            self.assertContains(page, 'name="no_events"')
        self.assertFalse(models.CCNoticeSend.objects.exists())
        self.client.post(url, {**crew, 'events': [self.kept.pk], 'schedule': 'x'})
        self.assertEqual(mail.outbox, [])
        models.CCNoticeSend.objects.update(send_at=timezone.now())
        self.assertEqual(self.run_jobs()[0], '1 notice sent.')
        self.assertIn('Spring Show', mail.outbox[0].body)

    def test_a_meeting_put_off_is_nudged_about_again(self):
        def at_noon(days):
            return (timezone.localtime() + timezone.timedelta(days=days)).replace(hour=12, minute=0, second=0, microsecond=0)
        models.Meeting.objects.update(datetime=at_noon(1), notice_nudged=True)
        self.user.user_permissions.add(Permission.objects.get(codename='edit_mtg'))
        self.client.post(reverse('meetings:edit', args=[self.meeting.pk]), {
            'meeting_type': self.gbm.pk, 'date': at_noon(30).date(), 'start': '12:00', 'end': '13:00'})
        self.meeting.refresh_from_db()
        self.assertEqual((self.meeting.datetime, self.meeting.notice_nudged), (at_noon(30), False))

    def test_late_is_a_warning_for_general_and_exec_only(self):
        late = self.meeting.datetime - timezone.timedelta(hours=20)
        self.assertContains(self.post(when=late), 'less than 24 hours')
        self.assertTrue(models.MeetingAnnounce.objects.exists())
        self.gbm.notice_hours = None
        self.gbm.save()
        self.assertNotContains(self.post(when=late), 'less than 24 hours')

    def test_the_secretary_is_nudged_once(self):
        self.meeting.datetime = timezone.now() + timezone.timedelta(hours=40)
        self.meeting.save()
        social = models.Meeting.objects.create(datetime=self.meeting.datetime,
                                               meeting_type=models.MeetingType.objects.create(name='Social'))
        self.assertEqual(self.run_jobs()[1], 'Nudged about 1 meeting.')
        self.assertEqual(self.run_jobs()[1], '')
        self.assertEqual([(m.to, m.subject) for m in mail.outbox],
                         [([ClubDetails().secretary_email], 'No notice yet for %s' % self.meeting.name)])
        self.assertFalse(models.Meeting.objects.get(pk=social.pk).notice_nudged)

    def test_no_nudge_with_a_notice_or_too_early(self):
        self.post()
        self.meeting.datetime = timezone.now() + timezone.timedelta(hours=40)
        self.meeting.save()
        far = models.Meeting.objects.create(datetime=timezone.now() + timezone.timedelta(hours=60), meeting_type=self.gbm)
        self.run_jobs()
        self.assertEqual(mail.outbox, [])
        self.assertFalse(models.Meeting.objects.get(pk=far.pk).notice_nudged)


class NoticeEventNamesTest(ViewTestCase):
    """A notice and a crew list offer each event with its day, since a film's nights share a name."""

    def test_each_event_is_offered_with_its_day(self):
        from meetings.forms import AnnounceCCSendForm, AnnounceSendForm
        meeting = models.Meeting.objects.create(datetime=timezone.make_aware(datetime.datetime(2031, 3, 5, 17)),
                                                meeting_type=models.MeetingType.objects.create(name='GBM'))
        for day in (7, 8):
            Event2019Factory.create(event_name="Film night", approved=True,
                                    datetime_start=timezone.make_aware(datetime.datetime(2031, 3, day, 20)),
                                    datetime_end=timezone.make_aware(datetime.datetime(2031, 3, day, 22)))
        for form_class in (AnnounceSendForm, AnnounceCCSendForm):
            with self.subTest(form=form_class.__name__):
                self.assertEqual([label for _, label in form_class(meeting).fields['events'].choices],
                                 ["Fri, Mar 7, 2031 \u00b7 Film night", "Sat, Mar 8, 2031 \u00b7 Film night"])


class NoticeFormDefaultsTest(ViewTestCase):
    """A new notice starts on the default list, with the events from the meeting on ticked."""

    def test_defaults(self):
        from meetings.forms import AnnounceCCSendForm, AnnounceSendForm
        meeting = models.Meeting.objects.create(datetime=timezone.now() + timezone.timedelta(days=1),
                                                meeting_type=models.MeetingType.objects.create(name='GBM'))
        news = models.TargetEmailList.objects.create(name='General Body', email='news@example.com', is_default=True)
        before = Event2019Factory.create(event_name="Before", approved=True,
                                         datetime_start=meeting.datetime - timezone.timedelta(days=2),
                                         datetime_end=meeting.datetime - timezone.timedelta(days=2, hours=-1))
        after = Event2019Factory.create(event_name="After", approved=True,
                                        datetime_start=meeting.datetime + timezone.timedelta(days=2),
                                        datetime_end=meeting.datetime + timezone.timedelta(days=2, hours=1))
        for form_class in (AnnounceSendForm, AnnounceCCSendForm):
            form = form_class(meeting)
            self.assertEqual(form.fields['email_to'].initial, news.pk)
            self.assertEqual(form.fields['events'].initial, [after.pk])
            self.assertIn(before, form.fields['events'].queryset)

    def test_the_events_offered_are_read_once(self):
        """ The boxes, the ticks and the help all come from one look at the events, on a new notice and a saved one. """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from meetings.forms import AnnounceCCSendForm, AnnounceSendForm
        meeting = models.Meeting.objects.create(datetime=timezone.now() + timezone.timedelta(days=1),
                                                meeting_type=models.MeetingType.objects.create(name='GBM'))
        news = models.TargetEmailList.objects.create(name='General Body', email='news@example.com', is_default=True)
        for days in (2, 3):
            Event2019Factory.create(event_name="Gala %d" % days, approved=True,
                                    datetime_start=meeting.datetime + timezone.timedelta(days=days),
                                    datetime_end=meeting.datetime + timezone.timedelta(days=days, hours=1))
        saved = models.MeetingAnnounce.objects.create(meeting=meeting, subject="Hi", message="x", email_to=news,
                                                      send_at=meeting.datetime - timezone.timedelta(hours=30))
        for form_class, instance in ((AnnounceSendForm, None), (AnnounceCCSendForm, None), (AnnounceSendForm, saved)):
            with self.subTest(form=form_class.__name__, saved=instance is not None):
                with CaptureQueriesContext(connection) as queries:
                    page = str(form_class(meeting, instance=instance)['events'])
                self.assertEqual(page.count('Gala'), 2)
                self.assertEqual(len([q for q in queries if 'FROM "events_event2019"' in q['sql']]), 1)
