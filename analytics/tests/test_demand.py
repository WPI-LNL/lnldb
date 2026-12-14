"""The Demand page: lead time, new and returning clients, what became of requests, the calendar, weekday by hour, the
busiest moments, buildings, films and the survey, and the heat shading its grids use."""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from analytics import demand, metrics
from analytics.facts import build_facts, charge_lines
from data.tests.util import ViewTestCase
from events.models import BaseEvent, Building, EventKind, Location, StatusChange
from events.states import State
from events.tests.generators import OrgFactory
from finance.reports import Column, Report, Row, Section, as_csv, heat_class
from finance.tests.test_activity import Catalogue, show, when

TODAY = datetime.date(2026, 12, 8)


def asked(event, days_ahead):
    """Make an event look as if it was requested so many days before it starts (below zero: after)."""
    BaseEvent.objects.filter(pk=event.pk).update(
        submitted_on=event.datetime_start - datetime.timedelta(days=days_ahead))


class DemandTests(Catalogue, TestCase):
    """FY26 and FY27, seen on December 8, 2026."""

    def setUp(self):
        self.build_catalogue()
        self.options = metrics.Options(first_fy=2026, last_fy=2027, today=TODAY)

    def figures(self):
        facts = build_facts(2026, 2027)
        self.options.projection = {fact.pk for fact in facts if fact.event.has_projection}
        return facts, charge_lines(facts)

    def rows(self, report, title, key='line'):
        section = [section for section in report.sections if section.title == title][0]
        return {row.cells[key]: row.cells for row in section.rows}

    def test_how_far_ahead_and_short_notice(self):
        asked(self.book(show('Rush', when(2026, 9, 10), self.student), self.l2), 3)
        asked(self.book(show('Planned', when(2026, 9, 11), self.student), self.l2), 40)
        asked(self.book(show('Typed in later', when(2026, 9, 12), self.student), self.l2), -2)
        report = demand.lead_time(*self.figures(), self.options)
        bands = self.rows(report, 'How far ahead events were asked for')
        self.assertEqual(bands['Under a week']['y2027'], 1)
        self.assertEqual(bands['One to three months']['y2027'], 1)
        self.assertEqual(bands[demand.ENTERED_AFTER]['y2027'], 1)
        short = [s for s in report.sections if s.title.startswith('Short notice')][0]
        self.assertEqual(short.total.cells['y2027'], Decimal('50.0'), 'Entered after has no lead time to count')

    def test_new_and_returning_clients_look_at_every_year(self):
        regular = OrgFactory.create(name='Chess Club', workday_fund=810)
        self.book(show('Long ago', when(2019, 10, 1), regular), self.l2)
        self.book(show('Tournament', when(2026, 10, 1), regular), self.l2)
        self.book(show('Debut', when(2026, 10, 2), self.student), self.l2)
        rows = self.rows(demand.clients(*self.figures(), self.options), 'New and returning clients')
        self.assertEqual((rows['New']['y2027'], rows['Returning']['y2027']), (1, 1))

    def test_what_became_of_requests(self):
        self.book(show('Held', when(2026, 9, 1), self.student), self.l2)
        off = show('Off', when(2026, 9, 2), self.student)
        BaseEvent.objects.filter(pk=off.pk).update(state=State.CANCELLED)
        StatusChange.objects.create(event=off, from_state=State.CONFIRMED, to_state=State.CANCELLED,
                                    called_off_by=StatusChange.CLIENT)
        no = show('No', when(2026, 9, 3), self.student)
        BaseEvent.objects.filter(pk=no.pk).update(state=State.DECLINED)
        old = show('Old', when(2026, 9, 4), self.student)
        BaseEvent.objects.filter(pk=old.pk).update(state=State.CANCELLED)
        report = demand.outcomes(*self.figures(), self.options)
        rows = self.rows(report, 'What became of requests')
        self.assertEqual(rows['Held']['y2027'], 1)
        self.assertEqual(rows['Cancelled by the client']['y2027'], 1)
        self.assertEqual(rows['Declined']['y2027'], 1)
        self.assertEqual(rows['Cancelled, not said by whom']['y2027'], 1)
        self.assertEqual(rows['Share held or booked']['y2027'], Decimal('25.0'))

    def test_the_calendar_counts_each_day_in_its_week(self):
        self.book(show('Monday show', when(2026, 9, 7), self.student), self.l2)
        self.book(show('Another', when(2026, 9, 7), self.student), self.l2)
        report = demand.calendar(*self.figures(), self.options)
        section = report.sections[0]
        self.assertTrue(section.heat)
        week = [row for row in section.rows if row.cells['week'] == 'Sep 7, 2026'][0]
        self.assertEqual((week.cells['d0'], week.cells['total'], week.cells['term']), (2, 2, 'A26'))
        first = section.rows[0]
        self.assertNotIn('d0', first.cells, 'June 29, 2026 is before the year, so it has no figure')
        self.assertEqual(section.rows[-1].cells['week'], 'Dec 7, 2026', 'A running year stops at today')

    def test_weekday_by_hour_leaves_out_unknown_times(self):
        self.book(show('Evening', when(2026, 9, 7), self.student), self.l2)
        vague = show('Some time', when(2026, 9, 8), self.student)
        BaseEvent.objects.filter(pk=vague.pk).update(time_unknown=True)
        report = demand.day_and_hour(*self.figures(), self.options)
        self.assertEqual(report.sections[0].total.cells['total'], 1)

    def test_the_most_at_once(self):
        first = self.book(show('One', when(2026, 9, 7), self.student), self.s2)
        second = self.book(show('Two', when(2026, 9, 7) + datetime.timedelta(hours=1), self.student), self.s2)
        self.book(show('After', when(2026, 9, 7) + datetime.timedelta(hours=3), self.student), self.l2)
        report = demand.busiest(*self.figures(), self.options)
        most = self.rows(report, 'Most events running at once')
        self.assertEqual(most['Every event']['y2027'], 2, 'One ends as After starts, so they never overlap')
        self.assertEqual(most['Sound']['y2027'], 2)
        self.assertEqual(most['Lighting']['y2027'], 1)
        days = self.rows(report, 'The busiest days', key='day')
        self.assertEqual(days[datetime.date(2026, 9, 7)]['most'], 2)
        self.assertTrue(first and second)

    def test_buildings_and_what_they_book(self):
        hall = Location.objects.create(name='Main Stage', building=Building.objects.create(name='Arts Hall',
                                                                                          shortname='AH'))
        self.book(show('Play', when(2026, 9, 7), self.student, location=hall), self.l2, self.s2)
        report = demand.buildings(*self.figures(), self.options)
        self.assertEqual(self.rows(report, 'Events in each building')['Arts Hall']['y2027'], 1)
        grid = self.rows(report, 'What each building books', key='building')['Arts Hall']
        self.assertEqual(grid['events'], 1)
        self.assertTrue(report.sections[1].heat)

    def test_films_by_term_movies_and_projection_elsewhere(self):
        movie = EventKind.for_purpose(EventKind.Purpose.MOVIE)
        self.book(show('Movie Night', when(2026, 9, 7), self.student, kind=movie), self.dp)
        self.book(show('Club Screening', when(2026, 9, 8), self.student), self.dp)
        self.book(show('Concert', when(2026, 9, 9), self.student), self.s2)
        rows = self.rows(demand.films(*self.figures(), self.options), 'Events with projection, by term', key='term')
        self.assertEqual((rows['A26']['own'], rows['A26']['clients']), (1, 1))

    def test_the_page_report_and_charts(self):
        self.book(show('Play', when(2026, 9, 7), self.student), self.l2)
        report = demand.demand(*self.figures(), self.options)
        self.assertEqual([stat.label for stat in report.stats],
                         ['Short notice, FY27 so far', 'New clients, FY27 so far', 'Most at once, FY27 so far'])
        data = demand.chart_data(*self.figures(), self.options)
        self.assertEqual(set(data), {'lead-time', 'clients', 'outcomes', 'films'})

    def test_each_series_is_coloured_by_what_it_is(self):
        self.book(show('Play', when(2026, 9, 7), self.student), self.l2)
        data = demand.chart_data(*self.figures(), self.options)
        self.assertTrue(data['lead-time']['ordered'], 'How far ahead is a scale in order')
        self.assertEqual(data['lead-time']['series'][-1], {**data['lead-time']['series'][-1], 'tone': 'none'})
        self.assertEqual([s['tone'] for s in data['films']['series']], ['projection', 'soft'])
        self.assertEqual(data['clients']['series'][1]['tone'], 'soft')
        outcomes = [s['label'] for s in data['outcomes']['series']]
        self.assertNotIn('Share held or booked', outcomes, 'A share at the foot of the table is not a series')
        rows = self.rows(demand.outcomes(*self.figures(), self.options), 'What became of requests')
        self.assertEqual(rows['Share held or booked']['y2027'], Decimal('100.0'))


