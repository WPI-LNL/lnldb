"""The "My" pages (``/my/...``): a person's own events, clients, crew chief reports, hours, office hours and the
client's post-event survey.

Crew chief pages here check that the person leads the event (``crew.chief_event``) rather than a permission, so a
chief can do these things for their own events only.
"""
from __future__ import unicode_literals
import datetime
import logging
from itertools import chain

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Prefetch
from django.db.models.aggregates import Sum
from django.forms.models import inlineformset_factory, modelformset_factory
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render, redirect
from django.urls.base import reverse
from django.utils import timezone
from django.template import loader

from data.forms import LinesModelFormSet
from emails.generators import generate_selfservice_notice_email
from events.forms import (EditHoursForm, HoursFormSet, MKHoursForm,
                          SelfServiceOrgRequestForm, SurveyForm, OfficeHoursForm)
from events import office_hours as officehours, reports, surveys, terms
from events.crew import chief_event, chiefs_of
from events.models import CCReport, BaseEvent, Event, Hours, OfficeHour, with_bills
from events.states import OVER, State
from helpers.util import curry_class

logger = logging.getLogger(__name__)


@login_required
def mywo(request):
    """A client's workorders: the events of every client the person owns or is associated with, and the events
    they submitted themselves."""
    context = {}

    user = request.user
    orgs = user.orgusers.get_queryset()
    ic_orgs = user.orgowner.get_queryset()

    l = {}
    for org in chain(orgs, ic_orgs):
        l[org.name] = with_bills(BaseEvent.objects.filter(org=org))
    l["Submitted by Me"] = with_bills(BaseEvent.objects.filter(submitted_by=user))

    context['events'] = l
    owned = ic_orgs.values_list('name', flat=True)
    assoc = orgs.values_list('name', flat=True)
    context['owned'] = list(set(list(owned) + list(assoc)))
    return render(request, 'mywo.html', context)


@login_required
def myorgs(request):
    """The clients the person owns and the ones they are associated with."""
    context = {}

    user = request.user
    context['ownedorgs'] = user.orgowner.get_queryset()
    context['memberorgs'] = user.orgusers.exclude(user_in_charge=user)

    return render(request, 'myorgs.html', context)


@login_required
def myorgform(request):
    """Ask for a new client to be set up. The request is emailed to LNL; nothing is saved."""
    context = {'msg': "Client request",
               'extra_text': 'Note: The information being requested here is not your personal information.'
                             ' This information should relate to the client account that is being requested '
                             'and should only mirror your personal information if you are requesting that a '
                             'personal account be made.'}
    if request.method == "POST":
        form = SelfServiceOrgRequestForm(request.POST)
        if form.is_valid():
            email_context = {'client_name': form.cleaned_data['client_name'], 'email': form.cleaned_data['email'],
                             'address': form.cleaned_data['address'], 'phone': form.cleaned_data['phone'],
                             'user': request.user, 'submitted_ip': request.META['REMOTE_ADDR']}
            try:
                generate_selfservice_notice_email(email_context).send()
            except OSError:  # as every smtplib error is
                logger.exception("A client request could not be emailed")
                messages.error(request, "Your request couldn't be sent, so nobody has it yet. Try again in a few "
                                        "minutes.")
            else:
                return render(request, 'org.service.html', context)
    else:
        form = SelfServiceOrgRequestForm()
    context['formset'] = form
    return render(request, 'mycrispy.html', context)


