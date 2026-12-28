"""A crew member's calendar entries (events.invites): each rule in docs/plans/crew-invites.md."""
import datetime
from email.message import Message
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events import crew, groups, invites, making
from events.cal import generate_ics
from events.models import BaseEvent, CalendarFollow, CrewInvite, CrewSignup, EventGroup, EventOccurrence, EventRules
from events.states import State

from .generators import Event2019Factory, OrgFactory, UserFactory, crew_row
from .util import DAY, day, person

HOUR = datetime.timedelta(hours=1)


def not_the_first_run():
    """An old invite, so the job sends: on its first run ever it only records what is there."""
    CrewInvite.objects.create(person=UserFactory.create(), uid='old@lnldb', summary='Old', start=day(-30),
                              end=day(-30, 2), sent='')


class EntryTests(TestCase):
    def setUp(self):
        self.person = UserFactory.create(is_superuser=False)
        self.event = Event2019Factory.create(event_name='Spring Show', datetime_start=day(10, 19),
                                             datetime_end=day(10, 22))

    def on(self, *, event=None, **values):
        return crew_row(event=event or self.event, person=self.person, **values)

    def part(self, name, start, end, event=None):
        return EventOccurrence.objects.create(event=event or self.event, name=name, start=start, end=end)

    def times(self, event=None):
        return [(entry.start, entry.end) for entry in invites.entries(self.person, event or self.event)]

    def test_nobody_on_the_crew_gets_none(self):
        self.assertEqual(invites.entries(self.person, self.event), [])

    def test_the_event_itself_with_no_call_time(self):
        self.on(roles=['A1'])
        [entry] = invites.entries(self.person, self.event)
        self.assertEqual((entry.start, entry.end, entry.title), (day(10, 19), day(10, 22), 'A1: Spring Show'))
        self.assertIn('Ask your crew chief when to arrive.', entry.cal_desc())

    def test_a_crew_chief_is_not_told_to_ask_a_crew_chief(self):
        self.on(tier='chief')
        self.assertNotIn('Ask your crew chief', invites.entries(self.person, self.event)[0].cal_desc())

    def test_a_call_time_moves_the_start(self):
        self.on(call_time=day(10, 17))
        [entry] = invites.entries(self.person, self.event)
        self.assertEqual((entry.start, entry.end), (day(10, 17), day(10, 22)))
        self.assertIn('Call time:', entry.cal_desc())
        self.assertNotIn('Ask your crew chief', entry.cal_desc())

    def test_close_pieces_are_one_entry_and_far_ones_two(self):
        self.on()
        self.part('Sound check', day(10, 15), day(10, 16))  # three hours before the show
        self.assertEqual(self.times(), [(day(10, 15), day(10, 22))])
        self.part('Setup', day(9, 18), day(9, 21))
        self.assertEqual(self.times(), [(day(9, 18), day(9, 21)), (day(10, 15), day(10, 22))])
        rules = EventRules.load()
        rules.invite_merge_hours = 2
        rules.save()
        self.assertEqual(len(self.times()), 3)
        uids = [entry.cal_guid() for entry in invites.entries(self.person, self.event)]
        self.assertEqual(len(set(uids)), 3)  # two on one day each keep their own

    def test_a_show_past_midnight_stays_one_entry(self):
        late = Event2019Factory.create(datetime_start=day(10, 20), datetime_end=day(11, 1))
        self.on(event=late)
        self.assertEqual(self.times(late), [(day(10, 20), day(11, 1))])

    def test_only_the_parts_they_are_tied_to(self):
        strike = self.part('Strike', day(11, 9), day(11, 12))
        self.part('Rehearsal', day(9, 18), day(9, 21))
        self.on().occurrences.add(strike)
        [entry] = invites.entries(self.person, self.event)
        self.assertEqual((entry.start, entry.end), (day(11, 9), day(11, 12)))
        self.assertTrue(entry.cal_desc().startswith('Strike: '))

    def test_a_long_window_with_no_parts_is_free_all_day_ends(self):
        rental = Event2019Factory.create(datetime_start=day(10, 12), datetime_end=day(31, 12))
        self.on(event=rental)
        found = invites.entries(self.person, rental)
        self.assertEqual([(entry.start, entry.all_day, entry.free) for entry in found],
                         [(day(10).date(), True, True), (day(31).date(), True, True)])
        self.assertEqual(found[0].cal_end(), day(11).date())
        self.assertIn(b'TRANSP:TRANSPARENT', generate_ics(found, []))
        # A part inside it makes it working time
        self.part('Load in', day(10, 12), day(10, 14), event=rental)
        self.assertFalse(any(entry.all_day for entry in invites.entries(self.person, rental)))

    def test_times_not_known_are_all_day(self):
        unknown = Event2019Factory.create(datetime_start=day(10), datetime_end=day(11, 23), time_unknown=True)
        self.on(event=unknown)
        [entry] = invites.entries(self.person, unknown)
        self.assertEqual((entry.all_day, entry.start, entry.end), (True, day(10).date(), day(11).date()))
        self.assertIn("The times aren't set yet.", entry.cal_desc())

    def test_a_piece_with_no_end_gets_an_hour(self):
        self.on()
        self.part('Sitzprobe', day(8, 10), day(8, 10))
        first = invites.entries(self.person, self.event)[0]
        self.assertEqual((first.start, first.end), (day(8, 10), day(8, 11)))
        self.assertIn("The end time of sitzprobe isn't known.", first.cal_desc())

    def test_two_rows_are_one_set_of_entries(self):
        self.on(tier='chief', roles=['LD'])
        self.on(roles=['A2'])
        [entry] = invites.entries(self.person, self.event)
        self.assertEqual(entry.title, 'Crew chief, LD, A2: Spring Show')
        self.assertEqual(entry.cal_guid(), 'crew-%d-%d-%s@lnldb' % (self.event.pk, self.person.pk,
                                                                     day(10).strftime('%Y%m%d')))


