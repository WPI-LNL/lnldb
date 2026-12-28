"""An event after it is requested: its details, hours, and the client's Workday form. The event page itself is in
``event_page.py``, the pages that change its status in ``steps.py``, positions and check-in in ``crew.py``, and reports
in ``reports.py``.

- **Details:** files, extras, one-offs, rentals, occurrences, other places and the rain plan, and the calendar file.
- **Hours** typed in by an officer or crew chief (``hours_bulk_admin``), and the crew list of a 2012 event.
- **What an event counts as** (``set_counts_as``), from its Billing tab.
- **The client's Workday form** (``WorkdayEntry``), where a client tells LNL which fund and worktag to charge.

Most views check an object permission (``request.user.has_perm('events.x', event)``); the rules behind those are in
``events/perms.py``. A closed event refuses every change here except hours and what it counts as (``set_counts_as``).
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls.base import reverse
from django.utils.crypto import constant_time_compare
from django.views.generic import UpdateView
from django.views.decorators.http import require_GET, require_POST

from data.models import ClubDetails
from data.views import serve_file
from data.forms import LinesInlineFormSet
from emails.generators import EventEmailGenerator
from events.forms import (AttachmentForm, CountsAsForm, CrewAssign, EventLocationForm, EventLocationFormSet,
                          EventOccurrenceForm, ExtraForm, HoursFormSet, MKHoursForm, RentalForm, WorkdayForm)
from events.notices import tell_crew
from events import crew, pricing
from events.edits import tell_of_charges, tell_of_files
from events.places import call_rain_plan, rain_place
from events.states import TO_COME
from events.tell import later, link_to, tell_exec
from events.visibility import can_view
from events.models import (BaseEvent, Event, Event2019, EventArbitrary, EventAttachment, EventLocation, LocationRole,
                           ExtraInstance, Hours, Rental, EventOccurrence)
from helpers.mixins import HasPermOrTestMixin, LoginRequiredMixin
from helpers.revision import set_revision_comment
from helpers.util import curry_class
from .access import check_can_view, refuse
from .files import uploaded


def _edit_rows(request, event, make_formset, comment, charges=None):
    """A page that edits one list of an event's (its extras, its schedule): the formset to draw, and whether it was just
    saved. ``comment`` is what the event's history calls the change. ``charges`` names a list that changes what the event
    costs, for ``tell_of_charges``."""
    if request.method != 'POST':
        return make_formset(instance=event), False
    set_revision_comment(comment, None)
    formset = make_formset(request.POST, request.FILES, instance=event)
    if not formset.is_valid():
        return formset, False
    formset.save()
    event.save()  # saving the event gives the change a revision in its history
    if charges and formset.has_changed():
        tell_of_charges(event, request.user, charges)
    return formset, True


@login_required
@require_POST
def rmcrew(request, id, user):
    """Take someone off the list of crew who came to an event (2012 events only)."""
    event = get_object_or_404(Event, pk=id)
    refused = refuse(request, event, 'events.edit_event_hours')
    if refused:
        return refused
    event.crew.remove(user)
    return HttpResponseRedirect(reverse("events:add-crew", args=(event.id,)))


@login_required
def assigncrew(request, id):
    """Who came to a 2012 event. A 2019 event's crew is on its page's Crew tab, so it goes there."""
    context = {'msg': "Edit crew"}

    event = get_object_or_404(BaseEvent, pk=id)
    if isinstance(event, Event2019):
        return HttpResponseRedirect(event.get_absolute_url() + "#crew")

    refused = refuse(request, event, 'events.edit_event_hours')
    if refused:
        return refused
    context['event'] = event

    if request.method == 'POST':
        formset = CrewAssign(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            return redirect(event)
    else:
        formset = CrewAssign(instance=event)

    context['formset'] = formset

    return render(request, 'form_crew_add.html', context)


@login_required
def hours_bulk_admin(request, id):
    """Everyone's hours on an event at once, for an officer. A crew chief's own way in is ``my.hours_bulk``."""
    event = get_object_or_404(BaseEvent, pk=id)
    # A closed event still takes hours: it may have closed by itself before everyone's were in.
    if not request.user.has_perm('events.edit_event_hours', event) or not can_view(request.user, event):
        raise PermissionDenied
    # Named after the button that leads here, on the event's page.
    return hours_bulk_page(request, event, event.get_absolute_url() + '#reports', msg="Edit hours", back_tab='reports',
                           oldevent=isinstance(event, Event))


def hours_bulk_page(request, event, back, **context):
    """Hours for many people at once, for an officer here and for a crew chief in ``my.hours_bulk``, who each check who
    may open it. Saving goes ``back``. The title is the button's that leads here: "Add hours" on a chief's Crew hours."""
    mk_hours_formset = inlineformset_factory(BaseEvent, Hours, formset=HoursFormSet, exclude=[])
    mk_hours_formset.form = curry_class(MKHoursForm, event=event, typed_by=request.user,
                                        offered=MKHoursForm.offered(event))
    if request.method == 'POST':
        formset = mk_hours_formset(request.POST, instance=event)
        if formset.is_valid():
            formset.save()
            if formset.has_changed():
                set_revision_comment("Changed the crew's hours", None)
                event.save()  # saving the event gives the change a revision in its history
            return HttpResponseRedirect(back)
    else:
        formset = mk_hours_formset(instance=event)
    return render(request, 'formset_hours_bulk.html', {'msg': "Add hours", 'event': event, 'formset': formset,
                                                       **context})


@login_required
def assignattach(request, id):
    """An event's files, from its Resources tab."""
    return _edit_files(request, id)