@login_required
def myevents(request):
    """My events: what the person chiefed, the events of their clients, what they submitted, and their hours. Reports
    still owed come first, by the same rule as Home's, each with its one blue button; the rest of what they chiefed is a
    quiet list, a page at a time."""
    led = chiefs_of(request.user).select_related('event__location').order_by('-event__datetime_start')
    owed = {duty.event.pk for duty in reports.missing(person=request.user, event__state=State.HAPPENED) if duty.event}
    rest = Paginator([instance for instance in led if instance.event_id not in owed], 25)
    context = {'user': request.user, 'now': datetime.datetime.now(timezone.get_current_timezone()),
               'owed': [instance for instance in led if instance.event_id in owed],
               'led_count': len(led), 'led': rest.get_page(request.GET.get('page')),
               'did_cc_report': set(CCReport.objects.filter(crew_chief=request.user, draft=False).values_list('event', flat=True)),
               'orgs': request.user.all_orgs.prefetch_related(
                   Prefetch('events', queryset=with_bills(BaseEvent.objects.select_related('location')))),
               'submitted_events': with_bills(request.user.submitter.select_related('location')),
               'hours': request.user.hours.select_related('event__location', 'category', 'service__category')}

    context.update(request.user.hours.aggregate(totalhours=Sum('hours')))

    return render(request, 'myevents.html', context)


@login_required
def eventfiles(request, eventid):
    """Old address for an event's files; sends people to the Files part of the event page."""
    return redirect('/db/events/view/' + eventid + '/#files')


@login_required
def hours_list(request, eventid):
    """The hours recorded on an event the person chiefs."""
    context = {}
    user = request.user

    event = chief_event(user, eventid)
    if event is None:
        raise PermissionDenied("You aren't a crew chief of this event, or it's closed.")
    context['event'] = event
    # The one-person form only works for pre-2019 events; newer ones add hours on
    # the crew form, which takes one person as well as many (#582).
    context['single_add'] = isinstance(event, Event)

    hours = event.hours.all()
    context['hours'] = hours

    return render(request, 'myhours.html', context)


@login_required
def hours_mk(request, eventid):
    """Add one person's hours to a 2012 event you chief. 2019 events go to the bulk form."""
    context = {}

    user = request.user
    event = chief_event(user, eventid)
    if event is None:
        return HttpResponse("This event must not have been yours, or is closed")

    if not isinstance(event, Event):
        return HttpResponseRedirect(reverse("my:hours-bulk", args=(event.id,)))

    context['msg'] = "Hours for '%s'" % event.event_name
    if request.method == 'POST':
        formset = MKHoursForm(event, request.POST, typed_by=user)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse("my:hours-list", args=(event.id,)))
    else:
        formset = MKHoursForm(event)

    context['formset'] = formset

    return render(request, 'mycrispy.html', context)


@login_required
def hours_edit(request, eventid, userid):
    """Change one person's hours on an event you chief."""
    context = {}
    user = request.user
    event = chief_event(user, eventid)
    if event is None:
        raise PermissionDenied("You aren't a crew chief of this event, or it's closed.")

    # Someone with hours in two categories has two rows, so the link says which one (?row=).
    rows = Hours.objects.filter(event=event, user_id=userid)
    if 'row' in request.GET:
        rows = rows.filter(pk=request.GET['row']) if request.GET['row'].isdigit() else rows.none()
    if len(rows) > 1:
        return HttpResponseRedirect(reverse("my:hours-list", args=(event.id,)))
    hours = get_object_or_404(rows)
    u = get_object_or_404(get_user_model(), pk=userid)
    context['msg'] = "Hours for '%s' on '%s'" % (u, event.event_name)
    if request.method == 'POST':
        formset = EditHoursForm(request.POST, instance=hours)
        if formset.is_valid():
            hours.typed_by = user
            formset.save()
            return HttpResponseRedirect(reverse("my:hours-list", args=(event.id,)))
    else:
        formset = EditHoursForm(instance=hours)

    context['formset'] = formset

    return render(request, 'mycrispy.html', context)


