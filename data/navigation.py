"""
The members' app shell: which areas exist, which tabs each has, and who sees them.

Everything that draws navigation reads this one map (the top bar, the account
menu under the person's name, the tab row under the bar, the row of views a list
family offers, page actions and search's "Go to") so a page cannot be in a
menu but missing from its tabs, or the other way round. A link is shown when the
user holds its permission.

How a request finds its place:

* The **area** is the one whose path prefix is the longest match for the URL.
* Within it, the **tab** is the one that names the current view outright, else
  the one with the longest matching path prefix, else none (a record page that
  belongs to the area but to no list).
* Within the tab, the **view** is the one whose URL name is the current view.

Permissions come from ``user.has_perm``, which the auth backends cache on the
user for the rest of the request, and the user's groups are loaded once. Each
permission is asked once for a request (``_has``).
"""
from fnmatch import fnmatchcase

from django.db.models import prefetch_related_objects
from django.urls import NoReverseMatch, reverse
from django.utils.http import urlencode
from django.utils.functional import SimpleLazyObject

from helpers.challenges import is_officer_or_superuser


def _has(user, perm):
    """
    ``user.has_perm(perm)``, asked once for a request. The menus ask about thirty permissions some 140 times, and each
    ask goes through every sign-in backend again, which was a third of the menus' own time. The answers are kept on
    the user object, which lasts one request, beside the permissions Django keeps there.
    """
    kept = getattr(user, '_nav_perms', None)
    if kept is None:
        kept = user._nav_perms = {}
    if perm not in kept:
        kept[perm] = user.has_perm(perm)
    return kept[perm]


def _allowed(user, perm):
    """
    ``None``: anyone signed in. A string: that permission. A tuple: any of them. A callable: its verdict
    (:func:`all_of` for every one of several).
    """
    if not user.is_authenticated:
        return False
    if perm is None:
        return True
    if callable(perm):
        return bool(perm(user))
    if isinstance(perm, (tuple, list)):
        return any(_has(user, p) for p in perm)
    return _has(user, perm)


def all_of(*perms):
    """ Every one of these permissions: for a link whose page checks one and whose use needs another. """
    def allowed(user):
        return all(_has(user, p) for p in perms)
    allowed.perms = perms       # for the test that opens every link with exactly its permissions
    return allowed


class Link:
    """ One place to go: a named URL (or an outside address) and who may see it. """

    def __init__(self, label, url_name=None, perm=None, names=(), paths=(), href=None,
                 query=None, external=False, icon=None, group=None, actions=()):
        self.label = label
        self.url_name = url_name
        self.perm = perm
        # URL names (fnmatch patterns allowed) that count as being on this link.
        self.names = tuple(names) + ((url_name,) if url_name else ())
        self.paths = tuple(paths)
        self.href = href
        self.query = dict(query or {})    # what in the address picks this view of a shared page
        self.external = external
        self.icon = icon
        self.group = group                # views in one group sit together; groups are divided
        # What there is to do on this page alone, drawn left of the area's in the tab row. What can be done from every
        # tab is the area's.
        self.actions = list(actions)

    def url(self):
        """ Where it goes, or None if its page isn't mounted (some are only with a setting on). """
        if self.href:
            return self.href
        try:
            url = reverse(self.url_name)
        except NoReverseMatch:
            return None
        return url + ('?' + urlencode(self.query) if self.query else '')

    def matches_name(self, view_name):
        return bool(view_name) and any(fnmatchcase(view_name, n) for n in self.names)

    def path_score(self, path):
        """ Length of the longest prefix of ``path`` this link claims, or 0. """
        return max((len(p) for p in self.paths if path.startswith(p)), default=0)


