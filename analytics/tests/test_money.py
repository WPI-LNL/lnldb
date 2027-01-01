"""The Money tab's charts, on invented events: what the work was worth, how much was charged and the typical event."""
import json
from decimal import Decimal

from django.test import TestCase

from analytics import explore, money, overview
from analytics.tests.util import Shows
from events.models import BaseEvent, Hours, Rental
from events.tests.generators import UserFactory
from finance.tests.test_activity import show, when


class MoneyTests(Shows, TestCase):
    tab = money

    def add(self, count, *services, **fields):
        return [self.book(show('Added %d' % number, when(2026, 9, 1 + number), self.student, **fields), *services)
                for number in range(count)]

    def test_an_empty_database_draws_nothing_and_breaks_nothing(self):
        BaseEvent.objects.all().delete()
        for key in ('worth', 'typical'):
            answer = self.answer(key)
            self.assertTrue(answer.is_empty and answer.empty, key)
            json.dumps(answer.payload())
        self.assertEqual([stat.value for stat in money.tiles(money.load(self.ask()), self.ask())], [0, 0, 0, 0])

    def test_a_year_is_split_into_what_was_charged_and_what_sga_funding_left_uncharged(self):
        funded = self.add(1, self.l2, is_sga_funded=True, uses_new_discounts=True)[0]
        Rental.objects.create(event=funded, name='Truss', cost=Decimal('200.00'), quantity=1)
        answer = self.answer('worth')
        self.assertEqual(answer.labels, ['FY25', 'FY26', 'FY27 so far'])
        # FY26: 700 less 15%, and 300. FY27: lighting 400, a film 100 and sound 300. The funded show is 400 and the
        # 15% fee on its truss, and the truss itself is in neither part.
        self.assertEqual(self.figures(answer), {'Charged for services': [0, Decimal('895.00'), Decimal('800.00')],
                                                'SGA-funded, not charged': [0, 0, Decimal('430.00')],
                                                "LNL's own events": [0, 0, 0]})
        self.assertEqual(self.figures(self.answer('worth', fee='without'))['SGA-funded, not charged'][-1], 400)

    def test_lnls_own_events_are_a_part_of_their_own_unless_sga_funds_them(self):
        self.add(1, self.l2, lnl_own=True)
        self.add(1, self.s2, lnl_own=True, is_sga_funded=True)
        parts = {label: data[-1] for label, data in self.figures(self.answer('worth')).items()}
        self.assertEqual(parts, {'Charged for services': 800, 'SGA-funded, not charged': 300, "LNL's own events": 400})
        ask = self.ask()
        self.assertEqual([tile.value for tile in money.tiles(money.load(ask), ask)], [1500, 800, 300, 400])

    def test_the_parts_add_up_to_the_overview_tabs_service_value(self):
        self.add(2, self.s2, is_sga_funded=True)
        ask = self.ask(count='value', per='year')
        whole = explore.over_time(explore.load(ask), ask)
        for index in range(3):
            self.assertEqual(sum(series.data[index] for series in self.answer('worth').series),
                             sum(series.data[index] for series in whole.series))
        worth, *parts = money.tiles(money.load(ask), ask)
        self.assertEqual(worth.value, sum(part.value for part in parts))
        self.assertEqual(worth.value, overview.tiles(overview.load(ask), ask)[1].value)

    def test_the_typical_event_is_the_median_and_the_middle_half(self):
        self.add(3, self.l2)
        self.add(2, self.l2, self.s2)
        answer = self.answer('typical')
        rows = {label: [value for value, _ in cells] for label, cells in answer.rows()}
        # A film at 100, four at 400 and three at 595 (700 less 15%).
        self.assertEqual(rows['Student organizations'], [Decimal('400.00'), Decimal('400.00'), Decimal('595.00'), 8,
                                                         Decimal('595.00')])
        self.assertEqual([unit for _, unit in answer.rows()[0][1]], ['money', 'money', 'money', 'count', 'money'])

    def test_the_typical_event_in_crew_hours_leaves_out_the_ones_with_no_hours_in(self):
        for event, hours in zip(self.add(5, self.l2), ('2', '4', '4', '6', '10')):
            Hours.objects.create(event=event, user=UserFactory.create(), hours=hours)
        answer = self.answer('typical', **{'typical-of': 'hours'})
        rows = {label: [value for value, _ in cells] for label, cells in answer.rows()}
        self.assertEqual(rows, {'Student organizations': [4.0, 4.0, 6.0, 5, 10.0]})
        self.assertEqual({unit for _, unit in answer.rows()[0][1]}, {'count'})
        # Fall Show, the concert, Fall Show 2, the film, the dinner and the picnic have no hours in.
        self.assertIn('6 events with no hours in left out.', answer.covers)
        self.assertIn('Crew-hours of one event', answer.covers)

    def test_a_small_group_is_in_the_table_and_has_no_bar(self):
        self.assertTrue(self.answer('typical').is_empty)
        self.add(3, self.l2)
        answer = self.answer('typical')
        self.assertEqual(sorted(answer.labels), ['Departments', 'Student organizations'])
        payload = answer.payload()
        self.assertEqual(payload['labels'], ['Student organizations'])
        self.assertEqual([len(series['data']) for series in payload['series']], [1, 1, 1])
        self.assertIn('fewer than 5 events is only in the table', answer.covers)

    def test_an_event_with_nothing_priced_is_left_out_and_counted(self):
        self.assertIn('1 event with nothing priced left out', self.answer('typical').covers)  # LNL's own picnic

    def test_it_can_be_split_by_fiscal_year_in_order(self):
        self.add(4, self.l2)
        answer = self.answer('typical', picks={'typical': 'year'})
        self.assertEqual(answer.labels, ['FY26', 'FY27'])
        self.assertEqual(self.figures(answer)['Events'], [2, 7])

    def test_it_can_be_split_by_kind_of_event(self):
        self.assertIn(self.film.kind.name, self.answer('typical', picks={'typical': 'kind'}).labels)
