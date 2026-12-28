"""A deactivated account counts nowhere, is offered nowhere and is told nothing, whatever groups it is still in; what it
did before still shows, and a record that names it still saves. Every name here is invented."""
import datetime
from unittest import mock

from ajax_select import registry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.test import RequestFactory
from django.urls import reverse
from django.utils import timezone

from access import jobs, lockbox, reminders, tempids
from access.models import AccessLevel, KeyRing, TempCard, TempIDRequest, TempIDSettings
from data.tests.util import ViewTestCase
from events.models import Position
from events.states import State
from events.tests.generators import Event2019Factory
from events.tests.test_stale_pages import filled
from meetings.models import Meeting, MeetingType
from members.models import Trainee, Training, TrainingType
from projection.models import PITLevel, PitInstance, PitRequest, Projectionist

from . import mdc, radios
from .membership import membership_changes
from .models import Radio

User = get_user_model()


class StillHereTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.here, self.gone = (User.objects.create(
            username=name, first_name=name.title(), last_name='Example', email='%s@example.com' % name,
            is_active=name == 'here', repeater_agreement=User.AGREED) for name in ('here', 'gone'))
        self.groups = {name: Group.objects.get_or_create(name=name)[0]
                       for name in ('Active', 'Officer', 'Associate', 'Away', 'Alumni')}
        self.join('Active')

    def join(self, *names):
        for person in (self.here, self.gone):
            person.groups.set([self.groups[name] for name in names])

    def test_no_picker_offers_them_and_one_already_picked_still_shows(self):
        request = RequestFactory().get('/')
        request.user = self.user
        self.join('Active', 'Officer', 'Associate')
        for channel in ('Users', 'Members', 'Officers', 'AssocMembers', 'Attendees'):
            lookup = registry.get(channel)
            self.assertEqual(list(lookup.get_query('example', request)), [self.here], channel)
            self.assertEqual(list(lookup.get_objects([self.gone.pk])), [self.gone], channel)

    def test_the_lists_of_who_is_in_the_club_leave_them_out_and_the_records_keep_them(self):
        for name, group, kept in (('officers', 'Officer', False), ('active', 'Active', False), ('away', 'Away', False),
                                  ('associate', 'Associate', False), ('alumni', 'Alumni', True), ('allmembers', 'Active', True)):
            self.join(group)
            page = self.client.get(reverse('accounts:' + name))
            self.assertContains(page, 'Here Example')
            (self.assertContains if kept else self.assertNotContains)(page, 'Gone Example')

    def test_the_secretary_is_told_of_nobody_deactivated(self):
        self.assertEqual(self.client.get(reverse('accounts:secretary_dashboard')).context['num_active'], 1)
        self.assertEqual(list(membership_changes()['members_to_deactivate']), [self.here])

    def test_a_meeting_counts_who_is_still_here(self):
        """Who came stays as it was; how much of the membership that is doesn't count someone who left."""
        meeting = Meeting.objects.create(meeting_type=MeetingType.objects.create(name='Example'),
                                         datetime=timezone.now() - datetime.timedelta(days=1))
        meeting.attendance.set([self.here, self.gone])
        page = self.client.get(reverse('meetings:detail', args=[meeting.pk]))
        self.assertContains(page, '1 of 1 active member came.')
        self.assertContains(page, 'Gone Example')
        listed, = self.client.get(reverse('meetings:list')).context['past']
        self.assertEqual((listed.num_attendees, listed.num_active), (2, 1))
        # The meeting still saves with them on it
        edit = reverse('meetings:edit', args=[meeting.pk])
        local = timezone.localtime(meeting.datetime)
        self.assertEqual(self.client.post(edit, {
            'meeting_type': meeting.meeting_type_id, 'date': local.date().isoformat(), 'start': local.strftime('%H:%M'),
            'end': timezone.localtime(meeting.endtime).strftime('%H:%M'), 'agenda': 'Hello',
            'attendance': '|%d|%d|' % (self.here.pk, self.gone.pk)}).status_code, 302)
        self.assertEqual((meeting.attendance.count(), Meeting.objects.get().agenda), (2, 'Hello'))

    def test_radio_ids(self):
        self.assertEqual(list(mdc.waiting_for_mdc()), [self.here])
        User.objects.filter(username__in=('here', 'gone')).update(repeater_agreement='')
        self.assertEqual(list(mdc.not_agreed()), [self.here])
        for person, number in ((self.here, 'AB01'), (self.gone, 'AB02')):
            User.objects.filter(pk=person.pk).update(mdc=number)
        self.assertEqual(list(mdc.people_with_mdc('active')), [self.here])
        self.assertCountEqual(mdc.people_with_mdc(), [self.here, self.gone])  # the ID is still theirs

    def test_no_radio_ring_or_card_goes_to_them(self):
        self.groups['Active'].permissions.add(*Permission.objects.filter(codename__in=('use_radio', 'use_keyring')))
        self.assertEqual([radios.may_hold(person) for person in (self.here, self.gone)], [True, False])
        self.assertEqual([lockbox.may_hold(person) for person in (self.here, self.gone)], [True, False])
        self.assertEqual([tempids.may_ask(person) for person in (self.here, self.gone)], [True, False])
        radio = Radio.objects.create(name='Mine', owner=self.user)
        self.assertEqual([radios.may_transfer_to(person, radio) for person in (self.here, self.gone)], [True, False])
        asked = Radio.objects.create(name='Asked', owner=self.gone, status=Radio.ASKED)
        with self.assertRaisesMessage(ValueError, 'deactivated'):
            radios.decide(asked, self.user, approve=True)
        self.assertEqual(radios.decide(asked, self.user, approve=False).status, Radio.TURNED_DOWN)

    def test_the_list_of_chiefs_with_no_temp_id_leaves_them_out(self):
        TempIDSettings.load()
        TempIDSettings.objects.update(level=AccessLevel.objects.create(name='Example level'))
        start = timezone.now() + datetime.timedelta(days=3)
        event = Event2019Factory.create(state=State.CONFIRMED, datetime_start=start,
                                        datetime_end=start + datetime.timedelta(hours=2))
        for person in (self.here, self.gone):
            Position.objects.create(event=event, person=person, tier=Position.CHIEF)
        self.assertEqual([position.person for position, _ in reminders.uncovered()], [self.here])

    def test_a_new_officer_joins_the_slack_channel_only_with_a_live_account(self):
        self.join()
        with mock.patch('accounts.views.lookup_user', return_value='U1'), mock.patch('accounts.views.user_add') as added:
            for person, calls in ((self.gone, 0), (self.here, 1)):
                url = reverse('accounts:update', args=[person.pk])
                page = {**filled(self.client.get(url)), 'groups': [self.groups['Officer'].pk]}
                self.assertEqual(self.client.post(url, page).status_code, 302)
                self.assertEqual(added.call_count, calls)

    def test_the_reminder_jobs_pass_them_by(self):
        long_ago = timezone.localdate() - datetime.timedelta(days=400)
        TempIDSettings.load()
        TempIDSettings.objects.update(card_reminder_days=1)
        for number, person in enumerate((self.here, self.gone)):
            card = TempCard.objects.create(label='Card %d' % number, state=TempCard.OUT, holder=person, since=long_ago)
            TempIDRequest.objects.create(person=person, asked_by=person, starts=long_ago, ends=long_ago, card=card)
            KeyRing.objects.create(label='Ring %d' % number, owner=person, holder=self.user, since=long_ago, remind_days=1)
        jobs.remind_physical_temp_ids()
        jobs.remind_key_rings()
        self.assertEqual([message.to for message in mail.outbox], [[self.here.email]] * 2)
        self.assertFalse(TempCard.objects.filter(holder=self.gone, reminded_on__isnull=False).exists())
        self.assertFalse(KeyRing.objects.filter(owner=self.gone, reminded_on__isnull=False).exists())

    def test_trainings_and_the_authorization_list(self):
        kind = TrainingType.objects.create(name='Example lift', authorizes_above_stage=True)
        session = Training.objects.create(training_type=kind, date=timezone.localdate(), recorded_by=self.user)
        for person in (self.here, self.gone):
            Trainee.objects.create(training=session, person=person)
        page = self.client.get(reverse('members:training:list'))
        self.assertContains(page, 'Here Example')
        self.assertNotContains(page, 'Gone Example')
        self.assertContains(self.client.get(reverse('members:training:list') + '?who=all'), 'Gone Example')
        self.assertContains(self.client.get(reverse('members:training:session', args=[session.pk])), 'Gone Example')
        page = self.client.get(reverse('members:authorization'))
        self.assertContains(page, 'Here Example')
        self.assertNotContains(page, 'Gone Example')

    def test_projectionists(self):
        level = PITLevel.objects.update_or_create(name_short='P1', defaults={'name_long': 'PIT 1', 'ordering': 1})[0]
        for person in (self.here, self.gone):
            PitInstance.objects.create(projectionist=Projectionist.objects.create(user=person), pit_level=level, valid=True,
                                       created_on=timezone.localdate())
        grid = self.client.get(reverse('projection:grid'))
        self.assertEqual([row.user for row in grid.context['current_users']], [self.here])
        self.assertContains(self.client.get(reverse('projection:list')), 'Gone Example')

    def test_an_approved_or_canceled_pit_is_not_emailed_to_them(self):
        level = PITLevel.objects.update_or_create(name_short='P1', defaults={'name_long': 'PIT 1', 'ordering': 1})[0]
        for person, emails in ((self.here, 2), (self.gone, 0)):
            mail.outbox.clear()
            asked = PitRequest.objects.create(projectionist=Projectionist.objects.create(user=person), level=level)
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse('projection:manage-request', args=[asked.pk]), {
                    'main-level': level.pk, 'main-scheduled_for_0': '2030-01-02', 'main-scheduled_for_1': '17:00',
                    'main-approved': 'on'})
                self.client.post(reverse('projection:cancel-request', args=[asked.pk]))
            self.assertEqual(len(mail.outbox), emails)


class PermissionMigrationTests(ViewTestCase):
    def test_officers_get_edit_mdc_and_a_database_with_no_officers_is_left_alone(self):
        from importlib import import_module
        from django.apps import apps
        grant = import_module('accounts.migrations.0037_officers_edit_mdc').grant
        Group.objects.filter(name='Officer').delete()
        grant(apps, None)
        self.assertFalse(Group.objects.filter(name='Officer').exists())
        officer = Group.objects.create(name='Officer')
        officer.permissions.add(Permission.objects.get(codename='view_member'))
        for _ in range(2):
            grant(apps, None)
            self.assertCountEqual(officer.permissions.values_list('codename', flat=True), ['view_member', 'edit_mdc'])