@login_required
def assignattach_external(request, id):
    """An event's files as its client edits them: only the files that came from clients, from My requests and back to
    it, and nobody is emailed."""
    return _edit_files(request, id, as_client=True)


def _edit_files(request, id, as_client=False):
    """The page that edits an event's files. Officers and the event's crew chiefs keep every file. A client keeps the
    ones that came from clients, and so does anyone on the client's page (``as_client``)."""
    event = get_object_or_404(BaseEvent, pk=id)
    refused = refuse(request, event, 'events.event_attachments')
    if refused:
        return refused
    ours = not as_client and (request.user.has_perm('events.event_attachments')
                              or crew.chief_event(request.user, event.pk) is not None)
    files = EventAttachment.objects.all() if ours else EventAttachment.objects.filter(externally_uploaded=True)
    att_formset = inlineformset_factory(BaseEvent, EventAttachment, formset=LinesInlineFormSet, exclude=[])
    att_formset.form = curry_class(AttachmentForm, event=event)

    if request.method == 'POST':
        set_revision_comment("Edited files", None)
        formset = att_formset(request.POST, request.FILES, instance=event, queryset=files)
        if formset.is_valid():
            uploaded(formset, request.user)
            if not ours:
                EventAttachment.objects.filter(pk__in=[file.pk for file in formset.new_objects]).update(
                    externally_uploaded=True)
            event.save()  # saving the event gives the change a revision in its history
            if as_client:
                return HttpResponseRedirect(reverse('my:requests'))
            if formset.has_changed() and not event.is_test:
                tell_of_files(event, request.user)
            return HttpResponseRedirect(event.get_absolute_url() + '#files')
    else:
        formset = att_formset(instance=event, queryset=files)
    return render(request, 'formset_crispy_attachments.html', {'event': event, 'formset': formset,
                                                               'back_tab': 'files'})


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
def extras(request, id):
    """A 2012 event's extras. A 2019 event's are on its services page (``lines.services``)."""
    context = {'msg': "Edit extras", 'back_tab': 'billing'}

    event = get_object_or_404(BaseEvent, pk=id)
    if isinstance(event, Event2019):
        return HttpResponseRedirect(reverse('events:services', args=[event.pk]))

    refused = refuse(request, event, 'events.adjust_event_charges')
    if refused:
        return refused
    context['event'] = event

    mk_extra_formset = inlineformset_factory(BaseEvent, ExtraInstance, form=ExtraForm, formset=LinesInlineFormSet)

    context['formset'], saved = _edit_rows(request, event, mk_extra_formset, "Edited extras", charges="Extras")
    if saved:
        return HttpResponseRedirect(event.get_absolute_url() + "#billing")

    if any(event.extrainstance_set.values_list('extra__disappear', flat=True)):
        messages.error(request, "Some of this event's extras are no longer offered. Delete those rows before changing "
                                "its extras. If that looks wrong, contact the webmaster.")
    return render(request, 'formset_crispy_extras.html', context)


