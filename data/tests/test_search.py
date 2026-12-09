import datetime
import json

from django.contrib.auth.models import Group, Permission
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone

from data import search as engine
from events.models import Category, EventCCInstance, ServiceInstance
from events.tests.generators import (Event2019Factory, LocationFactory, OrgFactory, ServiceFactory, UserFactory)
from meetings.models import Meeting, MeetingType

from .util import ViewTestCase


def perms(user, *codenames):
    for codename in codenames:
        user.user_permissions.add(Permission.objects.get(codename=codename))


class MatchingTests(SimpleTestCase):
    """ What counts as finding a word (data.search). """

    def found(self, word, *record_words):
        return engine.word_score(word, engine.words_of(*record_words)) > 0

    def test_exact_prefix_and_inside(self):
        self.assertTrue(self.found('alden', 'Alden Memorial'))
        self.assertTrue(self.found('ald', 'Alden Memorial'))      # half typed
        self.assertTrue(self.found('ights', 'Lens and Lights'))   # inside a word

    def test_one_typo_from_four_letters(self):
        self.assertTrue(self.found('jhon', 'John'))               # swapped letters are one typo
        self.assertTrue(self.found('aldne', 'Alden'))
        self.assertTrue(self.found('smyth', 'Smith'))
        self.assertFalse(self.found('smoth', 'Smart'))

    def test_two_typos_from_seven_letters(self):
        self.assertTrue(self.found('haringtn', 'Harrington'))
        self.assertFalse(self.found('hxrxngtxn', 'Harrington'))
        self.assertFalse(self.found('smxyth', 'Smith'))           # six letters: one typo only

    def test_short_words_must_be_exact(self):
        self.assertFalse(self.found('jon', 'John'))
        self.assertTrue(self.found('jon', 'Jonathan'))

    def test_half_typed_with_a_typo(self):
        self.assertTrue(self.found('gompie', 'Gompei Con'))
        self.assertTrue(self.found('harr', 'Harrington'))

    def test_accents_and_case_do_not_matter(self):
        self.assertTrue(self.found('jose', 'José'))
        self.assertTrue(self.found('O’BRIEN'.lower(), "O'Brien"))

    def test_every_word_must_be_found(self):
        tokens = engine.words_of('Spring Fling', 'Quad')
        self.assertIsNotNone(engine.record_score(['sprng', 'quad'], tokens))
        self.assertIsNone(engine.record_score(['spring', 'alden'], tokens))


class SearchEngineTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.alden = LocationFactory.create(name='Alden Memorial')
        self.club = OrgFactory.create(name='Juggling Club', shortname='JUGG')
        self.chief = UserFactory.create(password='x', first_name='Priya', last_name='Raman')
        self.event = Event2019Factory.create(event_name='Spring Fling', location=self.alden, approved=True)
        self.event.org.add(self.club)
        lighting = ServiceFactory.create(category=Category.objects.create(name='Lighting'))
        ServiceInstance.objects.create(service=lighting, event=self.event)
        EventCCInstance.objects.create(event=self.event, crew_chief=self.chief, service=lighting, category=lighting.category,
                                       setup_location=self.alden, setup_start=timezone.now())
        self.secret = Event2019Factory.create(event_name='Secret Fling', sensitive=True)
        self.test = Event2019Factory.create(event_name='Test Fling', test_event=True)
        perms(self.user, 'view_events')

    def keys(self, q, scope='all', params=None, user=None):
        return {s.key: [h.pk for h in s.hits] for s in engine.run(user or self.user, q, scope, params)}

    def test_finds_events_by_name_place_client_and_chief(self):
        for q in ('sprng flng', 'alden', 'juggling', 'jugg', 'priya raman', 'raman alden'):
            self.assertIn(self.event.pk, self.keys(q).get('events', []), q)

    def test_sensitive_and_test_events_need_permission(self):
        self.assertEqual(self.keys('fling')['events'], [self.event.pk])
        perms(self.user, 'view_hidden_event', 'view_test_event')
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertEqual(set(self.keys('fling')['events']), {self.event.pk, self.secret.pk, self.test.pk})

    def test_close_matches_only_when_nothing_is_exact(self):
        other = Event2019Factory.create(event_name='Swing Night')
        found = self.keys('sling')['events']          # one typo from Fling and Swing... and nothing exact
        self.assertIn(self.event.pk, found)
        found = self.keys('swing')['events']          # Swing is exact: Fling is not offered
        self.assertEqual(found, [other.pk])

    def test_event_filters(self):
        params = {'service': 'Lighting'}
        self.assertEqual(self.keys('fling', 'events', params)['events'], [self.event.pk])
        self.assertEqual(self.keys('fling', 'events', {'service': 'Sound'}), {})
        self.assertEqual(self.keys('fling', 'events', {'when': 'past'}), {})
        self.assertIn('events', self.keys('fling', 'events', {'when': 'upcoming'}))
        tomorrow = (timezone.localdate() + datetime.timedelta(days=2)).isoformat()
        self.assertEqual(self.keys('fling', 'events', {'from': tomorrow}), {})

    def test_people_need_permission_and_filter_by_group_and_class(self):
        self.assertNotIn('people', self.keys('priya'))
        perms(self.user, 'view_member', 'view_user')
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertEqual(self.keys('priya')['people'], [self.chief.pk])
        self.assertEqual(self.keys('pirya')['people'], [self.chief.pk])
        self.chief.groups.add(Group.objects.get_or_create(name='Associate')[0])
        self.assertIn('people', self.keys('priya', 'people', {'group': 'Associate'}))
        self.assertEqual(self.keys('priya', 'people', {'group': 'Active'}), {})
        self.chief.class_year = timezone.localdate().year - 2
        self.chief.save()
        self.assertEqual(self.keys('priya', 'people', {'student': '1'}), {})
        self.chief.class_year = timezone.localdate().year + 2
        self.chief.save()
        self.assertIn('people', self.keys('priya', 'people', {'student': '1'}))

    def test_meetings_by_type_date_and_agenda(self):
        perms(self.user, 'view_mtg_attendance')
        gbm = MeetingType.objects.create(name='GBM')
        m = Meeting.objects.create(meeting_type=gbm, datetime=timezone.make_aware(datetime.datetime(2024, 3, 6, 19)),
                                   agenda='Vote on the new console')
        self.assertEqual(self.keys('gbm 2024')['meetings'], [m.pk])
        self.assertEqual(self.keys('gbm march')['meetings'], [m.pk])
        self.assertEqual(self.keys('console')['meetings'], [m.pk])
        self.assertNotIn('meetings', self.keys('gbm 2023'))

    def test_pages_follow_the_menus(self):
        self.assertNotIn('pages', self.keys('bills'))        # no billing permission
        perms(self.user, 'bill_event')
        self.user = type(self.user).objects.get(pk=self.user.pk)
        pages = engine.run(self.user, 'bills')[0]
        self.assertEqual(pages.key, 'pages')
        pages.kind.load(pages.hits)
        self.assertEqual(pages.hits[0].obj.label, 'Billing')
        self.assertEqual(pages.hits[0].obj.url, reverse('finance:billing'))


class SearchPageTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        perms(self.user, 'view_events', 'view_org')
        self.event = Event2019Factory.create(event_name='Spring Fling')
        self.archived = OrgFactory.create(name='Fling Society', archived=True)

    def test_everything_then_one_kind(self):
        response = self.client.get(reverse('search'), {'q': 'fling'})
        self.assertOk(response)
        self.assertContains(response, 'Spring Fling')
        self.assertContains(response, 'Fling Society')
        self.assertContains(response, 'Archived')
        self.assertContains(response, '?q=fling&amp;in=events')      # the Events scope

        response = self.client.get(reverse('search'), {'q': 'fling', 'in': 'events'})
        self.assertOk(response)
        self.assertContains(response, 'Spring Fling')
        self.assertNotContains(response, 'Fling Society')
        self.assertContains(response, 'name="service"')               # the event filters

    def test_close_matches_are_marked(self):
        response = self.client.get(reverse('search'), {'q': 'flimg'})
        self.assertContains(response, 'Spring Fling')
        self.assertContains(response, 'close match')
        self.assertContains(response, 'Nothing matched exactly')

    def test_long_results_page_with_the_shared_pager(self):
        for n in range(30):
            Event2019Factory.create(event_name='Fling %d' % n)
        response = self.client.get(reverse('search'), {'q': 'fling', 'in': 'events'})
        self.assertContains(response, 'Go to page')
        response = self.client.get(reverse('search'), {'q': 'fling', 'in': 'events', 'page': 2})
        self.assertOk(response)

    def test_a_scope_you_cannot_search_falls_back_to_everything(self):
        response = self.client.get(reverse('search'), {'q': 'fling', 'in': 'meetings'})
        self.assertOk(response)
        self.assertEqual(response.context['scope'], 'all')

    def test_nothing_found(self):
        response = self.client.get(reverse('search'), {'q': 'qwzx'})
        self.assertContains(response, 'Nothing matches')


class QuickSearchTests(ViewTestCase):
    def test_pages_and_records_as_json(self):
        perms(self.user, 'view_events', 'list_mtgs')
        event = Event2019Factory.create(event_name='Spring Fling')
        data = json.loads(self.client.get(reverse('search-quick'), {'q': 'fling'}).content)
        self.assertEqual(data['records'][0]['label'], 'Spring Fling')
        self.assertEqual(data['records'][0]['url'], reverse('events:detail', args=[event.pk]))
        self.assertEqual(data['records'][0]['kind'], 'event')

        data = json.loads(self.client.get(reverse('search-quick'), {'q': 'meetngs'}).content)
        self.assertIn(reverse('meetings:list'), [p['url'] for p in data['pages']])

    def test_respects_permissions(self):
        Event2019Factory.create(event_name='Spring Fling')
        data = json.loads(self.client.get(reverse('search-quick'), {'q': 'fling'}).content)
        self.assertEqual(data['records'], [])

    def test_needs_sign_in(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('search-quick'), {'q': 'fling'}).status_code, 302)
