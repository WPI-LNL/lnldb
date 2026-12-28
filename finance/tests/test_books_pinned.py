"""
What the books export and import say and write in the places no other test read: every control figure in
``totals.csv``, the hash each logs, and the import's words for a file it can only partly take.

Written before ``finance/books/export.py`` and ``load.py`` were taken apart into smaller functions, as a copy of what
they did then, so none of these could fail on the code as it was.
"""
import csv
import datetime
import hashlib
import io
import json
import zipfile
from decimal import Decimal
from unittest import mock

from django.contrib.contenttypes.models import ContentType
from django.test import TestCase

from finance.books import format as fmt
from finance.books import load
from finance.models import (BooksTransfer, FRLineItem, FundingRequest, ParsedTransaction, ProjectTag, RuleOverride,
                            current_fiscal_year)
from finance.tests import test_books_import as base


def totals(books):
    """``[(figure, of, value)]`` from a books file's totals.csv, leaving out the count and sums of each sheet."""
    books.seek(0)
    rows = csv.DictReader(io.StringIO(zipfile.ZipFile(books).read(fmt.TOTALS).decode('utf-8')))
    return [(r['figure'], r['of'], r['value']) for r in rows
            if r['figure'] != 'rows' and not r['figure'].startswith('sum of ')]


class Fixture(base.ImportFixture):

    def setUp(self):
        self.build()
        self.this_year = 'balances FY%s' % current_fiscal_year()  # the export writes the current year's
        request = FundingRequest.objects.create(name='Film Posters', reference='F.27.16', fiscal_year=2027)
        self.line = FRLineItem.objects.create(funding_request=request, name='Posters',
                                              amount_awarded=Decimal('300.00'))
        ParsedTransaction.objects.filter(pk=self.cost.pk).update(fr_line_target=self.line)


class FiguresTests(Fixture, TestCase):

    def test_every_figure_the_export_writes(self):
        self.assertEqual(totals(base.exported()), [
            ('entries by fund', 'legacy', '90.00'),
            ('entries by funding request line', str(self.line.pk), '-40.00'),
            ('entries by fiscal year', '2027', '90.00'),
            (self.this_year, '226-AG opening_cash', ''),
            (self.this_year, '226-AG cash', ''),
            (self.this_year, '226-AG unfiled', '0.00'),
            (self.this_year, '226-AG fund Legacy', ''),
            (self.this_year, '226-AG fund SGA Budget', '0.00'),
            (self.this_year, '226-AG fund SGA Funding Request', '0.00'),
            (self.this_year, '315-AG opening_cash', ''),
            (self.this_year, '315-AG cash', ''),
            (self.this_year, '315-AG unfiled', '0.00'),
            (self.this_year, '315-AG fund SGA Mandatory Transfer', ''),
        ])

    def test_figures_are_in_order_whatever_order_the_entries_come_in(self):
        """The newest entry is on no fund and from the year before the rest. Its figures are written first."""
        ParsedTransaction.objects.create(amount=Decimal('-5.00'), effective_date=datetime.date(2026, 3, 1))
        self.assertEqual([row for row in totals(base.exported()) if row[0].startswith('entries by ')], [
            ('entries by fund', '', '-5.00'),
            ('entries by fund', 'legacy', '90.00'),
            ('entries by funding request line', str(self.line.pk), '-40.00'),
            ('entries by fiscal year', '2026', '-5.00'),
            ('entries by fiscal year', '2027', '90.00'),
        ])

    def test_each_log_has_the_hash_of_the_whole_file(self):
        books = base.exported()
        digest = hashlib.sha256(books.getvalue()).hexdigest()
        self.assertEqual(BooksTransfer.objects.get(direction=BooksTransfer.EXPORT).sha256, digest)
        self.assertEqual(books.tell(), 0)
        base.emptied()
        self.new_store()
        _, log = load.load(books, load.Options())
        self.assertEqual(log.sha256, digest)

    def test_figures_by_line_and_balances_that_differ_are_listed(self):
        def change(rows):
            for row in rows:
                if row['figure'] == 'entries by funding request line':
                    row['value'] = '-41.00'
                if (row['figure'], row['of']) == (self.this_year, '226-AG unfiled'):
                    row['value'] = '5.00'
            return rows + [{'figure': 'entries by fiscal year', 'of': '2031', 'value': '7.00'}]
        books = base.edited(base.exported(), {fmt.TOTALS: change})
        base.emptied()
        self.new_store()
        report = load.check(books, load.Options())
        self.assertEqual(report.figures, [
            {'figure': 'entries by fiscal year', 'of': '2031', 'file': '7.00', 'here': ''},
            {'figure': 'entries by funding request line', 'of': str(self.line.pk), 'file': '-41.00',
             'here': '-40.00'}])
        self.assertEqual(report.balances, [{'what': self.this_year + ', 226-AG unfiled', 'file': '5.00',
                                            'here': '0.00'}])