@login_required
def oneoff(request, id):
    """An event's one-off charges."""
    context = {'msg': "Edit one-off charges", 'back_tab': 'billing'}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    refused = refuse(request, event, 'events.adjust_event_charges')
    if refused:
        return refused

    mk_oneoff_formset = inlineformset_factory(BaseEvent, EventArbitrary, formset=LinesInlineFormSet, exclude=[])

    context['formset'], saved = _edit_rows(request, event, mk_oneoff_formset, "Edited one-off charges",
                                           charges="One-off charges")
    if saved:
        return HttpResponseRedirect(event.get_absolute_url() + "#billing")
    return render(request, 'formset_crispy_arbitrary.html', context)


@login_required
def rentals(request, id):
    """An event's sub-rentals: gear LNL hires in for it and passes on to the client (the ``Rental`` model). Called
    sub-rentals on screen, since a rental is LNL's own gear going out (``docs/plans/equipment-rentals.md``)."""
    context = {'msg': "Edit sub-rentals", 'back_tab': 'billing'}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    refused = refuse(request, event, 'events.adjust_event_charges')
    if refused:
        return refused
    if not isinstance(event, Event2019):
        messages.error(request, "Can't add sub-rentals to 2012 events")
        return redirect(event)
    if not event.uses_new_discounts:
        messages.error(request, 'Sub-rentals need the new discounts and fees turned on for this event.')
        return redirect(event)

    mk_rental_formset = inlineformset_factory(BaseEvent, Rental, form=RentalForm, formset=LinesInlineFormSet)

    context['formset'], saved = _edit_rows(request, event, mk_rental_formset, "Edited sub-rentals", charges="Sub-rentals")
    if saved:
        return HttpResponseRedirect(event.get_absolute_url() + "#billing")
    return render(request, 'formset_crispy_rentals.html', context)


@login_required
def occurrences(request, id):
    """An event's parts (occurrences), its Schedule tab's list."""
    context = {'msg': "Edit schedule", 'back_tab': 'schedule'}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    refused = refuse(request, event, 'events.edit_event_times')
    if refused:
        return refused

    mk_occurrence_formset = inlineformset_factory(BaseEvent, EventOccurrence, formset=LinesInlineFormSet, exclude=[],
                                                 form=EventOccurrenceForm)

    context['formset'], saved = _edit_rows(request, event, mk_occurrence_formset, "Edited occurrences")
    if saved:
        return HttpResponseRedirect(event.get_absolute_url() + "#schedule")
    return render(request, 'formset_crispy_occurrences.html', context)


@login_required
def places(request, id):
    """ The other places an event uses: rain, alternate, load-in, storage """
    event = get_object_or_404(BaseEvent, pk=id)
    refused = refuse(request, event, 'events.edit_event_text')
    if refused:
        return refused
    mk_places = inlineformset_factory(BaseEvent, EventLocation, form=EventLocationForm, formset=EventLocationFormSet,
                                      exclude=[])
    shown = event.places.exclude(role__purpose=LocationRole.Purpose.MAIN)
    formset = mk_places(request.POST or None, instance=event, queryset=shown)
    if request.method == 'POST' and formset.is_valid():
        set_revision_comment("Edited places", None)
        formset.save()
        event.save()  # saving the event gives the change a revision in its history
        return HttpResponseRedirect(event.get_absolute_url() + "#schedule")
    return render(request, 'formset_crispy_places.html', {'msg': "Edit other places", 'event': event, 'formset': formset,
                                                           'back_tab': 'schedule'})


