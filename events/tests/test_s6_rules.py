"""What the fourth deep review's last sweep found in the event rules: who called an event off once the review of its
costs is undone, a transfer of a client with no expiry, a sign-up time on a part that ends before it starts, a reminder
with no way to go, hours owed on Home for a kind that needs no crew, what else someone is on that week, the times in an
invite sent as an event is made, names with accents in the projection cleanup's list, a canceled event whose costs are
billed, an event whose strike is still on, a stagehand's Home, what exec hear when a revised quote is accepted, and a
calendar note in the last year there is."""
import csv
import datetime
import io
import os
import tempfile
import uuid
from email.message import Message
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.template import Context, Template
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events import cal, crew, documents, home, interest, jobs, making, reminders, workflow
from events.lists import LISTS
from events.models import (CalendarNote, Category, CrewSignup, Document, Event2019, EventGroup, EventKind, Hours,
                           OrganizationTransfer, Position, ReportReminder, ServiceInstance, StatusChange)
from events.progress import next_step, tab_flags
from events.states import State

from .generators import crew_row, CCReportFactory, Event2019Factory, OrgFactory, ServiceFactory, UserFactory

DAY = datetime.timedelta(days=1)


def person(**values):
    return UserFactory.create(is_superuser=False, **values)


def over(days=1, **values):
    """An event that happened and ended at noon some days ago."""
    end = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0) - days * DAY
    return Event2019Factory.create(**dict(dict(event_name='Spring Gala', state=State.HAPPENED,
                                               datetime_start=end - DAY / 8, datetime_end=end), **values))


class CalledOffTests(TestCase):
    def test_undoing_the_review_of_its_costs_is_not_calling_it_off(self):
        client, officer = UserFactory.create(), UserFactory.create()
        event = Event2019Factory.create(approved=True)
        workflow.move(event, State.CANCELLED, client, note='The room fell through', called_off_by=StatusChange.CLIENT)
        workflow.move(event, State.REVIEWED, officer, note='The truck was already hired',
                      cautions=workflow.warnings_for(event, State.REVIEWED))
        workflow.move(event, State.CANCELLED, officer, note='Nothing is owed after all')
        event = Event2019.objects.get(pk=event.pk)
        self.assertEqual((event.called_off_change.by, event.called_off_change.called_off_by), (client, StatusChange.CLIENT))
        self.assertEqual(event.cancelled_reason, 'The room fell through')  # not why the review was undone


class TransferWithNoExpiryTests(ViewTestCase):
    def test_it_has_run_out_and_the_admin_still_lists_it(self):
        org = OrgFactory.create()
        transfer = OrganizationTransfer.objects.create(
            org=org, initiator=self.user, old_user_in_charge=org.user_in_charge, new_user_in_charge=self.user,
            uuid=uuid.uuid4())
        self.assertTrue(transfer.is_expired)
        get_user_model().objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.assertOk(self.client.get(reverse('admin:events_organizationtransfer_changelist')))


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


class ReminderWithNoWayToGoTests(TestCase):
    """Slack is off in the tests, so nobody is on it unless the test says so."""

    def setUp(self):
        self.chief = person(email='cc@example.com')
        self.event = over()
        crew_row(tier='chief', person=self.chief, event=self.event)
        mail.outbox = []

    def wants(self, ways):
        UserPreferences.objects.update_or_create(user=self.chief, defaults={'cc_report_reminders': ways})

    def test_slack_alone_and_not_on_slack_is_emailed(self):
        self.wants('slack')
        self.assertTrue(reminders.remind(self.chief, event=self.event))
        self.assertEqual([m.to for m in mail.outbox], [['cc@example.com']])

    def test_slack_alone_not_on_slack_and_no_email_is_not_called_sent(self):
        self.wants('slack')
        type(self.chief).objects.filter(pk=self.chief.pk).update(email='')
        self.chief.refresh_from_db()
        with self.assertRaises(reminders.Unreachable):
            reminders.remind(self.chief, event=self.event)
        self.assertEqual((ReportReminder.objects.count(), mail.outbox), (0, []))

    def test_slack_alone_and_on_slack_gets_no_email(self):
        self.wants('slack')
        with mock.patch('slack.api.lookup_user', return_value='U1'), \
                mock.patch('slack.api.slack_post', return_value={'ok': True}) as post:
            self.assertTrue(reminders.remind(self.chief, event=self.event))
        self.assertEqual((post.call_count, mail.outbox), (1, []))

    def test_both_ways_send_one_email(self):
        self.wants('all')
        self.assertTrue(reminders.remind(self.chief, event=self.event))
        self.assertEqual(len(mail.outbox), 1)

    def test_slack_failing_after_the_email_went_does_not_send_it_again(self):
        self.wants('all')
        with mock.patch('events.reminders.slack', side_effect=ValueError), self.assertLogs('events.reminders', 'ERROR'):
            self.assertEqual([jobs.report_reminders(), jobs.report_reminders()], ['1 reminder sent.', ''])
        self.assertEqual(len(mail.outbox), 1)

    def test_nobody_to_send_to_is_said_and_tried_again(self):
        get_user_model().objects.filter(pk=self.chief.pk).update(email='')
        self.chief.refresh_from_db()
        with self.assertRaises(reminders.Unreachable):
            reminders.remind(self.chief, event=self.event)
        self.assertFalse(ReportReminder.objects.exists())

    def test_the_job_goes_on_past_them_and_counts_only_what_went(self):
        get_user_model().objects.filter(pk=self.chief.pk).update(email='')
        crew_row(tier='chief', person=person(email='other@example.com'), event=self.event)
        self.assertEqual(jobs.report_reminders(), '1 reminder sent.')
        self.assertEqual([message.to for message in mail.outbox], [['other@example.com']])


