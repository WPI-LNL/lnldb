"""Making and editing events ("mk", "ed"; "rm" is long gone).

``eventnew`` is both the New and the Edit page. New events are always 2019 events, on the default price list and
the new discount system. Each field on the edit form opens by permission, and an event's services, which set its
price, need ``adjust_event_charges`` like its other charges. Editing emails the VP (and the Head Projectionist if the event has projection), the
Treasurer once the event is reviewed, and each crew chief subscribed to the changed fields, unless it is a test
event.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.forms.models import inlineformset_factory
from django.http import HttpResponseRedirect, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse

from accounts.models import UserPreferences
from emails.generators import EventEmailGenerator
from slack.views import event_edited_notification
from slack.api import slack_post, lookup_user
from events import copying, pricing
from events.forms import AddToClientsForm, CopyForm, InternalEventForm, InternalEventForm2019, ServiceInstanceForm
from events.groups import join
from events.models import BaseEvent, Event2019, EventGroup, EventKind, Organization, Program, ServiceInstance, Pricelist, Discount, Fee, Service
from events.views.flow import check_can_view
from finance.billing import sync_lnl_own
from helpers.revision import set_revision_comment
from helpers.util import curry_class


@login_required
def eventnew(request, id=None):
    """
    Create or edit an event

    :param id: Defaults to None (create a new event). Otherwise, this is the primary key value of the event you intend \
    to edit
    """
    context, initial = {}, {}

    if id:
        instance = get_object_or_404(BaseEvent, pk=id)
        context['new'] = False
        check_can_view(request.user, instance)
        if instance.closed:
            messages.error(request, 'Event is closed.')
            return HttpResponseRedirect(reverse('events:detail', args=(instance.id,)))
        is_event2019 = isinstance(instance, Event2019)
        edits_services = is_event2019 and request.user.has_perm('events.adjust_event_charges', instance)
    else:
        instance = None
        context['new'] = True
        is_event2019 = True
        perms = ['events.add_raw_event']
        if not request.user.has_perms(perms):
            raise PermissionDenied
        edits_services = True
    if edits_services:
        mk_serviceinstance_formset = inlineformset_factory(BaseEvent, ServiceInstance, extra=3, exclude=[])
        mk_serviceinstance_formset.form = curry_class(ServiceInstanceForm, event=instance)
    context['is_event2019'] = is_event2019

    if request.method == 'POST':
        if instance:
            # Decide who is emailed from the event as it was before this save: an event that stops being a test
            # event, or loses its projection, still notifies as it was.
            should_send_notification = not instance.is_test
            if should_send_notification:
                bcc = [settings.EMAIL_TARGET_VP_DB]
                if instance.has_projection:
                    bcc.append(settings.EMAIL_TARGET_HP)

        if is_event2019:
            if instance:
                form = InternalEventForm2019(data=request.POST, request_user=request.user, instance=instance)
            else:
                form = InternalEventForm2019(data=request.POST, request_user=request.user)
        else:
            form = InternalEventForm(data=request.POST, request_user=request.user, instance=instance)
        if edits_services:
            services_formset = mk_serviceinstance_formset(request.POST, request.FILES, instance=instance)

        if form.is_valid() and (not edits_services or services_formset.is_valid()):
            if instance:
                set_revision_comment('Edited', form)

                obj = form.save()
                if 'group' in form.changed_data:
                    join(obj, obj.group, request.user)
                sync_lnl_own(obj, request.user)
                if 'reference_code' in form.changed_data:
                    obj.event_id = None  # a scheduled job finds the new code's event in 25Live

                if edits_services:
                    services_formset.save()

                    pricing.apply_automatic_discounts(obj)
                    obj.save()

                if should_send_notification:
                    # Each crew chief gets an email (BCC), a Slack message or both, if their preferences ask for
                    # changes to one of the fields that changed.
                    for ccinstance in obj.ccinstances.all():
                        methods = clear_to_send(ccinstance.crew_chief, request.user, form.changed_data)
                        if ccinstance.crew_chief.email and 'email' in methods:
                            bcc.append(ccinstance.crew_chief.email)
                        if 'slack' in methods:
                            blocks = event_edited_notification(obj, request.user, form.changed_data)
                            slack_user = lookup_user(ccinstance.crew_chief.email)
                            if slack_user:
                                slack_post(slack_user, text="%s was just edited" % obj.event_name, content=blocks)
                    if obj.reviewed:
                        subject = "Reviewed Event Edited"
                        email_body = "The following event was edited by %s after the event was reviewed for billing." \
                                     % request.user.get_full_name()
                        bcc.append(settings.EMAIL_TARGET_T)
                    elif obj.approved:
                        subject = "Approved Event Edited"
                        email_body = "The following event was edited by %s after the event was approved." % \
                                     request.user.get_full_name()
                    else:
                        subject = "Event Edited"
                        email_body = "The following event was edited by %s." % request.user.get_full_name()
                    if len(form.changed_data) > 0:
                        email_body += "\nFields changed: "
                        for field_name in form.changed_data:
                            email_body += field_name + ", "
                        email_body = email_body[:-2]
                    # The Head Projectionist also hears about an event that just gained projection.
                    if obj.has_projection and settings.EMAIL_TARGET_HP not in bcc:
                        bcc.append(settings.EMAIL_TARGET_HP)
                    to_emails = []
                    if request.user.email and 'email' in clear_to_send(request.user, request.user, form.changed_data):
                        to_emails.append(request.user.email)
                    email = EventEmailGenerator(event=obj, subject=subject, to_emails=to_emails, body=email_body, bcc=bcc)
                    email.send()
            else:
                set_revision_comment('Created event', None)
                obj = form.save(commit=False)
                obj.submitted_by = request.user
                obj.submitted_ip = request.META.get('REMOTE_ADDR')
                if is_event2019:
                    obj.uses_new_discounts = True
                if obj.kind_id is None:  # someone who can't choose the kind
                    obj.kind = EventKind.for_purpose(EventKind.Purpose.DEFAULT)
                if obj.lnl_contact is None:
                    obj.lnl_contact = obj.kind.default_lnl_contact()
                obj.save()
                form.save_m2m()
                if obj.group is not None:
                    join(obj, obj.group, request.user)
                sync_lnl_own(obj, request.user)
                if is_event2019:
                    mk_serviceinstance_formset.form = curry_class(ServiceInstanceForm, event=obj)
                    services_formset = mk_serviceinstance_formset(request.POST, request.FILES, instance=instance)
                    services_formset.is_valid()
                    services_formset.save()

                    pricing.apply_automatic_discounts(obj)
                    obj.save()
            if {'contact', 'org'} & set(form.changed_data) and clients_to_ask_about(request.user, obj):
                return HttpResponseRedirect(reverse('events:add-to-clients', args=(obj.id,)))
            return HttpResponseRedirect(reverse('events:detail', args=(obj.id,)))
        else:
            context['e'] = form.errors
            context['form'] = form
            if edits_services and not services_formset.is_valid():
                messages.add_message(request, messages.ERROR, "Whoops! There was an error updating the services "
                                                              "for this event.")
            if edits_services:
                context['services_formset'] = services_formset
    else:
        if is_event2019:
            if not instance:
                try: 
                    initial['pricelist'] = Pricelist.objects.get(is_default_pricelist=True)
                except (Pricelist.DoesNotExist, Pricelist.MultipleObjectsReturned):
                    initial['pricelist'] = Pricelist.objects.last()
            if not instance and request.GET.get('group'):
                group = EventGroup.objects.filter(pk=request.GET['group']).first()
                if group is not None:
                    initial.update(group=group, location=group.location_id, lnl_own=group.lnl_own)
            if not instance and request.GET.get('program'):
                program = Program.objects.filter(pk=request.GET['program']).first()
                if program is not None:
                    initial.update(program=program, billing_org=program.default_payer_id,
                                   lnl_contact=program.lnl_contact_id)
            if not instance and 'lnl_own' not in initial:
                kind = EventKind.for_purpose(EventKind.Purpose.DEFAULT)
                initial['lnl_own'] = kind.default_lnl_own
                if not initial.get('billing_org'):
                    initial['billing_org'] = kind.default_payer_id
            context['form'] = InternalEventForm2019(request_user=request.user, instance=instance, initial=initial)
            if edits_services:
                context['services_formset'] = mk_serviceinstance_formset(instance=instance)
        else:
            context['form'] = InternalEventForm(request_user=request.user, instance=instance)
    if not instance:
        context['kind_defaults'] = {
            kind.pk: {'location': kind.default_location_id, 'lnl_own': kind.default_lnl_own,
                      'start': kind.default_start and kind.default_start.strftime('%H:%M'),
                      'end': kind.default_end and kind.default_end.strftime('%H:%M')}
            for kind in EventKind.objects.filter(active=True)}
    if instance:
        context['msg'] = "Edit event"
        if is_event2019 and not edits_services:
            context['services_read_only'] = instance.serviceinstance_set.select_related('service')
    else:
        context['msg'] = "New event"

    return render(request, 'form_crispy_event.html', context, status = 400 if request.method == 'POST' else 200)

def clients_to_ask_about(user, event):
    """The event's clients its requester isn't a member of, that this person may add people to."""
    if event.contact is None:
        return Organization.objects.none()
    others = event.org.exclude(associated_users=event.contact).exclude(user_in_charge=event.contact)
    return others.filter(pk__in=[org.pk for org in others if user.has_perm('events.edit_org_members', org)])


@login_required
def add_to_clients(request, id):
    """
    Asked after saving an event whose requester isn't a member of its clients: add them? Nothing is added unless it is
    ticked, because a client's members can see its billing.
    """
    event = get_object_or_404(BaseEvent, pk=id)
    check_can_view(request.user, event)
    clients = clients_to_ask_about(request.user, event)
    if not clients:
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    form = AddToClientsForm(request.POST or None, person=event.contact, clients=clients)
    if request.method == 'POST' and form.is_valid():
        added = list(form.cleaned_data['clients'])
        for org in added:
            org.associated_users.add(event.contact)
        if added:
            set_revision_comment('Added %s to %s' % (event.contact, ', '.join(org.name for org in added)), None)
            event.save()  # saving the event puts it in the event's history
        return HttpResponseRedirect(reverse('events:detail', args=(event.id,)))
    return render(request, 'event_step.html', {
        'title': "Add the requester to the client?", 'event': event, 'form': form, 'button': "Save", 'skip': "Not now",
        'sentence': "The event is saved. %s isn't a member of %s." % (
            event.contact, "this client" if len(clients) == 1 else "these clients")})


@login_required
def load_pricelist(request):
    """JSON of a price list's services, fees and discounts, so the event form can swap its choices when the price
    list changes. With no price list, everything enabled for 2019 events."""
    pricelist_id = request.GET.get('pricelist')
    if pricelist_id:
        pricelist = Pricelist.objects.get(id=pricelist_id)
        services_list = list(pricelist.services.all().values('id', 'longname'))
        fees_list = list(pricelist.fees.all().values('id', 'name'))
        discounts_list = list(pricelist.discounts.all().values('id', 'name'))

        response_dict = {
            'services': services_list,
            'fees': fees_list,
            'discounts': discounts_list
        }
    else:
        services_list = list(Service.objects.filter(enabled_event2019=True).values('id', 'longname'))
        fees_list = list(Fee.objects.all().values('id', 'name'))
        discounts_list = list(Discount.objects.all().values('id', 'name'))
        response_dict = {
            'services': services_list,
            'fees': fees_list,
            'discounts': discounts_list
        }

    return JsonResponse(response_dict)
    

@login_required
def duplicate_event(request, id):
    """Copy a 2019 event to another date, once or as a series, picking what comes along (``events/copying.py``)."""
    if not request.user.has_perm('events.add_raw_event'):
        raise PermissionDenied
    original = get_object_or_404(BaseEvent, pk=id)
    if not isinstance(original, Event2019):
        raise Http404("Cannot duplicate this event")
    check_can_view(request.user, original)
    form = CopyForm(request.POST or None, about=original, user=request.user, first=copying.first_day(original))
    if request.method == 'POST' and form.is_valid():
        data, what = form.cleaned_data, form.what()
        what.ip = request.META.get('REMOTE_ADDR')
        set_revision_comment('Copied from %s' % original, None)
        days = copying.series(form.days, data['repeat'], data['count']) if data['repeat'] else [form.days]
        copies = [copying.copy_event(original, day, what, request.user, name=data['name'], location=data['location'],
                                     rescheduled=data.get('rescheduled', False)) for day in days]
        copying.tell(what.people)
        _say_copied(request, copies)
        return HttpResponseRedirect(reverse('events:detail', args=(copies[0].id,)))
    return render(request, 'event_copy.html', {'form': form, 'event': original, 'about': original})


def _say_copied(request, copies):
    """What was made, and any booked service with no price on today's list."""
    if len(copies) == 1:
        messages.success(request, "Copied. Check it over: it's a new event with its own status.")
    else:
        messages.success(request, "Made %d events, from %s to %s." % (
            len(copies), copies[0].datetime_nice, copies[-1].datetime_nice))
    unpriced = copying.not_on_the_list(copies[0])
    if unpriced:
        messages.warning(request, "Today's price list has no price for %s, so it's at its old base price." %
                         ', '.join(sorted(set(unpriced))))


@login_required
def duplicate_group(request, id):
    """Copy a group and all its events to other dates."""
    if not (request.user.has_perm('events.add_raw_event') and request.user.has_perm('events.edit_event_groups')):
        raise PermissionDenied
    original = get_object_or_404(EventGroup, pk=id)
    events = copying.events_to_copy(original)
    if not events:
        messages.error(request, "There are no events in this group to copy.")
        return HttpResponseRedirect(original.get_absolute_url())
    form = CopyForm(request.POST or None, about=original, user=request.user, first=copying.first_day(original))
    if request.method == 'POST' and form.is_valid():
        what = form.what()
        what.ip = request.META.get('REMOTE_ADDR')
        set_revision_comment('Copied from %s' % original, None)
        copy, made = copying.copy_group(original, form.days, what, request.user, form.cleaned_data['name'])
        copying.tell(what.people)
        _say_copied(request, made)
        return HttpResponseRedirect(copy.get_absolute_url())
    return render(request, 'event_copy.html', {'form': form, 'group': original, 'about': original, 'events': events})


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