class Tab(Link):
    """
    A tab in an area's tab row. A tab with ``views`` is a family of lists, and its ``actions`` are on each of them.
    """

    def __init__(self, label, url_name=None, perm=None, views=(), carry=(), **kwargs):
        super().__init__(label, url_name, perm, **kwargs)
        # Filters that stay put when you switch between this tab's views (the
        # dates you chose apply to every list).
        self.carry = tuple(carry)
        self.views = list(views)
        for v in self.views:
            self.names += v.names

    def visible_views(self, user):
        return [v for v in self.views if _allowed(user, v.perm)]

    def allowed(self, user):
        if self.views:
            return _allowed(user, self.perm) and bool(self.visible_views(user))
        return _allowed(user, self.perm)

    def url_for(self, user):
        """ A family tab opens its first view the user may see. """
        if self.views and not self.url_name:
            views = self.visible_views(user)
            return views[0].url() if views else None
        return self.url()


class Area:
    """
    A part of the site in the top bar, with its tab row. ``paths`` are the address prefixes it covers. Its ``actions``
    sit in the tab row and are the same on every tab, so nothing there moves as you go from tab to tab.
    """

    def __init__(self, key, label, paths, tabs, actions=(), icon=None, carry=()):
        self.key = key
        # What in the address follows you from tab to tab: the menus at the top of every tab in the area.
        self.carry = tuple(carry)
        self.label = label
        self.paths = tuple(paths)
        self.tabs = list(tabs)
        self.actions = list(actions)
        self.icon = icon

    def path_score(self, path):
        """ Length of the longest prefix of ``path`` this area covers, or 0. """
        return max((len(p) for p in self.paths if path.startswith(p)), default=0)


def _sees_temp_ids(user):
    """ Who the Temp IDs page lets in (access.views.temp_id_list). """
    from access.views import _may_see_temp_ids
    return _may_see_temp_ids(user)


def _is_lnl(user):
    """ Anyone in LNL: who the My radios pages let in (accounts.views.my_radios), and who has preferences to set. """
    return user.is_lnl


def _asks_temp_ids(user):
    """ Who may ask for a temp ID (access.tempids.may_ask). """
    from access.tempids import may_ask
    return may_ask(user)


def _load_groups(user):
    """ Load the person's groups once: several links ask which they are in (``helpers.challenges.has_role``). """
    if user.is_authenticated:
        prefetch_related_objects([user], 'groups')


# -- The map ------------------------------------------------------------------

# Grouped by the job each serves. "Coming up" is what crew and chiefs check (and
# so is where the Events tab opens); "By stage" follows an event's life from
# request to close, left to right, which is the officers' approval and billing
# work; "All" is the archive and the lists that cut across stages. The names are
# for this comment only: on the page a line divides the groups, with no heading.
# Needs a chief sits with Coming up because looking for an event to chief is a
# crew member's question, not a stage. What each holds is in events/lists.py.
# Each asks for the permission its list does, so nobody is shown a list that
# then refuses them.
EVENT_VIEWS = [
    Link('Upcoming', 'events:list', 'events.view_events', query={'status': 'upcoming'}, group='soon'),
    Link('Needs a chief', 'events:list', 'events.view_events', query={'status': 'needs-chief'}, group='soon'),
    Link('Expected', 'events:list', 'events.approve_event', query={'status': 'expected'}, group='stage'),
    Link('Requested', 'events:list', 'events.approve_event', query={'status': 'requested'}, group='stage'),
    Link('Accepted', 'events:list', 'events.view_events', query={'status': 'accepted'}, group='stage'),
    Link('Confirmed', 'events:list', 'events.view_events', query={'status': 'confirmed'}, group='stage'),
    Link('Open', 'events:list', 'events.view_events', query={'status': 'open'}, group='stage'),
    Link('Waiting for review', 'events:list', 'events.review_event', query={'status': 'pending-review'}, group='stage'),
    Link('Closed', 'events:list', 'events.view_events', query={'status': 'closed'}, group='stage'),
    Link('Gear still out', 'events:list', 'events.view_events', query={'status': 'gear-out'}, group='all'),
    Link('Called off', 'events:list', 'events.view_events', query={'status': 'called-off'}, group='all'),
    Link('All', 'events:list', 'events.view_events', query={'status': 'all'}, group='all'),
    Link('Never settled', 'events:list', 'events.approve_event', query={'status': 'never-settled'}, group='all'),
]