class CrewEmailTests(ViewTestCase):
    def test_the_crew_email_says_the_invite_comes_on_its_own(self):
        event = Event2019Factory.create(event_name='Spring Show', datetime_start=day(10, 19), datetime_end=day(10, 22),
                                        state=State.CONFIRMED)
        someone = UserFactory.create(email='crew@example.com', is_superuser=False)
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            crew_row(event=event, person=someone, roles=['A1'])
        self.assertEqual(mail.outbox[0].attachments, [])
        self.assertIn('Your calendar invite comes in an email of its own.', mail.outbox[0].body)
        self.client.post(reverse('accounts:preferences'), {'cc_add_email': 'on', 'cc_report_email': 'on',
                                                           'event_edit_email': 'on'})
        self.assertFalse(UserPreferences.objects.get(user=self.user).crew_invites)


class JobTests(TestCase):
    """The send-crew-invites job: only what changed, one email for each entry."""

    def setUp(self):
        not_the_first_run()
        self.person = UserFactory.create(email='crew@example.com', is_superuser=False)
        self.event = Event2019Factory.create(event_name='Spring Show', datetime_start=day(10, 19),
                                             datetime_end=day(10, 22), state=State.CONFIRMED)
        self.row = crew_row(event=self.event, person=self.person, roles=['A1'])

    def run_job(self):
        mail.outbox = []
        changed = invites.send()
        return changed, [(m.subject, m.attachments[0].get_payload(decode=True)) for m in mail.outbox]

    def test_new_then_nothing_then_an_update_then_a_cancellation(self):
        changed, sent = self.run_job()
        self.assertEqual((changed, [subject for subject, _ in sent]), (1, ['Calendar: A1: Spring Show']))
        ics = sent[0][1]
        for line in (b'METHOD:REQUEST', b'SEQUENCE:0', b'ORGANIZER;CN="WPI Lens and Lights":mailto:lnl-no-reply@wpi.edu',
                     b'UID:crew-%d-%d-' % (self.event.pk, self.person.pk)):
            self.assertIn(line, ics)
        self.assertEqual(self.run_job(), (0, []))
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_start=day(10, 18))
        changed, sent = self.run_job()
        self.assertEqual([subject for subject, _ in sent], ['Changed: A1: Spring Show'])
        self.assertIn(b'SEQUENCE:1', sent[0][1])
        BaseEvent.objects.filter(pk=self.event.pk).update(state=State.CANCELLED)
        changed, sent = self.run_job()
        self.assertEqual([subject for subject, _ in sent], ['Canceled: A1: Spring Show'])
        self.assertIn(b'METHOD:CANCEL', sent[0][1])
        self.assertIn(b'SEQUENCE:2', sent[0][1])
        self.assertEqual(self.run_job(), (0, []))
        BaseEvent.objects.filter(pk=self.event.pk).update(state=State.CONFIRMED)  # reopened
        self.assertEqual([subject for subject, _ in self.run_job()[1]], ['Calendar: A1: Spring Show'])

    def test_the_first_run_ever_sends_nothing(self):
        CrewInvite.objects.filter(uid='old@lnldb').delete()
        self.assertEqual(self.run_job(), (1, []))
        self.assertEqual(CrewInvite.objects.get().sequence, 0)

    def test_only_confirmed_events_and_each_entry_its_own_email(self):
        BaseEvent.objects.filter(pk=self.event.pk).update(state=State.ACCEPTED)
        self.assertEqual(self.run_job(), (0, []))
        BaseEvent.objects.filter(pk=self.event.pk).update(state=State.CONFIRMED)
        EventOccurrence.objects.create(event=self.event, name='Setup', start=day(9, 18), end=day(9, 21))
        self.assertEqual(len(self.run_job()[1]), 2)

    def test_cancellations_for_whoever_should_no_longer_have_it(self):
        self.run_job()
        UserPreferences.objects.update_or_create(user=self.person, defaults={'crew_invites': False})
        self.assertEqual([subject for subject, _ in self.run_job()[1]], ['Canceled: A1: Spring Show'])
        UserPreferences.objects.filter(user=self.person).update(crew_invites=True)
        self.run_job()
        type(self.person).objects.filter(pk=self.person.pk).update(is_active=False)
        self.assertEqual(len(self.run_job()[1]), 1)
        type(self.person).objects.filter(pk=self.person.pk).update(is_active=True)
        self.run_job()
        self.row.delete()
        self.assertEqual(len(self.run_job()[1]), 1)

    def test_a_move_to_another_day_cancels_and_sends_anew(self):
        self.run_job()
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_start=day(12, 19), datetime_end=day(12, 22))
        self.assertEqual(sorted(subject.split(':')[0] for subject, _ in self.run_job()[1]), ['Calendar', 'Canceled'])

    def test_two_entries_on_one_day_are_both_sent(self):
        EventOccurrence.objects.create(event=self.event, name='Sound check', start=day(10, 9), end=day(10, 10))
        self.assertEqual(len(self.run_job()[1]), 2)

    def test_someone_whose_address_was_taken_off_is_canceled_without_an_email(self):
        self.run_job()
        type(self.person).objects.filter(pk=self.person.pk).update(email='')
        self.assertEqual(self.run_job(), (1, []))
        self.assertTrue(CrewInvite.objects.get(person=self.person).canceled)

    def test_a_deleted_event_still_cancels(self):
        self.run_job()
        self.event.delete()
        changed, sent = self.run_job()
        self.assertEqual([subject for subject, _ in sent], ['Canceled: A1: Spring Show'])


