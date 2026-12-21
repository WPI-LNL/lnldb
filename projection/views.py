"""Projection pages: the films, the projectionist list and grid, adding and editing projectionists and their PITs, PIT
requests, and adding a term's worth of film showings at once (``bulk_projection``)."""
import datetime

from crispy_forms.layout import Submit
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.conf import settings
from django.forms.formsets import formset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.views.generic.edit import CreateView, DeleteView, FormView
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format

from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from projection.forms import (BulkCreateForm, BulkUpdateForm, DateEntryFormSetBase, ProjectionistForm,
                              ProjectionistUpdateForm, PITRequestForm, PITRequestAdminForm, PITFormset)
from projection.models import PITLevel, Projectionist, PitRequest, PitInstance
from emails.generators import GenericEmailGenerator
from events.models import BaseEvent, HAS_PROJECTION, Program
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
        events = events.filter(datetime_end__lt=now).order_by('-datetime_start')
    else:
        events = events.filter(datetime_end__gte=now).order_by('datetime_start')
    events = events.select_related('kind', 'location__building') \
        .prefetch_related('positions__areas__category', 'positions__person')

    return render(request, 'projection_films.html', {
        'h2': "Past films" if past else "Upcoming films",
        'past': past,
        'events': paginate_helper(events, request.GET.get('page')),
    })


@login_required
@permission_required('projection.view_pits', raise_exception=True)
def plist(request):
    """ List all projectionists """
    context = {}
    users = Projectionist.objects.select_related('user').prefetch_related(
        'user__groups', 'pitinstances__pit_level').order_by('user__last_name')

    context['users'] = users
    context['h2'] = "Projectionists"

    return render(request, 'projectionlist.html', context)


@login_required
@permission_required('projection.view_pits', raise_exception=True)
def plist_detail(request):
    """ Grid view of projectionists and their completed PITs """
    context = {}
    levels = PITLevel.objects.exclude(name_short__in=['PP', 'L']) \
        .order_by('ordering')

    users = Projectionist.objects \
        .select_related('user')

    licensed = Q(pitinstances__pit_level__name_short__in=['L'])
    alumni = Q(user__groups__name="Alumni")
    valid_pits = Q(pitinstances__valid=True)

    context['current_users'] = users.exclude(alumni).filter(valid_pits).distinct() \
        .prefetch_related('pitinstances__pit_level')
    context['licensed_users'] = users.filter(licensed).exclude(alumni)
    context['alumni_users'] = users.filter(licensed).filter(alumni)
    context['levels'] = levels
    context['h2'] = "Projectionists by PIT"

    return render(request, 'projectionlist_detail.html', context)


@login_required
@permission_required('projection.edit_pits', raise_exception=True)
def projection_update(request, id):
    """ Update a projectionist's license and / or PIT records """
    projectionist = get_object_or_404(Projectionist, pk=id)
    context = {'msg': "Edit %s" % projectionist.user, 'pk': id}

    if request.method == "POST":
        form = ProjectionistUpdateForm(request.POST, instance=projectionist, prefix="main")
        formset = PITFormset(request.POST, instance=projectionist, prefix="nested")
        if form.is_valid() and formset.is_valid():
            form.save()
            formset.save()
            return HttpResponseRedirect(reverse("projection:grid"))
        else:
            context['form'] = form
            context['formset'] = formset
    else:
        form = ProjectionistUpdateForm(instance=projectionist, prefix="main")
        formset = PITFormset(instance=projectionist, prefix="nested")
        context['form'] = form
        context['formset'] = formset

    return render(request, 'form_crispy_projection.html', context)


class ProjectionCreate(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, CreateView):
    """ Add a new projectionist """
    perms = 'projection.edit_pits'

    def get_context_data(self, **kwargs):
        context = super(ProjectionCreate, self).get_context_data(**kwargs)
        context['type'] = "hide"
        # The PIT formset was taken off this page:
        # if self.request.POST:
        #     context['formset'] = PITFormset(self.request.POST)
        # else:
        #     context['formset'] = PITFormset()
        #     f = context['form']
        #     f.helper.layout.pop(-1)
        #     f.helper.form_tag = False
        #     context['form'] = f

        return context

    # def form_valid(self, form):
    #     context = self.get_context_data()
    #     pitform = context['formset']
    #
    #     if form.is_valid() and pitform.is_valid():
    #         self.object = form.save()
    #         pitform.instance = self.object
    #         pitform.save()
    #         return HttpResponseRedirect(self.success_url)
    #     else:
    #         return self.render_to_response(self.get_context_data(form=form))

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
        return super(BulkUpdateView, self).form_valid(form)


class ProjectionistDelete(SetFormMsgMixin, LoginRequiredMixin, HasPermMixin, DeleteView):
    """ Remove a projectionist (does not remove the associated user) """
    model = Projectionist
    template_name = "form_delete_cbv.html"
    msg = "Delete this projectionist?"
    perms = 'projection.edit_pits'

    def get_success_url(self):
        return reverse("projection:grid")


