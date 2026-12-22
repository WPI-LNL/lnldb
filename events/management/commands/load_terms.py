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
from pathlib import Path

import reversion
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

DATA = Path(__file__).resolve().parents[2] / 'data'
TERMS, DAYS = DATA / 'wpi_terms.csv', DATA / 'wpi_days.csv'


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
        from events.models import CalendarNote, Term

        dry, update = options['dry_run'], options['update']
        added = changed = kept = notes = 0
        with transaction.atomic(), reversion.create_revision():
            reversion.set_comment('Loaded from events/data/ (load_terms)')
            for letter, year, start, end in read_terms():
                term = Term.objects.filter(term=letter, year=year).first()
                if term is None:
                    term = Term(term=letter, year=year, classes_start=start, classes_end=end)
                    added += 1
                elif (term.classes_start, term.classes_end) == (start, end):
                    continue
                elif update:
                    self.stdout.write('%s: %s to %s, was %s to %s' % (term.code, start, end, term.classes_start,
                                                                      term.classes_end))
                    term.classes_start, term.classes_end = start, end
                    changed += 1
                else:
                    self.stdout.write('%s kept as it is (%s to %s); the file says %s to %s. --update to change it.'
                                      % (term.code, term.classes_start, term.classes_end, start, end))
                    kept += 1
                    continue
                try:
                    term.full_clean()
                except ValidationError as error:
                    raise CommandError('%s in %s: %s' % (term.code, TERMS.name, '; '.join(error.messages))) from error
                if not dry:
                    term.save()
            for title, start, end in read_days():
                if CalendarNote.objects.filter(title=title, start=start).exists():
                    continue
                note = CalendarNote(title=title, start=start, end=end, audience='public')
                note.full_clean()
                notes += 1
                if not dry:
                    note.save()
            if dry:
                transaction.set_rollback(True)
        self.stdout.write('%s%d terms added, %d changed, %d kept as they were; %d academic days added.'
                          % ('Dry run, nothing saved: ' if dry else '', added, changed, kept, notes))
