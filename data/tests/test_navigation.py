"""
The app shell (data/navigation.py): every page the old menus reached is still reached
from the shell, by its tabs, views and actions, and permissions still decide who sees what.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test import Client, RequestFactory, SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import URLPattern, get_resolver, resolve, reverse
from django.utils.http import urlencode
import re
from unittest import mock
from urllib.parse import parse_qsl

from data import search
from data.navigation import AREAS, build_shell, destinations, find_area, find_tab

#: Every link the drop-down menus offered before the shell replaced them
#: (site_tmpl/admin.nav.html at fedbfff), as URL names, less the equipment, MDM, Messages, Slack reports and Workshops
#: pages, which were removed.
OLD_MENU = [
    'my:events', 'events:new', 'events:prerequest', 'events:prospective', 'events:findchief',
    'events:incoming', 'events:confirmed', 'events:open', 'events:closed', 'events:all', 'events:allfuture',
    'events:prerequest-cal', 'events:prospective-cal', 'events:findchief-cal', 'events:incoming-cal',
    'events:confirmed-cal', 'events:open-cal', 'events:closed-cal', 'events:all-cal', 'events:allfuture-cal',
    'events:unreviewed', 'my:orgs', 'orgs:list', 'orgs:add', 'survey-dashboard',
    'accounts:officers', 'accounts:active', 'accounts:away', 'accounts:inactive', 'accounts:associate',
    'accounts:alumni', 'accounts:allmembers', 'accounts:limbo', 'accounts:mdc',
    'members:training:list', 'accounts:secretary_dashboard', 'accounts:add',
    'meetings:list', 'meetings:new', 'laptops:list', 'projection:grid', 'projection:pit-request',
    'projection:pit-schedule', 'projection:bulk-edit', 'projection:add-films', 'finance:dashboard',
    'finance:ledger', 'finance:queue', 'finance:events', 'finance:billing', 'finance:balances',
    'finance:projects', 'finance:fr-list', 'finance:reports',
]


def _shell_for(user, url):
    path, _, query = url.partition('?')
    request = RequestFactory().get(url)
    request.user = user
    request.resolver_match = resolve(path)
    return build_shell(request)


def _norm(url):
    """ A URL with its query in a fixed order, so equal addresses compare equal. """
    path, _, query = url.partition('?')
    return path + ('?' + urlencode(sorted(parse_qsl(query))) if query else '')


def _every_url(user):
    """ Every address the shell offers this user, found by visiting every page it links to. """
    seen, todo = set(), [t.url_for(user) for a in AREAS for t in a.tabs if t.allowed(user)]
    while todo:
        url = todo.pop()
        if not url or not url.startswith('/') or _norm(url) in seen:
            continue
        seen.add(_norm(url))
        shell = _shell_for(user, url)
        todo.extend(i.url for i in shell['tabs'] + shell['views'] + shell['actions'] + shell['page_actions'] + shell['areas'])
    return seen


class ShellTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('boss', 'boss@example.com', 'x')
        self.crew = get_user_model().objects.create_user('crew', 'crew@example.com', 'x')

    def test_nothing_the_old_menus_reached_is_lost(self):
        reachable = _every_url(self.admin)
        self.client.force_login(self.admin)
        missing = []
        for name in OLD_MENU:
            # An old list's address redirects to its view of the one event list.
            response = self.client.get(reverse(name))
            url = response['Location'] if response.status_code == 302 and name.startswith('events:') else reverse(name)
            # An old list's calendar is the Calendar tab's, with the list chosen in its menu, in one step or two.
            if 'view=calendar' in url or url.split('?')[0] == reverse('events:calendar'):
                url = reverse('events:calendar')
            if _norm(url) not in reachable:
                missing.append(name)
        self.assertEqual(missing, [], 'Pages the old menus linked to that the shell no longer reaches')

    def test_a_tabs_first_view_is_found_by_its_own_name(self):
        """ The tab and its first view are one page, which search's Go to offers under the tab's name only. """
        boss = get_user_model().objects.create_superuser('boss-goto', 'boss@example.com', 'x')
        self.client.force_login(boss)
        for typed, name in (('radio ids', 'accounts:mdc'), ('mdc', 'accounts:mdc'), ('card access', 'access:list'),
                            ('who is trained', 'members:training:list')):
            with self.subTest(typed=typed):
                pages = self.client.get(reverse('search-quick'), {'q': typed}).json()['pages']
                self.assertIn(reverse(name), [page['url'] for page in pages])
        pages = self.client.get(reverse('search-quick'), {'q': 'upcoming'}).json()['pages']
        self.assertIn(reverse('events:list') + '?status=upcoming', [page['url'] for page in pages])
        offered = destinations(boss)
        urls = [page.url for page in offered]
        self.assertEqual(len(urls), len(set(urls)))
        # A view whose name says nothing alone is offered with its tab's
        self.assertIn('Members: All', [page.label for page in offered])
        self.assertFalse({'All', 'Active'} & {page.label for page in offered})

    def test_the_account_menu_and_search_offer_the_same_pages(self):
        """ The menu under the person's name is drawn from the same list search's Go to reads. Preferences are about
        crewing and meetings, so a client isn't offered them. """
        self.assertEqual([a.label for a in _shell_for(self.crew, reverse('home'))['account']], ['Profile'])
        for user, group in ((self.crew, 'Active'), (self.admin, 'Officer')):
            user.groups.add(Group.objects.get_or_create(name=group)[0])
        for user, labels in ((self.crew, ['Profile', 'Preferences']),
                             (self.admin, ['Profile', 'Preferences', 'Office hours', 'Admin site'])):
            menu = _shell_for(user, reverse('home'))['account']
            self.assertEqual([a.label for a in menu], labels)
            self.assertEqual([(d.label, d.url) for d in destinations(user) if d.area == 'Account'],
                             [(a.label, a.url) for a in menu])
            self.client.force_login(user)
            page = self.client.get(reverse('accounts:preferences')).content.decode()
            for a in menu:
                self.assertIn('<a class="dropdown-item" href="%s">%s</a>' % (a.url, a.label), page)
            if 'Admin site' not in labels:
                self.assertNotIn('>Admin site<', page)

    def test_go_to_finds_the_analytics_pages_by_what_people_call_them(self):
        """ Its first tab was called Charts, so that word still opens it, for whoever may see it. """
        pages = search.KINDS_BY_KEY['pages']
        self.assertEqual([h.obj.url for h in pages.search(self.admin, ['charts'], {})], [reverse('analytics:charts')])
        self.assertEqual(pages.search(self.crew, ['charts'], {}), [])

    def test_member_without_permissions_sees_only_home(self):
        shell = _shell_for(self.crew, reverse('home'))
        self.assertEqual([a.label for a in shell['areas']], ['Home'])
        self.assertEqual(shell['area'].key, 'home')

    def test_a_permission_opens_its_area(self):
        self.crew.user_permissions.add(Permission.objects.get(codename='list_mtgs'))
        self.crew = get_user_model().objects.get(pk=self.crew.pk)  # drop the cached permissions
        shell = _shell_for(self.crew, reverse('home'))
        self.assertIn('Meetings', [a.label for a in shell['areas']])
        self.assertNotIn('Finance', [a.label for a in shell['areas']])

    def test_the_menus_ask_for_a_persons_groups_once(self):
        # My radios, Temp IDs and Emails each depend on them, on every page.
        self.crew.groups.add(Group.objects.create(name='Officer'))
        self.crew = get_user_model().objects.get(pk=self.crew.pk)
        with CaptureQueriesContext(connection) as queries:
            shell = _shell_for(self.crew, reverse('home'))
        self.assertIn('People', [a.label for a in shell['areas']])
        self.assertEqual(sum('"accounts_user_groups"."user_id"' in q['sql'].replace('`', '"') and
                             'auth_permission' not in q['sql'] for q in queries), 1)

    def test_the_menus_never_ask_for_a_persons_officer_position(self):
        # Nothing in the shell depends on it, and it was one more question on every members' page.
        with CaptureQueriesContext(connection) as queries:
            _shell_for(self.crew, reverse('home'))
        self.assertEqual([q['sql'] for q in queries if 'accounts_officer' in q['sql']], [])

    def test_the_menus_ask_for_each_permission_once(self):
        # A page's menus ask about the same thirty permissions about 140 times, and each ask goes through every backend.
        asked, real = [], get_user_model().has_perm

        def has_perm(user, perm, obj=None):
            asked.append(perm)
            return real(user, perm, obj)
        for user in (self.admin, self.crew):
            del asked[:]
            with mock.patch.object(get_user_model(), 'has_perm', has_perm):
                _shell_for(user, reverse('events:list'))
            self.assertTrue(asked)
            self.assertEqual(len(asked), len(set(asked)))

    def test_area_without_access_draws_no_tab_row(self):
        shell = _shell_for(self.crew, reverse('finance:dashboard'))
        self.assertIsNone(shell['area'])
        self.assertEqual(shell['tabs'], [])

    def test_events_opens_on_upcoming(self):
        events = [a for a in _shell_for(self.admin, reverse('home'))['areas'] if a.label == 'Events'][0]
        self.assertEqual(events.url, reverse('events:list') + '?status=upcoming')

    def test_list_page_marks_its_tab_and_view(self):
        shell = _shell_for(self.admin, reverse('events:list') + '?status=confirmed')
        self.assertEqual([t.label for t in shell['tabs'] if t.active], ['Events'])
        self.assertEqual([v.label for v in shell['views'] if v.active], ['Confirmed'])

    def test_one_view_alone_draws_no_row(self):
        """ Someone who may only ask for a PIT has nothing to choose between. """
        address = reverse('projection:pit-request')
        self.assertEqual([v.label for v in _shell_for(self.admin, address)['views']], ['Schedule PITs', 'Request PIT'])
        self.crew.user_permissions.add(Permission.objects.get(codename='view_pits'))
        crew = get_user_model().objects.get(pk=self.crew.pk)
        shell = _shell_for(crew, address)
        self.assertEqual(shell['views'], [])
        self.assertEqual([t.label for t in shell['tabs'] if t.active], ['PIT training'])

    def test_no_status_marks_the_first_view(self):
        shell = _shell_for(self.admin, reverse('events:list'))
        self.assertEqual([v.label for v in shell['views'] if v.active], ['Upcoming'])

    def test_switching_view_keeps_dates_and_drops_sort(self):
        shell = _shell_for(self.admin, reverse('events:list') + '?status=closed&from=2026-01-01&sort=org&page=2')
        closed_to_open = [v for v in shell['views'] if v.label == 'Open'][0]
        self.assertEqual(_norm(closed_to_open.url), _norm(reverse('events:list') + '?status=open&from=2026-01-01'))

    def test_the_event_list_has_no_calendar_of_its_own(self):
        """ The calendar is the Calendar tab's alone: no List/Calendar switch, and a view doesn't carry one. """
        shell = _shell_for(self.admin, reverse('events:list') + '?status=confirmed&view=calendar')
        self.assertNotIn('calendar', shell)
        upcoming = [v for v in shell['views'] if v.label == 'Upcoming'][0]
        self.assertEqual(_norm(upcoming.url), _norm(reverse('events:list') + '?status=upcoming'))

    def test_an_areas_actions_are_the_same_on_every_tab(self):
        """ Nothing in the tab row changes as you go from tab to tab. """
        for area in AREAS:
            for tab in area.tabs:
                with self.subTest(area=area.label, tab=tab.label):
                    shell = _shell_for(self.admin, tab.url_for(self.admin))
                    self.assertEqual([a.label for a in shell['actions']], [a.label for a in area.actions])

    def test_a_tabs_own_actions_are_in_its_page_header(self):
        """ On its lists, and not on a record or a form under it. """
        def labels(address):
            return [a.label for a in _shell_for(self.admin, address)['page_actions']]
        self.assertEqual(labels(reverse('orgs:list')), ['Add client'])
        self.assertEqual(labels(reverse('orgs:add')), [])
        self.assertEqual(labels(reverse('events:programs')), ['Add program', 'Add group'])
        self.assertEqual(labels(reverse('events:list')), [])
        self.assertEqual(labels(reverse('accounts:officers')), ['Add user'])
        # A view's own is on that view alone.
        self.assertEqual(labels(reverse('access:list')), ['Add access'])
        self.assertEqual(labels(reverse('access:temp-ids')), ['Ask for a temp ID'])
        self.assertEqual(labels(reverse('access:keys')), [])
        self.client.force_login(self.admin)
        page = self.client.get(reverse('orgs:list')).content.decode()
        self.assertIn('Add client', page.split('class="lnl-tab-actions')[1].split('</div>')[0])
        self.assertEqual(page.count('Add client</a>'), 1)
        # Before the area's, so the line between the two (lnl-theme.css) shows.
        self.assertLess(page.index('Add client</a>'), page.index('class="lnl-area-action-label">'))

    def test_a_list_starts_with_one_blue_button(self):
        """ The area's when it has one, and the page's own is gray beside it; else the page's own. """
        self.client.force_login(self.admin)
        for name in ('orgs:list', 'events:programs', 'events:calendar', 'accounts:officers', 'access:list', 'my:calls',
                     'finance:projects', 'finance:balances', 'finance:queue', 'finance:fr-list', 'finance:multibill-list'):
            with self.subTest(page=name):
                page = self.client.get(reverse(name) + '?import=1').content.decode()
                bar = page.split('class="lnl-area-actions')[1].split('</header>')[0] if 'class="lnl-area-actions' in page else ''
                header = page.split('class="lnl-page-actions')[1].split('</div>')[0] if 'class="lnl-page-actions' in page else ''
                self.assertEqual((bar + header).count('btn-primary'), 1)

    def test_a_page_a_tab_opens_does_not_draw_its_title_again(self):
        """ The lit tab says it. The title is still there to be read aloud, and a page under a tab draws its own. """
        self.client.force_login(self.admin)
        for name, title in (('orgs:list', 'Clients'), ('analytics:charts', 'Overview'), ('accounts:officers', 'Officers')):
            with self.subTest(page=name):
                page = self.client.get(reverse(name)).content.decode()
                self.assertIn('class="lnl-page-head is-tab', page)
                self.assertIn('<h1 class="lnl-page-title">%s' % title, page)
        for name in ('orgs:add', 'finance:multibill-list', 'analytics:charges'):
            with self.subTest(page=name):
                self.assertNotIn('is-tab', self.client.get(reverse(name)).content.decode())

    def test_a_page_a_tab_opens_starts_right_under_the_tabs(self):
        """ Its header holds the title and what paper needs, and nothing that shows on screen: no way back, no line of
        facts, no button. So its first content is at the same place on every tab and view. Home has its greeting. """
        self.client.force_login(self.admin)
        seen, todo = set(), [area.tabs[0].url_for(self.admin) for area in AREAS]
        while todo:
            address = todo.pop()
            if address in seen:
                continue
            seen.add(address)
            shell = _shell_for(self.admin, address)
            todo += [link.url for link in shell['tabs'] + shell['views'] if not getattr(link, 'external', False)]
            if address == reverse('home'):
                continue
            with self.subTest(page=address):
                page = self.client.get(address, follow=True).content.decode()
                head = re.search(r'<div class="lnl-page-head is-tab [^"]*">(.*?)</div>\s*</div>', page, re.S).group(1)
                shown = re.sub(r'<h1.*?</h1>|<span class="d-none d-print-inline">.*?</span>\s*(?=</div>|$)', '', head, flags=re.S)
                self.assertEqual(re.sub(r'<[^>]*>', '', shown).strip(), '')
                self.assertNotIn('lnl-page-actions', page)
        self.assertGreater(len(seen), 40)

    def test_a_pages_buttons_are_drawn_once(self):
        """ In the tab row on a tab's page, in the header on any other and on the board, which has no bars. """
        self.client.force_login(self.admin)
        page = self.client.get(reverse('my:calls')).content.decode()
        self.assertIn('Check in', page.split('class="lnl-tab-actions')[1].split('</header>')[0])
        page = self.client.get(reverse('finance:multibill-list')).content.decode()
        self.assertNotIn('class="lnl-tab-actions', page)
        self.assertIn('class="btn', page.split('class="lnl-page-actions')[1].split('</div>')[0])
        page = self.client.get(reverse('events:open-positions-board')).content.decode()
        self.assertNotIn('lnl-areabar', page)
        self.assertEqual(page.count('id="board-full"'), 1)

    def test_finances_year_and_side_sit_over_the_title(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse('finance:dashboard')).content.decode()
        self.assertLess(page.index('</header>'), page.index('fin-topbar'))
        self.assertLess(page.index('fin-topbar'), page.index('lnl-page-head'))

    def test_record_page_has_no_list_row(self):
        self.assertEqual(find_tab(find_area('/db/events/view/12/'), '/db/events/view/12/', 'events:detail').label,
                         'Events')
        shell = _shell_for(self.admin, '/db/clients/1/')
        self.assertEqual([t.label for t in shell['tabs'] if t.active], ['Clients'])
        self.assertEqual(shell['views'], [])

    def test_finance_record_lights_its_tab(self):
        shell = _shell_for(self.admin, reverse('finance:multibill-list'))
        self.assertEqual([t.label for t in shell['tabs'] if t.active], ['Billing'])

    def test_an_encumbrance_lights_the_ledger(self):
        """ Its page leads back to the Ledger, where encumbrances are listed. """
        shell = _shell_for(self.admin, reverse('finance:encumbrance-new'))
        self.assertEqual([t.label for t in shell['tabs'] if t.active], ['Ledger'])

    def test_home_has_only_a_persons_own_check_in_pages(self):
        """ A 2012 event's crew page is under the same address, and was drawn under the My tabs. """
        for name, args, area, tab in (('events:add-crew', [12], 'events', 'Events'),
                                      ('events:crew-tracker', [], 'home', 'My calls'),
                                      ('events:crew-checkin', [], 'home', 'My calls'),
                                      ('events:crew-checkout', [], 'home', 'My calls'),
                                      ('events:crew-bulk', [], 'home', 'My calls')):
            path = reverse(name, args=args)
            found = find_area(path, name)
            self.assertEqual(found.key, area, name)
            self.assertEqual(find_tab(found, path, name).label, tab, name)

    def test_adding_or_changing_access_keeps_the_row_of_views(self):
        """ As the Temp IDs, Keys and Requests pages keep theirs. """
        shell = _shell_for(self.admin, reverse('access:new'))
        self.assertEqual([v.label for v in shell['views'] if v.active], ['Card access'])
        for name in ('access:edit', 'access:remove'):
            shell = _shell_for(self.admin, reverse(name, args=[1]))
            self.assertEqual([v.label for v in shell['views'] if v.active], ['Card access'], name)

    def test_the_pit_request_view_is_called_what_its_page_is(self):
        self.client.force_login(self.admin)
        address = reverse('projection:pit-request')
        title = self.client.get(address).context['title']
        self.assertEqual([v.label for v in _shell_for(self.admin, address)['views'] if v.active], [title])

    def test_projection_has_its_own_area(self):
        for name, tab in (('films', 'Films'), ('add-films', 'Films'), ('film-showings', 'Films'),
                          ('film-showing-new', 'Films'), ('grid', 'Projectionists'),
                          ('new', 'Projectionists'), ('bulk-edit', 'Projectionists'),
                          ('pit-schedule', 'PIT training'), ('pit-request', 'PIT training')):
            shell = _shell_for(self.admin, reverse('projection:' + name))
            self.assertEqual(shell['area'].key, 'projection', name)
            self.assertEqual([t.label for t in shell['tabs'] if t.active], [tab], name)
        self.assertEqual([a.label for a in shell['areas']][-3:], ['Projection', 'Finance', 'Analytics'])

    def test_film_showings_are_a_view_of_the_films_tab(self):
        shell = _shell_for(self.admin, reverse('projection:film-showings'))
        self.assertEqual([v.label for v in shell['views']], ['Upcoming', 'Past', 'Showings'])
        self.assertEqual([v.label for v in shell['views'] if v.active], ['Showings'])
        # A film showing's own page lights the tab but shows no row of lists.
        shell = _shell_for(self.admin, reverse('projection:film-showing-new'))
        self.assertEqual([t.label for t in shell['tabs'] if t.active], ['Films'])
        self.assertEqual(shell['views'], [])

    def test_projection_opens_on_the_first_page_a_member_may_see(self):
        # Inactive members may see PITs but not events: Projection still opens, on the projectionists.
        self.crew.user_permissions.add(Permission.objects.get(codename='view_pits'))
        self.crew = get_user_model().objects.get(pk=self.crew.pk)  # drop the cached permissions
        shell = _shell_for(self.crew, reverse('projection:pit-request'))
        self.assertEqual([a.url for a in shell['areas'] if a.label == 'Projection'], [reverse('projection:grid')])
        self.assertEqual([t.url for t in shell['tabs']], [reverse('projection:grid'), reverse('projection:pit-request')])


