"""Analytics' reports: Term and year comparison and Work by client type, which were finance's, clients, charges and crew
by year, the records to check, the tab they are on with its list of events, SGA-funded events and kept copies, and the
Excel workbook."""
import csv
import datetime
import io
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from analytics import reports
from analytics.models import EquipmentType, HourValue, KeptReport, MemberCount, Milestone
from analytics.reports import REPORTS, activity_trends, work_split
from analytics.tests.util import PageShows, new_client
from data.tests.util import ViewTestCase
from events import terms
from analytics.views import TABS
from events.models import (BaseEvent, CCReport, ClientCategory, CrewAttendanceRecord, Event2019, EventArbitrary, EventKind, Hours,
                           Position, Rental)
from events.tests.generators import OrgFactory, UserFactory
from finance.models import Billing, MultiBilling, MultiBillingCharge
from finance.reports import Period, as_csv
from finance.tests.test_activity import TODAY, Catalog, show, type_in_terms, when
from meetings.models import Meeting, MeetingType


class WorkSplitTests(Catalog, TestCase):
    """
    FY26: Masque's show with lighting and sound ($595 after the 15% discount),
    the Music Department's sound-only show ($300, billed $300), and a show with
    no client and a projector ($100).
    """

    def setUp(self):
        self.build_catalog()
        self.book(show('Masque Show', when(2026, 2, 1), self.student), self.l2, self.s2)
        concert = self.book(show('Concert', when(2026, 3, 1), self.department), self.s2)
        Billing.objects.create(event=concert, date_billed=datetime.date(2026, 3, 3),
                               amount=Decimal('300.00'))
        self.book(show('Film', when(2026, 4, 1)), self.dp)
        self.report = work_split(Period.for_fiscal_year(2026, TODAY), TODAY)

    def stats(self):
        return {stat.label: stat.value for stat in self.report.stats}

    def table(self, title):
        return [s for s in self.report.sections if s.title == title][0]

    def test_the_value_of_each_side(self):
        stats = self.stats()
        self.assertEqual(stats['Student organizations'], Decimal('595.00'))
        self.assertEqual(stats['Departments and outside clients'], Decimal('300.00'))
        self.assertEqual(stats['Service value with rental fee'], Decimal('995.00'))

    def test_the_department_and_external_share(self):
        """ 300 / (595 + 300), over the work that can be placed. """
        self.assertEqual(self.stats()['Department and outside share'], Decimal('33.5'))

    def test_charged_stands_beside_value_with_a_share_of_its_own(self):
        """Masque's show is SGA-funded here, so it is worth 700 and charged nothing. The department's is charged its
        300, with the 200 of truss hired in for it apart."""
        Event2019.objects.filter(event_name='Masque Show').update(is_sga_funded=True, uses_new_discounts=True)
        concert = Event2019.objects.get(event_name='Concert')
        Event2019.objects.filter(pk=concert.pk).update(uses_new_discounts=True)
        Rental.objects.create(event=concert, name='Truss', cost=Decimal('200.00'), quantity=1)
        report = work_split(Period.for_fiscal_year(2026, TODAY), TODAY)
        rows = {row.cells['group']: row.cells for row in report.sections[0].rows}
        self.assertEqual((rows['Student organizations']['value'], rows['Student organizations']['charged']),
                         (Decimal('700.00'), Decimal('0.00')))
        department = rows['Departments and outside clients']
        self.assertEqual(department['hired'], Decimal('200.00'))
        self.assertEqual(department['charged'], Decimal('330.00'))  # its sound, and LNL's 15% fee on the truss
        stats = {stat.label: stat.value for stat in report.stats}
        self.assertEqual(stats['Their share of what was charged'], Decimal('100.0'))
        # With the truss left in it is the same here, since only the department was charged anything.
        self.assertIn('. 100.0% with it', next(stat.sub for stat in report.stats if stat.label.startswith('Their')))
        self.assertLess(stats['Department and outside share'], 50)

    def test_outside_clients_stand_apart_once_there_are_any(self):
        theater = OrgFactory.create(name='Example Theater', category=ClientCategory.objects.get(counts_as='external'))
        self.book(show('Gala', when(2026, 3, 5), theater), self.s2)
        report = work_split(Period.for_fiscal_year(2026, TODAY), TODAY)
        rows = {row.cells['group']: row.cells['value'] for row in report.sections[0].rows}
        self.assertEqual((rows['Departments'], rows['Outside clients']), (Decimal('300.00'), Decimal('300.00')))
        self.assertNotIn('Departments and outside clients', rows)

    def test_it_warns_until_a_client_counts_as_lnls_own(self):
        self.assertIn("counts as LNL itself", self.report.warnings[-1])
        OrgFactory.create(name='The Club', category=ClientCategory.objects.get(counts_as='internal'))
        report = work_split(Period.for_fiscal_year(2026, TODAY), TODAY)
        self.assertFalse([warning for warning in report.warnings if "counts as LNL itself" in warning])

    def test_who_the_work_was_for(self):
        rows = {row.cells['group']: row.cells for row in self.table('Who the work was for').rows}
        self.assertEqual((rows['Student organizations']['events'],
                          rows['Student organizations']['billed']), (1, Decimal('0.00')))
        self.assertEqual(rows['Departments and outside clients']['billed'], Decimal('300.00'))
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