class GroupTests(TestCase):
    def test_a_groups_crew_gets_an_entry_for_each_event(self):
        not_the_first_run()
        person = UserFactory.create(email='lead@example.com', is_superuser=False)
        group = EventGroup.objects.create(name='Robotics Weekend', payer=OrgFactory.create())
        for n in (10, 11, 12):
            groups.join(Event2019Factory.create(event_name='Day %d' % (n - 9), datetime_start=day(n, 9),
                                                datetime_end=day(n, 17), state=State.CONFIRMED), group, person)
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            crew.save_group_position(crew_row(group=group, person=person, tier='chief'), new=True)
        self.assertIn('Your calendar invites come in emails of their own', mail.outbox[0].body)
        mail.outbox = []
        invites.send()
        self.assertEqual(sorted(m.subject for m in mail.outbox),
                         ['Calendar: Crew chief: Day 1', 'Calendar: Crew chief: Day 2', 'Calendar: Crew chief: Day 3'])


class FollowTests(ViewTestCase):
    """Add to my calendar, for anyone who can see an event, and the box on a stagehand sign-up."""

    def setUp(self):
        super().setUp()
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=False, email='member@example.com')
        self.user.refresh_from_db()
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        not_the_first_run()
        self.event = Event2019Factory.create(event_name='Spring Show', datetime_start=day(10, 19),
                                             datetime_end=day(10, 22), state=State.CONFIRMED, visibility='members')
        EventOccurrence.objects.create(event=self.event, name='Prep', start=day(3, 18), end=day(3, 21),
                                       display_on_cal=False)
        self.url = reverse('events:follow', args=[self.event.pk])

    def subjects(self):
        mail.outbox = []
        invites.send()
        return [m.subject for m in mail.outbox]

    def test_add_and_remove(self):
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Add to my calendar')
        self.client.post(self.url)
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), 'Remove from my calendar')
        self.assertEqual(self.subjects(), ['Calendar: Spring Show'])  # not the crew-only prep
        self.assertTrue(CrewInvite.objects.filter(uid__startswith='follow-%d-' % self.event.pk).exists())
        self.client.post(self.url, {'remove': 1})
        self.assertEqual(self.subjects(), ['Canceled: Spring Show'])

    def test_only_while_they_can_see_it(self):
        self.client.post(self.url)
        self.subjects()
        BaseEvent.objects.filter(pk=self.event.pk).update(visibility='officers', visibility_by_hand=True)
        self.assertEqual(self.subjects(), ['Canceled: Spring Show'])
        self.assertEqual(self.client.post(self.url).status_code, 403)

    def test_crew_have_theirs_already(self):
        crew_row(event=self.event, person=self.user, roles=['A1'])
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertNotContains(page, 'Add to my calendar')
        self.assertContains(page, 'In your calendar')
        CalendarFollow.objects.create(event=self.event, person=self.user)
        self.assertEqual(self.subjects(), ['Calendar: A1: Spring Show'] * 2)  # crew get the prep evening too
        self.assertFalse(CrewInvite.objects.filter(uid__startswith='follow-').exists())

    def test_crew_whose_invites_are_off_are_told_where_to_turn_them_on(self):
        crew_row(event=self.event, person=self.user, roles=['A1'])
        UserPreferences.objects.update_or_create(user=self.user, defaults={'crew_invites': False})
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertNotContains(page, 'Add to my calendar')
        self.assertNotContains(page, 'In your calendar')
        self.assertContains(page, 'Your invites are off. Turn them on in <a href="%s">Preferences</a>.'
                            % reverse('accounts:preferences'), html=False)

    def test_not_offered_once_over_or_called_off(self):
        """Nothing would be sent, so there is no button to press."""
        detail = reverse('events:detail', args=[self.event.pk])
        BaseEvent.objects.filter(pk=self.event.pk).update(state=State.CANCELLED)
        self.assertNotContains(self.client.get(detail), 'Add to my calendar')
        BaseEvent.objects.filter(pk=self.event.pk).update(state=State.CONFIRMED, datetime_start=day(-3, 19),
                                                          datetime_end=day(-3, 22))
        EventOccurrence.objects.filter(event=self.event).update(start=day(-4, 18), end=day(-4, 21))
        self.assertNotContains(self.client.get(detail), 'Add to my calendar')
        CalendarFollow.objects.create(event=self.event, person=self.user)  # one followed can still be taken out
        self.assertContains(self.client.get(detail), 'Remove from my calendar')

    def test_a_stagehand_sign_up_ticks_it_and_leaving_takes_it_out(self):
        with mock.patch('events.crew.can_sign_up', return_value=True):
            self.client.post(reverse('events:sign-up', args=[self.event.pk]), {'plan': 'whole', 'calendar': 'on'})
            self.assertTrue(CalendarFollow.objects.filter(event=self.event, person=self.user).exists())
            self.client.post(reverse('events:sign-up', args=[self.event.pk]), {'cancel': 1})
        self.assertFalse(CalendarFollow.objects.exists())

    def test_no_box_for_someone_who_signs_up_without_seeing_the_page(self):
        """A public event takes sign-ups from anyone, but the invite job sends only to those who can see it."""
        self.user.user_permissions.clear()
        BaseEvent.objects.filter(pk=self.event.pk).update(visibility='public', visibility_by_hand=True)
        url = reverse('events:sign-up', args=[self.event.pk])
        with mock.patch('events.crew.can_sign_up', return_value=True):
            self.assertNotContains(self.client.get(url), 'Add it to my calendar')
            self.client.post(url, {'plan': 'whole', 'calendar': 'on'})
        self.assertTrue(CrewSignup.objects.filter(event=self.event, person=self.user).exists())
        self.assertFalse(CalendarFollow.objects.exists())

    def test_the_old_download_is_gone(self):
        self.assertEqual(self.client.get('/db/events/%d/download/ics/' % self.event.pk).status_code, 404)


class InviteOfANewEventTests(TestCase):
    def test_its_times_are_in_utc(self):
        """A file written with local times would name a time zone it doesn't describe."""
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
