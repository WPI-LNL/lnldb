"""The event list (``/db/events/``) and its statuses.

Each status (upcoming, needs a chief, incoming, pending review and so on) is a pair of views, a list and a calendar,
in ``STATUSES``. ``event_list`` picks the pair from ``?status=``, the dates from ``?from=`` and ``?to=``, and the
calendar from ``?view=calendar``. Who may see each status is set by ``EVENT_VIEWS`` in ``data/navigation.py``. The
old one-page-per-status addresses redirect through ``old_list``.
"""
import datetime
import re
import secrets

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db.models import Count, Q
from django.http.response import HttpResponseRedirect
from django.shortcuts import render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.timezone import make_aware

from accounts.models import UserPreferences
from events.models import BaseEvent, EventKind, projection_filter
from events.states import LOCKED, UNDECIDED, UNDER_WAY, State
from events.visibility import public, visible_to

DEFAULT_ENTRY_COUNT = 40
DATEFILTER_COOKIE_MAX_AGE = 600


class FakeField(object):
    """A list column that isn't a model field: a property, or something the template works out itself."""

    def __init__(self, name, verbose_name=None, favicon=None, sortable=False):
        self.name = name
        if verbose_name is None:
            self.verbose_name = " ".join(re.split("[-_ ]", name)).capitalize()
        else:
            self.verbose_name = verbose_name
        self.sortable = sortable
        self.favicon = favicon


class FakeExtendedField(object):
    """A model field used as a list column, with its own label, icon or sortability. Anything else is read from the
    real field."""

    def __getattr__(self, item):
        return getattr(self.fieldref, item)

    def __init__(self, name, model=BaseEvent, favicon=None, verbose_name=None, sortable=True):
        self.fieldref = model._meta.get_field(name)
        self.name = name
        if verbose_name:
            self.verbose_name = verbose_name
        self.sortable = sortable
        self.favicon = favicon


def map_fields(cols):
    """Turn a view's column list into column objects. A name or tuple naming a model field becomes a
    ``FakeExtendedField``; anything else becomes a ``FakeField``."""

    out_cols = []
    all_names = map(lambda f: f.name, BaseEvent._meta.get_fields())

    for col in cols:
        if isinstance(col, FakeField):
            out_cols.append(col)
        elif isinstance(col, FakeExtendedField):
            out_cols.append(col)
        elif col in all_names:
            out_cols.append(FakeExtendedField(col))
        elif isinstance(col, tuple) and col[0] in all_names:
            out_cols.append(FakeExtendedField(*col))
        elif isinstance(col, tuple):
            out_cols.append(FakeField(*col))  # expand entries in col
        else:
            out_cols.append(FakeField(str(col)))
    return out_cols


def datefilter(eventqs, context, start=None, end=None):
    """Keep the events starting on or after ``start`` and ending on or before ``end`` (both ``YYYY-MM-DD``)."""
    today = datetime.date.today()
    weekfromnow = today + datetime.timedelta(days=7)

    if start:
        context['start'] = start
        startdate = make_aware(datetime.datetime.strptime(start, '%Y-%m-%d'))
        eventqs = eventqs.filter(datetime_start__gte=startdate)

    if end:
        context['end'] = end
        enddate = make_aware(datetime.datetime.strptime(end, '%Y-%m-%d'))
        eventqs = eventqs.filter(datetime_end__lte=enddate)

    return eventqs, context


def paginate_helper(queryset, page, sort=None, count=DEFAULT_ENTRY_COUNT):
    """One page of events, sorted by ``sort`` (a field, or a property sorted in Python; ``-`` for descending).
    A sort that fails is ignored, and a bad page number gives the first or last page."""
    names = map(lambda f: f.name, queryset.model._meta.get_fields())
    if sort and ((sort in names) or (sort[0] == '-' and sort[1:] in names)):
        post_sort = queryset.order_by(sort)
    elif sort:
        try:
            if sort[0] == '-':
                post_sort = sorted(queryset.all(), key=lambda m: getattr(m, sort[1:]), reverse=True)
            else:
                post_sort = sorted(queryset.all(), key=lambda m: getattr(m, sort))
        except Exception:
            post_sort = queryset
    else:
        post_sort = queryset

    paginator = Paginator(post_sort, count)
    try:
        pag_qs = paginator.page(page)
    except PageNotAnInteger:
        pag_qs = paginator.page(1)
    except EmptyPage:
        pag_qs = paginator.page(paginator.num_pages)

    return pag_qs


