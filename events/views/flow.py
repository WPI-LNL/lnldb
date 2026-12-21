"""An event after it is requested: its details, hours, and the event page itself. The pages that change its status are in
``steps.py``, positions and check-in in ``crew.py``, and reports in ``reports.py``.

- **Details:** files, extras, one-offs, rentals, occurrences, other places and the rain plan, and the calendar file.
- **Hours** typed in by an officer or crew chief (``hours_bulk_admin``), and the crew list of a 2012 event.
- **The event page** (``viewevent``, template ``uglydetail.html``).
- **The client's Workday form** (``WorkdayEntry``), where a client tells LNL which fund and worktag to charge.

Most views check an object permission (``request.user.has_perm('events.x', event)``); the rules behind those are in
``events/perms.py``. A closed event refuses every change except hours and reports.
"""
import datetime

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, prefetch_related_objects
from django.forms.models import inlineformset_factory
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.generic import UpdateView
from django.views.decorators.http import require_GET, require_POST
from reversion.models import Version

from accounts.models import UserPreferences
from data.views import serve_file
from data.forms import LinesInlineFormSet
from emails.generators import (EventEmailGenerator)
from events.forms import (
    AttachmentForm, CrewAssign, ExtraForm, PullItemForm, RentalForm, MKHoursForm,
                          WorkdayForm, EventLocationForm,
                          EventLocationFormSet, EventOccurrenceForm, HoursFormSet
)
from events.notices import tell_crew
from events import checkin as checkin_rules
from events import clients, crew, documents, pricing, reports, surveys
from events.places import call_rain_plan, rain_place
from events.progress import next_step, tab_flags
from events.states import UNDECIDED, State
from events.tell import later
from events.visibility import can_view
from events.models import (BaseEvent, CrewNote, CrewSignup, Event,
                           Event2019, EventArbitrary, EventAttachment, EventLocation, LocationRole, ExtraInstance, Hours,
                           Position, Rental, EventOccurrence, ServiceInstance, StatusChange, rows_of, with_2012)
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
@require_POST
def rmcrew(request, id, user):
    """Take someone off the list of crew who came to an event (2012 events only)."""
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

    mk_hours_formset = inlineformset_factory(BaseEvent, Hours, formset=HoursFormSet, exclude=[])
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

    att_formset = inlineformset_factory(BaseEvent, EventAttachment, formset=LinesInlineFormSet, exclude=[])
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
                subject = "Event files changed"
                email_body = "%s changed this event's files." % request.user.get_full_name()
                later(EventEmailGenerator(event=event, subject=subject, to_emails=to, body=email_body).send)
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

    mk_att_formset = inlineformset_factory(Event, EventAttachment, formset=LinesInlineFormSet, exclude=[])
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
    """A 2012 event's extras. A 2019 event's are on its services page (``lines.services``)."""
    context = {'msg': "Extras"}

    event = get_object_or_404(BaseEvent, pk=id)
    if isinstance(event, Event2019):
        return HttpResponseRedirect(reverse('events:services', args=[event.pk]))

    if not (request.user.has_perm('events.adjust_event_charges') or
            request.user.has_perm('events.adjust_event_charges', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    context['event'] = event

    mk_extra_formset = inlineformset_factory(BaseEvent, ExtraInstance, formset=LinesInlineFormSet, exclude=[])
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
        messages.add_message(request, messages.ERROR, "Some of this event's extras are no longer offered. Delete "
                                                      "those rows before changing its extras. If that looks wrong, "
                                                      "contact the webmaster.")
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

    mk_oneoff_formset = inlineformset_factory(BaseEvent, EventArbitrary, formset=LinesInlineFormSet, exclude=[])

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
    """An event's sub-rentals: gear LNL hires in for it and passes on to the client (the ``Rental`` model). Called
    sub-rentals on screen, since a rental is LNL's own gear going out (``docs/plans/equipment-rentals.md``)."""
    context = {'msg': "Sub-rentals"}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    if not (request.user.has_perm('events.adjust_event_charges') or
            request.user.has_perm('events.adjust_event_charges', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if not isinstance(event, Event2019):
        messages.add_message(request, messages.ERROR, "Can't add sub-rentals to 2012 events")
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    if not event.uses_new_discounts:
        messages.add_message(request, messages.ERROR, 'Sub-rentals need the new discounts and fees turned on for '
                                                      'this event.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    mk_rental_formset = inlineformset_factory(BaseEvent, Rental, form=RentalForm, formset=LinesInlineFormSet)

    if request.method == 'POST':
        set_revision_comment("Edited sub-rentals", None)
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
    context = {'msg': "Schedule"}

    event = get_object_or_404(BaseEvent, pk=id)
    context['event'] = event

    if not (request.user.has_perm('events.edit_event_times') or
            request.user.has_perm('events.edit_event_times', event)):
        raise PermissionDenied
    if event.closed:
        messages.add_message(request, messages.ERROR, 'Event is closed.')
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))

    mk_occurrence_formset = inlineformset_factory(BaseEvent, EventOccurrence, formset=LinesInlineFormSet, exclude=[],
                                                 form=EventOccurrenceForm)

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
                                      exclude=[])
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
        messages.add_message(request, messages.ERROR, "No rain plan to call.")
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    on = request.POST.get('on') == '1'
    if place.active != on:
        set_revision_comment("Rain plan called" if on else "Rain plan called off", None)
        now_in = call_rain_plan(event, request.user, on)
        tell_crew(event, "%s: %s" % ("Rain plan" if on else "Rain plan called off", event.event_name),
                  '"%s" is now in %s.' % (event.event_name, now_in))
        messages.add_message(request, messages.INFO, "The event is now in %s. The crew are being told. The client "
                                                     "isn't, so tell them." % now_in)
    return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))