# As with events, each view asks for what its page checks (accounts/views.py).
MEMBER_VIEWS = [
    Link('Active', 'accounts:active', 'accounts.view_member'),
    Link('Officers', 'accounts:officers', 'accounts.view_member'),
    Link('Away', 'accounts:away', 'accounts.view_member'),
    Link('Inactive', 'accounts:inactive', 'accounts.view_member'),
    Link('Associate', 'accounts:associate', 'accounts.view_member'),
    Link('Alumni', 'accounts:alumni', 'accounts.view_member'),
    Link('All', 'accounts:allmembers', 'accounts.view_member'),
    Link('Unaffiliated', 'accounts:limbo', 'accounts.view_user'),
]

PEOPLE_PERM = ('accounts.view_user', 'accounts.view_member')

#: What the new-client page checks (events.views.orgs.addeditorgs): its form sets the client's owner and people.
ADD_CLIENT = all_of('events.list_org_members', 'events.transfer_org_ownership')

# A person's own check-in pages. Not all of /db/events/crew/: a 2012 event's crew page is there too, and is the
# Events area's.
CHECK_IN_PATHS = ('/db/events/crew/self-service/', '/db/events/crew/checkin/', '/db/events/crew/checkout/',
                  '/db/events/crew/bulk/')

AREAS = [
    Area('home', 'Home', paths=('/my/',) + CHECK_IN_PATHS, icon='house', tabs=[
        Tab('My work', 'home', names=('home',)),
        Tab('My calls', 'my:calls', paths=('/my/calls/',) + CHECK_IN_PATHS),
        Tab('My events', 'my:events', paths=('/my/events/',)),
        Tab('My organizations', 'my:orgs', paths=('/my/orgs/',)),
        Tab('My requests', 'my:requests', paths=('/my/requests/',)),
    ]),
    Area('events', 'Events', paths=('/db/events/', '/db/clients/', '/db/survey-dashboard/'), tabs=[
        Tab('Events', views=EVENT_VIEWS, carry=('from', 'to', 'projection'),
            paths=('/db/events/',)),
        Tab('Calendar', 'events:calendar', 'events.view_events', paths=('/db/events/calendar/',), actions=[
            Link('Add notes', 'events:calendar-note-new', 'events.add_calendarnote', icon='journal-plus')]),
        # Crew chief calls and what else is wanted, in one place (docs/plans/cc-interest.md, C33)
        Tab('Crew wanted', 'events:open-positions', 'events.view_events',
            paths=('/db/events/crew-wanted/', '/db/events/calls/'), actions=[
                Link('All calls', 'events:calls', ('events.make_crew_calls', 'events.see_crew_interest'),
                     icon='collection'),
                Link('Add call', 'events:call-new', 'events.make_crew_calls', icon='plus-lg')]),
        Tab('Slides', 'events:decks', 'events.view_events', paths=('/db/events/slides/',), actions=[
            Link('Add deck', 'events:deck-new', 'events.make_slide_decks', icon='plus-lg')]),
        Tab('Programs', 'events:programs', 'events.view_events',
            paths=('/db/events/programs/', '/db/events/groups/'), actions=[
                Link('Add program', 'events:program-new', 'events.edit_event_groups', icon='folder-plus'),
                Link('Add group', 'events:group-new', 'events.edit_event_groups', icon='collection'),
            ]),
        Tab('Clients', 'orgs:list', 'events.view_org', paths=('/db/clients/',), actions=[
            Link('Add client', 'orgs:add', ADD_CLIENT, icon='building-add'),
            # Someone who may see clients but not add one asks for one.
            Link('Request an organization', 'my:org-request', lambda u: not ADD_CLIENT(u), icon='building-add'),
        ]),
        Tab('Surveys', 'survey-dashboard', 'events.view_posteventsurveyresults'),
    ], actions=[
        Link('Add event', 'events:new', 'events.add_raw_event', icon='plus-lg'),
    ]),
    Area('people', 'People', paths=('/db/members/', '/email/'), tabs=[
        Tab('Members', perm=PEOPLE_PERM, views=MEMBER_VIEWS, paths=('/db/members/',), actions=[
            Link('Add user', 'accounts:add', 'accounts.add_user', icon='person-plus')]),
        Tab('Training', 'members:training:list', 'members.view_training',
            names=('members:training:*',), paths=('/db/members/training/',),
            views=[
                # Active members or everyone trained is a switch on the page itself.
                Link('Who is trained', 'members:training:list', 'members.view_training', group='a'),
                Link('Sessions', 'members:training:sessions', 'members.view_training', group='a'),
                # The list Campus Police are given: who may call in and who may work a show. The page is open
                # to any signed-in account on purpose (campus staff sign in with their own WPI accounts), so
                # it is listed to everyone who sees this tab.
                Link('Authorized for CPD', 'members:authorization', None, group='b'),
            ], actions=[Link('Record training', 'members:training:entry', 'members.add_training', icon='plus-lg')]),
        # Card access (docs/plans/access.md): who holds each of LNL's levels in WPI's system.
        Tab('Access', paths=('/db/members/access/',), names=('access:*',), views=[
            # Current, ending soon and ended are a Show switch on the Card access page itself.
            Link('Card access', 'access:list', 'access.view_access', names=('access:new', 'access:edit', 'access:remove'),
                 actions=[Link('Add access', 'access:new', 'access.add_access', icon='plus-lg')]),
            # Temp IDs: Active members, officers and alumni ask; exec approve; whoever puts them in marks them (access/tempids.py).
            Link('Temp IDs', 'access:temp-ids', _sees_temp_ids, names=('access:temp-id*',),
                 actions=[Link('Ask for a temp ID', 'access:temp-id-new', _asks_temp_ids, icon='person-badge')]),
            # The physical temp IDs LNL keeps, and who has each.
            Link('Physical temp IDs', 'access:physical-temp-ids', 'access.view_tempcard', names=('access:physical-temp-id-*',)),
            # The lockbox: Active members, officers and alumni take rings and bring them back (access/lockbox.py).
            Link('Keys', 'access:keys', 'access.use_keyring', names=('access:key-*',)),
            # Making the SAO's bulk request file, and marking what came of it; the file holds WPI IDs.
            Link('Requests', 'access:requests', 'access.change_access', names=('access:request', 'access:request-file')),
        ]),
        # LNL's radios (docs/plans/radios.md): the IDs members' and LNL's radios send, and checking LNL's out of the charger.
        Tab('Radios', paths=('/db/members/mdc/',), names=('accounts:mdc*', 'accounts:radio-*'), views=[
            Link('Radio IDs', 'accounts:mdc', 'accounts.view_member', names=('accounts:mdc_raw', 'accounts:mdc_xpr_raw')),
            Link('Checkout', 'accounts:radio-checkout', 'accounts.use_radio',
                 names=('accounts:radio-move', 'accounts:radio-agreement', 'accounts:mdc_radios')),
            # Members' own radios: theirs to add, retire and transfer, and the Repeater Manager's approvals.
            Link('My radios', 'accounts:radio-mine', _is_lnl, names=('accounts:radio-mine*',)),
            Link('Requests', 'accounts:radio-requests', 'accounts.edit_mdc', names=('accounts:radio-decide',)),
        ]),
        Tab('Secretary', 'accounts:secretary_dashboard', 'accounts.change_membership',
            names=('accounts:shame', 'accounts:secretary-*'), views=[
                Link('Membership', 'accounts:secretary_dashboard', 'accounts.change_membership'),
                # A term's own pages (its meetings, its days of classes, a new year) count as this view.
                Link('Terms and meetings', 'accounts:secretary-terms', 'accounts.change_membership',
                     names=('accounts:secretary-term', 'accounts:secretary-term-meetings',
                            'accounts:secretary-add-year', 'accounts:secretary-term-move',
                            'accounts:secretary-make-meetings')),
            ]),
        # Every email with invented data, for any officer or admin (emails.views.preview_list).
        Tab('Emails', 'emails:preview-list', is_officer_or_superuser,
            names=('emails:preview*', 'emails:letter-*')),
    ]),
    Area('meetings', 'Meetings', paths=('/db/meetings/',), tabs=[
        Tab('Meetings', 'meetings:list', 'meetings.list_mtgs', names=('meetings:*',)),
    ], actions=[
        Link('Add meeting', 'meetings:new', 'meetings.create_mtg', icon='plus-lg'),
    ]),
    Area('equipment', 'Equipment', paths=('/db/laptops/',), tabs=[
        Tab('Laptops', 'laptops:list', 'devices.view_laptop', paths=('/db/laptops/',)),
    ]),
    # Projection has its own place in the top bar, as it always had: it is one of LNL's two sides, and its
    # members look for it there. It opens on the films, which are also on the event list like any event.
    Area('projection', 'Projection', paths=('/db/projection/',), tabs=[
        # Films seen two ways: each night as an event, and each run of a film as one film showing, with its poster and
        # nights (docs/plans/films.md). A film showing's own pages are in the tab but on none of its lists.
        Tab('Films', paths=('/db/projection/films/',),
            names=('projection:film-showing*', 'projection:fill-in', 'projection:night-*', 'projection:event-film-showing'), views=[
            Link('Upcoming', 'projection:films', 'events.view_events', query={'when': 'upcoming'}),
            Link('Past', 'projection:films', 'events.view_events', query={'when': 'past'}),
            Link('Showings', 'projection:film-showings', 'projection.view_filmshowing'),
        ], actions=[
            Link('Bulk add films', 'projection:add-films', 'projection.add_bulk_events', icon='collection-play'),
            Link('Add film showing', 'projection:film-showing-new', 'projection.add_filmshowing', icon='plus-lg')]),
        Tab('Projectionists', views=[
            Link('By PIT', 'projection:grid', 'projection.view_pits', group='list'),
            Link('Simple list', 'projection:list', 'projection.view_pits', group='list'),
            Link('Bulk update', 'projection:bulk-edit', 'projection.edit_pits', group='do'),
        ], paths=('/db/projection/',), actions=[
            Link('Add projectionist', 'projection:new', 'projection.edit_pits', icon='person-plus')]),
        # Schedule first: the Head Projectionist lands on the requests waiting, everyone else on the form to ask.
        Tab('PIT training', views=[
            Link('Schedule PITs', 'projection:pit-schedule', 'projection.edit_pits'),
            Link('Request PIT', 'projection:pit-request', 'projection.view_pits'),
        ], paths=('/db/projection/training/',)),
    ]),
    Area('finance', 'Finance', paths=('/db/finance/',), tabs=[
        Tab('Dashboard', 'finance:dashboard', 'finance.view_subledger'),
        # An encumbrance is listed in the ledger, and its page leads back there.
        Tab('Ledger', 'finance:ledger', 'finance.view_subledger',
            names=('finance:entry-*', 'finance:txn-*', 'finance:bulk-action', 'finance:encumbrance-*')),
        # The queue page checks view_subledger; the tab is for those who settle lines there.
        Tab('Queue', 'finance:queue', all_of('finance.view_subledger', 'finance.edit_subledger'),
            names=('finance:upload*', 'finance:po-review', 'finance:bulk-reconcile', 'finance:bulk-match-*',
                   'finance:reconcile', 'finance:unreconcile', 'finance:settle', 'finance:match-encumbrance',
                   'finance:suggestions')),
        Tab('Events', 'finance:events', 'finance.view_subledger'),
        Tab('Billing', 'finance:billing', 'events.bill_event',
            names=('finance:billing-*', 'finance:bill-*', 'finance:no-bill-needed*', 'finance:multibill-*')),
        Tab('Balances', 'finance:balances', 'finance.view_subledger',
            names=('finance:checkpoint-*', 'finance:transfer-*',
                   'finance:opening-balances', 'finance:close-year', 'finance:reopen-year')),
        Tab('Projects', 'finance:projects', 'finance.view_subledger', names=('finance:project*',)),
        Tab('SGA Funding', 'finance:fr-list', all_of('finance.view_subledger', 'finance.view_fundingrequest'),
            names=('finance:fr-*',)),
        Tab('Reports', 'finance:reports', 'finance.view_subledger',
            names=('finance:report', 'finance:budget-report-save', 'finance:kept')),
    ], actions=[
        # The Treasurer's monthly job, and the one way in for someone who may
        # import but not settle (they cannot see the Queue tab). The import box
        # is on the queue page, which checks view_subledger.
        Link('Import Workday export', 'finance:queue',
             all_of('finance.import_workdaytransaction', 'finance.view_subledger'), query={'import': '1'},
             icon='upload'),
        Link('Add encumbrance', 'finance:encumbrance-new',
             all_of('finance.edit_subledger', 'finance.view_subledger'), icon='plus-lg'),
    ]),
    # Its own area, not a finance tab, so someone can be given the charts without being given the books.
    Area('analytics', 'Analytics', paths=('/db/analytics/',), carry=(
        'years', 'since', 'upto', 'terms', 'fee', 'building', 'funding', 'type', 'kind', 'service', 'item', 'client', 'projection'), tabs=[
        Tab('Overview', 'analytics:charts', 'analytics.view_analytics'),
        Tab('Timing', 'analytics:timing', 'analytics.view_analytics'),
        Tab('Clients', 'analytics:clients', 'analytics.view_analytics'),
        Tab('Services', 'analytics:services', 'analytics.view_analytics'),
        Tab('Money', 'analytics:money', 'analytics.view_analytics',
            paths=('/db/analytics/money/', '/db/analytics/charges/')),
        Tab('Crew', 'analytics:crew', 'analytics.view_analytics'),
        Tab('Explore', 'analytics:explore', 'analytics.view_analytics'),
        # Two of them were finance's, and whoever reads those may still read these two.
        Tab('Reports', 'analytics:reports', ('analytics.view_analytics', 'finance.view_subledger'),
            paths=('/db/analytics/reports/',)),
    ]),
]


