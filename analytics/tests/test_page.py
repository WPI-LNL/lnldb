"""The analytics page: who may open it, what each choice changes, the figures under a chart and its CSV."""
import csv
import io
import json
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import Permission
from django.contrib.staticfiles import finders
from django.urls import reverse
from django.utils.html import escape

from analytics import charts, overview, views
from analytics.charts import SERVICE_VALUE_NOTE
from analytics.reports import activity_trends
from analytics.tests.util import PageShows, new_client
from data.tests.util import ViewTestCase
from events.models import BaseEvent, Building, Category, EventKind, Extra, Service
from events.tests.generators import OrgFactory
from finance import activity
from finance.tests.test_activity import TODAY, show, when


class PermissionTests(ViewTestCase):
    def test_the_page_refuses_someone_without_the_permission(self):
        self.assertEqual(self.client.get(reverse('analytics:charts')).status_code, 403)

    def test_the_page_opens_with_the_permission_and_nothing_to_draw(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        response = self.client.get(reverse('analytics:charts'))
        self.assertOk(response)
        self.assertContains(response, 'No events')
        self.assertNotContains(response, '<canvas')

    def test_the_permission_has_no_table_behind_it(self):
        permission = Permission.objects.get(codename='view_analytics')
        self.assertEqual((permission.content_type.app_label, permission.name), ('analytics', 'See analytics'))
        # Nothing but the app's three permissions: no add, change or delete.
        self.assertEqual(Permission.objects.filter(content_type__app_label='analytics',
                                                   content_type__model='analytics').count(), 3)


class PageTests(PageShows, ViewTestCase):
    """The Overview tab."""

    def setUp(self):
        super().setUp()
        self.allow('view_analytics')

    def get(self, **params):
        response = self.client.get(reverse('analytics:charts'), params)
        self.assertOk(response)
        return response

    def drawn(self, **params):
        return self.get(**params).context['payload']

    def total(self, answer, index=-1):
        return sum(series['data'][index] for series in answer['series'])

    def test_it_draws_every_chart_with_its_figures_folded_under_it(self):
        response = self.get()
        self.assertEqual(list(response.context['payload']), ['over-time', 'term', 'funding', 'services', 'clients'])
        self.assertContains(response, '<canvas', count=5)
        self.assertContains(response, '<details class="lnl-figures">', count=5)
        self.assertNotContains(response, '<details class="lnl-figures" open')
        self.assertContains(response, 'A26 against A25')
        self.assertContains(response, 'Events, FY27 to date')
        # Each chart is a heading, and a chart's own form comes back to it and not to the top of the page.
        for key in ('over-time', 'term'):
            self.assertContains(response, '<form class="lnl-filters lnl-chart-menus d-print-none" method="get" '
                                          'action="#chart-%s">' % key)
        for key in response.context['payload']:
            self.assertContains(response, 'id="chart-%s"' % key, count=1)
        self.assertContains(response, '<h2 class="card-title">', count=7)  # and Where to find, and the notes
        self.assertContains(response, '<h2 class="card-title">SGA-funded and not</h2>')
        # On a phone a wide table of figures keeps each row's name in view while the figures scroll.
        self.assertContains(response, '<table class="table lnl-table lnl-pin-first">', count=5)
        # The page loads Chart.js itself, after the page is read.
        self.assertContains(response, '<script defer src="/static/js/Chart.bundle.min.js">')

    def test_a_menu_at_the_top_goes_to_the_top_and_not_to_the_chart_changed_last(self):
        """An empty address would keep the #chart- a chart's own menu left there."""
        self.assertContains(self.get(), 'id="analytics-bar" method="get" action="%s"' % reverse('analytics:charts'),
                            count=1)

    def test_the_bar_has_only_what_every_tab_has_and_a_tabs_own_menus_are_under_it(self):
        """The bar is the one finance has under its tabs. Each form keeps the other's choices."""
        for key in views.TABS:
            context = self.client.get(reverse('analytics:' + ('charts' if key == 'overview' else key))).context
            self.assertEqual([select.name for select in context['years']], ['since', 'upto'], key)
            self.assertEqual([select.name for select in context['bar']], ['terms', 'building', 'funding'], key)
        response = self.client.get(reverse('analytics:explore'), {'funding': 'other', 'split': 'building'})
        self.assertEqual([select.name for select in response.context['selects']], ['count', 'split', 'and', 'per'])
        # The rental fee has a menu only while what is counted has it in it.
        self.assertEqual(self.client.get(reverse('analytics:explore'), {'count': 'value'}).context['selects'][-1].name, 'fee')
        page = response.content.decode()
        bar, own = page.split('id="analytics-bar"')[1].split('container-fluid content')
        self.assertIn('<input type="hidden" name="split" value="building">', bar)
        self.assertIn('lnl-partition', bar)
        self.assertIn('<input type="hidden" name="funding" value="other">', own[:own.index('id="chart-')])

    def test_the_script_keeps_what_a_browser_showed_to_be_needed(self):
        script = Path(finders.find('js/analytics.js')).read_text(encoding='utf8')
        for why, line in (('a cut name is whole in its tooltip', 'answer.labels[items[0].index]'),
                          ('a milestone is placed along the axis', 'axis.width - axis.paddingLeft - axis.paddingRight'),
                          ('a chart is drawn at once', 'animation: {duration: 0}'),
                          ('a choice draws the page in place, at the address a reload would have',
                           "window.history.pushState(null, '', url)"),
                          ('a new tab starts at its top at once, not by sliding there', "behavior: 'instant'"),
                          ('a page that could not be fetched is loaded the usual way', 'window.location.href = url'),
                          ('the partition switch keeps the focus it had', 'document.querySelectorAll(LINKS)[place]'),
                          ('a tab that is not charts is the browser\'s to open',
                           'chartTabs().indexOf(link.pathname) !== -1'),
                          ('a tab of charts is fetched once, here, and not by the browser as well',
                           "if (chartTabs().indexOf(link.pathname) !== -1) { link.target = '_self'; }"),
                          ('and is still drawn in place', "(link.target && link.target !== '_self')"),
                          ('a page nobody is waiting for any more leaves the line', 'if (ahead.stop) { ahead.stop.abort(); }'),
                          ('nothing is fetched ahead while a page that was asked for is coming',
                           'if (!coming) { page(link.href); }'),
                          ('a page that never comes is let go', 'setTimeout(function () { stop.abort(); }, PATIENCE)'),
                          ('a second choice keeps the one still on its way',
                           'if (to.searchParams.has(name)) { first.searchParams.set(name, to.searchParams.get(name)); }'),
                          ('a screen reader is told another tab is open, or that the charts changed',
                           "said.textContent = same ? 'Charts updated.' : next.title"),
                          ('the link that skips to the page keeps the focus it gave', 'if (coming || here() !== shownAt)')):
            self.assertIn(line, script, why)
        self.assertIn('picked.focus({preventScroll: true})',  # the menu that was used keeps the focus, on any page
                      Path(finders.find('js/lnl.js')).read_text(encoding='utf8'))

    def test_the_browser_still_leaves_a_link_with_a_target_alone(self):
        """A browser showed it: a tab of charts the pointer rested on was asked for twice, once by the script and once
        by the browser's own rules in ``base.html``. The script gives those tabs a target because the rules skip one."""
        from django.template.loader import get_template
        with open(get_template('base.html').origin.name, encoding='utf8') as base:
            self.assertIn('.lnl-shell a:not([target])', base.read())

    def test_the_page_names_the_tabs_drawn_in_its_place(self):
        """Reports has a stylesheet a tab of charts never read, so the script leaves it to the browser."""
        paths = [reverse('analytics:' + name) for name in ('charts', 'timing', 'clients', 'services', 'money', 'crew',
                                                           'explore')]
        self.assertContains(self.get(), 'data-lnl-chart-tabs="%s"' % ' '.join(paths), count=1)
        self.assertNotIn(reverse('analytics:reports'), paths)

    def test_the_page_says_how_service_value_is_worked_out(self):
        response = self.get()
        self.assertContains(response, 'How these figures are worked out', count=1)
        self.assertContains(response, escape(SERVICE_VALUE_NOTE), count=1)

    def test_no_two_menus_on_a_tab_have_one_name_so_each_sets_one_thing(self):
        for key in views.TABS:
            context = self.client.get(reverse('analytics:' + ('charts' if key == 'overview' else key))).context
            names = [select.name for part in ('years', 'bar', 'more', 'selects') for select in context[part]]
            names += [name for card in context['cards'] for name in card['names']]
            self.assertEqual(sorted(names), sorted(set(names)), key)

    def test_the_rental_fee_choice_is_kept_by_the_charts_forms_and_said_where_it_has_no_menu(self):
        explore = reverse('analytics:explore')
        response = self.client.get(explore, {'count': 'value'})
        self.assertContains(response, '<option value="with" selected>With rental fee</option>')
        self.assertContains(response, 'Service value with rental fee by term')
        response = self.client.get(explore, {'fee': 'without', 'count': 'value'})
        self.assertContains(response, '<option value="without" selected>Without rental fee</option>')
        self.assertContains(response, 'Service value without rental fee by term')
        # Overview has no menu for it, and its tile counts by it: the bar says it is on, and lets it go.
        response = self.get(fee='without')
        self.assertNotContains(response, 'id="f-fee"')
        self.assertEqual([(label, words) for label, words, _ in response.context['chips']],
                         [('Service value', 'Without rental fee')])
        # The three charts with menus, and the bar under the tabs.
        self.assertContains(response, '<input type="hidden" name="fee" value="without">', count=4)

    def test_the_years_are_one_filter_in_the_bar_from_any_first_year_to_any_last(self):
        response = self.get()
        for name in ('since', 'upto'):
            self.assertContains(response, 'id="f-%s"' % name, count=1)
        self.assertNotContains(response, 'id="f-years"')
        self.assertEqual(response.context['selects'], [])
        self.assertEqual(response.context['cards'][0]['names'], ['per', 'coming'])

        def labels(**asked):
            return self.get(per='year', **asked).context['cards'][0]['answer'].labels
        self.assertEqual(labels(since='2027'), ['FY27 so far'])
        self.assertEqual(labels(since='2024', upto='2025'), ['FY24', 'FY25'])
        # An older address said how many years, and still does.
        self.assertEqual(len(labels(years='5')), 5)
        # A first year after the last is let go without a word: the usual three years, up to the last.
        response = self.get(since='2027', upto='2025', per='year')
        since, upto = response.context['years']
        self.assertEqual((since.chosen, upto.chosen), ('', '2025'))
        self.assertEqual(response.context['cards'][0]['answer'].labels, ['FY23', 'FY24', 'FY25'])
        self.assertFalse([warning for warning in response.context['warnings'] if 'not a choice' in warning])
        # The first year stops at the last, and the year a page opens at is in no address.
        self.assertEqual(since.options[:3], (('2025', 'FY25'), ('2024', 'FY24'), ('', 'FY23')))

    def test_each_choice_changes_the_figures_and_is_kept_in_the_address(self):
        opened = self.drawn()['over-time']
        self.assertEqual(self.total(opened), 4)
        # What it counts and how it splits it are Explore's to ask: an address that names them here changes nothing.
        asked = self.drawn(count='value', split='service')['over-time']
        self.assertEqual((asked['unit'], asked['shape'], self.total(asked)), (opened['unit'], opened['shape'], 4))
        self.assertEqual(self.drawn(per='year')['over-time']['labels'], ['FY25', 'FY26', 'FY27 so far'])
        self.assertEqual(self.total(self.drawn(projection='hide')['over-time']), 3)
        self.assertEqual(self.total(self.drawn(projection='only')['over-time']), 1)
        self.assertEqual(self.drawn(term='A25')['term']['series'][0]['label'], 'A25')
        self.assertEqual([series['label'] for series in self.drawn(term='A25', against='C26')['term']['series']],
                         ['A25', 'C26'])
        # A term is never compared with itself: that falls back to a year before, as a term nobody typed in does.
        for against in ('A26', 'A99'):
            self.assertEqual([series['label'] for series in self.drawn(term='A26', against=against)['term']['series']],
                             ['A26 so far', 'A25'])
        # A form that changes one choice carries the others, and the partition switch does too.
        response = self.get(split='client', years='5', term='A25')
        self.assertContains(response, '<input type="hidden" name="split" value="client">')
        self.assertContains(response, '<input type="hidden" name="term" value="A25">')
        self.assertContains(response, 'split=client')

    def test_a_choice_asked_for_wrongly_falls_back_to_what_the_page_opens_on(self):
        self.assertEqual(self.drawn(count='x', split='y', per='z', years='99', term='Q1', projection='w'),
                         self.drawn())

    def test_more_filters_narrow_every_chart_by_what_only_code_can_say(self):
        def events(**params):
            answer = self.drawn(per='year', **params).get('over-time')  # a chart with nothing to draw isn't there
            return self.total(answer) if answer else 0
        self.assertEqual(events(), 4)
        # Masque's show and the film are a student organization's, the dinner a department's and the picnic LNL's own.
        self.assertEqual([events(type=kind) for kind in ('student_org', 'department', 'internal', 'unknown', 'outside')],
                         [2, 1, 1, 0, 0])
        self.assertEqual(events(kind=EventKind.for_purpose(EventKind.Purpose.FILM).pk), 1)
        self.assertEqual(events(service=Category.objects.get(name='Sound').pk), 1)
        self.assertEqual(events(client=self.student.pk), 3)
        self.assertEqual(events(client=self.student.pk, type='internal'), 1)
        # The tiles and the other tabs follow, and the menus are open when one is narrowing the page.
        response = self.get(type='department')
        self.assertContains(response, '<details class="lnl-more-filters" open>')
        self.assertNotContains(self.get(), '<details class="lnl-more-filters" open>')
        self.assertEqual(response.context['tiles'][0].value, 1)
        crew = self.client.get(reverse('analytics:crew'), {'client': self.department.pk})
        self.assertContains(crew, 'Every client')

    def test_an_odd_run_of_half_width_cards_ends_with_one_that_fills_its_row(self):
        def card(wide, columns=3):
            return {'chart': mock.Mock(wide=wide), 'answer': mock.Mock(shape=charts.HEAT, series=[None] * columns)}
        for widths, drawn in (((False, False), [False, False]), ((False,), [True]),
                              ((True, False, False, False, True, False), [True, False, False, True, True, True])):
            cards = [card(wide) for wide in widths]
            views._fill_rows(cards)
            self.assertEqual([each['wide'] for each in cards], drawn)
        # A table of cells with a column for each of many years fills the row, so its figures fit their cells.
        cards = [card(False), card(False, columns=views.MANY_COLUMNS + 1), card(False)]
        views._fill_rows(cards)
        self.assertEqual([each['wide'] for each in cards], [True, True, True])
        for key in views.TABS:
            cards = self.client.get(reverse('analytics:charts' if key == 'overview' else 'analytics:' + key)).context['cards']
            halves, row = 0, []
            for each in cards:
                halves = 0 if each['wide'] else halves + 1
                row.append(halves)
            self.assertEqual(halves % 2, 0, key)

    def test_the_terms_filter_keeps_the_events_of_the_terms_ticked_in_every_year(self):
        def events(**params):
            answer = self.drawn(per='year', **params).get('over-time')
            return sum(sum(series['data']) for series in answer['series']) if answer else 0
        self.assertEqual(events(terms='C'), 1)
        self.assertEqual(events(terms='E1,E2'), 0)
        self.assertEqual(events(terms='A') + 1, events(terms='A,C'))
        self.assertEqual(events(terms='A,C'), events())
        # A term left out has no column, the list a tile opens is cut the same way, and a wrong letter is said.
        labels = self.drawn(terms='A')['over-time']['labels']
        self.assertTrue(labels and all(label.startswith('A') for label in labels), labels)
        response = self.get(terms='C,Z')
        self.assertIn('terms=C', response.context['tiles'][0].url)
        self.assertEqual(len(response.context['warnings']), len(self.get(terms='C').context['warnings']) + 1)

    def test_a_filter_takes_several_and_keeps_the_events_that_fit_any(self):
        def events(**params):
            answer = self.drawn(per='year', **params).get('over-time')
            return self.total(answer) if answer else 0
        film = EventKind.for_purpose(EventKind.Purpose.FILM).pk
        other = BaseEvent.objects.get(event_name='Fall Show 2').kind_id
        lighting, sound = (Category.objects.get(name=name).pk for name in ('Lighting', 'Sound'))
        self.assertEqual(events(type='student_org,department'), 3)
        self.assertEqual(events(type='department,internal'), 2)
        self.assertEqual(events(kind='%d,%d' % (film, other)), events(kind=film) + events(kind=other))
        self.assertEqual(events(service='%d,%d' % (lighting, sound)), 2)
        buildings = sorted({event.location.building_id for event in BaseEvent.objects.all()})
        self.assertEqual(events(building=','.join(map(str, buildings))), 4)
        # One that isn't a choice is said and left out; the rest still narrow.
        response = self.get(type='department,nothing')
        self.assertEqual(response.context['tiles'][0].value, 1)
        self.assertContains(response, 'Client type &quot;nothing&quot; is not a choice here, so this shows Departments.')
        # The menu is boxes to tick, with what is ticked in the one box the form sends, and the links carry it.
        response = self.get(type='student_org,department')
        self.assertContains(response, '<input type="hidden" name="type" value="student_org,department"')
        self.assertContains(response, 'value="department" checked')
        self.assertContains(response, 'Student organizations, Departments</button>')
        self.assertIn('type=student_org%2Cdepartment', next(link for link in response.context['cards'][0]['links'] if link))
        listed = self.client.get(reverse('analytics:report', args=['events']), {'type': 'student_org,department', 'fy': '2027'})
        self.assertContains(listed, 'Fall Show 2')
        self.assertNotContains(listed, 'Club Picnic')
        # The one service or add-on is offered only with one category picked.
        self.assertContains(self.get(service=lighting), 'Service or add-on')
        self.assertNotContains(self.get(service='%d,%d' % (lighting, sound)), 'Service or add-on')

    def test_two_add_ons_of_one_name_are_told_apart_in_the_menu(self):
        lighting = Category.objects.get(name='Lighting')
        Extra.objects.create(name='Hazer', cost=Decimal('20.00'), desc='The old one', category=lighting, disappear=True)
        response = self.get(service=lighting.pk)
        self.assertContains(response, '>Hazer</option>', count=1)
        self.assertContains(response, '>Hazer (retired)</option>', count=1)
        # Two still offered say their prices.
        Extra.objects.create(name='Hazer', cost=Decimal('30.00'), desc='The big one', category=lighting)
        response = self.get(service=lighting.pk)
        for words in ('Hazer, $25.00', 'Hazer, $30.00', 'Hazer (retired)'):
            self.assertContains(response, '>%s</option>' % words, count=1)

    def test_a_row_of_services_booked_leads_to_the_events_that_booked_it(self):
        lighting = Category.objects.get(name='Lighting')
        response = self.client.get(reverse('analytics:services'), {'booked': lighting.pk, 'per': 'year'})
        card = next(card for card in response.context['cards'] if card['chart'].key == 'booked')
        self.assertEqual(card['answer'].labels, ['L2: Basic Dynamic Lighting'])
        link = card['links'][0]
        self.assertIn('service=%d&item=service-%d' % (lighting.pk, self.l2.pk), link)
        # Fall Show and Fall Show 2: the two the row counts.
        self.assertEqual(len(self.client.get(link).context['report'].sections[0].rows), card['answer'].series[-1].data[0])
        self.assertContains(response, 'Click a service or extra for its events.')

    def test_one_service_or_extra_narrows_every_chart_and_the_list_of_events(self):
        def events(**params):
            answer = self.drawn(per='year', **params).get('over-time')
            return self.total(answer) if answer else 0
        lighting, sound = (Category.objects.get(name=name).pk for name in ('Lighting', 'Sound'))
        hazy = BaseEvent.objects.get(event_name='Fall Show 2')
        self.book(hazy, haze=2)
        other = Service.objects.create(longname='L3: Another Lighting', base_cost=Decimal('500.00'), category=self.lighting)
        self.assertEqual(events(service=lighting), 1)
        self.assertEqual(events(service=lighting, item='service-%d' % self.l2.pk), 1)
        self.assertEqual(events(service=lighting, item='service-%d' % other.pk), 0)
        self.assertEqual(events(service=lighting, item='extra-%d' % self.haze.pk), 1)
        # One of another category, or junk, is the category alone, and nothing is said about it.
        for item in ('service-%d' % self.s2.pk, 'extra-%d' % self.haze.pk, 'x'):
            response = self.get(service=sound, item=item)
            self.assertEqual(response.context['tiles'][0].value, 1)
            self.assertNotContains(response, 'is not a choice here')
        # With no category picked there is no such menu, and nothing is narrowed.
        self.assertEqual(events(item='service-%d' % self.l2.pk), 4)
        response = self.get(service=lighting, item='extra-%d' % self.haze.pk)
        # Under its Add-ons heading it is its name alone.
        self.assertContains(response, '<option value="extra-%d" selected>Hazer</option>' % self.haze.pk)
        # A bar leads to its events with the same filter, and the list counts the same ones.
        link = next(link for link in response.context['cards'][0]['links'] if link)
        self.assertIn('item=extra-%d' % self.haze.pk, link)
        listed = self.client.get(reverse('analytics:report', args=['events']),
                                 {'service': lighting, 'item': 'extra-%d' % self.haze.pk, 'fy': '2027'})
        self.assertContains(listed, 'Fall Show 2')
        self.assertNotContains(listed, 'A Film')

    def test_whoever_may_look_clients_up_picks_one_by_typing_and_nobody_else_is_offered_it(self):
        picker = 'data-ajax-select="autocompleteselect"'
        self.assertNotContains(self.get(), picker)
        # A link still narrows the page for them, with the menu that lets the client go.
        response = self.get(client=self.student.pk)
        self.assertNotContains(response, picker)
        self.assertContains(response, 'Every client')
        # They are told the name of a client they can see an event of, and of no other, whatever id is typed.
        self.assertContains(response, 'Client: %s' % self.student.name)
        unseen = new_client()
        response = self.get(client=unseen.pk)
        self.assertNotContains(response, unseen.name)
        self.assertContains(response, 'Client: One client')
        # A number no year or id is as long as is left out, where it broke the page.
        self.assertOk(self.get(client='9' * 5000, since='9' * 5000, upto='9' * 5000))
        self.user.user_permissions.add(Permission.objects.get(codename='view_org'))
        response = self.get()
        self.assertContains(response, picker, count=1)
        self.assertContains(response, ' id="f-client"', count=1)
        # The client the page is narrowed to stands in the picker, and it narrows the page as the link did.
        response = self.get(client=self.student.pk)
        self.assertContains(response, ' id="f-client"', count=1)
        self.assertContains(response, 'value="%d"' % self.student.pk)
        self.assertNotContains(response, 'Every client')
        self.assertEqual(response.context['tiles'][0].value, 3)
        self.assertNotIn('client_text', dict(self.get(client_text='Mas').context['kept']))

    def test_what_only_code_can_say_is_asked_of_no_event_older_than_the_page_reads(self):
        """Every event on file was read to narrow a page of three years, which was most of the page's time."""
        self.book(show('Long Ago', when(2019, 9, 10), self.department), self.s2)
        read, real = [], activity.load_any

        def load_any(*args, **kwargs):
            work = real(*args, **kwargs)
            read.append({item.event.event_name for item in work})
            return work
        choices = ({'type': 'department'}, {'service': Category.objects.get(name='Sound').pk},
                   {'client': self.department.pk})
        with mock.patch('finance.activity.load_any', side_effect=load_any):
            for tab in ('charts', 'timing', 'clients', 'services', 'money', 'crew'):
                for choice in choices:
                    self.assertOk(self.client.get(reverse('analytics:' + tab), choice))
            # Once a page, whatever on it reads the events.
            self.assertEqual(len(read), 18)
            self.assertEqual([names for names in read if 'Long Ago' in names], [])
            self.assertEqual([names for names in read if 'Concert' not in names], [])
            # Ten years reach it and count it, and so does a list of the events of its year.
            by_year = self.drawn(per='year', years='10', type='department')['over-time']
            self.assertIn('Long Ago', read[-1])
            self.assertEqual(self.total(by_year, by_year['labels'].index('FY20')), 1)
            listed = self.client.get(reverse('analytics:report', args=['events']),
                                     {'from': '2019-07-01', 'to': '2020-06-30', 'type': 'department'})
            self.assertContains(listed, 'Long Ago')
            self.assertEqual(len(read), 20)

    def test_a_page_can_end_at_an_earlier_fiscal_year(self):
        answer = self.drawn(per='year', upto='2026')['over-time']
        self.assertEqual(answer['labels'], ['FY24', 'FY25', 'FY26'])
        self.assertEqual([self.total(answer, index) for index in range(3)], [0, 0, 2])
        response = self.get(upto='2026')
        # The year is whole, so nothing is "to date", and it is beside the whole year before.
        self.assertEqual(response.context['tiles'][0].label, 'Events, FY26')
        self.assertContains(response, 'in FY25')
        # A year that isn't over, or was never one, is today.
        for year in ('2027', '1066', 'soon'):
            self.assertEqual(self.drawn(per='year', upto=year)['over-time']['labels'][-1], 'FY27 so far')

    def test_a_year_of_a_chart_leads_to_its_events_narrowed_as_the_page_is(self):
        response = self.get(per='year', funding='other', projection='hide', years='5')
        link = '%s?funding=other&amp;projection=hide&amp;from=2026-07-01&amp;to=2027-06-30' % reverse(
            'analytics:report', args=['events'])
        self.assertContains(response, '<a href="%s" title="The events of FY27 so far">' % link)
        self.assertEqual(response.context['payload']['over-time']['links'][-1], link.replace('&amp;', '&'))
        self.assertContains(response, 'Click a fiscal year for its events.')
        # The list counts what the bar did.
        listed = self.client.get(link.replace('&amp;', '&')).context['report']
        self.assertEqual(len(listed.sections[0].rows),
                         self.total(self.drawn(per='year', funding='other', projection='hide')['over-time']))
        # A chart the menus don't narrow leads nowhere.
        crew = {card['chart'].key: card for card in self.client.get(reverse('analytics:crew')).context['cards']}
        self.assertIsNone(crew['staying']['links'])

    def test_a_service_a_client_or_a_building_of_a_chart_leads_to_its_own_events(self):
        cards = {card['chart'].key: card for card in self.get(projection='hide').context['cards']}
        for key in ('services', 'clients'):
            answer, links = cards[key]['answer'], cards[key]['links']
            self.assertTrue(all(links), key)
            for count, link in zip(answer.series[0].data, links):
                # The list is the events the bar counted, and the page's own narrowing goes with it. A client's list
                # has its events LNL ran for itself too, which the chart of clients leaves out.
                self.assertIn('projection=hide', link)
                listed = len(self.client.get(link).context['report'].sections[0].rows)
                self.assertTrue(listed == count or key == 'clients' and listed > count, link)
        self.assertContains(self.get(), 'Click a service for its events.')
        # On a page narrowed to a service a bar counts the events that booked both, which no address can say.
        narrowed = {card['chart'].key: card for card in self.get(service=Category.objects.first().pk).context['cards']}
        self.assertFalse(any(narrowed['services']['links'] or ()))
        self.assertTrue(all(narrowed['clients']['links']))
        # This fiscal year by its number is no mistake, and a setting that isn't one is said.
        self.assertEqual(self.get(upto='2027').context['warnings'], self.get().context['warnings'])
        self.assertIn('fee', ' '.join(self.get(fee='bogus').context['warnings']).lower())
        # A building, a kind and a client type lead the same way, and a table of prices counts no events.
        # Two buildings of one name are one bar, which a link to either would list too few events for.
        clients = {card['chart'].key: card for card in self.client.get(reverse('analytics:clients')).context['cards']}
        self.assertFalse(any(clients['buildings']['links'] or ()))
        held = BaseEvent.objects.filter(location__isnull=False).first()
        Building.objects.filter(pk=held.location.building_id).update(name='Hall of Tests')
        clients = {card['chart'].key: card for card in self.client.get(reverse('analytics:clients')).context['cards']}
        self.assertIn('building=%d' % held.location.building_id, next(link for link in clients['buildings']['links'] if link))
        table = self.client.get(reverse('analytics:explore'), {'split': 'client', 'and': 'kind'}).context['cards'][1]
        self.assertIn('type=', next(link for link in table['links'] if link))
        prices = self.client.get(reverse('analytics:services')).context['cards'][-1]
        self.assertEqual((prices['chart'].key, prices['links']), ('prices', None))

    def test_a_tile_leads_to_what_it_counts_narrowed_as_the_page_is(self):
        fresh = new_client()
        show('First Show', when(2026, 9, 25), fresh)
        response = self.client.get(reverse('analytics:clients'), {'funding': 'other'})
        tiles = {stat.label.split(',')[0]: stat for stat in response.context['tiles']}
        self.assertEqual(tiles['New clients'].value, 1)
        self.assertContains(response, '<a href="%s" title="List them">' % tiles['New clients'].url.replace('&', '&amp;'))
        listed = self.client.get(tiles['New clients'].url).context['report'].sections[0].rows
        self.assertEqual([row.cells['line'] for row in listed], [fresh.name])
        self.assertIn('funding=other', tiles['Clients'].url)
        # The Clients tile counts this fiscal year's clients, so its list is those and not every client of the years
        # the report covers. An older client with nothing this year is left out, and the report's own tile agrees.
        show('Old Show', when(2025, 9, 25), new_client())
        for address in ('analytics:clients', 'analytics:charts'):
            clients = next(stat for stat in self.client.get(reverse(address)).context['tiles']
                           if stat.label.startswith('Clients'))
            report = self.client.get(clients.url).context['report']
            self.assertEqual(len([row for row in report.sections[0].rows if row.url]), clients.value, address)
            self.assertEqual(report.stats[0].value, clients.value)
            self.assertLess(clients.value, self.client.get(clients.url, {'which': 'all'}).context['report'].stats[0].value)
        # No report lists buildings, so that tile leads to the chart of them. Money leads to the events it adds up.
        self.assertEqual((tiles['Buildings'].url, tiles['Buildings'].url_title), ('#chart-buildings', 'See the chart'))
        self.assertContains(response, '<a href="#chart-buildings" title="See the chart">')
        # The list counts service value as the page does, with the rental fee or without, so it adds up to the tile.
        for choices in ({}, {'fee': 'without'}):
            events, worth = self.client.get(reverse('analytics:charts'), choices).context['tiles'][:2]
            self.assertEqual(worth.url, events.url)
            self.assertEqual('fee=without' in worth.url, bool(choices))
            self.assertEqual(self.client.get(worth.url).context['report'].stats[1].value, worth.value)
        self.assertEqual(self.client.get(worth.url).context['report'].stats[1].value, worth.value)
        # A report opens only for whoever may open it: the one that names people asks for more.
        self.assertEqual([bool(stat.url) for stat in self.client.get(reverse('analytics:crew')).context['tiles']],
                         [True, False, True])
        self.allow('view_people')
        people = self.client.get(reverse('analytics:crew')).context['tiles'][1]
        self.assertEqual((people.url, people.url_title),
                         (reverse('analytics:report', args=['people']) + '?since=2025', 'Open the report'))
        self.assertOk(self.client.get(people.url))
        events = self.client.get(reverse('analytics:charts')).context['tiles'][0]
        self.assertEqual(len(self.client.get(events.url).context['report'].sections[0].rows), events.value)

    def test_it_says_which_choice_in_the_address_is_not_one(self):
        response = self.client.get(reverse('analytics:charts'), {'building': '99999', 'funding': 'fundded',
                                                                 'projection': 'w'})
        self.assertContains(response, 'Building &quot;99999&quot; is not a choice here, so this shows Every building.')
        self.assertContains(response, 'Funding &quot;fundded&quot; is not a choice here, so this shows Any.')
        self.assertContains(response, 'Partition &quot;w&quot; is not a choice here')
        self.assertNotContains(self.client.get(reverse('analytics:charts'), {'funding': 'funded'}), 'is not a choice')

    def test_the_menus_at_the_top_follow_you_from_tab_to_tab(self):
        response = self.client.get(reverse('analytics:money'), {'funding': 'funded', 'years': '5', 'typical': 'kind'})
        page = response.content.decode()
        for name in ('charts', 'timing', 'clients', 'crew'):
            self.assertIn('href="%s?years=5&amp;funding=funded"' % reverse('analytics:' + name), page)

    def test_a_hidden_event_is_in_the_totals_and_not_in_the_chart_that_names_clients(self):
        response = self.get()
        clients = response.context['payload']['clients']
        self.assertEqual(dict(zip(clients['labels'], clients['series'][0]['data'])), {'Masque': 2})
        self.assertContains(response, 'can&#x27;t see is left out')
        self.assertEqual(response.context['tiles'][0].value, 4)
        self.assertNotContains(response, 'Quiet Dinner')

        self.allow('view_hidden_event')
        clients = self.drawn()['clients']
        self.assertEqual(dict(zip(clients['labels'], clients['series'][0]['data'])),
                         {'Masque': 2, 'Music Department': 1})

    def test_no_chart_names_an_event(self):
        response = self.get()
        for name in ('Fall Show', 'A Film', 'Club Picnic', 'Concert'):
            self.assertNotContains(response, name)

    def test_the_csv_is_the_chart_s_figures(self):
        response = self.client.get(reverse('analytics:charts'), {'csv': 'over-time', 'count': 'value'})
        self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('lnl-analytics-over-time.csv', response['Content-Disposition'])
        rows = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))
        drawn = self.drawn(count='value')['over-time']
        self.assertEqual(rows[0], ['Term'] + [series['label'] for series in drawn['series']])
        self.assertEqual([row[0] for row in rows[1:]], drawn['labels'])
        self.assertEqual([float(cell) for cell in rows[-1][1:]], [series['data'][-1] for series in drawn['series']])
        # A line that hasn't reached a week yet leaves the cell empty.
        rows = list(csv.reader(io.StringIO(self.client.get(reverse('analytics:charts'), {'csv': 'term'})
                                           .content.decode('utf-8-sig'))))
        self.assertEqual(rows[-1], ['After classes', '', '1'])
        self.assertEqual(self.client.get(reverse('analytics:charts'), {'csv': 'nope'}).status_code, 404)

    def test_a_client_s_name_cant_run_as_a_formula_in_the_csv(self):
        self.book(show('Thing', when(2026, 9, 3), OrgFactory.create(name='=HYPERLINK("x")', workday_fund=810)),
                  self.l2)
        rows = list(csv.reader(io.StringIO(self.client.get(reverse('analytics:charts'), {'csv': 'clients'})
                                           .content.decode('utf-8-sig'))))
        self.assertIn('\'=HYPERLINK("x")', [row[0] for row in rows])

    def test_the_first_chart_agrees_with_finances_event_activity_report(self):
        report = activity_trends(2027, 'term', 'events', TODAY)
        row = report.sections[0].total
        finance = {column.label.replace(' to date', ' so far'): row.cells[column.key]
                   for column in report.columns if column.key.startswith('p')}
        chart = self.drawn()['over-time']
        ours = {label: self.total(chart, index) for index, label in enumerate(chart['labels'])}
        self.assertEqual(ours, finance)

    def test_the_page_asks_no_more_as_events_are_added(self):
        def add(count):
            for number in range(count):
                self.book(show('More', when(2026, 9, 4), new_client(), sensitive=True), self.l2, self.s2)
        self.assertQueriesHold(reverse('analytics:charts'), add)

    def test_one_charts_csv_loads_the_older_years_only_for_the_chart_that_reads_them(self):
        self.book(show('Long Ago', when(2020, 9, 10), self.student), self.l2)
        loaded, real = [], overview.load

        def load(*args):
            work = real(*args)
            loaded.append([item.event.event_name for item in work])
            return work
        with mock.patch('analytics.overview.load', side_effect=load):
            for key in ('services', 'clients', 'term', 'over-time'):
                response = self.client.get(reverse('analytics:charts'), {'csv': key, 'years': '10'})
                self.assertEqual(response.status_code, 200)
        self.assertEqual(['Long Ago' in names for names in loaded], [False, False, False, True])
        # The file is the same with any number of years asked for.
        for key in ('services', 'clients', 'term'):
            self.assertEqual(self.client.get(reverse('analytics:charts'), {'csv': key, 'years': '10'}).content,
                             self.client.get(reverse('analytics:charts'), {'csv': key}).content)

    def test_the_payload_is_plain_json(self):
        json.dumps(self.drawn(count='value', split='service'))


