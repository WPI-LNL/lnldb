"""An event after it is requested: its details, hours, and the event page itself. The pages that change its status are in
``steps.py``, positions and check-in in ``crew.py``, and reports in ``reports.py``.

- **Details:** files, extras, one-offs, rentals, occurrences, other places and the rain plan, and the calendar file.
- **Hours** typed in by an officer or crew chief (``hours_bulk_admin``), and the crew list of a 2012 event.
- **The event page** (``viewevent``, template ``uglydetail.html``).
- **The client's Workday form** (``WorkdayEntry``), where a client tells LNL which fund and worktag to charge.

Most views check an object permission (``request.user.has_perm('events.x', event)``); the rules behind those are in
``events/perms.py``. A closed event refuses every change here except hours and what it counts as (``set_counts_as``).
"""
import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, prefetch_related_objects
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.generic import UpdateView
from django.views.decorators.http import require_GET, require_POST
from reversion.models import Version

from accounts.perms import open_profiles
from data.models import ClubDetails
from data.views import serve_file
from data.forms import LinesInlineFormSet
from emails.generators import EventEmailGenerator
from events.forms import (AttachmentForm, CountsAsForm, CrewAssign, EventLocationForm, EventLocationFormSet,
                          EventOccurrenceForm, ExtraForm, HoursFormSet, MKHoursForm, PullItemForm, RentalForm, WorkdayForm)
from events.notices import tell_crew
from events import checkin as checkin_rules
from events import clients, crew, documents, pricing, reports, surveys
from events.edits import tell_of_charges, tell_of_files
from events.places import call_rain_plan, rain_place
from events.progress import clients_next_step, next_step, tab_flags
from events.states import SETTLED, State, TO_COME
from events.tell import later, link_to, tell_exec
from events.visibility import can_view
from events.models import (BaseEvent, CrewNote, CrewSignup, Event,
                           Event2019, EventArbitrary, EventAttachment, EventLocation, LocationRole, ExtraInstance, Hours,
                           Position, Rental, EventOccurrence, ServiceInstance, StatusChange, rows_of, with_2012)
from helpers.challenges import is_officer_or_superuser
from helpers.mixins import HasPermOrTestMixin, LoginRequiredMixin
from helpers.revision import set_revision_comment
from helpers.util import curry_class
from .access import check_can_view, refuse
from .documents import can_read
from .files import uploaded
from .steps import buttons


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
    """
    - Pre-2019 Events: Assign crew members to an event
    - Newer Events: Redirect to crew list
    """
    context = {'msg': "Edit crew"}

    event = get_object_or_404(BaseEvent, pk=id)

    # A 2019 event's crew is on its page's Crew tab.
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
    """ Update crew member hours in bulk """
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
    """ Update attachments for an event (file uploads) """
    return _edit_files(request, id)


@login_required
def assignattach_external(request, id):
    """ Update attachments for an event (client-view): only the files that came from clients, from My requests and
    back to it, and nobody is emailed. """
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
    """ This form is for adding oneoff fees to an event """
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
    """ This form is for editing event occurrences """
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


def _more_links(user, event):
    """The links that head the event page's More menu, for this person: each a dict of ``label``, ``url``, ``icon`` and
    ``new_tab``. The unusual steps (``steps.buttons``) go under them, and with neither the menu is left out."""
    links = []
    if getattr(event, 'event_id', None):  # only a 2019 event has one, once 25Live knows it
        links.append({'label': "Open in 25Live", 'icon': 'box-arrow-up-right', 'new_tab': True,
                      'url': 'https://25live.collegenet.com/pro/wpi#!/home/event/%s/details' % event.event_id})
    if isinstance(event, Event2019) and (user.has_perm('events.make_slide_decks')
                                         or user.has_perm('events.make_crew_calls')):
        links.append({'label': "Picture for calls and slides", 'url': reverse('events:picture-edit', args=[event.pk]),
                      'icon': 'image'})
    if not getattr(event, 'night', None):  # attached already, the header says which night, with Change
        if user.has_perm('projection.change_filmshowing'):
            links.append({'label': "Attach to a film showing", 'icon': 'collection-play',
                          'url': reverse('projection:event-film-showing', args=[event.pk])})
        if user.has_perm('projection.add_filmshowing') and event.has_projection:
            links.append({'label': "Make a film showing from this event", 'icon': 'plus-lg',
                          'url': reverse('projection:film-showing-new') + '?from=%d' % event.pk})
    if user.has_perm('events.add_raw_event'):
        links.append({'label': "Duplicate", 'url': reverse('events:duplicate', args=[event.pk]), 'icon': 'copy'})
    return links


