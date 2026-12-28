"""Projection pages: the films, the projectionist list and grid, adding and editing projectionists and their PITs, PIT
requests, and adding a term's worth of film showings at once (``bulk_projection``)."""
import datetime

from crispy_forms.layout import Submit
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.forms.formsets import formset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.views.generic.edit import CreateView, DeleteView, FormView
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format

from accounts.perms import open_profiles
from data.models import ClubDetails
from data.templatetags.lnldb_tags import form_sections, when
from helpers.challenges import still_here
from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from projection.forms import (BulkCreateForm, BulkUpdateForm, DateEntryFormSetBase, ProjectionistForm,
                              ProjectionistUpdateForm, PITRequestForm, PITRequestAdminForm, PITFormset)
from projection.models import ALUMNI, PITLevel, Projectionist, PitRequest, grid_levels, holding
from emails.generators import DefaultLNLEmailGenerator
from events.models import BaseEvent, HAS_PROJECTION, Program, get_host
from events.tell import later
from events.views.list import paginate_helper
from events.visibility import visible_to


@login_required
@permission_required('events.view_events', raise_exception=True)
def films(request):
    """
    The events with projection: those still to come, soonest first, or with ``?when=past`` those that are over,
    newest first.

    An event belongs here on the same rule as the event list's *Projection* choice (``HAS_PROJECTION``): the films,
    whatever services they book. Hidden events are left out for the same people as there.
    """
    past = request.GET.get('when') == 'past'
    now = timezone.now()
    events = visible_to(request.user, BaseEvent.objects.filter(HAS_PROJECTION))
    if past:
        events = events.filter(datetime_end__lt=now).order_by('-datetime_start', 'pk')
    else:
        events = events.filter(datetime_end__gte=now).order_by('datetime_start', 'pk')
    events = events.select_related('kind', 'location__building') \
        .prefetch_related('positions__areas__category', 'positions__person')

    events = paginate_helper(events, request.GET.get('page'))
    chiefs = [lead.person for event in events for lead in event.chiefs]
    for event in events:
        if hasattr(event, 'crew_chief'):  # pre-2019 events keep their chiefs on the event itself
            chiefs.extend(event.crew_chief.all())

    return render(request, 'projection_films.html', {
        'h2': "Past films" if past else "Upcoming films",
        'past': past,
        'events': events,
        'opens': open_profiles(request.user, chiefs),
    })


#: The order of every list of projectionists: by last name, as the site's other lists of people are.
BY_NAME = ('user__last_name', 'user__first_name', 'pk')


@login_required
@permission_required('projection.view_pits', raise_exception=True)
def plist(request):
    """ List all projectionists """
    users = Projectionist.objects.select_related('user').prefetch_related(
        'user__groups', 'pitinstances__pit_level').order_by(*BY_NAME)
    return render(request, 'projectionlist.html', {'users': users, 'h2': "Projectionists"})


@login_required
@permission_required('projection.view_pits', raise_exception=True)
def plist_detail(request):
    """ Grid view of projectionists and their completed PITs. A deactivated one is only in the plain list """
    users = Projectionist.objects.select_related('user').order_by(*BY_NAME)
    now = users.filter(still_here('user__')).exclude(ALUMNI)
    current = now.filter(pitinstances__valid=True).distinct().prefetch_related('pitinstances__pit_level')
    return render(request, 'projectionlist_detail.html', {
        'current_users': current,
        'opens': open_profiles(request.user, [projectionist.user for projectionist in current]),
        'licensed_users': holding(now, PITLevel.Purpose.LICENSE),
        'alumni_users': holding(users, PITLevel.Purpose.LICENSE).filter(ALUMNI),
        'levels': grid_levels(), 'h2': "Projectionists by PIT"})


@login_required
@permission_required('projection.edit_pits', raise_exception=True)
def projection_update(request, id):
    """ Update a projectionist's license and / or PIT records """
    projectionist = get_object_or_404(Projectionist, pk=id)
    if request.method == "POST":
        form = ProjectionistUpdateForm(request.POST, instance=projectionist, prefix="main")
        formset = PITFormset(request.POST, instance=projectionist, prefix="nested")
        if form.is_valid() and formset.is_valid():
            form.save()
            formset.save()
            return HttpResponseRedirect(reverse("projection:grid"))
    else:
        form = ProjectionistUpdateForm(instance=projectionist, prefix="main")
        formset = PITFormset(instance=projectionist, prefix="nested")

    return render(request, 'form_crispy_projection.html', {
        'msg': "Edit %s" % projectionist.user, 'pk': id, 'form': form, 'formset': formset})


