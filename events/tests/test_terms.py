"""WPI's terms: which term a day counts in, the calendars, the event list's term filter and the event page."""
import datetime
import json
from unittest import mock

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from django.test import TestCase

from data.tests.util import ViewTestCase
from events import terms
from events.models import Term

from .generators import Event2019Factory

D = datetime.date
UTC = datetime.timezone.utc


class TermTests(ViewTestCase):
    """The test database has 2026 to 2027 from events/data/ (data/test_runner.py), so these read WPI's real dates."""

    def setUp(self):
        super().setUp()
        terms.forget()

    def tearDown(self):
        terms.forget()
        super().tearDown()

    def code(self, day):
        return terms.term_for(day).code

    def test_a_break_stays_with_the_term_that_just_ended(self):
        self.assertEqual(self.code(D(2026, 10, 12)), 'A26')  # fall break
        self.assertEqual(self.code(D(2027, 3, 8)), 'C27')  # spring break
        self.assertEqual(self.code(D(2027, 5, 14)), 'D27')  # commencement
        self.assertEqual(self.code(D(2027, 6, 30)), 'E1-27')  # between E-Terms

    def test_orientation_is_a_and_winter_splits_at_new_year(self):
        self.assertEqual(self.code(D(2026, 12, 18)), 'B26')  # a holiday social
        self.assertEqual(self.code(D(2027, 1, 5)), 'C27')
        Term.objects.create(term='A', year=2027, classes_start=D(2027, 8, 26), classes_end=D(2027, 10, 15))
        self.assertEqual(self.code(D(2027, 8, 10)), 'A27')  # the day after E-Term 2 ends: orientation
        self.assertEqual(self.code(D(2027, 8, 9)), 'E2-27')

    def test_nothing_is_guessed_where_no_term_is_typed_in(self):
        self.assertIsNone(terms.term_for(D(2025, 12, 20)))
        self.assertIsNone(terms.term_for(D(2026, 8, 15)))  # no E-Term 2 of 2026 to start A26 after
        self.assertEqual(self.code(D(2026, 8, 20)), 'A26')
        self.assertIsNone(terms.term_for(D(2027, 8, 12)))  # E-Term 2 ends with its classes until A27 is typed in
        self.assertIsNone(terms.days_of('C25'))
        self.assertIsNone(terms.days_of('Z9'))
        self.assertEqual([period.code for period in terms.all_terms()][:2], ['E2-27', 'E1-27'])

    def test_a_missing_term_doesnt_stretch_the_one_before(self):
        Term.objects.filter(term='D', year=2027).delete()
        self.assertEqual(terms.term_for(D(2027, 3, 5)).code, 'C27')
        self.assertIsNone(terms.term_for(D(2027, 3, 20)))

    def test_the_same_term_a_year_before(self):
        Term.objects.create(term='A', year=2025, classes_start=D(2025, 8, 21), classes_end=D(2025, 10, 10))
        a26 = terms.term_for(D(2026, 9, 1))
        a25 = terms.year_before(a26)
        self.assertEqual(a25.code, 'A25')
        self.assertIsNone(terms.year_before(terms.term_for(D(2026, 11, 2))))  # no B25
        # Day 43 of A26's classes is day 43 of A25's, though they began a day apart.
        self.assertEqual(terms.same_point(a26, D(2026, 10, 2), a25), D(2025, 10, 3))
        # Kept within A25's days.
        self.assertEqual(terms.same_point(a26, D(2026, 8, 1), a25), a25.first)
        self.assertEqual(terms.same_point(a26, D(2026, 12, 1), a25), a25.last)

    def test_the_week_of_a_term_at_both_ends(self):
        # B26's classes run Monday October 19 to Friday December 11, and it counts until C starts on January 1.
        b26 = terms.term_for(D(2026, 11, 2))
        self.assertEqual(terms.weeks_in(b26), 8)
        self.assertEqual(terms.week_of(b26, D(2026, 10, 19)), 1)
        self.assertEqual(terms.week_of(b26, D(2026, 10, 25)), 1)  # Sunday ends the week
        self.assertEqual(terms.week_of(b26, D(2026, 10, 26)), 2)
        self.assertEqual(terms.week_of(b26, D(2026, 12, 13)), 8)  # the Sunday after the last class
        self.assertEqual(terms.week_of(b26, D(2026, 12, 14)), 9)  # after classes
        self.assertEqual(terms.week_of(b26, D(2026, 12, 31)), 9)  # still one step, weeks later
        # C27's classes start on Wednesday January 13, so week 1 is from Monday the 11th, and it counts from January 1.
        c27 = terms.term_for(D(2027, 1, 20))
        self.assertEqual(terms.week_of(c27, D(2027, 1, 1)), 0)  # before classes
        self.assertEqual(terms.week_of(c27, D(2027, 1, 10)), 0)
        self.assertEqual(terms.week_of(c27, D(2027, 1, 11)), 1)

    def test_counts_from_moves_a_cut(self):
        Term.objects.filter(term='B', year=2026).update(counts_from=D(2026, 10, 12))
        terms.forget()
        self.assertEqual(self.code(D(2026, 10, 12)), 'B26')
        self.assertEqual(self.code(D(2026, 10, 11)), 'A26')

    def test_every_day_counts_in_one_term_whatever_counts_from_says(self):
        # B26 asked to count from inside A26's classes, which end on October 9: classes win.
        b26 = Term.objects.get(term='B', year=2026)
        b26.counts_from = D(2026, 9, 29)
        with self.assertRaises(ValidationError) as refused:
            b26.full_clean()
        self.assertIn('counts_from', refused.exception.message_dict)
        b26.save()
        found = terms.periods()
        day = found[0].first
        while day <= found[-1].last:
            self.assertEqual(sum(period.first <= day <= period.last for period in found), 1, day)
            day += terms.DAY
        self.assertEqual((self.code(D(2026, 10, 9)), self.code(D(2026, 10, 10))), ('A26', 'B26'))
        # The day after the classes before end is the earliest it can count from.
        b26.counts_from = D(2026, 10, 10)
        b26.full_clean()

    def test_saving_a_term_is_seen_at_once(self):
        self.assertEqual(self.code(D(2026, 10, 14)), 'A26')
        term = Term.objects.get(term='B', year=2026)
        term.counts_from = D(2026, 10, 13)
        term.save()
        self.assertEqual(self.code(D(2026, 10, 14)), 'B26')

    def test_the_breaks_before_and_after_classes(self):
        period = terms.term_for(D(2026, 12, 18))
        self.assertEqual(period.break_label(D(2026, 12, 18)), 'after classes')
        self.assertEqual(period.break_label(D(2026, 11, 2)), '')

    def test_the_public_calendar_shows_terms_and_breaks(self):
        found = json.loads(self.client.get(reverse('cal:api-public'), {
            'start': '2026-10-01T00:00:00', 'end': '2026-11-01T00:00:00'}).content)
        titles = {entry['title']: entry for entry in found}
        self.assertIn('A-Term ends', titles)
        self.assertIn('B-Term begins', titles)
        self.assertEqual((titles['Fall break']['start'], titles['Fall break']['end']), ('2026-10-10', '2026-10-19'))
        self.assertNotIn('C-Term begins', titles)

    def test_the_event_list_filters_by_term_and_the_event_shows_its_term(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        when = timezone.make_aware(datetime.datetime(2026, 12, 18, 19))
        social = Event2019Factory.create(event_name='Holiday Social', datetime_start=when, datetime_end=when,
                                         visibility='public')
        Event2019Factory.create(event_name='Spring Fling', datetime_start=when.replace(year=2027, month=4),
                                datetime_end=when.replace(year=2027, month=4), visibility='public')
        page = self.client.get(reverse('events:list'), {'status': 'all', 'term': 'b26'})
        self.assertContains(page, 'Holiday Social')
        self.assertNotContains(page, 'Spring Fling')
        self.assertContains(page, '<option value="B26" selected>')
        self.user.is_superuser = True
        self.user.save()
        self.assertContains(self.client.get(reverse('events:detail', args=[social.pk])), 'after classes">B26</span>')
        old = Event2019Factory.create(event_name='Old Gala', datetime_start=when.replace(year=2024),
                                      datetime_end=when.replace(year=2024))
        self.assertNotContains(self.client.get(reverse('events:detail', args=[old.pk])), 'The WPI term')
        self.assertContains(self.client.get(reverse('events:list'), {'status': 'all', 'term': 'B24'}), 'Old Gala')

    def test_a_list_of_events_works_the_terms_out_once(self):
        with mock.patch('events.terms._periods', wraps=terms._periods) as worked:
            for day in (D(2026, 10, 12), D(2027, 3, 8), D(2026, 12, 18)):
                terms.term_for(day)
        self.assertLessEqual(worked.call_count, 1)


class TermCodeTests(TestCase):
    def setUp(self):
        terms.forget()
        self.addCleanup(terms.forget)

    def test_a_term_row_and_its_period_are_written_the_same(self):
        for letter, year, code in (('A', 2026, 'A26'), ('C', 2027, 'C27'), ('E1', 2027, 'E1-27'), ('E2', 2105, 'E2-05')):
            self.assertEqual((Term(term=letter, year=year).code, terms.code_of(letter, year)), (code, code))
        self.assertEqual([str(row) for row in Term.objects.all()], [period.code for period in terms.periods()])

    def test_a_moment_counts_by_its_day_where_lnl_is(self):
        """The test database has 2026 to 2027: 10 PM on New Year's Eve is still B-Term, though the stored time is the
        next day's."""
        self.assertEqual(terms.term_for(datetime.datetime(2027, 1, 1, 3, 0, tzinfo=UTC)).code, 'B26')
        self.assertEqual(terms.term_for(datetime.datetime(2027, 1, 1, 6, 0, tzinfo=UTC)).code, 'C27')
        self.assertEqual(terms.term_for(D(2027, 1, 1)).code, 'C27')

    def test_a_code_and_the_year_before_find_the_same_periods(self):
        b26 = terms.term_for(D(2026, 11, 2))
        self.assertEqual(terms.days_of(' b26 '), (b26.first, b26.last))
        self.assertEqual(terms.days_of('E1-27'), terms.days_of('E127'))
        self.assertIsNone(terms.days_of('B25'))
        self.assertIsNone(terms.days_of(None))
        self.assertEqual(terms.year_before(terms.Period('B', 2027, D(2027, 10, 25), D(2027, 12, 31))), b26)
        self.assertIsNone(terms.year_before(b26))