def _in_calendar(user, event):
    """``crew`` when the job already puts the event in their calendar as crew, ``follow`` when they asked for it (Add to
    my calendar), or None."""
    from accounts.models import UserPreferences
    if any(position.person_id == user.pk for position in event.positions.all()) \
            and not UserPreferences.objects.filter(user=user, crew_invites=False).exists():
        return 'crew'
    return 'follow' if event.followers.filter(person=user).exists() else None


@login_required
def viewevent(request, id):
    """The event page. Its tabs are ``partials/_event_tab_*.html``, and each function below gathers what one of
    them draws."""
    event = get_object_or_404(BaseEvent.objects.select_related(
        'kind', 'location__building', 'contact', 'submitted_by', 'lnl_contact', 'billing_org'), pk=id)
    user = request.user
    _load_people(event)
    check_can_view(user, event)
    sees_prices = user.has_perm('events.view_event_billing', event)
    _load_event_page(event, sees_prices)
    context = {
        'event': event, 'next_step': next_step(event), 'steps': buttons(user, event),
        'settled': event.state in SETTLED, 'tab_flags': tab_flags(event),
        'as_client': _as_client(user, event),
        # Not .get_unique(): it skips versions where only a related row (a service, an extra) changed.
        'history': list(Version.objects.get_for_object(event).select_related('revision__user').defer('serialized_data')),
        **_when_and_where(user, event), **_crew_tab(user, event), **_services_tab(user, event), **_gear_tab(user, event),
        **_reports_tab(user, event), **_books(user, event)}
    if sees_prices:
        context.update(_billing_tab(user, event))
    if context['as_client']:
        context.update(_in_clients_words(user, event, context))
    context['sees_survey'] = surveys.may_see_results(user, event)
    if context['sees_survey']:
        context['survey'] = surveys.results(event)
        context['survey_plan'] = surveys.plan(event)
    context['more_links'] = _more_links(user, event)
    context['in_calendar'] = _in_calendar(user, event)
    context['opens'] = open_profiles(user, _people_named(event, context))
    return render(request, 'uglydetail.html', context)


def _people_named(event, context):
    """Everyone the page's lists name, so whose profile opens for the reader is asked once for them all."""
    return [
        *(row.person for row in context['positions']), *(signup.person for signup, _ in context['stagehand_rows']),
        *(row.person for row in context['walk_ups']), *(record.user for record in context.get('checked_in', ())),
        *(record.user for record in context.get('forgotten', ())),
        *(who for hour in context['hours'] for who in (hour.user, hour.typed_by)),
        *(duty.person for duty in context.get('group_reports', ())),
        *(change.by for change in event.status_changes.all()), *(version.revision.user for version in context['history']),
        *(file.uploaded_by for file in event.attachments.all()),
        *(document.sent_by for document in context.get('documents', ()))]


