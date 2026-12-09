import json
import mimetypes
import os
import stat

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, HttpResponse, HttpResponseNotModified
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.http import http_date
from urllib.parse import quote_plus
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from django.views.static import was_modified_since
from fuzzywuzzy import fuzz, process
import reversion

from events import models as events_models
from emails.generators import EventEmailGenerator


def maintenance(request):
    """Display maintenance page"""
    context = {'title': 'Down for maintenance', 'noindex': True}
    return render(request, 'maintenance.html', context)


#: How many of each kind of result the search page lists.
SEARCH_LIMIT = 25


def _search_sections(user, q):
    """
    What one search finds, as ``[(title, kind, rows, more)]``, one section per
    kind of record, each only for someone who could open that record's page:
    the same check the page itself makes. ``more`` is how many matches were
    left off.
    """
    from django.contrib.auth import get_user_model
    from django.db.models import Q
    from meetings.models import Meeting

    sections = []
    words = q.split()

    def matching(qs, fields):
        for word in words:
            cond = Q()
            for f in fields:
                cond |= Q(**{f + '__icontains': word})
            qs = qs.filter(cond)
        return qs

    if user.has_perm('events.view_events'):
        events = matching(events_models.BaseEvent.objects.all(), ('event_name', 'description'))
        if not user.has_perm('events.view_hidden_event'):
            events = events.exclude(sensitive=True)
        if not user.has_perm('events.view_test_event'):
            events = events.exclude(test_event=True)
        events = events.select_related('location').distinct().order_by('-datetime_start')
        sections.append(('Events', 'event', list(events[:SEARCH_LIMIT]), max(events.count() - SEARCH_LIMIT, 0)))

    if user.has_perm('accounts.view_member') or user.has_perm('accounts.view_user'):
        people = matching(get_user_model().objects.all(),
                          ('first_name', 'last_name', 'nickname', 'username', 'email'))
        members = Q(groups__name__in=('Alumni', 'Active', 'Officer', 'Associate', 'Away', 'Inactive'))
        if not user.has_perm('accounts.view_user'):
            # Members may look each other up; anyone else's record needs View user.
            people = people.filter(members)
        elif not user.has_perm('accounts.view_member'):
            people = people.exclude(members)
        people = people.distinct().order_by('last_name', 'first_name')
        sections.append(('People', 'person', list(people[:SEARCH_LIMIT]), max(people.count() - SEARCH_LIMIT, 0)))

    if user.has_perm('events.view_org'):
        orgs = matching(events_models.Organization.objects.filter(archived=False),
                        ('name', 'shortname', 'exec_email')).order_by('name')
        sections.append(('Clients', 'client', list(orgs[:SEARCH_LIMIT]), max(orgs.count() - SEARCH_LIMIT, 0)))

    if user.has_perm('meetings.view_mtg_attendance'):
        meetings = matching(Meeting.objects.all(), ('meeting_type__name', 'agenda', 'minutes'))             .select_related('meeting_type').order_by('-datetime')
        sections.append(('Meetings', 'meeting', list(meetings[:SEARCH_LIMIT]),
                         max(meetings.count() - SEARCH_LIMIT, 0)))
    return sections


@login_required
def search(request):
    """
    Search events, people, clients and meetings at once, from the box in the
    top bar. Each kind of result is shown only to someone who could open it.
    """
    q = (request.GET.get('q') or request.POST.get('q') or '').strip()
    context = {'query': q, 'q': q}
    if len(q) >= 2:
        context['sections'] = _search_sections(request.user, q)
        context['found'] = sum(len(rows) + more for _, _, rows, more in context['sections'])
    elif q:
        context['msg'] = "Type at least two letters."
    return render(request, 'search.html', context)


def serve_file(request, att_file, forced_name=None):
    statobj = os.stat(att_file.path)
    if not was_modified_since(request.META.get('HTTP_IF_MODIFIED_SINCE'),
                              statobj.st_mtime):
        return HttpResponseNotModified()
    content_type, encoding = mimetypes.guess_type(att_file.path)
    content_type = content_type or 'application/octet-stream'
    response = FileResponse(att_file, content_type=content_type)
    response["Last-Modified"] = http_date(statobj.st_mtime)
    if stat.S_ISREG(statobj.st_mode):
        response["Content-Length"] = statobj.st_size
    if encoding:
        response["Content-Encoding"] = encoding
    name = forced_name or att_file.name
    name = name.split('/')[-1]
    response["Content-Disposition"] = 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % \
                                      (str(name).replace('"', ''), quote_plus(name))
    return response


