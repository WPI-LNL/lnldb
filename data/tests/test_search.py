"""Search (``data/search.py``): how names are matched, what each person may find, and the results page and drop-down."""
import datetime
import json
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test import Client, SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from data import search as engine
from events.models import Category, CCReport, EventGroup, EventKind, Organization, ServiceInstance
from events.tests.generators import (Event2019Factory, EventFactory, LeadFactory, LocationFactory, OrgFactory, ServiceFactory,
                                     UserFactory)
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

    def test_a_whole_word_scores_over_a_half_typed_one_over_one_found_inside(self):
        tokens = engine.words_of('Alden Memorial')
        self.assertEqual([engine.word_score(word, tokens) for word in ('alden', 'ald', 'lde')], [100, 98, 90])
        self.assertEqual(engine.record_score(['ald', 'memorial'], tokens), 99)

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

    def test_excerpt_around_the_word_without_markup(self):
        text = 'Intro words. ' * 20 + 'Then **the hazer** broke [see](http://x.test) and ' + 'more. ' * 60
        pieces = engine.excerpt(text, ['hazer'])
        self.assertEqual(pieces[0], ('…', False))             # starts partway in
        self.assertRegex(pieces[1][0], r'^(Intro|words\.) ')   # at the start of a word
        self.assertEqual(pieces[-1], ('…', False))            # and stops before the end
        self.assertIn(('hazer', True), pieces)
        joined = ''.join(t for t, _ in pieces)
        self.assertNotIn('**', joined)
        self.assertIn('see and', joined)                      # a link keeps its words only
        self.assertEqual(engine.excerpt('Short note.', ['x']), [('Short note.', False)])

    def test_every_word_must_be_found(self):
        tokens = engine.words_of('Spring Fling', 'Quad')
        self.assertIsNotNone(engine.record_score(['sprng', 'quad'], tokens))
        self.assertIsNone(engine.record_score(['spring', 'alden'], tokens))

    def test_one_guessed_word_makes_it_a_close_match(self):
        tokens = engine.words_of('Alden John')
        self.assertGreaterEqual(engine.record_score(['alden', 'john'], tokens), engine.EXACT)
        self.assertEqual(engine.record_score(['alden', 'jhon'], tokens), engine.TYPO)

    def test_every_alphabet_is_kept_whole(self):
        self.assertEqual(engine.normalize('S\u00f8ren \u0141ukasz_\u738b\u5c0f\u660e'), 's\u00f8ren \u0142ukasz \u738b\u5c0f\u660e')
        self.assertTrue(self.found('\u738b\u5c0f\u660e', '\u738b\u5c0f\u660e'))
        self.assertTrue(self.found('soren', 'S\u00f8ren'))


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
        LeadFactory.create(event=self.event, crew_chief=self.chief)
        self.secret = Event2019Factory.create(event_name='Secret Fling', sensitive=True)
        self.test = Event2019Factory.create(event_name='Test Fling', test_event=True)
        perms(self.user, 'view_events', 'search')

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

    def test_events_filter_by_service_dates_and_place(self):
        params = {'service': 'Lighting'}
        self.assertEqual(self.keys('fling', 'events', params)['events'], [self.event.pk])
        self.assertEqual(self.keys('fling', 'events', {'service': 'Sound'}), {})
        self.assertEqual(self.keys('fling', 'events', {'when': 'past'}), {})
        self.assertIn('events', self.keys('fling', 'events', {'when': 'upcoming'}))
        tomorrow = (timezone.localdate() + datetime.timedelta(days=2)).isoformat()
        self.assertEqual(self.keys('fling', 'events', {'from': tomorrow}), {})
        self.assertEqual(self.keys('fling', 'events', {'location': 'alden'})['events'], [self.event.pk])  # 744
        self.assertEqual(self.keys('fling', 'events', {'location': 'harrington'}), {})

    def test_a_kind_names_every_filter_it_reads_so_the_results_page_keeps_them(self):
        asked = {'from': '2026-01-01', 'to': '2026-02-01', 'when': 'past', 'service': 'Lighting', 'location': 'alden',
                 'group': 'none', 'student': '1'}
        for kind in engine.KINDS:
            self.assertEqual(set(kind.filters_from(asked)), set(kind.filter_names), kind.key)
        response = self.client.get(reverse('search'), {'q': 'fling', 'in': 'events', 'location': 'alden'})
        self.assertEqual(response.context['filter_params'], {'location': 'alden'})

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
        self.chief.class_year = None  # nothing says they have left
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

    def meeting(self, **text):
        gbm = MeetingType.objects.get_or_create(name='GBM')[0]
        return Meeting.objects.create(meeting_type=gbm, datetime=timezone.now(), **text)

    def test_open_minutes_are_searched_and_say_where(self):
        perms(self.user, 'view_mtg_attendance')
        m = self.meeting(minutes='We agreed to buy a **hazer** for the spring show.')
        section = engine.run(self.user, 'hazer')[0]
        self.assertEqual([h.pk for h in section.hits], [m.pk])
        section.kind.load(section.hits, self.user)
        hit = section.hits[0]
        self.assertEqual((hit.where, hit.anchor), ('Minutes', '#minutes'))
        self.assertIn(('hazer', True), hit.excerpt)

    def test_a_word_in_the_name_and_another_in_the_text(self):
        perms(self.user, 'view_mtg_attendance')
        m = self.meeting(minutes='We talked about elections.', minutes_private='And the budget.')
        self.meeting(minutes='Nothing much.')
        self.assertEqual(self.keys('gbm elections')['meetings'], [m.pk])
        self.assertNotIn('meetings', self.keys('gbm budget'))  # closed minutes stay closed

    def test_a_whole_email_address(self):
        perms(self.user, 'view_member', 'view_user', 'view_org')
        person = UserFactory.create(password='x', username='jsmith7', email='jsmith7@wpi.edu')
        self.club.exec_email = 'chess@wpi.edu'
        self.club.save()
        self.assertEqual(self.keys('jsmith7@wpi.edu')['people'], [person.pk])
        self.assertEqual(self.keys('chess@wpi.edu')['clients'], [self.club.pk])

    def test_closed_minutes_need_permission(self):
        perms(self.user, 'view_mtg_attendance')
        m = self.meeting(minutes_private='Discussed the fog machine budget in private.')
        self.assertNotIn('meetings', self.keys('fog machine'))
        perms(self.user, 'view_mtg_closed')
        self.user = type(self.user).objects.get(pk=self.user.pk)
        section = engine.run(self.user, 'fog machine')[0]
        self.assertEqual([h.pk for h in section.hits], [m.pk])
        section.kind.load(section.hits, self.user)
        self.assertEqual((section.hits[0].where, section.hits[0].anchor), ('Closed minutes', '#closed'))

    def test_every_kind_of_record_has_its_icon_in_the_drop_down(self):
        self.assertEqual([kind.title for kind in engine.KINDS if kind.key != 'pages' and kind.icon == engine.Kind.icon], [])

    def test_meeting_attachments_by_name_and_closed_ones_need_permission(self):
        from meetings.models import MtgAttachment
        perms(self.user, 'view_mtg_attendance')
        m = self.meeting()
        MtgAttachment.objects.create(meeting=m, name='Stage plot', author=self.chief, file='x.pdf')
        MtgAttachment.objects.create(meeting=m, name='Hiring shortlist', author=self.chief, file='y.pdf', private=True)
        self.assertEqual(self.keys('stage plot')['meetings'], [m.pk])
        self.assertNotIn('meetings', self.keys('shortlist'))

    def test_cc_reports_need_permission_and_are_found_by_text_and_chief(self):
        report = CCReport.objects.create(event=self.event, crew_chief=self.chief,
                                         report='The left truss motor stalled during load-in.')
        self.assertNotIn('reports', self.keys('truss motor'))
        perms(self.user, 'view_event_reports')
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertEqual(self.keys('truss motor')['reports'], [report.pk])
        self.assertEqual(self.keys('raman')['reports'], [report.pk])
        section = next(s for s in engine.run(self.user, 'raman') if s.key == 'reports')
        section.kind.load(section.hits, self.user)
        self.assertEqual(section.hits[0].anchor, '#reports')     # an excerpt even when found by name
        self.assertTrue(section.hits[0].excerpt)
        # Not on events this person may not see.
        CCReport.objects.create(event=self.secret, crew_chief=self.chief, report='Secret truss motor trouble here.')
        self.assertEqual(self.keys('truss motor')['reports'], [report.pk])

    def test_event_notes_and_old_requests(self):
        self.event.internal_notes = 'Client still owes for the gobo order.'
        self.event.save()
        old = EventFactory.create(event_name='Old Show', lighting_reqs='Two followspots on the balcony.')
        self.assertEqual(self.keys('followspots')['events'], [old.pk])
        self.assertNotIn('events', self.keys('gobo order'))
        perms(self.user, 'event_view_sensitive')
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertEqual(self.keys('gobo order')['events'], [self.event.pk])

    def test_client_address_and_notes(self):
        perms(self.user, 'view_org')
        self.club.address = 'Box 42, Campus Center'
        self.club.notes = 'Always pays late.'
        self.club.save()
        self.assertEqual(self.keys('campus center')['clients'], [self.club.pk])
        self.assertNotIn('clients', self.keys('pays late'))
        perms(self.user, 'view_org_notes')
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertEqual(self.keys('pays late')['clients'], [self.club.pk])

    def test_pages_follow_the_menus(self):
        self.assertNotIn('pages', self.keys('bills'))        # no billing permission
        perms(self.user, 'bill_event')
        self.user = type(self.user).objects.get(pk=self.user.pk)
        pages = engine.run(self.user, 'bills')[0]
        self.assertEqual(pages.key, 'pages')
        pages.kind.load(pages.hits, self.user)
        self.assertEqual(pages.hits[0].obj.label, 'Billing')
        self.assertEqual(pages.hits[0].obj.url, reverse('finance:billing'))

    def test_two_searches_at_once_keep_their_own_pages(self):
        """
        The kinds are shared by every request. Another person's search between
        this one and its load (two requests at once on a threaded server) must
        not change which pages this one shows.
        """
        other = UserFactory.create(username='other', password='x', is_superuser=False)
        mine = engine.run(self.user, 'profile')[0]
        theirs = engine.run(other, 'profile')[0]
        mine.kind.load(mine.hits, self.user)
        theirs.kind.load(theirs.hits, other)
        self.assertEqual(mine.hits[0].obj.url, reverse('accounts:detail', args=[self.user.pk]))
        self.assertEqual(theirs.hits[0].obj.url, reverse('accounts:detail', args=[other.pk]))


class SearchPageTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        perms(self.user, 'view_events', 'view_org', 'search')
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

    def test_a_match_in_closed_minutes_shows_where_and_links_to_its_tab(self):
        perms(self.user, 'view_mtg_attendance', 'view_mtg_closed')
        m = Meeting.objects.create(meeting_type=MeetingType.objects.create(name='Officer'), datetime=timezone.now(),
                                   minutes_private='We talked about the <b>hazer</b> purchase.')
        response = self.client.get(reverse('search'), {'q': 'hazer'})
        self.assertContains(response, reverse('meetings:detail', args=[m.pk]) + '#closed')
        self.assertContains(response, '<span class="lnl-row-where">Closed minutes</span>')
        self.assertContains(response, '<mark>hazer</mark>')
        self.assertNotContains(response, '<b>hazer')                  # the record's own markup is not passed through

    def test_cc_reports_are_listed(self):
        perms(self.user, 'view_event_reports')
        chief = UserFactory.create(password='x', first_name='Priya', last_name='Raman')
        CCReport.objects.create(event=self.event, crew_chief=chief, report='Fling went fine, one dead cable.')
        response = self.client.get(reverse('search'), {'q': 'dead cable', 'in': 'reports'})
        self.assertContains(response, '1 found in CC reports.')
        self.assertContains(response, 'Report by Priya Raman')
        self.assertContains(response, reverse('events:detail', args=[self.event.pk]) + '#reports')

    def test_a_film_is_marked_but_not_its_client(self):
        film = Event2019Factory.create(event_name='Film Fling', kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        film.org.add(self.archived)
        response = self.client.get(reverse('search'), {'q': 'fling'})
        self.assertContains(response, 'Fling Society')
        self.assertContains(response, 'lnl-row-projection', 1)

    def test_more_clients_take_no_more_queries(self):
        def clients(n):
            for _ in range(n):
                OrgFactory.create(name='Zebra Club %d' % Organization.objects.count()).events.add(self.event)
        # Counted with nothing kept between searches, so each count reads every name.
        with mock.patch.object(engine, 'KEEP_SECONDS', -1):
            self.assertQueriesHold(reverse('search') + '?q=zebra', clients)
            self.assertQueriesHold(reverse('search') + '?q=zebra&in=clients', clients)
            self.assertQueriesHold(reverse('search') + '?q=fling&in=events&when=upcoming', clients)

    def test_names_are_read_once_for_a_burst_of_searches(self):
        def count(q):
            with CaptureQueriesContext(connection) as queries:
                self.assertContains(self.client.get(reverse('search-quick'), {'q': q}), 'Spring Fling')
            return len(queries)
        first = count('spr')
        self.assertLess(count('spring'), first)  # the next letters typed only score the names kept
        # A filtered search of one kind reads that kind's names once, for the counts on the chips and for the list.
        with CaptureQueriesContext(connection) as queries:
            self.assertOk(self.client.get(reverse('search'), {'q': 'fling', 'in': 'events', 'when': 'upcoming'}))
        reads = [q for q in queries if 'FROM "events_location"' in q['sql'] and 'WHERE' not in q['sql']]
        self.assertEqual(len(reads), 1)

    def test_kept_names_are_one_persons_and_go_when_a_record_is_saved(self):
        secret = Event2019Factory.create(event_name='Secret Fling', sensitive=True)
        officer = UserFactory.create(password='x')
        perms(officer, 'view_events', 'view_hidden_event')
        found = [h.pk for s in engine.run(officer, 'secret') for h in s.hits if s.key == 'events']
        self.assertEqual(found, [secret.pk])
        self.assertEqual(engine.run(self.user, 'secret'), [])  # not what the officer's search kept
        self.assertEqual(engine.run(self.user, 'gala'), [])
        Event2019Factory.create(event_name='Winter Gala')
        self.assertEqual([s.key for s in engine.run(self.user, 'gala')], ['events'])  # found at once, not in 30 seconds
        # What a save doesn't announce waits for the names to be read again.
        type(secret).objects.filter(event_name='Winter Gala').update(event_name='Winter Ball')
        self.assertEqual([s.key for s in engine.run(self.user, 'gala')], ['events'])
        with mock.patch.object(engine, 'KEEP_SECONDS', -1):
            self.assertEqual(engine.run(self.user, 'gala'), [])

    def test_search_listens_to_the_searched_tables_only(self):
        """ A listener for every model would stop Django deleting any table's rows in one statement. """
        from django.db.models.signals import m2m_changed, post_delete, post_save
        from django.dispatch.dispatcher import NONE_ID
        for signal in (post_save, post_delete, m2m_changed):
            senders = [key[1] for key, *_ in signal.receivers if key[0] == 'data.search.forget']
            self.assertTrue(senders)
            self.assertNotIn(NONE_ID, senders)

    def test_what_is_shown_is_what_the_person_may_see_now(self):
        """ The names kept between searches may be behind; the results shown are asked of the database each time. """
        perms(self.user, 'view_event_reports', 'view_member')
        officer = UserFactory.create(password='x', is_superuser=False)
        perms(officer, 'view_events', 'view_hidden_event', 'view_event_reports', 'search')
        person = UserFactory.create(password='x', first_name='Fling', last_name='Okafor')
        person.groups.add(Group.objects.get_or_create(name='Active')[0])
        CCReport.objects.create(event=self.event, crew_chief=officer, report='One dead cable.')

        guests = Group.objects.create(name='Guests')
        theirs = Client()
        theirs.force_login(officer)

        def labels(client):
            page = client.get(reverse('search'), {'q': 'fling'})
            quick = client.get(reverse('search-quick'), {'q': 'fling'}).json()['records']
            scoped = client.get(reverse('search'), {'q': 'fling', 'in': 'events'})
            return page, scoped, sorted((hit['kind'], hit['label']) for hit in quick)

        page, scoped, quick = labels(self.client)
        self.assertContains(page, 'Spring Fling')
        self.assertContains(scoped, 'Spring Fling')
        self.assertEqual(quick, [('CC report', 'Spring Fling'), ('client', 'Fling Society'), ('event', 'Spring Fling'),
                                 ('person', str(person))])
        labels(theirs)
        # Changes no save announces, as one made in another process is not.
        type(self.event).objects.filter(pk=self.event.pk).update(event_name='Autumn Fling', visibility='officers')
        person.groups.through.objects.filter(user=person).update(group=guests)
        page, scoped, quick = labels(self.client)
        self.assertNotContains(page, 'Fling</a>')
        self.assertNotContains(page, 'Okafor')
        self.assertNotContains(scoped, 'Fling</a>')
        self.assertEqual(quick, [('client', 'Fling Society')])
        page, scoped, quick = labels(theirs)
        self.assertContains(page, 'Autumn Fling')
        self.assertContains(scoped, 'Autumn Fling')
        self.assertEqual(quick, [('CC report', 'Autumn Fling'), ('event', 'Autumn Fling')])

    def test_large_counts_are_grouped(self):
        Organization.objects.bulk_create(
            Organization(name='Quokka Club %d' % n, user_in_charge=self.user) for n in range(1001))
        response = self.client.get(reverse('search'), {'q': 'quokka'})
        self.assertContains(response, '1,001 found')
        self.assertContains(response, '<span class="lnl-count">1,001</span>')
        self.assertContains(response, 'All 1,001 ')
        self.assertContains(response, '">1,001</span>', count=3)    # and on the Everything and Clients scopes
        self.assertNotContains(response, '1001')

    def test_a_search_that_finds_nothing_says_so(self):
        response = self.client.get(reverse('search'), {'q': 'qwzx'})
        self.assertContains(response, 'Nothing matches')


class QuickSearchTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        perms(self.user, 'search')

    def test_searching_takes_the_search_permission(self):
        for name in ('search', 'search-quick'):
            self.assertEqual(self.client.get(reverse(name), {'q': 'fling'}).status_code, 200)
        self.user.user_permissions.clear()
        for name in ('search', 'search-quick'):
            self.assertEqual(self.client.get(reverse(name), {'q': 'fling'}).status_code, 403)

    def test_only_the_first_ten_words_are_looked_for(self):
        perms(self.user, 'view_events', 'list_mtgs', 'view_mtg_attendance')
        Event2019Factory.create(event_name='Spring Fling')
        data = self.client.get(reverse('search-quick'), {'q': 'spring fling ' * 40}).json()
        self.assertEqual([hit['label'] for hit in data['records']], ['Spring Fling'])

    def test_brackets_in_an_excerpt(self):
        self.assertEqual(engine.plain_text('[note [the plan](https://a.example/)'), '[note the plan')

    def test_a_report_on_a_whole_group(self):
        self.user.is_superuser = True
        self.user.save()
        group = EventGroup.objects.create(name='Zebra Musical')
        Event2019Factory.create(event_name='Opening night', group=group)
        CCReport.objects.create(group=group, crew_chief=self.user, report='All went well', draft=False)
        found = self.client.get(reverse('search-quick'), {'q': 'zebra'}).json()['records']
        self.assertEqual([(hit['label'], hit['url']) for hit in found if hit['kind'] == 'CC report'],
                         [('Zebra Musical', group.get_absolute_url() + '#reports')])

    def test_pages_and_records_as_json(self):
        perms(self.user, 'view_events', 'list_mtgs')
        event = Event2019Factory.create(event_name='Spring Fling')
        data = json.loads(self.client.get(reverse('search-quick'), {'q': 'fling'}).content)
        self.assertEqual(data['records'][0]['label'], 'Spring Fling')
        self.assertEqual(data['records'][0]['url'], reverse('events:detail', args=[event.pk]))
        self.assertEqual(data['records'][0]['kind'], 'event')
        self.assertEqual(data['records'][0]['icon'], 'calendar-event')

        data = json.loads(self.client.get(reverse('search-quick'), {'q': 'meetngs'}).content)
        self.assertIn(reverse('meetings:list'), [p['url'] for p in data['pages']])

    def test_one_kind_does_not_crowd_out_the_rest(self):
        self.user.is_superuser = True
        self.user.save()
        Event2019Factory.create_batch(8, event_name='Spring Fling')
        OrgFactory.create(name='Fling Society')
        found = self.client.get(reverse('search-quick'), {'q': 'fling'}).json()['records']
        self.assertEqual([hit['kind'] for hit in found], ['event', 'event', 'client'] + ['event'] * 4)

    def test_says_where_a_text_match_was_found(self):
        perms(self.user, 'view_mtg_attendance')
        m = Meeting.objects.create(meeting_type=MeetingType.objects.create(name='GBM'), datetime=timezone.now(),
                                   agenda='Elect a new hazer steward')
        data = json.loads(self.client.get(reverse('search-quick'), {'q': 'steward'}).content)
        self.assertEqual(data['records'][0]['url'], reverse('meetings:detail', args=[m.pk]) + '#agenda')
        self.assertTrue(data['records'][0]['meta'].endswith('in agenda'))

    def test_quick_search_offers_no_event_without_view_events(self):
        Event2019Factory.create(event_name='Spring Fling')
        data = json.loads(self.client.get(reverse('search-quick'), {'q': 'fling'}).content)
        self.assertEqual(data['records'], [])

    def test_needs_sign_in(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('search-quick'), {'q': 'fling'}).status_code, 302)
