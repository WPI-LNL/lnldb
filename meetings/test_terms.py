"""Each term's weekly meetings: how a row reads, the rooms still to book, a year's terms on the Secretary page,
making a term's meetings and moving them when the row changes, and what the welcome email says of them."""
import datetime
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from events import terms as event_terms
from events.models import CalendarNote, Term
from events.tests.generators import LocationFactory, clear_academic_calendar
from meetings import terms
from meetings.models import MeetingType, TermMeeting

D = datetime.date
T = datetime.time


def term(letter, start, end, year=None):
    return Term.objects.create(term=letter, year=year or start.year, classes_start=start, classes_end=end)


class TermMeetingTests(TestCase):
    def setUp(self):
        clear_academic_calendar(self)
        self.term = term('A', D(2026, 8, 20), D(2026, 10, 9))
        self.gbm = MeetingType.objects.create(name='General', public_name='General Body Meetings (GBMs)')

    def row(self, start, end, **extra):
        return TermMeeting(term=self.term, meeting_type=self.gbm, day=3, start=start, end=end, **extra)

    def test_when_says_the_day_and_times_as_people_do(self):
        self.assertEqual(self.row(T(17), T(18)).when, 'Wednesdays, 5 to 6 PM')
        self.assertEqual(self.row(T(17, 30), T(18, 45)).when, 'Wednesdays, 5:30 to 6:45 PM')
        self.assertEqual(self.row(T(11, 30), T(12, 30)).when, 'Wednesdays, 11:30 AM to 12:30 PM')

    def test_where_is_empty_until_a_room_is_booked(self):
        self.assertEqual(self.row(T(17), T(18)).where, '')
        room = LocationFactory(name='Room 219', available_for_meetings=True)
        self.assertEqual(self.row(T(17), T(18), location=room).where, 'Room 219')

    def test_it_has_to_end_after_it_starts(self):
        with self.assertRaises(ValidationError):
            self.row(T(18), T(17)).full_clean()


class RoomsToBookTests(TestCase):
    def setUp(self):
        clear_academic_calendar(self)
        self.a = term('A', D(2026, 8, 20), D(2026, 10, 9))
        self.b = term('B', D(2026, 10, 19), D(2026, 12, 11))
        self.c = term('C', D(2027, 1, 13), D(2027, 3, 5))
        self.d = term('D', D(2027, 3, 15), D(2027, 5, 5))
        self.e1 = term('E1', D(2027, 5, 20), D(2027, 6, 25))
        self.gbm = MeetingType.objects.create(name='General', public_name='GBMs', public_order=1)
        self.exec = MeetingType.objects.create(name='Exec', public_name='Exec', public_order=2)
        MeetingType.objects.create(name='Training')
        self.room = LocationFactory(name='Room 219', available_for_meetings=True)

    def set(self, for_term, kind, room=True):
        TermMeeting.objects.create(term=for_term, meeting_type=kind, day=3, start=T(17), end=T(18),
                                   location=self.room if room else None)

    def test_over_the_summer_a_and_b_term_need_rooms(self):
        to_book, _ = terms.rooms_to_book(D(2026, 6, 1))
        self.assertEqual([item.term for item in to_book], [self.a, self.b])
        self.assertEqual(to_book[0].missing, [self.gbm, self.exec])
        self.assertEqual(to_book[0].year, 2026)

    def test_during_b_term_c_and_d_term_need_rooms(self):
        self.set(self.b, self.gbm)
        self.set(self.b, self.exec)
        to_book, _ = terms.rooms_to_book(D(2026, 10, 20))
        self.assertEqual([item.term for item in to_book], [self.c, self.d])
        self.assertEqual(to_book[0].year, 2026)

    def test_a_time_with_no_room_still_needs_booking(self):
        self.set(self.a, self.gbm, room=False)
        self.set(self.a, self.exec)
        to_book, _ = terms.rooms_to_book(D(2026, 6, 1))
        self.assertEqual(to_book[0].missing, [self.gbm])

    def test_a_booked_term_and_an_e_term_are_left_out(self):
        for kind in (self.gbm, self.exec):
            self.set(self.c, kind)
            self.set(self.d, kind)
        to_book, _ = terms.rooms_to_book(D(2027, 1, 20))
        self.assertEqual(to_book, [])

    def test_a_type_with_no_public_name_needs_no_room(self):
        self.exec.public_name = ''
        self.exec.save()
        to_book, _ = terms.rooms_to_book(D(2026, 6, 1))
        self.assertEqual(to_book[0].missing, [self.gbm])

    def test_it_says_when_next_years_terms_are_not_typed_in(self):
        _, typed_in_to = terms.rooms_to_book(D(2026, 6, 1))
        self.assertIsNone(typed_in_to)
        _, typed_in_to = terms.rooms_to_book(D(2027, 1, 20))
        self.assertEqual(typed_in_to, D(2027, 6, 25))

    def test_with_no_terms_at_all_it_says_so(self):
        Term.objects.all().delete()
        self.assertEqual(terms.rooms_to_book(D(2026, 6, 1)), ([], D(2026, 6, 1)))

    def test_the_term_to_copy_from_is_the_last_one_with_meetings(self):
        self.assertIsNone(terms.earlier_with_meetings(self.c))
        self.set(self.a, self.gbm)
        self.assertEqual(terms.earlier_with_meetings(self.c), self.a)
        self.set(self.b, self.gbm)
        self.set(self.b, self.exec)
        self.assertEqual(terms.earlier_with_meetings(self.c), self.b)