class ProjectionCreate(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, CreateView):
    """ Add a new projectionist """
    perms = 'projection.edit_pits'

    model = Projectionist
    template_name = "form_crispy.html"
    msg = "Add projectionist"
    form_class = ProjectionistForm

    @property
    def success_url(self):
        return reverse("projection:grid")


class BulkUpdateView(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, FormView):
    """ Update a PIT for multiple projectionists at the same time """
    template_name = "form_crispy.html"
    msg = "Bulk update projectionists"
    form_class = BulkUpdateForm
    perms = 'projection.edit_pits'

    @property
    def success_url(self):
        return reverse("projection:grid")

    def form_valid(self, form):
        form.create_updates()
        return super().form_valid(form)


class ProjectionistDelete(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, DeleteView):
    """ Remove a projectionist (does not remove the associated user) """
    model = Projectionist
    template_name = "form_delete_cbv.html"
    msg = "Delete this projectionist?"
    perms = 'projection.edit_pits'

    def get_object(self, queryset=None):
        projectionist = super().get_object(queryset)
        # The delete page's way back and its Cancel go to the record's page, which for a projectionist is its form.
        projectionist.get_absolute_url = lambda: reverse('projection:edit', args=[projectionist.pk])
        return projectionist

    def get_context_data(self, **kwargs):
        return super().get_context_data(label=self.object.user, **kwargs)

    def get_success_url(self):
        return reverse("projection:grid")


def get_saturdays_for_range(date_1, date_2):
    """The Saturdays from one date to another, both counted."""
    # Each week is represented by its Saturday. Start at the first Saturday on or after date_1.
    saturdays = []
    date_1 = date_1 + datetime.timedelta(days=(5 - date_1.weekday() + 7) % 7)
    while date_1 <= date_2:
        saturdays.append(date_1)
        date_1 = date_1 + datetime.timedelta(days=7)
    return saturdays


@login_required
@permission_required('projection.add_bulk_events', raise_exception=True)
def bulk_projection(request):
    """
    Add a term's film showings at once.

    Step one (GET, no query) asks who is showing them, the requester, payer, place, service, rights and dates. Step two
    shows one row per week with a day in those dates (by its Saturday) with a box for each day, Monday to Sunday, the
    chosen days within the dates ticked; saving makes an event for each ticked day, confirmed if asked. Then it goes to the list of what it made (``?made=1``, kept in the session), so
    reloading that page doesn't make them again.
    """
    context = {}

    if 'made' in request.GET:
        made = BaseEvent.objects.filter(pk__in=request.session.get('films_added', [])).order_by('datetime_start', 'pk')
        return render(request, "form_crispy_bulk_projection_done.html", {'result': made})

    basicinfoform = BulkCreateForm(request.GET or None, user=request.user)
    if not basicinfoform.is_valid():  # step one, or step one again with its errors
        trouble = [part for part in form_sections(basicinfoform) if part['errors']]
        return render(request, "form_crispy.html", {
            'form': basicinfoform, 'msg': "Bulk add films", 'what': "This step", 'not_yet': "done",
            'trouble': trouble, 'to_fix': sum(part['errors'] for part in trouble)})

    # Step two: one form per week in the range.
    date_start = basicinfoform.cleaned_data.get('date_first')
    date_end = basicinfoform.cleaned_data.get('date_second')

    # Every week with a day in the dates gets a row: a Sunday belongs to the Saturday before it, Monday to Friday to
    # the one after. A day starts ticked only when it is one of step one's days and within the dates.
    days, day = basicinfoform.cleaned_data['days'], datetime.timedelta(days=1)
    weeks = [dict({"date": date}, **{name: name in days and date_start <= date + offset * day <= date_end
                                     for name, offset in DateEntryFormSetBase.days.items()})
             for date in get_saturdays_for_range(date_start - day, date_end + 5 * day)]
    formset = formset_factory(DateEntryFormSetBase, extra=0, can_delete=True)  # the X removes a week

    filled = formset(request.POST or None, initial=weeks)
    if filled.is_valid():  # never before it is sent
        basics, out, program = basicinfoform.cleaned_data, [], None
        if basics['new_program']:
            program = Program.objects.filter(name__iexact=basics['new_program']).first() \
                or Program.objects.create(name=basics['new_program'])
        elif basics['program']:
            program = Program.objects.get(pk=basics['program'])
        for form in filled:
            if form not in filled.deleted_forms:
                out.extend(form.save_objects(request.user, basics, ip=request.META['REMOTE_ADDR'], program=program))
        request.session['films_added'] = [event.pk for event in out]
        return HttpResponseRedirect(reverse('projection:add-films') + '?made=1')

    context['form'] = filled  # the weeks, or the weeks again with their errors
    series = basicinfoform.cleaned_data['series']
    at = date_format(basicinfoform.cleaned_data['time'], 'TIME_FORMAT')
    if series:
        for form in context['form'].forms:
            form.fields['name'].label = form.fields['name'].widget.attrs['aria-label'] = "Title"
        context['msg'] = "%s: the weeks" % series
        context['intro'] = ("Not on the films page. Type the titles you know; the rest stay %s: TBD until filled in "
                            "under Film showings. Skip a week with its ×. Every showing is at %s." % (series, at))
    else:
        context['msg'] = "Bulk add films: the weeks"
        context['intro'] = ("On the films page. Type the films you know, such as Jaws in 35mm; fill in the rest later "
                            "under Film showings. Skip a week with its ×. Every showing is at %s." % at)
    context['helper'] = DateEntryFormSetBase().helper
    context['helper'].add_input(Submit('submit', 'Add the films'))
    return render(request, "form_crispy.html", context)