class HeatTests(TestCase):
    def test_the_shade_follows_the_share_of_the_largest(self):
        self.assertEqual(heat_class(10, 10), 'lnl-heat-5')
        self.assertEqual(heat_class(1, 10), 'lnl-heat-1')
        self.assertEqual(heat_class(5, 10), 'lnl-heat-3')
        self.assertEqual(heat_class(0, 10), '')
        self.assertEqual(heat_class(None, 10), '')
        self.assertEqual(heat_class('A26', 10), '')

    def test_only_a_heat_section_is_shaded(self):
        columns = [Column('line', 'Line'), Column('n', 'N', Column.NUMBER)]
        rows = [Row({'line': 'a', 'n': 4}), Row({'line': 'b', 'n': 1})]
        report = Report('x', 'X', '', '', 'x', columns, [Section('Hot', rows, heat=True),
                                                         Section('Plain', list(rows))])
        hot = [cells for row, cells in report.sections[0].lines]
        self.assertEqual(hot[0][1][2], 'lnl-heat-5')
        self.assertEqual(hot[1][1][2], 'lnl-heat-2')
        self.assertEqual(hot[0][0][2], '', 'Words are never shaded')
        self.assertEqual(report.sections[1].lines[0][1][1][2], '')

    def test_a_row_can_draw_its_figures_as_another_kind(self):
        columns = [Column('line', 'Line'), Column('n', 'N', Column.NUMBER),
                   Column('change', 'Change', Column.NUMBER, signed=True)]
        share = Row({'line': 'Share', 'n': Decimal('62.5')}, kind=Column.PERCENT)
        report = Report('x', 'X', '', '', 'x', columns, [Section('Counts', [Row({'line': 'a', 'n': 1200}), share])])
        counted, shared = [cells for row, cells in report.sections[0].lines]
        self.assertEqual([column.kind for column, value, heat in shared], ['text', 'percent', 'percent'])
        self.assertFalse(shared[2][0].signed, 'A share is not a change')
        self.assertEqual(counted[1][0].kind, 'number', "The table's own columns are left as they were")
        self.assertIn('62.5', as_csv(report))

    def test_a_column_of_totals_is_left_out_of_the_shading(self):
        columns = [Column('line', 'Line'), Column('n', 'N', Column.NUMBER),
                   Column('total', 'Total', Column.NUMBER, shaded=False)]
        report = Report('x', 'X', '', '', 'x', columns, [Section('Hot', [Row({'line': 'a', 'n': 2, 'total': 40})],
                                                                 heat=True)])
        cells = report.sections[0].lines[0][1]
        self.assertEqual((cells[1][2], cells[2][2]), ('lnl-heat-5', ''))


@mock.patch('django.utils.timezone.localdate', lambda *args: TODAY)
class DemandPageTests(Catalogue, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.build_catalogue()

    def test_it_needs_the_permission(self):
        self.assertEqual(self.client.get(reverse('analytics:demand')).status_code, 403)

    def test_it_draws_downloads_and_is_a_tab(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        self.book(show('Play', when(2026, 9, 7), self.student), self.l2)
        page = self.client.get(reverse('analytics:demand'))
        self.assertOk(page)
        self.assertContains(page, 'chart-lead-time')
        self.assertContains(page, 'lnl-heat-')
        self.assertContains(self.client.get(reverse('analytics:trends')), reverse('analytics:demand'))
        download = self.client.get(reverse('analytics:demand'), {'format': 'csv'})
        self.assertIn('lnl-demand-', download['Content-Disposition'])
