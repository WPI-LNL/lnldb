"""Records two people can have open at once: a meeting, a profile, LNL's radios, a training and someone's access. A box one
of them didn't touch keeps what the other saved, and a save comes back only when both changed the same box. And what
Edit profile asks and says. Every name here is invented."""
import datetime

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from access.models import Access, AccessLevel, AccessReason
from data.tests.util import ViewTestCase
from events.tests.test_stale_pages import filled
from meetings.models import Meeting, MeetingType
from members.models import Trainee, Training, TrainingType

from .models import Officer, Radio

User = get_user_model()
HELD = 'Not saved yet. This changed while you had the page open.'


class TwoAtOnceTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.person = User.objects.create(username='example', first_name='Pat', last_name='Example')

    def both(self, url, row, mine, theirs, other):
        """Someone else saves ``theirs`` and ``other`` while the page is open. Changing ``mine`` and leaving ``theirs``
        keeps both; then changing the box they changed too is held back once, and goes through the second time."""
        rows = type(row).objects.filter(pk=row.pk)
        page = filled(self.client.get(url))
        rows.update(**theirs)
        name, typed = mine
        self.assertEqual(self.client.post(url, {**page, name: typed}).status_code, 302)
        row.refresh_from_db()
        self.assertEqual({key: getattr(row, key) for key in theirs}, theirs)
        self.assertEqual(getattr(row, name), typed)
        page = filled(self.client.get(url))
        rows.update(**{name: other})
        answer = self.client.post(url, {**page, name: 'Mine again'})
        self.assertContains(answer, HELD, status_code=409)
        self.assertContains(answer, other, status_code=409)
        row.refresh_from_db()
        self.assertEqual(getattr(row, name), other)
        again = filled(answer)
        self.assertEqual(again[name][0].strip(), 'Mine again')
        self.assertEqual(self.client.post(url, again).status_code, 302)
        row.refresh_from_db()
        self.assertEqual(getattr(row, name), 'Mine again')

    def test_a_meeting(self):
        noon = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0) - datetime.timedelta(days=2)
        meeting = Meeting.objects.create(meeting_type=MeetingType.objects.create(name='Example'), datetime=noon)
        url = reverse('meetings:edit', args=[meeting.pk])
        self.both(url, meeting, ('minutes', 'Mine'), {'agenda': 'Theirs', 'minutes_private': 'Closed'}, 'Their minutes')
        # Someone else taking attendance meanwhile
        page = filled(self.client.get(url))
        meeting.attendance.add(self.person)
        self.assertEqual(self.client.post(url, {**page, 'minutes': 'More'}).status_code, 302)
        self.assertEqual(list(meeting.attendance.all()), [self.person])

    def test_a_meeting_held_back_keeps_the_tick_and_says_the_files_are_not_added(self):
        first, second, third = (MeetingType.objects.create(name=name) for name in ('Example', 'Other', 'Third'))
        meeting = Meeting.objects.create(meeting_type=first, datetime=timezone.now() + datetime.timedelta(days=3))
        url = reverse('meetings:edit', args=[meeting.pk])
        page = filled(self.client.get(url))
        meeting.meeting_type = third
        meeting.save()
        answer = self.client.post(url, {**page, 'meeting_type': second.pk, 'tell_types': 'on',
                                        'attachments': SimpleUploadedFile('agenda.txt', b'Hello')})
        self.assertContains(answer, HELD, status_code=409)
        self.assertContains(answer, 'Choose them again', status_code=409)
        self.assertFalse(meeting.attachments.exists())
        again = filled(answer)
        self.assertEqual((again['meeting_type'], again['tell_types']), ([str(second.pk)], ['on']))

    def test_a_profile(self):
        self.both(reverse('accounts:update', args=[self.person.pk]), self.person, ('nickname', 'Mine'),
                  {'phone': '(555) 555-0100', 'addr': 'Theirs'}, 'Theirs')
        url = reverse('accounts:update', args=[self.person.pk])
        page = filled(self.client.get(url))
        self.person.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.assertEqual(self.client.post(url, {**page, 'nickname': 'Pip'}).status_code, 302)
        self.assertEqual(self.person.groups.count(), 1)

    def test_a_training_and_one_persons_record(self):
        session = Training.objects.create(training_type=TrainingType.objects.create(name='Example', external=True),
                                          recorded_by=self.user,
                                          date=timezone.localdate())
        record = Trainee.objects.create(training=session, person=self.person)
        expiry = timezone.localdate() + datetime.timedelta(days=90)
        self.both(reverse('members:training:session-edit', args=[session.pk]), session, ('notes', 'Mine'),
                  {'expiration_date': expiry}, 'Their notes')
        self.both(reverse('members:training:trainee-edit', args=[record.pk]), record, ('notes', 'Mine'),
                  {'expiration_date': expiry}, 'Their notes')

    def test_a_training_held_back_keeps_record_anyway(self):
        session = Training.objects.create(training_type=TrainingType.objects.create(name='Example'), trainer=self.person,
                                          recorded_by=self.user, date=timezone.localdate())
        url = reverse('members:training:session-edit', args=[session.pk])
        page = filled(self.client.post(url, {**filled(self.client.get(url)), 'notes': 'Mine'}))
        Training.objects.update(notes='Theirs')
        answer = self.client.post(url, {**page, 'record_anyway': 'on'})
        self.assertContains(answer, HELD, status_code=409)
        self.assertEqual(self.client.post(url, filled(answer)).status_code, 302)
        session.refresh_from_db()
        self.assertEqual(session.notes, 'Mine')

    def test_someones_access(self):
        access = Access.objects.create(person=self.person, level=AccessLevel.objects.create(name='Example level'),
                                       ends=timezone.localdate() + datetime.timedelta(days=9), status=Access.TO_REQUEST)
        access.reasons.add(AccessReason.objects.create(name='Example reason', ends=AccessReason.NEVER))
        self.both(reverse('access:edit', args=[access.pk]), access, ('note', 'Mine'),
                  {'ends': timezone.localdate() + datetime.timedelta(days=30)}, 'Their note')

    def test_the_radio_table_row_by_row(self):
        one, two = (Radio.objects.create(name='Spare %s' % n, mdc='010%s' % n) for n in '12')
        url = reverse('accounts:mdc_radios')

        def page_of():
            return {name: value[0] for name, value in self.fields_of(self.client.get(url)).items()}
        page = page_of()
        Radio.objects.filter(pk=two.pk).update(notes='At the shop', checkout=True)
        self.assertEqual(self.client.post(url, {**page, 'radios-0-notes': 'Mine'}).status_code, 302)
        self.assertEqual(sorted(Radio.objects.values_list('name', 'notes', 'checkout')),
                         [('Spare 1', 'Mine', one.checkout), ('Spare 2', 'At the shop', True)])
        page = page_of()
        Radio.objects.filter(pk=two.pk).update(notes='Mended')
        answer = self.client.post(url, {**page, 'radios-1-notes': 'Lost'})
        self.assertContains(answer, 'Changed while you had the page open. It is now: Mended.')
        self.assertEqual(Radio.objects.get(pk=two.pk).notes, 'Mended')
        again = {name: value[0] for name, value in self.fields_of(answer).items()}
        self.assertEqual(self.client.post(url, again).status_code, 302)
        self.assertEqual(Radio.objects.get(pk=two.pk).notes, 'Lost')

    @staticmethod
    def fields_of(page):
        from lxml import html
        form = next(form for form in html.fromstring(page.content).forms if 'radios-TOTAL_FORMS' in form.fields)
        for template in form.xpath('.//template'):  # outside the document, so a browser doesn't send it
            template.getparent().remove(template)
        sent = {}
        for name, value in form.form_values():
            sent.setdefault(name, []).append(value)
        return sent


class EditProfileTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.person = User.objects.create(username='example', first_name='Pat', last_name='Example')
        self.url = reverse('accounts:update', args=[self.person.pk])

    def test_a_first_name_is_asked_for_and_the_page_keeps_the_saved_name(self):
        page = filled(self.client.get(self.url))
        answer = self.client.post(self.url, {**page, 'first_name': '', 'last_name': 'Unsaved'})
        self.assertIn('first_name', answer.context['form'].errors)
        self.assertContains(answer, "The profile isn't saved yet.")
        self.assertContains(answer, '1 box needs fixing')
        self.assertContains(answer, '&larr; Pat Example')
        self.assertNotContains(answer, '&larr; Unsaved')

    def test_whoever_may_not_change_the_name_is_not_asked_for_one(self):
        """The Repeater Manager still gives a radio ID to an account with no first name."""
        from django.contrib.auth.models import Permission
        User.objects.filter(pk=self.user.pk).update(is_superuser=False)
        self.user.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.person.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=['edit_mdc', 'view_member', 'view_user']))
        User.objects.filter(pk=self.person.pk).update(first_name='')
        page = filled(self.client.get(self.url))
        self.assertNotIn('first_name', page)
        self.assertEqual(self.client.post(self.url, {**page, 'mdc': 'AB12'}).status_code, 302)
        self.person.refresh_from_db()
        self.assertEqual(self.person.mdc, 'AB12')

    def test_an_officer_title_without_the_group_saves_with_a_warning(self):
        officer = Group.objects.get_or_create(name='Officer')[0]
        Group.objects.get_or_create(name='Associate')
        position = Officer.objects.create(title='Example Officer')
        page = filled(self.client.get(self.url))
        answer = self.client.post(self.url, {**page, 'title': position.pk}, follow=True)
        position.refresh_from_db()
        self.assertEqual(position.user, self.person)
        self.assertContains(answer, 'in the Officer group')
        position.vacate()
        page = filled(self.client.get(self.url))
        answer = self.client.post(self.url, {**page, 'title': position.pk, 'groups': [officer.pk]}, follow=True)
        self.assertNotContains(answer, 'in the Officer group')

    def test_a_deactivated_account_gets_no_welcome(self):
        from django.core import mail
        Group.objects.get_or_create(name='Officer')
        groups = [Group.objects.get_or_create(name='Associate')[0].pk]
        for active, emails in ((False, 0), (True, 1)):
            person = User.objects.create(username='new%d' % emails, first_name='Sam', last_name='Example',
                                         email='sam@example.com', is_active=active)
            url = reverse('accounts:update', args=[person.pk])
            self.assertEqual(self.client.post(url, {**filled(self.client.get(url)), 'groups': groups}).status_code, 302)
            self.assertEqual(len(mail.outbox), emails)