def schedule_by_day(event):
    """
    The event page's Schedule tab. First, its parts under the day each starts, in time order: the list a phone and a
    printout show. Second, what its hour-by-hour grid draws (``static/js/event-schedule.js``), or None for an event
    whose time isn't known yet and has no parts: each part as a block, and the event's own run shaded behind them, or
    drawn as the one block when it has no parts. The grid opens on the first day anything starts, as many days wide
    as everything runs (a week at most, then arrows), and shows only the hours that have something in them, with an
    hour to spare either side.
    """
    parts = sorted(rows_of(event.occurrences, 'location'), key=lambda part: part.start)
    by_day = {}
    for part in parts:
        by_day.setdefault(timezone.localtime(part.start).date(), []).append(part)
    days = [{'date': day, 'parts': day_parts} for day, day_parts in sorted(by_day.items())]
    if not parts and event.time_unknown:
        return days, None

    def block(name, start, end, **more):
        # Local times with no zone, as the calendar feeds send them (events.cal): FullCalendar has no zones of its own.
        return {'title': name, 'start': timezone.make_naive(start).isoformat(),
                'end': timezone.make_naive(end).isoformat(), **more}

    def place(part):
        return str(part.location) if part.location_id and part.location_id != event.location_id else ''
    if parts:
        blocks = [block(part.name, part.start, part.end,
                        extendedProps={'place': place(part), 'off': not part.display_on_cal},
                        classNames=['lnl-part'] + ([] if part.display_on_cal else ['lnl-part-off'])) for part in parts]
        blocks.append(block(event.event_name, event.datetime_start, event.datetime_end, display='background',
                            classNames=['lnl-run']))
    else:
        blocks = [block(event.event_name, event.datetime_start, event.datetime_end, classNames=['lnl-part'])]
    spans = [(timezone.localtime(part.start), timezone.localtime(part.end)) for part in parts] or [
        (timezone.localtime(event.datetime_start), timezone.localtime(event.datetime_end))]
    first, last, early, late = None, None, 24, 0
    for start, end in spans:
        end = max(start, end)
        midnight = end.time() == datetime.time(0) and end.date() > start.date()  # ends as the day does
        last_day = (end - datetime.timedelta(days=1)).date() if midnight else end.date()
        first = min(first or start.date(), start.date())
        last = max(last or last_day, last_day)
        if last_day > start.date():  # runs overnight: every hour of the day can hold some of it
            early, late = 0, 24
        else:
            early = min(early, start.hour)
            late = max(late, 24 if midnight else end.hour + (1 if end.minute or end.second else 0))
    return days, {
        'first': first.isoformat(), 'days': min((last - first).days + 1, 7),
        'from': '%02d:00:00' % max(early - 1, 0), 'to': '%02d:00:00' % min(max(late + 1, early + 2), 24),
        'blocks': blocks,
    }


