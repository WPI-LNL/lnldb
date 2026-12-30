"""What holds for every tab and every chart on it, so a new one is checked without a test of its own."""
import datetime
import json

from django.urls import reverse

from analytics import charts
from analytics.models import Milestone
from analytics.reports import REPORTS
from analytics.tests.util import PageShows, new_client
from analytics.views import TABS
from data.navigation import AREAS
from data.tests.util import ViewTestCase
from events.models import BaseEvent, Hours, Position, Rental, ServiceInstance
from events.tests.generators import BuildingFactory, LocationFactory, UserFactory
from finance.tests.test_activity import show, when


def address(key):
    return reverse('analytics:charts' if key == 'overview' else 'analytics:%s' % key)


class TabTests(PageShows, ViewTestCase):

    def setUp(self):
        super().setUp()
        self.allow('view_analytics', 'view_subledger')  # the books too, or the charts of payments aren't checked

    def test_every_tab_is_in_the_menu_and_refuses_someone_without_the_permission(self):
        area = next(area for area in AREAS if area.label == 'Analytics')
        self.assertLessEqual({address(key) for key in TABS}, {tab.url() for tab in area.tabs})
        labels = {tab.url(): tab.label for tab in area.tabs}
        self.assertEqual({key: tab.TITLE for key, tab in TABS.items()}, {key: labels[address(key)] for key in TABS})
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
        BaseEvent.objects.all().delete()
        for key in TABS:
            response = self.client.get(address(key))
            self.assertOk(response)
            self.assertNotContains(response, '<canvas')

    def test_no_tab_asks_more_as_events_are_added(self):
        def add(count):
            for number in range(count):
                self.book(show('More', when(2026, 9, 4), new_client(), sensitive=True), self.l2, self.s2)
                event = self.book(show('Older', when(2019 + number, 9, 4), new_client()), self.l2, self.s2)
                Hours.objects.create(event=event, user=UserFactory.create(), hours=3)
                Position.objects.create(event=event, person=UserFactory.create(), tier=Position.CHIEF)
        for key in TABS:
            with self.subTest(key):
                self.assertQueriesHold(address(key) + '?years=10', add)

    def test_every_choice_a_tab_offers_opens(self):
        for key in TABS:
            context = self.client.get(address(key)).context
            for select in [*context['bar'], *context['selects'],
                           *(each for card in context['cards'] for each in card['selects'])]:
                for value, _ in select.options:
                    self.assertOk(self.client.get(address(key), {select.name: value}))

    def test_junk_empty_and_repeated_choices_open_as_if_unasked(self):
        for key in TABS:
            context = self.client.get(address(key)).context
            names = {select.name for select in [*context['bar'], *context['selects'],
                                                *(each for card in context['cards'] for each in card['selects'])]}
            for junk in ('', 'junk', '-1', '9' * 30, '\x00', '\u0663', "'\"<b>"):
                for params in ({name: junk for name in [*names, 'projection', 'csv-of']}, {name: [junk, junk] for name in names}):
                    response = self.client.get(address(key), params)
                    self.assertOk(response)
                    self.assertEqual([tile.value for tile in response.context['tiles']],
                                     [tile.value for tile in context['tiles']], (key, junk))

    def test_a_menu_isnt_filled_in_by_the_browser(self):
        """Going Back, it would say what was picked last while the page shows something else."""
        page = self.client.get(address('overview')).content.decode()
        self.assertEqual(page.count(' onchange="'), page.count('autocomplete="off" onchange='))
        self.assertGreater(page.count(' onchange="'), 10)

    def test_odd_events_open_on_every_tab_and_report(self):
        nowhere = show('Nobody Nowhere', when(2026, 9, 5))
        backwards = show('Backwards', when(2026, 9, 6), self.student)
        BaseEvent.objects.filter(pk=backwards.pk).update(datetime_end=when(2026, 9, 1))
        BaseEvent.objects.filter(pk=nowhere.pk).update(time_unknown=True)
        free = self.book(show('Free', when(2026, 9, 7), self.student), self.l2)
        ServiceInstance.objects.filter(event=free).update(frozen_unit_price=0)
        for params in ({}, {'count': 'value', 'split': 'service'}, {'per': 'year', 'split': 'client'}):
            for key in TABS:
                self.assertOk(self.client.get(address(key), params))
        self.allow('view_people')
        for slug in REPORTS:
            self.assertOk(self.client.get(reverse('analytics:report', args=[slug])))
        self.assertEqual(self.client.get(reverse('analytics:workbook')).status_code, 200)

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
            self.assertContains(response, 'value="%d" checked autocomplete="off"' % hall.building.pk)
            self.assertContains(response, '<input type="hidden" name="building" value="%d"' % hall.building.pk)
            self.assertContains(response, '<option value="other" selected>Not SGA-funded</option>')

    def test_one_clients_pages_are_the_same_with_and_without_the_events_the_reader_cant_see(self):
        early = self.book(show('Quiet Lunch', when(2024, 9, 10), self.department, sensitive=True), self.s2)
        for event in (early, self.hidden):
            Hours.objects.create(event=event, user=UserFactory.create(), hours=3)
            Position.objects.create(event=event, person=UserFactory.create(), tier=Position.CHIEF)
            Rental.objects.create(event=event, name='Truss', cost=100, quantity=1)
        params = {'client': self.department.pk, 'years': '5'}
        addresses = [address(key) for key in TABS] + [
            '%s?csv=%s' % (address(key), chart.key) for key, tab in TABS.items() for chart in tab.CHARTS] + [
            reverse('analytics:report', args=['events']), reverse('analytics:report', args=['events']) + '?format=csv']

        def said(stats):
            return [(stat.label, stat.value, stat.sub) for stat in stats]

        def pages():
            found = {}
            for url in addresses:
                path, _, own = url.partition('?')
                response = self.client.get(path, {**params, **dict([own.split('=')] if own else [])})
                self.assertOk(response)
                context = response.context
                if context is None:
                    found[url] = response.content
                elif 'report' in context:
                    found[url] = said(context['report'].stats), [
                        (row.cells, row.url) for section in context['report'].sections for row in [*section.rows, section.total]]
                else:
                    found[url] = said(context['tiles']), [(card['title'], card['answer']) for card in context['cards']]
                if context is not None:
                    self.assertEqual(charts.ONLY_VISIBLE_NOTE in response.content.decode(), not sees_all, url)
            return found
        sees_all = False
        seen = pages()
        self.assertEqual(seen[address('overview')][0][0][1], 0)
        self.assertNotIn(charts.ONLY_VISIBLE_NOTE, self.client.get(address('overview')).content.decode())
        self.allow('view_hidden_event')
        sees_all = True
        everything = pages()
        self.assertEqual(everything[address('overview')][0][0][1], 1)
        for key in TABS:
            self.assertNotEqual(seen[address(key)], everything[address(key)], key)
        # Another client's now, so they stay in the charts that follow people through every event.
        for event in (early, self.hidden):
            event.org.clear()
            BaseEvent.objects.filter(pk=event.pk).update(billing_org=new_client())
        without = pages()
        for url in addresses:
            self.assertEqual(seen[url], without[url], url)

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
