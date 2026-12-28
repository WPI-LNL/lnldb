"""The "My" pages (``/my/...``): a person's own requests, events, clients, the hours of events they chief, office
hours and the client's post-event survey. Their crew chief reports are in ``reports.py`` and their calls in ``crew.py``.

Crew chief pages here check that the person is a crew chief of the event (``crew.chief_event``) rather than a permission, so a
chief can do these things for their own events only.
"""
import logging

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Prefetch, Q
from django.db.models.aggregates import Sum
from django.forms.models import modelformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render, redirect
from django.urls.base import reverse

from data.forms import LinesModelFormSet
from data.models import ClubDetails
from emails.generators import generate_selfservice_notice_email
from events.forms import EditHoursForm, MKHoursForm, OfficeHoursForm, SelfServiceOrgRequestForm, SurveyForm
from events import office_hours as officehours, reports, surveys, terms
from events.crew import chief_event, chiefs_of
from events.models import CCReport, BaseEvent, Event, EventGroup, Hours, OfficeHour, with_bills
from events.states import OVER, State
from events.tell import link_to, tell_exec
from events.visibility import can_view
from events.views.flow import hours_bulk_page
from helpers.revision import set_revision_comment
from helpers.util import row_id

logger = logging.getLogger(__name__)


def _led_by(user, eventid):
    """The event, for one of its crew chiefs (``crew.chief_event``). Refuses (403) everyone else."""
    event = chief_event(user, eventid)
    if event is None:
        raise PermissionDenied("You aren't a crew chief of this event.")
    return event


@login_required
def my_requests(request):
    """A client's requests: the events of every client the person owns or is associated with, and the events
    they asked for or entered themselves. The latest come first, a page at a time over all of them, and each page sorts
    its own under the client's name. With more than one page, a client with nothing on this one is left out."""
    user = request.user
    clients = [*user.orgusers.all(), *user.orgowner.all()]
    events = {org.name: [] for org in clients}
    mine = events["Requested or entered by me"] = []
    # By key, since an event with two of their clients would come twice
    theirs = BaseEvent.objects.filter(Q(org__in=clients) | _asked_or_entered(user)).values('pk')
    page = Paginator(with_bills(BaseEvent.objects.filter(pk__in=theirs)).select_related('location')
                     .prefetch_related('org').order_by('-datetime_start', '-pk'), 50).get_page(request.GET.get('page'))
    entered = user.is_lnl
    for event in page:
        for org in event.org.all():
            if org.name in events:
                events[org.name].append(event)
        if event.contact_id == user.pk or (entered and event.submitted_by_id == user.pk):
            mine.append(event)
    if page.has_other_pages():
        events = {name: rows for name, rows in events.items() if rows}
    return render(request, 'my_requests.html', {'events': events, 'page': page})


def _asked_or_entered(user):
    """Which events someone asked for or entered themselves, for My requests and My events, which list the same ones.
    Entering one counts only while they are a member (``perms.EventCreatorPermLogic``)."""
    return Q(submitted_by=user) | Q(contact=user) if user.is_lnl else Q(contact=user)


@login_required
def myorgs(request):
    """The clients the person owns and the ones they are associated with."""
    user = request.user
    return render(request, 'myorgs.html', {'ownedorgs': user.orgowner.all(),
                                           'memberorgs': user.orgusers.exclude(user_in_charge=user)})