#: The menu under the person's name, which search's "Go to" offers too: label, address for this person, who sees it.
ACCOUNT = [
    ('Profile', lambda user: reverse('accounts:detail', args=[user.pk]), None),
    # News about crewing and meetings, so not offered to a client. The page opens for anyone who has its address.
    ('Preferences', lambda user: reverse('accounts:preferences'), _is_lnl),
    ('Office hours', lambda user: reverse('my:office-hours'), 'events.manage_hours'),
    ('Admin site', lambda user: reverse('admin:index'), lambda user: user.is_staff),
]


# -- Resolving a request -------------------------------------------------------

class _Item:
    """ A link as drawn for one user: label, address, and whether it is the current one. """

    def __init__(self, label, url, active=False, external=False, icon=None):
        self.label = label
        self.url = url
        self.active = active
        self.external = external
        self.icon = icon


def _view_name(request):
    return request.resolver_match.view_name if request.resolver_match else None


def find_area(path, view_name=None):
    """ The area this URL belongs to, or ``None``. ``/db/`` itself is Home. """
    if view_name == 'home':
        return AREAS[0]
    best, score = None, 0
    for area in AREAS:
        s = area.path_score(path)
        if s > score:
            best, score = area, s
    return best


def find_tab(area, path, view_name):
    """ The area's tab a page is in, by the rules at the top of this file, or None. """
    if area is None:
        return None
    for tab in area.tabs:
        if tab.matches_name(view_name):
            return tab
    best, score = None, 0
    for tab in area.tabs:
        s = tab.path_score(path)
        if s > score:
            best, score = tab, s
    return best


