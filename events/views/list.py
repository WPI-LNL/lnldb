import datetime
import re

from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db.models import Count, F, Q
from django.forms.models import modelformset_factory
from django.http.response import HttpResponseRedirect
from django.views.generic.edit import DeleteView
from django.shortcuts import render
from django.urls.base import reverse
from django.utils.http import urlencode
from django.utils.timezone import make_aware

from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from events.models import BaseEvent, Category, Workshop, WorkshopDate
from events.forms import WorkshopForm, WorkshopDatesForm

DEFAULT_ENTRY_COUNT = 40
DATEFILTER_COOKIE_MAX_AGE = 600


class FakeField(object):
    """
    Means that there is some check for it in the template end or that the thing is a property instead of a field
    """

    def __init__(self, name, verbose_name=None, favicon=None, sortable=False):
        self.name = name
        if verbose_name is None:
            self.verbose_name = " ".join(re.split("[-_ ]", name)).capitalize()
        else:
            self.verbose_name = verbose_name
        self.sortable = sortable
        self.favicon = favicon


class FakeExtendedField(object):
    """
    Just a shim to make things clear, using getattr magic to make python think it's the original field
    Use it if you want to change something about a field
    """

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
    """ Puts field names into actual fields (even if they don't exist) """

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
    """ Generic date filtering """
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


# paginator helper

def paginate_helper(queryset, page, sort=None, count=DEFAULT_ENTRY_COUNT):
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
            # print "Won't sort.", e
            post_sort = queryset
    else:
        post_sort = queryset

    paginator = Paginator(post_sort, count)
    try:
        pag_qs = paginator.page(page)
    except PageNotAnInteger:
        # If page is not an integer, deliver first page.
        pag_qs = paginator.page(1)
    except EmptyPage:
        # If page is out of range (e.g. 9999), deliver last page of results.
        pag_qs = paginator.page(paginator.num_pages)

    return pag_qs


# currently this function is dead code
# def get_farback_date_range_plus_next_week(delta=180):
#     today = datetime.date.today()
#     end = today + datetime.timedelta(days=7)
#     end = end.strftime('%Y-%m-%d')
#     start = today - datetime.timedelta(days=delta)
#     start = start.strftime('%Y-%m-%d')
#     return start, end


def get_very_large_date_range():
    """ Helper function to return start and end that go very far into past and future """
    today = datetime.date.today()
    start = today - datetime.timedelta(days=3652.5)
    start = start.strftime('%Y-%m-%d')
    end = today + datetime.timedelta(days=3652.5)
    end = end.strftime('%Y-%m-%d')
    return start, end


def build_redirect(request, **kwargs):
    """ Add query string to URL """
    return HttpResponseRedirect(request.path + '?' + urlencode(kwargs))