class FilesTests(Fixture, TestCase):

    def test_a_file_two_rows_name_is_in_the_zip_once_and_missing_once(self):
        """Two entries share the receipt in the store, and two more name one the store does not have."""
        kept = self.cost.receipt_file.name
        for name in (kept, 'finance/receipts/lost.pdf', 'finance/receipts/lost.pdf'):
            entry = ParsedTransaction.objects.create(amount=Decimal('-1.00'), effective_date=datetime.date(2026, 10, 5))
            ParsedTransaction.objects.filter(pk=entry.pk).update(receipt_file=name)
        books = zipfile.ZipFile(base.exported())
        self.assertEqual([name for name in books.namelist() if name.startswith(fmt.FILES)], [fmt.FILES + kept])
        self.assertEqual(json.loads(books.read(fmt.MANIFEST))['missing_files'], ['finance/receipts/lost.pdf'])
        self.assertIn("These were named but not found in storage when the file was made: finance/receipts/lost.pdf.",
                      books.read(fmt.README).decode('utf-8'))


class OlderFileTests(Fixture, TestCase):
    """A file from an lnldb whose columns and stored rows are not quite this one's."""

    def test_a_retired_column_is_read_past_and_only_one_never_known_is_named(self):
        books = base.edited(base.exported(), {
            'entries.csv': lambda rows: [dict(r, old_note='x', stray='y') for r in rows]})
        base.emptied()
        with mock.patch.object(fmt.BY_NAME['entries.csv'], 'retired', ('old_note',)):
            report = load.check(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual([warning for warning in report.warnings if 'does not know' in warning], [
            "entries.csv has columns this lnldb does not know, which were left out: stray."])

    def test_a_past_version_with_a_field_this_lnldb_no_longer_has_comes_in_as_it_was(self):
        from reversion.models import Version

        def older(rows):
            return [dict(r, data=r['data'].replace('"fields": {', '"fields": {"gone_field": 7, ')) for r in rows]
        books = base.edited(base.exported(), {'history.csv': older})
        stored = list(csv.DictReader(io.StringIO(zipfile.ZipFile(books).read('history.csv').decode())))
        self.assertIn('"gone_field": 7', stored[0]['data'])
        base.emptied()
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        old = Version.objects.get_for_object_reference(ParsedTransaction, self.cost.pk).get(
            revision__comment='Tape settled')
        self.assertEqual(json.loads(old.serialized_data)[0]['fields']['gone_field'], 7)
        self.assertEqual([note for note in report.notes if 'past versions' in note], [])

    def test_an_override_points_at_the_number_its_record_has_here(self):
        """The file's project is number 50 higher than the same project here, and so is the override's record."""
        project = ProjectTag.objects.create(name='Truss')
        RuleOverride.objects.create(content_type=ContentType.objects.get_for_model(ProjectTag), object_id=project.pk,
                                    rule='odd-project', message='An odd project', reason='It is one')

        def elsewhere(rows):
            return [dict(r, id=str(int(r['id']) + 50)) for r in rows]

        def on_it(rows):
            return [dict(r, record_id=str(int(r['record_id']) + 50)) if r['record_file'] == 'projects.csv' else r
                    for r in rows]
        books = base.edited(base.exported(), {'projects.csv': elsewhere, 'overrides.csv': on_it})
        base.emptied()
        RuleOverride.objects.all().delete()
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(RuleOverride.objects.get(rule='odd-project').object_id, project.pk)


class WordsTests(Fixture, TestCase):

    def test_cells_that_do_not_read_are_counted_for_each_column(self):
        books = base.edited(base.exported(), {
            'entries.csv': lambda rows: [dict(r, amount='forty', id='') for r in rows]})
        base.emptied()
        problems = load.check(books, load.Options()).problems
        self.assertEqual(problems[:2], [
            "entries.csv: '' under id on row 2 can't be read, nor can 2 more in that column.",
            "entries.csv: 'forty' under amount on row 2 can't be read, nor can 2 more in that column."])

    def test_an_override_of_no_record_is_left_out(self):
        books = base.edited(base.exported(), {
            'overrides.csv': lambda rows: [dict(r, record_file='nothing.csv') for r in rows]})
        base.emptied()
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertIn("An override on nothing.csv %s was left out: that record is not imported yet." % self.cost.pk,
                      report.warnings)
