"""Making and editing events.

``eventnew`` is both the New and the Edit page. New events are always 2019 events (``events/making.py`` has what each starts
with). A 2019 event's page is ``event_form.html``, one page in the sections ``InternalEventForm2019.SECTIONS`` lists; a
2012 event keeps its tabs (``form_crispy_event.html``). Each field on the form opens by permission, and an event's services, which set its price, need
``adjust_event_charges`` like its other charges. Editing emails the VP (and the Head Projectionist if the event has
projection), the Treasurer once the event is reviewed, and each crew chief subscribed to the changed fields, unless it is a
test event. Duplicating is in ``copies.py``.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse

from accounts.models import UserPreferences
from data.forms import LinesInlineFormSet
from emails.generators import EventEmailGenerator
from events import clients, pricing
from events.forms import AddToClientsForm, InternalEventForm, InternalEventForm2019, ServiceInstanceForm
from events.groups import join
from events.making import default_pricelist, prepare, settle
from events.models import (BaseEvent, Discount, Event2019, EventGroup, EventKind, Fee, Pricelist, Program, Service,
                           ServiceInstance)
from events.tell import later, slack
from events.views.flow import check_can_view
from finance.billing import sync_lnl_own
from helpers.revision import set_revision_comment
from helpers.util import curry_class
from slack.views import event_edited_notification


@login_required
def eventnew(request, id=None):
    """The New event page, or with an ``id`` the Edit page for that event."""
    if id:
        return _edit(request, get_object_or_404(BaseEvent, pk=id))
    return _new(request)


def _services_formset(event):
    """The formset class for an event's services, or a new event's with None. One blank row; "Add a service" adds more."""
    made = inlineformset_factory(BaseEvent, ServiceInstance, formset=LinesInlineFormSet, exclude=[])
    made.form = curry_class(ServiceInstanceForm, event=event)
    return made


def _new(request):
    if not request.user.has_perm('events.add_raw_event'):
        raise PermissionDenied
    if request.method != 'POST':
        form = InternalEventForm2019(request_user=request.user, instance=None, initial=_starting_values(request))
        return _page(request, form, _services_formset(None)(instance=None))

    form = InternalEventForm2019(data=request.POST, request_user=request.user)
    services = _services_formset(None)(request.POST, request.FILES, instance=None)
    if not form.is_valid() or not services.is_valid():
        return _page(request, form, services)
    set_revision_comment('Created event', None)
    event = prepare(form.save(commit=False), request.user, request.META.get('REMOTE_ADDR'))
    event.save()
    form.save_m2m()
    services = _services_formset(event)(request.POST, request.FILES, instance=None)  # now they have an event to go on
    services.is_valid()
    services.save()
    settle(event, request.user, group=event.group)
    event.save()  # saving the event puts its services in its history
    return _done(request, form, event)


def _edit(request, event):
    check_can_view(request.user, event)
    if event.closed:
        messages.error(request, 'Event is closed.')
        return HttpResponseRedirect(event.get_absolute_url())
    is_event2019 = isinstance(event, Event2019)
    form_class = InternalEventForm2019 if is_event2019 else InternalEventForm
    edits_services = is_event2019 and request.user.has_perm('events.adjust_event_charges', event)
    mk_services = _services_formset(event) if edits_services else None
    if request.method != 'POST':
        return _page(request, form_class(request_user=request.user, instance=event),
                     mk_services and mk_services(instance=event), event)

    # Who is emailed goes by the event as it was: one that stops being a test, or loses its projection, still tells who it did.
    was_test, had_projection = event.is_test, event.has_projection
    form = form_class(data=request.POST, request_user=request.user, instance=event)
    services = mk_services and mk_services(request.POST, request.FILES, instance=event)
    if not form.is_valid() or (services and not services.is_valid()):
        return _page(request, form, services, event)
    set_revision_comment('Edited', form)
    if 'reference_code' in form.changed_data:
        event.event_id = None  # a scheduled job finds the new code's event in 25Live
    event = form.save()
    if 'group' in form.changed_data:
        # Someone who moved it in the same go meant the place they chose
        join(event, event.group, request.user, keep_place='location' in form.changed_data)
    sync_lnl_own(event, request.user)
    if services:
        services.save()
        pricing.apply_automatic_discounts(event)
        event.save()
    if not was_test:
        _tell_of_edit(event, request.user, form.changed_data, had_projection)
    return _done(request, form, event)


def _starting_values(request):
    """What a new event's form opens with: the default price list, and what the group or program it was started from shares
    (``?group=`` or ``?program=``). The kind's own defaults are filled in by ``static/js/event-kind.js`` as it is chosen."""
    values = {'pricelist': default_pricelist()}
    group = EventGroup.objects.filter(pk=request.GET['group']).first() if request.GET.get('group', '').isdigit() else None
    program = Program.objects.filter(pk=request.GET['program']).first() \
        if request.GET.get('program', '').isdigit() else None
    if group is not None:
        values.update(group=group, location=group.location_id, lnl_own=group.lnl_own)
    else:
        values['lnl_own'] = EventKind.for_purpose(EventKind.Purpose.DEFAULT).default_lnl_own
    if program is not None:
        values.update(program=program, billing_org=program.default_payer_id, lnl_contact=program.lnl_contact_id)
    return values