def filter_events(request, context, events, start, end, prefetch_org=False, prefetch_cc=False, prefetch_billing=False,
                  hide_unapproved=False, event2019=False, sort='-datetime_start'):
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
    :param hide_unapproved: Boolean - If true, exclude events that have not been approved
    :param event2019: Boolean - If true, queryset only contains Event2019 objects
    :param sort: String - Default field to sort by (prepend "-" for reverse)
    :returns: Queryset of events and updated context dictionary
    """
    if not request.user.has_perm('events.view_hidden_event'):
        events = events.exclude(sensitive=True)
    if not request.user.has_perm('events.view_test_event'):
        events = events.exclude(test_event=True)
    if not request.user.has_perm('events.approve_event') and hide_unapproved:
        events = events.exclude(approved=False)
    if prefetch_billing or prefetch_cc:
        events = events.select_related('location__building').prefetch_related('org')\
            .prefetch_related('ccinstances__crew_chief')
    elif prefetch_org:
        events = events.prefetch_related('org')
    else:
        events = events.select_related('location__building').prefetch_related('org')
    if event2019:
        if request.GET.get('projection') == 'hide':
            events = events.exclude(
                Q(serviceinstance__service__category__name='Projection') &
                ~Q(serviceinstance__service__category__name__in=Category.objects.exclude(name='Projection')
                   .values_list('name', flat=True))
            )
        elif request.GET.get('projection') == 'only':
            events = events.filter(serviceinstance__service__category__name='Projection')
    else:
        if request.GET.get('projection') == 'hide':
            events = events.exclude(
                (Q(Event___projection__isnull=False, Event___lighting__isnull=True, Event___sound__isnull=True) |
                 Q(serviceinstance__service__category__name='Projection')) &
                ~Q(serviceinstance__service__category__name__in=Category.objects.exclude(name='Projection')
                   .values_list('name', flat=True))
            )
        elif request.GET.get('projection') == 'only':
            events = events.filter(Q(Event___projection__isnull=False) |
                                   Q(serviceinstance__service__category__name='Projection'))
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
    context['cols'] = map_fields(context['cols'])  # must use because there are strings
    response = render(request, 'events.html', context)

    if request.GET.get('projection') and request.GET['projection'] != request.COOKIES.get('projection'):
        response.set_cookie('projection', request.GET['projection'])
    if not time_range_unspecified and (start != request.COOKIES.get('start') or end != request.COOKIES.get('end')):
        response.set_cookie('start', start, max_age=DATEFILTER_COOKIE_MAX_AGE)
        response.set_cookie('end', end, max_age=DATEFILTER_COOKIE_MAX_AGE)
    return response

def set_projection_filter_cookie(request, response):
    if request.GET.get('projection') and request.GET['projection'] != request.COOKIES.get('projection'):
        response.set_cookie('projection', request.GET['projection'])
    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())
    return response

# ## EVENT VIEWS
@login_required
@permission_required('events.approve_event', raise_exception=True)
def prerequest(request, start=None, end=None):
    """ Lists all prerequest events (client hasn't reached out yet) """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:prerequest', args=(request.COOKIES.get('start'),
                                                                         request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:prerequest', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:prerequest', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    if not start and not end:
        today = datetime.date.today()
        start = today - datetime.timedelta(days=365.25)
        start = start.strftime('%Y-%m-%d')
        end = today + datetime.timedelta(days=365.25)
        end = end.strftime('%Y-%m-%d')

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.filter(event_status="Pre-Request").exclude(Q(closed=True) | Q(cancelled=True)).distinct()
    events, context = filter_events(request, context, events, start, end, sort='datetime_start')

    context['h2'] = "Pre-Requests"
    context['events'] = events
    context['baseurl'] = reverse("events:prerequest")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:prerequest-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', FakeField('lnl_contact', verbose_name='LNL Contact'),
                       'submitted_on', FakeExtendedField('datetime_start', verbose_name="Starts At"),
                       FakeField('short_services', verbose_name="Services", sortable=False)]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response

@login_required
@permission_required('events.approve_event', raise_exception=True)
def prerequest_cal(request, start=None, end=None):
    """ Calendar view of prerequests """
    context = {'h2': "Pre-Requests", 'listurl': reverse('events:prerequest'),
               'bootcal_endpoint': reverse('cal:api-prerequest')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)

@login_required
@permission_required('events.approve_event', raise_exception=True)
def prospective(request, start=None, end=None):
    """ Lists all prospective events (not yet accepted) """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:prospective', args=(request.COOKIES.get('start'),
                                                                         request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:prospective', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:prospective', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    if not start and not end:
        today = datetime.date.today()
        start = today - datetime.timedelta(days=365.25)
        start = start.strftime('%Y-%m-%d')
        end = today + datetime.timedelta(days=365.25)
        end = end.strftime('%Y-%m-%d')

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.filter(event_status="Prospective").exclude(Q(closed=True) | Q(cancelled=True)).distinct()
    events, context = filter_events(request, context, events, start, end, sort='datetime_start')

    context['h2'] = "Prospective Events"
    context['events'] = events
    context['baseurl'] = reverse("events:prospective")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:prospective-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', FakeField('lnl_contact', verbose_name='LNL Contact'),
                       'crew_chief', FakeExtendedField('datetime_start', verbose_name="Starts At"),
                       FakeExtendedField('datetime_end', verbose_name="Ends At"),
                       FakeField('short_services', verbose_name="Services", sortable=False), FakeField('approval')]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response