def build_redirect(request, **kwargs):
    """ Add query string to URL """
    return HttpResponseRedirect(request.path + '?' + urlencode(kwargs))


def needs_chief(events):
    """
    The Needs a chief rule: no lead position at all, or one that is still open.
    An event says how many it wants by having that many positions. Kinds that
    need no crew, such as a rental, are left out.
    """
    lead = Q(positions__role__is_lead=True)
    return events.filter(kind__needs_crew=True).annotate(
        num_ccs=Count('positions', filter=lead & Q(positions__person__isnull=False), distinct=True),
        open_leads=Count('positions', filter=lead & Q(positions__person__isnull=True), distinct=True)) \
        .filter(Q(num_ccs=0) | Q(open_leads__gt=0))


def filter_events(request, context, events, start, end, prefetch_org=False, prefetch_cc=False, prefetch_billing=False,
                  sort='-datetime_start'):
    """
    Filter a queryset of events based on specified criteria

    :param request: The calling view's request object
    :param context: The calling view's current context dictionary
    :param events: Queryset of events to filter
    :param start: Datetime to compare event start times to
    :param end: Datetime to compare event end times to
    :param prefetch_org: Boolean - If true, prefetch related items based on client
    :param prefetch_cc: Boolean - If true, prefetch related items based on client or crew chiefs and select related \
    items based on building
    :param prefetch_billing: Boolean - If true, prefetch related items based on client or crew chiefs and select \
    related items based on building
    :param sort: String - Default field to sort by (prepend "-" for reverse)
    :returns: Queryset of events and updated context dictionary
    """
    events = visible_to(request.user, events)
    if prefetch_billing or prefetch_cc:
        events = events.select_related('location__building').prefetch_related('org')\
            .prefetch_related('positions__role', 'positions__person', 'serviceinstance_set__service__category')
    elif prefetch_org:
        events = events.prefetch_related('org')
    else:
        events = events.select_related('location__building').prefetch_related('org')
    events = projection_filter(events, request.GET.get('projection'))
    events, context = datefilter(events, context, start, end)

    page = request.GET.get('page')
    sort = request.GET.get('sort') or sort
    events = paginate_helper(events, page, sort)
    context['pagninate_next_label'] = "Older" if '-datetime_start' in sort else "Newer"
    context['pagninate_last_label'] = "Newer" if '-datetime_start' in sort else "Older"                                                                 
    return events, context


def generate_response(request, context, start, end, time_range_unspecified):
    """
    Build an event list view response object and set cookies if necessary

    :param request: The calling view's request object
    :param context: The calling view's context dictionary
    :param start: Datetime used to filter the events (Optional)
    :param end: Datetime used to filter the events (Optional)
    :param time_range_unspecified: Boolean - If true, will ignore start and end times
    :returns: Response object
    """
    context['cols'] = map_fields(context['cols'])  # the views list some columns by name only
    response = render(request, 'events.html', context)

    if request.GET.get('projection') and request.GET['projection'] != request.COOKIES.get('projection'):
        response.set_cookie('projection', request.GET['projection'])
    if not time_range_unspecified and (start != request.COOKIES.get('start') or end != request.COOKIES.get('end')):
        response.set_cookie('start', start, max_age=DATEFILTER_COOKIE_MAX_AGE)
        response.set_cookie('end', end, max_age=DATEFILTER_COOKIE_MAX_AGE)
    return response

def set_projection_filter_cookie(request, response):
    """Remember the projection filter in a cookie, and put a remembered one back into an address without one."""
    if request.GET.get('projection') and request.GET['projection'] != request.COOKIES.get('projection'):
        response.set_cookie('projection', request.GET['projection'])
    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())
    return response

def _year_around(start, end):
    """The dates a list by status covers when none are asked for: a year either side of today."""
    if start or end:
        return start, end
    today, year = datetime.date.today(), datetime.timedelta(days=365.25)
    return (today - year).strftime('%Y-%m-%d'), (today + year).strftime('%Y-%m-%d')


