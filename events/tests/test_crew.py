"""Crew: positions and who may have them, sign-ups, checking in and out, forgotten check-outs, and hours."""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserPreferences
from data.jobs import SomeFailed
from data.models import ClubDetails
from data.tests.util import ViewTestCase
from events import (checkin, crew, edits, groups, home, interest, jobs, reminders, reports, surveys, tell,
                    workflow)
from events.models import (BaseEvent, Category, CrewAttendanceRecord, CrewSignup, EventGroup, EventKind, EventOccurrence,
                           Hours, Position)
from events.states import State
from events.lists import needs_chief
from events.notices import tell_crew
from events.workflow import Refused
from members.models import Trainee, Training, TrainingType

from .generators import (crew_row, LeadFactory, Event2019Factory, LocationFactory, OrgFactory, ServiceFactory,
                         ServiceInstanceFactory, UserFactory)
from .util import DAY, person

HOUR = datetime.timedelta(hours=1)


def on_now(**values):
    now = timezone.now()
    return Event2019Factory.create(**{'event_name': 'Spring Gala', 'state': State.CONFIRMED,
                                      'datetime_start': now - 3 * HOUR, 'datetime_end': now + 2 * HOUR, **values})


class Categories:
    """Lighting and Sound, the departments the tests' roles are in (``generators.ROLE_DEPARTMENTS``)."""

    def setUp(self):
        super().setUp()
        self.lighting = Category.objects.create(name='Lighting', order=10)
        self.sound = Category.objects.create(name='Sound', order=20)

    def book(self, event, category):
        return ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=category))


class DeactivatedTests(Categories, TestCase):
    """A deactivated account counts nowhere in what is to come: not as an event's chief, and nobody is told through it. It
    stays on the event."""

    def setUp(self):
        super().setUp()
        self.gone = person(email='gone@example.com')
        self.gone.groups.add(Group.objects.get_or_create(name='Active')[0])
        UserPreferences.objects.update_or_create(user=self.gone, defaults={'cc_add_subscriptions': ['email']})
        self.event = Event2019Factory.create(
            event_name='Spring Gala', state=State.CONFIRMED, datetime_start=timezone.now() + 48 * HOUR,
            datetime_end=timezone.now() + 50 * HOUR)
        self.book(self.event, self.sound)

    def leave(self):
        self.gone.is_active = False
        self.gone.save()
        self.event = BaseEvent.objects.get(pk=self.event.pk)

    def told(self, tell_them):
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            tell_them()
        return sorted(address for message in mail.outbox for address in message.recipients())

    def test_the_event_needs_a_chief_again(self):
        crew_row(event=self.event, tier='chief', person=self.gone, departments=[self.sound])
        self.assertTrue(crew.may_be_chief(self.gone))
        self.assertEqual((crew.chief_gaps(self.event), interest.missing_chiefs(self.event)), ([], []))
        self.assertFalse(needs_chief(BaseEvent.objects.all()).exists())
        self.leave()
        self.assertFalse(crew.may_be_chief(self.gone))
        self.assertEqual(crew.who_may_be_chief([self.gone.pk]), set())
        self.assertEqual((crew.chief_gaps(self.event), interest.missing_chiefs(self.event)),
                         (['no crew chief'], [self.sound]))
        self.assertEqual(needs_chief(BaseEvent.objects.all()).get().num_ccs, 0)
        self.assertEqual([row.person for row in self.event.chiefs], [self.gone])
        # Someone else in another department covers only theirs
        crew_row(event=self.event, tier='chief', person=person(), departments=[self.lighting])
        self.assertEqual(crew.chief_gaps(self.event), ['no Sound chief'])
        self.assertEqual(needs_chief(BaseEvent.objects.all()).get().num_ccs, 1)
        crew_row(event=self.event, tier='chief', person=person(), departments=[self.sound])
        self.assertFalse(needs_chief(BaseEvent.objects.all()).exists())

    def test_with_nothing_booked_the_missing_chief_is_still_offered(self):
        self.event.serviceinstance_set.all().delete()
        crew_row(event=self.event, tier='chief', person=self.gone, departments=[self.sound])
        self.leave()
        self.assertEqual(interest.missing_chiefs(self.event), [self.sound])
        self.assertTrue(needs_chief(BaseEvent.objects.all()).exists())

    def test_nobody_is_told_through_it(self):
        for told in (['gone@example.com'], []):
            self.event.positions.all().delete()
            self.assertEqual(self.told(lambda: crew_row(event=self.event, tier='chief', person=self.gone)), told)
            self.assertEqual(self.told(lambda: tell_crew(self.event, 'Moved', 'To Friday')), told)
            self.assertEqual(self.told(lambda: tell.tell_always([self.gone], 'Card', 'Bring it back')), told)
            self.assertEqual(self.told(lambda: tell.tell_now({self.gone: ['email']}, 'Card', 'Bring it back')), told)
            self.assertEqual(self.told(lambda: edits.tell_of_files(self.event, person())), told)
            prefs = self.gone.preferences
            prefs.event_edited_field_subscriptions, prefs.event_edited_notification_methods = ['location'], 'email'
            prefs.save()
            self.assertEqual([address for address in self.told(lambda: edits.tell_of_edit(
                self.event, person(), ['location'], False, ['Location'])) if address == 'gone@example.com'], told)
            if told:
                self.leave()

    def test_a_client_in_no_group_is_still_told(self):
        client = person(email='client@example.com')
        self.assertEqual(self.told(lambda: tell.tell_always([client], 'Card', 'Bring it back')), ['client@example.com'])

    def test_it_owes_nothing_to_be_reminded_of(self):
        event = Event2019Factory.create(state=State.HAPPENED, datetime_start=timezone.now() - 26 * HOUR,
                                        datetime_end=timezone.now() - 24 * HOUR)
        crew_row(event=event, tier='chief', person=self.gone)
        since = timezone.localdate() - datetime.timedelta(days=5)
        self.assertEqual(len(jobs._owed(since)), 1)
        self.assertEqual([row['person'] for row in reports.shame()], [self.gone])
        self.leave()
        self.assertEqual(len(jobs._owed(since)), 0)
        self.assertEqual(reports.shame(), [])
        with self.assertRaises(reminders.Unreachable):
            reminders.remind(self.gone, event=event)

    def test_its_client_gets_no_survey(self):
        event = Event2019Factory.create(state=State.HAPPENED, contact=self.gone, datetime_start=timezone.now() - 26 * HOUR,
                                        datetime_end=timezone.now() - 24 * HOUR)
        self.assertEqual((surveys.due().count(), surveys.plan(event)), (1, 'Will be sent'))
        self.leave()
        self.assertEqual(surveys.due().count(), 0)
        self.assertIn('deactivated', surveys.plan(BaseEvent.objects.get(pk=event.pk)))

    def test_home_lists_neither_its_missing_details_nor_its_training(self):
        kind = TrainingType.objects.create(name='Lift')
        training = Training.objects.create(training_type=kind, date=timezone.localdate(), recorded_by=self.gone)
        Trainee.objects.create(training=training, person=self.gone,
                               expiration_date=timezone.localdate() + datetime.timedelta(days=5))
        get_user_model().objects.filter(pk=self.gone.pk).update(student_id=None)

        def rows():
            return len(home._trainings_expiring(timezone.now())), len(home._members_missing_details())
        self.assertEqual(rows(), (1, 1))
        self.leave()
        self.assertEqual(rows(), (0, 0))