def _page(request, form, services, event=None):
    """The New or Edit page. ``services`` is None for someone who may not change them, who sees them as text."""
    is_event2019 = event is None or isinstance(event, Event2019)
    context = {'form': form, 'msg': "Edit event" if event else "New event", 'new': event is None, 'event': event,
               'is_event2019': is_event2019, 'kinds': _kinds(new=event is None),
               'shows_client_details': request.user.has_perm('events.view_org') and 'org' in form.fields}
    if services is not None:
        context['services_formset'] = services
    elif is_event2019:
        context['services_read_only'] = event.serviceinstance_set.select_related('service')
    status = 400 if request.method == 'POST' else 200
    if not is_event2019:
        if services is not None and services.is_bound and not services.is_valid():
            messages.error(request, "Whoops! There was an error updating the services for this event.")
        return render(request, 'form_crispy_event.html', context, status=status)
    context['sections'] = _sections(form, services)
    context['trouble'] = [section for section in context['sections'] if section['errors']]
    context['to_fix'] = sum(section['errors'] for section in context['trouble'])
    if event:
        context['back_url'], context['back_label'] = event.get_absolute_url(), event.event_name
    else:
        context['back_url'], context['back_label'] = _back_from_new(request)
    return render(request, 'event_form.html', context, status=status)


def _sections(form, services):
    """The page's sections that have something in them for this person, each with how many of its boxes need fixing.
    Billing is folded away on a new event, where its defaults are nearly always right, unless something in it is wrong."""
    sections = []
    for key, title, names in InternalEventForm2019.SECTIONS:
        present = [name for name in names if name in form.fields]
        if key == 'services':
            errors = 0
            if services is not None and services.is_bound:
                errors = len(services.non_form_errors()) + sum(1 for row in services.errors if row)
        elif not present:
            continue
        else:
            errors = sum(1 for name in present if form.errors.get(name))
        sections.append({'key': key, 'title': title, 'errors': errors})
    return sections


def _back_from_new(request):
    """Where Cancel goes on a new event, and its name: the group or program it was started from, else the event list."""
    for name, model, url in (('group', EventGroup, 'events:group'), ('program', Program, 'events:program')):
        started_from = model.objects.filter(pk=request.GET[name]).first() \
            if request.GET.get(name, '').isdigit() else None
        if started_from is not None:
            return reverse(url, args=[started_from.pk]), str(started_from)
    return reverse('events:list'), "Events"


def _kinds(new):
    """What the form's script needs to know about each kind: whether one is ever billed, and on a new event what to fill
    in."""
    return {kind.pk: {
        'billable': kind.billable,
        'fill': {'location': kind.default_location_id, 'lnl_own': kind.default_lnl_own,
                 'start': kind.default_start and kind.default_start.strftime('%H:%M'),
                 'end': kind.default_end and kind.default_end.strftime('%H:%M')} if new else None}
            for kind in EventKind.objects.all()}


def _done(request, form, event):
    """Where to go after saving: to ask whether the requester should join the client, if they haven't, else the event.
    Whoever sets SGA-funded is warned when the payer is a client SGA usually pays for and it isn't ticked."""
    payer = clients.expects_sga(event)
    if payer is not None and request.user.has_perm('events.edit_event_fund'):
        messages.warning(request, clients.sga_warning(payer))
    if {'contact', 'org'} & set(form.changed_data) and clients.not_members_of(event, request.user):
        return HttpResponseRedirect(reverse('events:add-to-clients', args=[event.pk]))
    return HttpResponseRedirect(event.get_absolute_url())


