"""Clients (``Organization``): the list, the officers' form, the client's own form, the detail page, transfers of
ownership and billing checks.

Pages call these clients; the code and URLs say org.
"""
import datetime
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls.base import reverse
from django.utils import timezone
from django.views.generic import CreateView
from reversion.models import Version
import reversion

from accounts.perms import open_profiles
from data.models import ClubDetails
from data.templatetags.lnldb_tags import form_sections
from emails.generators import generate_transfer_email
from events import clients
from events.forms import (ExternalOrgUpdateForm, IOrgForm, IOrgVerificationForm, OrgXFerForm)
from events.models import (BaseEvent, ClientCategory, Organization, OrganizationTransfer, OrgBillingVerificationEvent,
                           with_2012, with_bills)
from events.visibility import visible_to
from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from helpers.revision import set_revision_comment
from helpers.util import row_id, row_ids

logger = logging.getLogger(__name__)

#: How long a transfer's emailed link works. The page that refuses a late one says "a week".
LINK_LASTS = datetime.timedelta(days=7)
#: How long only the current owner (or an officer) can accept a transfer. The page that refuses says "24 hours".
OWNER_ONLY_FOR = datetime.timedelta(days=1)


@login_required
@permission_required('events.view_org', raise_exception=True)
def vieworgs(request):
    """Every client that isn't archived, in one category with ``?category=``. Whoever may archive a client
    (``deprecate_org``, officers) can switch to the archived ones with ``?archived=1``."""
    sees_archived = request.user.has_perm('events.deprecate_org')
    archived = sees_archived and request.GET.get('archived') == '1'
    orgs = Organization.objects.select_related('user_in_charge', 'category')
    categories = ClientCategory.objects.all()
    category = request.GET.get('category', '')
    if category == 'none':
        orgs = orgs.filter(category__isnull=True)
    elif row_id(category) is not None:
        orgs = orgs.filter(category_id=row_id(category))
    else:
        category = ''
    shown = list(orgs.filter(archived=archived))
    context = {'orgs': shown, 'opens': open_profiles(request.user, [org.user_in_charge for org in shown]),
               'archived': archived, 'sees_archived': sees_archived, 'categories': categories, 'category': category}
    if sees_archived:
        context['current_count'] = orgs.filter(archived=False).count()
        context['archived_count'] = orgs.filter(archived=True).count()
    return render(request, 'orgs.html', context)


@login_required
@permission_required('events.view_org', raise_exception=True)
def details_for_event_form(request):
    """The details of the clients and payer picked on the event form (``?clients=1,2&payer=3``), so whoever is making the
    event sees what is on file while they are talking to the client, and can fix it. A client this person can't see is
    left out, and its fund and worktag need ``show_org_billing``. Nothing is emailed or asked of the client."""
    def ids(name):
        return row_ids(request.GET.get(name, '').split(','))
    payer = (ids('payer') or [None])[0]
    wanted = list(dict.fromkeys(ids('clients') + ([payer] if payer else [])))
    found = Organization.objects.filter(pk__in=wanted).select_related('user_in_charge', 'category').in_bulk()
    shown = []
    for pk in wanted:
        org = found.get(pk)
        if org is None or not request.user.has_perm('events.view_org', org):
            continue
        shown.append({'org': org, 'payer': pk == payer, 'billing': request.user.has_perm('events.show_org_billing', org),
                      'can_edit': request.user.has_perm('events.edit_org', org)})
    return render(request, 'partials/_client_details.html', {'shown': shown})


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
        msg = "Edit client"
        if not request.user.has_perm('events.edit_org'):
            raise PermissionDenied
    else:
        instance = None
        msg = "Add client"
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
            trouble = [part for part in form_sections(form) if part['errors']]
            context.update(form=form, what="The client", trouble=trouble,
                           to_fix=sum(part['errors'] for part in trouble))
    else:
        form = IOrgForm(request.user, instance=instance)
        context['form'] = form

    context['msg'] = msg

    return render(request, 'form_crispy.html', context)