def send_request_notification(form, update=False):
    """ Send the head projectionist a PIT request notification """
    name = form.instance.projectionist.user.get_full_name()
    pit = form.instance.level.name_long
    requested_date = when(form.instance.scheduled_for) or "not set"
    message = "Projectionist: %s\nPIT level: %s\nRequested date: %s\n\nReview it at %s" % (
        name, pit, requested_date, get_host() + reverse("projection:pit-schedule"))
    email = DefaultLNLEmailGenerator(subject="PIT request updated" if update else "New PIT request",
                                  to_emails=ClubDetails.load().hp_email, body=message)
    later(email.send)


def tell_canceled(pit_request, by):
    """ Tell the other side that a PIT request was canceled: the Head Projectionist when the trainee did it, else the
    trainee """
    trainee, own = pit_request.projectionist.user, pit_request.projectionist.user == by
    if not own and not (trainee.is_active and trainee.email):
        return
    at = ' on %s' % when(pit_request.scheduled_for) if pit_request.scheduled_for else ''
    email = DefaultLNLEmailGenerator(
        subject="PIT request canceled", to_emails=ClubDetails.load().hp_email if own else trainee.email,
        reply_to=None if own else [ClubDetails.load().hp_email],
        body="%s canceled %s PIT request: %s%s.\n\n%s" % (
            by.get_full_name() or by.username, "their" if own else "your", pit_request.level.name_long, at,
            "The requests still open: %s" % (get_host() + reverse("projection:pit-schedule")) if own else
            "To ask again: %s" % (get_host() + reverse("projection:pit-request"))))
    later(email.send)


class PITRequest(LoginRequiredMixin, HasPermMixin, FormView):
    """ Create a new PIT request, under the person's own requests still open, each with Edit and Cancel """
    perms = 'projection.view_pits'
    model = PitRequest
    template_name = "projection_pit_request.html"
    form_class = PITRequestForm

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['title'] = "Request PIT"
        context['desc'] = 'Pick a level, and a date and time if you want one.'
        context['mine'] = PitRequest.objects.filter(projectionist__user=self.request.user).select_related(
            'level').order_by('requested_on', 'pk')
        return context

    def form_valid(self, form):
        projectionist = Projectionist.objects.filter(user=self.request.user).first()
        if projectionist is None:
            projectionist = Projectionist.objects.create(user=self.request.user)
        form.instance.projectionist = projectionist
        form.save()
        send_request_notification(form)
        messages.success(self.request, 'Requested. The Head Projectionist will be in touch.')
        return HttpResponseRedirect(reverse('projection:pit-request'))


@login_required
@permission_required('projection.edit_pits', raise_exception=True)
def pit_schedule(request):
    """ List all PIT requests """
    requests = list(PitRequest.objects.select_related('projectionist__user', 'level'))
    return render(request, 'projection_pit_schedule.html', {
        'approved': [pit for pit in requests if pit.approved], 'pending': [pit for pit in requests if not pit.approved],
        'opens': open_profiles(request.user, [pit.projectionist.user for pit in requests])})


@login_required
@permission_required('projection.edit_pits', raise_exception=True)
@require_POST
def pit_complete(request, id):
    """ Mark a requested PIT as passed: the level is recorded for the projectionist, on the day it was scheduled
    for or else today, and the request is removed """
    pit = get_object_or_404(PitRequest, pk=id)

    pit.projectionist.grant(pit.level, pit.scheduled_for or timezone.now())

    pit.delete()
    messages.success(request, 'PIT saved.')
    return HttpResponseRedirect(reverse('projection:pit-schedule'))


