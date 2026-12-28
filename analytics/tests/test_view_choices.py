"""What a reader changes about one chart: what is on it, whether it is in percents, and the terms the second chart compares."""
import csv
import io

from django.test import SimpleTestCase
from django.urls import reverse

from analytics import charts
from analytics.charts import COLORS, LINES, STACKED, Answer, Series
from analytics.tests.util import PageShows
from analytics.views import TABS
from data.tests.util import ViewTestCase


class AnswerTests(SimpleTestCase):

    def answer(self, shape=STACKED, **more):
        return Answer(['FY26', 'FY27', 'FY28'], [Series('Shows', [3, 1, 0], COLORS[0]), Series('Films', [1, 1, 0], COLORS[1]),
                                                 Series('Rentals', [0, 2, 0], COLORS[2]),
                                                 Series('Most', [9, 9, 9], COLORS[0], drawn=False)],
                      'Fiscal year', shape=shape, **more)

    def test_a_stack_is_shared_out_over_its_bar_and_a_bar_of_nothing_has_no_percent(self):
        answer = self.answer()
        answer.share()
        self.assertEqual([series.data for series in answer.series],
                         [[75, 25, None], [25, 25, None], [0, 50, None], [9, 9, 9]])
        self.assertEqual(answer.series[0].counted, [3, 1, 0])
        self.assertTrue(answer.payload()['whole'])

    def test_what_is_taken_off_is_not_in_the_whole(self):
        answer = self.answer()
        answer.without({'Rentals'})
        answer.share()
        self.assertEqual([series.data[1] for series in answer.drawn], [50, 50])

    def test_overlapping_lines_are_a_percent_only_of_a_whole_they_name(self):
        self.assertFalse(self.answer(LINES).can_share)
        answer = self.answer(LINES, whole=lambda _, label: {'FY26': 4, 'FY27': 4, 'FY28': 0}[label])
        self.assertTrue(answer.can_share)
        answer.share()
        self.assertEqual(answer.series[0].data, [75, 25, None])
        self.assertFalse(answer.payload()['whole'])

    def test_a_line_that_is_no_part_of_the_whole_is_not_drawn_in_percents(self):
        answer = self.answer(LINES, whole=lambda name, _: None if name == 'Rentals' else 4)
        answer.share()
        self.assertEqual([series.label for series in answer.series], ['Shows', 'Films', 'Most'])

    def test_a_row_taken_off_takes_its_figures_and_its_days_with_it(self):
        answer = self.answer(spans=['a', 'b', 'c'])
        answer.without({'FY27'})
        self.assertEqual((answer.labels, answer.spans, answer.series[0].data), (['FY26', 'FY28'], ['a', 'c'], [3, 0]))


class PickedTests(SimpleTestCase):
    """The groups a chart names once some are taken off."""

    def ask(self, **picks):
        ask = charts.Ask.__new__(charts.Ask)
        ask.picks = picks
        return ask

    def test_the_next_biggest_is_named_and_no_color_changes_hands(self):
        ranked = list('ABCDEFGH')
        kept, rest, colors = charts.picked(self.ask(), 'x', ranked)
        self.assertEqual((kept, rest), (list('ABCDE'), list('FGH')))
        now, left, after = charts.picked(self.ask(**{'hide-x': 'B'}), 'x', ranked)
        self.assertEqual((now, left), (list('ACDEF'), list('GH')))
        self.assertEqual({name: after[name] for name in 'ACDE'}, {name: colors[name] for name in 'ACDE'})
        self.assertEqual(len(set(after.values())), len(after))

    def test_only_wins_over_hide(self):
        ask = self.ask(**{'only-x': 'A|B', 'hide-x': 'A'})
        self.assertEqual([ask.shows('x', name) for name in 'ABC'], [True, True, False])


