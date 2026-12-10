"""The "My" pages (``/my/...``): a person's own events, clients, crew chief reports, hours, office hours and the
client's post-event survey.

Crew chief pages here check that the person chiefs the event (``user.ccinstances``) rather than a permission, so a
chief can do these things for their own events only.
"""
from __future__ import unicode_literals
import datetime
from itertools import chain

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models.aggregates import Sum
from django.forms.models import inlineformset_factory, modelformset_factory
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render, redirect
from django.urls.base import reverse
from django.utils import timezone
from django.views.generic import CreateView
from django.template import loader

from emails.generators import generate_selfservice_notice_email
from events.forms import (EditHoursForm, InternalReportForm, MKHoursForm,
                          SelfServiceOrgRequestForm, PostEventSurveyForm, OfficeHoursForm)
from events.models import CCReport, BaseEvent, Event, Hours, PostEventSurvey, OfficeHour
from helpers.mixins import LoginRequiredMixin
from helpers.revision import set_revision_comment
from helpers.util import curry_class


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
        l[org.name] = BaseEvent.objects.filter(org=org)
    l["Submitted by Me"] = BaseEvent.objects.filter(submitted_by=user)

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
    context['memberorgs'] = user.orgusers.get_queryset()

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
            email = generate_selfservice_notice_email(email_context)
            email.send()
            return render(request, 'org.service.html', context)
    else:
        form = SelfServiceOrgRequestForm()
    context['formset'] = form
    return render(request, 'mycrispy.html', context)


@login_required
def myevents(request):
    """My events: what the person chiefed, the events of their clients, what they submitted, and their hours."""
    context = {'user': request.user, 'now': datetime.datetime.now(timezone.get_current_timezone()),
               'ccinstances': request.user.ccinstances.select_related('event__location')
                                         .order_by('-event__datetime_start'),
               'did_cc_report': request.user.ccinstances.filter(event__ccreport__crew_chief=request.user.pk).all(),
               'orgs': request.user.all_orgs.prefetch_related('events__location'),
               'submitted_events': request.user.submitter.select_related('location').all(),
               'hours': request.user.hours.select_related('event__location').all()}

    context.update(request.user.hours.aggregate(totalhours=Sum('hours')))

    return render(request, 'myevents.html', context)


@login_required
def eventfiles(request, eventid):
    """Old address for an event's files; sends people to the Files part of the event page."""
    return redirect('/db/events/view/' + eventid + '/#files')


@login_required
def ccreport(request, eventid):
    """Write or edit your crew chief report for an event you chief. One report per chief and event."""
    context = {}

    user = request.user

    uevent = user.ccinstances.filter(event__pk=eventid)
    if not uevent:
        return HttpResponse("This event must not have been yours, or is closed")

    event = uevent[0].event

    x = event.ccinstances.filter(crew_chief=user)
    context['msg'] = "Crew Chief Report for '<em>%s</em>' (%s)" % (event, ",".join([str(i.category) for i in x]))

    # Edit the chief's existing report if there is one.
    try:
        report = CCReport.objects.get(event=event, crew_chief=user)
    except CCReport.DoesNotExist:
        report = None

    if request.method == 'POST':
        formset = InternalReportForm(data=request.POST, event=event, request_user=user, instance=report)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse("my:events"))
        else:
            context['formset'] = formset

    else:
        formset = InternalReportForm(event=event, request_user=user, instance=report)

        context['formset'] = formset

    return render(request, 'mycrispy.html', context)


@login_required
def hours_list(request, eventid):
    """The hours recorded on an event the person chiefs."""
    context = {}
    user = request.user

    event = user.ccinstances.filter(event__pk=eventid)

    if not event:
        return HttpResponse("You must not have cc'd this event, or it's closed")
    event = event[0].event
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
    uevent = user.ccinstances.filter(event__pk=eventid)

    if not uevent:
        return HttpResponse("This event must not have been yours, or is closed")

    event = uevent[0].event

    if not isinstance(event, Event):
        return HttpResponseRedirect(reverse("my:hours-bulk", args=(event.id,)))

    context['msg'] = "Hours for '%s'" % event.event_name
    if request.method == 'POST':
        formset = MKHoursForm(event, request.POST)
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
    uevent = user.ccinstances.filter(event__pk=eventid)

    if not uevent:
        return HttpResponse("You must not have cc'd this event, or it's closed")

    event = uevent[0].event

    hours = get_object_or_404(Hours, event=event, user_id=userid)
    u = get_object_or_404(get_user_model(), pk=userid)
    context['msg'] = "Hours for '%s' on '%s'" % (u, event.event_name)
    if request.method == 'POST':
        formset = EditHoursForm(request.POST, instance=hours)
        if formset.is_valid():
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
    uevent = user.ccinstances.filter(event__pk=eventid)

    if not uevent:
        return HttpResponse("You must not have cc'd this event, or it's closed")

    event = uevent[0].event
    context['msg'] = "Bulk hours entry"

    context['event'] = event

    mk_event_formset = inlineformset_factory(Event, Hours, extra=3, exclude=[])
    mk_event_formset.form = curry_class(MKHoursForm, event=event)

    if request.method == 'POST':
        formset = mk_event_formset(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse("my:hours-list", args=(event.id,)))
    else:
        formset = mk_event_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_hours_bulk.html', context)