@require_GET
def workorderwizard_load(request):
    """
    Endpoint the workorder wizard uses to load initial data.

    :returns: Dictionary of event locations, organizations, and user details; 401 status code if not authenticated
    """
    # Manually checking if user is authenticated rather than using @login_required
    # in order to return a 401 status that the workorder wizard understands so it can redirect the user to log in
    # instead of returning a 302 redirect to the login page, which wouldn't work because this view is called via AJAX
    if not request.user.is_authenticated:
        return HttpResponse('Unauthorized', status=401)

    response = {'locations': [], 'orgs': []}
    response['user'] = {'name': request.user.get_full_name(),
                        'email': request.user.email,
                        'phone': request.user.phone,
                        'address': request.user.addr}
    for loc in events_models.Location.objects.filter(show_in_wo_form=True):
        response['locations'].append({'id': loc.pk, 'name': loc.name, 'building': loc.building.name})
    for org in events_models.Organization.objects.filter(archived=False):
        data = {'id': org.pk,
                'name': org.name,
                'shortname': org.shortname,
                'owner': org.user_in_charge == request.user,
                'member': request.user in org.associated_users.all(),
                'delinquent': org.delinquent}
        if request.user.has_perm('events.view_org', org):
            data['email'] = org.exec_email
            data['phone'] = org.phone
            data['address'] = org.address
        response['orgs'].append(data)
    return HttpResponse(json.dumps(response))


@require_POST
@csrf_exempt
@transaction.atomic
def workorderwizard_submit(request):
    """
    Handles submission of workorder from workorder wizard.

    :returns: URL to event page on success; 422 status code if processing fails; 401 status code if unauthenticated
    """
    # Manually checking if user is authenticated rather than using @login_required
    # in order to return a 401 status that the workorder wizard understands so it can display a specific error message
    # instead of returning a 302 redirect to the login page, which wouldn't work because this view is called via AJAX
    if not request.user.is_authenticated:
        return HttpResponse('Unauthorized', status=401)

    # load JSON
    data = json.loads(request.body.decode('utf-8'))

    # check that all required fields are present
    mandatory_fields = ('org', 'event_name', 'location', 'start', 'end', 'setup_complete', 'services')
    if not all(key in data for key in mandatory_fields):
        return HttpResponse('Unprocessable Entity', status=422)

    reversion.set_comment('Event submitted using work order wizard')

    # create event object and populate fields
    event = events_models.Event2019()
    event.submitted_by = request.user
    event.submitted_ip = request.META.get('REMOTE_ADDR')
    event.contact = request.user
    event.event_name = data['event_name']
    if 'description' in data:
        event.description = data['description']
    try:
        event.location = events_models.Location.objects.filter(show_in_wo_form=True).get(pk=data['location'])
    except events_models.Location.DoesNotExist:
        return HttpResponse('Unprocessable Entity', status=422)
    event.datetime_setup_complete = parse_datetime(data['setup_complete'])
    event.datetime_start = parse_datetime(data['start'])
    event.datetime_end = parse_datetime(data['end'])
    try:
        org = events_models.Organization.objects.get(pk=data['org'])
    except events_models.Organization.DoesNotExist:
        return HttpResponse('Unprocessable Entity', status=422)
    event.billing_org = org

    # populate many-to-many fields
    event.save()
    event.org.add(org)
    
    # add services
    for service_data in data['services']:
        if 'id' not in service_data:
            return HttpResponse('Unprocessable Entity', status=422)
        try:
            service = events_models.Service.objects.filter(enabled_event2019=True).get(shortname=service_data['id'])
        except events_models.Service.DoesNotExist:
            return HttpResponse('Unprocessable Entity', status=422)
        service_instance = events_models.ServiceInstance()
        service_instance.service = service
        service_instance.event = event
        if 'detail' in service_data:
            service_instance.detail = service_data['detail']
        service_instance.save()

    # add extras
    for extra_data in data['extras']:
        if not all(key in extra_data for key in ('id', 'quantity')):
            return HttpResponse('Unprocessable Entity', status=422)
        try:
            extra = events_models.Extra.objects \
                .filter(disappear=False, services__in=event.serviceinstance_set.values_list('service', flat=True)) \
                .distinct().get(name=extra_data['id'])
        except events_models.Extra.DoesNotExist:
            return HttpResponse('Unprocessable Entity', status=422)
        extra_instance = events_models.ExtraInstance()
        extra_instance.extra = extra
        extra_instance.event = event
        extra_instance.quant = extra_data['quantity']
        extra_instance.save()

    # send confirmation email
    email_body = 'You have successfully submitted the following event.'
    bcc = [settings.EMAIL_TARGET_VP, settings.EMAIL_TARGET_HP] if event.has_projection else [settings.EMAIL_TARGET_VP]
    email = EventEmailGenerator(event=event, subject='New Event Submitted', to_emails=[request.user.email],
                                body=email_body, bcc=bcc)
    email.send()

    # If the user does not have permission to submit events on behalf of the selected organization,
    # send an email to the organization to alert them that the event was submitted
    # if not request.user.has_perm('events.create_org_event', org):
    #     email_body = ('The following event was submitted. You are receiving this email because the user who submitted '
    #                   'this event is not expressly authorized to submit events on behalf of {}. The organization owner '
    #                   'can update authorized users at {}.'.format(org.name,
    #                   request.scheme + '://' + request.get_host() + reverse('my:org-edit', args=(org.pk,))))
    #     email = EventEmailGenerator(event=event, subject='Event Submitted on behalf of {}'.format(org.name),
    #                                 to_emails=[org.exec_email], body=email_body, bcc=[settings.EMAIL_TARGET_W])
    #     email.send()

    # return response with the URL to the event detail page
    return HttpResponse(json.dumps({'event_url': reverse('events:detail', args=[event.pk])}))


