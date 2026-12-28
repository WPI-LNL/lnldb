"""The event list (``/db/events/``), the public list, and the Calendar page, the site's one members' calendar.

What each list holds is in ``events/lists.py``. ``event_list`` picks one from ``?status=``, the dates from ``?from=`` and
``?to=`` or a WPI term from ``?term=`` (such as B26, ``events/terms.py``). The calendar is the Calendar page's alone;
``?view=calendar``, from old links, sends a list there, ticking that list's stage where it is one (``cal.LIST_TICKS``).
Everything that narrows a list is in its address, so a view can be bookmarked and sent to someone.
The old one-page-per-status addresses redirect here through ``old_list``.
"""
import datetime
import re

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Min, Prefetch
from django.http import QueryDict
from django.http.response import HttpResponseRedirect
from django.shortcuts import render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.http import urlencode

from accounts.perms import open_profiles
from data.dates import day_end, midnight
from events import cal, crew, interest, reports, terms
from events.lists import LISTS, POSTED, RENAMED, TASKS
from events.models import BaseEvent, EventOccurrence, projection_filter, with_2012, with_bills
from events.states import LOCKED
from events.visibility import public, visible_to

DEFAULT_ENTRY_COUNT = 40

_DAY = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def _day(value):
    """``value`` if it is a ``YYYY-MM-DD`` day, otherwise None."""
    try:
        return value if value and _DAY.match(value) and datetime.date.fromisoformat(value) else None
    except ValueError:
        return None


def between(events, first=None, last=None):
    """The events that start on one of the days between two, both ``YYYY-MM-DD`` and both counted. One that runs past
    midnight on the last day is still that day's, as it is its term's."""
    if first:
        events = events.filter(datetime_start__gte=midnight(datetime.date.fromisoformat(first)))
    if last:
        events = events.filter(datetime_start__lt=day_end(datetime.date.fromisoformat(last)))
    return events


def paginate_helper(events, page, sort=None, count=DEFAULT_ENTRY_COUNT):
    """One page of events, sorted by ``sort``: a field, or a property, which is sorted in Python. ``-`` in front is
    descending. An event with several clients sorts by the first of their names. A sort that fails is ignored, and a bad
    page number gives the first or last page."""
    if sort:
        name, down = sort.lstrip('-'), sort.startswith('-')
        if name == 'org':
            # Sorting on the clients themselves gives an event a row for each one, pushing others off the last page
            events = events.annotate(first_client=Min('org__name')).order_by(
                '-first_client' if down else 'first_client', 'datetime_start', 'pk')
        elif name in {field.name for field in events.model._meta.get_fields()}:
            events = events.order_by(sort, 'pk')  # without the tie-break, two pages can repeat one event and skip another
        else:
            try:
                events = sorted(events, key=lambda event: getattr(event, name), reverse=down)
            except (AttributeError, TypeError):
                pass
    page = Paginator(events, count).get_page(page)
    page.object_list = with_2012(page.object_list)
    return page


def _side_to_bring_back(request, asked):
    """The Projection choice someone made last time (``remember_projection``), when ``asked`` makes none, or None."""
    remembered = request.COOKIES.get('projection')
    return remembered if not asked.get('projection') and remembered in ('only', 'hide') else None


def remembered_projection(request, path=None, asked=None):
    """The same address with the Projection choice someone made last time, or None to stay here. ``path`` and ``asked``
    stand for an address the browser hasn't been sent to yet (``old_list``)."""
    asked = request.GET if asked is None else asked
    remembered = _side_to_bring_back(request, asked)
    if remembered:
        return HttpResponseRedirect('%s?%s' % (path or request.path, urlencode(dict(asked.dict(), projection=remembered))))
    return None


def _calendar_address(request, key, keep):
    """The Calendar page's address for a link to one list's calendar, in one step. ``keep`` is what the link asks of
    the calendar itself. That list's stage is ticked where it is one (``cal.show_for_list``), and the Projection choice
    made last time goes in now, or the calendar would send the browser round once more for it."""
    show = cal.show_for_list(request.user, key)
    if show and 'show' not in keep:
        keep['show'] = show
    remembered = _side_to_bring_back(request, keep)
    if remembered:
        keep['projection'] = remembered
    return reverse('events:calendar') + ('?' + keep.urlencode() if keep else '')


def _opening(request, asked):
    """What ``?status=`` and the rest of a list's address (``asked``) come to: the list's key, the list, and where to
    send the browser instead of drawing it, if anywhere. An old link to a list's calendar goes to the Calendar page, and
    a list opens with the Projection choice made last time. Refuses a list the person may not open."""
    from data.navigation import EVENT_VIEWS, _allowed
    key = RENAMED.get(asked.get('status'), asked.get('status'))
    if key not in LISTS:
        key = next((view.query['status'] for view in EVENT_VIEWS if _allowed(request.user, view.perm)), 'upcoming')
    which = LISTS[key]
    if not request.user.has_perm(which.perm):
        raise PermissionDenied
    if asked.get('view') == 'calendar':
        keep = QueryDict(mutable=True)
        keep.update({name: asked[name] for name in ('projection', 'date', 'calview', 'show') if name in asked})
        if asked.get('from') and 'date' not in keep:
            keep['date'] = asked['from']  # opens at the list's first day
        return key, which, HttpResponseRedirect(_calendar_address(request, key, keep))
    return key, which, remembered_projection(request, reverse('events:list'), asked)