@login_required
def orgdetail(request, org_id):
    """A client's page: details, history and events."""
    org = get_object_or_404(Organization.objects.prefetch_related('associated_users'), pk=org_id)
    if not request.user.has_perm('events.view_org', org):
        raise PermissionDenied
    context = {'org': org, 'history': Version.objects.get_for_object(org).select_related('revision__user')
               .defer('serialized_data')}
    if request.user.has_perm('events.show_org_billing', org):
        context['fund_mismatch'] = clients.fund_mismatch(org)
    events = BaseEvent.objects.filter(org=org)
    if org.user_in_charge_id != request.user.pk and not org.associated_users.filter(pk=request.user.pk).exists():
        events = visible_to(request.user, events)  # the client's own people see all of theirs
    events = with_bills(events).select_related('location').prefetch_related(
        'serviceinstance_set__service__category', 'hours__user', 'positions__areas__category', 'positions__person',
        # The payer's people too: each row asks whether the reader may open it, and the payer's rule is asked before the
        # clients'
        'org__associated_users', 'billing_org__associated_users')
    page = Paginator(events.order_by('-datetime_start', '-pk'), 50).get_page(request.GET.get('page'))
    page.object_list = with_2012(page.object_list)
    context['events'] = page
    context['people'] = [person for person in org.associated_users.all() if person != org.user_in_charge]
    context['related'] = org.associated_orgs.all()
    context['opens'] = open_profiles(request.user, [org.user_in_charge, *context['people'], *(
        version.revision.user for version in context['history'])])
    return render(request, 'org_detail.html', context)


@login_required
def orgedit(request, id):
    """The client form for the client's owner (or a superuser)."""
    context = {}
    if request.user.is_superuser:
        orgs = Organization.objects.all()
    else:
        orgs = Organization.objects.filter(user_in_charge=request.user)

    org = get_object_or_404(orgs, pk=id)
    context.update(msg="Edit organization", what="The organization",
                   back_url=reverse('orgs:detail', args=(org.pk,)), back_label=org)

    if request.method == 'POST':
        form = ExternalOrgUpdateForm(request.POST, instance=org)
        if form.is_valid():
            set_revision_comment('Edited', form)
            form.save()
            return HttpResponseRedirect(reverse('orgs:detail', args=(org.pk,)))
    else:
        form = ExternalOrgUpdateForm(instance=org)

    context['form'] = form

    return render(request, 'form_crispy.html', context)


def _start_transfer(request, org, transfer):
    """Save a transfer and email its link, and say which happened. False when the link couldn't be sent: then no
    transfer is left behind, since the link is the only way to finish one."""
    try:
        with transaction.atomic():  # no transfer without its link
            transfer.save()
            if settings.SEND_EMAIL_ORG_TRANSFER:
                email = generate_transfer_email(transfer)
                email.send()
    except OSError:
        logger.exception("The link for a transfer of client %s could not be emailed", org.pk)
        messages.error(request, "The link that completes the transfer couldn't be emailed, so nothing was "
                                "started. Try again in a few minutes.")
        return False
    if settings.SEND_EMAIL_ORG_TRANSFER:
        messages.success(request,
            'Transfer request created. Finish it with the link just emailed to ' + ', '.join(email.to))
    else:
        messages.warning(request,
            'Transfer request created, but email is off, so nobody was sent the link that finishes it.')
    return True


@login_required
def org_mkxfer(request, id):
    """Start a transfer of ownership. The current owner and the client's exec address are emailed a link that works
    for 7 days. If ``SEND_EMAIL_ORG_TRANSFER`` is off, nothing is sent and the message says so. A locked client is
    only for officers who may transfer any client.
    """
    org = get_object_or_404(Organization, pk=id)
    if not request.user.has_perm('events.transfer_org_ownership', None if org.locked else org):
        raise PermissionDenied
    detail = reverse("orgs:detail", args=(org.id,))

    if request.method == "POST":
        form = OrgXFerForm(org, request.user, request.POST)
        if form.is_valid():
            transfer = form.save(commit=False)
            transfer.expiry = timezone.now() + LINK_LASTS
            if _start_transfer(request, org, transfer):
                return HttpResponseRedirect(detail)

    else:
        form = OrgXFerForm(org, request.user)

    return render(request, 'form_crispy.html', {
        'msg': "Transfer ownership", 'what': "The transfer", 'not_yet': "started", 'back_url': detail,
        'back_label': org, 'form': form})