def get_saturdays_for_range(date_1, date_2):
    """The Saturdays between two datetimes."""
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

    Step one (GET, no query) asks who is showing them, the requester, payer, place, service, rights and dates. Step two shows
    one row per week (by its Saturday) with a box for each day, Monday to Sunday; saving makes an event for each ticked day,
    confirmed if asked.
    """
    context = {}

    if not request.GET:  # step one
        return render(request, "form_crispy.html", {
            'form': BulkCreateForm(user=request.user),
            'msg': "Bulk film addition"
        })

    basicinfoform = BulkCreateForm(request.GET, user=request.user)
    if not basicinfoform.is_valid():  # step one again, with its errors
        return render(request, "form_crispy.html", {
            'form': basicinfoform,
            'msg': "Bulk film addition (errors)"
        })

    # Step two: one form per week in the range.
    date_start = basicinfoform.cleaned_data.get('date_first')
    date_end = basicinfoform.cleaned_data.get('date_second')

    days = basicinfoform.cleaned_data['days']
    weeks = [dict({"date": date}, **{name: name in days for name in DateEntryFormSetBase.days})
             for date in get_saturdays_for_range(date_start, date_end)]
    formset = formset_factory(DateEntryFormSetBase, extra=0, can_delete=True)  # the X removes a week

    if request.POST:
        filled = formset(request.POST, initial=weeks)
        if filled.is_valid():
            basics, out, program = basicinfoform.cleaned_data, [], None
            if basics.get('program'):
                program = Program.objects.filter(name=basics['program']).first() \
                    or Program.objects.create(name=basics['program'])
            for form in filled:
                if form in filled.deleted_forms:
                    continue
                out.extend(form.save_objects(request.user, basics, ip=request.META['REMOTE_ADDR'], program=program))
            context['result'] = out
            return render(request, "form_crispy_bulk_projection_done.html", context)

        context['form'] = filled  # again, with its errors
    else:
        context['form'] = formset(initial=weeks)
    series = basicinfoform.cleaned_data['series']
    at = date_format(basicinfoform.cleaned_data['time'], 'TIME_FORMAT')
    if series:
        for form in context['form'].forms:
            form.fields['name'].label = form.fields['name'].widget.attrs['aria-label'] = "Title"
        context['msg'] = "%s: the weeks" % series
        context['sub'] = ("Not on the films page. Type the titles you know; the rest stay %s: TBD until filled in "
                          "under Film showings. Skip a week with its ×. Every showing is at %s." % (series, at))
    else:
        context['msg'] = "Bulk film addition: the weeks"
        context['sub'] = ("On the films page. Type the films you know, such as Jaws in 35mm; fill in the rest later "
                          "under Film showings. Skip a week with its ×. Every showing is at %s." % at)
    context['helper'] = DateEntryFormSetBase().helper
    context['helper'].add_input(Submit('submit', 'Add the films'))
    return render(request, "form_crispy.html", context)


def send_request_notification(form, update=False):
    """ Send the head projectionist a PIT request notification """
    name = form.instance.projectionist.user.get_full_name()
    pit = form.instance.level.name_long
    requested_date = form.instance.scheduled_for
    if requested_date is None:
        requested_date = "None"
    else:
        requested_date = requested_date.strftime('%b %d, %Y, %I:%M %p')
    message = "Projectionist: %s\nPIT level: %s\nRequested date: %s\n\nReview it at https://lnl.wpi.edu%s" % (
        name, pit, requested_date, reverse("projection:pit-schedule"))
    email = GenericEmailGenerator(subject="PIT Request Updated" if update else "New PIT Request",
                                  to_emails=settings.EMAIL_TARGET_HP, body=message)
    later(email.send)


class PITRequest(LoginRequiredMixin, HasPermMixin, FormView):
    """ Create a new PIT request """
    perms = 'projection.view_pits'
    model = PitRequest
    template_name = "projection_pit_request.html"
    form_class = PITRequestForm

    def get_context_data(self, **kwargs):
        context = super(PITRequest, self).get_context_data(**kwargs)
        context['title'] = "Request PIT"
        context['desc'] = 'Pick a level, and a date and time if you want one.'
        context['NO_FOOT'] = True
        return context

    def form_valid(self, form):
        if self.request.POST:
            projectionist = Projectionist.objects.filter(user=self.request.user).first()
            if projectionist is None:
                projectionist = Projectionist.objects.create(user=self.request.user)
            form.instance.projectionist = projectionist
            form.save()
            send_request_notification(form)
            messages.add_message(self.request, messages.SUCCESS, 'Requested. '
                                                                 'The Head Projectionist will be in touch.')
            return HttpResponseRedirect(reverse('projection:grid'))


@login_required
@permission_required('projection.edit_pits', raise_exception=True)
def pit_schedule(request):
    """ List all PIT requests """
    context = {}

    requests = PitRequest.objects.select_related('projectionist__user', 'level')
    approved = requests.filter(approved=True)
    pending = requests.filter(approved=False)

    context['approved'] = approved
    context['pending'] = pending
    context['NO_FOOT'] = True

    return render(request, 'projection_pit_schedule.html', context)


@login_required
@permission_required('projection.edit_pits', raise_exception=True)
@require_POST
def pit_complete(request, id):
    """ Mark a PIT as complete """
    pit = get_object_or_404(PitRequest, pk=id)

    # Add the PIT to the user's record automatically. One taken away before counts again, and bulk entry can have made two
    if not PitInstance.objects.filter(projectionist=pit.projectionist, pit_level=pit.level).update(valid=True):
        PitInstance.objects.create(projectionist=pit.projectionist, pit_level=pit.level, created_on=pit.scheduled_for)

    pit.delete()
    messages.success(request, 'PIT saved.')
    return HttpResponseRedirect(reverse('projection:pit-schedule'))


def check_can_change_request(user, pit_request):
    """Refuse (403) anyone but the person who asked and whoever manages PITs."""
    if pit_request.projectionist.user != user and not user.has_perm('projection.edit_pits'):
        raise PermissionDenied


def pit_requests_page(user):
    """Where someone goes after a PIT request, and its name: everyone's requests for whoever manages them, else the
    projectionists."""
    if user.has_perm('projection.edit_pits'):
        return {'back_url': reverse("projection:pit-schedule"), 'back_label': "Schedule PITs"}
    return {'back_url': reverse("projection:grid"), 'back_label': "Projectionists"}


class CancelPITRequest(LoginRequiredMixin, HasPermMixin, DeleteView):
    """ Cancel a PIT request: your own, or anyone's for whoever manages PITs """
    model = PitRequest
    template_name = "form_cancel_request.html"
    msg = "Canceled PIT Request"
    perms = 'projection.view_pits'

    def get_object(self, *args, **kwargs):
        pit_request = super(CancelPITRequest, self).get_object(*args, **kwargs)
        check_can_change_request(self.request.user, pit_request)
        return pit_request

    def get_context_data(self, **kwargs):
        return super(CancelPITRequest, self).get_context_data(**kwargs, **pit_requests_page(self.request.user))

    def get_success_url(self):
        return pit_requests_page(self.request.user)['back_url']