def _by_state(request, events, title, start, end, name):
    """One list of events still being settled: ``name`` is its old address, which the page's links use."""
    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())
    unspecified = not start and not end
    start, end = _year_around(start, end)
    context = {}
    events, context = filter_events(request, context, events, start, end, prefetch_cc=True, sort='datetime_start')
    context.update({
        'h2': title, 'events': events, 'baseurl': reverse('events:' + name),
        'calurl': reverse('events:%s-cal' % name), 'takes_param_projection': True,
        'pdfurl_workorders': reverse('events:pdf-multi'), 'pdfurl_bills': reverse('events:bill-pdf-multi'),
        'cols': ['event_name', 'org', 'location', FakeField('lnl_contact', verbose_name='LNL Contact'),
                 'submitted_on', FakeExtendedField('datetime_start', verbose_name="Starts At"),
                 FakeField('service_categories', verbose_name="Services", sortable=False)]})
    return generate_response(request, context, start, end, unspecified)


def _state_cal(request, title, name, endpoint):
    """The calendar beside ``_by_state``'s list."""
    context = {'h2': title, 'listurl': reverse('events:' + name), 'bootcal_endpoint': reverse('cal:' + endpoint)}
    return set_projection_filter_cookie(request, render(request, 'events_cal.html', context))


# The status views. Each takes the request and optional start and end days.
@login_required
@permission_required('events.approve_event', raise_exception=True)
def prerequest(request, start=None, end=None):
    """ Expected events (the client hasn't asked yet) """
    return _by_state(request, BaseEvent.objects.filter(state=State.EXPECTED), "Expected events", start, end,
                     'prerequest')


@login_required
@permission_required('events.approve_event', raise_exception=True)
def prerequest_cal(request, start=None, end=None):
    """ Calendar view of expected events """
    return _state_cal(request, "Expected events", 'prerequest', 'api-prerequest')


@login_required
@permission_required('events.approve_event', raise_exception=True)
def prospective(request, start=None, end=None):
    """ Requested events (the client has asked; LNL hasn't answered) """
    return _by_state(request, BaseEvent.objects.filter(state=State.REQUESTED), "Requested events", start, end,
                     'prospective')


@login_required
@permission_required('events.approve_event', raise_exception=True)
def prospective_cal(request, start=None, end=None):
    """ Calendar view of requested events """
    return _state_cal(request, "Requested events", 'prospective', 'api-prospective')


@login_required
@permission_required('events.view_events', raise_exception=True)
def incoming(request, start=None, end=None):
    """ Accepted events (LNL will do it; the client hasn't committed yet) """
    return _by_state(request, BaseEvent.objects.filter(state=State.ACCEPTED), "Accepted events", start, end,
                     'incoming')


@login_required
@permission_required('events.view_events', raise_exception=True)
def incoming_cal(request, start=None, end=None):
    """ Calendar view of accepted events """
    return _state_cal(request, "Accepted events", 'incoming', 'api-incoming')


@login_required
@permission_required('events.view_events', raise_exception=True)
def confirmed(request, start=None, end=None):
    """ Confirmed events that haven't happened yet """
    return _by_state(request, BaseEvent.objects.filter(state=State.CONFIRMED), "Confirmed events", start, end,
                     'confirmed')


@login_required
@permission_required('events.view_events', raise_exception=True)
def confirmed_cal(request, start=None, end=None):
    """ Calendar view of confirmed events """
    return _state_cal(request, "Confirmed events", 'confirmed', 'api-confirmed')


@login_required
@permission_required('events.approve_event', raise_exception=True)
def never_settled(request, start=None, end=None):
    """ Requests whose date has passed without an answer, for an officer to cancel or catch up by hand. Events that
    turned out not to be LNL's work are left out. """
    events = BaseEvent.objects.filter(state__in=UNDECIDED, datetime_end__lt=timezone.now()) \
        .exclude(kind__purpose=EventKind.Purpose.NOT_OURS)
    return _by_state(request, events, "Past requests never settled", start, end or None, 'never-settled')


@login_required
@permission_required('events.approve_event', raise_exception=True)
def never_settled_cal(request, start=None, end=None):
    """ Calendar view of past requests never settled """
    return _state_cal(request, "Past requests never settled", 'never-settled', 'api-never-settled')


@login_required
@permission_required('events.view_events', raise_exception=True)
def openworkorders(request, start=None, end=None):
    """ Lists open events (not cancelled or otherwise closed) """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:open', args=(request.COOKIES.get('start'),
                                                                     request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:open', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:open', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    # No dates chosen means all of them (#1033: a hidden ten-year window hid everything before 2016).

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.filter(UNDER_WAY).distinct()
    events, context = filter_events(request, context, events, start, end, prefetch_billing=True, sort='datetime_start')

    context['h2'] = "Open events"
    context['events'] = events
    context['baseurl'] = reverse("events:open")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:open-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', 'crew_chief', FakeField('lnl_contact', verbose_name='LNL Contact'),
                       FakeExtendedField('datetime_start', verbose_name="Starting At"),
                       FakeField('service_categories', verbose_name="Services", sortable=False), FakeField('tasks')]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required
