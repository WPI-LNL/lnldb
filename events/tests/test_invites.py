"""A crew member's calendar entries (events.invites): each rule in docs/plans/crew-invites.md."""
import datetime

from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserPreferences
from data.tests.util import ViewTestCase
from events import invites
from events.cal import generate_ics
from events.models import EventOccurrence, EventRules

from .generators import Event2019Factory, UserFactory, crew_row

HOUR = datetime.timedelta(hours=1)


def day(n, hour=0):
    """A local time n days from now, on the hour."""
    return (timezone.localtime() + datetime.timedelta(days=n)).replace(hour=hour, minute=0, second=0, microsecond=0)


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
    def test_the_crew_email_carries_the_entries_unless_turned_off(self):
        event = Event2019Factory.create(event_name='Spring Show', datetime_start=day(10, 19), datetime_end=day(10, 22))
        EventOccurrence.objects.create(event=event, name='Setup', start=day(9, 18), end=day(9, 21))
        someone = UserFactory.create(email='crew@example.com', is_superuser=False)
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            crew_row(event=event, person=someone, roles=['A1'])
        invite = mail.outbox[0].attachments[-1].get_payload(decode=True)
        self.assertEqual(invite.count(b'BEGIN:VEVENT'), 2)  # the setup, and the show the evening after
        self.assertIn(b'SUMMARY:A1: Spring Show', invite)

        self.client.post(reverse('accounts:preferences'), {'cc_add_email': 'on', 'cc_report_email': 'on',
                                                           'event_edit_email': 'on'})
        self.assertTrue(UserPreferences.objects.get(user=self.user).crew_invites is False)
        UserPreferences.objects.filter(user=someone).update(crew_invites=False)
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            crew_row(event=Event2019Factory.create(), person=someone, roles=['A1'])
        self.assertEqual(len(mail.outbox[0].attachments), 1)  # the workorder only
