"""
Event analytics' two reports that came from finance: student organizations against departments with the external wear
percentage, and activity term over term and year over year; and their pages.
"""
import csv
import datetime
import io
from decimal import Decimal

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from analytics import reports
from analytics.reports import activity_trends, as_csv, work_split
from data.tests.util import ViewTestCase
from events.models import Rental
from finance.models import Billing
from finance.reports import Period
from finance.tests.test_activity import TODAY, Catalogue, show, when


# ---------------------------------------------------------------------------
# Student organizations and departments
# ---------------------------------------------------------------------------

class WorkSplitTests(Catalogue, TestCase):
    """
    FY26: Masque's show with lighting and sound ($595 after the 15% discount),
    the Music Department's sound-only show ($300, billed $300), and a show with
    no client and a projector ($100).
    """

    def setUp(self):
        self.build_catalogue()
        self.book(show('Masque Show', when(2026, 2, 1), self.student), self.l2, self.s2)
        concert = self.book(show('Concert', when(2026, 3, 1), self.department), self.s2)
        Billing.objects.create(event=concert, date_billed=datetime.date(2026, 3, 3),
                               amount=Decimal('300.00'))
        self.book(show('Movie', when(2026, 4, 1)), self.dp)
        self.report = work_split(Period.for_fiscal_year(2026, TODAY), TODAY)

    def stats(self):
        return {stat.label: stat.value for stat in self.report.stats}

    def table(self, title):
        return [s for s in self.report.sections if s.title == title][0]

    def test_the_value_of_each_side(self):
        stats = self.stats()
        self.assertEqual(stats['Student organizations'], Decimal('595.00'))
        self.assertEqual(stats['Departments and external'], Decimal('300.00'))
        self.assertEqual(stats['Service value'], Decimal('995.00'))

    def test_the_external_wear_percentage(self):
        """ 300 / (595 + 300), over the work that can be placed. """
        self.assertEqual(self.stats()['External wear percentage'], Decimal('33.5'))

    def test_who_the_work_was_for(self):
        rows = {row.cells['group']: row.cells for row in self.table('Who the work was for').rows}
        self.assertEqual((rows['Student organizations']['events'],
                          rows['Student organizations']['billed']), (1, Decimal('0.00')))
        self.assertEqual(rows['Departments and external']['billed'], Decimal('300.00'))
        self.assertEqual(rows['Not classified']['value'], Decimal('100.00'))

    def test_service_by_service(self):
        rows = {row.cells['category']: row.cells for row in self.table('By service').rows}
        # Masque's lighting: 400 less 15% = 340; sound 300 less 15% = 255.
        self.assertEqual((rows['Lighting']['student'], rows['Lighting']['wear']),
                         (Decimal('340.00'), Decimal('0.0')))
        self.assertEqual((rows['Sound']['student'], rows['Sound']['external'],
                          rows['Sound']['wear']),
                         (Decimal('255.00'), Decimal('300.00'), Decimal('54.1')))
        self.assertEqual(rows['Projection']['unplaced'], Decimal('100.00'))
        self.assertEqual(self.table('By service').total.cells['total'], Decimal('995.00'))

    def test_clients_by_value(self):
        clients = [row.cells['client'] for row in self.table('Clients').rows]
        self.assertEqual(clients, ['Masque', 'Music Department', 'No client on file'])

    def test_unplaced_work_is_a_warning_with_the_range_it_could_make(self):
        warning = self.report.warnings[0]
        self.assertIn('1 event worth $100.00 cannot be placed', warning)
        # (300 + 100) / 995 and 300 / 995.
        self.assertIn('make it 40.2%', warning)
        self.assertIn('student organizations, 30.2%', warning)

    def test_the_csv_writes_each_table_as_a_block(self):
        rows = list(csv.reader(io.StringIO(as_csv(self.report)[1:])))
        self.assertEqual(rows[0], ['Who the work was for'])
        self.assertEqual(rows[1][:3], ['Client type', 'Events', 'Share of events'])
        self.assertIn(['By service'], rows)


# ---------------------------------------------------------------------------
# Activity, term over term and year over year
# ---------------------------------------------------------------------------