class PositionTests(Categories, TestCase):
    def setUp(self):
        super().setUp()
        self.event = on_now()

    def test_the_events_chiefs(self):
        first, second = person(), person()
        position = crew_row(event=self.event, tier='chief', departments=[self.lighting])
        crew_row(event=self.event, roles=['A1'], person=person())
        self.assertEqual(self.event.chiefs, [])
        for someone in (first, second):
            position.person = someone
            position.save()
            self.assertEqual([chief.person for chief in self.event.chiefs], [someone])
            self.assertTrue(someone.has_perm('events.assign_positions', self.event))
        first = type(first).objects.get(pk=first.pk)  # an account remembers its answers for the length of a request
        self.assertFalse(first.has_perm('events.assign_positions', self.event))

    def test_assigned_crew_see_the_event_and_are_not_in_charge(self):
        chief, engineer = person(), person()
        self.event.set_visibility('involved')
        self.event.save()
        crew_row(event=self.event, tier='chief', person=chief, departments=[self.lighting])
        crew_row(event=self.event, roles=['A1'], person=engineer)
        self.assertTrue(engineer.has_perm('events.view_hidden_event', self.event))
        self.assertFalse(chief.has_perm('events.adjust_event_charges', self.event))
        for permission in ('events.assign_positions', 'events.edit_event_hours'):
            self.assertTrue(chief.has_perm(permission, self.event))
            self.assertFalse(engineer.has_perm(permission, self.event))
        self.assertEqual([c.person for c in self.event.crew_needing_reports], [chief])

    def test_every_chief_owes_a_report_and_leading_changes_nothing(self):
        lead, other = person(), person()
        crew_row(event=self.event, tier='chief', person=lead, leads=[self.lighting])
        crew_row(event=self.event, tier='chief', person=other, departments=[self.sound])
        self.assertCountEqual([c.person for c in self.event.crew_needing_reports], [lead, other])
        for someone in (lead, other):
            self.assertTrue(someone.has_perm('events.assign_positions', self.event))

    def test_needs_a_chief_in_every_booked_department(self):
        def short():
            return needs_chief(BaseEvent.objects.all()).filter(pk=self.event.pk).exists(), crew.chief_gaps(self.event)
        for category in (self.lighting, self.sound):
            self.book(self.event, category)
        self.assertEqual(short(), (True, ['no crew chief']))
        chief = crew_row(event=self.event, tier='chief', person=person(), departments=[self.lighting])
        self.assertEqual(short(), (True, ['no Sound chief']))
        crew_row(event=self.event, roles=['A1'], person=person())  # assigned crew don't stand in for a chief
        self.assertEqual(short(), (True, ['no Sound chief']))
        chief.areas.create(category=self.sound)
        self.assertEqual(short(), (False, []))
        crew_row(event=self.event, roles=['A2'])  # a wanted assigned crew row is not a missing chief
        self.assertEqual(short(), (False, []))
        crew_row(event=self.event, tier='chief', departments=[self.sound])
        self.assertEqual(short(), (True, ['a crew chief still wanted']))

    def test_lead_is_a_label_with_a_warning_for_two(self):
        one = crew_row(event=self.event, tier='chief', person=person(), leads=[self.lighting])
        self.assertEqual(one.lead_label, 'Lighting lead')
        self.assertEqual(one.departments, 'Lighting (lead)')
        self.assertEqual(crew.double_leads(list(self.event.positions.all())), [])
        crew_row(event=self.event, tier='chief', person=person(), leads=[self.lighting])
        self.assertEqual(crew.double_leads(list(self.event.positions.all())),
                         ['Lighting has 2 leads. There is usually one.'])

    def test_only_members_alumni_and_officers_can_be_chiefs(self):
        someone = person()
        self.assertFalse(crew.may_be_chief(someone))
        for name in ('Active', 'Alumni', 'Officer'):
            group = Group.objects.create(name=name)
            group.user_set.add(someone)
            self.assertTrue(crew.may_be_chief(someone))
            group.user_set.remove(someone)

    def test_called_to_two_places_at_once(self):
        start = self.event.datetime_start
        here = self.event.occurrences.create(name='Sound check', start=start, end=start + HOUR)
        there = self.event.occurrences.create(name='Load-in', start=start, end=start + HOUR,
                                              location=LocationFactory.create())
        later = self.event.occurrences.create(name='Strike', start=start + 2 * HOUR, end=start + 3 * HOUR,
                                              location=there.location)
        both = crew_row(event=self.event, roles=['LD', 'A1'], person=person())
        both.occurrences.add(here, later)
        self.assertEqual(crew.clashes(self.event.positions.all()), [])
        both.occurrences.add(there)
        self.assertEqual(len(crew.clashes(self.event.positions.all())), 1)

    def test_telling_a_crew_chief(self):
        mail.outbox = []
        chief = person(email='cc@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            crew_row(event=self.event, tier='chief', person=chief, leads=[self.lighting])
        self.assertEqual([(m.to, m.subject) for m in mail.outbox], [(['cc@example.com'], "You're a crew chief")])
        self.assertEqual(mail.outbox[0].attachments, [])  # the calendar invite comes on its own
        self.assertIn('in charge of Lighting (lead)', mail.outbox[0].body)
        chief.preferences.cc_add_subscriptions = []
        chief.preferences.save()
        with self.captureOnCommitCallbacks(execute=True):
            crew_row(event=on_now(), tier='chief', person=chief)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_mail_server_that_is_down_does_not_stop_anyone_being_assigned(self):
        with mock.patch('emails.generators.CcAddEmailGenerator.send', side_effect=OSError('unreachable')):
            with self.assertLogs('django', 'ERROR'), self.captureOnCommitCallbacks(execute=True):
                crew_row(event=self.event, tier='chief', person=person(email='cc@example.com'))
        self.assertEqual(len(self.event.chiefs), 1)

    def test_assigned_crew_are_told_too(self):
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            position = crew_row(event=self.event, roles=['A1'], person=person(email='a1@example.com'))
        self.assertEqual([(m.to, m.subject) for m in mail.outbox], [(['a1@example.com'], "You're on the crew: A1")])
        self.assertNotIn('crew chief report', mail.outbox[0].body)
        position.call_time = self.event.datetime_start
        with self.captureOnCommitCallbacks(execute=True):
            position.save()
        self.assertEqual(len(mail.outbox), 1)

    def test_everyone_expected_hears_the_event_is_off(self):
        crew_row(event=self.event, tier='chief', person=person(email='Cr@example.com'))
        crew_row(event=self.event, roles=['A1'], person=person(email='A1@example.com'))
        CrewSignup.objects.create(event=self.event, person=person(email='helper@example.com'))
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            tell_crew(self.event, 'Off', 'It is off.')
        self.assertEqual(mail.outbox[0].bcc, ['A1@example.com', 'Cr@example.com', 'helper@example.com'])

    def test_turnout_says_who_came_who_is_awaited_and_who_missed(self):
        chief, engineer, helper, stranger, absent = person(), person(), person(), person(), person()
        crew_row(event=self.event, tier='chief', person=chief)
        crew_row(event=self.event, roles=['A1'], person=engineer, call_time=None)  # a call time is optional
        CrewSignup.objects.create(event=self.event, person=helper)
        CrewSignup.objects.create(event=self.event, person=absent)
        crew.check_in(chief, self.event)
        crew.check_in(stranger, self.event)
        crew.file_hours(self.event, helper, self.lighting, 3)
        came = {row.person: (row.who, row.state) for row in crew.turnout(self.event)}
        self.assertEqual(came, {chief: ('chief', 'here'), engineer: ('assigned', 'waiting'), helper: ('stagehand', 'done'),
                                absent: ('stagehand', 'waiting'), stranger: ('walk-up', 'here')})
        later = checkin.closes_at(self.event) + HOUR
        self.assertEqual({row.person: row.state for row in crew.turnout(self.event, later)}[absent], 'missed')


class GroupPositionTests(Categories, TestCase):
    def setUp(self):
        super().setUp()
        self.user = UserFactory.create()
        self.group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        self.shows = [on_now(event_name='Show %d' % number) for number in (1, 2)]

    def people(self):
        return [[p.person for p in event.positions.all()] for event in self.shows]

    def test_copied_to_events_that_can_then_differ(self):
        designer, other = person(), person()
        groups.join(self.shows[0], self.group, self.user)
        position = crew_row(group=self.group, roles=['LD'], person=designer)
        crew.save_group_position(position, new=True)
        groups.join(self.shows[1], self.group, self.user)
        groups.join(self.shows[1], self.group, self.user)  # joining twice copies once
        self.assertEqual(self.people(), [[designer], [designer]])
        self.assertEqual([event.positions.get().departments for event in self.shows], ['Lighting', 'Lighting'])

        changed = self.shows[1].positions.get()
        changed.person = other
        changed.save()
        third = person()
        position.person = third
        position.save()
        crew.save_group_position(position, old_person=designer)
        self.assertEqual(self.people(), [[third], [other]])

    def test_someone_already_in_the_department_keeps_their_own_row(self):
        designer = person()
        own = crew_row(event=self.shows[0], roles=['Spot op'], departments=[self.lighting], person=designer)
        groups.join(self.shows[0], self.group, self.user)
        crew.save_group_position(crew_row(group=self.group, roles=['LD'], person=designer), new=True)
        self.assertEqual(list(self.shows[0].positions.all()), [own])
        # In another department, the group's row is copied as a second row of theirs.
        crew.save_group_position(crew_row(group=self.group, roles=['A1'], person=designer), new=True)
        self.assertEqual(sorted(position.job for position in self.shows[0].positions.all()), ['A1', 'Spot op'])

    def test_the_old_chief_goes_where_the_new_one_is_already(self):
        old, new = person(), person()
        position = crew_row(group=self.group, tier='chief', departments=[self.lighting], person=old)
        for event in self.shows:
            groups.join(event, self.group, self.user)
        own = crew_row(event=self.shows[0], departments=[self.lighting], person=new)
        position.person = new
        position.save()
        crew.save_group_position(position, old_person=old)
        self.assertEqual(list(self.shows[0].positions.all()), [own])
        self.assertEqual(self.people()[1], [new])

    def test_a_closed_event_keeps_who_it_had(self):
        designer, other = person(), person()
        position = crew_row(group=self.group, roles=['LD'], person=designer)
        for event in self.shows:
            groups.join(event, self.group, self.user)
        BaseEvent.objects.filter(pk=self.shows[0].pk).update(state=State.CLOSED)
        position.person = other
        position.save()
        crew.save_group_position(position, old_person=designer)
        self.assertEqual(self.people(), [[designer], [other]])
        crew.drop_group_position(position, old_person=other)
        self.assertEqual(self.people(), [[designer], []])

    def test_one_message_for_the_whole_group(self):
        for event in self.shows:
            groups.join(event, self.group, self.user)
        for values, words in (({'tier': 'chief'}, 'Crew chief'), ({'roles': ['LD']}, 'LD')):
            mail.outbox = []
            with self.captureOnCommitCallbacks(execute=True):
                position = crew_row(group=self.group, person=person(email='x@example.com'), **values)
                crew.save_group_position(position, new=True)
            self.assertEqual([m.subject for m in mail.outbox], ['%s for NSO' % words])
        self.assertEqual([len(event.chiefs) for event in self.shows], [1, 1])


class PositionPageTests(Categories, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = on_now()
        self.url = reverse('events:chiefs', args=[self.event.pk])
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))

    def post(self, *rows, url=None):
        prefix = 'positions'
        data = {prefix + '-TOTAL_FORMS': len(rows), prefix + '-INITIAL_FORMS': 0}
        for index, row in enumerate(rows):
            data.update({'%s-%d-%s' % (prefix, index, key): value for key, value in row.items()})
        return self.client.post(url or self.url, data)

    def test_chiefs_change_the_crew_and_others_cannot(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        LeadFactory.create(event=self.event, crew_chief=self.user, departments=[self.lighting])
        self.assertOk(self.client.get(self.url))
        engineer = person()
        self.assertEqual(self.post({'tier': 'assigned', 'role': 'A1', 'person': engineer.pk,
                                    'department': self.sound.pk}).status_code, 302)
        row = self.event.positions.get(person=engineer)
        self.assertEqual((row.job, row.departments, row.call_time), ('A1', 'Sound', None))
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'A1')
        self.assertContains(page, 'Assigned crew')

    def test_a_call_before_check_in_opens_asks_for_a_setup(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('assign_positions', 'edit_event_times')))
        call = timezone.localtime(self.event.datetime_start - 2 * HOUR)
        self.client.post(self.url, {'positions-TOTAL_FORMS': 1, 'positions-INITIAL_FORMS': 0,
                                    'positions-0-tier': 'assigned', 'positions-0-person': person().pk,
                                    'positions-0-department': self.sound.pk, 'positions-0-call_time_0': call.date(),
                                    'positions-0-call_time_1': call.strftime('%H:%M')})
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Add a Setup to the schedule from their call time')
        # The Schedule tab says so too, for an event still to come with nothing before its start
        later = on_now(datetime_start=timezone.now() + 5 * HOUR, datetime_end=timezone.now() + 8 * HOUR)
        hint = 'If they come earlier to set up, add a Setup'
        self.assertContains(self.client.get(reverse('events:detail', args=[later.pk])), hint)
        EventOccurrence.objects.create(event=later, name='Setup', start=later.datetime_start - 2 * HOUR,
                                       end=later.datetime_start)
        self.assertNotContains(self.client.get(reverse('events:detail', args=[later.pk])), hint)

    def test_a_department_is_needed_and_lead_is_for_chiefs(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        self.assertContains(self.post({'tier': 'assigned', 'person': person().pk, 'role': 'Runner'}), 'Pick a department')
        self.assertContains(self.post({'tier': 'assigned', 'person': person().pk, 'department': self.sound.pk, 'lead': 'on'}),
                            'Only a crew chief can be the lead')
        self.assertFalse(self.event.positions.exists())

    def test_the_booked_departments_come_first(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        video = Category.objects.create(name='Video', order=30)
        form = self.client.get(self.url).context['formset'].empty_form
        self.assertEqual([label for _, label in form.fields['department'].choices][1:], ['Lighting', 'Sound', 'Video'])
        self.book(self.event, self.sound)
        form = self.client.get(self.url).context['formset'].empty_form
        self.assertEqual([(group, [name for _, name in rows]) for group, rows in form.fields['department'].choices[1:]],
                         [('Booked on this event', ['Sound']), ('Other departments', ['Lighting', 'Video'])])
        # Anything can still be picked.
        self.assertEqual(self.post({'tier': 'assigned', 'person': person().pk, 'department': video.pk}).status_code, 302)
        self.assertEqual(self.event.positions.get().departments, 'Video')

    def test_one_row_per_person_and_department(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        twice = person()
        row = {'tier': 'assigned', 'person': twice.pk, 'department': self.sound.pk}
        self.assertContains(self.post(row, dict(row, role='A2')), 'is in Sound twice')
        self.assertFalse(self.event.positions.exists())
        # Two departments are two rows, and they are told once.
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(row, dict(row, department=self.lighting.pk, role='LD')).status_code, 302)
        self.assertEqual(sorted(str(row.department) for row in self.event.positions.filter(person=twice)),
                         ['Lighting', 'Sound'])
        self.assertEqual(len([message for message in mail.outbox if twice.email in message.to]), 1)

    def test_role_is_free_text(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        self.assertEqual(self.post({'tier': 'assigned', 'person': person().pk, 'department': self.sound.pk,
                                    'role': 'Wireless wrangler'}).status_code, 302)
        row = self.event.positions.get()
        self.assertEqual((row.job, str(row.department)), ('Wireless wrangler', 'Sound'))

    def test_a_new_row_starts_as_a_crew_chief(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        page = self.client.get(self.url)
        self.assertEqual(page.context['formset'].empty_form['tier'].value(), 'chief')
        self.assertNotContains(page, '<datalist')

    def test_two_leads_warn(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        Group.objects.create(name='Active').user_set.add(*[person() for _ in range(2)])
        first, second = Group.objects.get(name='Active').user_set.all()
        response = self.client.post(self.url, {
            'positions-TOTAL_FORMS': 2, 'positions-INITIAL_FORMS': 0,
            'positions-0-tier': 'chief', 'positions-0-person': first.pk, 'positions-0-department': self.sound.pk,
            'positions-0-lead': 'on',
            'positions-1-tier': 'chief', 'positions-1-person': second.pk, 'positions-1-department': self.sound.pk,
            'positions-1-lead': 'on'},
            follow=True)
        self.assertContains(response, 'Sound has 2 leads')
        self.assertEqual(self.event.positions.filter(areas__is_lead=True).count(), 2)

    def test_a_chief_who_isnt_a_member_takes_a_tick(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        outsider = person()
        row = {'tier': 'chief', 'person': outsider.pk, 'department': self.sound.pk}
        self.assertNotContains(self.client.get(self.url), 'chief_anyway')
        page = self.post(row)
        self.assertContains(page, "aren&#x27;t usually a crew chief")
        self.assertContains(page, 'name="chief_anyway"')
        self.assertFalse(self.event.positions.exists())
        data = {'positions-TOTAL_FORMS': 1, 'positions-INITIAL_FORMS': 0, 'chief_anyway': '1'}
        data.update({'positions-0-' + name: value for name, value in row.items()})
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual(self.event.positions.get().person, outsider)
        self.event.positions.all().delete()
        self.assertEqual(self.post(dict(row, tier='assigned')).status_code, 302)
        Group.objects.create(name='Alumni').user_set.add(outsider)
        self.assertEqual(self.post({'tier': 'chief', 'person': outsider.pk, 'department': self.lighting.pk}).status_code,
                         302)

    def test_an_associate_cant_be_a_chief_even_with_the_tick(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        associate = person()
        Group.objects.get_or_create(name='Associate')[0].user_set.add(associate)
        data = {'positions-TOTAL_FORMS': 1, 'positions-INITIAL_FORMS': 0, 'chief_anyway': '1',
                'positions-0-tier': 'chief', 'positions-0-person': associate.pk, 'positions-0-department': self.sound.pk}
        self.assertContains(self.client.post(self.url, data), "can&#x27;t be a crew chief until they are active")
        self.assertFalse(self.event.positions.exists())
        self.assertEqual(self.post({'tier': 'assigned', 'person': associate.pk, 'department': self.sound.pk}).status_code,
                         302)

    def test_a_chief_who_left_the_club_holds_up_nobody_else(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        former, new = person(), person()
        row = crew_row(event=self.event, tier='chief', person=former, departments=[self.lighting])
        data = {'positions-TOTAL_FORMS': 2, 'positions-INITIAL_FORMS': 1, 'positions-0-id': row.pk,
                'positions-0-tier': 'chief', 'positions-0-person': former.pk, 'positions-0-department': self.lighting.pk,
                'positions-1-tier': 'assigned', 'positions-1-person': new.pk, 'positions-1-department': self.sound.pk}
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertCountEqual([position.person for position in self.event.positions.all()], [former, new])

    def test_a_groups_crew_is_copied_to_its_events(self):
        self.user.user_permissions.add(Permission.objects.get(codename='assign_positions'))
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        groups.join(self.event, group, self.user)
        url = reverse('events:group-positions', args=[group.pk])
        self.assertOk(self.client.get(url))
        self.post({'tier': 'assigned', 'role': 'LD', 'person': self.user.pk, 'department': self.lighting.pk}, url=url)
        copy = self.event.positions.get()
        self.assertEqual((copy.person, copy.job, copy.departments), (self.user, 'LD', 'Lighting'))

    def test_signing_up_as_a_stagehand(self):
        url = reverse('events:sign-up', args=[self.event.pk])
        setup = self.event.occurrences.create(name='Setup', start=self.event.datetime_start,
                                              end=self.event.datetime_end)
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, "I'm coming")
        self.assertContains(page, 'Stagehands')
        # The page is about the event already, so a part is offered by its own name and when it is
        choice = self.client.get(url).context['form']['occurrences'].field.choices
        self.assertEqual([str(label).split(',')[0] for _, label in choice], ['Setup'])
        self.assertNotIn(self.event.event_name, str(list(choice)))
        self.client.post(url, {'occurrences': [setup.pk], 'note': 'Late by ten'})
        signup = CrewSignup.objects.get()
        self.assertEqual((signup.person, list(signup.occurrences.all())), (self.user, [setup]))
        calls = self.client.get(reverse('my:calls'))
        self.assertContains(calls, 'Spring Gala')
        self.assertContains(calls, 'Late by ten')
        self.client.post(url, {'cancel': '1'})
        self.assertFalse(CrewSignup.objects.exists())
        BaseEvent.objects.filter(pk=self.event.pk).update(state=State.CANCELLED)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_someone_who_isnt_a_member_isnt_sent_to_a_page_that_refuses_them(self):
        event = reverse('events:detail', args=[self.event.pk])
        url = reverse('events:sign-up', args=[self.event.pk])
        self.assertRedirects(self.client.post(url, {'plan': 'whole'}), event + '#crew')
        self.client.force_login(person())
        self.assertEqual(self.client.get(event).status_code, 403)
        self.assertNotContains(self.client.get(url), event)
        for data in ({'plan': 'whole'}, {'cancel': '1'}, {'plan': 'whole'}):
            self.assertRedirects(self.client.post(url, data), reverse('my:calls'))
        self.client.post(reverse('events:crew-checkin'), {'event': self.event.pk})
        for name in ('my:calls', 'events:crew-tracker'):
            page = self.client.get(reverse(name))
            self.assertContains(page, "checked in to Spring Gala")
            self.assertNotContains(page, event)

    def evening(self, start_hour, hours):
        """A members' event starting at ``start_hour`` local time tomorrow, ``hours`` long."""
        day = timezone.localdate() + datetime.timedelta(days=1)
        start = timezone.make_aware(datetime.datetime.combine(day, datetime.time(start_hour)))
        return on_now(visibility='members', datetime_start=start, datetime_end=start + hours * HOUR)

    def test_a_stagehand_can_be_late_or_leave_early(self):
        event = self.evening(19, 4)  # 7 PM to 11 PM
        url = reverse('events:sign-up', args=[event.pk])
        self.assertContains(self.client.post(url, {'plan': 'late'}), 'When will you get there?')
        self.assertContains(self.client.post(url, {'plan': 'both', 'arrive_time': '21:00', 'leave_time': '20:00'}),
                            "before you get there")
        self.client.post(url, {'plan': 'both', 'arrive_time': '20:00', 'leave_time': '22:30'})
        signup = CrewSignup.objects.get()
        self.assertEqual(signup.hours_text, '8:00\u00a0PM to 10:30\u00a0PM')
        self.assertEqual(timezone.localtime(signup.arrives).date(), timezone.localdate(event.datetime_start))
        self.assertContains(self.client.get(reverse('events:detail', args=[event.pk])), '8:00\u00a0PM to 10:30\u00a0PM')
        call = crew.calls_of(self.user, timezone.now())[0]
        self.assertEqual((call.start, call.end, call.called, call.leaves_early),
                         (signup.arrives, signup.leaves, True, True))
        self.assertEqual(self.client.get(url).context['form'].initial['plan'], 'both')
        self.client.post(url, {'plan': 'early', 'arrive_time': '20:00', 'leave_time': '22:00'})  # the arrival is ignored
        signup.refresh_from_db()
        self.assertEqual((signup.arrives, signup.hours_text), (None, 'until 10:00\u00a0PM'))
        self.client.post(url, {'plan': 'whole', 'leave_time': '22:00'})
        signup.refresh_from_db()
        self.assertEqual((signup.arrives, signup.leaves, signup.hours_text), (None, None, ''))

    def test_a_time_after_midnight_is_the_next_day_and_odd_times_only_warn(self):
        event = self.evening(21, 5)  # 9 PM to 2 AM
        leaves = crew.on_the_day(event, datetime.time(0, 30))
        self.assertEqual(timezone.localtime(leaves).date(), timezone.localdate(event.datetime_end))
        url = reverse('events:sign-up', args=[event.pk])
        page = self.client.post(url, {'plan': 'late', 'arrive_time': '18:00'}, follow=True)
        self.assertContains(page, 'outside the event')
        self.assertEqual(CrewSignup.objects.get().hours_text, 'from 6:00\u00a0PM')

    def test_a_late_arrival_is_on_the_day_of_the_part_they_picked(self):
        event = self.evening(19, 4)
        setup = event.occurrences.create(name='Setup', start=event.datetime_start - 25 * HOUR,
                                         end=event.datetime_start - 21 * HOUR)  # 6 to 10 PM the day before
        url = reverse('events:sign-up', args=[event.pk])
        page = self.client.post(url, {'plan': 'late', 'arrive_time': '20:00', 'occurrences': [setup.pk]}, follow=True)
        self.assertNotContains(page, 'Check the time')
        self.assertEqual(timezone.localdate(CrewSignup.objects.get().arrives), timezone.localdate(setup.start))

    def test_a_strike_after_the_show_is_still_a_call(self):
        now = timezone.now()
        event = on_now(datetime_start=now - 20 * HOUR, datetime_end=now - 15 * HOUR)
        event.occurrences.create(name='Strike', start=now + HOUR, end=now + 3 * HOUR)
        event.occurrences.create(name='Second strike', start=now + 4 * HOUR, end=now + 5 * HOUR)
        crew_row(event=event, roles=['A1'], person=self.user)
        self.assertEqual([call.event_id for call in crew.calls_of(self.user, now - 12 * HOUR)], [event.pk])
        stagehand = person()
        CrewSignup.objects.create(event=event, person=stagehand)
        self.assertEqual([call.event_id for call in crew.calls_of(stagehand, now)], [event.pk])

    def test_signing_up_opens_before_the_event_is_confirmed(self):
        start = timezone.now() + 24 * HOUR
        event = on_now(state=State.REQUESTED, datetime_start=start, datetime_end=start + HOUR, visibility='members')
        self.assertTrue(crew.can_sign_up(self.user, event))
        BaseEvent.objects.filter(pk=event.pk).update(visibility='officers')
        event.refresh_from_db()
        self.assertFalse(crew.can_sign_up(self.user, event))

    def test_my_calls_shows_crew_rows(self):
        call = timezone.now() + HOUR
        crew_row(event=self.event, roles=['A1'], person=self.user, call_time=call)
        page = self.client.get(reverse('my:calls'))
        self.assertContains(page, 'A1')
        self.assertContains(page, 'Be there at')


class CheckInTests(Categories, ViewTestCase):
    """ Anyone who can sign in can check in to what they can see, and only check-out makes hours. """

    def setUp(self):
        super().setUp()
        self.event = on_now()
        self.checkin, self.checkout = reverse('events:crew-checkin'), reverse('events:crew-checkout')

    def check_in(self, event=None):
        return self.client.post(self.checkin, {'event': (event or self.event).pk})

    def check_out(self, hours_back=2):
        """The first step, coming ``hours_back`` hours ago and leaving now."""
        left = timezone.localtime().replace(second=0, microsecond=0)
        came = timezone.localtime(left.astimezone(datetime.timezone.utc) - hours_back * HOUR)  # real hours, even across a clock change
        return self.client.post(self.checkout, {
            'checkin_0': came.date(), 'checkin_1': came.time(), 'checkout_0': left.date(), 'checkout_1': left.time()},
            follow=True)

    def test_a_new_student_can_check_in_to_a_public_event(self):
        self.assertFalse(self.user.groups.exists())
        self.assertRedirects(self.check_in(), reverse('events:crew-tracker'))
        record = CrewAttendanceRecord.objects.get()
        self.assertEqual((record.user, record.event, record.active), (self.user, self.event, True))
        self.assertFalse(Hours.objects.exists())
        # Once in, both pages lead to the menu, which names the event and has the next step
        self.assertRedirects(self.check_in(), reverse('events:crew-tracker'))
        self.assertContains(self.client.get(reverse('events:crew-tracker')), "You're checked in to")

    def test_nothing_open_says_when_the_next_opens(self):
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_start=timezone.now() + 3 * HOUR,
                                                          datetime_end=timezone.now() + 6 * HOUR)
        EventOccurrence.objects.create(event=self.event, name='Load in', start=timezone.now() + HOUR,
                                       end=timezone.now() + 3 * HOUR)
        page = self.client.get(self.checkin)
        self.assertContains(page, 'No events are open for check-in')
        self.assertContains(page, 'when its Load in starts')
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_start=timezone.now() + 30 * 24 * HOUR,
                                                          datetime_end=timezone.now() + 31 * 24 * HOUR)
        EventOccurrence.objects.all().delete()
        self.assertContains(self.client.get(self.checkin), 'Nothing you can check in to starts in the next week')

    def test_checking_out_before_checking_in(self):
        self.assertRedirects(self.client.get(self.checkout), reverse('events:crew-tracker'))
        self.assertContains(self.client.get(reverse('events:crew-tracker')), "You aren't checked in to anything")

    def test_check_in_offers_only_events_they_can_see(self):
        BaseEvent.objects.filter(pk=self.event.pk).update(visibility='members')
        self.assertContains(self.client.get(self.checkin), 'No events are open for check-in')
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.assertOk(self.client.get(self.checkin))
        BaseEvent.objects.filter(pk=self.event.pk).update(visibility='involved')
        self.assertContains(self.client.get(self.checkin), 'No events are open for check-in')
        crew_row(event=self.event, roles=['A1'], person=self.user)
        self.assertEqual(self.check_in().status_code, 302)
        self.assertEqual(CrewAttendanceRecord.objects.get().position.role, 'A1')

    def test_one_open_check_in(self):
        crew.check_in(self.user, self.event)
        with self.assertRaises(Refused):
            crew.check_in(self.user, on_now())

    def test_someone_in_one_position_has_it_filled_in(self):
        self.book(self.event, self.lighting)
        crew_row(event=self.event, roles=['A1'], person=self.user)
        self.check_in()
        form = self.check_out(2).context['form']
        fields = list(form.fields)
        self.assertEqual(fields, ['hours_%d' % self.sound.pk, 'hours_%d' % self.lighting.pk, 'hours_general'])
        self.assertEqual(form.fields[fields[0]].initial, 2)

    def test_a_walk_up_says_what_they_did(self):
        self.book(self.event, self.lighting)
        self.check_in()
        form = self.check_out(2).context['form']
        self.assertTrue(all(field.initial is None for field in form.fields.values()))
        lighting = 'hours_%d' % self.lighting.pk
        self.assertContains(self.client.post(self.checkout, {lighting: 1}), 'add up to 2 hours')
        self.assertRedirects(self.client.post(self.checkout, {lighting: '1.5', 'hours_general': '0.5'}),
                             reverse('events:crew-tracker'))
        rows = {(row.category, row.hours, row.typed_by) for row in Hours.objects.all()}
        self.assertEqual(rows, {(self.lighting, Decimal('1.5'), None), (None, Decimal('0.5'), None)})
        self.assertFalse(CrewAttendanceRecord.objects.get().active)
        self.assertRedirects(self.client.get(self.checkout), reverse('events:crew-tracker'))

    def test_coming_back_adds_to_the_same_row(self):
        crew.file_hours(self.event, self.user, None, 1)
        crew.file_hours(self.event, self.user, None, 2)
        crew.file_hours(self.event, self.user, self.sound, 1)
        self.assertEqual(sorted((str(row.category), row.hours) for row in Hours.objects.all()),
                         [('None', 3), ('Sound', 1)])

    def test_an_empty_row_from_before_gives_way(self):
        Hours.objects.create(event=self.event, user=self.user)
        crew.file_hours(self.event, self.user, self.sound, 2)
        self.assertEqual([(row.category, row.hours) for row in Hours.objects.all()], [(self.sound, 2)])

    def test_check_out_refuses_impossible_times(self):
        self.check_in()
        later = timezone.localtime() + HOUR
        earlier = later - 5 * HOUR
        for came, left, words in ((earlier, later, 'in the future'), (earlier + HOUR, earlier, "That&#x27;s before you came")):
            self.assertContains(self.client.post(self.checkout, {
                'checkin_0': came.date(), 'checkin_1': came.time(), 'checkout_0': left.date(),
                'checkout_1': left.time()}), words)


class SwipeTests(Categories, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = on_now()
        self.url = reverse('events:crew-bulk') + '?id=%d' % self.event.pk
        self.helper = person(student_id=123456789)

    def test_only_officers_and_the_events_leads(self):
        self.assertContains(self.client.get(self.url), "open for that event")
        for odd in ('\u00b2', '9' * 30):
            self.assertContains(self.client.get(reverse('events:crew-bulk'), {'id': odd}), "open for that event")
        self.assertContains(self.client.get(reverse('events:crew-bulk')), 'No events are open for check-in')
        LeadFactory.create(event=self.event, crew_chief=self.user)
        self.assertOk(self.client.get(self.url))
        self.assertContains(self.client.get(reverse('events:crew-bulk')), 'Spring Gala')

    def test_in_and_out(self):
        LeadFactory.create(event=self.event, crew_chief=self.user)
        # The swipe box asks a phone for its number pad, and a browser not to keep the number, and shows it as typed
        page = self.client.get(self.url)
        self.assertContains(page, 'type="text" name="id" inputmode="numeric" autocomplete="off"')
        self.assertNotContains(page, 'type="password"')
        self.assertContains(self.client.post(self.url, {'id': ''}), 'Nobody has that WPI ID')
        self.assertContains(self.client.post(self.url, {'id': 1}), 'Nobody has that WPI ID')
        self.assertContains(self.client.post(self.url, {'id': 123456789}), 'Welcome')
        self.assertFalse(Hours.objects.exists())
        CrewAttendanceRecord.objects.update(checkin=timezone.now() - 1.5 * HOUR)
        self.assertContains(self.client.post(self.url, {'id': 123456789}), 'Bye')
        self.assertEqual([(row.user, row.category, row.hours) for row in Hours.objects.all()],
                         [(self.helper, None, Decimal('1.5'))])

    def test_by_name_when_there_is_no_scanner(self):
        LeadFactory.create(event=self.event, crew_chief=self.user)
        by_name = {'id': '', 'person_text': '', 'person': self.helper.pk}  # picking empties the name box
        page = self.client.post(self.url, by_name)
        self.assertContains(page, 'Welcome')
        self.assertTrue(CrewAttendanceRecord.objects.filter(user=self.helper, active=True).exists())
        self.assertRegex(page.content.decode(), r'id="id_person_text"[^>]*autofocus')  # the cursor stays there
        self.assertContains(self.client.post(self.url, {'person_text': 'Nobody', 'person': ''}), 'Pick someone from the list')
        self.assertContains(self.client.post(self.url, by_name), 'Bye')

    def test_more_than_a_day_is_asked_about(self):
        """ Nobody at the door can say that a check-in from days ago is right, so the person does. """
        LeadFactory.create(event=self.event, crew_chief=self.user)
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_start=timezone.now() - 72 * HOUR)
        record = CrewAttendanceRecord.objects.create(user=self.helper, event=self.event, checkin=timezone.now() - 48 * HOUR)
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.assertContains(self.client.post(self.url, {'id': 123456789}), 'asked when they left')
        self.assertFalse(Hours.objects.exists())
        self.assertEqual(list(crew.forgotten(self.event)), [record])
        self.assertIn(reverse('events:fix-checkout', args=[record.pk]), mail.outbox[0].body)
        self.assertContains(self.client.post(self.url, {'id': 123456789}), 'Welcome')  # and in again
        # The event is still on, so its end can't be what is filled in
        page = self.client.get(reverse('events:fix-checkout', args=[record.pk]))
        self.assertLessEqual(page.context['form'].initial['checkout'], timezone.now())

    def test_a_card_at_an_event_they_cannot_see(self):
        LeadFactory.create(event=self.event, crew_chief=self.user)
        BaseEvent.objects.filter(pk=self.event.pk).update(visibility='involved')
        self.assertContains(self.client.post(self.url, {'id': 123456789}), 'Only the people working on')
        elsewhere = on_now(event_name='Elsewhere')
        crew.check_in(self.helper, elsewhere)
        self.assertContains(self.client.post(self.url, {'id': 123456789}), 'another event')


class ForgottenTests(Categories, ViewTestCase):
    """ A forgotten check-out blocks nothing: it closes by itself, and the person or a crew chief says when they left. """

    def setUp(self):
        super().setUp()
        now = timezone.now()
        self.event = on_now(datetime_start=now - 10 * HOUR, datetime_end=now - 6 * HOUR)
        self.record = CrewAttendanceRecord.objects.create(user=self.user, event=self.event, checkin=now - 10 * HOUR)
        self.url = reverse('events:fix-checkout', args=[self.record.pk])

    def test_closed_once_and_asked_about(self):
        still_open = CrewAttendanceRecord.objects.create(user=person(), event=on_now())
        mail.outbox = []
        self.assertEqual(jobs.close_check_ins(), '1 check-in closed.')
        self.assertEqual(jobs.close_check_ins(), '')
        self.record.refresh_from_db()
        self.assertEqual((self.record.active, self.record.forgot, self.record.checkout), (False, True, None))
        self.assertIn(self.url, mail.outbox[0].body)
        still_open.refresh_from_db()
        self.assertTrue(still_open.active)
        self.assertFalse(Hours.objects.exists())

    def test_still_open_when_the_question_cant_be_sent(self):
        with mock.patch('events.tell._email', side_effect=OSError), self.assertRaises(SomeFailed):
            jobs.close_check_ins()
        self.record.refresh_from_db()
        self.assertEqual((self.record.active, self.record.forgot), (True, False))
        self.assertEqual(jobs.close_check_ins(), '1 check-in closed.')

    def test_someone_asked_on_slack_is_not_asked_again_when_the_email_fails(self):
        UserPreferences.objects.update_or_create(user=self.user, defaults={'cc_add_subscriptions': ['email', 'slack']})
        with mock.patch('events.tell._email', side_effect=OSError), mock.patch('events.tell.slack') as slack:
            with self.assertRaises(SomeFailed):
                jobs.close_check_ins()
            self.assertEqual(jobs.close_check_ins(), '')
        slack.assert_called_once()
        self.record.refresh_from_db()
        self.assertEqual((self.record.active, self.record.forgot), (False, True))

    def test_someone_slack_cant_find_is_asked_again_when_the_email_fails(self):
        UserPreferences.objects.update_or_create(user=self.user, defaults={'cc_add_subscriptions': ['slack']})
        with mock.patch('events.tell._email', side_effect=OSError), mock.patch('events.tell.slack', return_value=False):
            with self.assertRaises(SomeFailed):
                jobs.close_check_ins()
        self.record.refresh_from_db()
        self.assertEqual((self.record.active, self.record.forgot), (True, False))

    def test_checking_someone_else_out_names_the_event_once(self):
        LeadFactory.create(crew_chief=self.user, event=self.event)
        theirs = CrewAttendanceRecord.objects.create(user=person(), event=self.event, checkin=self.record.checkin)
        page = self.client.get(reverse('events:fix-checkout', args=[theirs.pk]))
        self.assertEqual((page.context['back_label'], page.context['sub']), (str(self.event), ''))

    def fix(self):
        left = timezone.localtime(self.event.datetime_end)
        came = timezone.localtime(self.record.checkin)
        self.client.post(self.url, {'checkin_0': came.date(), 'checkin_1': came.time(),
                                    'checkout_0': left.date(), 'checkout_1': left.time()})
        return self.client.post(self.url, {'hours_general': '4'})

    def test_the_person_answers(self):
        jobs.close_check_ins()
        self.assertContains(self.client.get(reverse('my:calls')), 'Say when you left')
        self.fix()
        self.assertEqual([(row.user, row.hours, row.typed_by) for row in Hours.objects.all()], [(self.user, 4, None)])
        self.assertFalse(crew.forgotten(self.event).exists())
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_more_than_a_day_is_filed_only_once_they_say_it_is_right(self):
        start = timezone.now() - 720 * HOUR
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_start=start, datetime_end=start + 2 * HOUR)
        CrewAttendanceRecord.objects.update(checkin=start)
        jobs.close_check_ins()
        came, left = timezone.localtime(start), timezone.localtime(timezone.now() - HOUR)
        page = self.client.post(self.url, {'checkin_0': came.date(), 'checkin_1': came.time(),
                                           'checkout_0': left.date(), 'checkout_1': left.time()}, follow=True)
        self.assertContains(page, "more than a day")
        hours = str(page.context['form'].total_hrs)
        self.assertContains(self.client.post(self.url, {'hours_general': hours}), 'This field is required')
        self.assertFalse(Hours.objects.exists())
        self.assertEqual(self.client.post(self.url, {'hours_general': hours, 'long_stay': 'on'}).status_code, 302)
        self.assertEqual(Hours.objects.get().hours, Decimal(hours))

    def test_someone_who_can_change_its_hours_answers_for_them(self):
        jobs.close_check_ins()
        helper = person()
        CrewAttendanceRecord.objects.update(user=helper)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'edit_event_hours')))
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), 'When did they leave?')
        self.fix()
        self.assertEqual([(row.user, row.hours, row.typed_by) for row in Hours.objects.all()], [(helper, 4, self.user)])

    def test_a_forgotten_check_out_only_warns_at_review(self):
        BaseEvent.objects.filter(pk=self.event.pk).update(state=State.HAPPENED)
        event = BaseEvent.objects.get(pk=self.event.pk)
        texts = [caution.text for caution in workflow.warnings_for(event, State.REVIEWED)]
        self.assertIn('1 person never checked out, so their hours are missing.', texts)
        workflow.move(event, State.REVIEWED, self.user)
        # Still checked in, so they can check out, and are asked like anyone else when check-in ends
        self.record.refresh_from_db()
        self.assertEqual((self.record.active, self.record.forgot), (True, False))
        self.assertEqual(jobs.close_check_ins(), '1 check-in closed.')
        self.assertIn(self.url, mail.outbox[-1].body)

    def test_asked_again_when_the_message_could_not_be_sent(self):
        with mock.patch('events.jobs.tell_now', side_effect=OSError('refused')), \
                self.assertLogs('data.jobs', 'ERROR'), self.assertRaises(SomeFailed):
            jobs.close_check_ins()
        self.assertEqual(jobs.close_check_ins(), '1 check-in closed.')
        self.assertIn(self.url, mail.outbox[-1].body)

    def test_not_asked_again_and_again_on_slack(self):
        prefs, _ = UserPreferences.objects.get_or_create(user=self.record.user)
        prefs.cc_add_subscriptions = ['email', 'slack']
        prefs.save()
        with mock.patch('events.tell._email', side_effect=OSError('refused')), mock.patch('events.tell.slack') as slack, \
                self.assertLogs('data.jobs', 'ERROR'), self.assertRaises(SomeFailed):
            jobs.close_check_ins()
        slack.assert_called_once()
        self.assertEqual(jobs.close_check_ins(), '')

    def test_a_lead_removes_a_check_in(self):
        url = reverse('events:remove-checkin', args=[self.record.pk])
        self.assertEqual(self.client.post(url).status_code, 403)
        LeadFactory.create(event=self.event, crew_chief=self.user)
        self.client.post(url)
        self.assertFalse(CrewAttendanceRecord.objects.exists())


