"""The ways to a chart: the site's search, Overview's questions, Explore's ready-made questions, the links to each chart
of a tab, and what says a page is narrowed."""
from django.contrib.auth.models import Permission
from django.urls import reverse

from analytics import finds, views
from analytics.charts import COUNTS, SPLITS
from data.navigation import destinations
from data.tests.util import ViewTestCase


class FindsTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))

    def test_every_question_leads_to_a_chart_that_is_there(self):
        for question, tab, chart in finds.GUIDE:
            self.assertIn(chart, [each.key for each in views.TABS[tab].CHARTS], question)
        for words, choices in finds.PRESETS:
            self.assertIn(choices['count'], COUNTS, words)
            self.assertTrue({choices['split'], choices.get('and', choices['split'])} <= set(SPLITS), words)
            self.assertTrue(set(choices) <= set(views.PRESET_NAMES), words)

    def test_search_finds_a_chart_and_a_report_only_for_who_may_open_them(self):
        found = {page.label: page for page in destinations(self.user)}
        self.assertEqual(found['Busy weeks'].url, reverse('analytics:timing') + '#chart-weeks')
        self.assertEqual(found['Busy weeks'].where, 'Analytics › Timing')
        self.assertEqual(found['Busy weeks'].area, 'Analytics')
        self.assertIn('Event list', [page.label for page in destinations(self.user) if page.where == 'Analytics › Reports'])
        self.assertNotIn('Crew by person', [page.label for page in destinations(self.user)
                                    if page.where == 'Analytics › Reports'])  # asks for view_people
        self.user.user_permissions.clear()
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertFalse([page for page in destinations(self.user) if page.where.startswith('Analytics')])

    def test_overview_has_the_questions_and_a_long_tab_lists_its_charts(self):
        response = self.client.get(reverse('analytics:charts'), {'funding': 'other'})
        self.assertContains(response, 'Where to find')
        # A question keeps what the page is narrowed to, as a tab does.
        self.assertContains(response, 'href="%s?funding=other#chart-weeks"' % reverse('analytics:timing'))
        self.assertContains(response, '<nav class="lnl-jumps d-print-none mb-3" aria-label="On this tab">')
        self.assertContains(response, '<a href="#chart-services">')
        explore = self.client.get(reverse('analytics:explore'))
        self.assertNotContains(explore, 'Where to find')
        self.assertNotContains(explore, 'aria-label="On this tab"')  # two charts need no list
        self.assertEqual([words for words, _ in explore.context['presets']], [words for words, _ in finds.PRESETS])
        self.assertIn('count=hours', explore.context['presets'][0][1])

    def test_a_narrowed_page_says_so_and_each_can_be_let_go(self):
        self.assertEqual(self.client.get(reverse('analytics:charts')).context['chips'], [])
        response = self.client.get(reverse('analytics:charts'), {'funding': 'other', 'type': 'student_org'})
        self.assertEqual([(label, words) for label, words, _ in response.context['chips']],
                         [('Funding', 'Not SGA-funded'), ('Client type', 'Student organizations')])
        self.assertEqual(response.context['chips'][0][2], '?type=student_org')
        self.assertEqual(response.context['clear'], '?')
        self.assertContains(response, 'Clear all')
        self.assertNotContains(self.client.get(reverse('analytics:charts'), {'funding': 'other'}), 'Clear all')