@require_POST
@csrf_exempt
def workorderwizard_findprevious(request):
    """
    Checks for previous events submitted by a user in the last 18 months

    :returns: A previous event; 402 status code if nothing is found; 422 status code if processing fails; 401 status \
    code if unauthenticated
    """
    # Manually checking if user is authenticated rather than using @login_required
    # in order to return a 401 status that the workorder wizard understands so it can display a specific error message
    # instead of returning a 302 redirect to the login page, which wouldn't work because this view is called via AJAX
    if not request.user.is_authenticated:
        return HttpResponse('Unauthorized', status=401)

    # load JSON
    data = json.loads(request.body.decode('utf-8'))

    # check that all required fields are present
    mandatory_fields = ('org', 'event_name', 'location', 'start', 'end', 'setup_complete')
    if not all(key in data for key in mandatory_fields):
        return HttpResponse('Unprocessable Entity', status=422)

    # Search events that took place in the past 18 months for a match
    try:
        org = events_models.Organization.objects.get(pk=data['org'])
    except events_models.Organization.DoesNotExist:
        return HttpResponse('Unprocessable Entity', status=422)
    events_past_18_months = events_models.Event2019.objects.filter(
        org=org,
        test_event=False,
        datetime_start__gte=(timezone.now() - timezone.timedelta(days=548))
    )
    if not request.user.has_perm('events.list_org_events', org):
        events_past_18_months = events_past_18_months.exclude(approved=False)
    if not request.user.has_perm('events.list_org_hidden_events', org):
        events_past_18_months = events_past_18_months.exclude(sensitive=True)
    event_names = events_past_18_months.values_list('event_name', flat=True).distinct()
    name_closest_match = process.extractOne(data['event_name'], event_names, scorer=fuzz.ratio)
    if not name_closest_match or name_closest_match[1] < 80:
        # no match
        return HttpResponse(status=204)
    # match found
    closest_match = events_past_18_months.filter(event_name=name_closest_match[0]).order_by('-datetime_start').first()
    if (not closest_match.approved and not request.user.has_perm('events.view_events', closest_match)
            or closest_match.sensitive and not request.user.has_perm('events.view_hidden_event', closest_match)):
        # match blocked by lack of user permission
        return HttpResponse(status=204)

    # Prepare response
    services_data = []
    for service_instance in closest_match.serviceinstance_set.all():
        services_data.append({
            'id': service_instance.service.shortname,
            'detail': service_instance.detail
        })
    return HttpResponse(json.dumps({
        'event_name': closest_match.event_name,
        'location': closest_match.location.pk,
        'start': str(closest_match.datetime_start),
        'services': services_data
    }))


def err403(request, *args, **kwargs):
    context = {}
    return render(request, '403.html', context, status=403)


def err404(request, *args, **kwargs):
    context = {'status': '404', 'error_message': 'Not Found'}
    return render(request, '404.html', context, status=404)


def err500(request, *args, **kwargs):
    context = {}
    return render(request, '500.html', context, status=500)
