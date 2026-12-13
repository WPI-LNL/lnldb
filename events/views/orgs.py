"""Clients (``Organization``): the list, the officers' form, the client's own form, the detail page, transfers of
ownership and billing checks.

Pages call these clients; the code and URLs say org.
"""
import datetime

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import CreateView
from reversion.models import Version
import reversion

from emails.generators import generate_transfer_email
from events import clients
from events.forms import (ClientCheckForm, ClientTypeForm, ExternalOrgUpdateForm, IOrgForm, IOrgVerificationForm, OrgXFerForm)
from events.models import (BaseEvent, Organization, OrganizationTransfer, OrgBillingVerificationEvent)
from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from helpers.revision import set_revision_comment


@login_required
@permission_required('events.view_org', raise_exception=True)
def vieworgs(request):
    """Every client that isn't archived."""
    context = {}

    orgs = Organization.objects \
        .filter(archived=False) \
        .select_related('user_in_charge').all()

    context['orgs'] = orgs

    return render(request, 'orgs.html', context)


@login_required
def addeditorgs(request, org_id=None):
    """
    The officers' form for a new or existing client.

    Clients must not reach this page: it can change the owner without the emailed confirmation a transfer needs.
    Clients use ``orgedit`` instead.
    """
    if not request.user.has_perm('events.view_org'):
        raise PermissionDenied
    context = {}
    if org_id:
        instance = get_object_or_404(Organization, pk=org_id)
        msg = "Edit Client"
        if not request.user.has_perm('events.edit_org'):
            raise PermissionDenied
    else:
        instance = None
        msg = "New Client"
        if not request.user.has_perm('events.list_org_members') \
                or not request.user.has_perm('events.transfer_org_ownership'):
            raise PermissionDenied

    if request.method == 'POST':
        form = IOrgForm(request.user, request.POST, instance=instance)
        if form.is_valid():
            if instance:
                set_revision_comment('Edited', form)
            else:
                set_revision_comment('Created client', None)
            org = form.save()
            messages.add_message(request, messages.SUCCESS, 'Changes saved.')
            return HttpResponseRedirect(reverse('orgs:detail', kwargs={'org_id': org.pk}))
        else:
            context['form'] = form
            messages.add_message(request, messages.WARNING, 'Invalid Data. Please try again.')
    else:
        form = IOrgForm(request.user, instance=instance)
        context['form'] = form

    context['msg'] = msg

    return render(request, 'form_crispy.html', context)


@login_required
def orgdetail(request, org_id):
    """A client's page: details, history and events."""
    context = {}
    perms = ('events.view_org',)
    try:
        org = Organization.objects.prefetch_related('associated_users').get(pk=org_id)
    except (Organization.DoesNotExist, Organization.MultipleObjectsReturned):
        raise Http404('No Organization matches the given query.')
    if not (request.user.has_perms(perms) or
            request.user.has_perms(perms, org)):
        raise PermissionDenied
    context['org'] = org
    context['history'] = Version.objects.get_for_object(org)
    context['latest_check'], context['check_due'] = clients.last_check(org), clients.is_due(org)
    context['can_check'] = request.user.has_perm('events.edit_org_billing', org) \
        and request.user.has_perm('events.edit_org_members', org)
    if clients.can_see_type(request.user):
        from finance.models import TYPE_SOURCE_WORDS, org_client_type
        answer = org_client_type(org)
        context['client_type'] = answer
        context['client_type_source'] = TYPE_SOURCE_WORDS[answer.source]
        if clients.can_set_type(request.user):
            context['client_type_form'] = ClientTypeForm(current=org.client_type)
    context['events'] = BaseEvent.objects.filter(org=org).prefetch_related('hours__user', 
                                                                           'positions__areas__category', 'positions__person',
                                                                           'location', 'org')
    return render(request, 'org_detail.html', context)


@login_required
@require_POST
def set_client_type(request, org_id):
    """Set or clear a client's type from its page. Officers only: finance counts the client's events by it."""
    if not clients.can_set_type(request.user):
        raise PermissionDenied
    org = get_object_or_404(Organization, pk=org_id)
    form = ClientTypeForm(request.POST, current=org.client_type)
    if form.is_valid():
        chosen = form.cleaned_data['client_type']
        if chosen != org.client_type or (chosen is not None and org.client_type_source != org.TYPE_SET_BY_HAND):
            reversion.set_comment("Client type: %s" % (chosen or "go by its Workday fund"))
            org.set_client_type(chosen)
        messages.success(request, "Client type saved." if chosen else "This client now goes by its Workday fund.")
    else:
        messages.error(request, "Pick a client type from the list.")
    return HttpResponseRedirect(reverse('orgs:detail', args=[org.pk]))


@login_required
def orgedit(request, id):
    """The client form for the client's owner (or a superuser)."""
    context = {}
    if request.user.is_superuser:
        orgs = Organization.objects.all()
    else:
        orgs = Organization.objects.filter(user_in_charge=request.user)

    org = get_object_or_404(orgs, pk=id)
    context.update(msg="Edit %s" % org, back_url=reverse('orgs:detail', args=(org.pk,)), back_label=org)

    if request.method == 'POST':
        formset = ExternalOrgUpdateForm(request.POST, instance=org)
        if formset.is_valid():
            set_revision_comment('Edited', formset)
            formset.save()
            return HttpResponseRedirect(reverse('orgs:detail', args=(org.pk,)))
    else:
        formset = ExternalOrgUpdateForm(instance=org)

    context['formset'] = formset

    return render(request, 'mycrispy.html', context)


