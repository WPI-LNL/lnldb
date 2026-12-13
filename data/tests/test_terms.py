"""WPI's terms, each starting on a fixed day in the break before it."""
import datetime

from django.test import TestCase

from data.terms import term_for, terms_between


class TermTests(TestCase):

    def test_each_term_starts_on_its_day(self):
        cases = [((2026, 1, 1), 'C26'), ((2026, 3, 9), 'C26'), ((2026, 3, 10), 'D26'),
                 ((2026, 5, 19), 'D26'), ((2026, 5, 20), 'E26'), ((2026, 8, 14), 'E26'),
                 ((2026, 8, 15), 'A26'), ((2026, 10, 14), 'A26'), ((2026, 10, 15), 'B26'),
                 ((2026, 12, 31), 'B26')]
        for day, code in cases:
            self.assertEqual(term_for(datetime.date(*day)).code, code, day)

    def test_a_term_knows_its_dates(self):
        term = term_for(datetime.date(2025, 9, 3))
        self.assertEqual((term.code, term.first, term.last),
                         ('A25', datetime.date(2025, 8, 15), datetime.date(2025, 10, 14)))
        self.assertEqual(term_for(datetime.date(2025, 11, 1)).last, datetime.date(2025, 12, 31))

    def test_the_terms_over_a_stretch(self):
        codes = [t.code for t in terms_between(datetime.date(2025, 7, 1),
                                               datetime.date(2026, 1, 5))]
        self.assertEqual(codes, ['E25', 'A25', 'B25', 'C26'])


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------
