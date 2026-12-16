"""Each term's weekly meetings: how a row reads, the rooms still to book, and a year's terms on the Secretary page."""
import datetime

from django.core.exceptions import ValidationError
from django.test import TestCase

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
        clear_academic_calendar()
        self.addCleanup(event_terms.forget)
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
        clear_academic_calendar()
        self.addCleanup(event_terms.forget)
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
        clear_academic_calendar()
        self.addCleanup(event_terms.forget)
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