@login_required
@require_POST
def rain_plan(request, id):
    """ Call the rain plan, or call it off. Officers and the event's LNL contact can. The crew and the VP's list are
    told; the client isn't, so whoever calls it should tell them. """
    event = get_object_or_404(BaseEvent, pk=id)
    if not request.user.has_perm('events.call_rain_plan', event) or not can_view(request.user, event):
        raise PermissionDenied
    place = rain_place(event)
    if place is None or event.state not in TO_COME:
        messages.error(request, "No rain plan to call.")
        return redirect(event)
    on = request.POST.get('on') == '1'
    if place.active != on:
        set_revision_comment("Rain plan called" if on else "Rain plan called off", None)
        now_in = call_rain_plan(event, request.user, on)
        subject = "%s: %s" % ("Rain plan" if on else "Rain plan called off", event.event_name)
        body = '"%s" is now in %s.' % (event.event_name, now_in)
        tell_crew(event, subject, body)
        if not event.is_test:
            tell_exec(subject, '%s\n\n%s' % (body, link_to(event)))
        messages.info(request, "The event is now in %s. The crew are being told. The client isn't, so tell them."
                      % now_in)
    return redirect(event)


@login_required
@require_POST
def set_counts_as(request, id):
    """Count one event under another client category, with a reason, or clear it. From its Billing tab.

    Allowed on a closed event: it changes no money and nothing about what happened, only which figures it is added up
    in, as its client's own category does for closed events."""
    if not request.user.has_perm('events.edit_event_fund'):
        raise PermissionDenied
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view(request.user, event)
    back = reverse('events:detail', args=[event.pk]) + '#billing'
    if event.lnl_own:
        messages.error(request, "This event is ticked LNL's own, so it counts as LNL's own. Untick that first.")
        return HttpResponseRedirect(back)
    form = CountsAsForm(request.POST, event=event)
    if not form.is_valid():
        messages.error(request, ' '.join(error for errors in form.errors.values() for error in errors))
        return HttpResponseRedirect(back)
    category = form.cleaned_data['category']
    event.category_override = category
    event.category_reason = form.cleaned_data['reason'] if category else ''
    set_revision_comment('Counts as: %s' % (category or 'as its client'), None)
    event.save(update_fields=['category_override', 'category_reason'])
    messages.success(request, 'This event now counts as %s.' % (category or 'its client does'))
    return HttpResponseRedirect(back)


def why_no_worktag(event):
    """Why the event can't take a fund and worktag now, in the words the client reads, or ``None`` if it can."""
    if event.closed:
        return "This event is closed, so its worktag can't be changed."
    if not event.reviewed:
        return 'LNL is still working out the bill. Enter your worktag once it arrives.'
    # Imported here rather than at the top: finance already imports the events models.
    from finance.billing import isd_made
    from finance.calculators import latest_bill
    # A second bill is a correction, which needs a worktag whatever became of the first.
    bill = latest_bill(event)
    if bill is None:
        return "There's no bill yet. Enter your worktag once it arrives."
    if bill.date_paid:
        return 'This event is already paid.'
    if not event.billings.exists():
        return 'This event is on a bill with others. Contact the Treasurer to pay it.'
    if isd_made(event, bill):
        return 'The Internal Service Delivery is already in Workday, so the worktag can no longer be changed here.'
    return None