@permission_required('events.view_events', raise_exception=True)
def openworkorders_cal(request, start=None, end=None):
    """ Calendar view for open events """
    context = {'h2': "Open events", 'listurl': reverse('events:open'), 'bootcal_endpoint': reverse('cal:api-open')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)


@login_required
@permission_required('events.view_events', raise_exception=True)
def findchief(request, start=None, end=None):
    """ Lists any events that are incoming or confirmed and have no crew chiefs """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:findchief', args=(request.COOKIES.get('start'),
                                                                          request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:findchief', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:findchief', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    if not start and not end:
        today = datetime.date.today()
        start = today
        start = start.strftime('%Y-%m-%d')
        end = today + datetime.timedelta(days=500)
        end = end.strftime('%Y-%m-%d')

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = needs_chief(BaseEvent.objects.filter(state=State.CONFIRMED))

    events, context = filter_events(request, context, events, start, end, prefetch_cc=True, sort='datetime_start')

    context['h2'] = "Needs a chief"
    context['takes_param_projection'] = True
    context['events'] = events
    context['baseurl'] = reverse("events:findchief")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:findchief-cal')
    context['cols'] = ['event_name', 'org', 'location', FakeField('state', verbose_name='Status'), FakeField('lnl_contact', verbose_name='LNL Contact'),
                       'crew_chief', FakeExtendedField('datetime_start', verbose_name="Starts At"),
                       FakeExtendedField('datetime_end', verbose_name="Ends At"),
                       'num_ccs', FakeField('eventcount', verbose_name="# Services"),
                       FakeField('service_categories', verbose_name="Services", sortable=False),FakeField('approval')]
    # #804 asks for name, client, location, LNL contact, chiefs, times and services here; the
    # rest start hidden and are one click away in the Columns menu.
    context['hidden_cols'] = ['state', 'num_ccs', 'eventcount', 'approval']
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required
@permission_required('events.view_events', raise_exception=True)
def findchief_cal(request, start=None, end=None):
    """ Calendar view for events that need crew chiefs """
    context = {'h2': "Needs a chief", 'listurl': reverse('events:findchief'),
               'bootcal_endpoint': reverse('cal:api-findchief')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)


@login_required
@permission_required('events.review_event', raise_exception=True)
def unreviewed(request, start=None, end=None):
    """ Lists events that are pending review for billing """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:unreviewed', args=(request.COOKIES.get('start'),
                                                                           request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:unreviewed', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:unreviewed', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    if not start and not end:
        today = datetime.date.today()
        start = today - datetime.timedelta(days=180)
        start = start.strftime('%Y-%m-%d')
        end = today + datetime.timedelta(days=180)
        end = end.strftime('%Y-%m-%d')

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    now = datetime.datetime.now(datetime.timezone.utc)
    events = BaseEvent.objects.filter(state__in=(State.CONFIRMED, State.HAPPENED))\
        .filter(datetime_end__lte=now).distinct()
    events, context = filter_events(request, context, events, start, end, prefetch_cc=True, sort='datetime_start')

    context['h2'] = "Pending billing review"
    context['events'] = events
    context['baseurl'] = reverse("events:unreviewed")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    # context['calurl'] = reverse('events:unreviewed-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', FakeExtendedField('datetime_start', verbose_name="Event Time"),
                       FakeField('lnl_contact', verbose_name='LNL Contact'), 'crew_chief',
                       FakeField('num_crew_needing_reports', sortable=True, verbose_name="Missing Reports"),
                       FakeField('service_categories', verbose_name="Services", sortable=False), FakeField('tasks')]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required
@permission_required('events.review_event', raise_exception=True)
def unreviewed_cal(request, start=None, end=None):
    """ Calendar view for events that are ready to be reviewed for billing """
    context = {'h2': "Pending billing review", 'listurl': reverse('events:unreviewed'),
               'bootcal_endpoint': reverse('cal:api-unreviewed')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)