@login_required
def viewevent(request, id):
    """ View event details """
    context = {}
    event = get_object_or_404(BaseEvent.objects.select_related(
        'kind', 'location__building', 'contact', 'submitted_by', 'lnl_contact', 'billing_org'), pk=id)
    check_can_view(request.user, event)
    sees_prices = request.user.has_perm('events.view_event_billing', event)
    # What the page reads again and again, loaded once. It only shows the event, so nothing here can go stale.
    prefetch_related_objects(
        [event], 'org', 'occurrences__location', 'ccreport_set', 'billings__billingemail_set',
        'multibillings__multibillingemail_set', 'pull_list__source',
        Prefetch('positions', Position.objects.select_related('person', 'from_group')
                 .prefetch_related('occurrences', 'areas__category')),
        Prefetch('signups', CrewSignup.objects.select_related('person').prefetch_related('occurrences')),
        Prefetch('status_changes', StatusChange.objects.select_related('by')),
        Prefetch('attachments', EventAttachment.objects.select_related('uploaded_by')),
        Prefetch('crew_notes', CrewNote.objects.select_related('author')),
        Prefetch('places', EventLocation.objects.select_related('location', 'role')),
        Prefetch('serviceinstance_set', ServiceInstance.objects.select_related('service__category')
                 .prefetch_related('answers__prompt')),
        Prefetch('extrainstance_set', ExtraInstance.objects.select_related('extra__category')))
    if sees_prices or event.extrainstance_set.all():  # an extra is listed with its price
        pricing.load([event])
    with_2012([event])

    context['event'] = event
    context['next_step'] = next_step(event)
    context['steps'] = buttons(request.user, event)
    context['rain'] = rain_place(event)
    if event.rescheduled and event.copied_from and can_view(request.user, event.copied_from):
        context['replaces'] = event.copied_from
    context['replaced_by'] = [copy for copy in event.copies.filter(rescheduled=True) if can_view(request.user, copy)]
    context['can_call_rain'] = event.state in (*UNDECIDED, State.CONFIRMED)
    context['tab_flags'] = tab_flags(event)
    context['schedule_days'], context['schedule_grid'] = schedule_by_day(event)
    # Not .get_unique(): it skips versions where only a related row (a service, an extra) changed.
    context['history'] = Version.objects.get_for_object(event).select_related('revision__user').defer('serialized_data')
    context['hours'] = event.hours.select_related('user', 'category', 'service__category', 'typed_by')
    context['positions'] = list(event.positions.all())
    came = {row.person.pk: row for row in crew.turnout(event)} if isinstance(event, Event2019) else {}
    context['chief_rows'] = [(row, came.get(row.person_id)) for row in context['positions'] if row.is_chief]
    context['assigned_rows'] = [(row, came.get(row.person_id)) for row in context['positions'] if not row.is_chief]
    context['stagehand_rows'] = [(signup, came.get(signup.person_id)) for signup in event.signups.all()]
    context['walk_ups'] = [row for row in came.values() if row.who == 'walk-up']
    context['checkin_open'] = isinstance(event, Event2019) and checkin_rules.opens_at(event) <= timezone.now()
    context['edits_services'] = not event.closed and (request.user.has_perm('events.adjust_event_charges', event)
                                                      or request.user.has_perm('events.edit_event_text', event))
    # A rental of LNL's gear has no services: its Gear tab lists what it is charged for instead
    context['priced_by_gear'] = isinstance(event, Event2019) and event.kind.priced_by_gear
    context['out_and_back'] = context['priced_by_gear']
    context['still_out'] = crew.still_out(event) if context['priced_by_gear'] else []
    context['edits_gear'] = context['priced_by_gear'] and not event.closed and \
        request.user.has_perm('events.adjust_event_charges', event)
    context['can_sign_up'] = crew.can_sign_up(request.user, event)
    context['signed_up'] = any(signup.person_id == request.user.pk for signup in event.signups.all())
    context['on_crew'] = crew.on_crew(request.user, event)
    context['pull_places'] = crew.pull_list_by_place(event)
    context['can_pull'] = context['on_crew'] and not event.closed
    if context['can_pull']:
        context['pull_form'] = PullItemForm.for_adding(event)
    # One button for reports: a chief's own until it is in, then the Edit beside it is the way back. Officers add
    # anyone's, their own included, on the same page. A report on the whole group has no Edit here, so the button stays.
    own_in = any(report.crew_chief_id == request.user.pk and not report.draft for report in event.ccreport_set.all())
    if reports.is_chief(request.user, event) and not own_in:
        context['report_button'] = ('Write your report', reports.write_url(event=event), 'pencil')
    elif request.user.has_perm('events.add_event_report'):
        context['report_button'] = ('Add report', reverse('events:reports:new', args=[event.pk]), 'plus-lg')
    context['can_note'] = reports.may_note(request.user, event)
    context['my_note'] = next((note for note in event.crew_notes.all() if note.author_id == request.user.pk), None)
    if event.group_id and event.datetime_end < timezone.now():
        context['group_reports'] = [duty for duty in reports.missing(event__group=event.group_id) if duty.group]
    if isinstance(event, Event2019):
        context['checked_in'] = event.crew_attendance.filter(active=True).select_related('user')
        context['forgotten'] = crew.forgotten(event)

    if event.serviceinstance_set.all():
        # (services, extras) for each category that has either.
        booked = {}
        for line in event.serviceinstance_set.all():
            booked.setdefault(line.service.category, ([], []))[0].append(line)
        for line in event.extrainstance_set.all():
            booked.setdefault(line.extra.category, ([], []))[1].append(line)
        context['categorized_services_and_extras'] = {
            category.name: booked[category] for category in sorted(booked, key=lambda c: (c.order, c.name))}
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
    if sees_prices:
        context['documents'] = documents.history(event)
        context['revised_quote'] = documents.revised_quote(event)
        context['stale_quote'] = documents.stale_quote(event)
        context['sends_documents'] = request.user.has_perm('events.send_event_documents') and documents.can_quote(event)
        context['price_problems'] = pricing.problems(event)
        if request.user.has_perm('events.edit_event_fund'):
            context['sga_warning'] = clients.sga_warning(event)
        context['loose_lines'] = pricing.loose_lines(event)

    return render(request, 'uglydetail.html', context)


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
        return request.user.has_perm(self.perms, obj.org_to_be_billed) or constant_time_compare(
            request.GET.get('verification', ''), obj.workday_form_hash)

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
            messages.add_message(request, messages.ERROR, 'The Internal Service Delivery is already in Workday, so '
                                                          'the worktag can no longer be changed here.')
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
        messages.success(self.request, 'Billing info received. Approve the Internal Service Delivery in Workday when '
                                       'it arrives.', extra_tags='success')
        return super(WorkdayEntry, self).form_valid(form)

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
            body = '{} updated the workday billing info for this event. It had been entered by {}.\n\n'.format(
                self.request.user, self.previous_entered_by or 'nobody on record')
            body += 'Changed:\n' + '\n'.join(changes) if changes else 'Nothing was changed.'
        else:
            subject = 'Worktag Received: {}'.format(self.object.event_name)
            body = '{} entered the workday billing info for this event. It is ready for an Internal Service ' \
                   'Delivery.\n\n'.format(self.request.user)
            body += '\n'.join('{}: {}'.format(form[name].label, shown(name, getattr(self.object, name)))
                              for name in WorkdayForm.Meta.fields)
        later(EventEmailGenerator(event=self.object, subject=subject, to_emails=settings.EMAIL_TARGET_T, body=body).send)

    def get_success_url(self):
        """The event, or a page of their own for whoever was passed the link and can't open the event."""
        return self.object.get_absolute_url() if can_view(self.request.user, self.object) else reverse('my:workorders')