def account_links(user):
    """ The account menu's links this person sees. """
    return [_Item(label, url(user)) for label, url, perm in ACCOUNT if _allowed(user, perm)]


def _with(request, keep, **changes):
    """ The current page's address, keeping only ``keep`` of its query, with ``changes`` applied. """
    params = {k: request.GET.get(k) for k in keep if request.GET.get(k)}
    params.update(changes)
    params = {k: v for k, v in params.items() if v}
    return request.path + ('?' + urlencode(params) if params else '')


def _carried(request, area, url):
    """ A tab's address, with what its area keeps of the page you are on (``Area.carry``). """
    kept = {k: request.GET[k] for k in area.carry if request.GET.get(k)}
    if not kept or not url:
        return url
    return url + ('&' if '?' in url else '?') + urlencode(kept)


def _views_row(request, tab, view_name):
    """
    The row of a list family's views. The calendar is the Calendar tab's
    alone (an event list has no calendar of its own to switch to).

    Views that share one page (the event list's statuses) are told apart by
    their query. On that page, switching view keeps the filters the tab
    carries (dates, projection) and drops the rest (sort,
    page), which belong to the list you were on. With no status in the
    address, the page shows the first view the person may see, so that one is
    marked.
    """
    user = request.user
    visible = tab.visible_views(user)
    if len(visible) < 2:
        return []  # one list is nothing to choose between, and the lit tab names it
    current = None
    for v in visible:
        if v.matches_name(view_name) and all(request.GET.get(k) == val for k, val in v.query.items()):
            current = v
            break
    if current is None:
        same_page = [v for v in visible if v.query and v.matches_name(view_name)]
        if same_page and not any(request.GET.get(k) for k in same_page[0].query):
            current = same_page[0]
    if current is None:
        # A record page (one event, one member) is in the tab but on none of
        # its lists, so the row of lists would only be noise there.
        return []

    views = []
    for v in visible:
        if v.query and v.matches_name(view_name):
            url = _with(request, tab.carry, **v.query)
        else:
            url = v.url()
        item = _Item(v.label, url, active=(v is current))
        item.new_group = bool(views) and views[-1].group != v.group
        item.group = v.group
        views.append(item)
    return views