class TypedHoursTests(Categories, ViewTestCase):
    def test_the_crew_and_hours_forms_ask_the_database_no_more_as_the_rows_grow(self):
        event = on_now()
        active = Group.objects.get_or_create(name='Active')[0]
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'edit_event_hours', 'assign_positions')))

        def add(n):
            for _ in range(n):
                helper = person()
                helper.groups.add(active)
                crew_row(event=event, person=helper, departments=[self.sound])
                Hours.objects.create(event=event, user=helper, category=self.sound, hours=2)
        self.assertQueriesHold(reverse('events:add-bulk-crew', args=[event.pk]), add)
        self.assertQueriesHold(reverse('events:chiefs', args=[event.pk]), add)

    def test_the_hours_table_reads_its_departments_once(self):
        event = on_now()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'edit_event_hours')))

        def add(n):
            for _ in range(n):
                department = Category.objects.create(name='Department %d' % Category.objects.count())
                event.serviceinstance_set.create(service=ServiceFactory.create(category=department))
                Hours.objects.create(event=event, user=person(), category=department, hours=2)
        self.assertQueriesHold(reverse('events:add-bulk-crew', args=[event.pk]), add)

    def test_a_table_of_hours_works_out_what_its_rows_share_once(self):
        """ What hours can go under, and the hours the event has already, which every row is checked against. """
        event = on_now()
        self.book(event, self.sound)
        rows = [crew.file_hours(event, person(), self.sound, 2) for _ in range(3)]
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'edit_event_hours')))
        url = reverse('events:add-bulk-crew', args=[event.pk])
        with mock.patch('events.crew.categories_on', wraps=crew.categories_on) as offered:
            self.assertOk(self.client.get(url))
        self.assertEqual(offered.call_count, 1)
        data = {'hours-TOTAL_FORMS': 3, 'hours-INITIAL_FORMS': 3}
        for i, row in enumerate(rows):
            data.update({'hours-%d-id' % i: row.pk, 'hours-%d-user' % i: row.user_id, 'hours-%d-hours' % i: 3,
                         'hours-%d-category' % i: self.sound.pk})
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(len([q for q in queries if 'hours" IS NOT NULL' in q['sql'].replace('`', '"')]), 1)
        self.assertEqual(set(Hours.objects.values_list('hours', flat=True)), {3})

    def test_say_who_typed_them_and_replace_an_empty_row(self):
        event = on_now()
        helper = person()
        self.book(event, self.sound)
        Hours.objects.create(event=event, user=helper)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'edit_event_hours')))
        response = self.client.post(reverse('events:add-bulk-crew', args=[event.pk]), {
            'hours-TOTAL_FORMS': 1, 'hours-INITIAL_FORMS': 0, 'hours-0-user': helper.pk, 'hours-0-hours': 3,
            'hours-0-category': self.sound.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual([(row.user, row.category, row.hours, row.typed_by) for row in Hours.objects.all()],
                         [(helper, self.sound, 3, self.user)])
        crew.file_hours(event, helper, None, 1)
        self.user.user_permissions.add(Permission.objects.get(codename='view_event_reports'))
        self.assertContains(self.client.get(reverse('events:detail', args=[event.pk])), 'General')

    def test_hours_filed_under_a_position_can_be_saved_again(self):
        """ Check-out offers what someone's position is for, booked or not, so the typed form has to as well. """
        event = on_now()
        self.book(event, self.sound)
        rigger = person()
        crew_row(event=event, roles=['LD'], person=rigger)
        row = crew.file_hours(event, rigger, self.lighting, 2)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'edit_event_hours')))
        response = self.client.post(reverse('events:add-bulk-crew', args=[event.pk]), {
            'hours-TOTAL_FORMS': 1, 'hours-INITIAL_FORMS': 1, 'hours-0-id': row.pk, 'hours-0-user': rigger.pk,
            'hours-0-hours': 3, 'hours-0-category': self.lighting.pk})
        self.assertEqual(response.status_code, 302)
        row.refresh_from_db()
        self.assertEqual((row.hours, row.category), (3, self.lighting))


