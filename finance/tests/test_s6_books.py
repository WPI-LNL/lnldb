"""
The books file fed things that are wrong with it (``finance/books/load.py``): a damaged zip, a hand edit that lost a
row or a column, a number no database can keep. Each is said in the report and leaves the database as it was. Then the
history a second import must not double, and a time written without its zone.
"""
import datetime
import io
import json
import shutil
import tempfile
import zipfile
from decimal import Decimal
from unittest import mock

import reversion
from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.test import TestCase, override_settings
from django.utils import timezone
from reversion.models import Revision, Version

from events.models import Organization
from events.tests.generators import UserFactory
from finance.books import format as fmt
from finance.books import load
from finance.models import MultiBilling, ParsedTransaction, ProjectTag, RuleOverride
from finance.tests.test_books_import import ImportFixture, edited, emptied, exported


def everything():
    """Every finance row, and the history, as plain tuples: what an import that stops must leave as it was."""
    kept = list(apps.get_app_config('finance').get_models(include_auto_created=True)) + [Revision, Version]
    return {model._meta.label: list(model._base_manager.order_by('pk').values_list()) for model in kept}


def without(column, value):
    """A change for ``edited`` that drops the rows with this value in this column."""
    return lambda rows: [row for row in rows if row[column] != value]


class BadFileTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()
        self.books = exported()
        emptied()
        self.new_store()
        self.before = everything()

    def refused(self, books, *words, options=None):
        """An import of this file keeps nothing, changes nothing, and its report says each of these."""
        report, log = load.load(books, options or load.Options())
        self.assertIsNone(log)
        self.assertFalse(report.ok)
        told = '\n'.join(report.problems)
        for said in words:
            self.assertIn(said, told)
        self.assertEqual(everything(), self.before)
        return report

    def test_half_a_file_is_not_a_books_file(self):
        whole = self.books.getvalue()
        self.refused(io.BytesIO(whole[:len(whole) // 2]), 'not a books file')

    def test_a_sheet_damaged_inside_the_zip_is_named(self):
        source, out = zipfile.ZipFile(self.books), io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_STORED) as copy:
            for name in source.namelist():
                copy.writestr(name, source.read(name))
        damaged = out.getvalue().replace(b'Gaffer tape, consumables', b'Gaffer tape, consumablez', 1)
        self.assertNotEqual(damaged, out.getvalue())
        self.refused(io.BytesIO(damaged), 'workday_lines.csv could not be unpacked')

    def test_a_manifest_that_lists_its_files_some_other_way_is_still_read(self):
        manifest = json.loads(zipfile.ZipFile(self.books).read(fmt.MANIFEST))
        for files in (['entries.csv'], None, {'entries.csv': 'abc'}):
            manifest['files'] = manifest['stored_files'] = files
            books = edited(self.books, {fmt.MANIFEST: json.dumps(manifest).encode()})
            self.assertTrue(load.check(books, load.Options()).ok)

    def test_two_rows_with_one_id_are_refused_by_the_database_and_said(self):
        def twice(rows):
            return rows + [dict(rows[0])]
        self.refused(edited(self.books, {'workday_lines.csv': twice}), 'The database refused')

    def test_an_amount_left_empty_is_refused_by_the_database_and_said(self):
        books = edited(self.books, {'workday_lines.csv': lambda rows: [dict(row, net_amount='') for row in rows]})
        self.refused(books, 'The database refused')

    def test_a_number_too_large_or_not_a_number_stops_it_and_is_named(self):
        huge = str(10 ** 30)
        books = edited(self.books, {
            'entries.csv': lambda rows: [dict(rows[0], id=huge)] + rows[1:],
            'events.csv': lambda rows: [dict(row, target_id=huge) for row in rows],
            'workday_lines.csv': lambda rows: [dict(row, net_amount='NaN') for row in rows]})
        self.refused(books, "entries.csv: '%s' under id on row 2 can't be read" % huge,
                     "events.csv: '%s' under target_id" % huge, "workday_lines.csv: 'NaN' under net_amount")

    def test_an_id_that_is_not_a_number_above_zero_stops_it_and_is_named(self):
        """MySQL can't keep a 0, and a row cut short in a sheet whose id comes last has none at all."""
        for wrong in ('0', '-5', ''):
            books = edited(self.books, {'entries.csv': lambda rows: [dict(rows[0], id=wrong)] + rows[1:]})
            self.refused(books, "entries.csv: '%s' under id on row 2 can't be read" % wrong)
        names = ['accounting_date', 'id']
        short = ('%s\r\n2026-10-20\r\n2026-10-20,5\r\n' % ','.join(names)).encode()
        self.refused(edited(self.books, {'workday_lines.csv': short}),
                     "workday_lines.csv: '' under id on row 2 can't be read")

    def test_a_client_with_the_same_number_and_another_name_is_not_it(self):
        Organization.objects.filter(pk=self.client_org.pk).update(name='Someone Else')
        report, log = load.load(self.books, load.Options())
        self.assertIsNone(log)
        self.assertEqual(report.clients, [{'id': self.client_org.pk, 'name': self.client_org.name}])

    def test_a_multibill_of_another_amount_here_is_not_it(self):
        books = edited(self.books, {'entries.csv': lambda rows: [
            dict(row, event='', multibill=str(self.multibill.pk)) if row['event'] else row for row in rows]})
        MultiBilling.objects.filter(pk=self.multibill.pk).update(amount=Decimal('300.01'))
        report, log = load.load(books, load.Options())
        self.assertIsNone(log)
        self.assertEqual(report.multibills, [{'id': self.multibill.pk, 'name': 'Fall films'}])

    def test_a_value_or_a_column_nothing_checks_for_is_said_too(self):
        """Each of these was an error page. Nothing was kept, but nothing said what was wrong either."""
        def without_name(rows):
            return [{k: v for k, v in row.items() if k != 'name'} for row in rows]
        ProjectTag.objects.create(name='Tour')
        with_project = exported()
        self.before = everything()
        for books, change in (
                (self.books, {'workday_lines.csv': lambda rows: [dict(rows[0], net_amount='1' + '0' * 30)] + rows[1:]}),
                (self.books, {'workday_lines.csv': lambda rows: [dict(rows[0], worktags='7')] + rows[1:]}),
                (with_project, {'projects.csv': without_name})):
            with self.assertLogs('finance.books.load', 'ERROR'):
                self.refused(edited(books, change), "met something in the file it can't use")

    def test_a_multibill_a_row_names_that_multibills_csv_lost_stops_it(self):
        books = edited(self.books, {'multibill_events.csv': lambda rows: [dict(row, multibill='99999') for row in rows]})
        self.refused(books, 'multibill_events.csv names multi-bill 99999, which is not in multibills.csv',
                     options=load.Options(take_billing=True))

    def test_a_sheet_without_its_first_column_is_named(self):
        def no_id(rows):
            return [{k: v for k, v in row.items() if k != 'id'} for row in rows]
        self.refused(edited(self.books, {'events.csv': no_id}), 'events.csv has no id column')
        self.refused(edited(self.books, {'entries.csv': no_id}), 'entries.csv has no id column')

    def test_a_refund_of_an_entry_that_is_not_in_the_file_stops_it(self):
        def elsewhere(rows):
            return [dict(row, refund_of='99999') if row['refund_of'] else row for row in rows]
        self.refused(edited(self.books, {'entries.csv': elsewhere}), 'entries.csv points at entries.csv row 99999')

    def test_an_event_a_row_names_that_events_csv_lost_stops_it(self):
        """Filling in target_id is done in a spreadsheet, where a row is easily deleted: the entry must not come in
        linked to nothing."""
        books = edited(self.books, {'events.csv': without('id', str(self.event.pk))})
        self.refused(books, 'entries.csv names event %s, which is not in events.csv' % self.event.pk)

    def test_a_person_a_row_names_that_people_csv_lost_stops_it(self):
        books = edited(self.books, {'people.csv': without('username', 'ttreasurer')})
        report = self.refused(books, "names 'ttreasurer', which is not in people.csv")
        self.assertEqual(len([p for p in report.problems if 'workday_lines.csv names' in p]), 1)

    def test_a_person_only_the_history_or_a_closed_event_names_stops_it_too(self):
        def by_someone(column):
            return lambda rows: [dict(row, **{column: 'gone'}) for row in rows]
        self.refused(edited(self.books, {'revisions.csv': by_someone('by')}),
                     "revisions.csv names 'gone', which is not in people.csv")
        type(self.event).objects.filter(pk=self.event.pk).update(state='reviewed')
        for column in ('closed_by', 'workday_entered_by'):
            self.refused(edited(self.books, {'event_billing.csv': by_someone(column)}),
                         "event_billing.csv names 'gone', which is not in people.csv",
                         options=load.Options(take_billing=True))

    def test_past_versions_whose_change_the_file_lost_are_said(self):
        books = edited(self.books, {'revisions.csv': lambda rows: [dict(row, id='99999') for row in rows]})
        report, log = load.load(books, load.Options())
        self.assertIsNotNone(log)
        self.assertIn('1 past versions are of a change that is not in revisions.csv, and were left out.',
                      report.warnings)

    def test_a_client_a_multibill_names_that_clients_csv_lost_stops_it(self):
        books = edited(self.books, {'clients.csv': without('id', str(self.client_org.pk))})
        self.refused(books, 'multibills.csv names client %s, which is not in clients.csv' % self.client_org.pk,
                     options=load.Options(take_billing=True))

    def test_totals_with_a_short_row_are_still_checked(self):
        totals = zipfile.ZipFile(self.books).read(fmt.TOTALS) + b'rows\r\n'
        report, log = load.load(edited(self.books, {fmt.TOTALS: totals}), load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertIsNotNone(log)

    def test_a_byte_order_mark_and_a_file_nobody_asked_for_do_no_harm(self):
        entries = b'\xef\xbb\xbf' + zipfile.ZipFile(self.books).read('entries.csv')
        books = edited(self.books, {'entries.csv': entries})
        with zipfile.ZipFile(books, 'a') as more:
            more.writestr('notes to self.txt', 'not a sheet')
        books.seek(0)
        report, log = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(ParsedTransaction.objects.count(), 3)

    def test_a_stored_file_named_outside_finances_folder_stops_it(self):
        for name in ('../outside.pdf', 'finance/../../outside.pdf', 'events/attachments/other.pdf',
                     'finance\\..\\outside.pdf'):
            def named(rows, name=name):
                return [dict(row, receipt_file=name) if row['receipt_file'] else row for row in rows]
            self.refused(edited(self.books, {'entries.csv': named}), "is not the name of one of finance's stored files")


class TimeTests(TestCase):

    def test_a_time_written_without_its_zone_is_read_as_utc(self):
        """The file's times are in UTC. One typed in by hand without the Z was read as local time, hours off."""
        field = ParsedTransaction._meta.get_field('created_on')
        self.assertIsInstance(field, models.DateTimeField)
        utc = datetime.timezone.utc
        self.assertEqual(fmt.decode(field, '2026-01-05 10:00:00'), datetime.datetime(2026, 1, 5, 10, tzinfo=utc))
        self.assertEqual(fmt.decode(field, '2026-01-05T10:00:00Z'), datetime.datetime(2026, 1, 5, 10, tzinfo=utc))
        self.assertEqual(fmt.decode(field, '2026-01-05T10:00:00-05:00'), datetime.datetime(2026, 1, 5, 15, tzinfo=utc))


class HistoryAgainTests(ImportFixture, TestCase):

    def setUp(self):
        self.build()

    def test_replacing_the_books_twice_does_not_double_a_projects_history(self):
        """A project is kept when the books are replaced, so its history must be replaced, not added to."""
        with reversion.create_revision():
            reversion.set_comment('Project made')
            project = ProjectTag.objects.create(name='Road cases')
        books = exported()
        self.new_store()
        for _ in range(2):
            report, _log = load.load(books, load.Options(replace=True), file_name='books.zip')
            self.assertTrue(report.ok, report.as_json())
            books.seek(0)
        comments = [v.revision.comment for v in
                    Version.objects.get_for_object_reference(ProjectTag, project.pk).order_by('pk')]
        self.assertEqual(comments.count('Project made'), 1)

    def test_a_project_the_file_has_no_history_of_keeps_its_own(self):
        ProjectTag.objects.create(name='Road cases')
        books = exported()
        with reversion.create_revision():
            project = ProjectTag.objects.get(name='Road cases')
            project.save()
            reversion.set_comment('Kept here')
        self.new_store()
        report, _log = load.load(books, load.Options(replace=True))
        self.assertTrue(report.ok, report.as_json())
        self.assertIn('Kept here', [v.revision.comment for v in
                                    Version.objects.get_for_object_reference(ProjectTag, project.pk)])

    def test_a_person_left_blank_is_blank_in_the_history_too(self):
        """With people left with no one, a past version must not keep the exporting database's number for them, which
        is someone else's here."""
        gone = UserFactory.create(username='leftlnl')
        with reversion.create_revision():
            reversion.set_comment('Settled by someone who has left')
            self.cost.created_by = gone
            self.cost.save()
        books = exported()
        emptied()
        Version.objects.all().delete()
        number = gone.pk
        gone.delete()
        self.new_store()
        report, _log = load.load(books, load.Options(people='blank'))
        self.assertTrue(report.ok, report.as_json())
        old = Version.objects.get_for_object_reference(ParsedTransaction, self.cost.pk).get(
            revision__comment='Settled by someone who has left')
        self.assertNotEqual(json.loads(old.serialized_data)[0]['fields']['created_by'], number)
        self.assertIsNone(json.loads(old.serialized_data)[0]['fields']['created_by'])
        self.assertIsNone(ParsedTransaction.objects.get(pk=self.cost.pk).created_by_id)
        self.assertFalse([note for note in report.notes if 'could not' in note], report.notes)

    def test_the_note_on_a_link_that_cannot_be_pointed_here_says_what_was_done(self):
        """Such a version has its other row numbers pointed here, so it is not "kept as it was"."""
        here = self.cost.lnl_spend_category_id
        books = edited(exported(), {'history.csv': lambda rows: [
            dict(row, data=row['data'].replace('"lnl_spend_category": %s' % here, '"lnl_spend_category": 999'))
            for row in rows]})
        emptied()
        Version.objects.all().delete()
        self.new_store()
        report, _log = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        told = [note for note in report.notes if 'past version' in note]
        self.assertEqual(len(told), 1, report.notes)
        self.assertIn('keeps the number it had', told[0])
        self.assertNotIn('kept as they were', told[0])
        old = Version.objects.get_for_object_reference(ParsedTransaction, self.cost.pk).get(
            revision__comment='Tape settled')
        self.assertEqual(json.loads(old.serialized_data)[0]['fields']['lnl_spend_category'], 999)
        self.assertEqual(ContentType.objects.get_for_model(ParsedTransaction), old.content_type)
        self.assertEqual(Decimal(json.loads(old.serialized_data)[0]['fields']['amount']), Decimal('-40.00'))


class ReplaceTests(ImportFixture, TestCase):

    def test_a_new_number_is_never_one_another_row_of_the_file_has(self):
        self.build()
        RuleOverride.objects.create(content_type=ContentType.objects.get_for_model(ParsedTransaction),
                                    object_id=self.entry.pk, rule='cross-year', reason='Next', pk=self.override.pk + 1)
        books = exported()
        emptied()
        RuleOverride.objects.create(content_type=ContentType.objects.get_for_model(MultiBilling),
                                    object_id=self.multibill.pk, rule='x', reason='Here', pk=self.override.pk)
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertEqual(list(RuleOverride.objects.order_by('pk').values_list('pk', 'reason')), [
            (self.override.pk, 'Here'), (self.override.pk + 1, 'Next'), (self.override.pk + 2, 'Paid back later')])

    def test_nothing_of_the_old_books_is_left_on_the_new_ones(self):
        """The imported rows take the same ids, so an override or a past version left behind would show as theirs."""
        self.build()
        books = exported()
        RuleOverride.objects.create(content_type=ContentType.objects.get_for_model(ParsedTransaction),
                                    object_id=self.cost.pk, rule='cross-year', reason='Only on the old books')
        with reversion.create_revision():
            reversion.set_comment('Only on the old books')
            reversion.add_to_revision(self.cost)
        self.new_store()
        report, log = load.load(books, load.Options(replace=True))
        self.assertTrue(report.ok, report.as_json())
        self.assertFalse(RuleOverride.objects.filter(reason='Only on the old books').exists())
        self.assertEqual({version.revision.comment for version in Version.objects.get_for_object(self.cost)},
                         {'Tape settled', 'Imported from books.zip'})

    def test_refunds_of_each_other_are_named_and_nothing_is_cleared(self):
        """Two entries that each refund the other have no last one to delete first. Clearing the books went round
        for good on them; the count below is what stops this test doing the same."""
        self.build()
        books = exported()
        other = ParsedTransaction.objects.get(pk=self.refund.pk)
        other.pk, other.refund_of = None, self.refund
        other.save()
        ParsedTransaction.objects.filter(pk=self.refund.pk).update(refund_of=other)
        asked, exists = [], models.QuerySet.exists

        def counted(queryset):
            asked.append(queryset)
            if len(asked) > 200:
                raise AssertionError('Still clearing the refunds.')
            return exists(queryset)
        self.new_store()
        with mock.patch.object(models.QuerySet, 'exists', counted):
            report, log = load.load(books, load.Options(replace=True))
        self.assertIsNone(log)
        self.assertIn('refund each other in a loop (%s, %s)' % tuple(sorted([self.refund.pk, other.pk])),
                      ''.join(report.problems))
        self.assertEqual(ParsedTransaction.objects.count(), 4)


class StagedTests(TestCase):

    def test_an_upload_left_more_than_a_day_is_not_read_and_is_cleared(self):
        """Uploads were cleared only when the next one came, so one checked and left could be imported days later."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        with override_settings(MEDIA_ROOT=folder, PRIVATE_MEDIA_ROOT=folder):
            token = load.stage(io.BytesIO(b'a books file'))
            self.assertEqual(load.staged(token).read(), b'a books file')
            later = timezone.now() + datetime.timedelta(hours=load.STAGING_HOURS + 1)
            with mock.patch.object(timezone, 'now', lambda: later):
                self.assertIsNone(load.staged(token))
            self.assertIsNone(load.staged(token))