def _opened(tab, view_name):
    """ The tab or views that lead to this very page. Empty on a record or a form under them. """
    return [link for link in [tab] + tab.views if link.url_name == view_name] if tab else []


def _page_actions(tab, view_name):
    """ The open tab's and view's own buttons, in the tab row left of the area's: on their own lists, not on a record or a form under them. """
    here = _opened(tab, view_name)
    if not here:
        return []
    return tab.actions + [act for view in here if view is not tab for act in view.actions]


def build_shell(request):
    """ Everything the shell draws for this request, already filtered by permission. """
    user = request.user
    _load_groups(user)
    path = request.path
    view_name = _view_name(request)
    area = find_area(path, view_name)
    tab = find_tab(area, path, view_name)

    areas = []
    for a in AREAS:
        tabs = [t for t in a.tabs if t.allowed(user)]
        if not tabs:
            continue
        areas.append(_Item(a.label, tabs[0].url_for(user), active=(a is area), icon=a.icon))

    tabs, views = [], []

    def drawn(actions):
        return [_Item(act.label, act.url(), icon=act.icon) for act in actions if _allowed(user, act.perm)]

    if area is not None:
        for t in area.tabs:
            if t.allowed(user):
                tabs.append(_Item(t.label, _carried(request, area, t.url_for(user)), active=(t is tab),
                                  external=t.external))
        if tab is not None and tab.views:
            views = _views_row(request, tab, view_name)

    # An area the user cannot see (a member's own profile for someone without
    # People access, say) draws no tab row rather than an empty one.
    if not tabs:
        area = None

    return {
        'areas': areas,
        'area': area,
        'tabs': tabs,
        'views': views,
        'actions': drawn(area.actions) if area else [],
        'page_actions': drawn(_page_actions(tab, view_name)),
        # The lit tab names this page, so base_admin.html doesn't draw its title again.
        'names_page': any(t.active for t in tabs) and bool(_opened(tab, view_name)),
        'account': account_links(user),
    }


