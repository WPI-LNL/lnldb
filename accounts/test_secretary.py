"""The Secretary's *Terms and meetings*: who sees and edits it, a term's days of classes, a new year's terms, a term's
weekly meetings, calendar notes added from it, and the pointer to it on *Membership*."""
import datetime
from unittest import mock

from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import CalendarNote, Term
from events.tests.generators import LocationFactory, clear_academic_calendar
from meetings.models import MeetingType, TermMeeting

D = datetime.date
T = datetime.time


class SecretaryTermsTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        clear_academic_calendar(self)
        self.a = Term.objects.create(term='A', year=2026, classes_start=D(2026, 8, 20), classes_end=D(2026, 10, 9))
        self.b = Term.objects.create(term='B', year=2026, classes_start=D(2026, 10, 19), classes_end=D(2026, 12, 11))
        self.gbm = MeetingType.objects.create(name='Weekly', public_name='General Body Meetings (GBMs)', public_order=1)
        self.exec = MeetingType.objects.create(name='Board', public_name='Open Executive Board Meetings', public_order=2)
        self.room = LocationFactory(name='Room 219', available_for_meetings=True)
        self.grant('change_membership')

    def grant(self, *codenames):
        for codename in codenames:
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        self.user = type(self.user).objects.get(pk=self.user.pk)

    def page(self, year=2026):
        return self.client.get(reverse('accounts:secretary-terms'), {'year': year})

    def test_the_section_shows_the_years_terms_and_their_meetings(self):
        TermMeeting.objects.create(term=self.a, meeting_type=self.gbm, day=3, start=T(17), end=T(18), location=self.room)
        response = self.page()
        self.assertContains(response, 'Terms and meetings, 2026 to 2027')
        self.assertContains(response, 'id="term-A26"')
        self.assertContains(response, 'Wednesdays, 5 to 6 PM')
        self.assertContains(response, 'Room 219')
        # A-Term has no Exec, and B-Term neither public meeting.
        self.assertContains(response, 'Not set', count=3)

    def test_terms_and_meetings_is_a_view_of_the_secretary_tab(self):
        response = self.page()
        self.assertContains(response, '>Membership<')
        self.assertContains(response, 'aria-current="page">Terms and meetings<')
        self.grant('change_term')
        response = self.client.get(reverse('accounts:secretary-term-meetings', args=[self.a.pk]))
        self.assertContains(response, 'aria-current="page">Terms and meetings<')

    def test_membership_points_to_the_rooms_still_to_book(self):
        with mock.patch('meetings.terms.timezone.localdate', return_value=D(2026, 6, 1)):
            response = self.client.get(reverse('accounts:secretary_dashboard'))
        self.assertContains(response, 'A26, B26 have no meeting room yet.')
        self.assertContains(response, reverse('accounts:secretary-terms'))

    def test_without_the_terms_permission_there_is_nothing_to_edit(self):
        response = self.page()
        self.assertNotContains(response, reverse('accounts:secretary-term-meetings', args=[self.a.pk]))
        self.assertOk(self.client.get(reverse('accounts:secretary-term-meetings', args=[self.a.pk])), 403)
        self.assertOk(self.client.get(reverse('accounts:secretary-term', args=[self.a.pk])), 403)
        self.grant('change_term')
        self.assertContains(self.page(), reverse('accounts:secretary-term-meetings', args=[self.a.pk]))

    def test_the_terms_permission_alone_does_not_open_the_secretary_pages(self):
        self.user.user_permissions.clear()
        self.grant('change_term')
        self.assertOk(self.client.get(reverse('accounts:secretary-term', args=[self.a.pk])), 403)

    def test_an_empty_year_offers_to_add_it(self):
        self.grant('change_term', 'add_term')
        response = self.page(2027)
        self.assertContains(response, 'No terms are typed in for 2027 to 2028.')
        self.assertContains(response, reverse('accounts:secretary-add-year') + '?year=2027')

    def test_changing_a_terms_days_of_classes(self):
        self.grant('change_term')
        url = reverse('accounts:secretary-term', args=[self.a.pk])
        page = self.client.get(url)
        self.assertContains(page, '<form')  # a form that can be sent, with its Save
        self.assertContains(page, 'value="Save changes"')
        self.assertContains(page, '&larr; Terms and meetings</a>')
        response = self.client.post(url, {'classes_start': '2026-08-21', 'classes_end': '2026-10-09'})
        self.assertRedirects(response, reverse('accounts:secretary-terms') + '?year=2026#term-A26',
                             fetch_redirect_response=False)
        self.a.refresh_from_db()
        self.assertEqual(self.a.classes_start, D(2026, 8, 21))

    def test_adding_a_year_makes_its_terms_in_the_right_years(self):
        self.grant('change_term', 'add_term')
        url = reverse('accounts:secretary-add-year') + '?year=2027'
        self.assertOk(self.client.get(url))
        response = self.client.post(url, {
            'year': '2027', 'A_start': '2027-08-19', 'A_end': '2027-10-08', 'B_start': '2027-10-18',
            'B_end': '2027-12-10', 'C_start': '2028-01-12', 'C_end': '2028-03-03', 'D_start': '2028-03-13',
            'D_end': '2028-05-03'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(sorted(term.code for term in Term.objects.filter(classes_start__year__gte=2027)),
                         ['A27', 'B27', 'C28', 'D28'])

    def test_adding_a_year_refuses_a_term_already_there_and_half_an_e_term(self):
        self.grant('change_term', 'add_term')
        response = self.client.post(reverse('accounts:secretary-add-year'), {
            'year': '2026', 'A_start': '2026-08-20', 'A_end': '2026-10-09', 'B_start': '2026-10-19',
            'B_end': '2026-12-11', 'C_start': '2027-01-13', 'C_end': '2027-03-05', 'D_start': '2027-03-15',
            'D_end': '2027-05-05', 'E1_start': '2027-05-20'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'A26 is already typed in.')
        self.assertContains(response, 'Give both days of E-Term 1, or neither.')
        self.assertFalse(Term.objects.filter(term='C').exists())

    def meetings_post(self, rows, initial=0):
        data = {'meetings-TOTAL_FORMS': str(len(rows)), 'meetings-INITIAL_FORMS': str(initial),
                'meetings-MIN_NUM_FORMS': '0', 'meetings-MAX_NUM_FORMS': '1000'}
        for i, row in enumerate(rows):
            for key, value in row.items():
                data['meetings-%d-%s' % (i, key)] = value
        return data

    def test_a_new_term_starts_with_a_row_for_each_public_meeting(self):
        self.grant('change_term')
        response = self.client.get(reverse('accounts:secretary-term-meetings', args=[self.a.pk]))
        initial = [form.initial.get('meeting_type') for form in response.context['formset'].forms]
        self.assertEqual(initial, [self.gbm.pk, self.exec.pk])

    def test_saved_meetings_open_with_no_blank_row_under_them(self):
        # As every table of lines does: its Add button makes a row when one is wanted
        TermMeeting.objects.create(term=self.a, meeting_type=self.gbm, day=3, start=T(17), end=T(18), location=self.room)
        self.grant('change_term')
        response = self.client.get(reverse('accounts:secretary-term-meetings', args=[self.a.pk]))
        self.assertEqual([form.instance.meeting_type_id for form in response.context['formset'].forms], [self.gbm.pk])

    def test_the_year_is_chosen_from_the_years_typed_in(self):
        Term.objects.create(term='C', year=2028, classes_start=D(2028, 1, 13), classes_end=D(2028, 3, 3))
        response = self.page()
        self.assertEqual(response.context['years'], [2026, 2027])
        self.assertContains(response, '<option value="2026" selected>2026 to 2027</option>', html=True)

    def test_saving_a_terms_meetings_skips_a_row_left_empty(self):
        self.grant('change_term')
        url = reverse('accounts:secretary-term-meetings', args=[self.a.pk])
        response = self.client.post(url, self.meetings_post([
            {'meeting_type': self.gbm.pk, 'day': '3', 'start': '17:00', 'end': '18:00', 'location': self.room.pk},
            {'meeting_type': self.exec.pk},
        ]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(TermMeeting.objects.filter(term=self.a).values_list('meeting_type', 'location')),
                         [(self.gbm.pk, self.room.pk)])

    def test_a_term_has_one_time_for_each_meeting(self):
        self.grant('change_term')
        url = reverse('accounts:secretary-term-meetings', args=[self.a.pk])
        response = self.client.post(url, self.meetings_post([
            {'meeting_type': self.gbm.pk, 'day': '3', 'start': '17:00', 'end': '18:00'},
            {'meeting_type': self.gbm.pk, 'day': '1', 'start': '17:30', 'end': '18:30'},
        ]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'is in the list twice')
        self.assertFalse(TermMeeting.objects.exists())

    def test_same_as_last_term_fills_in_its_meetings_to_save(self):
        self.grant('change_term')
        TermMeeting.objects.create(term=self.a, meeting_type=self.gbm, day=3, start=T(17), end=T(18), location=self.room)
        url = reverse('accounts:secretary-term-meetings', args=[self.b.pk])
        self.assertContains(self.client.get(url), 'Same as A26')
        response = self.client.get(url, {'copy': self.a.pk})
        form = response.context['formset'].forms[0]
        self.assertEqual((form.initial['meeting_type'], form.initial['location']), (self.gbm.pk, self.room.pk))
        self.assertFalse(TermMeeting.objects.filter(term=self.b).exists())
        # Only the term the page offers is copied. Any other opens with a row for each public type, as with none.
        for other in (self.b.pk, 0, 'x', ''):
            rows = [form.initial for form in self.client.get(url, {'copy': other}).context['formset'].forms]
            self.assertEqual(rows, [{'meeting_type': self.gbm.pk}, {'meeting_type': self.exec.pk}], other)

    def test_last_terms_meetings_saved_unchanged_are_saved(self):
        self.grant('change_term')
        TermMeeting.objects.create(term=self.a, meeting_type=self.gbm, day=3, start=T(17), end=T(18), location=self.room)
        url = reverse('accounts:secretary-term-meetings', args=[self.b.pk]) + '?copy=%d' % self.a.pk
        self.client.post(url, self.meetings_post([
            {'meeting_type': self.gbm.pk, 'day': '3', 'start': '17:00', 'end': '18:00', 'location': self.room.pk}]))
        self.assertEqual(TermMeeting.objects.get(term=self.b).location, self.room)

    def test_two_saved_rows_can_not_swap_kinds(self):
        self.grant('change_term')
        rows = [TermMeeting.objects.create(term=self.a, meeting_type=kind, day=3, start=T(17), end=T(18))
                for kind in (self.gbm, self.exec)]
        response = self.client.post(reverse('accounts:secretary-term-meetings', args=[self.a.pk]), self.meetings_post([
            {'id': row.pk, 'meeting_type': kind.pk, 'day': '3', 'start': '17:00', 'end': '18:00'}
            for row, kind in zip(rows, (self.exec, self.gbm))], initial=2))
        self.assertContains(response, 'Change the days and times there instead')
        # A kind the row above it gives up is free by the time this one is saved
        self.client.post(reverse('accounts:secretary-term-meetings', args=[self.a.pk]), self.meetings_post([
            {'id': rows[0].pk, 'meeting_type': self.gbm.pk, 'day': '3', 'start': '17:00', 'end': '18:00', 'DELETE': 'on'},
            {'id': rows[1].pk, 'meeting_type': self.gbm.pk, 'day': '4', 'start': '17:00', 'end': '18:00'}], initial=2))
        self.assertEqual(list(TermMeeting.objects.values_list('pk', 'meeting_type')), [(rows[1].pk, self.gbm.pk)])

    def test_a_note_added_from_the_page_comes_back_to_it(self):
        self.grant('add_calendarnote')
        back = reverse('accounts:secretary-terms') + '?year=2026#term-A26'
        self.assertContains(self.client.get(reverse('events:calendar-note-new'), {'next': back}),
                            '&larr; Terms and meetings</a>')  # the back link says where it goes
        response = self.client.post(reverse('events:calendar-note-new'), {
            'next': back, 'notes-TOTAL_FORMS': '1', 'notes-INITIAL_FORMS': '0', 'notes-MIN_NUM_FORMS': '0',
            'notes-MAX_NUM_FORMS': '1000', 'notes-0-title': 'Wellness Day', 'notes-0-start': '2026-09-25',
            'notes-0-audience': 'public'})
        self.assertRedirects(response, back, fetch_redirect_response=False)
        self.assertTrue(CalendarNote.objects.filter(title='Wellness Day').exists())


class MakingMeetingsPageTests(ViewTestCase):
    """Making a term's weekly meetings from Terms and meetings, and moving them after a change."""

    def setUp(self):
        super().setUp()
        clear_academic_calendar(self)
        # A term far enough ahead that none of it is past.
        self.term = Term.objects.create(term='C', year=2058, classes_start=D(2058, 1, 14), classes_end=D(2058, 3, 8))
        self.gbm = MeetingType.objects.create(name='Weekly', public_name='GBMs')
        self.room = LocationFactory(name='Room 219', available_for_meetings=True)
        self.other = LocationFactory(name='Room 116', available_for_meetings=True)
        self.row = TermMeeting.objects.create(term=self.term, meeting_type=self.gbm, day=3, start=T(17), end=T(18),
                                              location=self.room)
        for codename in ('change_membership', 'change_term', 'create_mtg', 'edit_mtg'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

    def test_making_needs_permission_to_add_meetings(self):
        self.user.user_permissions.remove(Permission.objects.get(codename='create_mtg'))
        self.assertOk(self.client.get(reverse('accounts:secretary-make-meetings', args=[self.row.pk])), 403)

    def test_the_card_offers_to_make_them_then_counts_them(self):
        url = reverse('accounts:secretary-make-meetings', args=[self.row.pk])
        page = self.client.get(reverse('accounts:secretary-terms'), {'year': 2057})
        self.assertContains(page, url)
        self.assertContains(page, "Make this term's meetings")
        self.client.post(url, {'on': ['2058-01-16', '2058-01-23']})
        self.assertContains(self.client.get(reverse('accounts:secretary-terms'), {'year': 2057}), '2 of 8 made')

    def test_making_the_ticked_weeks(self):
        url = reverse('accounts:secretary-make-meetings', args=[self.row.pk])
        response = self.client.get(url)
        self.assertEqual(len(response.context['weeks']), 8)
        response = self.client.post(url, {'on': ['2058-01-16', '2058-01-23', '2058-01-17', 'nonsense']})
        self.assertRedirects(response, reverse('accounts:secretary-terms') + '?year=2057#term-C58',
                             fetch_redirect_response=False)
        # A Thursday isn't one of the row's days, so it is left out.
        self.assertEqual(sorted(m.datetime.date() for m in self.row.made.all()), [D(2058, 1, 16), D(2058, 1, 23)])

    def test_a_second_click_looks_only_once_it_has_its_turn(self):
        """ The row is locked before the weeks already made are read, so two clicks at once can't both find none. """
        with CaptureQueriesContext(connection) as queries:
            self.client.post(reverse('accounts:secretary-make-meetings', args=[self.row.pk]), {'on': ['2058-01-16']})
        asked = [query['sql'] for query in queries]
        making = max(index for index, sql in enumerate(asked) if sql.startswith('SAVEPOINT')
                     and any(later.startswith('INSERT INTO "meetings_meeting"') for later in asked[index:]))
        self.assertIn('FROM "meetings_termmeeting"', asked[making + 1])
        self.assertTrue(any('FROM "meetings_meeting"' in sql for sql in asked[making + 1:]))

    def save_row(self, **changes):
        row = {'meeting_type': self.gbm.pk, 'day': '3', 'start': '17:00', 'end': '18:00', 'location': self.room.pk,
               'id': self.row.pk}
        row.update(changes)
        data = {'meetings-TOTAL_FORMS': '1', 'meetings-INITIAL_FORMS': '1', 'meetings-MIN_NUM_FORMS': '0',
                'meetings-MAX_NUM_FORMS': '1000'}
        data.update({'meetings-0-%s' % key: value for key, value in row.items()})
        return self.client.post(reverse('accounts:secretary-term-meetings', args=[self.term.pk]), data)

    def test_a_new_room_offers_to_move_the_meetings_and_moves_them(self):
        self.client.post(reverse('accounts:secretary-make-meetings', args=[self.row.pk]),
                         {'on': ['2058-01-16', '2058-01-23']})
        response = self.save_row(location=self.other.pk)
        move_url = reverse('accounts:secretary-term-move', args=[self.term.pk])
        self.assertRedirects(response, move_url, fetch_redirect_response=False)
        self.assertContains(self.client.get(move_url), '2 meetings still at the old day, time and room will move')
        self.client.post(move_url, {'move': '1'})
        self.assertEqual(set(self.row.made.values_list('location', flat=True)), {self.other.pk})

    def test_a_row_corrected_twice_still_offers_to_move_its_meetings(self):
        self.client.post(reverse('accounts:secretary-make-meetings', args=[self.row.pk]), {'on': ['2058-01-16']})
        move_url = reverse('accounts:secretary-term-move', args=[self.term.pk])
        self.save_row(day='1')
        self.assertRedirects(self.save_row(day='1', start='18:00', end='19:00'), move_url, fetch_redirect_response=False)
        self.client.post(move_url, {'move': '1'})
        self.assertEqual(timezone.localtime(self.row.made.get().datetime).replace(tzinfo=None),
                         datetime.datetime(2058, 1, 14, 18))

    def test_a_new_end_time_is_offered_and_saved_with_the_start(self):
        self.client.post(reverse('accounts:secretary-make-meetings', args=[self.row.pk]), {'on': ['2058-01-16']})
        self.save_row(start='18:00', end='19:30')
        move_url = reverse('accounts:secretary-term-move', args=[self.term.pk])
        page = self.client.get(move_url)
        self.assertContains(page, '5:00\xa0PM – 6:00\xa0PM')
        self.assertContains(page, '6:00\xa0PM – 7:30\xa0PM')
        self.client.post(move_url, {'move': '1'})
        self.assertEqual(self.row.made.get().duration, datetime.timedelta(hours=1, minutes=30))

    def test_leaving_them_changes_nothing(self):
        self.client.post(reverse('accounts:secretary-make-meetings', args=[self.row.pk]), {'on': ['2058-01-16']})
        self.save_row(start='18:00', end='19:00')
        self.client.post(reverse('accounts:secretary-term-move', args=[self.term.pk]), {'leave': '1'})
        self.assertEqual(timezone.localtime(self.row.made.get().datetime).hour, 17)

    def test_saving_without_a_change_goes_straight_back(self):
        self.client.post(reverse('accounts:secretary-make-meetings', args=[self.row.pk]), {'on': ['2058-01-16']})
        response = self.save_row()
        self.assertRedirects(response, reverse('accounts:secretary-terms') + '?year=2057#term-C58',
                             fetch_redirect_response=False)