def _as_client(user, event):
    """Whether they read the event's page as its client: someone who asked for it, or one of its clients' or payer's
    people. Never an officer, nor anyone else who sees every event's billing, who may have entered it for its client, nor
    its crew chief before the review, who has things to do on it."""
    if is_officer_or_superuser(user) or user.has_perm('events.view_event_billing'):
        return False
    if event.state != State.REVIEWED and reports.is_chief(user, event):
        return False
    if user.pk in (event.contact_id, event.submitted_by_id):
        return True
    clients = [*event.org.all(), *([event.billing_org] if event.billing_org else [])]
    return any(org.user_in_charge_id == user.pk or user in org.associated_users.all() for org in clients)


def _in_clients_words(user, event, context):
    """What a client's page says instead: where the event stands in words for them, and none of what officers and crew
    still have to do, such as a chief to find, a report that is due, a price to fix or a quote to make again. Gear that
    isn't back stays, since they are who has it."""
    pay = None
    if event.state == State.REVIEWED and not event.not_ours:
        step, pay = _clients_step(user, event)
        if event.costs_billed:  # as next_step says it
            step = (step[0], 'Canceled. ' + step[1])
    else:
        step = clients_next_step(event)
    if pay:
        context['steps']['main'].insert(0, pay)
    return {'next_step': step, 'tab_flags': {name: words for name, words in context['tab_flags'].items() if name == 'gear'},
            'stale_quote': None, 'price_problems': [], 'loose_lines': []}


def _clients_step(user, event):
    """What ``next_step`` says once an event is reviewed, in words for its client, and a button to the Workday form for
    whoever it is open to: ``((tone, sentence), button or None)``."""
    from finance.billing import CREATE_ISD, PAID, READY, WAITING_ON_APPROVAL, WAITING_ON_CLIENT, stage_of
    stage = stage_of(event)
    # Asked as the form itself does. A multi-bill's events have no form of their own.
    pays = isinstance(event, Event2019) and user.has_perm(WorkdayEntry.perms, event.org_to_be_billed)
    form_open = pays and why_no_worktag(event) is None

    def button(label, style):
        return {'label': label, 'url': reverse('events:worktag-form', args=[event.pk]), 'style': style}

    if stage == READY:
        return ('waiting', "LNL is preparing the bill."), None
    if stage == WAITING_ON_CLIENT:
        if form_open:
            return ('attention', "Bill sent. Enter your worktag to pay it."), button("Pay with Workday", 'btn-primary')
        if pays:
            return ('attention', "Bill sent, with other events on it. Contact the Treasurer to pay it."), None
        return ('waiting', "Bill sent. Not paid yet."), None
    if stage == CREATE_ISD:
        return (('waiting', "Worktag received. LNL charges it in Workday next."),
                button("Change worktag", 'btn-outline-secondary') if form_open else None)
    if stage == WAITING_ON_APPROVAL:
        return ('waiting', "Waiting for the Internal Service Delivery to be approved in Workday."), None
    if stage == PAID:
        return ('done', "Paid."), None
    return ('done', "Nothing to pay."), None


def _load_people(event):
    """The event's clients and crew, loaded before anything asks who this person is to it. The permission rules
    (``events/perms.py``) read the rows that came with an event, and ask the database once for each client when they
    didn't, which someone with no site-wide permission pays for."""
    prefetch_related_objects(
        [event], 'org__associated_users', Prefetch('positions', Position.objects.select_related('person', 'from_group')
                                 .prefetch_related('occurrences', 'areas__category')))


def _load_event_page(event, sees_prices):
    """Load once what the event page reads again and again. It only shows the event, so nothing here can go stale."""
    prefetch_related_objects(
        [event], 'occurrences__location', 'ccreport_set', 'billings__billingemail_set',
        'multibillings__multibillingemail_set', 'multibillings__events', 'pull_list__source',
        Prefetch('signups', CrewSignup.objects.select_related('person').prefetch_related('occurrences')),
        Prefetch('status_changes', StatusChange.objects.select_related('by')),
        Prefetch('attachments', EventAttachment.objects.select_related('uploaded_by')),
        Prefetch('crew_notes', CrewNote.objects.select_related('author')),
        Prefetch('places', EventLocation.objects.select_related('location', 'role')),
        Prefetch('serviceinstance_set', ServiceInstance.objects.select_related('service__category')
                 .prefetch_related('answers__prompt')),
        Prefetch('extrainstance_set', ExtraInstance.objects.select_related('extra__category')))
    if sees_prices:
        pricing.load([event])
    with_2012([event])