# -- Going to a page by name -------------------------------------------------

#: Other words people use for a page, by its label, so typing them in search finds it.
SYNONYMS = {
    'Billing': ('bills', 'invoices', 'invoice', 'quotes', 'payments'),
    'Ledger': ('transactions', 'workday', 'lines', 'books'),
    'Queue': ('import', 'settle', 'workday'),
    'Balances': ('money', 'accounts', 'encumbrances', 'budget'),
    'SGA Funding': ('fr', 'funding request', 'sga', 'budget'),
    'Reports': ('report',),
    'Dashboard': ('finance', 'treasurer'),
    'Overview': ('charts', 'graphs'),
    'Clients': ('organizations', 'orgs', 'groups'),
    'Surveys': ('survey', 'feedback'),
    'Members': ('people', 'roster', 'crew', 'members'),
    'Training': ('trainings', 'certified', 'certifications'),
    'Films': ('projection', 'movies', 'showings', 'screenings'),
    'Projectionists': ('projection', 'pit', 'pits'),
    'PIT training': ('projection', 'pit', 'pits', 'projectionist training'),
    'Radio IDs': ('mdc', 'radio', 'radios', 'rid', 'radio ids'),
    'Checkout': ('radio checkout', 'radios', 'charger', 'muc', 'borrow a radio'),
    'Secretary': ('membership', 'activate', 'deactivate', 'shame'),
    'Meetings': ('meeting', 'attendance', 'gbm', 'exec'),
    'Add meeting': ('new meeting', 'create meeting', 'schedule meeting'),
    'Add program': ('new program', 'create program'),
    'Add group': ('new group', 'create group'),
    'Crew wanted': ('open positions', 'crew chief calls', 'crew chief', 'cc'),
    'Add call': ('new call', 'create call', 'crew chief interest'),
    'Add deck': ('new deck', 'create deck', 'gbm slides'),
    'Add film showing': ('new film showing', 'create film showing'),
    'Laptops': ('laptop', 'passwords', 'password'),
    'Needs a chief': ('cc', 'crew chief', 'unstaffed'),
    'Upcoming': ('calendar', 'schedule', 'soon'),
    'Add event': ('new event', 'create event'),
    'Add client': ('new client', 'new organization'),
    'Preferences': ('settings', 'notifications', 'email', 'unsubscribe', 'calendar invites'),
    'Profile': ('me', 'my account'),
    'Office hours': ('office', 'hours'),
    'My events': ('my events', 'crew hours', 'cc report'),
    'Waiting for review': ('billing review', 'pending review', 'review'),
}