@login_required
@permission_required('events.approve_event', raise_exception=True)
def prospective_cal(request, start=None, end=None):
    """ Calendar view of prospective events """
    context = {'h2': "Prospective Events", 'listurl': reverse('events:prospective'),
               'bootcal_endpoint': reverse('cal:api-prospective')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)

@login_required
@permission_required('events.view_events', raise_exception=True)
def incoming(request, start=None, end=None):
    """ Lists all incoming events (accepted, but client has not confirmed yet) """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:incoming', args=(request.COOKIES.get('start'),
                                                                         request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:incoming', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:incoming', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    if not start and not end:
        today = datetime.date.today()
        start = today - datetime.timedelta(days=365.25)
        start = start.strftime('%Y-%m-%d')
        end = today + datetime.timedelta(days=365.25)
        end = end.strftime('%Y-%m-%d')

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.filter(event_status="Incoming").exclude(Q(closed=True) | Q(cancelled=True)).distinct()
    events, context = filter_events(request, context, events, start, end, sort='datetime_start')

    context['h2'] = "Incoming Events"
    context['events'] = events
    context['baseurl'] = reverse("events:incoming")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:incoming-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', FakeField('lnl_contact', verbose_name='LNL Contact'),
                       'crew_chief', FakeExtendedField('datetime_start', verbose_name="Starts At"),
                       FakeExtendedField('datetime_end', verbose_name="Ends At"),
                       FakeField('short_services', verbose_name="Services", sortable=False), FakeField('approval')]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response

@login_required
@permission_required('events.view_events', raise_exception=True)
def incoming_cal(request, start=None, end=None):
    """ Calendar view of incoming events """
    context = {'h2': "Incoming Events", 'listurl': reverse('events:incoming'),
               'bootcal_endpoint': reverse('cal:api-incoming')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)

@login_required
@permission_required('events.view_events', raise_exception=True)
def confirmed(request, start=None, end=None):
    """ Lists all confirmed events (client has confirmed the quote) """
    context = {}

    if not start and request.COOKIES.get('start'):
        if not end and request.COOKIES.get('end'):
            return HttpResponseRedirect(reverse('events:confirmed', args=(request.COOKIES.get('start'),
                                                                         request.COOKIES.get('end'))))
        else:
            return HttpResponseRedirect(reverse('events:confirmed', args=(request.COOKIES.get('start'), end)))
    elif not end and request.COOKIES.get('end'):
        return HttpResponseRedirect(reverse('events:confirmed', args=(start, request.COOKIES.get('end'))))
    time_range_unspecified = not start and not end
    if not start and not end:
        today = datetime.date.today()
        start = today - datetime.timedelta(days=365.25)
        start = start.strftime('%Y-%m-%d')
        end = today + datetime.timedelta(days=365.25)
        end = end.strftime('%Y-%m-%d')

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.filter(event_status="Confirmed").exclude(Q(closed=True) | Q(cancelled=True)).distinct()
    events, context = filter_events(request, context, events, start, end, sort='datetime_start')

    context['h2'] = "Confirmed Events"
    context['events'] = events
    context['baseurl'] = reverse("events:confirmed")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:confirmed-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', FakeField('lnl_contact', verbose_name='LNL Contact'),
                       'crew_chief', FakeExtendedField('datetime_start', verbose_name="Starts At"),
                       FakeExtendedField('datetime_end', verbose_name="Ends At"),
                       FakeField('short_services', verbose_name="Services", sortable=False)]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response