@login_required
def myorgform(request):
    """Ask for a new client to be set up. The request is emailed to LNL; nothing is saved."""
    context = {'msg': "Request an organization", 'what': "The request", 'not_yet': "sent",
               'intro': "This is the organization's information, not yours, unless you're asking for a personal "
                             "account.",
               'back_url': reverse('my:orgs'), 'back_label': "My organizations"}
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
    """My events: what the person chiefed, the events of their clients, what they asked for or entered
    (the same events as My requests lists), and their hours. Reports
    still owed come first, by the same rule as Home's, each with its one gold button; the rest of what they chiefed is a
    quiet list. It, the hours and what they asked for are each a page at a time (``?page=``, ``?hours=``, ``?entered=``),
    and each client shows its newest events, with the rest on its own page."""
    # A chief of two departments has two rows on an event, and owes it one report
    led = list({row.event_id: row for row in chiefs_of(request.user).select_related('event__location')
                .order_by('-event__datetime_start', 'pk')}.values())
    owed = {duty.event.pk for duty in reports.missing(person=request.user, event__state=State.HAPPENED) if duty.event}
    rest = Paginator([instance for instance in led if instance.event_id not in owed], 25)
    hours = request.user.hours.select_related('event__location', 'event__kind', 'category', 'service__category') \
        .order_by('-event__datetime_start', 'pk')
    entered = with_bills(BaseEvent.objects.filter(_asked_or_entered(request.user))).select_related('location') \
        .order_by('-datetime_start', '-pk')
    context = {'owed': [instance for instance in led if instance.event_id in owed],
               'led': rest.get_page(request.GET.get('page')),
               'did_cc_report': set(CCReport.objects.filter(crew_chief=request.user, draft=False).values_list('event', flat=True)),
               'orgs': request.user.all_orgs.prefetch_related(
                   Prefetch('events', queryset=with_bills(BaseEvent.objects.select_related('location'))
                            .order_by('-datetime_start', '-pk')[:11], to_attr='newest_events')),
               'submitted_events': Paginator(entered, 25).get_page(request.GET.get('entered')),
               'hours': Paginator(hours, 25).get_page(request.GET.get('hours'))}

    context.update(request.user.hours.aggregate(totalhours=Sum('hours')))

    return render(request, 'myevents.html', context)


@login_required
def eventfiles(request, eventid):
    """Old address for an event's files; sends people to the Resources tab of the event page."""
    return redirect(reverse('events:detail', args=[eventid]) + '#files')


@login_required
def hours_list(request, eventid):
    """The hours recorded on an event the person chiefs."""
    event = _led_by(request.user, eventid)
    # The one-person form only works for pre-2019 events; newer ones add hours on
    # the bulk hours form, which takes one person as well as many.
    return render(request, 'myhours.html', {'event': event, 'single_add': isinstance(event, Event),
                                            'hours': event.hours.select_related('user', 'category')})


def _back_to_hours(event):
    """The way back from a form for one row of an event's hours: the list it saves to, for the header and Cancel."""
    return {'back_url': reverse("my:hours-list", args=(event.id,)), 'back_label': "Crew hours"}


@login_required
def hours_mk(request, eventid):
    """Add one person's hours to a 2012 event you chief. 2019 events go to the bulk form."""
    event = _led_by(request.user, eventid)
    if not isinstance(event, Event):
        return HttpResponseRedirect(reverse("my:hours-bulk", args=(event.id,)))

    if request.method == 'POST':
        formset = MKHoursForm(event, request.POST, typed_by=request.user)
        if formset.is_valid():
            row = formset.save()
            set_revision_comment("Added hours for %s" % row.user, None)
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse("my:hours-list", args=(event.id,)))
    else:
        formset = MKHoursForm(event)
    return render(request, 'mycrispy.html', {'msg': "Add hours", 'extra_text': event.event_name, 'formset': formset,
                                             **_back_to_hours(event)})


@login_required
def hours_edit(request, eventid, userid):
    """Change one person's hours on an event you chief."""
    event = _led_by(request.user, eventid)
    # Someone with hours in two categories has two rows, so the link says which one (?row=).
    rows = Hours.objects.filter(event=event, user_id=userid)
    if 'row' in request.GET:
        rows = rows.filter(pk=row_id(request.GET['row']))
    if len(rows) > 1:
        return HttpResponseRedirect(reverse("my:hours-list", args=(event.id,)))
    hours = get_object_or_404(rows)
    person = get_object_or_404(get_user_model(), pk=userid)
    if request.method == 'POST':
        formset = EditHoursForm(request.POST, instance=hours)
        if formset.is_valid():
            hours.typed_by = request.user
            formset.save()
            set_revision_comment("Changed the hours of %s" % person, None)
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse("my:hours-list", args=(event.id,)))
    else:
        formset = EditHoursForm(instance=hours)
    return render(request, 'mycrispy.html', {'msg': "Change hours", 'extra_text': "%s on %s" % (person, event.event_name),
                                             'formset': formset, **_back_to_hours(event)})


@login_required
def hours_bulk(request, eventid):
    """Hours for many people at once, on an event you chief."""
    event = _led_by(request.user, eventid)
    return hours_bulk_page(request, event, reverse("my:hours-list", args=(event.id,)))