@login_required
def hours_bulk(request, eventid):
    """Hours for many people at once, on an event you chief."""
    context = {}
    user = request.user
    event = chief_event(user, eventid)
    if event is None:
        raise PermissionDenied("You aren't a crew chief of this event, or it's closed.")
    context['msg'] = "Bulk hours entry"

    context['event'] = event

    mk_event_formset = inlineformset_factory(Event, Hours, formset=HoursFormSet, exclude=[])
    mk_event_formset.form = curry_class(MKHoursForm, event=event, typed_by=user)

    if request.method == 'POST':
        formset = mk_event_formset(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse("my:hours-list", args=(event.id,)))
    else:
        formset = mk_event_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_hours_bulk.html', context)


def _survey_notice(request, title, message, address):
    return render(request, 'default.html', {'title': title, 'message': message, 'link': 'mailto:' + address,
                                            'link_desc': address, 'NO_FOOT': True})


@login_required
def survey(request, eventid):
    """The post-event survey a client gets by email (``events/surveys.py``). Open once an event is over, closed or not,
    for 60 days, once per person, to the requester, the client's people and anyone with the emailed link."""
    event = get_object_or_404(BaseEvent, pk=eventid, state__in=OVER)
    if not surveys.may_answer(request.user, event, request.GET.get('key', '')):
        raise PermissionDenied
    already = ("You have already taken this survey", "If you believe that you are receiving this message in error, please "
               "contact us at ", "lnl-vp@wpi.edu")
    if surveys.has_answered(request.user, event):
        return _survey_notice(request, *already)
    if not surveys.is_open(event):
        return _survey_notice(request, "Sorry, this link has expired",
                              "Unfortunately the survey for this event is no longer available. If you would still like "
                              "to share your feedback with us, email ", "lnl@wpi.edu")
    form = SurveyForm(surveys.questions_for(event), request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            form.save(event, request.user)
        except IntegrityError:  # sent twice at once
            return _survey_notice(request, *already)
        return HttpResponseRedirect(reverse("my:survey-success"))
    return render(request, 'form_crispy_survey.html', {'form': form, 'event': event, 'CCSS': 'survey',
                                                       'NO_FOOT': True})


def survey_success(request):
    """ Displayed to the user after successfully completing a survey """
    template = loader.get_template('default.html')
    return HttpResponse(template.render({
        'title': "Thank you!",
        'message': "Your response has been recorded. If you have any further comments, feel free to email us at ",
        'link': "mailto:lnl@wpi.edu",
        'link_desc': "lnl@wpi.edu",
        'NO_FOOT': True,
        'EXIT_BTN': True
    }, request))


@login_required
@permission_required('events.manage_hours', raise_exception=True)
def office_hours(request):
    """Edit your own office hours for the term now, or between terms the next one (``events/office_hours.py``). The
    club's website and calendars show them, so they are for officers. With none set yet, they can be copied from the
    last term you had any in."""
    user, term = request.user, terms.term_now()
    context = {'msg': "Office hours", 'term': term}
    if term is None:
        return render(request, 'office_hours.html', context)

    hours = OfficeHour.objects.filter(officer=user, term=term)
    earlier = None if hours.exists() else officehours.earlier(user, term)
    hour_formset = modelformset_factory(OfficeHour, exclude=[], can_delete=True, form=OfficeHoursForm,
                                         formset=LinesModelFormSet)
    formset = hour_formset(queryset=hours)

    if request.method == 'POST' and 'copy' in request.POST:
        if earlier:
            copied = officehours.copy(user, earlier, term)
            messages.success(request, "Copied %d slot%s from %s. Change any that are different this term." % (
                copied, '' if copied == 1 else 's', earlier))
        return HttpResponseRedirect(reverse("my:office-hours"))
    if request.method == 'POST':
        formset = hour_formset(request.POST, queryset=hours)
        if formset.is_valid():
            for form in formset.forms:
                form.instance.officer, form.instance.term = user, term
            formset.save()
            return HttpResponseRedirect(reverse("accounts:detail", args=[user.id]))
    context.update(formset=formset, earlier=earlier, on_exec=hasattr(user, 'exec_position'))
    return render(request, 'office_hours.html', context)