class MoneyPageTests(PageShows, ViewTestCase):
    """The Money tab."""

    def setUp(self):
        super().setUp()
        self.allow('view_analytics')
        self.url = reverse('analytics:money')

    def test_it_draws_its_charts_under_the_menus_that_change_both(self):
        response = self.client.get(self.url)
        self.assertOk(response)
        self.assertEqual([card['title'] for card in response.context['cards']],
                         ['What the work was worth', 'The typical event', 'Sub-rentals', 'Buy or rent'])
        self.assertEqual([select.name for select in response.context['selects']], ['fee'])
        self.assertContains(response, 'SGA-funded, not charged, FY27 to date')
        self.assertContains(response, escape(SERVICE_VALUE_NOTE), count=1)
        # No group has enough events for a bar, so the page says so in place of an empty chart.
        self.assertContains(response, 'Too few events to say')
        self.assertEqual(list(response.context['payload']), ['worth'])
        for name in ('Fall Show', 'Masque', 'Quiet Dinner'):
            self.assertNotContains(response, name)

    def test_the_csv_has_money_in_cents_and_events_as_a_count(self):
        for day in range(1, 6):
            self.book(show('Show %d' % day, when(2026, 9, day), self.student), self.l2)
        response = self.client.get(self.url, {'csv': 'typical'})
        rows = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))
        self.assertEqual(rows[0], ['Client type', 'A quarter came to less than', 'Median', 'A quarter came to more than',
                                   'Events', 'Largest'])
        self.assertIn(['Student organizations', '400.00', '400.00', '400.00', '8', '595.00'], rows)
        self.assertIn(['Departments', '', '300.00', '', '2', '300.00'], rows)
        self.assertEqual(self.client.get(self.url, {'csv': 'clients'}).status_code, 404)