def _still_stands(transfer):
    """Whether the client is still as it was when the transfer was started: the same owner, whoever started it still
    allowed to, and the new owner still one of its people."""
    org = transfer.org
    return (org.user_in_charge_id == transfer.old_user_in_charge_id
            and transfer.initiator.has_perm('events.transfer_org_ownership', org)
            and org.associated_users.filter(pk=transfer.new_user_in_charge_id).exists())


@login_required
def org_acceptxfer(request, idstr):
    """Finish a transfer from its emailed link: the page says who the client goes to, and its button does it.

    For the first 24 hours only the current owner can accept, or an officer who may transfer any client, so nobody can
    push it through behind the owner's back. After that anyone signed in with the link can; it is only emailed to the
    current owner, the client's exec address and the Webmaster. It stops working early when the client changes
    (``_still_stands``), and a locked client is only for those officers.
    """
    try:
        transfer = get_object_or_404(OrganizationTransfer, uuid=idstr)
    except ValidationError:  # not an ID at all
        raise Http404
    refusal = _why_not(transfer, request.user)
    if refusal:
        status, msg, msgclass = refusal
    elif request.method != 'POST':
        return render(request, 'mytransfer.html', {'transfer': transfer})
    else:
        with reversion.create_revision():
            reversion.set_user(transfer.initiator)
            set_revision_comment('Transferred owner from {} to {}'.format(
                transfer.org.user_in_charge, transfer.new_user_in_charge), None)
            transfer.org.user_in_charge = transfer.new_user_in_charge
            transfer.org.save()
        transfer.completed_on = timezone.now()
        transfer.completed = True
        transfer.save()
        status, msg, msgclass = ('Transferred', '%s is now the owner of %s.'
                                 % (transfer.new_user_in_charge, transfer.org), 'alert-success')
    return render(request, 'mytransfer.html', {'status': status, 'msg': msg, 'msgclass': msgclass})


def _why_not(transfer, user):
    """Why this person can't finish this transfer now, as the page's heading, its sentence and the alert's class. None
    when they can."""
    officer = user.has_perm('events.transfer_org_ownership')
    if transfer.completed:
        return 'Already completed', 'This transfer has been completed.', 'alert-info'
    if transfer.is_expired:
        return ('Expired', 'This transfer has expired: its link works for a week. Start a new one if it is still '
                'wanted.', 'alert-warning')
    if not _still_stands(transfer):
        return ('No longer valid', 'The organization or its people have changed since this transfer was started, so its link '
                'no longer works. Start a new one if it is still wanted.', 'alert-warning')
    if transfer.org.locked and not officer:
        return ('Locked', 'This organization is locked, so only LNL can change its owner. Write to %s.'
                % ClubDetails.load().webmaster_email, 'alert-warning')
    if not officer and user != transfer.org.user_in_charge and timezone.now() < transfer.created + OWNER_ONLY_FOR:
        return ('On hold',
                'For the first 24 hours only the current owner can accept a transfer, so nothing changes hands behind '
                'the owner\'s back. If the owner can\'t be reached, open this link again after that.',
                'alert-warning')
    return None


class OrgVerificationCreate(SetFormMsgMixin, HasPermMixin, LoginRequiredMixin, CreateView):
    """Record that a client's billing details were checked."""
    model = OrgBillingVerificationEvent
    form_class = IOrgVerificationForm
    template_name = "form_crispy.html"
    msg = "Mark client billing as valid"
    perms = ('events.create_verifications',)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        org = get_object_or_404(Organization, pk=self.kwargs['org_id'])
        kwargs['org'] = org
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        org = get_object_or_404(Organization, pk=self.kwargs['org_id'])
        context.update(back_url=reverse("orgs:detail", args=(org.pk,)), back_label=org.name)
        return context

    def form_valid(self, form):
        messages.success(self.request, "Client billing marked as valid.", extra_tags='success')
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("orgs:detail", args=(self.kwargs['org_id'],))
