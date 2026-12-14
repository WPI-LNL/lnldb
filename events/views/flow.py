"""An event after it is requested: its details, hours, and the event page itself. The pages that change its status are in
``steps.py``, positions and check-in in ``crew.py``, and reports in ``reports.py``.

- **Details:** files, extras, one-offs, rentals, occurrences, other places and the rain plan, and the calendar file.
- **Hours** typed in by an officer or crew chief (``hours_bulk_admin``), and the crew list of a 2012 event.
- **The event page** (``viewevent``, template ``uglydetail.html``).
- **The client's Workday form** (``WorkdayEntry``), where a client tells LNL which fund and worktag to charge.

Most views check an object permission (``request.user.has_perm('events.x', event)``); the rules behind those are in
``events/perms.py``. A closed event refuses every change except hours and reports.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.html import escape
from django.views.generic import UpdateView
from django.views.decorators.http import require_GET, require_POST
from reversion.models import Version

from accounts.models import UserPreferences
from data.views import serve_file
from emails.generators import (EventEmailGenerator)
from events.forms import (
    AttachmentForm, CrewAssign, EventClientTypeForm, ExtraForm, RentalForm, MKHoursForm,
                          WorkdayForm, EventLocationForm,
                          EventLocationFormSet, EventOccurrenceForm, HoursFormSet
)
from events.notices import tell_crew
from events import checkin as checkin_rules
from events import clients, crew, documents, pricing, reports, surveys
from events.places import call_rain_plan, rain_place
from events.progress import next_step, tab_flags
from events.states import UNDECIDED, State
from events.visibility import can_view
from events.models import (BaseEvent, Category, Event,
                           Event2019, EventArbitrary, EventAttachment, EventLocation, LocationRole, ExtraInstance, Hours,
                           Rental, EventOccurrence)
from helpers.mixins import (HasPermOrTestMixin,
                            LoginRequiredMixin)
from helpers.revision import set_revision_comment
from helpers.util import curry_class
from .files import uploaded
from .steps import buttons
from ..cal import generate_ics


def check_can_view(user, event):
    """Refuse (403) anyone who may not see this event (``events.visibility``): the rule for the event page and
    everything that shows the same details."""
    if not can_view(user, event):
        raise PermissionDenied


@login_required
def rmcrew(request, id, user):
    """
    Remove a user from the list of crew members who attended an event (pre-2019 events only)

    :param id: The primary key value of the event
    :param user: The primary key value of the user
    """
    event = get_object_or_404(Event, pk=id)
    if not (request.user.has_perm('events.edit_event_hours') or
            request.user.has_perm('events.edit_event_hours', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    event.crew.remove(user)
    return HttpResponseRedirect(reverse("events:add-crew", args=(event.id,)))


@login_required
def assigncrew(request, id):
    """
    - Pre-2019 Events: Assign crew members to an event
    - Newer Events: Redirect to crew list
    """
    context = {'msg': "Crew"}

    event = get_object_or_404(BaseEvent, pk=id)

    # 2019 events keep crew in Hours and check-in, shown on the event page.
    if isinstance(event, Event2019):
        return HttpResponseRedirect(reverse('events:detail', args=[event.id]) + "#crew")

    if not (request.user.has_perm('events.edit_event_hours') or
            request.user.has_perm('events.edit_event_hours', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event

    if request.method == 'POST':
        formset = CrewAssign(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    else:
        formset = CrewAssign(instance=event)

    context['formset'] = formset

    return render(request, 'form_crew_add.html', context)


@login_required
def hours_bulk_admin(request, id):
    """ Update crew member hours in bulk """
    context = {'msg': "Bulk hours entry"}

    event = get_object_or_404(BaseEvent, pk=id)
    if not (request.user.has_perm('events.edit_event_hours') or
            request.user.has_perm('events.edit_event_hours', event)):
        raise PermissionDenied
    # A closed event still takes hours: it may have closed by itself before everyone's were in.
    context['event'] = event
    context['oldevent'] = isinstance(event, Event)

    mk_hours_formset = inlineformset_factory(BaseEvent, Hours, formset=HoursFormSet, extra=3, exclude=[])
    mk_hours_formset.form = curry_class(MKHoursForm, event=event, typed_by=request.user)

    if request.method == 'POST':
        formset = mk_hours_formset(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    else:
        formset = mk_hours_formset(instance=event)

    context['formset'] = formset
    return render(request, 'formset_hours_bulk.html', context)


@login_required
def assignattach(request, id):
    """ Update attachments for an event (file uploads) """
    context = {}

    event = get_object_or_404(BaseEvent, pk=id)
    if not (request.user.has_perm('events.event_attachments') or
            request.user.has_perm('events.event_attachments', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event

    att_formset = inlineformset_factory(BaseEvent, EventAttachment, extra=2, exclude=[])
    att_formset.form = curry_class(AttachmentForm, event=event)

    if request.method == 'POST':
        set_revision_comment("Edited attachments", None)
        formset = att_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            uploaded(formset, request.user)
            event.save()  # saving the event gives the change a revision in its history
            should_send_email = not event.is_test
            if should_send_email:
                to = [settings.EMAIL_TARGET_VP_DB]
                if event.has_projection:
                    to.append(settings.EMAIL_TARGET_HP)
                for lead in {lead.person for lead in event.chiefs}:
                    if lead.email:
                        prefs, created = UserPreferences.objects.get_or_create(user=lead)
                        if not prefs.ignore_user_action or lead != request.user:
                            to.append(lead.email)
                subject = "Event Attachments"
                email_body = "Attachments for the following event were modified by %s." % request.user.get_full_name()
                email = EventEmailGenerator(event=event, subject=subject, to_emails=to, body=email_body)
                email.send()
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    else:
        formset = att_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_attachments.html', context)


@login_required
def assignattach_external(request, id):
    """ Update attachments for an event (client-view) """
    context = {}

    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.event_attachments', event):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    context['event'] = event

    mk_att_formset = inlineformset_factory(Event, EventAttachment, extra=1, exclude=[])
    # mk_att_formset.queryset = mk_att_formset.queryset.filter(externally_uploaded=True)
    mk_att_formset.form = curry_class(AttachmentForm, event=event)

    if request.method == 'POST':
        set_revision_comment("Edited attachments", None)
        formset = mk_att_formset(request.POST, request.FILES, instance=event,
                                 queryset=EventAttachment.objects.filter(externally_uploaded=True))
        if formset.is_valid():
            uploaded(formset, request.user)
            EventAttachment.objects.filter(pk__in=[file.pk for file in formset.new_objects]).update(
                externally_uploaded=True)
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('my:workorders', ))
    else:
        formset = mk_att_formset(instance=event, queryset=EventAttachment.objects.filter(externally_uploaded=True))

    context['formset'] = formset

    return render(request, 'formset_crispy_attachments.html', context)


@login_required
@require_GET
def download_attachment(request, id, att_id):
    """ Send one of an event's files to someone who can see the event """
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view(request.user, event)
    att = get_object_or_404(EventAttachment, pk=att_id, event=event)
    if not att.attachment:
        return HttpResponseRedirect(att.link)
    return serve_file(request, att.attachment, forced_name=att.file_name)