class ActivityTrendTests(Catalog, TestCase):
    """
    A25 (Sep 2025): Masque with L2 and S2, and two hazers.
    C26 (Feb 2026): the Music Department with S2, and a hired line array.
    A26 (Sep 2026): Masque with L2.
    """

    def setUp(self):
        type_in_terms()
        self.addCleanup(terms.forget)
        self.build_catalog()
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
                         ['Line', 'A25', 'B25', 'C26', 'D26', 'E1-26', 'E2-26', 'A26 to date',
                          'Change from A25, same point'])

    def test_who_it_was_for_by_term(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [1, 0, 0, 0, 0, 0, 1, 0])
        self.assertEqual(self.cells(report, 'Who it was for', 'Departments and outside clients'),
                         [0, 0, 1, 0, 0, 0, 0, 0])

    def test_a_term_half_over_is_compared_up_to_the_same_point(self):
        """
        TODAY is 43 days after A26's classes began, so A25 counts up to 43 days
        after its own: Oct 3, 2025. A show on Oct 5, 2025 is after that point.
        """
        show('Late Show', when(2025, 10, 5), self.student)
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [2, 0, 0, 0, 0, 0, 1, 0])

    def test_days_with_no_term_have_a_column_of_their_own(self):
        """ July 2025 is before A25, and no E-Term 2 of 2025 is typed in. """
        show('Summer Show', when(2025, 7, 15), self.student)
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual([c.label for c in report.columns][-2:], ['No term', 'Change from A25, same point'])
        self.assertEqual(self.cells(report, 'Who it was for', 'Student organizations'),
                         [1, 0, 0, 0, 0, 0, 1, 1, 0])
        self.assertIn('No term counts 1 event on days no term is typed in for', ' '.join(report.notes))

    def test_services_count_the_events_that_used_them(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Services', 'Sound'), [1, 0, 1, 0, 0, 0, 0, -1])

    def test_tiers_and_add_ons_count_what_was_booked(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        self.assertEqual(self.cells(report, 'Service tiers and add-ons', 'Hazer (add-on)'),
                         [2, 0, 0, 0, 0, 0, 0, -2])
        self.assertEqual(self.cells(report, 'Service tiers and add-ons', 'Sub-rentals (items)'),
                         [0, 0, 3, 0, 0, 0, 0, 0])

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
        self.assertEqual(stats['Events, A26 to date'], (1, '1 in A25, same point'))
        self.assertEqual(stats['Department and outside share, A26 to date'][0], Decimal('0.0'))


class PageTests(PageShows, ViewTestCase):
    """The tab and its pages."""

    def setUp(self):
        super().setUp()
        self.odd = EventArbitrary.objects.create(event=self.film, key_name='Something odd', key_value=Decimal('25'))
        Rental.objects.create(event=self.film, name='Truss', cost=Decimal('100'), quantity=1)
        self.worker = UserFactory.create(first_name='Ada', last_name='Example')
        Hours.objects.create(event=self.film, user=self.worker, hours=Decimal('4'), category=self.lighting)

    def get(self, slug, **params):
        response = self.client.get(reverse('analytics:report', args=[slug]), params)
        self.assertOk(response)
        return response

    def rows(self, slug, title, **params):
        report = self.get(slug, **params).context['report']
        section = next(section for section in report.sections if section.title == title)
        return {row.cells[section.columns[0].key]: row for row in section.rows}

    def test_every_report_is_listed_opens_downloads_and_needs_the_permission(self):
        for slug in REPORTS:
            self.assertEqual(self.client.get(reverse('analytics:report', args=[slug])).status_code, 403, slug)
        self.assertEqual(self.client.get(reverse('analytics:reports')).status_code, 403)
        self.allow('view_analytics', 'view_people')
        listed = self.client.get(reverse('analytics:reports'))
        for slug, report in REPORTS.items():
            self.assertContains(listed, report.title)
            # Its page is headed as the list names it: some reports write their own title.
            self.assertEqual(self.get(slug).context['report'].title, report.title)
            download = self.get(slug, format='csv')
            self.assertIn('attachment; filename="lnl-%s-' % slug, download['Content-Disposition'])
        self.assertEqual(self.client.get(reverse('analytics:report', args=['nothing'])).status_code, 404)

    def test_whoever_reads_finances_reports_may_still_read_the_two_that_moved_and_no_other(self):
        self.allow('view_subledger')
        listed = self.client.get(reverse('analytics:reports'))
        self.assertContains(listed, 'Term and year comparison')
        self.assertNotContains(listed, 'Records to check')
        for slug, report in REPORTS.items():
            status = self.client.get(reverse('analytics:report', args=[slug])).status_code
            self.assertEqual(status, 200 if report.books else 403, slug)

    def test_a_client_types_row_leads_to_its_events_for_whoever_may_open_them(self):
        events = reverse('analytics:report', args=['events'])
        self.allow('view_subledger')
        self.assertNotContains(self.get('work-split', fy='2027'), events)
        self.allow('view_analytics')
        self.assertContains(self.get('work-split', fy='2027'), events)

    def test_the_old_addresses_go_to_the_new_ones_with_what_they_asked_for(self):
        self.allow('view_subledger')
        response = self.client.get(reverse('finance:report', args=['activity']),
                                   {'fy': '2026', 'by': 'year', 'measure': 'value', 'format': 'csv'}, follow=True)
        self.assertIn('lnl-activity-year-value-fy26.csv', response['Content-Disposition'])
        response = self.client.get(reverse('finance:report', args=['work-split']), {'fy': '2026'}, follow=True)
        self.assertContains(response, 'Department and outside share')

    def test_a_reports_period_is_a_fact_under_its_title_and_not_part_of_it(self):
        self.allow('view_analytics')
        self.assertContains(self.get('work-split', fy='2026'), '<h1 class="lnl-page-title">Work by client type</h1>')

    def test_finding_no_client_says_so(self):
        self.allow('view_analytics')
        page = self.get('clients')
        self.assertContains(page, 'data-lnl-find-none="#report-none"')
        self.assertContains(page, 'id="report-none" hidden>No matches.</p>')

    def test_choices_asked_for_wrongly_fall_back(self):
        self.allow('view_analytics')
        page = self.get('activity', fy='1900', by='decade', measure='vibes')
        self.assertContains(page, 'Term over term')
        self.assertContains(page, 'is not a choice here', 3)
        self.assertContains(self.get('work-split', **{'from': '2026-09-01', 'to': 'soon'}), 'Showing the fiscal year instead')
        self.get('clients', years='99')

    def test_clients_are_named_only_for_events_the_reader_may_see(self):
        self.allow('view_analytics')
        clients = self.rows('clients', 'Events')
        self.assertEqual(clients['Masque'].cells['y2027'], 3)
        self.assertEqual(clients["Events you can't see"].cells['y2027'], 1)
        report = self.get('clients').context['report']
        self.assertEqual(report.sections[0].total.cells['y2027'], 4)
        # A row is one line, with who the client counts as in a column of its own, and the totals are tiles at the top.
        self.assertEqual([column.label for column in report.sections[0].columns[:2]], ['Client', 'Client type'])
        self.assertEqual({row.cells.get('type') for row in report.sections[0].rows if row.url},
                         {'Student organizations', 'Departments'})
        self.assertFalse(any(row.note for row in report.sections[0].rows))
        self.assertEqual([(stat.label, stat.value) for stat in report.stats][:2],
                         [('Clients', len([row for row in report.sections[0].rows if row.url])),
                          ('Events', sum(report.sections[0].total.cells['y%d' % year] for year in (2025, 2026, 2027)))])
        self.allow('view_hidden_event')
        self.assertEqual(self.rows('clients', 'Events')['Music Department'].cells['y2027'], 1)

    def test_every_report_with_clients_puts_the_ones_not_seen_on_one_line(self):
        """For either permission that opens them, on the page and in the file, with the totals as they were."""
        unseen = {'activity': {'by': 'year'}, 'work-split': {'fy': '2027'}, 'clients': {}}
        self.allow('view_hidden_event', 'view_analytics')
        # A client with an event anyone sees and one only officers do counts under its name for the first alone.
        self.book(show('Quiet Rehearsal', when(2026, 9, 16), self.student, sensitive=True), self.l2)
        whole = {slug: self.get(slug, **params).context['report'] for slug, params in unseen.items()}
        for permission in ('view_analytics', 'view_subledger'):
            self.user.user_permissions.clear()
            self.allow(permission)
            for slug, params in unseen.items():
                if permission == 'view_subledger' and not REPORTS[slug].books:
                    continue
                with self.subTest(slug, permission=permission):
                    report = self.get(slug, **params).context['report']
                    section, full = (next(section for section in each.sections if section.title in ('Clients', 'Events'))
                                     for each in (report, whole[slug]))
                    name, *_ = (column.key for column in section.columns or report.columns)
                    figure = {'activity': 'p1', 'work-split': 'events', 'clients': 'y2027'}[slug]
                    count = {row.cells[name]: row.cells[figure] for row in section.rows}
                    self.assertEqual(section.rows[-1].cells[name], "Events you can't see")
                    self.assertIsNone(section.rows[-1].url)
                    self.assertEqual((count["Events you can't see"], count['Masque']), (2, 3))
                    self.assertEqual(sum(count.values()), sum(row.cells[figure] for row in full.rows))
                    self.assertEqual({row.cells[name]: row.cells[figure] for row in full.rows}['Masque'], 4)
                    self.assertEqual([(stat.value, stat.sub) for stat in report.stats],
                                     [(stat.value, stat.sub) for stat in whole[slug].stats])

    def test_a_client_with_no_event_the_reader_sees_is_named_nowhere(self):
        self.book(show('Quiet Gala', when(2026, 9, 17), OrgFactory.create(name='Example Donors', workday_fund=110),
                       sensitive=True), self.s2)
        addresses = [(reverse('analytics:report', args=[slug]), {'format': form, 'by': by})
                     for slug in REPORTS for form in ('page', 'csv') for by in ('term', 'year')]
        self.allow('view_analytics')
        for address, params in addresses:
            self.assertNotIn('Example Donors', self.client.get(address, params).content.decode(), (address, params))
        self.allow('view_hidden_event')
        for slug in ('activity', 'work-split', 'clients'):
            self.assertContains(self.get(slug, format='csv'), 'Example Donors')

    def test_charges_by_kind_and_type(self):
        self.allow('view_analytics')
        self.assertEqual(self.rows('charges', 'What it was for')['Not placed'].cells['y2027'], 25)
        self.assertEqual(self.rows('charges', 'Sub-rentals')['Rigging, truss and drape'].cells['y2027'], 100)
        self.assertContains(self.get('charges'), '1 charge needs a person to say what it was for')

    def test_the_events_behind_a_figure_are_listed_narrowed_and_only_by_name_if_you_may_see_them(self):
        self.allow('view_analytics')
        section = self.get('events', fy='2027').context['report'].sections[0]
        names = [row.cells['event'] for row in section.rows]
        # The dinner is hidden from this reader, so it is one line with no name, and still in the total.
        self.assertNotIn('Quiet Dinner', names)
        self.assertEqual(names[-1], "1 event you can't see")
        self.assertEqual(section.total.cells['event'], '%d events' % len(names))
        self.assertEqual(sum(row.cells['value'] for row in section.rows), section.total.cells['value'])
        self.assertContains(self.get('events', fy='2027'), reverse('events:detail', args=[self.film.pk]))
        # Any dates, and every menu a tab has.
        def listed(**params):
            return [row.cells['event'] for row in self.get('events', **params).context['report'].sections[0].rows]
        self.assertEqual(listed(**{'from': '2025-09-01', 'to': '2025-09-30'}), ['Fall Show'])
        self.assertEqual(listed(fy='2027', projection='only'), ['A Film'])
        self.assertEqual(listed(fy='2027', type='internal'), ['Club Picnic'])
        self.assertEqual(listed(fy='2027', client=self.department.pk), [])
        self.allow('view_hidden_event')
        self.assertEqual(listed(fy='2027', client=self.department.pk), ['Quiet Dinner'])
        self.assertIn('Quiet Dinner', listed(fy='2027'))
        response = self.get('events', fy='2027', funding='fundded')
        self.assertContains(response, 'Funding &quot;fundded&quot; is not a choice here')
        # Changing one menu keeps the dates and the other menus.
        response = self.get('events', **{'from': '2025-09-01', 'to': '2025-09-30', 'type': 'student_org'})
        self.assertContains(response, '<input type="hidden" name="from" value="2025-09-01">')
        self.assertContains(response, '<input type="hidden" name="type" value="student_org">')

    def test_a_heading_sorts_its_table_as_the_ledgers_do_and_the_file_follows(self):
        self.allow('view_analytics')

        def listed(**params):
            response = self.get('events', fy='2027', **params)
            return response, [row.cells for row in response.context['report'].sections[0].rows]

        response, built = listed()
        hidden, named = built[-1], built[:-1]
        self.assertEqual(hidden['event'], "1 event you can't see")
        # Every heading is a link, and none has the arrow until one is clicked.
        self.assertContains(response, '<a href="?fy=2027&amp;sort=event&amp;dir=asc#table-1">Event</a>', html=True)
        self.assertNotContains(response, 'fin-sort-arrow')
        self.assertNotContains(response, 'aria-sort')
        # Words run A to Z first, then the other way. The line of what the reader can't see stays last.
        names = sorted((cells['event'] for cells in named), key=str.casefold)
        self.assertEqual([cells['event'] for cells in listed(sort='event')[1]], [*names, hidden['event']])
        response, down = listed(sort='event', dir='desc')
        self.assertEqual([cells['event'] for cells in down], [*reversed(names), hidden['event']])
        self.assertContains(response, 'sort=event&amp;dir=asc#table-1')
        self.assertContains(response, 'aria-sort="descending"')
        # A figure or a date runs largest or newest first.
        response, by_value = listed(sort='value')
        values = [cells['value'] for cells in by_value[:-1]]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertGreater(len(set(values)), 1)
        self.assertContains(response, 'fin-sort-arrow', 1)
        self.assertContains(response, 'sort=value&amp;dir=asc#table-1')
        days = [cells['day'] for cells in listed(sort='day')[1][:-1]]
        self.assertEqual(days, sorted(days, reverse=True))
        # A column no table has changes nothing.
        response, same = listed(sort='date')
        self.assertEqual(same, built)
        self.assertNotContains(response, 'fin-sort-arrow')
        # The file is in the order the page was.
        file = self.client.get(reverse('analytics:report', args=['events']),
                               {'fy': '2027', 'sort': 'event', 'dir': 'desc', 'format': 'csv'}).content.decode()
        places = [file.index(name) for name in reversed(names)]
        self.assertEqual(places, sorted(places))

    def test_a_row_of_the_split_leads_to_its_events(self):
        report = work_split(Period.for_fiscal_year(2026, TODAY), TODAY)
        row = next(row for row in report.sections[0].rows if row.cells['group'] == 'Student organizations')
        self.assertEqual(row.url, '%s?from=2025-07-01&to=2026-06-30&type=student_org' % reverse(
            'analytics:report', args=['events']))
        self.allow('view_analytics', 'view_hidden_event')
        self.assertEqual(len(self.client.get(row.url).context['report'].sections[0].rows), row.cells['events'])

    def test_sga_funded_work_is_on_one_page(self):
        self.allow('view_analytics', 'view_hidden_event')
        self.assertEqual(self.get('sga', fy='2027').context['report'].sections[0].rows, [])
        Event2019.objects.filter(event_name__in=('Fall Show 2', 'Quiet Dinner')).update(
            is_sga_funded=True, uses_new_discounts=True)
        fall = BaseEvent.objects.get(event_name='Fall Show 2')
        Hours.objects.create(event=fall, user=self.worker, hours=Decimal('3'))
        Hours.objects.create(event=fall, user=self.worker, hours=Decimal('900'))  # a typing mistake, left out
        report = self.get('sga', fy='2027').context['report']
        rows = {row.cells['client']: row for row in report.sections[0].rows}
        mine = rows[self.student.name]
        self.assertEqual((mine.cells['events'], mine.cells['hours']), (1, 3))
        # Nothing is charged for the services, so all the value is not charged.
        self.assertEqual((mine.cells['charged'], mine.cells['left']), (0, mine.cells['value']))
        self.assertIn('client=%d' % self.student.pk, mine.url)
        self.assertIn('funding=funded', mine.url)
        stats = {stat.label: stat.value for stat in report.stats}
        self.assertEqual((stats['SGA-funded events'], stats['Clients'], stats['Crew-hours']), (2, 2, 3))
        self.assertEqual(stats['Service value with rental fee'], sum(row.cells['value'] for row in rows.values()))
        # A reader who can't see the dinner gets it on one line with no name.
        self.user.user_permissions.remove(*Permission.objects.filter(codename='view_hidden_event'))
        names = [row.cells['client'] for row in self.get('sga', fy='2027').context['report'].sections[0].rows]
        self.assertEqual(names, [self.student.name, "Events you can't see"])

    def test_a_kept_event_activity_says_what_it_counts(self):
        self.allow('view_analytics')
        for measure, words in (('events', 'How many'), ('value', 'Service value')):
            self.client.post(reverse('analytics:keep', args=['activity']) + '?measure=' + measure)
            self.assertTrue(KeptReport.objects.latest('pk').period.endswith(', ' + words))

    def test_a_report_can_be_kept_as_it_stands_and_only_read_by_whoever_saw_as_much(self):
        address = reverse('analytics:keep', args=['events']) + '?fy=2027&type=student_org'
        self.assertEqual(self.client.post(address).status_code, 403)
        self.allow('view_analytics')
        self.assertEqual(self.client.get(address).status_code, 405)
        self.assertRedirects(self.client.post(address, {'note': 'For the budget hearing'}), reverse('analytics:reports'))
        copy = KeptReport.objects.get()
        self.assertEqual((copy.slug, copy.title, copy.kept_by, copy.address, copy.note),
                         ('events', 'Event list', self.user, 'fy=2027&type=student_org', 'For the budget hearing'))
        self.assertTrue(copy.period.endswith(', Student organizations'), copy.period)  # two copies of a report are told apart
        self.assertIn('Fall Show 2', copy.figures)
        self.assertNotIn('Club Picnic', copy.figures)
        # A later change to an event doesn't reach the copy.
        BaseEvent.objects.filter(event_name='Fall Show 2').update(event_name='Renamed Show')
        listed = self.client.get(reverse('analytics:reports'))
        self.assertContains(listed, 'For the budget hearing')
        page = self.client.get(reverse('analytics:kept', args=[copy.pk]))
        self.assertContains(page, 'Fall Show 2')
        self.assertContains(page, "See the report with today's figures")
        self.assertContains(page, reverse('analytics:report', args=['events']) + '?fy=2027&amp;type=student_org')
        kept = self.client.get(reverse('analytics:kept', args=[copy.pk]), {'format': 'csv'})
        self.assertIn('Fall Show 2', kept.content.decode())
        self.assertIn('-kept-', kept['Content-Disposition'])
        # Somebody else reads it only if they may see hidden events and billing, as its keeper might have.
        other = UserFactory.create(is_superuser=False)
        other.user_permissions.add(*Permission.objects.filter(codename='view_analytics'))
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('analytics:kept', args=[copy.pk])).status_code, 403)
        self.assertNotContains(self.client.get(reverse('analytics:reports')), 'Kept copies')
        other.user_permissions.add(*Permission.objects.filter(codename__in=('view_hidden_event', 'view_event_billing')))
        self.assertEqual(self.client.get(reverse('analytics:kept', args=[copy.pk])).status_code, 200)

    def test_a_kept_copy_is_deleted_by_its_keeper_or_an_officer_who_can_read_it(self):

        def made(keeper):
            return KeptReport.objects.create(slug='events', title='Events', period='FY27', filename='events-fy27.csv',
                                             figures='Event\n', kept_by=keeper)

        def delete(copy):
            return self.client.post(reverse('analytics:delete-kept', args=[copy.pk])).status_code

        self.allow('view_analytics')
        mine, theirs = made(self.user), made(UserFactory.create())
        self.assertEqual(self.client.get(reverse('analytics:delete-kept', args=[mine.pk])).status_code, 405)
        self.assertContains(self.client.get(reverse('analytics:reports')), 'Delete</button>', count=1)
        self.assertEqual((delete(mine), delete(theirs)), (302, 403))
        self.allow('delete_keptreport')  # not enough for a copy they can't read
        self.assertEqual(delete(theirs), 403)
        self.allow('view_hidden_event', 'view_event_billing')
        self.assertEqual(delete(theirs), 302)
        self.assertFalse(KeptReport.objects.exists())

    def test_the_admin_shows_a_kept_copys_figures_to_whoever_may_read_it_on_the_site(self):
        copy = KeptReport.objects.create(slug='events', title='Events', period='FY27', filename='events-fy27.csv',
                                         figures='Event,Service value\nInvented Gala,400.00\n', kept_by=self.user)
        page = reverse('admin:analytics_keptreport_change', args=[copy.pk])
        other = UserFactory.create(is_superuser=False, is_staff=True)
        other.user_permissions.add(*Permission.objects.filter(codename__in=('view_keptreport', 'change_keptreport')))
        self.client.force_login(other)
        # Somebody else can still give it a note or delete it, without its figures.
        response = self.client.get(page)
        self.assertContains(response, 'events-fy27.csv')
        self.assertNotContains(response, 'Invented Gala')
        other.user_permissions.add(*Permission.objects.filter(codename__in=('view_hidden_event', 'view_event_billing')))
        self.assertContains(self.client.get(page), 'Invented Gala')
        # Its keeper reads it whatever else they may see.
        self.user.is_staff = True
        self.user.save()
        self.allow('view_keptreport')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(page), 'Invented Gala')

    def test_the_admins_list_of_kept_copies_is_narrowed_by_what_it_shows(self):
        KeptReport.objects.create(slug='events', title='Events', period='FY27', filename='events-fy27.csv',
                                  figures='Event,Service value\nInvented Gala,400.00\n', kept_by=self.user)
        self.user.is_staff = True
        self.user.save()
        self.allow('view_keptreport')
        copies = reverse('admin:analytics_keptreport_changelist')
        self.assertContains(self.client.get(copies, {'slug': 'events'}), 'FY27')
        self.assertEqual(self.client.get(copies, {'figures__contains': 'Gala'}).status_code, 400)

    def test_hired_gear_says_how_often_and_who_paid(self):
        self.allow('view_analytics')
        times = self.rows('charges', 'Times rented')
        self.assertEqual(times['Rigging, truss and drape'].cells['y2027'], 1)
        paid = self.rows('charges', 'Who paid for sub-rentals')
        self.assertEqual(sum(row.cells.get('y2027') or 0 for row in paid.values()), 100)
        Event2019.objects.update(uses_new_discounts=True, is_sga_funded=True)
        self.assertEqual(list(self.rows('charges', 'Who paid for sub-rentals')), ['Clients, on SGA-funded events'])
        Event2019.objects.update(is_sga_funded=False)
        self.assertEqual(list(self.rows('charges', 'Who paid for sub-rentals')), ['Clients, on other events'])

    def test_a_report_of_the_last_few_years_can_end_at_an_earlier_one(self):
        self.allow('view_analytics')
        report = self.get('clients', upto='2026').context['report']
        self.assertEqual([column.label for column in report.columns][-1], 'FY26')

    def test_a_warning_links_to_where_it_is_put_right_for_whoever_may(self):
        self.allow('view_analytics')
        address = reverse('analytics:charges') + '?since=2023'
        self.assertNotContains(self.get('charges', years='5'), address)
        self.allow('edit_analytics')
        self.assertContains(self.get('charges', years='5'), 'href="%s"' % address)
        Hours.objects.create(event=self.film, user=UserFactory.create(), hours=Decimal('5000'))
        self.assertContains(self.get('crew'), 'href="%s?since=2025"' % reverse('analytics:report', args=['checks']))
        self.allow('view_hidden_event')
        self.assertContains(self.get('checks'), '5,000 hours on one row')

    def test_the_bar_has_what_the_report_takes_and_the_tab_hands_its_choices_on(self):
        self.allow('view_analytics')
        # Several years, narrowed as the tabs are, both or neither: a report of one fiscal year has its own menu for it.
        for slug, years, narrowed in (('clients', True, True), ('charges', True, False), ('events', False, True),
                                      ('activity', False, False)):
            response = self.get(slug)
            self.assertEqual([select.name for select in response.context['years']], ['since', 'upto'] * years, slug)
            self.assertEqual([select.name for select in response.context['bar']], ['terms', 'building', 'funding'] * narrowed, slug)
            self.assertEqual('id="analytics-bar"' in response.content.decode(), years or narrowed, slug)
        self.assertEqual(self.get('charges', since='2026', upto='2026').context['report'].period, 'FY26')
        # The list of reports opens each on the years and narrowed as the tab the reader came from, and a report leads back.
        asked = '?since=2026&amp;funding=other"'
        response = self.client.get(reverse('analytics:reports'), {'since': '2026', 'funding': 'other', 'page': '2'})
        self.assertContains(response, reverse('analytics:report', args=['clients']) + asked)
        self.assertContains(self.get('clients', since='2026', funding='other'), reverse('analytics:reports') + asked)

    def test_a_films_row_has_the_projection_bar_and_its_word(self):
        self.allow('view_analytics', 'view_hidden_event')
        self.film.kind = EventKind.objects.get(purpose='film')
        self.film.save()
        Hours.objects.create(event=self.film, user=UserFactory.create(), hours=Decimal('5000'))
        self.assertContains(self.get('checks'), 'lnl-row-projection', count=1)
        self.assertContains(self.get('checks'), 'visually-hidden')

    def test_picking_a_year_lets_go_of_the_dates(self):
        """Dates win over the year, so they are never sent with it."""
        self.allow('view_analytics')
        page = self.get('work-split', fy='2026', **{'from': '2025-09-01', 'to': '2025-10-01'}).content.decode()
        years = page[page.index('<select id="f-fy"'):]
        self.assertNotIn('name="from"', years[:years.index('</form>')])
        self.assertIn('href="?fy=2026"', page)

    def test_every_table_is_under_a_heading(self):
        self.allow('view_analytics')
        self.assertContains(self.get('crew'), '<h2 class="card-title">Hours by department</h2>', html=True)
        self.assertContains(self.get('clients'), 'data-lnl-find="#report-tables"')

    def test_the_crew_report_has_what_the_hours_are_worth_only_once_a_value_is_typed_in(self):
        self.allow('view_analytics')
        titles = [section.title for section in self.get('crew').context['report'].sections]
        self.assertNotIn('What the hours are worth', titles)
        self.assertIn('Projectionist training', titles)
        HourValue.objects.create(day=when(2020, 1, 1).date(), hourly=Decimal('10'))
        worth = self.rows('crew', 'What the hours are worth')
        self.assertEqual(worth['Lighting'].cells['y2027'], Decimal('40'))

    def test_crew_by_year_and_term_names_nobody(self):
        self.allow('view_analytics')
        rows = self.rows('crew', 'Each year')
        self.assertEqual((rows['Crew-hours'].cells['y2027'], rows['People who worked'].cells['y2027']), (4, 1))
        self.assertEqual(self.rows('crew', 'Each term')['A26'].cells['hours'], 4)
        self.assertNotContains(self.get('crew'), 'Ada')

    def test_to_check_lists_what_is_probably_wrong_and_no_event_the_reader_cant_see(self):
        self.allow('view_analytics')
        show('Never Confirmed', when(2026, 9, 5), self.student, approved=False)
        nobody = show('Nobody Knows Who', when(2026, 9, 6), OrgFactory.create(name='Unknown Club'))
        Hours.objects.create(event=self.film, user=UserFactory.create(), hours=Decimal('500'))
        Hours.objects.create(event=self.hidden, user=self.worker, hours=Decimal('500'))
        Billing.objects.create(event=nobody, date_billed=datetime.date(2026, 9, 7), amount=Decimal('-5'))
        self.allow('view_events')
        for event in (self.film, nobody):
            event.set_visibility('members')
            event.save()
        response = self.get('checks')
        self.assertNotContains(response, 'Quiet Dinner')
        self.assertNotContains(response, 'A bill below zero')
        self.assertContains(response, '500')
        self.allow('view_hidden_event', 'view_event_billing')
        response = self.get('checks')
        for words in ('Never Confirmed', 'Nobody Knows Who', 'Quiet Dinner', 'A bill below zero'):
            self.assertContains(response, words)

    def test_to_check_lists_what_only_a_person_can_put_right(self):
        self.allow('view_analytics', 'view_hidden_event')
        EventKind.objects.update(needs_crew=True)

        def listed():
            return {section.title: [list(row.cells.values())[0] for row in section.rows]
                    for section in self.get('checks').context['report'].sections}
        found = listed()
        # Neither invented client has a category. The film has hours in, and the fall show has none.
        self.assertIn(self.student.name, found['Clients in no category'])
        self.assertIn('Fall Show', found['Held, and no hours in'])
        self.assertNotIn(self.film.event_name, found['Held, and no hours in'])
        self.assertEqual(len(found['Equipment types with no purchase price']),
                         EquipmentType.objects.filter(purpose='', purchase_price__isnull=True).count())
        Hours.objects.create(event=BaseEvent.objects.get(event_name='Fall Show'), user=self.worker, hours=Decimal('2'))
        self.assertNotIn('Fall Show', listed()['Held, and no hours in'])

    def test_sga_funded_and_not_has_events_and_service_value_each_year_and_agrees_with_the_chart(self):
        self.allow('view_analytics', 'view_hidden_event')
        Event2019.objects.filter(event_name='Fall Show 2').update(is_sga_funded=True)
        report = self.get('funding').context['report']
        self.assertEqual([section.title for section in report.sections], ['Events', 'Service value with rental fee'])
        events, worth = ({row.cells['year']: row for row in section.rows} for section in report.sections)
        # FY27: the fall show is SGA-funded, the film and the dinner are not, and the picnic is LNL's own.
        this = events['FY27 to date'].cells
        self.assertEqual((this['funded'], this['rest'], this['own'], this['all']), (1, 2, 1, 4))
        self.assertEqual((float(this['funded_share']), float(this['rest_share'])), (33.3, 66.7))
        value = worth['FY27 to date'].cells
        self.assertEqual((value['funded'], value['rest'], float(value['funded_share'])), (400, 400, 50.0))
        # A year with nothing held has no share, and the total line covers every year shown.
        self.assertIsNone(events['FY25'].cells['funded_share'])
        self.assertEqual((report.sections[0].total.cells['year'], report.sections[0].total.cells['all']), ('FY25 to FY27', 6))
        self.assertEqual(report.stats[0].value, 1)
        # A row leads to its year's events.
        self.assertIn('from=2026-07-01', events['FY27 to date'].url)
        self.assertEqual(len(self.client.get(events['FY27 to date'].url).context['report'].sections[0].rows), 4)
        # It is Overview's chart, as a table: the same events and the same value, each as it opens.
        for count, cells in (('events', this), ('value', value)):
            drawn = self.client.get(reverse('analytics:charts'), {'funding-count': count})
            chart = {series['label']: series['data'][-1] for series in drawn.context['payload']['funding']['series']}
            self.assertEqual(chart, {'SGA-funded': cells['funded'], 'Not SGA-funded': cells['rest'],
                                     "LNL's own events": cells['own']})
        # The chart has a link to it, with what follows the reader there.
        without = self.client.get(reverse('analytics:charts'), {'fee': 'without'})
        self.assertContains(without, 'href="%s?fee=without"' % reverse('analytics:report', args=['funding']))
        # Narrowed as the tabs are, and the row's list is narrowed the same way.
        only = self.get('funding', funding='funded').context['report'].sections[0].rows[-1]
        self.assertEqual((only.cells['funded'], only.cells['rest']), (1, 0))
        self.assertIn('funding=funded', only.url)

    def test_a_report_adds_the_rental_fee_to_service_value_unless_asked_not_to_and_says_which(self):
        self.allow('view_analytics', 'view_hidden_event')
        show = Event2019.objects.get(event_name='Fall Show 2')
        Event2019.objects.filter(pk=show.pk).update(uses_new_discounts=True)
        Rental.objects.create(event=show, name='Truss', cost=Decimal('200.00'), quantity=1)
        fee = show.rental_fee_total

        def worth(slug, **choices):
            response = self.get(slug, **choices)
            report = response.context['report']
            words = 'Service value with%s rental fee' % ('out' if choices.get('fee') else '')
            headings = [stat.label for stat in report.stats] + [section.title for section in report.sections] + [
                column.label for section in report.sections for column in section.columns or report.columns]
            self.assertTrue(any(heading.startswith(words) for heading in headings), (slug, headings))
            # The menu that says which is on its page, and its file says it in a heading too.
            self.assertContains(response, 'id="f-fee"')
            self.assertIn(words, self.get(slug, format='csv', **choices).content.decode())
            return next(stat.value for stat in report.stats if stat.label.startswith(words))
        self.assertGreater(fee, 0)
        for slug, choices in (('work-split', {'fy': '2027'}), ('events', {'fy': '2027'}), ('clients', {}),
                              ('activity', {'fy': '2027', 'by': 'year', 'measure': 'value'})):
            self.assertEqual(worth(slug, **choices) - worth(slug, fee='without', **choices), fee, slug)
        # The fee belongs to no service, so it is a line of its own among them and they still add up.
        services = self.get('work-split', fy='2027').context['report'].sections[1]
        self.assertEqual(sum(row.cells['total'] for row in services.rows), services.total.cells['total'])
        self.assertEqual({row.cells['category']: row.cells['total'] for row in services.rows}['Rental fee'], fee)
        # A row's link to its events counts them the same way.
        split = self.get('work-split', fy='2027', fee='without').context['report'].sections[0]
        self.assertIn('fee=without', split.rows[0].url)

    def test_to_check_lists_an_event_worth_far_more_than_a_typical_one_of_its_kind(self):
        self.allow('view_analytics', 'view_hidden_event')
        title = 'Worth far more than a typical event'
        self.assertEqual(self.rows('checks', title), {})
        # Somebody typed 400 hazers for 4: $10,400 where the kind's typical event is $400.
        self.book(show('Huge Gala', when(2026, 9, 25), self.student), self.l2, haze=400)
        self.assertEqual({name: row.note for name, row in self.rows('checks', title).items()},
                         {'Huge Gala': '$10,400.00, 26 times a typical one'})
        # A kind with too few priced events has no typical one to be far from.
        self.assertGreater(reports.FEWEST_OF_A_KIND, 1)
        self.book(show('Long Film', when(2026, 9, 26), self.student, kind=self.film.kind), self.dp, self.dp, self.l2, haze=400)
        self.assertEqual(len(self.rows('checks', title)), 1)

    def test_event_activity_reads_no_bill_and_no_charge_but_the_gear_hired_in(self):
        """It loaded every event's bills, the events on its multi-bills, its one-off charges and its pull list, and read
        none of them."""
        self.allow('view_analytics')
        with CaptureQueriesContext(connection) as queries:
            report = self.get('activity', by='year', measure='value').context['report']
        asked = ' '.join(query['sql'] for query in queries)
        for table in ('finance_billing', 'finance_multibilling', 'events_eventarbitrary', 'events_pullitem'):
            self.assertNotIn(table, asked)
        hired = next(row for row in report.sections[2].rows if row.cells['line'].startswith('Sub-rentals'))
        self.assertIn(Decimal('100'), hired.cells.values())

    def test_no_report_asks_more_as_events_are_added(self):
        self.allow('view_analytics', 'view_hidden_event', 'view_event_billing', 'view_people')

        def add(count):
            for number in range(count):
                event = self.book(show('More', when(2026, 9, 4), new_client()), self.l2, self.s2)
                Hours.objects.create(event=event, user=UserFactory.create(), hours=900)
                Rental.objects.create(event=event, name='Truss', cost=Decimal('10'), quantity=1)
        for slug in REPORTS:
            with self.subTest(slug):
                self.assertQueriesHold(reverse('analytics:report', args=[slug]), add)