@login_required
@permission_required('events.view_events', raise_exception=True)
def closed(request, start=None, end=None):
    """ Lists closed events """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:closed', args=(request.COOKIES.get('start'),
                                                                       request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:closed', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:closed', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    # No dates chosen means all of them (#1033: a hidden ten-year window hid everything before 2016).

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.filter(state__in=LOCKED)
    events, context = filter_events(request, context, events, start, end, prefetch_cc=True)

    context['h2'] = "Closed events"
    context['events'] = events
    context['baseurl'] = reverse("events:closed")
    context['takes_param_projection'] = True
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:closed-cal')
    context['cols'] = ['event_name', 'org', 'location', FakeExtendedField('datetime_start', verbose_name="Event Time"),
                       'crew_chief', FakeField('service_categories', verbose_name="Services", sortable=False)]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required
@permission_required('events.view_events', raise_exception=True)
def closed_cal(request, start=None, end=None):
    """ Calendar view for closed events """
    context = {'h2': "Closed events", 'listurl': reverse('events:closed'),
               'bootcal_endpoint': reverse('cal:api-closed')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)


@login_required
@permission_required('events.view_events', raise_exception=True)
def all(request, start=None, end=None):
    """ Lists all events """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:all', args=(request.COOKIES.get('start'),
                                                                    request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:all', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:all', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    # No dates chosen means all of them (#1033: a hidden ten-year window hid everything before 2016).

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.distinct()
    events, context = filter_events(request, context, events, start, end, prefetch_billing=True)

    context['h2'] = "All events"
    context['events'] = events
    context['baseurl'] = reverse("events:all")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:all-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', FakeField('state', verbose_name='Status'), FakeField('lnl_contact', verbose_name='LNL Contact'), 'crew_chief',
                       FakeExtendedField('datetime_start', verbose_name="Event Start"),
                       FakeExtendedField('datetime_end', verbose_name="Event End"),
                       FakeField('service_categories', verbose_name="Services", sortable=False)]
    if request.user.has_perm('events.approve_event'):
        context['cols'].append(FakeField('approval'))
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required()
@permission_required('events.view_events', raise_exception=True)
def all_cal(request, start=None, end=None):
    """ Calendar view for all events """
    context = {'h2': "All events", 'listurl': reverse('events:all'), 'bootcal_endpoint': reverse('cal:api-all')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)

@login_required
@permission_required('events.view_events', raise_exception=True)
def allfuture(request, start=None, end=None):
    """ Lists all future events """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:allfuture', args=(request.COOKIES.get('start'),
                                                                    request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:allfuture', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:allfuture', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    if not start and not end:
        start = datetime.date.today().strftime('%Y-%m-%d')
        end = (datetime.date.today() + datetime.timedelta(days=3652.5)).strftime('%Y-%m-%d')

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.distinct()
    events, context = filter_events(request, context, events, start, end, prefetch_billing=True, sort='datetime_start')

    context['h2'] = "Upcoming events"
    context['events'] = events
    context['baseurl'] = reverse("events:allfuture")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:all-future-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', FakeField('state', verbose_name='Status'), FakeField('lnl_contact', verbose_name='LNL Contact'), 'crew_chief',
                       FakeExtendedField('datetime_start', verbose_name="Event Start"),
                       FakeExtendedField('datetime_end', verbose_name="Event End"),
                       FakeField('service_categories', verbose_name="Services", sortable=False)]
    if request.user.has_perm('events.approve_event'):
        context['cols'].append(FakeField('approval'))
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response

@login_required()
@permission_required('events.view_events', raise_exception=True)
def allfuture_cal(request, start=None, end=None):
    """ Calendar view for all future events """
    context = {'h2': "Upcoming events", 'listurl': reverse('events:allfuture'), 'bootcal_endpoint': reverse('cal:api-all-future')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)


def public_facing(request):
    """
    Lists the Public events that have not yet ended. No login needed.
    """
    context = {}
    now = datetime.datetime.now(datetime.timezone.utc)
    events = public(BaseEvent.objects.filter(datetime_end__gte=now).exclude(state__in=LOCKED))
    events = events.order_by('datetime_start')
    events = events.select_related('location__building').prefetch_related('org') \
        .prefetch_related('occurrences', 'positions__role', 'positions__person',
                          'serviceinstance_set__service__category')
    context['h2'] = "Active events"
    context['events'] = events
    context['bootcal_endpoint'] = reverse('cal:api-public')

    return render(request, "events_public.html", context)