class HoursOwedOnHomeTests(TestCase):
    def test_only_for_a_kind_that_needs_crew_and_never_a_test(self):
        chief = person()
        no_crew = EventKind.objects.create(name='Loan', needs_crew=False, needs_cc_report=False)
        events = [over(event_name='Gala'), over(event_name='Loan', kind=no_crew),
                  over(event_name='Trial', kind=EventKind.for_purpose(EventKind.Purpose.TEST))]
        for event in events:
            crew_row(tier='chief', person=chief, event=event)
        rows = home._owed_after_events(chief, timezone.now())
        self.assertEqual([row['event'].event_name for row in rows if row['hours']], ['Gala'])

    def test_the_job_and_home_ask_for_the_same_events(self):
        chief, test = person(), EventKind.for_purpose(EventKind.Purpose.TEST)
        EventKind.objects.filter(pk=test.pk).update(needs_crew=True, needs_cc_report=True)
        test.refresh_from_db()
        gala, _, _ = events = [over(), over(kind=test), over(state=State.REVIEWED, costs_billed=True)]
        for event in events:
            crew_row(tier='chief', person=chief, event=event)
        Hours.objects.create(event=gala, user=person(), hours=0)  # a row with no hours in it isn't hours
        self.assertEqual({owed.event for owed in jobs._owed(timezone.localdate() - 7 * DAY)}, {gala})
        rows = home._owed_after_events(chief, timezone.now())
        self.assertEqual([row['event'] for row in rows if row['hours']], [gala])


class FactoryTests(TestCase):
    def test_a_report_made_with_no_event_gets_one(self):
        self.assertIsNotNone(CCReportFactory.create().event.pk)


class ThatWeekTests(TestCase):
    def test_next_monday_at_midnight_is_next_week(self):
        """An event whose times aren't known starts at midnight of its day."""
        def on(day, **values):
            start = timezone.make_aware(datetime.datetime(2031, 4, day))
            return Event2019Factory.create(datetime_start=start, datetime_end=start + DAY / 2, approved=True, **values)

        chooser, asking = UserFactory.create(), person()
        wanted = Position.objects.create(event=on(9), role='Rigger')
        wanted.interests.create(person=asking)
        for day in (7, 13, 14):  # Monday, Sunday, the Monday after
            crew_row(person=asking, event=on(day, event_name='Crew on %d' % day))
            CrewSignup.objects.create(person=asking, event=on(day, event_name='Coming on %d' % day))
        row, = interest.candidates(wanted, chooser)
        self.assertEqual([other.event.event_name for other in row['week']], ['Crew on 7', 'Crew on 13'])
        self.assertEqual(sorted(signup.event.event_name for signup in row['coming']), ['Coming on 13', 'Coming on 7'])


class InviteOfANewEventTests(TestCase):
    def test_its_times_are_in_utc(self):
        """A file written with local times would name a time zone it doesn't describe."""
        from events import invites
        from events.models import CrewInvite
        CrewInvite.objects.create(person=UserFactory.create(), uid='old@lnldb', summary='Old', sent='',
                                  start=timezone.now(), end=timezone.now())  # not the quiet first run
        group = EventGroup.objects.create(name='Spring Weekend')
        crew_row(group=group, person=person(email='crew@example.com'))
        start = timezone.make_aware(datetime.datetime(2031, 7, 16, 17, 0))
        event = Event2019Factory.create(datetime_start=start, datetime_end=start + DAY / 8, state='confirmed')
        making.settle(event, UserFactory.create(), group)
        mail.outbox = []
        invites.send()
        message, = mail.outbox
        invite, = [part.get_payload(decode=True) for part in message.attachments if isinstance(part, Message)]
        self.assertIn(b'DTSTART:20310716T210000Z', invite)
        self.assertIn(b'DTEND:20310717T000000Z', invite)


class ProjectionCleanupListTests(TestCase):
    def test_a_name_the_machine_has_no_letters_for(self):
        projector = ServiceFactory.create(category=Category.objects.create(name='Projection', is_projection=True))
        event = Event2019Factory.create(event_name='Amélie 天気の子')
        ServiceInstance.objects.create(event=event, service=projector)
        with tempfile.TemporaryDirectory() as folder:
            file = os.path.join(folder, 'events.csv')
            call_command('projection_cleanup', 'list', file, stdout=io.StringIO())
            with open(file, encoding='utf-8-sig', newline='') as given:
                self.assertEqual([row['name'] for row in csv.DictReader(given)], ['Amélie 天気の子'])