class NoLeadJobTests(TestCase):
    def test_exec_hears_a_week_ahead(self):
        noon = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0)
        week = noon + datetime.timedelta(days=7)

        def event(name, start, **values):
            return on_now(event_name=name, datetime_start=start, datetime_end=start + HOUR, **values)
        event('Nobody yet', week)
        crew_row(event=event('Staffed', week), tier='chief', person=person())
        event('Later', week + datetime.timedelta(days=1))
        event('Confirmed late', noon + datetime.timedelta(days=2))
        event('A rental', week, kind=EventKind.objects.get(name='Rental'))
        mail.outbox = []
        self.assertEqual(jobs.no_lead(), '2 events missing a crew chief.')
        self.assertIn('Nobody yet', mail.outbox[0].body)
        self.assertIn('(no crew chief; not posted on Crew wanted)', mail.outbox[0].body)
        self.assertIn('Confirmed late', mail.outbox[0].body)
        for other in ('Staffed', 'Later', 'A rental'):
            self.assertNotIn(other, mail.outbox[0].body)

    def test_hours_go_under_whats_booked_and_what_the_crew_is_for_once_each(self):
        sound, lighting, video = (Category.objects.create(name=name) for name in ('Sound', 'Lighting', 'Video'))
        show = on_now(event_name='Spring Concert')
        ServiceInstanceFactory.create(event=show, service=ServiceFactory.create(category=sound))
        ServiceInstanceFactory.create(event=show, service=ServiceFactory.create(category=sound))
        crew_row(event=show, tier='chief', person=person(), departments=[lighting])
        crew_row(event=show, tier='chief', person=person(), departments=[sound])
        other = on_now(event_name='Another show')
        crew_row(event=other, tier='chief', person=person(), departments=[video])
        self.assertEqual(sorted(category.name for category in crew.categories_on(show)), ['Lighting', 'Sound'])

    def test_a_booked_department_with_no_chief(self):
        sound, lighting = Category.objects.create(name='Sound'), Category.objects.create(name='Lighting')
        start = timezone.now() + datetime.timedelta(days=2)
        show = on_now(event_name='Spring Concert', datetime_start=start, datetime_end=start + HOUR)
        ServiceInstanceFactory.create(event=show, service=ServiceFactory.create(category=sound))
        crew_row(event=show, tier='chief', person=person(), leads=[lighting])  # leading a department is only a label
        mail.outbox = []
        self.assertEqual(jobs.no_lead(), '1 event missing a crew chief.')
        self.assertIn('Spring Concert', mail.outbox[0].body)
        self.assertIn('(no Sound chief; not posted on Crew wanted)', mail.outbox[0].body)

    def test_films_go_to_the_head_projectionist(self):
        start = timezone.now() + datetime.timedelta(days=2)
        on_now(event_name='A showing', datetime_start=start, datetime_end=start + HOUR,
               kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        on_now(event_name='A concert', datetime_start=start, datetime_end=start + HOUR)
        mail.outbox = []
        self.assertEqual(jobs.no_lead(), '2 events missing a crew chief.')
        sent = {tuple(message.to + message.bcc): message.body for message in mail.outbox}
        hp, vp = (ClubDetails().hp_email,), (ClubDetails().vp_list_email,)
        self.assertEqual(set(sent), {hp, vp})
        self.assertIn('A showing', sent[hp])
        self.assertNotIn('A concert', sent[hp])
        self.assertIn('A concert', sent[vp])
        self.assertNotIn('A showing', sent[vp])


class CheckOutStepsTests(Categories, ViewTestCase):
    """ The two steps of checking out: what was sent says which one it answers. """

    def setUp(self):
        super().setUp()
        self.event = on_now()
        self.url = reverse('events:crew-checkout')
        crew.check_in(self.user, self.event)

    def step_one(self, hours_back, url=None):
        left = timezone.localtime().replace(second=0, microsecond=0)
        came = timezone.localtime(left.astimezone(datetime.timezone.utc) - hours_back * HOUR)  # real hours, even across a clock change
        return self.client.post(url or self.url, {
            'checkin_0': came.date(), 'checkin_1': came.time(), 'checkout_0': left.date(), 'checkout_1': left.time()},
            follow=True)

    def test_changing_the_times(self):
        self.assertContains(self.step_one(1), '<strong>1 hour</strong>')
        self.assertContains(self.client.get(self.url + '?again=1'), 'name="checkout_0"')
        self.assertContains(self.step_one(2, self.url + '?again=1'), '<strong>2 hours</strong>')
        self.assertRedirects(self.client.post(self.url, {'hours_general': '2'}), reverse('events:crew-tracker'))
        self.assertEqual(Hours.objects.get().hours, 2)

    def test_checking_out_twice_at_once_files_the_hours_once(self):
        both = [crew.current_check_in(self.user), crew.current_check_in(self.user)]
        for record in both:
            crew.finish(record, timezone.now(), {None: 2})
        self.assertEqual([row.hours for row in Hours.objects.all()], [2])

    def test_a_check_out_someone_walked_away_from_starts_again(self):
        self.step_one(1)
        self.assertContains(self.client.get(self.url), '<strong>1 hour</strong>')
        session = self.client.session
        key = next(key for key in session.keys() if key.startswith('checkout_'))
        came, left, kept = session[key]
        session[key] = [came, left, (timezone.now() - datetime.timedelta(minutes=31)).isoformat()]
        session.save()
        self.assertContains(self.client.get(self.url), 'name="checkout_0"')
        self.assertContains(self.client.post(self.url, {'hours_general': '1'}), 'name="checkout_0"')
        self.assertFalse(Hours.objects.exists())

    def test_checking_in_outside_the_window_is_refused(self):
        over = on_now(datetime_start=timezone.now() - 48 * HOUR, datetime_end=timezone.now() - 40 * HOUR)
        off = on_now(state=State.CANCELLED)
        for event in (over, off):
            with self.assertRaises(Refused):
                crew.check_in(UserFactory.create(), event)
            page = self.client.get(reverse('events:crew-bulk'), {'id': event.pk})
            self.assertNotContains(page, 'swipe WPI ID')


class ShareHoursTests(Categories, ViewTestCase):
    """ After checking out, people can say again what their hours went on, but not how many there were. """

    def setUp(self):
        super().setUp()
        self.event = on_now()
        self.book(self.event, self.lighting)
        self.book(self.event, self.sound)
        self.url = reverse('my:share-hours', args=[self.event.pk])
        self.boxes = ['hours_%d' % category.pk for category in (self.lighting, self.sound)]

    def rows(self):
        return sorted((str(row.category), row.hours) for row in Hours.objects.filter(user=self.user))

    def test_sharing_them_out_again(self):
        crew.file_hours(self.event, self.user, self.lighting, 3)
        self.assertContains(self.client.get(reverse('my:events')), self.url)
        self.assertEqual(self.client.get(self.url).context['form'].fields[self.boxes[0]].initial, 3)
        self.assertContains(self.client.post(self.url, {self.boxes[0]: 4}), 'add up to 3 hours')
        self.client.post(self.url, {self.boxes[0]: 1, self.boxes[1]: '1.5', 'hours_general': '0.5'})
        self.assertEqual(self.rows(), [('Lighting', 1), ('None', Decimal('0.5')), ('Sound', Decimal('1.5'))])
        self.client.post(self.url, {self.boxes[1]: 3})
        self.assertEqual(self.rows(), [('Sound', 3)])

    def test_only_your_own_and_only_when_there_are_some(self):
        crew.file_hours(self.event, UserFactory.create(), self.lighting, 3)
        self.assertContains(self.client.get(self.url), 'You have no hours')
        with self.assertRaises(Refused):
            crew.share_out(self.event, self.user, {self.sound: 1})
        self.assertEqual(Hours.objects.get().hours, 3)

    def test_hours_filed_by_service_count_under_its_category(self):
        service = self.event.serviceinstance_set.filter(service__category=self.sound).get().service
        Hours.objects.create(event=self.event, user=self.user, service=service, hours=2, typed_by=self.user)
        self.assertEqual(crew.split_of(self.user, self.event), {self.sound: 2})
        crew.share_out(self.event, self.user, {self.sound: 1, self.lighting: 1})
        self.assertEqual({(row.service, row.hours, row.typed_by) for row in Hours.objects.all()},
                         {(service, 1, self.user), (None, 1, self.user)})


class NoLeadJobQueryTests(Categories, TestCase):
    def test_more_events_missing_a_chief_ask_no_more(self):
        start = timezone.now() + datetime.timedelta(days=2)

        def asked():
            with CaptureQueriesContext(connection) as queries:
                self.assertIn('missing a crew chief', jobs.no_lead())
            return len(queries)

        def add(many):
            for _ in range(many):
                show = on_now(datetime_start=start, datetime_end=start + HOUR)
                self.book(show, self.sound)
                crew_row(event=show, tier='chief', person=person(), departments=[self.lighting])
        add(2)
        asked()  # fills Django's caches, such as content types, so both counts start warm
        two = asked()
        add(3)
        self.assertEqual(asked(), two)


class OldCallTimeTests(TestCase):
    """The one-time clean-up of the call times events 0022_production_rows copies from the old required setup box."""

    def test_clears_only_rows_still_to_come_and_tells_nobody(self):
        from io import StringIO
        from django.core.management import call_command
        from reversion.models import Version
        now, day = timezone.now(), datetime.timedelta(days=1)
        someone, called = UserFactory.create(), now + 3 * day
        past = Event2019Factory.create(datetime_start=now - 2 * day, datetime_end=now - day)
        coming = Event2019Factory.create(datetime_start=now + 2 * day, datetime_end=now + 3 * day)
        group = EventGroup.objects.create(name='Spring Weekend', payer=OrgFactory.create())
        later = Event2019Factory.create(datetime_start=now + 5 * day, datetime_end=now + 6 * day)
        groups.join(later, group, someone)
        done = EventGroup.objects.create(name='Fall Weekend', payer=OrgFactory.create())
        groups.join(Event2019Factory.create(datetime_start=now - 9 * day, datetime_end=now - 8 * day), done, someone)
        kept = [crew_row(event=past, person=someone, call_time=called), crew_row(group=done, call_time=called),
                crew_row(event=coming, person=someone)]
        cleared = [crew_row(event=coming, tier='chief', person=someone, call_time=called),
                   crew_row(group=group, call_time=called)]
        mail.outbox = []
        out = StringIO()
        call_command('clear_old_call_times', '--dry-run', stdout=out)
        self.assertEqual((out.getvalue().strip(), Position.objects.filter(call_time__isnull=False).count()),
                         ('Would clear 2 call times.', 4))
        call_command('clear_old_call_times', stdout=out)
        self.assertIn('Cleared 2 call times.', out.getvalue())
        self.assertEqual([Position.objects.get(pk=row.pk).call_time for row in cleared], [None, None])
        self.assertEqual([Position.objects.get(pk=row.pk).call_time for row in kept], [called, called, None])
        self.assertEqual(Version.objects.get_for_object(cleared[0]).first().revision.comment, 'Cleared an old call time')
        self.assertEqual(mail.outbox, [])


class TimeOfDayTests(TestCase):
    def test_a_part_that_ends_before_the_day_it_starts(self):
        event = Event2019Factory.create()
        start = timezone.make_aware(datetime.datetime(2027, 4, 5, 18, 0))
        part = event.occurrences.create(name='Setup', start=start, end=start - DAY)
        moment = crew.on_the_day(event, datetime.time(19, 0), [part])
        self.assertEqual(timezone.localtime(moment), start + datetime.timedelta(hours=1))

    def test_a_little_before_a_show_that_runs_past_midnight(self):
        start = timezone.make_aware(datetime.datetime(2027, 4, 5, 20, 0))
        event = Event2019Factory.create(datetime_start=start, datetime_end=start + DAY / 4)
        self.assertEqual(crew.on_the_day(event, datetime.time(19, 0)), start - DAY / 24)


class GroupWantedRowTests(Categories, TestCase):
    def test_a_wanted_row_given_to_someone_already_in_the_department_stays_wanted_there(self):
        """On the event where they have their own row in the department, the group's copy is left wanted. On the other
        they get it."""
        user, new = person(), person()
        group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())
        shows = [on_now(event_name='Show %d' % number) for number in (1, 2)]
        position = crew_row(group=group, tier='chief', departments=[self.lighting])
        for event in shows:
            groups.join(event, group, user)
        own = crew_row(event=shows[0], roles=['Spot op'], departments=[self.lighting], person=new)
        position.person = new
        position.save()
        crew.save_group_position(position, old_person=None)
        self.assertEqual([[(row.person, row.is_chief) for row in event.positions.all()] for event in shows],
                         [[(None, True), (new, False)], [(new, True)]])
        self.assertEqual(shows[0].positions.get(person=new), own)

    def test_called_for_three_parts_at_once_is_a_sentence_for_each_pair(self):
        event = on_now()
        start = event.datetime_start
        parts = [event.occurrences.create(name=name, start=start + number * datetime.timedelta(minutes=1),
                                          end=start + datetime.timedelta(hours=1), location=LocationFactory.create())
                 for number, name in enumerate(('Load-in', 'Sound check', 'Focus'))]
        row = crew_row(event=event, roles=['LD'], person=person())
        row.occurrences.add(*parts)
        crew_row(event=event, roles=['A1']).occurrences.add(*parts)  # nobody in it yet, so nobody to warn about
        self.assertEqual(crew.clashes(event.positions.all()), [
            '%s is called for %s at the same time, in different places.' % (row.person, pair)
            for pair in ('Load-in and Sound check', 'Load-in and Focus', 'Sound check and Focus')])