def _tell_of_edit(event, editor, changed, had_projection):
    """Email the VP, the Head Projectionist if it has or had projection, the Treasurer once it is reviewed, and tell each
    crew chief who asked to hear about one of the fields that changed, by email, Slack or both."""
    bcc = [settings.EMAIL_TARGET_VP_DB]
    if had_projection or event.has_projection:
        bcc.append(settings.EMAIL_TARGET_HP)
    for lead in {lead.person for lead in event.chiefs}:
        methods = clear_to_send(lead, editor, changed)
        if lead.email and 'email' in methods:
            bcc.append(lead.email)
        if 'slack' in methods:
            later(lambda lead=lead: slack(lead, "%s was just edited" % event.event_name,
                                          content=event_edited_notification(event, editor, changed)))
    subject, when = "Event edited", ""
    if event.reviewed:
        subject, when = "Reviewed event edited", " after the event was reviewed for billing"
        bcc.append(settings.EMAIL_TARGET_T)
    elif event.approved:
        subject, when = "Confirmed event edited", " after the event was confirmed"
    body = "The following event was edited by %s%s." % (editor.get_full_name(), when)
    if changed:
        body += "\nFields changed: " + ", ".join(changed)
    to = [editor.email] if editor.email and 'email' in clear_to_send(editor, editor, changed) else []
    later(lambda: EventEmailGenerator(event=event, subject=subject, to_emails=to, body=body, bcc=bcc).send())


@login_required
def add_to_clients(request, id):
    """
    Asked after saving an event whose requester isn't a member of its clients: add them? Nothing is added unless it is
    ticked, because a client's members can see its billing.
    """
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view(request.user, event)
    asked = clients.not_members_of(event, request.user)
    if not asked:
        return HttpResponseRedirect(event.get_absolute_url())
    form = AddToClientsForm(request.POST or None, person=event.contact, clients=asked)
    if request.method == 'POST' and form.is_valid():
        added = list(form.cleaned_data['clients'])
        for org in added:
            org.associated_users.add(event.contact)
        if added:
            set_revision_comment('Added %s to %s' % (event.contact, ', '.join(org.name for org in added)), None)
            event.save()  # saving the event puts it in the event's history
        return HttpResponseRedirect(event.get_absolute_url())
    return render(request, 'event_step.html', {
        'title': "Add the requester to the client?", 'event': event, 'form': form, 'button': "Save", 'skip': "Not now",
        'sentence': "The event is saved. %s isn't a member of %s." % (
            event.contact, "this client" if len(asked) == 1 else "these clients")})


@login_required
def load_pricelist(request):
    """JSON of a price list's services, fees and discounts, so the event form can swap its choices when the price
    list changes. With no price list, everything enabled for 2019 events."""
    if request.GET.get('pricelist'):
        pricelist = get_object_or_404(Pricelist, pk=request.GET['pricelist'] if request.GET['pricelist'].isdigit() else 0)
        services, fees, discounts = pricelist.services, pricelist.fees, pricelist.discounts
    else:
        services, fees, discounts = Service.objects.filter(enabled_event2019=True), Fee.objects, Discount.objects
    return JsonResponse({'services': list(services.values('id', 'longname')), 'fees': list(fees.values('id', 'name')),
                         'discounts': list(discounts.values('id', 'name'))})


def clear_to_send(to, triggered_by, fields_edited):
    """
    How a person should hear that an event was edited: by email, Slack, both, or not at all.

    Nobody hears about their own edit if they turned that off (``ignore_user_action``), and only edits to a field
    they subscribe to count.

    :param to: The user the message would be sent to
    :param triggered_by: The user that edited the event
    :param fields_edited: A list of edited fields
    :returns: A list of approved communication methods
    """

    prefs, created = UserPreferences.objects.get_or_create(user=to)
    if to == triggered_by and prefs.ignore_user_action:
        return []

    subscribed = False
    for field in fields_edited:
        if field in prefs.event_edited_field_subscriptions:
            subscribed = True

    methods = []
    if subscribed and prefs.event_edited_notification_methods in ['email', 'all']:
        methods.append('email')
    if subscribed and prefs.event_edited_notification_methods in ['slack', 'all']:
        methods.append('slack')

    return methods