class PeopleTests(PageShows, ViewTestCase):
    """The one report that names people: who may open it, by which door, and what it adds up."""

    def setUp(self):
        super().setUp()
        self.ada = UserFactory.create(first_name='Ada', last_name='Example')
        self.ben = UserFactory.create(first_name='', last_name='', username='=ben+1', is_active=False)
        again = BaseEvent.objects.get(event_name='Fall Show 2')
        old = BaseEvent.objects.get(event_name='Fall Show')
        for event, user, hours in ((self.film, self.ada, '4'), (again, self.ada, '2.5'), (old, self.ada, '3'),
                                   (self.film, self.ben, '1')):
            Hours.objects.create(event=event, user=user, hours=Decimal(hours))
        CrewAttendanceRecord.objects.create(event=Event2019.objects.get(pk=self.hidden.pk), user=self.ben)
        Position.objects.create(event=self.film, person=self.ada, tier=Position.CHIEF)
        CCReport.objects.create(event=self.film, crew_chief=self.ada, report='It went well enough to say so.')
        CCReport.objects.create(event=again, crew_chief=self.ada, report='Not finished with this one.', draft=True)
        meeting = Meeting.objects.create(datetime=when(2026, 9, 1), meeting_type=MeetingType.objects.create(name='Example'))
        meeting.attendance.add(self.ada)
        self.address = reverse('analytics:report', args=['people'])

    def test_it_is_refused_at_every_door_without_its_own_permission(self):
        def doors(copy):
            yield self.client.get(self.address)
            yield self.client.get(self.address, {'format': 'csv'})
            yield self.client.post(reverse('analytics:keep', args=['people']))
            yield self.client.get(reverse('analytics:kept', args=[copy.pk]))
            yield self.client.get(reverse('analytics:kept', args=[copy.pk]), {'format': 'csv'})
        self.allow('view_analytics', 'view_people')
        self.client.post(reverse('analytics:keep', args=['people']))
        copy = KeptReport.objects.get(slug='people')
        self.assertEqual([door.status_code for door in doors(copy)], [200, 200, 302, 200, 200])
        self.assertContains(self.client.get(reverse('analytics:reports')), 'Each person who worked')
        # The copy is its keeper's, and still closed to them without the permission, on the site and in the admin.
        for names in (('view_analytics',), ('view_subledger',), ('view_people',),
                      ('view_analytics', 'view_subledger', 'view_hidden_event', 'view_event_billing', 'view_keptreport')):
            self.user.user_permissions.clear()
            self.allow(*names)
            self.assertEqual([door.status_code for door in doors(copy)], [403] * 5, names)
            if 'view_people' not in names:
                listed = self.client.get(reverse('analytics:reports'))
                self.assertNotContains(listed, 'Each person who worked')
                self.assertNotContains(listed, reverse('analytics:kept', args=[copy.pk]))
        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.client.get(reverse('admin:analytics_keptreport_change', args=[copy.pk])).status_code, 302)
        self.assertNotContains(self.client.get(reverse('admin:analytics_keptreport_changelist')), 'Ada Example')
        self.allow('view_people')
        self.assertEqual(self.client.get(reverse('admin:analytics_keptreport_change', args=[copy.pk])).status_code, 200)
        # No chart, tab or workbook names anybody, whoever asks.
        self.allow('view_analytics')
        for key in TABS:
            page = self.client.get(reverse('analytics:charts' if key == 'overview' else 'analytics:' + key))
            self.assertNotContains(page, 'Ada Example')

    def test_a_row_for_each_person_who_worked_adds_up_what_they_did(self):
        self.allow('view_analytics', 'view_people')
        response = self.client.get(self.address)
        report = response.context['report']
        rows = [row.cells for row in report.sections[0].rows]
        self.assertEqual([row['person'] for row in rows], ['Ada Example', '=ben+1'])
        self.assertContains(response, 'placeholder="Find a person"')
        ada, ben = rows
        self.assertEqual((ada['hours'], ada['events'], ada['chief'], ada['reports'], ada['meetings'], ada['first']),
                         (Decimal('9.5'), 3, 1, 1, 1, 'FY26'))
        self.assertEqual((ada['last'], ada['y2026'], ada['y2027']), (when(2026, 9, 12).date(), Decimal('3.0'), Decimal('6.5')))
        # No name and an account that is off still has a row; a check-in with no hours is an event worked.
        self.assertEqual((ben['hours'], ben['events'], ben['chief'], ben['meetings']), (Decimal('1.0'), 2, 0, 0))
        # A row leads to the person only for somebody who may open them.
        detail = reverse('accounts:detail', args=[self.ada.pk])
        self.assertNotContains(response, detail)
        self.allow('view_user')
        self.assertContains(self.client.get(self.address), detail)
        # A name that starts like a formula is text in the file.
        download = self.client.get(self.address, {'format': 'csv'}).content.decode('utf-8-sig')
        self.assertIn("'=ben+1", download)
        self.assertNotIn('\n=ben+1', download)