@login_required
def org_mkxfer(request, id):
    """Start a transfer of ownership. The current owner and the client's exec address are emailed a link that works
    for 7 days. If ``SEND_EMAIL_ORG_TRANSFER`` is off, nothing is sent and the message says so.
    """
    context = {}
    org = get_object_or_404(Organization, pk=id)
    if not request.user.has_perm('events.transfer_org_ownership', org):
        raise PermissionDenied
    context.update(msg="Transfer ownership of %s" % org, back_url=reverse("orgs:detail", args=(org.id,)), back_label=org)
    user = request.user
    now = timezone.now()
    wfn = now + datetime.timedelta(days=7)

    if request.method == "POST":
        form = OrgXFerForm(org, user, request.POST)
        if form.is_valid():
            f = form.save(commit=False)
            f.expiry = wfn
            f.save()
            if settings.SEND_EMAIL_ORG_TRANSFER:
                email = generate_transfer_email(f)
                email.send()
                messages.add_message(request, messages.SUCCESS, 'Created transfer request. To complete \
                the transfer, you must use the link that was just emailed to ' + ', '.join(email.to))
            else:
                messages.add_message(request, messages.WARNING, 'Created transfer request, but email is turned off, \
                so the link that completes it was not sent to anyone.')
            return HttpResponseRedirect(reverse("orgs:detail", args=(org.id,)))

    else:
        form = OrgXFerForm(org, user)

    context['formset'] = form
    return render(request, 'mycrispy.html', context)


def org_acceptxfer(request, idstr):
    """Finish a transfer from its emailed link.

    The person who started it has to wait 24 hours, unless they are the current owner, so they can't push it through
    behind the owner's back. Anyone else with the link can accept at once; it is only emailed to the current owner,
    the client's exec address and the VP.
    """
    context = {}
    transfer = get_object_or_404(OrganizationTransfer, uuid=idstr)

    if transfer.completed:
        context['msg'] = 'This transfer has been completed'
        context['status'] = 'Already Completed'
        context['msgclass'] = "alert-info"

    elif transfer.is_expired:
        context['msg'] = 'This transfer has expired, please make a new one (you had a week :-\\)'
        context['status'] = 'Expired'

    elif not request.user == transfer.org.user_in_charge and request.user == transfer.initiator \
            and timezone.now() < transfer.created + timezone.timedelta(days=1):
        context['msg'] = 'We\'re sorry! The transfer could not be completed at this time. Since you are not the ' \
                         'current owner of the organization, this transfer has been placed on a temporary hold. This ' \
                         'hold may last up to 24 hours and helps us prevent unauthorized transfers. During this time ' \
                         'only the current owner may approve this request. If the current owner is unreachable, you ' \
                         'may try this link again once the hold expires.'
        context['status'] = 'Transfer Blocked'
        context['msgclass'] = 'alert-warning'

    else:
        with reversion.create_revision():
            reversion.set_user(transfer.initiator)
            set_revision_comment('Transferred owner from {} to {}'.format(
                transfer.org.user_in_charge, transfer.new_user_in_charge), None)
            transfer.org.user_in_charge = transfer.new_user_in_charge
            transfer.org.save()
        transfer.completed_on = datetime.datetime.now(datetime.timezone.utc)
        transfer.completed = True
        transfer.save()
        context['msg'] = 'Transfer complete: %s is the new user in charge!' % transfer.new_user_in_charge
        context['status'] = 'Success'
        context['msgclass'] = 'alert-success'

    return render(request, 'mytransfer.html', context)


@login_required
def check_details(request, org_id):
    """The yearly check: the person in charge of a client corrects its details and says they are right."""
    org = get_object_or_404(Organization, pk=org_id)
    if not all(request.user.has_perm(perm, org) for perm in ('events.edit_org_billing', 'events.edit_org_members')):
        raise PermissionDenied
    form = ClientCheckForm(request.POST or None, instance=org)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment('Checked its details', form)
        form.save()
        OrgBillingVerificationEvent.objects.create(org=org, date=timezone.localdate(), verified_by=request.user,
                                                   note='Checked on the yearly check page.')
        messages.success(request, "Thank you! That's everything until next year.")
        return HttpResponseRedirect(org.get_absolute_url())
    return render(request, 'org_check.html', {'org': org, 'form': form, 'latest': clients.last_check(org)})


class OrgVerificationCreate(SetFormMsgMixin, HasPermMixin, LoginRequiredMixin, CreateView):
    """Record that a client's billing details were checked."""
    model = OrgBillingVerificationEvent
    form_class = IOrgVerificationForm
    template_name = "form_crispy.html"
    msg = "Mark Client billing as valid"
    perms = ('events.create_verifications',)

    def get_form_kwargs(self):
        kwargs = super(OrgVerificationCreate, self).get_form_kwargs()
        org = get_object_or_404(Organization, pk=self.kwargs['org_id'])
        kwargs['org'] = org
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, "Org Marked as Validated", extra_tags='success')
        return super(OrgVerificationCreate, self).form_valid(form)

    def get_success_url(self):
        return reverse("orgs:detail", args=(self.kwargs['org_id'],))