class PageTests(PageShows, ViewTestCase):

    def setUp(self):
        super().setUp()
        self.allow('view_analytics', 'view_hidden_event', 'view_event_billing')

    def card(self, tab, key, **params):
        response = self.client.get(reverse('analytics:' + tab), params)
        self.assertOk(response)
        return next(card for card in response.context['cards'] if card['chart'].key == key), response

    def test_a_service_taken_off_leaves_the_chart_its_table_and_its_file(self):
        card, _ = self.card('charts', 'services')
        names = card['answer'].labels
        self.assertGreater(len(names), 2)
        card, response = self.card('charts', 'services', **{'hide-services': names[0]})
        self.assertEqual(card['answer'].labels, names[1:])
        self.assertEqual(response.context['payload']['services']['labels'], names[1:])
        self.assertIn('Not shown: %s.' % names[0], card['answer'].covers)
        self.assertEqual((card['show']['on'], card['show']['of']), (len(names) - 1, len(names)))
        text = self.client.get(reverse('analytics:charts'), {'hide-services': names[0], 'csv': 'services'}).content.decode()
        self.assertEqual([row[0] for row in csv.reader(io.StringIO(text))][1:], names[1:])

    def test_with_everything_taken_off_the_menu_is_still_there(self):
        card, response = self.card('charts', 'services', **{'only-services': 'none'})
        self.assertTrue(card['answer'].is_empty)
        self.assertEqual(card['show']['on'], 0)
        self.assertContains(response, 'Nothing is ticked under Show.')
        self.assertContains(response, 'data-lnl-show="services"')

    def test_a_part_left_on_of_another_choice_leaves_nothing_off(self):
        def drawn(**params):
            return [series.label for series in self.card('charts', 'over-time', **params)[0]['answer'].drawn]
        left_on = {'only-over-time': 'Lighting'}
        self.assertEqual(drawn(split='service', **left_on), ['Lighting'])
        self.assertEqual(drawn(split='kind', **left_on), drawn(split='kind'))

    def test_a_chart_in_percents_says_what_of_and_its_file_does_too(self):
        card, _ = self.card('timing', 'notice', **{'as-notice': 'percent'})
        self.assertEqual({round(sum(series.data[index] for series in card['answer'].drawn))
                          for index, whole in enumerate(card['answer'].series[0].data) if whole is not None}, {100})
        self.assertIn('Percent of what each bar shows.', card['answer'].covers)
        text = self.client.get(reverse('analytics:timing'), {'as-notice': 'percent', 'csv': 'notice'}).content.decode()
        self.assertIn('(%)', text.splitlines()[0])

    def test_every_chart_opens_with_everything_off_and_in_percents(self):
        for tab, module in TABS.items():
            keys = [chart.key for chart in module.CHARTS]
            address = reverse('analytics:' + ('charts' if tab == 'overview' else tab))
            for split in ('kind', 'service', 'client'):
                for params in ({'as-' + key: 'percent' for key in keys}, {'only-' + key: 'none' for key in keys}):
                    with self.subTest(tab=tab, split=split, params=params):
                        self.assertOk(self.client.get(address, {**params, 'split': split}))

    def test_a_term_button_keeps_how_far_apart_the_two_terms_are(self):
        def terms(**params):
            switch = self.card('charts', 'term', **params)[0]['switches'][0]
            return {words: address for words, _, address, _ in switch['buttons']}
        self.assertIn('term=C26', terms(term='A25')['C'])
        self.assertNotIn('against', terms(term='A25')['C'])
        self.assertIn('against=none', terms(term='A25', against='none')['C'])
        # Compared with another term of the same year, which another button can't keep.
        self.assertNotIn('against', terms(term='A25', against='C26')['A'])

    def test_comparing_with_the_year_before_by_its_name_is_the_same_choice_and_no_warning(self):
        card, response = self.card('charts', 'term', term='A26', against='A25')
        self.assertEqual(card['selects'][-1].chosen, 'year')
        self.assertFalse([warning for warning in response.context['warnings'] if 'not a choice' in warning])