class WorkbookTests(PageShows, ViewTestCase):
    """The Excel file: its data sheets, and that nothing a person typed can run as a formula."""

    def setUp(self):
        super().setUp()
        self.allow('view_analytics')

    def download(self):
        response = self.client.get(reverse('analytics:workbook'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('lnl-analytics-fy25-to-fy27.xlsx', response['Content-Disposition'])
        return load_workbook(io.BytesIO(response.content))

    def column(self, sheet, header):
        rows = list(sheet.values)
        return [row[rows[0].index(header)] for row in rows[1:]]

    def test_it_needs_the_permission(self):
        self.user.user_permissions.clear()
        self.assertEqual(self.client.get(reverse('analytics:workbook')).status_code, 403)

    def test_the_terms_are_worked_out_once_and_not_for_every_event(self):
        with mock.patch('events.terms.finder', side_effect=terms.finder) as finder, \
                mock.patch('events.terms.term_for', side_effect=AssertionError('asked for one event')):
            book = self.download()
        self.assertEqual(finder.call_count, 1)
        self.assertEqual(set(self.column(book['Events'], 'Term')), {'A25', 'C26', 'A26'})

    def test_every_event_has_a_row_and_a_hidden_one_has_no_name(self):
        book = self.download()
        self.assertEqual(book.sheetnames, ['Summary', 'Buy or rent', 'Read me', 'Events', 'Charges', 'Services', 'Clients',
                                           'Crew hours', 'Booked', 'Members', 'Training', 'Milestones'])
        events = book['Events']
        names = self.column(events, 'Event')
        self.assertEqual(len(names), 6)
        self.assertNotIn('Quiet Dinner', names)
        hidden = names.index('Hidden event')
        self.assertFalse(self.column(events, 'Client')[hidden])
        self.assertEqual(sum(self.column(events, 'Service value with rental fee $')), 595 + 300 + 400 + 100 + 300)

    def test_an_events_row_says_when_where_what_kind_and_how_much_work(self):
        Hours.objects.create(event=self.film, user=UserFactory.create(), hours=Decimal('2.5'))
        events = self.download()['Events']
        row = dict(zip(self.column(events, 'Event'), zip(*(self.column(events, header) for header in (
            'Term', 'Kind', 'Building', 'Crew-hours', 'Days of notice')))))
        self.assertEqual(row['A Film'][:2], ('A26', self.film.kind.name))
        self.assertEqual(row['A Film'][3], 2.5)
        self.assertEqual(row['Fall Show'][3], 0)

    def row_of(self, sheet, name, key='Event'):
        rows = list(sheet.values)
        return next(dict(zip(rows[0], row)) for row in rows[1:] if row[rows[0].index(key)] == name)

    def test_an_events_row_has_the_parts_of_its_price_its_crew_and_when_it_was(self):
        self.allow('view_hidden_event')
        show = Event2019.objects.get(event_name='Fall Show 2')
        Event2019.objects.filter(pk=show.pk).update(uses_new_discounts=True, is_sga_funded=True)
        Rental.objects.create(event=show, name='Truss', cost=Decimal('200.00'), quantity=1)
        EventArbitrary.objects.create(event=show, key_name='Van', key_value=Decimal('40'))
        ada, ben = (UserFactory.create(first_name=first, last_name='Examplesson') for first in ('Adalyn', 'Benedikt'))
        for person, hours in ((ada, '3.0'), (ben, '1.5')):
            Hours.objects.create(event=show, user=person, hours=Decimal(hours))
        Position.objects.create(event=show, tier=Position.CHIEF, person=ada)
        book = self.download()
        row = self.row_of(book['Events'], 'Fall Show 2')
        fee = show.rental_fee_total
        self.assertEqual(row['Service value with rental fee $'] - row['Service value without rental fee $'], fee)
        self.assertEqual((row['One-off charges $'], row['Sub-rentals at cost $'], row['Rental fee $']), (40, 200, fee))
        # SGA-funded: charged only the one-off charge and the sub-rental, and the rest of the full price is not charged.
        self.assertEqual((row['Charged $'], row['Not charged $']), (240, row['Full price $'] - 240))
        self.assertEqual((row['People who worked'], row['Crew chiefs'], row['CC reports written'], row['Crew-hours']),
                         (2, 1, 0, 4.5))
        self.assertEqual((row['Partition'], row['Month'], row['Weekday']),
                         ('Event Production', show.datetime_start.strftime('%Y-%m'), 'Thursday'))
        self.assertEqual(self.row_of(book['Events'], 'A Film')['Partition'], 'Projection')
        # Nobody is named anywhere in the file.
        everything = ' '.join(str(cell) for sheet in book for cells in sheet.values for cell in cells if cell)
        for name in ('Adalyn', 'Benedikt', 'Examplesson', ada.username, ben.username):
            self.assertNotIn(name, everything)
        # The crew's hours are a row for each department, and the summary's new lines read the new columns.
        crew = self.row_of(book['Crew hours'], show.pk, 'Event ID')
        self.assertEqual((crew['People'], crew['Hours']), (2, 4.5))
        summary = {row[0]: row[-1] for row in book['Summary'].values if row[0]}
        for words, header in (('Not charged', 'Not charged $'), ('Billed', 'Billed $'), ('Crew-hours', 'Crew-hours')):
            self.assertIn(get_column_letter(list(book['Events'].values)[0].index(header) + 1) + '$2', summary[words])
        self.assertIn('"No"', summary['Not SGA-funded'])

    def test_the_file_has_what_is_booked_each_clients_years_and_the_counts_the_crew_tab_keeps(self):
        self.allow('view_hidden_event')
        # The page's day is held, but what is still to come goes by the clock.
        coming = show('Spring Concert', timezone.now() + datetime.timedelta(days=30), self.student)
        BaseEvent.objects.filter(pk=coming.pk).update(state='confirmed')
        MemberCount.objects.create(day=datetime.date(2026, 9, 1), role=MemberCount.ROLES[0][0], people=41)
        Milestone.objects.create(day=datetime.date(2026, 8, 1), label='New price list')
        book = self.download()
        booked = self.column(book['Booked'], 'Event')
        self.assertEqual(booked, ['Spring Concert'])
        self.assertNotIn('Spring Concert', self.column(book['Events'], 'Event'))
        self.assertIn(41, self.column(book['Members'], 'People'))
        self.assertEqual(self.column(book['Milestones'], 'Milestone'), ['New price list'])
        # A client's row has its first year on file and its events and their value in each year shown.
        client = self.row_of(book['Clients'], self.student.name, 'Client')
        events = book['Events']
        mine = [value for name, year, value in zip(self.column(events, 'Client'), self.column(events, 'FY'),
                                                   self.column(events, 'Service value with rental fee $'))
                if name == self.student.name and year == 'FY27']
        self.assertEqual((client['Events FY27'], client['Service value with rental fee FY27 $']), (len(mine), sum(mine)))
        self.assertTrue(client['First fiscal year on file'].startswith('FY'))
        # A service's row says whether it is a service or an extra, and its price before discounts and fees.
        self.assertLessEqual(set(self.column(book['Services'], 'Service or extra')), {'Service', 'Extra'})
        self.assertEqual(len(self.column(book['Services'], 'Price before discounts and fees $')),
                         len(self.column(book['Services'], 'Value $')))

    def test_a_hidden_events_charge_keeps_its_amount_and_not_what_was_typed_on_it(self):
        EventArbitrary.objects.create(event=self.hidden, key_name='Quiet Dinner linens', key_value=Decimal('75'))
        EventArbitrary.objects.create(event=self.film, key_name='Popcorn', key_value=Decimal('25'))
        charges = self.download()['Charges']
        self.assertEqual(dict(zip(self.column(charges, 'Charge'), self.column(charges, 'Amount $'))),
                         {'Hidden charge': 75, 'Popcorn': 25})
        self.allow('view_hidden_event')
        self.assertIn('Quiet Dinner linens', self.column(self.download()['Charges'], 'Charge'))

    def test_a_multi_bills_charge_names_no_event(self):
        bill = MultiBilling.objects.create(date_billed=TODAY, amount=Decimal('200'), org=self.department)
        bill.events.set([self.hidden])
        MultiBillingCharge.objects.create(multibilling=bill, kind='rental', description='Stage', quantity=1,
                                          unit_price=Decimal('200'), rental_fee_percent=Decimal('15'))
        for _ in range(2):
            book = self.download()
            self.assertEqual(self.column(book['Charges'], 'Event'), ['Multi-bill', 'Multi-bill'])
            self.allow('view_hidden_event')
        self.assertIn('Quiet Dinner', self.column(book['Events'], 'Event'))

    def test_a_name_with_a_character_excel_cant_hold_loses_only_that(self):
        show('Pasted\x0bShow', when(2026, 9, 3), self.student)
        self.allow('view_hidden_event')
        self.assertIn('PastedShow', self.column(self.download()['Events'], 'Event'))

    def test_the_summary_is_formulas_over_the_data(self):
        cells = [cell for row in self.download()['Summary'].iter_rows(min_row=2, min_col=2) for cell in row
                 if isinstance(cell.value, str) and cell.value.startswith('=')]
        self.assertGreater(len(cells), 30)
        for cell in cells:
            self.assertRegex(cell.value, r"^=(COUNTIFS|SUMIFS)\('(Events|Services|Charges)'!")

    def test_a_client_type_is_picked_from_the_words_the_summary_looks_for(self):
        book = self.download()
        rule = book['Clients'].data_validations.dataValidation[0]
        offered = rule.formula1.strip('"').split(',')
        self.assertLessEqual(set(self.column(book['Clients'], 'Client type')), set(offered))
        labels = [row[0] for row in book['Summary'].values]
        for name in offered:
            self.assertIn(name, labels)

    def test_it_says_which_year_isnt_over_and_prints_one_page_wide(self):
        book = self.download()
        self.assertEqual([cell.value for cell in book['Summary'][1]], ['Events', 'FY25', 'FY26', 'FY27 to date'])
        for title in ('Summary', 'Buy or rent', 'Events'):
            self.assertTrue(book[title].sheet_properties.pageSetUpPr.fitToPage)

    def test_a_sign_in_a_clients_name_is_not_a_wildcard_to_its_lookup(self):
        lookups = [cell.value for cell in self.download()['Events']['F'] if str(cell.value).startswith('=')]
        self.assertTrue(lookups)
        for lookup in lookups:
            for swap in ('"~","~~"', '"*","~*"', '"?","~?"'):
                self.assertIn(swap, lookup)

    def test_what_people_type_is_never_a_formula(self):
        odd = show('=HYPERLINK("http://example.com")', when(2026, 9, 3), OrgFactory.create(name='=1+1', workday_fund=810))
        EventArbitrary.objects.create(event=odd, key_name='@SUM(A1)', key_value=Decimal('5'))
        self.allow('view_hidden_event')
        book = self.download()
        for title, header in (('Events', 'Event'), ('Events', 'Client'), ('Charges', 'Charge'), ('Clients', 'Client')):
            sheet = book[title]
            column = [cell.value for cell in sheet[1]].index(header) + 1
            for row in sheet.iter_rows(min_row=2, min_col=column, max_col=column):
                self.assertNotEqual(row[0].data_type, 'f', (title, row[0].value))