class PostEventSurveyCreate(LoginRequiredMixin, CreateView):
    """The post-event survey a client gets by email. Open for an approved, finished, unclosed event, for 60 days
    after it ends, once per person. Taking it adds the person to the client when the event has only one."""
    model = PostEventSurvey
    form_class = PostEventSurveyForm
    template_name = 'form_crispy_survey.html'

    def get_form_kwargs(self):
        kwargs = super(PostEventSurveyCreate, self).get_form_kwargs()
        now = timezone.now()
        kwargs['event'] = get_object_or_404(
            BaseEvent.objects.exclude(closed=True).filter(approved=True, datetime_end__lt=now),
            pk=self.kwargs['eventid']
        )
        return kwargs

    def get_context_data(self, **kwargs):
        context = super(PostEventSurveyCreate, self).get_context_data(**kwargs)
        now = timezone.now()
        context['CCSS'] = 'survey'
        context['NO_FOOT'] = True
        context['event'] = get_object_or_404(
            BaseEvent.objects.exclude(closed=True).filter(approved=True, datetime_end__lt=now),
            pk=self.kwargs['eventid']
        )
        return context

    def dispatch(self, request, *args, **kwargs):
        if PostEventSurvey.objects.filter(event__id=kwargs['eventid'], person=request.user).exists():
            template = loader.get_template('default.html')
            return HttpResponse(template.render({
                'title': "You have already taken this survey",
                'message': "If you believe that you are receiving this message in error, please ",
                'link': "mailto:lnl-vp@wpi.edu",
                'link_desc': "contact us",
                'NO_FOOT': True
            }, request))
        event = get_object_or_404(
            BaseEvent.objects.exclude(closed=True).filter(approved=True, datetime_end__lt=timezone.now()),
            pk=kwargs['eventid']
        )
        if event.datetime_end <= (timezone.now() - timezone.timedelta(days=60)):
            template = loader.get_template('default.html')
            return HttpResponse(template.render({
                'title': "Sorry, this link has expired",
                'message': "Unfortunately the survey for this event is no longer available. If you would still like to "
                           "share your feedback with us, email ",
                'link': "mailto:lnl@wpi.edu",
                'link_desc': "lnl@wpi.edu",
                'NO_FOOT': True
            }, request))
        return super(PostEventSurveyCreate, self).dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        obj = form.save(commit=False)
        obj.person = self.request.user
        result = super(PostEventSurveyCreate, self).form_valid(form)
        # Automatically add the survey-taker to the client (if the event has only one client)
        if obj.event.org.count() == 1 and obj.person not in obj.event.org.get().associated_users.all():
            set_revision_comment('Took post-event survey for {}. User automatically added to client.'.format(
                self.object.event.event_name), None)
            obj.event.org.get().associated_users.add(obj.person)
        return result

    def get_success_url(self):
        return reverse("my:survey-success")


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
def office_hours(request):
    """Edit your own office hours slots."""
    context = {}
    user = request.user

    context['msg'] = "Office hours"

    hours = OfficeHour.objects.filter(officer=user)

    hour_formset = modelformset_factory(OfficeHour, exclude=[], extra=2, can_delete=True, form=OfficeHoursForm)
    formset = hour_formset(queryset=hours)

    if request.method == 'POST':
        formset = hour_formset(request.POST)
        if formset.is_valid():
            for form in formset.forms:
                form.instance.officer = user
            formset.save()
            return HttpResponseRedirect(reverse("accounts:detail", args=[user.id]))
    context['formset'] = formset

    return render(request, 'formset_generic.html', context)