@login_required
def download_ics(request, pk):
    """ Generate and download an ics file """

    event = get_object_or_404(BaseEvent, pk=pk)
    check_can_view(request.user, event)
    invite = generate_ics([event], None)

    response = HttpResponse(invite, content_type="text/calendar")
    response['Content-Disposition'] = "attachment; filename=event.ics"
    return response


@login_required
def extras(request, id):
    """ This form is for adding extras to an event """
    context = {'msg': "Extras"}

    event = get_object_or_404(BaseEvent, pk=id)

    if not (request.user.has_perm('events.adjust_event_charges') or
            request.user.has_perm('events.adjust_event_charges', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event

    mk_extra_formset = inlineformset_factory(BaseEvent, ExtraInstance, extra=1, exclude=[])
    mk_extra_formset.form = curry_class(ExtraForm, event=event)

    if request.method == 'POST':
        set_revision_comment("Edited extras", None)
        formset = mk_extra_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#billing")
    else:
        formset = mk_extra_formset(instance=event)

    context['formset'] = formset

    if any(event.extrainstance_set.values_list('extra__disappear', flat=True)):
        messages.add_message(request, messages.ERROR, 'One or more of the existing extras of this \
        event has since been removed as an available extra. You cannot make any changes to the extras \
        of this event without deleting those rows. If you believe this is in error, contact the webmaster.')
    return render(request, 'formset_crispy_extras.html', context)


@login_required
def oneoff(request, id):
    """ This form is for adding oneoff fees to an event """
    context = {'msg': "One-off charges"}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    if not (request.user.has_perm('events.adjust_event_charges') or
            request.user.has_perm('events.adjust_event_charges', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    mk_oneoff_formset = inlineformset_factory(BaseEvent, EventArbitrary, extra=3, exclude=[])

    if request.method == 'POST':
        set_revision_comment("Edited billing charges", None)
        formset = mk_oneoff_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#billing")
    else:
        formset = mk_oneoff_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_arbitrary.html', context)


@login_required
def rentals(request, id):
    """ This form is for adding rentals to an event """
    context = {'msg': "Rentals"}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    if not (request.user.has_perm('events.adjust_event_charges') or
            request.user.has_perm('events.adjust_event_charges', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if not isinstance(event, Event2019):
        messages.add_message(request, messages.ERROR, "Can't add rentals to 2012 events")
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if not event.uses_new_discounts:
        messages.add_message(request, messages.ERROR, "Can't add rentals to an event that doesn't have the new discounts and fees enabled")
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    mk_rental_formset = inlineformset_factory(BaseEvent, Rental, form=RentalForm, extra=3)

    if request.method == 'POST':
        set_revision_comment("Edited rental charges", None)
        formset = mk_rental_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#billing")
    else:
        formset = mk_rental_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_rentals.html', context)


@login_required
def occurrences(request, id):
    """ This form is for editing event occurrences """
    context = {'msg': "Occurrences"}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    if not (request.user.has_perm('events.edit_event_times') or
            request.user.has_perm('events.edit_event_times', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    mk_occurrence_formset = inlineformset_factory(BaseEvent, EventOccurrence, extra=3, exclude=[], form=EventOccurrenceForm)

    if request.method == 'POST':
        set_revision_comment("Edited occurrences", None)
        formset = mk_occurrence_formset(request.POST, request.FILES, instance=event)
        if formset.is_valid():
            formset.save()
            event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#schedule")
    else:
        formset = mk_occurrence_formset(instance=event)

    context['formset'] = formset

    return render(request, 'formset_crispy_occurrences.html', context)


@login_required
def places(request, id):
    """ The other places an event uses: rain, alternate, load-in, storage """
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.edit_event_text', event):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    mk_places = inlineformset_factory(BaseEvent, EventLocation, form=EventLocationForm, formset=EventLocationFormSet,
                                      extra=1, exclude=[])
    shown = event.places.exclude(role__purpose=LocationRole.Purpose.MAIN)
    formset = mk_places(request.POST or None, instance=event, queryset=shown)
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment("Edited places", None)
        formset.save()
        event.save()  # saving the event gives the change a revision in its history
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)) + "#schedule")
    return render(request, 'formset_crispy_places.html', {'msg': "Places", 'event': event, 'formset': formset})


@login_required
@require_POST
def rain_plan(request, id):
    """ Call the rain plan, or call it off. Officers and the event's LNL contact can. The crew are told; the client
    isn't, so whoever calls it should tell them. """
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.call_rain_plan', event):
        raise PermissionDenied
    place = rain_place(event)
    if place is None or event.state not in (*UNDECIDED, State.CONFIRMED):
        messages.add_message(request, messages.ERROR, "There is no rain plan to call for this event now.")
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    on = request.POST.get('on') == '1'
    if place.active != on:
        set_revision_comment("Rain plan called" if on else "Rain plan called off", None)
        now_in = call_rain_plan(event, request.user, on)
        tell_crew(event, "%s: %s" % ("Rain plan" if on else "Rain plan called off", event.event_name),
                  '"%s" is now in %s.' % (event.event_name, now_in))
        messages.add_message(request, messages.INFO, "The event is now in %s. The crew are being told. The client "
                                                     "isn't, so please tell them." % now_in)
    return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))


@login_required
def viewevent(request, id):
    """ View event details """
    context = {}
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view(request.user, event)

    context['event'] = event
    context['next_step'] = next_step(event)
    context['steps'] = buttons(request.user, event)
    context['rain'] = rain_place(event)
    if event.rescheduled and event.copied_from and can_view(request.user, event.copied_from):
        context['replaces'] = event.copied_from
    context['replaced_by'] = [copy for copy in event.copies.filter(rescheduled=True) if can_view(request.user, copy)]
    context['can_call_rain'] = event.state in (*UNDECIDED, State.CONFIRMED)
    context['tab_flags'] = tab_flags(event)
    # Not .get_unique(): it skips versions where only a related row (a service, an extra) changed.
    context['history'] = Version.objects.get_for_object(event)
    context['positions'] = list(event.positions.select_related('person').prefetch_related(
        'occurrences', 'roles', 'areas__category'))
    came = {row.person.pk: row for row in crew.turnout(event)} if isinstance(event, Event2019) else {}
    context['chief_rows'] = [(row, came.get(row.person_id)) for row in context['positions'] if row.is_chief]
    context['named_rows'] = [(row, came.get(row.person_id)) for row in context['positions'] if not row.is_chief]
    context['stagehand_rows'] = [(signup, came.get(signup.person_id)) for signup in
                                 event.signups.select_related('person').prefetch_related('occurrences')]
    context['walk_ups'] = [row for row in came.values() if row.who == 'walk-up']
    context['checkin_open'] = isinstance(event, Event2019) and checkin_rules.opens_at(event) <= timezone.now()
    context['orders_lines'] = not event.closed and request.user.has_perm('events.adjust_event_charges', event)
    context['can_sign_up'] = crew.can_sign_up(request.user, event)
    context['signed_up'] = event.signups.filter(person=request.user).exists()
    context['on_crew'] = crew.on_crew(request.user, event)
    context['my_areas'] = crew.areas_of(request.user, event)
    if reports.is_chief(request.user, event):
        context['my_report_url'] = reports.write_url(event=event)
    context['can_note'] = reports.may_note(request.user, event)
    context['my_note'] = event.crew_notes.filter(author=request.user).first()
    context['last_time'] = reports.last_time(event, request.user)
    if event.group_id and event.datetime_end < timezone.now():
        context['group_reports'] = [duty for duty in reports.missing(event__group=event.group_id) if duty.group]
    if isinstance(event, Event2019):
        context['checked_in'] = event.crew_attendance.filter(active=True).select_related('user')
        context['forgotten'] = crew.forgotten(event)
 
    if event.serviceinstance_set.exists():
        context['categorized_services_and_extras'] = {}
        for category in Category.objects.all():
            # (services, extras) for each category that has either.
            services_and_extras = (
                list(event.serviceinstance_set.filter(service__category=category)),
                list(event.extrainstance_set.filter(extra__category=category))
            )
            if services_and_extras[0] or services_and_extras[1]:
                context['categorized_services_and_extras'][category.name] = services_and_extras
    context['sees_survey'] = surveys.may_see_results(request.user, event)
    if context['sees_survey']:
        context['survey'] = surveys.results(event)

    # What the subledger says this show brought in and cost. Imported here
    # rather than at the top: finance already imports the events models, and
    # this is the only place the events app looks the other way.
    if request.user.has_perm('finance.view_subledger'):
        from finance.calculators import event_entries, event_financials
        context['finance'] = event_financials(event)
        context['finance_entries'] = event_entries(event)
    elif request.user.has_perm('events.view_event_billing'):
        from finance.calculators import costs_of
        context['costs'] = costs_of([event])
    if request.user.has_perm('events.view_event_billing', event):
        payer = event.org_to_be_billed
        if payer is not None and event.kind.billable and not event.lnl_own:
            context['payer_check'] = {'latest': clients.last_check(payer), 'due': clients.is_due(payer)}
        context['documents'] = documents.history(event)
        context['revised_quote'] = documents.revised_quote(event)
        context['sends_documents'] = request.user.has_perm('events.send_event_documents') and documents.can_quote(event)
        context['price_problems'] = pricing.problems(event)
        context['loose_lines'] = pricing.loose_lines(event)
        if clients.can_see_type(request.user):
            # Finance's one rule for what sort of client an event is for; finance imports events, so import it here.
            from finance.models import TYPE_SOURCE_WORDS, client_type_answer
            answer = context['client_type'] = client_type_answer(event)
            context['client_type_source'] = TYPE_SOURCE_WORDS[answer.source]
            if clients.can_set_event_type(request.user) and not event.lnl_own:
                context['event_type_form'] = EventClientTypeForm(prefix='counts', current=event.client_type_override,
                                                                 reason=event.client_type_reason)

    return render(request, 'uglydetail.html', context)


@login_required
@require_POST
def set_event_client_type(request, id):
    """Count one event as another client type than its client's, with a reason, or clear it. From the event's page.

    Allowed on a closed event: it changes no money and no record of what happened, only how the event is counted, as a
    client's type already does for its closed events."""
    if not clients.can_set_event_type(request.user):
        raise PermissionDenied
    event = get_object_or_404(BaseEvent, pk=id)
    back = reverse('events:detail', args=[event.pk])
    if event.lnl_own:
        messages.error(request, "An event ticked LNL's own counts as LNL's own. Untick that first.")
        return HttpResponseRedirect(back)
    form = EventClientTypeForm(request.POST, prefix='counts', current=event.client_type_override,
                               reason=event.client_type_reason)
    if not form.is_valid():
        messages.error(request, ' '.join(error for errors in form.errors.values() for error in errors))
        return HttpResponseRedirect(back)
    chosen, reason = form.cleaned_data['client_type'], form.cleaned_data['reason'].strip()
    event.client_type_override = chosen
    event.client_type_reason = reason if chosen is not None else ''
    set_revision_comment("Counts as: %s" % (chosen or "as its client"), None)
    event.save(update_fields=['client_type_override', 'client_type_reason'])
    messages.success(request, "This event now counts as %s." % chosen if chosen else
                     "This event now counts as its client does.")
    return HttpResponseRedirect(back)


class WorkdayEntry(HasPermOrTestMixin, LoginRequiredMixin, UpdateView):
    """The client's bill payment form: which Workday fund and worktag LNL should charge for an event.

    Open to anyone who may edit the client's billing, or to anyone with the link the bill email carries
    (``?verification=`` plus ``Event2019.workday_form_hash``). Sending it adds nobody to the client. Only for an event that is reviewed and billed, not yet
    paid, and not yet entered into Workday. Saving emails the Treasurer and updates the client's fund and worktag on
    file, unless the new fund would switch the client between student org and department.
    """
    model = Event2019
    form_class = WorkdayForm
    template_name = "form_crispy_workday.html"
    perms = 'events.edit_org_billing'

    def user_passes_test(self, request, *args, **kwargs):
        obj = self.get_object()
        return request.user.has_perm(self.perms, obj.org_to_be_billed) or request.GET.get('verification') == obj.workday_form_hash

    def get_initial(self):
        """
        The client's fund and worktag on file, for an event that has none of its own yet.

        Built on a copy (``super().get_initial()``): ``self.initial`` is the class's own dict, shared by every
        request the worker serves, so writing into it showed one client's fund and worktag on the next client's
        form, over that event's own.
        """
        initial = super(WorkdayEntry, self).get_initial()
        org = self.object.org_to_be_billed
        if org is None:
            return initial
        if self.object.workday_fund is None:
            initial['workday_fund'] = org.workday_fund
        if self.object.worktag is None:
            initial['worktag'] = org.worktag
        return initial

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        # What the client sent last time, read now: by the time form_valid runs, the form has already copied the new
        # values onto the event. Only this form sets the worktag, so a worktag on the event is what says the form was
        # filled out before. The fund alone can be on the event without one.
        self.previous = {name: getattr(self.object, name) for name in WorkdayForm.Meta.fields}
        self.previous_entered_by = self.object.workday_entered_by
        self.is_update = is_update = bool(self.object.worktag)
        if self.object.closed:
            messages.add_message(request, messages.ERROR, 'Event is closed.')
            return HttpResponseRedirect(self.get_success_url())
        if not self.object.reviewed:
            messages.add_message(request, messages.ERROR, 'Event has not been reviewed for billing.')
            return HttpResponseRedirect(self.get_success_url())
        if not self.object.billings.exists():
            messages.add_message(request, messages.ERROR, 'Event has not yet been billed.')
            return HttpResponseRedirect(self.get_success_url())
        if self.object.paid:
            messages.add_message(request, messages.ERROR, 'Event has already been paid.')
            return HttpResponseRedirect(self.get_success_url())
        if self.object.entered_into_workday:
            messages.add_message(request, messages.ERROR, 'An Internal Service Delivery has already been created in '
                                                          'Workday for this event. The worktag to charge can no longer '
                                                          'be edited through this website.')
            return HttpResponseRedirect(self.get_success_url())
        if is_update:
            messages.add_message(request, messages.INFO, 'This bill payment form has already been filled out by {}. '
                                                         'You are editing it.'.format(self.object.workday_entered_by))
        return super(WorkdayEntry, self).dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        # Imported here rather than at the top: finance already imports the events models.
        from finance.models import changes_client_type

        # Whoever sends it isn't added to the client: its people can see its billing, so that is always asked.
        org = self.object.org_to_be_billed
        set_revision_comment("Entered Workday billing info", form)
        # Keep the client's workday info on file current, so their next bill's form is pre-filled with what they
        # used last. Not when it is a fund of the other kind: the fund on file says whether the client is a student
        # org or a department, and one show paid from elsewhere must not change that. The event keeps what was sent.
        if (org is not None and (org.workday_fund, org.worktag) != (self.object.workday_fund, self.object.worktag)
                and not changes_client_type(org, self.object.workday_fund)):
            org.workday_fund = self.object.workday_fund
            org.worktag = self.object.worktag
            org.save()
        self.email_treasurer(form)
        self.object.workday_entered_by = self.request.user
        messages.success(self.request, "Billing info received. Please approve the Internal Service Delivery in "
                                       "Workday when you receive it.", extra_tags='success')
        return super(WorkdayEntry, self).form_valid(form)

    def email_treasurer(self, form):
        """
        Tell the Treasurer the workday info has arrived and the ISD can be created, or, when the client is editing
        info they already sent, exactly what changed.

        Everything in the body is escaped: the event email template marks it safe, and the worktag and comments are
        typed by the client.
        """
        def shown(name, value):
            if name == 'workday_fund':
                value = dict(form.fields[name].choices).get(value, value)
            return escape(value) if value not in (None, '') else '(blank)'

        if self.is_update:
            changes = ['{}: {} → {}'.format(form[name].label, shown(name, self.previous[name]),
                                            shown(name, getattr(self.object, name)))
                       for name in WorkdayForm.Meta.fields
                       if (self.previous[name] or None) != (getattr(self.object, name) or None)]
            subject = 'Event Workday Info Updated'
            body = '{} updated the workday billing info for this event. It had been entered by {}.\n\n'.format(
                escape(self.request.user), escape(self.previous_entered_by or 'nobody on record'))
            body += 'Changed:\n' + '\n'.join(changes) if changes else 'Nothing was changed.'
        else:
            subject = 'Worktag Received: {}'.format(self.object.event_name)
            body = '{} entered the workday billing info for this event. It is ready for an Internal Service ' \
                   'Delivery.\n\n'.format(escape(self.request.user))
            body += '\n'.join('{}: {}'.format(form[name].label, shown(name, getattr(self.object, name)))
                              for name in WorkdayForm.Meta.fields)
        EventEmailGenerator(event=self.object, subject=subject, to_emails=settings.EMAIL_TARGET_T, body=body).send()

    def get_success_url(self):
        """The event, or a page of their own for whoever was passed the link and can't open the event."""
        return self.object.get_absolute_url() if can_view(self.request.user, self.object) else reverse('my:workorders')