@login_required
@permission_required('events.view_events', raise_exception=True)
def confirmed_cal(request, start=None, end=None):
    """ Calendar view of confirmed events """
    context = {'h2': "Confirmed Events", 'listurl': reverse('events:confirmed'),
               'bootcal_endpoint': reverse('cal:api-confirmed')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)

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
    if not start and not end:
        start, end = get_very_large_date_range()

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.filter(approved=True, closed=False, cancelled=False).distinct()
    events, context = filter_events(request, context, events, start, end, prefetch_billing=True, sort='datetime_start')

    context['h2'] = "Open Events"
    context['events'] = events
    context['baseurl'] = reverse("events:open")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:open-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', 'crew_chief', FakeField('lnl_contact', verbose_name='LNL Contact'),
                       FakeExtendedField('datetime_start', verbose_name="Starting At"),
                       FakeField('short_services', verbose_name="Services", sortable=False), FakeField('tasks')]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required
@permission_required('events.view_events', raise_exception=True)
def openworkorders_cal(request, start=None, end=None):
    """ Calendar view for open events """
    context = {'h2': "Open Events", 'listurl': reverse('events:open'), 'bootcal_endpoint': reverse('cal:api-open')}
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

    events = BaseEvent.objects.filter(Q(event_status="Incoming") | Q(event_status="Confirmed")).exclude(Q(closed=True) | Q(cancelled=True))\
        .annotate(num_ccs=Count('ccinstances'))\
        .filter(Q(Event___ccs_needed__gt=F('num_ccs')) |
                Q(num_ccs__lt=Count('serviceinstance__service__category', distinct=True))).distinct()

    events, context = filter_events(request, context, events, start, end, prefetch_cc=True, sort='datetime_start')

    context['h2'] = "Needs a Crew Chief"
    context['takes_param_projection'] = True
    context['events'] = events
    context['baseurl'] = reverse("events:findchief")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:findchief-cal')
    context['cols'] = ['event_name', 'org', 'location', 'event_status', FakeField('lnl_contact', verbose_name='LNL Contact'),
                       'crew_chief', FakeExtendedField('datetime_start', verbose_name="Starts At"),
                       FakeExtendedField('datetime_end', verbose_name="Ends At"),
                       'num_ccs', FakeField('eventcount', verbose_name="# Services"),
                       FakeField('short_services', verbose_name="Services", sortable=False),FakeField('approval')]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required
@permission_required('events.view_events', raise_exception=True)
def findchief_cal(request, start=None, end=None):
    """ Calendar view for events that need crew chiefs """
    context = {'h2': "Needs a Crew Chief", 'listurl': reverse('events:findchief'),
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
    events = BaseEvent.objects.filter(approved=True, closed=False, cancelled=False).filter(reviewed=False)\
        .filter(datetime_end__lte=now).distinct()
    events, context = filter_events(request, context, events, start, end, prefetch_cc=True, sort='datetime_start')

    context['h2'] = "Events Pending Billing Review"
    context['events'] = events
    context['baseurl'] = reverse("events:unreviewed")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    # context['calurl'] = reverse('events:unreviewed-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', FakeExtendedField('datetime_start', verbose_name="Event Time"),
                       FakeField('lnl_contact', verbose_name='LNL Contact'), 'crew_chief',
                       FakeField('num_crew_needing_reports', sortable=True, verbose_name="Missing Reports"),
                       FakeField('short_services', verbose_name="Services", sortable=False), FakeField('tasks')]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required
