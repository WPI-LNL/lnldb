"""WPI's terms and academic days in events/data/, and the load_terms command that adds them."""
import datetime
import importlib
import io

from django.core.management import call_command
from django.test import TestCase

from events.management.commands.load_terms import read_days, read_terms
from events.models import CalendarNote, Term
from events.tests.generators import clear_academic_calendar

D = datetime.date


class TermsFileTests(TestCase):
    """The file itself: every row a term the admin would accept, in order, none overlapping."""

    def test_every_row_is_a_valid_term(self):
        for letter, year, start, end in read_terms():
            term = Term(term=letter, year=year, classes_start=start, classes_end=end)
            term.full_clean(validate_unique=False, validate_constraints=False)

    def test_the_terms_come_in_order_with_no_overlap_or_gap_in_the_letters(self):
        rows = read_terms()
        letters = [letter for letter, _, _, _ in rows]
        self.assertEqual(letters, ['A', 'B', 'C', 'D', 'E1', 'E2'] * (len(rows) // 6))
        for before, after in zip(rows, rows[1:]):
            self.assertLess(before[3], after[2], (before, after))
        self.assertEqual((rows[0][:2], rows[-1][:2]), (('A', 2016), ('E2', 2028)))

    def test_it_agrees_with_the_terms_a_migration_seeded(self):
        seeded = importlib.import_module('events.migrations.0079_seed_2026_27_terms').TERMS
        self.assertLessEqual(set(seeded), set(read_terms()))

    def test_every_day_is_a_valid_public_note(self):
        for title, start, end in read_days():
            CalendarNote(title=title, start=start, end=end, audience='public').full_clean()


class LoadTermsTests(TestCase):
    def setUp(self):
        clear_academic_calendar(self)

    def load(self, *args):
        out = io.StringIO()
        call_command('load_terms', *args, stdout=out)
        return out.getvalue()

    def test_it_adds_every_term_and_day_once(self):
        self.load()
        self.assertEqual(Term.objects.count(), len(read_terms()))
        self.assertEqual(CalendarNote.objects.filter(audience='public').count(), len(read_days()))
        self.assertIn('0 terms added, 0 changed, 0 kept as they were; 0 academic days added', self.load())

    def test_a_dry_run_saves_nothing(self):
        self.assertIn('Dry run, nothing saved: %d terms added' % len(read_terms()), self.load('--dry-run'))
        self.assertFalse(Term.objects.exists() or CalendarNote.objects.exists())

    def test_a_term_typed_in_differently_is_kept_unless_asked(self):
        Term.objects.create(term='A', year=2019, classes_start=D(2019, 8, 21), classes_end=D(2019, 10, 10))
        self.assertIn('A19 kept as it is', self.load())
        self.assertEqual(Term.objects.get(term='A', year=2019).classes_start, D(2019, 8, 21))
        self.assertIn('A19: 2019-08-22 to 2019-10-10, was 2019-08-21', self.load('--update'))
        self.assertEqual(Term.objects.get(term='A', year=2019).classes_start, D(2019, 8, 22))

    def test_a_day_already_there_is_left_alone(self):
        title, start, end = read_days()[0]
        CalendarNote.objects.create(title=title, start=start, end=end, audience='members')
        self.load()
        self.assertEqual(CalendarNote.objects.get(title=title, start=start).audience, 'members')
