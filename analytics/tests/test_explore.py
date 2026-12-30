"""The Explore tab: a count split one way over time, and two ways in a table."""
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from analytics import charts, explore, overview
from analytics.tests.util import Shows
from events.models import BaseEvent, Hours
from events.tests.generators import UserFactory


class ExploreTests(Shows, TestCase):
    tab = explore

    def test_it_counts_and_splits_as_the_first_overview_chart_does(self):
        for count, split, per in (('events', 'kind', 'term'), ('value', 'service', 'year'), ('events', 'service', 'month')):
            ours = self.answer('explore', count=count, split=split, per=per)
            self.tab = overview
            theirs = self.answer('over-time', count=count, split=split, per=per, coming='none')
            self.tab = explore
            self.assertEqual((ours.labels, self.figures(ours), ours.shape), (theirs.labels, self.figures(theirs), theirs.shape))

    def test_the_wide_chart_adds_up_each_group(self):
        answer = self.answer('explore', split='client', per='year')
        self.assertEqual(self.figures(answer), {'Student organizations': [0, 1, 2], 'Departments': [0, 1, 1],
                                                "LNL's own events": [0, 0, 1]})
        self.assertEqual(answer.title, 'Events by fiscal year')
        self.assertTrue(answer.spans)

    def test_the_table_has_a_cell_for_each_pair_of_groups(self):
        answer = self.answer('two-way', **{'split': 'client', 'and': 'service'})
        cells = {(row, series.label): series.data[index] for series in answer.series
                 for index, row in enumerate(answer.labels)}
        # Fall Show booked lighting and sound, so it is under both: the two splits are of the same events.
        self.assertEqual(cells['Student organizations', 'Lighting'], 2)
        self.assertEqual(cells['Student organizations', 'Sound'], 1)
        self.assertEqual(cells['Departments', 'Sound'], 2)
        self.assertEqual(cells['Departments', 'Lighting'], 0)
        self.assertEqual(answer.shape, charts.HEAT)
        self.assertIn('An event counts under each service it booked.', answer.covers)

    def test_service_value_is_shared_out_in_the_table_and_adds_up(self):
        answer = self.answer('two-way', count='value', fee='without', **{'split': 'service', 'and': 'kind'})
        work = explore.load(self.ask(count='value', fee='without'))
        self.assertEqual(sum(sum(series.data) for series in answer.series), sum(item.value for item in work))

    def test_with_no_second_split_the_table_says_to_pick_one(self):
        for second in ('none', 'kind'):  # the first split again is no second one
            answer = self.answer('two-way', **{'split': 'kind', 'and': second})
            self.assertTrue(answer.is_empty)
            self.assertEqual(answer.empty, 'Pick a second split under And by.')

    def test_the_load_reads_only_what_the_count_and_the_splits_need(self):
        with mock.patch('analytics.explore.charts.load', wraps=charts.load) as load:
            explore.load(self.ask())
            self.assertEqual(load.call_args.kwargs, {'priced': False, 'recent_priced': False, 'costs': False,
                                                     'booked': False, 'related': ()})
            explore.load(self.ask(count='full', **{'and': 'building'}))
            self.assertEqual(load.call_args.kwargs, {'priced': True, 'recent_priced': True, 'costs': True,
                                                     'booked': False, 'related': ('location__building',)})
            # The wide chart's file reads nothing only the table's split does.
            explore.load(self.ask(csv='explore', **{'and': 'service'}))
            self.assertFalse(load.call_args.kwargs['booked'])
            explore.load(self.ask(csv='two-way', **{'and': 'service'}))
            self.assertTrue(load.call_args.kwargs['booked'])

    def test_the_tiles_are_what_was_picked_and_the_events_behind_it(self):
        again = BaseEvent.objects.get(event_name='Fall Show 2')
        Hours.objects.create(event=again, user=UserFactory.create(), hours=Decimal('2.5'))
        self.assertEqual([stat.value for stat in explore.tiles(*self.loaded())], [4])
        hours, events = explore.tiles(*self.loaded(count='hours'))
        self.assertEqual((hours.label, hours.value, events.value, events.leads), ('Crew-hours, FY27 to date', 2, 4, charts.EVENTS))
