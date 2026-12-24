"""What holds for every tab and every chart on it, so a new one is checked without a test of its own."""
import datetime
import json
from unittest import mock

from django.contrib.auth.models import Permission
from django.urls import reverse

from analytics import charts
from analytics.models import Milestone
from analytics.tests.test_charts import Shows
from analytics.views import TABS
from data.navigation import AREAS
from data.tests.util import ViewTestCase
from events.models import Hours, Position
from events.tests.generators import BuildingFactory, LocationFactory, OrgFactory, UserFactory
from finance.tests.test_activity import TODAY, show, when


def address(key):
    return reverse('analytics:charts' if key == 'overview' else 'analytics:%s' % key)


class TabTests(Shows, ViewTestCase):

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        patcher = mock.patch('analytics.views.timezone.localdate', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_tab_is_in_the_menu_and_refuses_someone_without_the_permission(self):
        area = next(area for area in AREAS if area.label == 'Analytics')
        self.assertLessEqual({address(key) for key in TABS}, {tab.url() for tab in area.tabs})
        self.user.user_permissions.clear()
        for key, tab in TABS.items():
            for params in ({}, {'csv': tab.CHARTS[0].key}):
                self.assertEqual(self.client.get(address(key), params).status_code, 403, key)

    def test_every_chart_says_what_it_counts_and_has_a_figure_for_every_label(self):
        for key, tab in TABS.items():
            response = self.client.get(address(key), {'years': '5'})
            self.assertOk(response)
            self.assertEqual(len({chart.key for chart in tab.CHARTS}), len(tab.CHARTS), key)
            for card in response.context['cards']:
                answer, name = card['answer'], (key, card['chart'].key)
                self.assertTrue(answer.covers and answer.first, name)
                self.assertLessEqual(len([each for each in answer.series if each.drawn]),
                                     99 if answer.shape == charts.HEAT else charts.MOST, name)
                for series in answer.series:
                    self.assertEqual(len(series.data), len(answer.labels), name)
                json.dumps(answer.payload())
                download = self.client.get(address(key), {'csv': card['chart'].key, 'years': '5'})
                self.assertEqual(len(download.content.decode('utf-8-sig').splitlines()), len(answer.labels) + 1, name)
            self.assertEqual(self.client.get(address(key), {'csv': 'nothing'}).status_code, 404)

    def test_no_tab_names_an_event_or_a_person(self):
        for key in TABS:
            response = self.client.get(address(key))
            for name in ('Fall Show', 'A Film', 'Club Picnic', 'Quiet Dinner'):
                self.assertNotContains(response, name)

    def test_every_tab_opens_with_nothing_to_draw(self):
        from events.models import BaseEvent
        BaseEvent.objects.all().delete()
        for key in TABS:
            response = self.client.get(address(key))
            self.assertOk(response)
            self.assertNotContains(response, '<canvas')

    def test_no_tab_asks_more_as_events_are_added(self):
        def add(count):
            for number in range(count):
                self.book(show('More', when(2026, 9, 4), OrgFactory.create(), sensitive=True), self.l2, self.s2)
                event = self.book(show('Older', when(2019 + number, 9, 4), OrgFactory.create()), self.l2, self.s2)
                Hours.objects.create(event=event, user=UserFactory.create(), hours=3)
                Position.objects.create(event=event, person=UserFactory.create(), tier=Position.CHIEF)
        for key in TABS:
            with self.subTest(key):
                self.assertQueriesHold(address(key) + '?years=10', add)

    def test_every_choice_a_tab_offers_opens(self):
        for key in TABS:
            context = self.client.get(address(key)).context
            for select in [*context['selects'], *(each for card in context['cards'] for each in card['selects'])]:
                for value, _ in select.options:
                    self.assertOk(self.client.get(address(key), {select.name: value}))

    def test_every_tab_can_be_narrowed_to_a_building_and_to_funding(self):
        hall = LocationFactory.create(building=BuildingFactory.create(name='Example Hall'))
        for event, fields in ((self.film, {'location': hall}), (self.hidden, {'is_sga_funded': True})):
            for name, value in fields.items():
                setattr(event, name, value)
            event.save()
        for key in TABS:
            for params, options in (({'building': hall.building.pk}, 1), ({'funding': 'funded'}, 1),
                                    ({'funding': 'other', 'building': hall.building.pk}, 1), ({'building': '999'}, 4)):
                if key in ('overview', 'timing'):
                    response = self.client.get(address(key), params)
                    self.assertEqual(response.context['tiles'][0].value, options, (key, params))
            response = self.client.get(address(key), {'building': hall.building.pk, 'funding': 'other'})
            self.assertContains(response, '<option value="%d" selected>Example Hall</option>' % hall.building.pk)
            self.assertContains(response, '<option value="other" selected>Not SGA-funded</option>')

    def test_a_milestone_is_on_every_chart_of_terms_or_years_that_has_its_day(self):
        Milestone.objects.create(day=datetime.date(2026, 7, 1), label='New price list', notes='Kept to the admin')
        Milestone.objects.create(day=datetime.date(2010, 7, 1), label='Long before')
        for key in TABS:
            response = self.client.get(address(key))
            for card in response.context['cards']:
                self.assertEqual(len(card['answer'].marks), 1 if card['answer'].spans else 0, card['chart'].key)
            self.assertNotContains(response, 'Long before')
            self.assertNotContains(response, 'Kept to the admin')
        self.assertContains(self.client.get(address('money')), '1: New price list, Jul 1, 2026.')
        # The first day of FY27 is where the third of three years begins.
        self.assertEqual(self.client.get(address('money')).context['payload']['worth']['marks'], [2])