def _perm_sets(perm):
    """ The permission sets that would show a link with this ``perm``: one per way of qualifying. None: anyone. """
    if perm is None:
        return [()]
    if isinstance(perm, str):
        return [(perm,)]
    if isinstance(perm, (tuple, list)):
        return [(p,) for p in perm]
    if hasattr(perm, 'perms'):          # all_of
        return [tuple(perm.perms)]
    return []                           # some other rule (a lambda): not something a grant can test


class LinkPermissionTests(TestCase):
    """
    A menu entry asks for the same permission its page checks (root CLAUDE.md), so
    nobody is shown a link that then refuses them. Each link is opened by a user
    holding only what that link (and its tab) asks for.
    """

    def _user_with(self, n, codenames):
        user = get_user_model().objects.create_user('user%d' % n, 'user%d@example.com' % n, 'x', onboarded=True)
        for codename in codenames:
            app, name = codename.split('.')
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=name))
        return user

    def test_no_link_leads_to_a_page_that_refuses_it(self):
        links = []
        for area in AREAS:
            for action in area.actions:
                links.append((action, ()))
            for tab in area.tabs:
                tab_sets = _perm_sets(tab.perm)
                tab_perms = tab_sets[0] if len(tab_sets) == 1 else ()
                if tab.url_name:
                    links.append((tab, ()))
                for link in tab.views + tab.actions + [act for view in tab.views for act in view.actions]:
                    links.append((link, tab_perms))
        client = Client(raise_request_exception=False)
        refused, n = [], 0
        for link, extra in links:
            if link.external or not link.url_name:
                continue
            for perms in _perm_sets(link.perm):
                n += 1
                client.force_login(self._user_with(n, set(perms) | set(extra)))
                if client.get(link.url()).status_code == 403:
                    refused.append('%s (%s)' % (link.label, ', '.join(sorted(set(perms) | set(extra)))))
        self.assertEqual(refused, [], 'Links shown for a permission whose page refuses it')


def _routes(patterns, before=''):
    """Every address the site serves, each up to its first changing part."""
    for entry in patterns:
        here = before + str(entry.pattern).lstrip('^').rstrip('$')
        if isinstance(entry, URLPattern):
            yield '/' + re.split(r'[(<\[\\?*+]', here)[0]
        else:
            yield from _routes(entry.url_patterns, here)


class PathTests(SimpleTestCase):
    def test_every_address_an_area_or_tab_covers_is_served(self):
        """ A prefix left in the map after its pages are removed lights up a part of the site for nothing. """
        served = set(_routes(get_resolver().url_patterns))
        gone = [(owner.label, prefix) for area in AREAS for owner in [area] + list(area.tabs)
                for prefix in owner.paths if not any(route.startswith(prefix) for route in served)]
        self.assertEqual(gone, [])