@permission_required('events.review_event', raise_exception=True)
def unreviewed_cal(request, start=None, end=None):
    """ Calendar view for events that are ready to be reviewed for billing """
    context = {'h2': "Events Pending Billing Review", 'listurl': reverse('events:unreviewed'),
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
    if not start and not end:
        start, end = get_very_large_date_range()

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.filter(closed=True)
    events, context = filter_events(request, context, events, start, end, prefetch_cc=True)

    context['h2'] = "Closed Events"
    context['events'] = events
    context['baseurl'] = reverse("events:closed")
    context['takes_param_projection'] = True
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:closed-cal')
    context['cols'] = ['event_name', 'org', 'location', FakeExtendedField('datetime_start', verbose_name="Event Time"),
                       'crew_chief', FakeField('short_services', verbose_name="Services", sortable=False)]
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required
@permission_required('events.view_events', raise_exception=True)
def closed_cal(request, start=None, end=None):
    """ Calendar view for closed events """
    context = {'h2': "Closed Events", 'listurl': reverse('events:closed'),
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
    if not start and not end:
        start, end = get_very_large_date_range()

    if (not request.GET.get('projection') and request.COOKIES.get('projection')
            and request.COOKIES['projection'] != 'show'):
        return build_redirect(request, projection=request.COOKIES['projection'], **request.GET.dict())

    events = BaseEvent.objects.distinct()
    events, context = filter_events(request, context, events, start, end, prefetch_billing=True, hide_unapproved=True)

    context['h2'] = "All Events"
    context['events'] = events
    context['baseurl'] = reverse("events:all")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:all-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', 'event_status', FakeField('lnl_contact', verbose_name='LNL Contact'), 'crew_chief',
                       FakeExtendedField('datetime_start', verbose_name="Event Start"),
                       FakeExtendedField('datetime_end', verbose_name="Event End"),
                       FakeField('short_services', verbose_name="Services", sortable=False)]
    if request.user.has_perm('events.approve_event'):
        context['cols'].append(FakeField('approval'))
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response


@login_required()
@permission_required('events.view_events', raise_exception=True)
def all_cal(request, start=None, end=None):
    """ Calendar view for all events """
    context = {'h2': "All Events", 'listurl': reverse('events:all'), 'bootcal_endpoint': reverse('cal:api-all')}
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
    events, context = filter_events(request, context, events, start, end, prefetch_billing=True, hide_unapproved=True, sort='datetime_start')

    context['h2'] = "Upcoming Events"
    context['events'] = events
    context['baseurl'] = reverse("events:allfuture")
    context['pdfurl_workorders'] = reverse('events:pdf-multi')
    context['pdfurl_bills'] = reverse('events:bill-pdf-multi')
    context['calurl'] = reverse('events:all-future-cal')
    context['takes_param_projection'] = True
    context['cols'] = ['event_name', 'org', 'location', 'event_status', FakeField('lnl_contact', verbose_name='LNL Contact'), 'crew_chief',
                       FakeExtendedField('datetime_start', verbose_name="Event Start"),
                       FakeExtendedField('datetime_end', verbose_name="Event End"),
                       FakeField('short_services', verbose_name="Services", sortable=False)]
    if request.user.has_perm('events.approve_event'):
        context['cols'].append(FakeField('approval'))
    response = generate_response(request, context, start, end, time_range_unspecified)
    return response

@login_required()
@permission_required('events.view_events', raise_exception=True)
def allfuture_cal(request, start=None, end=None):
    """ Calendar view for all future events """
    context = {'h2': "Upcoming Events", 'listurl': reverse('events:allfuture'), 'bootcal_endpoint': reverse('cal:api-all-future')}
    response = render(request, 'events_cal.html', context)
    return set_projection_filter_cookie(request, response)


def public_facing(request):
    """
    Lists events that have been approved, have not yet ended, and can otherwise be viewed by anyone (i.e. no sensitive
    or test events)
    """
    context = {}
    now = datetime.datetime.now(datetime.timezone.utc)
    events = BaseEvent.objects.filter(approved=True, closed=False, cancelled=False, test_event=False, sensitive=False) \
        .filter(datetime_end__gte=now)
    events = events.order_by('datetime_start')
    events = events.select_related('location__building').prefetch_related('org') \
        .prefetch_related('ccinstances__crew_chief')
    context['h2'] = "Active Events"
    context['events'] = events
    context['bootcal_endpoint'] = reverse('cal:api-public')

    return render(request, "events_public.html", context)


@login_required
@permission_required('events.edit_workshops', raise_exception=True)
def new_workshop(request):
    """ Form to add a new workshop series """
    context = {'msg': "Create Workshop"}
    if request.method == 'POST':
        form = WorkshopForm(request.POST)
        if form.is_valid():
            form.save()
            return HttpResponseRedirect(reverse('events:workshops:list'))
    else:
        form = WorkshopForm()
    context['form'] = form
    return render(request, 'form_crispy.html', context)


@login_required
@permission_required('events.edit_workshops', raise_exception=True)
def edit_workshop(request, pk):
    """ Form to edit the details for a workshop series """
    context = {'msg': "Edit Workshop"}
    workshop = Workshop.objects.get(pk=pk)
    if request.method == 'POST':
        form = WorkshopForm(request.POST)
        if form.is_valid():
            workshop.name = request.POST['name']
            workshop.instructors = request.POST['instructors']
            workshop.description = request.POST['description']
            workshop.location = request.POST['location']
            workshop.notes = request.POST['notes']
            workshop.save()
            return HttpResponseRedirect(reverse("events:workshops:list"))
    else:
        form = WorkshopForm(instance=workshop)
        context['form'] = form
    return render(request, 'form_crispy.html', context)


@login_required
@permission_required('events.edit_workshops', raise_exception=True)
def workshop_dates(request, pk):
    """ Form to add / edit sessions (dates) for a workshop series """
    context = {}
    workshop = Workshop.objects.get(pk=pk)
    dates = WorkshopDate.objects.filter(workshop=workshop)
    dates_formset = modelformset_factory(WorkshopDate, exclude=['workshop'], extra=3, can_delete=True,
                                         form=WorkshopDatesForm)
    formset = dates_formset(queryset=dates)

    if request.method == 'POST':
        formset = dates_formset(request.POST)
        if formset.is_valid():
            for form in formset.forms:
                form.instance.workshop = workshop
            formset.save()
            return HttpResponseRedirect(reverse("events:workshops:list"))
    context['formset'] = formset
    context['msg'] = "Workshop Dates for \"" + workshop.name + "\""
    return render(request, 'formset_workshop_dates.html', context)


@login_required
@permission_required('events.edit_workshops', raise_exception=True)
def workshops_list(request):
    """ List all workshop series """
    workshops = Workshop.objects.all()
    return render(request, 'workshops_list.html', {'workshops': workshops})


class DeleteWorkshop(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, DeleteView):
    """ Delete a series of workshops """
    model = Workshop
    template_name = "form_delete_cbv.html"
    msg = "Delete Workshop"
    perms = 'events.edit_workshops'

    def get_success_url(self):
        return reverse('events:workshops:list')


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
    'pre-request': (prerequest, prerequest_cal),
    'prospective': (prospective, prospective_cal),
    'incoming': (incoming, incoming_cal),
    'confirmed': (confirmed, confirmed_cal),
    'open': (openworkorders, openworkorders_cal),
    'pending-review': (unreviewed, unreviewed_cal),
    'closed': (closed, closed_cal),
    'all': (all, all_cal),
}

_DAY = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def events_url(status=None, **params):
    """ The address of the event list at a status, with any other filters. """
    if status:
        params = dict(params, status=status)
    query = urlencode({k: v for k, v in params.items() if v})
    return reverse('events:list') + ('?' + query if query else '')


def _day(value):
    return value if value and _DAY.match(value) else None


@login_required
def event_list(request):
    """
    The event list. A status the person may not open falls back to the first
    one they may, in the views row's order, so /db/events/ always lands
    somewhere useful.
    """
    from data.navigation import EVENT_VIEWS, _allowed
    status = request.GET.get('status')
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