class YearTests(TestCase):
    def setUp(self):
        clear_academic_calendar(self)
        self.a = term('A', D(2026, 8, 20), D(2026, 10, 9))
        self.b = term('B', D(2026, 10, 19), D(2026, 12, 11))
        self.c = term('C', D(2027, 1, 13), D(2027, 3, 5))
        self.e2 = term('E2', D(2027, 7, 6), D(2027, 8, 9))
        self.next_a = term('A', D(2027, 8, 19), D(2027, 10, 8))
        self.gbm = MeetingType.objects.create(name='General', public_name='GBMs')
        event_terms.forget()

    def test_an_academic_year_runs_from_a_to_e_term_2(self):
        self.assertEqual(event_terms.academic_year(self.b), 2026)
        self.assertEqual(event_terms.academic_year(self.e2), 2026)
        self.assertEqual(list(event_terms.terms_of_year(2026).order_by('classes_start')),
                         [self.a, self.b, self.c, self.e2])

    def test_the_page_opens_on_the_year_of_the_term_now(self):
        self.assertEqual(terms.default_year(D(2026, 12, 20)), 2026)
        self.assertEqual(terms.default_year(D(2027, 7, 1)), 2027)

    def test_each_card_has_its_meetings_what_is_unset_and_its_notes(self):
        TermMeeting.objects.create(term=self.a, meeting_type=self.gbm, day=3, start=T(17), end=T(18))
        wellness = CalendarNote.objects.create(title='Wellness Day', start=D(2026, 9, 25), end=D(2026, 9, 25))
        winter = CalendarNote.objects.create(title='Holiday party', start=D(2026, 12, 18), end=D(2026, 12, 18))
        cards = {card.term.code: card for card in terms.year_cards(2026)}
        self.assertEqual(list(cards), ['A26', 'B26', 'C27', 'E2-27'])
        self.assertEqual([row.meeting_type for row in cards['A26'].meetings], [self.gbm])
        self.assertEqual(cards['A26'].unset, [])
        self.assertEqual(cards['B26'].unset, [self.gbm])
        self.assertEqual(cards['E2-27'].unset, [])
        self.assertEqual(cards['A26'].notes, [wellness])
        # A day in winter break counts in B-Term, so its note is on B's card.
        self.assertEqual(cards['B26'].notes, [winter])

    def test_a_year_of_four_terms_asks_no_more_than_a_year_of_one(self):
        # One that runs from A-Term into B-Term is on both cards
        long = CalendarNote.objects.create(title='Renovation', start=D(2026, 10, 1), end=D(2026, 10, 25))
        CalendarNote.objects.create(title='Wellness Day', start=D(2026, 9, 25), end=D(2026, 9, 25))

        def count(year):
            with CaptureQueriesContext(connection) as queries:
                cards = {card.term.code: card for card in terms.year_cards(year)}
            return len(queries), cards
        count(2026)  # the first look also reads the terms, which are then kept
        (four, cards), (one, later) = count(2026), count(2027)
        self.assertEqual((len(cards), len(later)), (4, 1))
        self.assertEqual(four, one)
        self.assertEqual(([note.title for note in cards['A26'].notes], cards['B26'].notes),
                         (['Wellness Day', 'Renovation'], [long]))
        self.assertEqual(terms.year_cards(2031), [])

    def test_more_weekly_meetings_ask_no_more(self):
        """Counting a row's weeks reads its term, which the year has already loaded."""
        def count():
            with CaptureQueriesContext(connection) as queries:
                cards = terms.year_cards(2026)
            return len(queries), [meeting.week_count for card in cards for meeting in card.meetings]
        TermMeeting.objects.create(term=self.a, meeting_type=self.gbm, day=3, start=T(17), end=T(18))
        count()
        one, weeks = count()
        self.assertEqual(weeks, [7])
        exec_board = MeetingType.objects.create(name='Exec')
        TermMeeting.objects.create(term=self.a, meeting_type=exec_board, day=2, start=T(17), end=T(18))
        TermMeeting.objects.create(term=self.b, meeting_type=self.gbm, day=3, start=T(17), end=T(18))
        self.assertEqual(count(), (one, [7, 7, 8]))