def _when_and_where(user, event):
    """The Schedule tab, the rain plan, and the events this one replaced or was replaced by."""
    days, grid = schedule_by_day(event)
    context = {'schedule_days': days, 'schedule_grid': grid, 'rain': rain_place(event),
               # Without a part before the start, crew can't check in until it, so whoever sets the times is reminded
               'no_setup': (isinstance(event, Event2019) and event.state in TO_COME and not event.time_unknown
                            and event.kind.needs_crew and event.kind.checkin_allowed
                            and checkin_rules.opened_by(event) is None),
               'can_call_rain': event.state in TO_COME,
               'replaced_by': [copy for copy in event.copies.filter(rescheduled=True) if can_view(user, copy)]}
    if event.rescheduled and event.copied_from and can_view(user, event.copied_from):
        context['replaces'] = event.copied_from
    return context


def _crew_tab(user, event):
    """Who is assigned, signed up and checked in, each with what they turned up for, and everyone's hours."""
    is_event2019 = isinstance(event, Event2019)
    positions = list(event.positions.all())
    came = {row.person.pk: row for row in crew.turnout(event)} if is_event2019 else {}
    context = {
        'hours': event.hours.select_related('user', 'category', 'service__category', 'typed_by'),
        'positions': positions,
        'chief_rows': [(row, came.get(row.person_id)) for row in positions if row.is_chief],
        'assigned_rows': [(row, came.get(row.person_id)) for row in positions if not row.is_chief],
        'stagehand_rows': [(signup, came.get(signup.person_id)) for signup in event.signups.all()],
        'walk_ups': [row for row in came.values() if row.who == 'walk-up'],
        'checkin_open': is_event2019 and checkin_rules.opens_at(event) <= timezone.now(),
        'can_sign_up': crew.can_sign_up(user, event),
        'signed_up': any(signup.person_id == user.pk for signup in event.signups.all()),
        'out_of_step': crew.out_of_step(event) if event.state not in SETTLED else [], 'out_of_step_text': crew.OUT_OF_STEP}
    if is_event2019:
        context['checked_in'] = event.crew_attendance.filter(active=True).select_related('user')
        context['forgotten'] = crew.forgotten(event)
        context['my_check_in'] = _my_check_in(user, event)
    return context


def _my_check_in(user, event):
    """The Crew tab's check-in bar, as Home's: 'out' while this person is checked in here, 'in' while they can check in
    here now and aren't checked in anywhere. None otherwise."""
    record = crew.current_check_in(user)
    if record:
        return 'out' if record.event_id == event.pk else None
    if checkin_rules.open_events().filter(pk=event.pk).exists() and crew.may_check_in(user, event):
        return 'in'
    return None


def _services_tab(user, event):
    """What is booked, as ``(services, extras)`` for each category that has either. The services page changes what is
    booked for whoever may adjust the charges, and only the notes on it for whoever may edit the event's details."""
    context = {'edits_services': not event.closed and (
        user.has_perm('events.adjust_event_charges', event)
        or bool(event.serviceinstance_set.all()) and user.has_perm('events.edit_event_text', event))}
    # A 2012 event's extras are listed under the services it keeps on itself
    if event.serviceinstance_set.all() or isinstance(event, Event2019) and event.extrainstance_set.all():
        booked = {}
        for line in event.serviceinstance_set.all():
            booked.setdefault(line.service.category, ([], []))[0].append(line)
        for line in event.extrainstance_set.all():
            booked.setdefault(line.extra.category, ([], []))[1].append(line)
        context['categorized_services_and_extras'] = {
            category.name: booked[category] for category in sorted(booked, key=lambda c: (c.order, c.name))}
    return context


