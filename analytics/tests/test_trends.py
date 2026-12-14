"""Trends' terms, what one event costs, the worth chart and the milestones drawn on the charts."""
import datetime
from decimal import Decimal

from django.test import TestCase

from analytics import metrics
from analytics.facts import build_facts, charge_lines
from analytics.models import Milestone
from events.tests.generators import OrgFactory
from finance.tests.test_activity import Catalogue, show, when

TODAY = datetime.date(2026, 12, 8)


class TrendsTests(Catalogue, TestCase):
    """FY26 and FY27 (July 2025 to June 2027), seen on December 8, 2026, in B term."""

    def setUp(self):
        self.build_catalogue()
        self.options = metrics.Options(first_fy=2026, last_fy=2027, today=TODAY)

    def figures(self):
        facts = build_facts(2026, 2027)
        return facts, charge_lines(facts)

    def section(self, report, title):
        return [section for section in report.sections if section.title == title][0]

    def test_each_term_against_the_same_term_a_year_earlier(self):
        self.book(show('Welcome Back', when(2025, 9, 1), self.student), self.l2)
        self.book(show('Fall Play', when(2026, 9, 1), self.student), self.l2)
        self.book(show('Lecture', when(2026, 9, 2), self.department), self.s2)
        rows = {row.cells['term']: row for row in self.section(
            metrics.terms(*self.figures(), self.options), 'Events by term').rows}
        a26 = rows['A26'].cells
        self.assertEqual((a26['events'], a26['before'], a26['change']), (2, 1, 1))
        self.assertEqual(rows['A25'].cells['events'], 1)
        self.assertNotIn('before', rows['A25'].cells, 'A24 is before the years asked for')

    def test_a_running_term_has_no_change_and_a_future_one_only_its_bookings(self):
        self.book(show('Gala', when(2025, 11, 1), self.student), self.l2)
        self.book(show('Winter Ball', when(2026, 11, 1), self.student), self.l2)
        self.book(show('Spring Show', when(2027, 2, 1), self.student), self.l2)
        rows = {row.cells['term']: row for row in self.section(
            metrics.terms(*self.figures(), self.options), 'Events by term').rows}
        self.assertEqual(rows['B26'].cells['before'], 1)
        self.assertNotIn('change', rows['B26'].cells)
        self.assertEqual(rows['B26'].note, 'Still running')
        self.assertEqual(rows['C27'].note, 'Still to come: booked events only')
        self.assertNotIn('D27', rows, 'A term still to come with nothing booked is left out')

    def test_a_term_the_years_cut_short_says_so(self):
        rows = {row.cells['term']: row for row in self.section(
            metrics.terms(*self.figures(), self.options), 'Events by term').rows}
        self.assertIn('Part of the term', rows['E25'].note)
        self.assertNotIn('before', rows['E26'].cells, 'E25 was cut short, so it is no comparison')

    def test_the_terms_count_by_client_type(self):
        self.book(show('Fall Play', when(2026, 9, 1), self.student), self.l2)
        report = metrics.terms(*self.figures(), self.options)
        columns = {column.label: column.key for column in report.columns}
        row = [row for row in report.sections[0].rows if row.cells['term'] == 'A26'][0]
        self.assertEqual(row.cells[columns['Student organization']], 1)

    def test_what_one_event_costs(self):
        self.book(show('Small', when(2026, 2, 1), self.student), self.pd)        # $50
        self.book(show('Middle', when(2026, 2, 2), self.student), self.s2)       # $300
        self.book(show('Large', when(2026, 2, 3), self.student), self.l2)        # $400
        self.book(show('Lecture', when(2026, 2, 4), self.department), self.s2)   # $300
        report = metrics.price_spread(*self.figures(), self.options)
        by_type = {row.cells['line']: row.cells for row in report.sections[0].rows}
        student = by_type['Student organization']
        self.assertEqual(student['events'], 3)
        self.assertEqual(student['median'], Decimal('300.00'))
        self.assertEqual(student['low'], Decimal('175.00'))
        self.assertEqual(student['high'], Decimal('350.00'))
        self.assertEqual(student['largest'], Decimal('400.00'))
        self.assertEqual(by_type['Department']['median'], Decimal('300.00'))
        self.assertEqual(report.sections[0].total.cells['events'], 4)
        kinds = report.sections[1].rows
        self.assertEqual(sum(row.cells['events'] for row in kinds), 4)
        self.assertEqual([section.columns[0].label for section in report.sections], ['Client type', 'Kind of event'])

    def test_not_classified_is_drawn_grey(self):
        self.book(show('Nobody knows', when(2026, 2, 1), OrgFactory.create(name='Chess Club', workday_fund=None)), self.l2)
        self.book(show('Play', when(2026, 2, 2), self.student), self.l2)
        data = metrics.chart_data(*self.figures(), self.options)
        tones = {series['label']: series.get('tone', '') for series in data['client-types']['series']}
        self.assertEqual(tones[metrics.NOT_CLASSIFIED], 'none')
        self.assertEqual(tones['Student organization'], '')

    def test_worth_against_charged_is_drawn_from_the_money_table(self):
        self.book(show('Funded', when(2026, 2, 1), self.student, is_sga_funded=True), self.l2)
        data = metrics.chart_data(*self.figures(), self.options)
        worth = {series['label']: series['data'] for series in data['worth']['series']}
        self.assertEqual(data['worth']['type'], 'line')
        self.assertEqual(worth['Full price'][0], 400.0)
        self.assertEqual(worth['Charged to clients'][0], 0.0)
        self.assertEqual(worth['Covered by SGA'][0], 400.0)
        money = self.section(metrics.trends(*self.figures(), self.options), 'Money')
        self.assertEqual(money.chart, 'worth')

    def test_a_milestone_is_drawn_where_it_falls_and_said_in_words(self):
        Milestone.objects.create(day=datetime.date(2026, 1, 1), label='New price list')
        Milestone.objects.create(day=datetime.date(2020, 3, 15), label='Long ago')
        self.book(show('Fall Play', when(2025, 9, 1), self.student), self.l2)
        data = metrics.chart_data(*self.figures(), self.options)
        marks = data['client-types']['marks']
        self.assertEqual(len(marks), 1, 'A milestone outside the years is left off')
        self.assertEqual((marks[0]['index'], marks[0]['label']), (0, 'New price list'))
        self.assertAlmostEqual(marks[0]['fraction'], 184 / 365, places=3)
        term_marks = data['terms']['marks']
        labels = data['terms']['labels']
        self.assertEqual(labels[term_marks[0]['index']], 'C26')
        self.assertEqual(term_marks[0]['fraction'], 0)
        self.assertEqual(data['rented-in']['marks'], [], 'A chart of gear has no time axis')
        client_types = [section for section in metrics.trends(*self.figures(), self.options).sections
                        if section.chart == 'client-types'][0]
        self.assertIn('The dashed line marks New price list (Jan 1, 2026).', client_types.note)
