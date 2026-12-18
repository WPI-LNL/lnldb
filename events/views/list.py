"""The event list (``/db/events/``), the public list, and the Calendar page, the site's one members' calendar.

What each list holds is in ``events/lists.py``. ``event_list`` picks one from ``?status=``, the dates from ``?from=`` and
``?to=`` or a WPI term from ``?term=`` (such as B26, ``events/terms.py``). The calendar is the Calendar page's alone;
``?view=calendar``, from old links, sends a list there, ticking that list's stage where it is one (``cal.LIST_TICKS``). Everything that narrows a list is in its address, so a view can be
bookmarked and sent to someone. The old one-page-per-status addresses redirect here through ``old_list``.
"""
import datetime
import re
import secrets

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Min
from django.http.response import HttpResponseRedirect
from django.shortcuts import render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.http import urlencode

from accounts.models import UserPreferences
from data.dates import midnight
from events import cal, terms
from events.lists import LISTS, RENAMED
from events.models import BaseEvent, projection_filter, with_bills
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
    """The events that start on or after one day and end by another, both ``YYYY-MM-DD`` and both counted."""
    if first:
        events = events.filter(datetime_start__gte=midnight(datetime.date.fromisoformat(first)))
    if last:
        events = events.filter(datetime_end__lt=midnight(datetime.date.fromisoformat(last) + datetime.timedelta(days=1)))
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
            events = events.order_by(sort)
        else:
            try:
                events = sorted(events, key=lambda event: getattr(event, name), reverse=down)
            except (AttributeError, TypeError):
                pass
    return Paginator(events, count).get_page(page)


def _remembered_projection(request):
    """The same address with the Projection choice someone made last time, or None to stay here."""
    remembered = request.COOKIES.get('projection')
    if not request.GET.get('projection') and remembered in ('only', 'hide'):
        return HttpResponseRedirect('%s?%s' % (request.path, urlencode(dict(request.GET.dict(), projection=remembered))))
    return None


def _remember_projection(request, response):
    chosen = request.GET.get('projection')
    if chosen and chosen != request.COOKIES.get('projection'):
        response.set_cookie('projection', chosen)
    return response


@login_required
def event_list(request):
    """One of the lists, or the same list on the Calendar page. With no status, or one that doesn't exist, it opens the
    first list the person may see, in the order of the views row, so ``/db/events/`` always lands somewhere useful."""
    from data.navigation import EVENT_VIEWS, _allowed
    key = RENAMED.get(request.GET.get('status'), request.GET.get('status'))
    if key not in LISTS:
        key = next((view.query['status'] for view in EVENT_VIEWS if _allowed(request.user, view.perm)), 'upcoming')
    which = LISTS[key]
    if not request.user.has_perm(which.perm):
        raise PermissionDenied
    if request.GET.get('view') == 'calendar':
        keep = {name: request.GET[name] for name in ('projection', 'date', 'calview', 'show') if name in request.GET}
        if request.GET.get('from') and 'date' not in keep:
            keep['date'] = request.GET['from']  # opens at the list's first day
        return HttpResponseRedirect(reverse('events:calendar') + '?' + urlencode(dict(keep, status=key)))
    away = _remembered_projection(request)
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
    # Only by a column that offers it: any other name would be worked out for every event there is
    sort = request.GET.get('sort')
    if sort not in {way + column.name for column in which.columns if column.sortable for way in ('', '-')}:
        sort = which.order
    # How many filters narrow the list, for the phone's Filters button: a term counts once, else each date
    filters_on = (1 if term else bool(request.GET.get('from')) + bool(request.GET.get('to'))) \
        + (request.GET.get('projection') in ('hide', 'only'))
    return _remember_projection(request, render(request, 'events.html', {
        'filters_on': filters_on,
        'h2': which.title, 'cols': which.columns, 'hidden_cols': which.hidden, 'list_key': key,
        'terms': terms.all_terms(), 'term': request.GET.get('term', '').strip().upper() if term else '',
        'events': paginate_helper(events, request.GET.get('page'), sort),
        'pdfurl_workorders': reverse('events:pdf-multi'), 'pdfurl_bills': reverse('events:bill-pdf-multi')}))


def old_list(status, calendar=False):
    """An old list's address, sent on to the same view of the one list, with its dates and query."""
    def redirect(request, start=None, end=None):
        params = request.GET.copy()
        params['status'] = status
        if start:
            params['from'] = start
        if end:
            params['to'] = end
        if calendar:
            params['view'] = 'calendar'
        return HttpResponseRedirect(reverse('events:list') + '?' + params.urlencode())
    return redirect


def public_facing(request):
    """The Public events that haven't ended yet. No login needed."""
    events = public(BaseEvent.objects.filter(datetime_end__gte=timezone.now()).exclude(state__in=LOCKED)) \
        .order_by('datetime_start').select_related('location__building') \
        .prefetch_related('org', 'occurrences', 'positions__areas__category', 'positions__person',
                          'serviceinstance_set__service__category')
    return render(request, "events_public.html", {
        'h2': "Active events", 'events': events, 'bootcal_endpoint': reverse('cal:api-public'),
        'calendar_show': cal.chips(request, 'public'),
        'calendar_key': cal.colour_key(cal.PUBLIC_STAGES)})


@login_required
def calendar(request):
    """The site's one members' calendar, with what it shows chosen in its Show filter (the Events chip's menu holds the
    stages, occurrences, *Only ones that need a chief* and the partition switch), and the addresses to see it in a
    calendar app. Posting makes new addresses, for when one got out. An old link to a list's calendar (``?status=``)
    comes back with that list's stage ticked."""
    if not request.user.has_perm('events.view_events'):
        raise PermissionDenied
    if 'status' in request.GET:
        keep = request.GET.copy()
        key = keep.pop('status')[-1]
        show = cal.show_for_list(request.user, key)
        if show and 'show' not in keep:
            keep['show'] = show
        return HttpResponseRedirect(reverse('events:calendar') + ('?' + keep.urlencode() if keep else ''))
    prefs, _ = UserPreferences.objects.get_or_create(user=request.user)
    if not prefs.calendar_key or request.method == 'POST':
        prefs.calendar_key = secrets.token_urlsafe(32)
        prefs.save(update_fields=['calendar_key'])
        if request.method == 'POST':
            messages.success(request, "Your old addresses have stopped working. Add the new ones to your calendar app.")
            return HttpResponseRedirect(reverse('events:calendar'))
    away = _remembered_projection(request)
    if away:
        return away
    decides = request.user.has_perm('events.approve_event')

    def address(which):
        return request.build_absolute_uri(reverse('cal:feed-personal', args=[request.user.pk, prefs.calendar_key, which]))
    feeds = [('My calls', address('calls')), ("What LNL is doing", address('members'))]
    feeds.append(('Office hours', address('hours')))
    if decides:
        feeds.append(('Everything, undecided and hidden events too', address('exec')))
    show = cal.chips(request, 'everything')
    side = {'hide': 'Event Production', 'only': 'Projection'}.get(request.GET.get('projection'))
    chief = any(chip.kind == cal.NEEDS_CHIEF and chip.ticked for chip in show)
    return _remember_projection(request, render(request, 'calendar.html', {
        'feeds': feeds,
        # What the Events menu narrows the events to, on the chip itself, so it is never hidden in the menu
        # (lnl-calendar.js says it the same way as the menu changes)
        'events_note': ' · '.join(word for word in (side, 'Need a chief' if chief else '') if word),
        'endpoint': reverse('cal:api-everything'), 'calendar_show': show}))