def _gear_tab(user, event):
    """The pull list, and the files and gear of its group. A rental of LNL's gear has no services: its Gear tab lists what
    it is charged for instead, going out and coming back."""
    priced_by_gear = isinstance(event, Event2019) and event.kind.priced_by_gear
    on_crew = crew.on_crew(user, event)
    context = {'priced_by_gear': priced_by_gear, 'out_and_back': priced_by_gear,
               'still_out': crew.still_out(event) if priced_by_gear else [],
               'edits_gear': priced_by_gear and not event.closed and user.has_perm('events.adjust_event_charges', event),
               'sees_prices': priced_by_gear and (on_crew or user.has_perm('events.view_event_billing', event)),
               'on_crew': on_crew, 'pull_places': crew.pull_list_by_place(event),
               'can_pull': on_crew and not event.closed}
    if context['can_pull']:
        context['pull_form'] = PullItemForm.for_adding(event)
    if event.group_id:  # the group's own, shown on each of its events (docs/plans/group-tabs.md, G7)
        context['group_files'] = list(event.group.attachments.all())
        context['group_gear'] = list(event.group.pull_list.select_related('source'))
    return context


def _reports_tab(user, event):
    """The crew chief reports and crew notes, with one button for reports: a chief's own until it is in, then the Edit
    beside it is the way back. Officers add anyone's, their own included, on the same page. A report on the whole group
    has no Edit here, so the button stays."""
    context = {'reports': reports.with_departments(reports.readable(user, event.submitted_reports)), 'can_note': reports.may_note(user, event),
               'my_note': next((note for note in event.crew_notes.all() if note.author_id == user.pk), None)}
    own_in = any(report.crew_chief_id == user.pk and not report.draft for report in event.ccreport_set.all())
    if reports.is_chief(user, event) and not own_in:
        context['report_button'] = ('Write report', reports.write_url(event=event), 'pencil')
    elif user.has_perm('events.add_event_report'):
        context['report_button'] = ('Add report', reverse('events:reports:new', args=[event.pk]), 'plus-lg')
    if event.group_id and event.datetime_end < timezone.now():
        context['group_reports'] = [duty for duty in reports.missing(event__group=event.group_id) if duty.group]
    return context


def _books(user, event):
    """What the subledger says this show brought in and cost: all of it for those who see the books, only the costs for
    those who see every event's billing. Imported here because finance imports the events models."""
    if user.has_perm('finance.view_subledger'):
        from finance.activity import Prices
        from finance.calculators import event_entries, event_financials
        prices = Prices()
        return {'finance': event_financials(event, prices=prices), 'finance_entries': event_entries(event, prices)}
    if user.has_perm('events.view_event_billing'):
        from finance.calculators import costs_of
        return {'costs': costs_of([event])}
    return {}


def _billing_tab(user, event):
    """The quotes and invoices sent, and what is off about the prices, for those who see them."""
    # The group's are left out for someone who isn't on every event in it
    sent = [document for document in documents.history(event) if document.event_id or can_read(user, document)]
    context = {'documents': sent, 'revised_quote': documents.revised_quote(event, sent),
               'stale_quote': documents.stale_quote(event, sent),
               'sends_documents': user.has_perm('events.send_event_documents') and documents.can_quote(event),
               'price_problems': pricing.problems(event), 'loose_lines': pricing.loose_lines(event)}
    if user.has_perm('events.edit_event_fund'):
        context['sga_warning'] = clients.sga_warning(event)
        from finance.models import client_type_answer  # finance imports the events models
        context['counts_as'] = client_type_answer(event)
        if not event.lnl_own:
            context['counts_as_form'] = CountsAsForm(event=event)
    return context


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