class ActivityTrendTests(Catalogue, TestCase):
    """
    A25 (Sep 2025): Masque with L2 and S2, and two hazers.
    C26 (Feb 2026): the Music Department with S2, and a hired line array.
    A26 (Sep 2026): Masque with L2.
    """

    def setUp(self):
        self.build_catalogue()
        self.book(show('Fall Show', when(2025, 9, 10), self.student), self.l2, self.s2, haze=2)
        concert = self.book(show('Concert', when(2026, 2, 10), self.department), self.s2)
        Rental.objects.create(event=concert, name='Line array', cost=Decimal('500.00'),
                              quantity=3)
        self.book(show('Fall Show 2', when(2026, 9, 10), self.student), self.l2)

    def section(self, report, title):
        return [s for s in report.sections if s.title == title][0]

    def cells(self, report, title, line):
        for row in self.section(report, title).rows:
            if row.cells['line'] == line:
                return [row.cells[c.key] for c in report.columns[1:]]
        raise AssertionError('No %r under %s' % (line, title))

    def test_the_columns_are_the_terms_since_the_first_show(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual([c.label for c in report.columns],
                         ['Line', 'A25', 'B25', 'C26', 'D26', 'E26', 'A26 to date',
                          'Change from A25, same dates'])

    def test_who_it_was_for_by_term(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [1, 0, 0, 0, 0, 1, 0])
        self.assertEqual(self.cells(report, 'Who it was for', 'Departments and external'),
                         [0, 0, 1, 0, 0, 0, 0])

    def test_services_count_the_events_that_used_them(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Services', 'Sound'), [1, 0, 1, 0, 0, 0, -1])

    def test_tiers_and_add_ons_count_what_was_booked(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Service tiers and add-ons', 'Hazer (add-on)'),
                         [2, 0, 0, 0, 0, 0, -2])
        self.assertEqual(self.cells(report, 'Service tiers and add-ons', 'Hired-in gear (items)'),
                         [0, 0, 3, 0, 0, 0, 0])

    def test_service_value_year_over_year(self):
        report = activity_trends(2027, 'year', 'value', TODAY)
        self.assertEqual([c.label for c in report.columns],
                         ['Line', 'FY26', 'FY27 to date', 'Change from FY26, same dates'])
        # FY26: (400 + 300 + 50) less 15% = 637.50, and 300. FY27: 400.
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [Decimal('637.50'), Decimal('400.00'), Decimal('-237.50')])
        self.assertEqual(self.cells(report, 'Services', 'Lighting'),
                         [Decimal('382.50'), Decimal('400.00'), Decimal('17.50')])

    def test_clients_beyond_the_top_are_rolled_up(self):
        original = reports.TREND_CLIENTS
        reports.TREND_CLIENTS = 1
        self.addCleanup(setattr, reports, 'TREND_CLIENTS', original)
        report = activity_trends(2027, 'term', 'events', TODAY)
        lines = [row.cells['line'] for row in self.section(report, 'Clients').rows]
        self.assertEqual(lines, ['Masque', '1 other clients'])

    def test_the_headlines_are_the_latest_column(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        stats = {stat.label: (stat.value, stat.sub) for stat in report.stats}
        self.assertEqual(stats['Events, A26 to date'], (1, '1 in A25, same dates'))
        self.assertEqual(stats['External wear percentage, A26 to date'][0], Decimal('0.0'))


# ---------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------

class ReportPageTests(Catalogue, ViewTestCase):

    def setUp(self):
        super().setUp()
        self.build_catalogue()
        self.grant('view_analytics')
        self.book(show('Fall Show', when(2025, 9, 10), self.student), self.l2)

    def grant(self, codename):
        self.user.user_permissions.add(Permission.objects.get(codename=codename))

    def test_both_reports_draw_and_download(self):
        for name, params in (('work-split', {'fy': '2026'}),
                             ('activity', {'fy': '2026', 'by': 'year', 'measure': 'value'}),
                             ('activity', {'fy': '2026'})):
            url = reverse('analytics:%s' % name)
            self.assertOk(self.client.get(url, params))
            response = self.client.get(url, dict(params, format='csv'))
            self.assertIn('attachment; filename="lnl-%s-' % name, response['Content-Disposition'])

    def test_they_need_the_permission(self):
        self.user.user_permissions.clear()
        for name in ('work-split', 'activity'):
            self.assertEqual(self.client.get(reverse('analytics:%s' % name)).status_code, 403)

    def test_the_external_wear_percentage_is_on_the_page(self):
        response = self.client.get(reverse('analytics:work-split'), {'fy': '2026'})
        self.assertContains(response, 'External wear percentage')

    def test_any_dates(self):
        response = self.client.get(reverse('analytics:work-split'), {'from': '2025-09-01', 'to': '2025-09-30'})
        self.assertContains(response, 'Sep 1, 2025')
        response = self.client.get(reverse('analytics:work-split'), {'from': '2025-09-30', 'to': '2025-09-01'})
        self.assertContains(response, 'The first date comes after the last')

    def test_an_unknown_grouping_falls_back_to_terms(self):
        response = self.client.get(reverse('analytics:activity'), {'fy': '2026', 'by': 'decade', 'measure': 'vibes'})
        self.assertContains(response, 'Term over term')

    def test_the_grouping_names_the_file(self):
        response = self.client.get(reverse('analytics:activity'),
                                   {'fy': '2026', 'by': 'year', 'measure': 'value', 'format': 'csv'})
        self.assertIn('lnl-activity-year-value-fy26.csv', response['Content-Disposition'])

    def test_the_old_finance_addresses_follow_them_here(self):
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:report', args=['activity']), {'fy': '2026', 'by': 'year'})
        self.assertRedirects(response, reverse('analytics:activity') + '?fy=2026&by=year', fetch_redirect_response=False)
        response = self.client.get(reverse('finance:report', args=['work-split']))
        self.assertRedirects(response, reverse('analytics:work-split'), fetch_redirect_response=False)

    def test_finances_reports_tab_points_here(self):
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:reports'))
        self.assertNotContains(response, reverse('finance:report', args=['work-split']))
        self.assertContains(response, reverse('analytics:work-split'))