@login_required
@permission_required('projection.view_pits', raise_exception=True)
def pit_request_update(request, id):
    """ Edit a PIT request (accessible by the trainee who asked) """
    pit_request = get_object_or_404(PitRequest, pk=id)
    check_can_change_request(request.user, pit_request)

    context = dict(pit_requests_page(request.user), title="Update PIT request", pit_request=pit_request)

    if request.method == "POST":
        form = PITRequestForm(request.POST, instance=pit_request, prefix="main")
        if form.is_valid():
            form.save()
            send_request_notification(form, True)
            return HttpResponseRedirect(context['back_url'])
        else:
            context['form'] = form
    else:
        form = PITRequestForm(instance=pit_request, prefix="main")
        context['form'] = form
        context['pk'] = id

    return render(request, 'projection_pit_request.html', context)


@login_required
@permission_required('projection.edit_pits', raise_exception=True)
def manage_pit_request(request, id):
    """ Edit or approve a PIT request (not accessible by trainee) """
    pit_request = get_object_or_404(PitRequest, pk=id)

    context = dict(pit_requests_page(request.user), title="Manage PIT request", pit_request=pit_request)

    if request.method == "POST":
        form = PITRequestAdminForm(request.POST, instance=pit_request, prefix="main")
        if form.is_valid():
            form.save()
            user = form.instance.projectionist.user.email
            pit = form.instance.level.name_long
            requested_date = form.instance.scheduled_for.strftime('%b %d, %Y at %I:%M %p')
            message = ("Your PIT request is approved: %s on %s. To reschedule or cancel, use these links.\n\n"
                       "Reschedule: https://lnl.wpi.edu%s\nCancel: https://lnl.wpi.edu%s" % (
                           pit, requested_date, reverse("projection:edit-request", args=[id]),
                           reverse("projection:cancel-request", args=[id])))
            email = GenericEmailGenerator(to_emails=user, subject="PIT Scheduled", body=message,
                                          reply_to=[settings.EMAIL_TARGET_HP])
            if form.instance.approved is True:
                later(email.send)
            return HttpResponseRedirect(reverse("projection:pit-schedule"))
        else:
            context['form'] = form
    else:
        form = PITRequestAdminForm(instance=pit_request, prefix="main")
        context['form'] = form
        context['pk'] = id

    return render(request, 'projection_pit_request.html', context)
