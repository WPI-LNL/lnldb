"""Copies of finance's reports kept as they stood, and how a copy's CSV is read back into tables."""
import datetime
from decimal import Decimal

from django.test import SimpleTestCase
from django.urls import reverse

from events.tests.generators import UserFactory
from finance import kept
from finance.models import KeptReport
from finance.reports import Column, Report, Row, Section, as_csv
from finance.tests.test_views import FinanceViewTestCase


class TableTests(SimpleTestCase):

    def report(self, sections):
        columns = [Column('name', 'Name'), Column('amount', 'Amount', Column.MONEY), Column('day', 'Day', Column.DATE)]
        return Report('x', 'X', 'FY27', '', 'fy27', columns, sections)

    def rows(self, *amounts):
        return [Row({'name': '=Gala', 'amount': amount, 'day': datetime.date(2026, 9, 1)}) for amount in amounts]

    def test_one_table(self):
        table, = kept.tables(as_csv(self.report([Section('All', self.rows(Decimal('-1234.50'), Decimal('0'), None))])))
        self.assertEqual((table.title, table.header), ('All', [('Name', False), ('Amount', True), ('Day', False)]))
        self.assertEqual([[words for words, _ in row] for row in table.rows],
                         [['=Gala', '(1,234.50)', '2026-09-01'], ['=Gala', '0.00', '2026-09-01'], ['=Gala', '', '2026-09-01']])

    def test_sections_that_share_columns_and_ones_that_do_not(self):
        sections = [Section('In', self.rows(Decimal('5'))), Section('Out', self.rows(Decimal('7')))]
        self.assertEqual([(table.title, len(table.rows)) for table in kept.tables(as_csv(self.report(sections)))],
                         [('In', 1), ('Out', 1)])
        sections.append(Section('Other', [Row({'note': 'Invented'})], columns=[Column('note', 'Note')]))
        self.assertEqual([(table.title, len(table.header)) for table in kept.tables(as_csv(self.report(sections)))],
                         [('In', 3), ('Out', 3), ('Other', 1)])

    def test_sections_with_nothing_in_them_leave_one_empty_table(self):
        table, = kept.tables(as_csv(self.report([Section('One', []), Section('Two', [])])))
        self.assertEqual((table.title, len(table.header), table.rows), ('', 3, []))

    def test_an_empty_file_has_no_tables(self):
        self.assertEqual(kept.tables(''), [])


class KeptReportTests(FinanceViewTestCase):

    def test_a_copy_stays_as_it_was_and_remembers_what_it_was_made_with(self):
        address = reverse('finance:keep', args=['income-and-spending'])
        self.assertEqual(self.client.post(address).status_code, 403)
        self.grant('view_subledger')
        self.assertEqual(self.client.get(address).status_code, 405)
        # The year and side chosen on an earlier page are in the copy, though not in this address.
        self.client.get(reverse('finance:reports'), {'fy': '2026', 'partition': 'projection'})
        self.assertRedirects(self.client.post(address), reverse('finance:reports'))
        copy = KeptReport.objects.get()
        self.assertEqual((copy.slug, copy.kept_by, copy.address), ('income-and-spending', self.user, 'fy=2026&partition=projection'))
        self.assertIn('Projection only', copy.period)
        self.assertContains(self.client.get(reverse('finance:reports')), 'Kept copies')
        page = reverse('finance:kept', args=[copy.pk])
        self.assertContains(self.client.get(page), "See the report with today's figures")
        self.assertIn('-kept-', self.client.get(page, {'format': 'csv'})['Content-Disposition'])

    def test_a_report_with_a_table_can_be_kept_from_its_page(self):
        self.grant('view_subledger')
        for slug in ('income-and-spending', 'owed-to-lnl', 'overrides'):
            with self.subTest(slug):
                self.assertContains(self.client.get(reverse('finance:report', args=[slug])), 'Keep a copy')
                self.assertEqual(self.client.post(reverse('finance:keep', args=[slug])).status_code, 302)
                self.assertOk(self.client.get(reverse('finance:kept', args=[KeptReport.objects.first().pk])))
        # With no funding request there is no form to keep.
        self.assertNotContains(self.client.get(reverse('finance:report', args=['fr-report-form'])), 'Keep a copy')
        self.assertEqual(self.client.post(reverse('finance:keep', args=['fr-report-form'])).status_code, 404)

    def test_the_admin_shows_a_copys_figures_only_to_somebody_who_can_see_the_books(self):
        copy = KeptReport.objects.create(slug='events', title='Events', period='FY27', filename='events-fy27.csv',
                                         figures='Event\nExample Gala\n', kept_by=UserFactory.create())
        self.user.is_staff = True
        self.user.save()
        self.user.user_permissions.add(kept_permissions('finance', 'view').get())
        page = reverse('admin:finance_keptreport_change', args=[copy.pk])
        self.assertNotContains(self.client.get(page), 'Example Gala')
        self.grant('view_subledger')
        self.assertContains(self.client.get(page), 'Example Gala')

    def test_any_reader_opens_a_copy_and_its_keeper_or_an_officer_deletes_it(self):
        def made(keeper):
            return KeptReport.objects.create(slug='events', title='Events', period='FY27', filename='events-fy27.csv',
                                             figures='Event\n', kept_by=keeper)
        mine, theirs = made(self.user), made(UserFactory.create())
        self.assertEqual(self.client.get(reverse('finance:kept', args=[theirs.pk])).status_code, 403)
        self.grant('view_subledger')
        self.assertOk(self.client.get(reverse('finance:kept', args=[theirs.pk])))

        def delete(copy):
            return self.client.post(reverse('finance:delete-kept', args=[copy.pk])).status_code
        self.assertEqual((delete(mine), delete(theirs)), (302, 403))
        self.user.user_permissions.add(*kept_permissions('finance'))
        self.assertEqual(delete(theirs), 302)


def kept_permissions(app, action='delete'):
    from django.contrib.auth.models import Permission
    return Permission.objects.filter(content_type__app_label=app, codename='%s_keptreport' % action)