def _survey_notice(request, title, message, address, **more):
    """A page with one sentence that ends in an address to write to."""
    return render(request, 'default.html', {'title': title, 'message': message, 'link': 'mailto:' + address,
                                            'link_desc': address, 'NO_FOOT': True, **more})


@login_required
def survey(request, eventid):
    """The post-event survey a client gets by email (``events/surveys.py``). Open once an event is over, closed or not,
    for as long as the event rules say, once per person, to the requester, the client's people and anyone with the emailed
    link. The VP's list is told of each answer."""
    event = get_object_or_404(BaseEvent, pk=eventid, state__in=OVER)
    if not surveys.may_answer(request.user, event, request.GET.get('key', '')):
        raise PermissionDenied
    already = ("You have already taken this survey", "If that's wrong, email ", ClubDetails.load().vp_email)
    if surveys.has_answered(request.user, event):
        return _survey_notice(request, *already)
    if not surveys.is_open(event):
        return _survey_notice(request, "Sorry, this link has expired",
                              'This survey is closed. To tell us how it went, email ', ClubDetails.load().email)
    form = SurveyForm(surveys.questions_for(event), request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            form.save(event, request.user)
        except IntegrityError:  # sent twice at once
            return _survey_notice(request, *already)
        if not event.is_test:  # the VP's list hears of every answer (#630)
            tell_exec('Survey answered: %s' % event.event_name, '%s answered the survey for "%s".\n\n%s#survey' % (
                request.user.get_full_name() or request.user, event.event_name, link_to(event)))
        return HttpResponseRedirect(reverse("my:survey-success"))
    return render(request, 'form_crispy_survey.html', {'form': form, 'event': event, 'CCSS': 'survey',
                                                       'NO_FOOT': True})


@login_required
def group_survey(request, group_id):
    """A group's one survey (``surveys.group_*``): the same questions and rules as an event's, about all its events,
    kept on its last one."""
    group = get_object_or_404(EventGroup, pk=group_id, one_survey=True)
    if not surveys.may_answer_group(request.user, group, request.GET.get('key', '')):
        raise PermissionDenied
    already = ("You have already taken this survey", "If that's wrong, email ", ClubDetails.load().vp_email)
    if surveys.group_has_answered(request.user, group):
        return _survey_notice(request, *already)
    event = surveys.filed_on(group)
    if not surveys.group_is_open(group):
        return _survey_notice(request, "Sorry, this link has expired",
                              'This survey is closed. To tell us how it went, email ', ClubDetails.load().email)
    form = SurveyForm(surveys.group_questions(group), request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            form.save(event, request.user, group=group)
        except IntegrityError:  # sent twice at once, or already answered about its last event
            return _survey_notice(request, *already)
        if not event.is_test:
            tell_exec('Survey answered: %s' % group.name, '%s answered the survey for "%s".\n\n%s#survey' % (
                request.user.get_full_name() or request.user, group.name, link_to(group)))
        return HttpResponseRedirect(reverse("my:survey-success"))
    return render(request, 'form_crispy_survey.html', {'form': form, 'event': event, 'group': group,
                                                       'events': [each for each in surveys.surveyed(group)
                                                                  if can_view(request.user, each)], 'CCSS': 'survey',
                                                       'NO_FOOT': True})


def survey_success(request):
    """ Displayed to the user after successfully completing a survey """
    return _survey_notice(request, "Thank you!", 'Your answers are saved. For anything else, email ',
                          ClubDetails.load().email, EXIT_BTN=True)


@login_required
@permission_required('events.manage_hours', raise_exception=True)
def office_hours(request):
    """Edit your own office hours for the term now, or between terms the next one (``events/office_hours.py``). The
    club's website and calendars show them, so they are for officers. With none set yet, they can be copied from the
    last term you had any in."""
    user, term = request.user, terms.term_now()
    context = {'msg': "Office hours", 'term': term, 'back_url': reverse("accounts:detail", args=[user.id])}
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
            return HttpResponseRedirect(context['back_url'])
    context.update(formset=formset, earlier=earlier, on_exec=hasattr(user, 'exec_position'))
    return render(request, 'office_hours.html', context)