def check_can_change_request(user, pit_request):
    """Refuse (403) anyone but the person who asked and whoever manages PITs."""
    if pit_request.projectionist.user != user and not user.has_perm('projection.edit_pits'):
        raise PermissionDenied


def pit_requests_page(user):
    """Where someone goes after a PIT request, and its name: everyone's requests for whoever manages them, else
    *Request PIT*, which lists their own."""
    if user.has_perm('projection.edit_pits'):
        return {'back_url': reverse("projection:pit-schedule"), 'back_label': "Schedule PITs"}
    return {'back_url': reverse("projection:pit-request"), 'back_label': "Request PIT"}


class CancelPITRequest(LoginRequiredMixin, HasPermMixin, DeleteView):
    """ Cancel a PIT request: your own, or anyone's for whoever manages PITs. The other side is emailed """
    model = PitRequest
    template_name = "form_cancel_request.html"
    perms = 'projection.view_pits'

    def get_object(self, *args, **kwargs):
        pit_request = super().get_object(*args, **kwargs)
        check_can_change_request(self.request.user, pit_request)
        return pit_request

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs, **pit_requests_page(self.request.user))

    def get_success_url(self):
        return pit_requests_page(self.request.user)['back_url']

    def form_valid(self, form):
        tell_canceled(self.object, self.request.user)
        messages.success(self.request, 'Canceled.')
        return super().form_valid(form)


@login_required
@permission_required('projection.view_pits', raise_exception=True)
def pit_request_update(request, id):
    """ Edit a PIT request: the trainee who asked, or whoever manages PITs. A trainee's change to an approved one
    sends it back to be approved again """
    pit_request = get_object_or_404(PitRequest, pk=id)
    check_can_change_request(request.user, pit_request)

    back, changed_since = pit_requests_page(request.user), None
    if request.method == "POST":
        form = PITRequestForm(request.POST, instance=pit_request, prefix="main").sent_by(request)
        if form.is_valid() and form.held_back():
            sent, form = form, PITRequestForm(instance=PitRequest.objects.get(pk=id), prefix="main")
            changed_since = form.put_back(sent)
        elif form.is_valid():
            # What was approved was that level at that time: a change by the trainee is for the HP to approve again
            if pit_request.approved and form.changed_data and not request.user.has_perm('projection.edit_pits'):
                form.instance.approved = False
                messages.info(request, 'Changed. The Head Projectionist will approve it again.')
            form.save()
            send_request_notification(form, True)
            return HttpResponseRedirect(back['back_url'])
    else:
        form = PITRequestForm(instance=pit_request, prefix="main")

    return render(request, 'projection_pit_request.html', {
        'title': "Edit PIT request", 'pit_request': pit_request, 'form': form, 'changed_since': changed_since,
        **back}, status=409 if changed_since else 200)


@login_required
@permission_required('projection.edit_pits', raise_exception=True)
def manage_pit_request(request, id):
    """ Edit or approve a PIT request, for whoever manages PITs (never the trainee). Saved approved, it emails the
    trainee the day and time with links to reschedule or cancel """
    pit_request = get_object_or_404(PitRequest, pk=id)
    # Named by the button that opens it, and read before the form puts what was sent on the request
    title = "Edit PIT request" if pit_request.approved else "Review PIT request"

    changed_since = None
    if request.method == "POST":
        form = PITRequestAdminForm(request.POST, instance=pit_request, prefix="main").sent_by(request)
        if form.is_valid() and form.held_back():
            sent, form = form, PITRequestAdminForm(instance=PitRequest.objects.get(pk=id), prefix="main")
            changed_since = form.put_back(sent)
        elif form.is_valid():
            form.save()
            user = form.instance.projectionist.user.email
            pit = form.instance.level.name_long
            requested_date = when(form.instance.scheduled_for)
            message = ("Your PIT request is approved: %s on %s. To reschedule or cancel, use these links.\n\n"
                       "Reschedule: %s\nCancel: %s" % (
                           pit, requested_date, get_host() + reverse("projection:edit-request", args=[id]),
                           get_host() + reverse("projection:cancel-request", args=[id])))
            email = DefaultLNLEmailGenerator(to_emails=user, subject="PIT scheduled", body=message,
                                          reply_to=[ClubDetails.load().hp_email])
            if form.instance.approved is True and form.instance.projectionist.user.is_active:
                later(email.send)
            return HttpResponseRedirect(reverse("projection:pit-schedule"))
    else:
        form = PITRequestAdminForm(instance=pit_request, prefix="main")

    return render(request, 'projection_pit_request.html', {
        'title': title, 'pit_request': pit_request, 'form': form, 'changed_since': changed_since,
        **pit_requests_page(request.user)}, status=409 if changed_since else 200)