class CanceledWithCostsBilledTests(TestCase):
    def setUp(self):
        start = timezone.now() + 7 * DAY
        self.event = Event2019Factory.create(state=State.REVIEWED, costs_billed=True, datetime_start=start,
                                             datetime_end=start + DAY / 8)

    def test_it_is_among_the_called_off_and_not_the_upcoming(self):
        self.assertIn(self.event, LISTS['called-off'].events())
        self.assertNotIn(self.event, LISTS['upcoming'].events())

    def test_canceled_is_said_beside_its_status(self):
        drawn = Template('{% load status_marks %}{{ event|off_mark }}{{ event.status }}').render(
            Context({'event': self.event}))
        self.assertIn('bi-slash-circle', drawn)
        self.assertTrue(drawn.endswith('Canceled · To be billed'), drawn)
        self.assertEqual(next_step(self.event), ('attention', 'Canceled. Reviewed. Not billed yet.'))

    def test_with_nothing_to_bill_it_can_close_before_its_date(self):
        """As the job that closes them does (``jobs.close_unbilled``)."""
        self.event.kind = EventKind.for_purpose(EventKind.Purpose.TEST)
        self.event.kind.billable = False
        self.assertEqual(next_step(self.event)[1], 'Canceled. Reviewed. No bill needed; ready to close.')


class StrikeStillOnTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.event = Event2019Factory.create(state=State.CONFIRMED, datetime_start=now - DAY / 8,
                                             datetime_end=now - DAY / 72)
        self.part = self.event.occurrences.create(name='Strike', start=now - DAY / 72, end=now + DAY / 12)
        crew_row(event=self.event, person=person(), tier=Position.CHIEF)

    def in_lists(self):
        return {name for name in ('upcoming', 'pending-review') if self.event in LISTS[name].events()}

    def test_it_is_not_over(self):
        self.assertEqual(self.in_lists(), {'upcoming'})
        self.assertTrue(next_step(self.event)[1].startswith('Confirmed. On now.'))
        self.assertNotIn('reports', tab_flags(self.event))
        self.assertIn("This event isn't over yet: its last occurrence is still to come or still going.",
                      [caution.text for caution in workflow.warnings_for(self.event, State.REVIEWED)])

    def test_it_is_once_the_strike_ends(self):
        self.part.end = timezone.now() - DAY / 100
        self.part.save()
        self.assertEqual(self.in_lists(), {'pending-review'})
        self.assertIn('Needs billing review.', next_step(self.event)[1])
        self.assertEqual(tab_flags(self.event), {'reports': '1 due'})


class StagehandsHomeTests(TestCase):
    def test_what_they_signed_up_for_is_on_it(self):
        user, now = person(), timezone.now()
        event = Event2019Factory.create(state=State.CONFIRMED, datetime_start=now + DAY, datetime_end=now + 2 * DAY)
        off = Event2019Factory.create(state=State.CANCELLED, datetime_start=now + DAY, datetime_end=now + 2 * DAY)
        for one in (event, off):
            CrewSignup.objects.create(event=one, person=user)
        rows, total = home._my_next_events(user, now)
        self.assertEqual([(row['event'], row['role']) for row in rows], [(event, 'Stagehand')])
        self.assertEqual(total, 1)


class CalledOffNeedsNoChiefTests(TestCase):
    def test_the_calendar_does_not_ask_for_one(self):
        for state, costs_billed, asks in ((State.CONFIRMED, False, True), (State.CANCELLED, False, False),
                                          (State.REVIEWED, True, False)):
            with self.subTest(state=state):
                event = Event2019Factory.create(state=state, costs_billed=costs_billed)
                event.parts_shown = 0
                drawn, = cal._fields([event], chiefs=True)
                self.assertEqual('needsChief' in drawn, asks)


class CalendarNoteInTheLastYearTests(ViewTestCase):
    def test_the_admin_refuses_it(self):
        get_user_model().objects.filter(pk=self.user.pk).update(is_superuser=True)
        for start in ('2027-03-01', '9999-12-31'):
            response = self.client.post(reverse('admin:events_calendarnote_add'), {
                'title': 'No classes', 'start': start, 'end': '9999-12-31', 'audience': 'public'})
            self.assertContains(response, 'Check the year.')
        self.assertFalse(CalendarNote.objects.filter(title='No classes').exists())


class QuoteAcceptedEmailTests(TestCase):
    def test_exec_are_told_nothing_is_confirmed_only_while_it_is_not(self):
        for state, waits in ((State.ACCEPTED, True), (State.CONFIRMED, False)):
            with self.subTest(state=state), mock.patch('events.documents.tell_exec') as tell:
                quote = Document.objects.create(event=Event2019Factory.create(state=state), kind=Document.Kind.QUOTE,
                                                version=1, total=10)
                documents.accept(quote, 'Sam')
                self.assertEqual('Nothing is confirmed' in tell.call_args[0][1], waits)
