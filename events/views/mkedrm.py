"""Making and editing events.

``eventnew`` is both the New and the Edit page. New events are always 2019 events (``events/making.py`` has what each starts
with). A 2019 event's page is ``event_form.html``, one page in the sections ``InternalEventForm2019.SECTIONS`` lists; a
2012 event keeps its tabs (``form_crispy_event.html``). Each field on the form opens by permission. Services aren't on the
form: a new event goes on to the services page (``lines.services``) once it is saved, or a rental of LNL's gear to its
pull list with prices. Editing emails the VP (and the Head Projectionist if the event is a
film), the Treasurer once the event is reviewed, and each crew chief subscribed to the changed fields, unless it is a
test event. Duplicating is in ``copies.py``.
"""
from ajax_select import registry
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import prefetch_related_objects
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from events import clients, workflow
from events.edits import tell_of_edit
from events.forms import AddToClientsForm, InternalEventForm, InternalEventForm2019
from events.groups import join
from events.making import default_pricelist, prepare, settle
from events.models import BaseEvent, Discount, Event2019, EventGroup, EventKind, Fee, Pricelist, Program
from events.progress import plural
from events.states import OFF, State
from events.views.access import check_can_view, closed
from finance.billing import sync_lnl_own
from helpers.revision import changed_labels, set_revision_comment
from helpers.util import row_id


@login_required
def eventnew(request, id=None):
    """The New event page, or with an ``id`` the Edit page for that event."""
    if id:
        return _edit(request, get_object_or_404(BaseEvent, pk=id))
    return _new(request)


def _new(request):
    """The New event page, for whoever may add events (``add_raw_event``). Saving makes a 2019 event through
    ``making.prepare`` and ``making.settle``."""
    if not request.user.has_perm('events.add_raw_event'):
        raise PermissionDenied
    if request.method != 'POST':
        form = InternalEventForm2019(request_user=request.user, instance=None, initial=_starting_values(request))
        return _page(request, form)

    form = InternalEventForm2019(data=request.POST, request_user=request.user)
    if not form.is_valid():
        return _page(request, form)
    set_revision_comment('Created event', None)
    event = prepare(form.save(commit=False), request.user, request.META.get('REMOTE_ADDR'))
    event.save()
    form.save_m2m()
    settle(event, request.user, group=event.group)
    return _done(request, form, event, new=True)


def _edit(request, event):
    """The Edit page, for anyone who can see the event, until it is closed. Each field opens by permission, and a save
    is refused (403) when none is open to them. Saving tells whoever hears of an edit (``edits.tell_of_edit``), unless it
    was a test event."""
    if request.method != 'POST':
        # Each field opens by a permission on the event. The rules (``events/perms.py``) read the clients and crew
        # that came with it, and ask once for each client when they didn't. Not on a save, which changes them.
        prefetch_related_objects([event], 'org__associated_users', 'positions')
    check_can_view(request.user, event)
    refused = closed(request, event)
    if refused:
        return refused
    is_event2019 = isinstance(event, Event2019)
    form_class = InternalEventForm2019 if is_event2019 else InternalEventForm
    if request.method != 'POST':
        return _page(request, form_class(request_user=request.user, instance=event), event)

    # Who is emailed goes by the event as it was: one that stops being a test, or loses its projection, still tells who it did.
    was_test, had_projection = event.is_test, event.has_projection
    form = form_class(data=request.POST, request_user=request.user, instance=event)
    if all(field.disabled for field in form.fields.values()):
        raise PermissionDenied  # they may only read it, so there is nothing to save and nobody to tell
    if not form.is_valid():
        return _page(request, form, event)
    if form.held_back(request):
        event = BaseEvent.objects.get(pk=event.pk)  # as saved: checking the form put what was typed on the other one
        again = form_class(request_user=request.user, instance=event)
        return _page(request, again, event, changed_since=again.put_back(form))
    set_revision_comment('Edited', form)
    if 'reference_code' in form.changed_data:
        event.event_id = None  # a scheduled job finds the new code's event in 25Live
    event = form.save()
    if 'group' in form.changed_data:
        # Someone who moved it in the same go meant the place they chose
        join(event, event.group, request.user, keep_place='location' in form.changed_data)
    sync_lnl_own(event, request.user)
    if not was_test:
        tell_of_edit(event, request.user, form.changed_data, had_projection, changed_labels(form))
    _say_what_stayed(request, form, event)
    return _done(request, form, event)