def remember_projection(request, response):
    """Keep the Projection choice in this address in a cookie, for ``remembered_projection`` to bring back next time."""
    chosen = request.GET.get('projection')
    if chosen in ('show', 'hide', 'only') and chosen != request.COOKIES.get('projection'):
        response.set_cookie('projection', chosen)
    return response


@login_required
def event_list(request):
    """One of the lists. An old link to a list's calendar goes to the Calendar page. With no status, or one that doesn't
    exist, it opens the first list the person may see, in the order of the views row, so ``/db/events/`` always lands
    somewhere useful."""
    key, which, away = _opening(request, request.GET)
    if away:
        return away

    first, last = _day(request.GET.get('from')), _day(request.GET.get('to'))
    term = terms.days_of(request.GET.get('term'))
    if term:
        first, last = (str(day) for day in term)
    elif not first and not last:
        first, last = which.dates()
    events = between(visible_to(request.user, which.events()), first, last)
    events = with_bills(projection_filter(events, request.GET.get('projection'))) \
        .select_related('location__building', 'lnl_contact') \
        .prefetch_related('org', 'positions__areas__category', 'positions__person', 'serviceinstance_set__service__category')
    if TASKS in which.columns:
        events = events.prefetch_related(*reports.WHO_OWES)
    # Only by a column that offers it: any other name would be worked out for every event there is
    sort = request.GET.get('sort')
    if sort not in {way + column.name for column in which.columns if column.sortable for way in ('', '-')}:
        sort = which.order
    # How many filters narrow the list, for the phone's Filters button: a term counts once, else each date
    filters_on = (1 if term else bool(request.GET.get('from')) + bool(request.GET.get('to'))) \
        + (request.GET.get('projection') in ('hide', 'only'))
    page = paginate_helper(events, request.GET.get('page'), sort)
    if POSTED in which.columns:
        interest.mark_postings(request.user, page)
    return remember_projection(request, render(request, 'events.html', {
        'filters_on': filters_on,
        # Whose name is a link to their profile
        'opens': crew.open_chiefs(request.user, page)
        | open_profiles(request.user, [event.lnl_contact for event in page]),
        'own_clients': set(request.user.all_orgs.values_list('pk', flat=True)),  # whose page they can open as its people
        'h2': which.title, 'cols': which.columns, 'hidden_cols': which.hidden, 'list_key': key,
        'terms': terms.all_terms(), 'term': request.GET.get('term', '').strip().upper() if term else '',
        'events': page,
        'pdfurl_bills': reverse('events:bill-pdf-multi') if request.user.has_perm('events.view_event_billing') else ''}))


def old_list(status, calendar=False):
    """An old list's address, sent on to the same view of the one list, with its dates and query. Someone who may open
    the list goes in one step to where it would send them next (``_opening``), and someone signed out to the login
    page, which sends them on to the list. The list itself refuses anyone else."""
    def redirect(request, start=None, end=None):
        params = request.GET.copy()
        params['status'] = status
        if start:
            params['from'] = start
        if end:
            params['to'] = end
        if calendar:
            params['view'] = 'calendar'
        address = reverse('events:list') + '?' + params.urlencode()
        if not request.user.is_authenticated:
            return redirect_to_login(address)  # where the list would send them, in one step too
        try:
            away = _opening(request, params)[2]
        except PermissionDenied:
            away = None
        return away or HttpResponseRedirect(address)
    return redirect


def public_facing(request):
    """The Public events that haven't ended yet. No login needed."""
    events = public(BaseEvent.objects.filter(datetime_end__gte=timezone.now()).exclude(state__in=LOCKED)) \
        .order_by('datetime_start').select_related('location__building') \
        .prefetch_related('org', Prefetch('occurrences', EventOccurrence.objects.filter(display_on_cal=True)),
                          'positions__areas__category', 'positions__person',
                          'serviceinstance_set__service__category')
    show = cal.chips(request, 'public')
    return render(request, "events_public.html", {
        'h2': "Active events", 'events': events, 'bootcal_endpoint': reverse('cal:api-public'),
        'calendar_show': show, 'opening': cal.opening(request, 'public', show),
        'calendar_key': cal.color_key(cal.PUBLIC_STAGES)})


@login_required
def calendar(request):
    """The site's one members' calendar, with what it shows chosen in its Show filter (the Events chip's menu holds the
    stages, occurrences, *Only ones that need a chief* and the partition switch), and the feed's address for a calendar
    app. An old link to a list's calendar (``?status=``) comes back with that list's stage ticked."""
    if not request.user.has_perm('events.view_events'):
        raise PermissionDenied
    if 'status' in request.GET:
        keep = request.GET.copy()
        key = keep.pop('status')[-1]
        return HttpResponseRedirect(_calendar_address(request, key, keep))
    away = remembered_projection(request)
    if away:
        return away
    show = cal.chips(request, 'everything')
    side = {'hide': 'Event Production', 'only': 'Projection'}.get(request.GET.get('projection'))
    chief = any(chip.kind == cal.NEEDS_CHIEF and chip.ticked for chip in show)
    return remember_projection(request, render(request, 'calendar.html', {
        'feed': request.build_absolute_uri(reverse('cal:feed')),
        # What the Events menu narrows the events to, on the chip itself, so it is never hidden in the menu
        # (lnl-calendar.js says it the same way as the menu changes)
        'events_note': ' · '.join(word for word in (side, 'Need a chief' if chief else '') if word),
        'endpoint': reverse('cal:api-everything'), 'calendar_show': show,
        'opening': cal.opening(request, 'everything', show)}))