class MakingMeetingsTests(TestCase):
    """Making a weekly meeting's meetings for its term, and moving those still as they were when the row changes."""

    def setUp(self):
        clear_academic_calendar(self)
        # Classes Thursday Aug 20 to Friday Oct 9, 2026.
        self.term = term('A', D(2026, 8, 20), D(2026, 10, 9))
        self.gbm = MeetingType.objects.create(name='General', public_name='GBMs')
        self.room = LocationFactory(name='Room 219', available_for_meetings=True)
        self.other_room = LocationFactory(name='Room 116', available_for_meetings=True)
        self.row = TermMeeting.objects.create(term=self.term, meeting_type=self.gbm, day=3, start=T(17), end=T(18),
                                              location=self.room)

    def test_the_days_are_the_terms_wednesdays(self):
        days = terms.days_of(self.row)
        self.assertEqual((days[0], days[-1], len(days)), (D(2026, 8, 26), D(2026, 10, 7), 7))
        self.assertTrue(all(day.weekday() == 2 for day in days))

    def test_the_preview_shows_notes_past_weeks_and_meetings_already_made(self):
        note = CalendarNote.objects.create(title='Wellness Day', start=D(2026, 9, 9), end=D(2026, 9, 9))
        made = terms.make(self.row, [D(2026, 9, 16)])[0]
        weeks = {week.day: week for week in terms.weeks(self.row, today=D(2026, 9, 1))}
        self.assertFalse(weeks[D(2026, 8, 26)].ticked)
        self.assertTrue(weeks[D(2026, 8, 26)].past)
        # A day with a note stays ticked: the Secretary decides.
        self.assertEqual(weeks[D(2026, 9, 9)].notes, [note])
        self.assertTrue(weeks[D(2026, 9, 9)].ticked)
        self.assertEqual(weeks[D(2026, 9, 16)].already, made)
        self.assertFalse(weeks[D(2026, 9, 16)].ticked)

    def test_making_sets_the_rows_time_room_and_length_and_never_makes_one_twice(self):
        made = terms.make(self.row, [D(2026, 9, 2), D(2026, 9, 9)])
        self.assertEqual(len(made), 2)
        first = made[0]
        self.assertEqual(timezone.localtime(first.datetime).replace(tzinfo=None), datetime.datetime(2026, 9, 2, 17))
        self.assertEqual((first.duration, first.location, first.term_meeting), (datetime.timedelta(hours=1), self.room,
                                                                                self.row))
        self.assertEqual(terms.make(self.row, [D(2026, 9, 2), D(2026, 9, 16)])[0].datetime.date(), D(2026, 9, 16))
        self.assertEqual(self.row.made.count(), 3)

    def test_a_change_moves_only_meetings_to_come_still_as_they_were(self):
        made = terms.make(self.row, terms.days_of(self.row))
        before = terms.snapshot(self.row)
        # One moved by hand to another room; one already past.
        by_hand = made[3]
        by_hand.location = self.other_room
        by_hand.save()
        now = timezone.make_aware(datetime.datetime(2026, 9, 3, 12))
        self.row.day, self.row.start, self.row.end, self.row.location = 1, T(17, 30), T(18, 30), self.other_room
        self.row.save()
        self.assertTrue(terms.moved(before, self.row))
        found = terms.moves(self.row, before, now=now)
        self.assertEqual(found.left, [by_hand])
        self.assertEqual(len(found.to_move), 4)
        meeting, start = found.to_move[0]
        self.assertEqual(meeting, made[2])
        # Wednesday Sep 9 moves to Monday Sep 7 of the same week.
        self.assertEqual(timezone.localtime(start).replace(tzinfo=None), datetime.datetime(2026, 9, 7, 17, 30))
        terms.move(found)
        meeting.refresh_from_db()
        self.assertEqual((timezone.localtime(meeting.datetime).replace(tzinfo=None), meeting.location),
                         (datetime.datetime(2026, 9, 7, 17, 30), self.other_room))
        made[0].refresh_from_db()
        self.assertEqual(timezone.localtime(made[0].datetime).date(), D(2026, 8, 26))

    def test_a_meeting_never_moves_into_the_past_or_out_of_the_term(self):
        made = terms.make(self.row, [D(2026, 8, 26), D(2026, 9, 2), D(2026, 9, 9)])
        before = terms.snapshot(self.row)
        self.row.day = 1  # Monday
        self.row.save()
        # On Wednesday morning, tonight's meeting can't go back to Monday
        found = terms.moves(self.row, before, now=timezone.make_aware(datetime.datetime(2026, 9, 2, 10)))
        self.assertEqual(([meeting for meeting, _ in found.to_move], found.left), ([made[2]], [made[1]]))
        # Nor can one in the first week go to before classes start
        self.term.classes_start = D(2026, 8, 25)
        self.term.save()
        self.row.refresh_from_db()
        found = terms.moves(self.row, before, now=timezone.make_aware(datetime.datetime(2026, 8, 1)))
        self.assertEqual(found.left, [made[0]])
        # A new room alone moves no one's day, so it reaches one already outside the term too
        self.row.day, self.row.location = 3, self.other_room
        self.row.save()
        self.term.classes_start = D(2026, 9, 1)
        self.term.save()
        self.row.refresh_from_db()
        found = terms.moves(self.row, before, now=timezone.make_aware(datetime.datetime(2026, 8, 1)))
        self.assertEqual([meeting for meeting, _ in found.to_move], made)

    def test_the_meetings_to_move_come_with_their_rooms(self):
        """ The page that offers the move names each meeting's room, and asks nothing more for it. """
        terms.make(self.row, terms.days_of(self.row))
        before = terms.snapshot(self.row)
        self.row.day = 1
        self.row.save()
        found = terms.moves(self.row, before, now=timezone.make_aware(datetime.datetime(2026, 9, 3, 12)))
        self.assertEqual(len(found.to_move), 5)
        with self.assertNumQueries(0):
            self.assertEqual({meeting.location for meeting, _ in found.to_move}, {self.room})

    def test_a_meeting_moved_far_ahead_is_nudged_about_again(self):
        made, = terms.make(self.row, [D(2026, 9, 9)])
        made.notice_nudged = True
        far = timezone.now() + datetime.timedelta(days=30)
        terms.move(terms.Moves(self.row, [(made, far)], []))
        made.refresh_from_db()
        self.assertFalse(made.notice_nudged)

    def test_the_meeting_form_offers_the_terms_weekly_meeting(self):
        from meetings.forms import meeting_defaults
        with mock.patch('meetings.forms.timezone.localdate', return_value=D(2026, 9, 1)):
            entry = meeting_defaults()[str(self.gbm.pk)]
        self.assertEqual(entry['terms'], [{'first': '2026-08-20', 'last': '2026-10-09', 'day': 3, 'start': '17:00',
                                           'location': str(self.room.pk), 'minutes': 60}])
        self.assertNotIn('start', entry)

    def test_a_rows_length_is_from_its_start_to_its_end_wherever_it_is_asked(self):
        # Pinned before the three places that worked it out were made one (terms.between); it passed as they were.
        made = terms.make(self.row, [D(2026, 9, 9), D(2026, 9, 16)])
        before = terms.snapshot(self.row)
        made[0].duration = datetime.timedelta(minutes=90)  # by hand, so it stays
        made[0].save()
        self.row.start, self.row.end = T(11, 30), T(12, 45)
        self.row.save()
        self.assertEqual(terms.length_of(self.row), datetime.timedelta(minutes=75))
        found = terms.moves(self.row, before, now=timezone.make_aware(datetime.datetime(2026, 8, 1)))
        self.assertEqual((found.left, [meeting for meeting, start in found.to_move]), ([made[0]], [made[1]]))
        self.assertEqual(terms.move(found)[0].duration, datetime.timedelta(minutes=75))
        from meetings.forms import meeting_defaults
        with mock.patch('meetings.forms.timezone.localdate', return_value=D(2026, 9, 1)):
            self.assertEqual(meeting_defaults()[str(self.gbm.pk)]['terms'][0]['minutes'], 75)


