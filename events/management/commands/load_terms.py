"""Load WPI's terms and academic days from the files in ``events/data/`` into the database.

``wpi_terms.csv`` has every term from A16 on, with its first and last day of classes from WPI's published academic
calendars; ``wpi_days.csv`` has the days that change classes (holidays, alternate schedules, commencement) for years
not yet in a migration, as public calendar notes. Reference data lives in these files rather than in migrations, so a
new year is a new row and the command run again::

    python manage.py load_terms --dry-run
    python manage.py load_terms

It only adds. A term already in the database with other dates was typed in on purpose (in the admin or the Secretary
page) and is kept; the command lists it, and ``--update`` sets it to the file's dates instead. A note already there
with the same title and first day is left alone. A row's ``note`` column is for whoever reads the file (which printed
calendar a date came from, or one to check); the command doesn't store it.
"""
import csv
import datetime
from collections import Counter
from pathlib import Path

import reversion
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from events.visibility import Visibility

DATA = Path(__file__).resolve().parents[2] / 'data'
TERMS, DAYS = DATA / 'wpi_terms.csv', DATA / 'wpi_days.csv'
#: What loading one row of the terms file did.
ADDED, CHANGED, KEPT = 'added', 'changed', 'kept'


def _day(text):
    return datetime.date.fromisoformat(text)


def read_terms(path=TERMS):
    """``(term, year, classes_start, classes_end)`` for each row of the terms file."""
    with open(path, newline='', encoding='utf-8') as handle:
        return [(row['term'], int(row['year']), _day(row['classes_start']), _day(row['classes_end']))
                for row in csv.DictReader(handle)]


def read_days(path=DAYS):
    """``(title, start, end)`` for each row of the days file."""
    with open(path, newline='', encoding='utf-8') as handle:
        return [(row['title'], _day(row['start']), _day(row['end'])) for row in csv.DictReader(handle)]


class Command(BaseCommand):
    help = "Add WPI's terms and academic days from events/data/ that the database doesn't have yet."

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help="Say what it would do and change nothing.")
        parser.add_argument('--update', action='store_true',
                            help="Set a term already there with other dates to the file's dates.")

    def handle(self, *args, **options):
        dry = options['dry_run']
        with transaction.atomic(), reversion.create_revision():
            reversion.set_comment('Loaded from events/data/ (load_terms)')
            terms = self.add_terms(options['update'], dry)
            notes = self.add_days(dry)
            if dry:
                transaction.set_rollback(True)
        self.stdout.write('%s%d terms added, %d changed, %d kept as they were; %d academic days added.' % (
            'Dry run, nothing saved: ' if dry else '', terms[ADDED], terms[CHANGED], terms[KEPT], notes))

    def add_terms(self, update, dry):
        """Add or change the terms of the file, and count how many were added, changed and kept as they were."""
        counts = Counter()
        for row in read_terms():
            term, what = self.term_from(*row, update=update)
            counts[what] += 1
            if term is None:
                continue
            try:
                term.full_clean()
            except ValidationError as error:
                raise CommandError('%s in %s: %s' % (term.code, TERMS.name, '; '.join(error.messages))) from error
            if not dry:
                term.save()
        return counts

    def term_from(self, letter, year, start, end, update):
        """One row of the file as the ``Term`` to save and what saving it does (``ADDED`` or ``CHANGED``). No term for
        one typed in with other dates and left alone (``KEPT``), nor for one that is there already (None)."""
        from events.models import Term
        term = Term.objects.filter(term=letter, year=year).first()
        if term is None:
            return Term(term=letter, year=year, classes_start=start, classes_end=end), ADDED
        if (term.classes_start, term.classes_end) == (start, end):
            return None, None
        if not update:
            self.stdout.write('%s kept as it is (%s to %s); the file says %s to %s. --update to change it.'
                              % (term.code, term.classes_start, term.classes_end, start, end))
            return None, KEPT
        self.stdout.write('%s: %s to %s, was %s to %s' % (term.code, start, end, term.classes_start, term.classes_end))
        term.classes_start, term.classes_end = start, end
        return term, CHANGED

    def add_days(self, dry):
        """Add the days of the file that aren't notes yet, as public calendar notes. Returns how many."""
        from events.models import CalendarNote
        added = 0
        for title, start, end in read_days():
            if CalendarNote.objects.filter(title=title, start=start).exists():
                continue
            note = CalendarNote(title=title, start=start, end=end, audience=Visibility.PUBLIC)
            note.full_clean()
            added += 1
            if not dry:
                note.save()
        return added