def _say_what_stayed(request, form, event):
    """Saving a new day moves only the event's own start and end. Says what didn't move with them, each a link to where
    this person can change it: its parts, its crew's call times, the times stagehands gave, and a status that says it
    happened when it is now still to come."""
    moved = [name for name in ('datetime_start', 'datetime_end') if name in form.changed_data
             and timezone.localdate(form.initial[name]) != timezone.localdate(getattr(event, name))]
    if not moved or event.state in OFF:
        return
    page = event.get_absolute_url()
    stayed = []
    if 'datetime_start' in moved:
        def left(rows, *times):
            """How many rows are nearer the old start than the new one. The rest were moved first, or are right again."""
            was, now = form.initial['datetime_start'], event.datetime_start
            return sum(any(at and abs(at - was) < abs(at - now) for at in row) for row in rows.values_list(*times))

        if request.user.has_perm('events.edit_event_times', event):
            stayed.append((reverse('events:occurrences', args=[event.pk]), left(event.occurrences, 'start'), 'part'))
        if request.user.has_perm('events.assign_positions', event):
            stayed.append((reverse('events:chiefs', args=[event.pk]), left(event.positions, 'call_time'), 'call time'))
            stayed.append((page + '#crew', left(event.signups, 'arrives', 'leaves'), 'stagehand time'))
    links = [(url, plural(count, what)) for url, count, what in stayed if count]
    said = []
    if links:
        said.append(format_html('Still at their old times: {}.', format_html_join(
            ', ', '<a class="alert-link text-decoration-underline" href="{}">{}</a>', links)))
    if (event.state == State.HAPPENED and event.datetime_end > timezone.now()
            and workflow.allowed(request.user, event, State.CONFIRMED)):
        said.append(format_html(
            'It still says Happened: put it <a class="alert-link text-decoration-underline" href="{}">back to confirmed</a>.',
            reverse('events:step', args=[event.pk, State.CONFIRMED.value])))
    if said:
        messages.warning(request, format_html('The event moved. {}', format_html_join(' ', '{}', ((each,) for each in said))))


def _starting_values(request):
    """What a new event's form opens with: the default price list, and what the group or program it was started from shares
    (``?group=`` or ``?program=``). The kind's own defaults are filled in by ``static/js/event-kind.js`` as it is chosen."""
    values = {'pricelist': default_pricelist()}
    group = EventGroup.objects.filter(pk=row_id(request.GET.get('group'))).first()
    program = Program.objects.filter(pk=row_id(request.GET.get('program'))).first()
    if group is not None:
        values.update(group=group, location=group.location_id, lnl_own=group.lnl_own)
    else:
        values['lnl_own'] = EventKind.for_purpose(EventKind.Purpose.DEFAULT).default_lnl_own
    if program is not None:
        values.update(program=program, billing_org=program.default_payer_id, lnl_contact=program.lnl_contact_id)
    return values


def _page(request, form, event=None, changed_since=None):
    """The New or Edit page. ``changed_since`` is what others saved while it was open (``forms.SinceOpened``)."""
    is_event2019 = event is None or isinstance(event, Event2019)
    context = {'form': form, 'msg': "Edit event" if event else "New event", 'new': event is None, 'event': event,
               'changed_since': changed_since,
               'is_event2019': is_event2019, 'kinds': _kinds(new=event is None),
               'programs': _programs() if event is None else None,
               'shows_client_details': request.user.has_perm('events.view_org') and 'org' in form.fields}
    status = 409 if changed_since else 400 if request.method == 'POST' else 200
    if not is_event2019:
        return render(request, 'form_crispy_event.html', context, status=status)
    context['sections'] = _sections(form)
    context['trouble'] = [section for section in context['sections'] if section['errors']]
    context['to_fix'] = sum(section['errors'] for section in context['trouble'])
    if event:
        context['back_url'], context['back_label'] = event.get_absolute_url(), event.event_name
    else:
        context['back_url'], context['back_label'] = _back_from_new(request)
    return render(request, 'event_form.html', context, status=status)