class WelcomeEmailTests(TestCase):
    """The welcome email takes the term's public meetings, and says where to look when none are set."""

    def setUp(self):
        clear_academic_calendar(self)
        today = timezone.localdate()
        self.term = term('B', today - datetime.timedelta(days=5), today + datetime.timedelta(days=30))
        self.gbm = MeetingType.objects.create(name='Weekly', public_name='General Body Meetings (GBMs)')
        self.room = LocationFactory(name='Room 219', available_for_meetings=True)

    def render(self):
        from types import SimpleNamespace
        from emails import letters
        email = letters.email('welcome', letters.welcome_values(
            SimpleNamespace(first_name='Sam', nickname=None), terms.public_meetings()), ['sam@example.com']).email
        return email.body, email.alternatives[0][0]

    def test_it_lists_the_terms_meetings(self):
        TermMeeting.objects.create(term=self.term, meeting_type=self.gbm, day=3, start=T(17), end=T(18),
                                   location=self.room)
        text, html = self.render()
        self.assertIn('- General Body Meetings (GBMs): Wednesdays, 5 to 6 PM in Room 219\n', text)
        self.assertIn('<strong>General Body Meetings (GBMs)</strong>: Wednesdays, 5 to 6 PM in Room 219', html)

    def test_a_room_not_booked_yet_is_to_be_announced(self):
        TermMeeting.objects.create(term=self.term, meeting_type=self.gbm, day=3, start=T(17), end=T(18))
        text, _ = self.render()
        self.assertIn('Wednesdays, 5 to 6 PM, room to be announced', text)

    def test_with_nothing_set_it_points_to_the_website(self):
        text, html = self.render()
        self.assertIn('Meetings:\nThe days, times and rooms are on our website at https://lnl.wpi.edu/contact', text)
        self.assertIn('lnl.wpi.edu/contact', html)
        self.assertNotIn('AK 219', text)