#: More places to go by typing a name, from an app nothing here may import (Analytics' charts and reports). Each is a
#: function an app adds in its ``ready``: given the user, it returns ``(label, address, where)`` for what they may open.
MORE_DESTINATIONS = []


class Destination:
    """ A page someone can go to by typing its name. """

    def __init__(self, label, url, area='', where='', icon=None):
        self.label = label
        self.url = url
        self.area = area
        self.where = where          # where it sits in the menus, for example "Events › Upcoming"
        self.icon = icon
        self.synonyms = SYNONYMS.get(label, ())


def destinations(user):
    """
    Every page the menus would show this user, with where each sits, for the
    "Go to" part of search. The same permission rule as the menus, so search
    never offers a page that then refuses.
    """
    out, seen = [], {}
    _load_groups(user)

    def add(label, url, area, where, icon=None):
        if url in seen:
            # A tab and its first view are one page, offered once and found by both names.
            seen[url].synonyms += (label, *SYNONYMS.get(label, ()))
        elif url:
            seen[url] = Destination(label, url, area, where, icon)
            out.append(seen[url])

    for a in AREAS:
        tabs = [t for t in a.tabs if t.allowed(user)]
        if not tabs:
            continue
        for act in a.actions:
            if _allowed(user, act.perm):
                add(act.label, act.url(), a.label, a.label, act.icon or 'plus-lg')
        for t in tabs:
            where = a.label if t.label == a.label else '%s › %s' % (a.label, t.label)
            add(t.label, t.url_for(user), a.label, where, a.icon)
            for v in t.visible_views(user):
                # A view called All or Active says nothing alone, so search shows "Members: All".
                label = v.label if v.label not in ('All', 'Active') else '%s: %s' % (t.label, v.label)
                add(label, v.url(), a.label, where)
            for act in t.actions + [act for v in t.visible_views(user) for act in v.actions]:
                if _allowed(user, act.perm):
                    add(act.label, act.url(), a.label, where, act.icon)
    for more in MORE_DESTINATIONS:
        for label, url, where in more(user):
            add(label, url, where.split(' › ')[0], where)
    for link in account_links(user):
        add(link.label, link.url, 'Account', 'Account')
    return out


def shell(request):
    """ Context processor: ``shell`` is computed only if a template uses it. """
    return {'shell': SimpleLazyObject(lambda: build_shell(request))}