class WorkdayEntry(HasPermOrTestMixin, LoginRequiredMixin, UpdateView):
    """The client's bill payment form: which Workday fund and worktag LNL should charge for an event.

    Open to anyone who may edit the client's billing, or to anyone with the link the bill email carries
    (``?verification=`` plus ``Event2019.workday_form_hash``). Sending it adds
    nobody to the client. Only for an event that is reviewed and has a bill of its own, not one on a multi-bill, and is
    not yet paid, closed or entered into Workday (``why_no_worktag``). Saving emails the Treasurer and updates the client's
    fund and worktag on file, unless the new fund would switch the client between student org and department.
    """
    model = Event2019
    form_class = WorkdayForm
    template_name = "form_crispy_workday.html"
    perms = 'events.edit_org_billing'

    def get_object(self, queryset=None):
        """The event, read once for the checks and for the form."""
        if not hasattr(self, '_event'):
            self._event = super().get_object(queryset)
        return self._event

    def get_context_data(self, **kwargs):
        """The page says what the event comes to twice and shows its price in parts, so its prices are read once. The
        form changes none of them."""
        pricing.load([self.object])
        return super().get_context_data(**kwargs)

    def user_passes_test(self, request, *args, **kwargs):
        obj = self.get_object()
        return request.user.has_perm(self.perms, obj.org_to_be_billed) or constant_time_compare(
            request.GET.get('verification', ''), obj.workday_form_hash)

    def get_initial(self):
        """
        The client's fund and worktag on file, for an event that has none of its own yet.

        Always write into the copy ``super().get_initial()`` returns. ``self.initial`` is the class's own dict, shared
        by every request the worker serves, so a client's fund written there shows on the next client's form.
        """
        initial = super().get_initial()
        org = self.object.org_to_be_billed
        if org is None:
            return initial
        if self.object.workday_fund is None:
            initial['workday_fund'] = org.workday_fund
        if self.object.worktag is None:
            initial['worktag'] = org.worktag
        return initial

    def dispatch(self, request, *args, **kwargs):
        # Nothing about the event is said until it is clear they may open the form; the mixins send the rest away.
        if not (request.user.is_authenticated
                and (request.user.has_perm(self.perms) or self.user_passes_test(request))):
            if request.user.is_authenticated and 'verification' in request.GET:
                # The key of a bill email, which changes once a worktag is in. Nothing about the event is said
                return render(request, 'event_pay_link_old.html', {
                    'status': 403, 'error_message': "Forbidden", 'treasurer': ClubDetails.load().treasurer_email}, status=403)
            return super().dispatch(request, *args, **kwargs)
        self.object = self.get_object()
        # What the client sent last time, read now: by the time form_valid runs, the form has already copied the new
        # values onto the event. Only this form sets the worktag, so a worktag on the event is what says the form was
        # filled out before. The fund alone can be on the event without one.
        self.previous = {name: getattr(self.object, name) for name in WorkdayForm.Meta.fields}
        self.previous_entered_by = self.object.workday_entered_by
        self.is_update = bool(self.object.worktag)
        why_not = why_no_worktag(self.object)
        if why_not:
            messages.error(request, why_not)
            return HttpResponseRedirect(self.get_success_url())
        if self.is_update and request.method == 'GET':
            messages.info(request, 'This bill payment form has already been filled out by {}. '
                                   'You are editing it.'.format(self.object.workday_entered_by or 'someone'))
        return super().dispatch(request, *args, **kwargs)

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
        messages.success(self.request, 'Billing info received. Approve the Internal Service Delivery in Workday when '
                                       'it arrives.', extra_tags='success')
        return super().form_valid(form)

    def email_treasurer(self, form):
        """
        Tell the Treasurer the workday info has arrived and the ISD can be created, or, when the client is editing
        info they already sent, exactly what changed.

        The worktag and comments are typed by the client; the email template escapes them.
        """
        def shown(name, value):
            if name == 'workday_fund':
                value = dict(form.fields[name].choices).get(value, value)
            return value if value not in (None, '') else '(blank)'

        if self.is_update:
            changes = ['{}: {} → {}'.format(form[name].label, shown(name, self.previous[name]),
                                            shown(name, getattr(self.object, name)))
                       for name in WorkdayForm.Meta.fields
                       if (self.previous[name] or None) != (getattr(self.object, name) or None)]
            subject = 'Workday info changed'
            body = '{} updated the Workday billing info for this event. It had been entered by {}.\n\n'.format(
                self.request.user, self.previous_entered_by or 'nobody on record')
            body += 'Changed:\n' + '\n'.join(changes) if changes else 'Nothing was changed.'
        else:
            subject = 'Worktag received: {}'.format(self.object.event_name)
            body = '{} entered the Workday billing info for this event. It is ready for an Internal Service ' \
                   'Delivery.\n\n'.format(self.request.user)
            body += '\n'.join('{}: {}'.format(form[name].label, shown(name, getattr(self.object, name)))
                              for name in WorkdayForm.Meta.fields)
        later(EventEmailGenerator(event=self.object, subject=subject, body=body,
                                  to_emails=ClubDetails.load().treasurer_email).send)

    def get_success_url(self):
        """The event, or a page of their own for whoever was passed the link and can't open the event."""
        return self.object.get_absolute_url() if can_view(self.request.user, self.object) else reverse('my:requests')