def _sections(form):
    """The page's sections that have something in them for this person, each with how many of its boxes need fixing.
    Billing is folded away on a new event, where its defaults are nearly always right, unless something in it is wrong."""
    sections = []
    for key, title, names in InternalEventForm2019.SECTIONS:
        present = [name for name in names if name in form.fields]
        if present:
            sections.append({'key': key, 'title': title,
                             'errors': sum(1 for name in present if form.errors.get(name))})
    return sections


def _back_from_new(request):
    """Where Cancel goes on a new event, and its name: the group or program it was started from, else the event list."""
    for name, model, url in (('group', EventGroup, 'events:group'), ('program', Program, 'events:program')):
        started_from = model.objects.filter(pk=row_id(request.GET.get(name))).first()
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


def _programs():
    """What the form's script fills in on a new event as its program is chosen: each program's usual payer and LNL
    contact, as their pickers show them. Saving fills the same two in when they are left empty (``making.prepare``)."""
    def shown(channel, chosen):
        return chosen and [chosen.pk, registry.get(channel).format_item_display(chosen)]
    return {program.pk: {'billing_org': shown('Orgs', program.default_payer),
                         'lnl_contact': shown('Members', program.lnl_contact)}
            for program in Program.objects.select_related('default_payer', 'lnl_contact')}


def _done(request, form, event, new=False):
    """Where to go after saving: to ask whether the requester should join the client, if they haven't; then a new event
    goes on to its services, and an edited one back to its page. Whoever sets SGA-funded is warned when it disagrees with
    the payer's category (``clients.sga_warning``)."""
    sga = clients.sga_warning(event)
    if sga and request.user.has_perm('events.edit_event_fund'):
        messages.warning(request, sga)
    then = '?then=services' if new else ''
    if {'contact', 'org'} & set(form.changed_data) and clients.not_members_of(event, request.user):
        return HttpResponseRedirect(reverse('events:add-to-clients', args=[event.pk]) + then)
    return HttpResponseRedirect(_onward(request, event, then))


def _onward(request, event, then):
    """After a new event's last question, its services page, when this person may open it; else the event's page. A kind
    priced item by item (a rental of LNL's gear) has no services, so it goes on to its gear and prices instead."""
    if not (then and isinstance(event, Event2019)):
        return event.get_absolute_url()
    if event.kind.priced_by_gear:
        if request.user.has_perm('events.adjust_event_charges', event):
            return reverse('events:pull-list', args=[event.pk])
    elif (request.user.has_perm('events.adjust_event_charges', event)
          or request.user.has_perm('events.edit_event_text', event)):
        return reverse('events:services', args=[event.pk])
    return event.get_absolute_url()


@login_required
def add_to_clients(request, id):
    """
    Asked after saving an event whose requester isn't a member of its clients: add them? Nothing is added unless it is
    ticked, because a client's members can see its billing.
    """
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view(request.user, event)
    # A new event goes on to its services after this (``_done``)
    onward = _onward(request, event, request.GET.get('then') == 'services')
    asked = clients.not_members_of(event, request.user)
    if not asked:
        return HttpResponseRedirect(onward)
    form = AddToClientsForm(request.POST or None, person=event.contact, clients=asked)
    if request.method == 'POST' and form.is_valid():
        added = list(form.cleaned_data['clients'])
        for org in added:
            org.associated_users.add(event.contact)
        if added:
            set_revision_comment('Added %s to %s' % (event.contact, ', '.join(org.name for org in added)), None)
            event.save()  # saving the event puts it in the event's history
        return HttpResponseRedirect(onward)
    return render(request, 'event_step.html', {
        'title': "Add the requester to the client?", 'event': event, 'form': form, 'button': "Save", 'skip': "Not now",
        'skip_url': onward,
        'sentence': "The event is saved. %s isn't a member of %s." % (
            event.contact, "this client" if len(asked) == 1 else "these clients")})


@login_required
def load_pricelist(request):
    """JSON of a price list's fees and discounts, so the event form can swap its choices when the price list changes.
    With no price list, all of them."""
    if request.GET.get('pricelist'):
        pricelist = get_object_or_404(Pricelist, pk=row_id(request.GET['pricelist']))
        fees, discounts = pricelist.fees, pricelist.discounts
    else:
        fees, discounts = Fee.objects, Discount.objects
    return JsonResponse({'fees': list(fees.values('id', 'name')), 'discounts': list(discounts.values('id', 'name'))})