# ## ONE EVENT LIST
#
# Every list above is now a status of one list at /db/events/: ?status= picks
# which, ?from= and ?to= narrow the dates, ?view=calendar draws it as a
# calendar, and ?projection= and ?sort= work as before. All of it is in the
# address, so a view can be bookmarked and sent to someone. The old addresses
# (/db/events/incoming/2026-01-01/ and the rest) redirect to the same view.

#: status -> (list view, calendar view). The order is the order the views row
#: shows them in (data/navigation.py EVENT_VIEWS).
STATUSES = {
    'upcoming': (allfuture, allfuture_cal),
    'needs-chief': (findchief, findchief_cal),
    'expected': (prerequest, prerequest_cal),
    'requested': (prospective, prospective_cal),
    'accepted': (incoming, incoming_cal),
    'confirmed': (confirmed, confirmed_cal),
    'open': (openworkorders, openworkorders_cal),
    'pending-review': (unreviewed, unreviewed_cal),
    'closed': (closed, closed_cal),
    'all': (all, all_cal),
    'never-settled': (never_settled, never_settled_cal),
}

#: What three statuses were called before, in bookmarks and old emails.
RENAMED = {'pre-request': 'expected', 'prospective': 'requested', 'incoming': 'accepted'}

_DAY = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def events_url(status=None, **params):
    """ The address of the event list at a status, with any other filters. """
    if status:
        params = dict(params, status=status)
    query = urlencode({k: v for k, v in params.items() if v})
    return reverse('events:list') + ('?' + query if query else '')


def _day(value):
    """``value`` if it is a ``YYYY-MM-DD`` day, otherwise None."""
    return value if value and _DAY.match(value) else None


@login_required
def event_list(request):
    """
    The event list. A status the person may not open falls back to the first
    one they may, in the views row's order, so /db/events/ always lands
    somewhere useful.
    """
    from data.navigation import EVENT_VIEWS, _allowed
    status = RENAMED.get(request.GET.get('status'), request.GET.get('status'))
    allowed = [v.query['status'] for v in EVENT_VIEWS if _allowed(request.user, v.perm)]
    if status not in STATUSES or status not in allowed:
        if status in STATUSES:
            # Asked for by name and not theirs to see: say so, as the old page did.
            list_view, cal_view = STATUSES[status]
        elif allowed:
            status = allowed[0]
            list_view, cal_view = STATUSES[status]
        else:
            list_view, cal_view = STATUSES['upcoming']
    else:
        list_view, cal_view = STATUSES[status]
    start, end = _day(request.GET.get('from')), _day(request.GET.get('to'))
    # Dates live in the address now. The old lists also remembered them in a
    # cookie for ten minutes and quietly put them back, so clearing the dates
    # could not be done; that memory is not consulted here.
    request.COOKIES = {k: v for k, v in request.COOKIES.items() if k not in ('start', 'end')}
    view = cal_view if request.GET.get('view') == 'calendar' else list_view
    return view(request, start, end)


def old_list(status, calendar=False):
    """ An old list's address, sent on to the same view of the one list. """
    def redirect(request, start=None, end=None):
        """Send the old address on, keeping its dates and query."""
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


@login_required
@permission_required('events.view_events', raise_exception=True)
def calendar(request):
    """Everything on one calendar, and the addresses to see it in a calendar app. Posting makes new addresses, for when one
    got out."""
    prefs, _ = UserPreferences.objects.get_or_create(user=request.user)
    if not prefs.calendar_key or request.method == 'POST':
        prefs.calendar_key = secrets.token_urlsafe(32)
        prefs.save(update_fields=['calendar_key'])
        if request.method == 'POST':
            messages.success(request, "Your old addresses have stopped working. Add the new ones to your calendar app.")
            return HttpResponseRedirect(reverse('events:calendar'))
    decides = request.user.has_perm('events.approve_event')
    undecided = decides and bool(request.GET.get('undecided'))

    def address(which):
        return request.build_absolute_uri(reverse('cal:feed-personal', args=[request.user.pk, prefs.calendar_key, which]))
    feeds = [('My calls', address('calls')), ("What LNL is doing", address('members'))]
    feeds.append(('Office hours', address('hours')))
    if decides:
        feeds.append(('Everything, undecided and hidden events too', address('exec')))
    return render(request, 'calendar.html', {
        'feeds': feeds, 'decides': decides, 'undecided': undecided, 'hours': bool(request.GET.get('hours')),
        'endpoint': reverse('cal:api-everything') + '?' + urlencode(
            [(name, 1) for name in ('undecided', 'hours') if request.GET.get(name)])})
