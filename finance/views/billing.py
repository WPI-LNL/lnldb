"""
The pages for billing an event: the Billing page, bills and multi-bills, the
multi-bill invoice, recording the worktag and the ISD a bill is charged to,
and deciding an event needs no bill.

The Billing page lists every bill by the stage it is at (see
:mod:`finance.billing`) and offers the next thing to do about each. It
replaced the events app's six billing lists, whose old addresses lead to its
tabs.

The bill pages came from the events app with the bills, and send people back
to the event's own page. The multi-bill pages have their own; see
*Multi-bills* below. All of them are under ``/db/finance/billing/`` and check
the events app's ``Bill event`` permission, which is what Officers hold. The
client's worktag form stays in the events app: every bill email ever sent
links to it there.

Either kind of bill is marked paid through one form, *Mark paid* (see
*Marking a bill paid* below), unless settling its payment in the queue
already did. The Billing page then closes the events, one at a time or ticked
together. One with money still owed on it takes a reason.
"""
import re
from collections import OrderedDict

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Prefetch, Q
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import capfirst, slugify
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, UpdateView

from data.models import ClubDetails
from emails import letters
from emails.generators import BillingEmailGenerator, DefaultLNLEmailGenerator as DLEG
from data.views import serve_file
from events import pricing
from events.clients import sga_warning
from events.documents import keep
from events.models import BaseEvent, Document
from events.states import LOCKED
from finance.billing import (CLOSABLE, CREATE_ISD, NO_BILL_NEEDED, PAID, READY, STAGE_HELP, STAGES,
                             WAITING_ON_APPROVAL, WAITING_ON_CLIENT, BillItem, attach_closing, attach_payments,
                             attach_unconfirmed, bill_events, billing_items, by_stage, canceled_with_costs, clear_isd,
                             client_tally, closable_items, close_item, event_item, filter_items, filter_multibills,
                             load_shown, money_owed_check, money_refusal, ready_sections, release_events, sent_on,
                             set_entered_into_workday, too_much)
from finance.billing_forms import (BillingEmailForm, BillingForm, BillingUpdateForm, BillISDForm, BillPaidForm,
                                   BillSentForm, BillWorktagForm, MultiBillChargeForm, MultiBillForm, MultiBillingEmailForm,
                                   NoBillNeededForm, check_amount)
from finance.calculators import bill_payments, latest_bill
from finance.checks import (OverrideForm, acknowledge, clear_overrides, overrides_for, record_overrides,
                            saved_past, stopped_page, trip)
from finance.filters import back_to, filter_context, get_filter_state
from finance.locks import lock_books, locks_books
from finance.multibill_invoice import (get_multibill_data, invoice_total, multibill_invoice_name,
                                       multibill_invoice_pdf)
from finance.models import (Billing, BillingEmail, MultiBilling, MultiBillingCharge, MultiBillingEmail,
                            NoBillNeeded, books_start_date, dollars, money, no_bill_needed_for)
from finance.views.shared import ROWS_PAGE, counted
from helpers.mixins import HasPermMixin, LoginRequiredMixin, SetFormMsgMixin
from helpers.revision import set_revision_comment
from helpers.util import row_id, row_ids
from pdfs.views import generate_event_bill_pdf_standalone


#: Multi-bills on one page of their list.
MULTIBILLS_PAGE = 40


class BillingPageMixin:
    """ Puts a generic bill view in the finance pages: the top bar, the Billing tab and a way back. """
    back_label = "Billing"
    # A bill is changed or deleted by posting its form, where the checks are.
    http_method_names = ['get', 'post', 'head', 'options']

    def get_back_url(self):
        return reverse('finance:billing')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(_billing_context(self.request, h2=self.msg, cancel_url=self.get_back_url(),
                                        back_label=self.back_label))
        # The event the bill is for, named under the title: "Add bill" alone does not say whose.
        billing = getattr(self, 'billing', None)
        event = context['bill_event'] = getattr(self, 'event', None) or (billing.event if billing else None)
        context['title_of'] = event.event_name if event else self.back_label
        return context


class EventBillMixin:
    """
    How the three pages for one event's bill start: for someone who may bill,
    take the books' lock on a POST, load the event as ``self.event``, and
    send a closed event's bill back to the event. ``refusal`` is for a
    view's own reasons to turn the person away after that.
    """
    perms = 'events.bill_event'

    def dispatch(self, request, *args, **kwargs):
        # Nothing about the event is said until the permission is checked:
        # without it, HasPermMixin refuses before any of the checks below.
        if not request.user.has_perm(self.perms):
            return super().dispatch(request, *args, **kwargs)
        if request.method == 'POST':
            lock_books()
        self.event = get_object_or_404(BaseEvent, pk=self.kwargs['event'])
        if self.event.closed:
            return _refuse_closed_event(request, self.event)
        return self.refusal(request) or super().dispatch(request, *args, **kwargs)

    def refusal(self, request):
        """ Where to send the person instead, with the reason said, or ``None`` to go on. """
        return None


class SaveAnywayMixin:
    """ Finance's checks on a page for one bill: its form's ``RULES`` stop a save, and *Save anyway* goes past them. """

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        self.posted = _override_posted(self.request, [form.instance])
        return form

    def form_valid(self, form):
        response = super().form_valid(form)
        _note_saved_past(self.request, record_overrides([self.object], self.posted.reason_given, self.request.user,
                                                        rules=form.RULES))
        return response

    def form_invalid(self, form):
        return self.render_to_response(self.get_context_data(
            form=form, **_override_context(self.request, self.posted, form)))


class BillingCreate(SaveAnywayMixin, EventBillMixin, BillingPageMixin, SetFormMsgMixin, HasPermMixin, LoginRequiredMixin, CreateView):
    """ Make a bill for one event, at its price as it is now. """
    model = Billing
    form_class = BillingForm
    template_name = "finance/bill_form.html"
    msg = "Add bill"

    def refusal(self, request):
        decided = no_bill_needed_for(self.event)
        if decided is not None:
            messages.error(request, "%s is marked No bill needed (%s). Undo that first to bill it."
                           % (self.event.event_name, decided.get_reason_display()))
            return HttpResponseRedirect(reverse('events:detail', args=(self.kwargs['event'],)) + "#billing")
        if self.event.group_id:
            messages.error(request, "%s is in the group %s, so it is billed with the rest of the group."
                           % (self.event.event_name, self.event.group))
            return HttpResponseRedirect(reverse('events:group', args=(self.event.group_id,)))
        # Its own bill would stand for it in finance while its share of the
        # multi-bill's payment still counted, so it would look billed twice.
        multibill = self.event.multibillings.order_by('-date_billed', '-pk').first()
        if multibill is not None:
            messages.error(request, "%s is on the multi-bill %s, so it is billed there. Take it off that "
                                    "multi-bill first to bill it on its own."
                           % (self.event.event_name, multibill.display_name))
            return HttpResponseRedirect(reverse('events:detail', args=(self.kwargs['event'],)) + "#billing")
        return None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        orgs = self.event.org.all()
        orgstrings = ", ".join(["%s's billing account was last verified: %s" % (
            o.name, date_format(o.verifications.latest().date, 'M j, Y') if o.verifications.exists() else "Never")
            for o in orgs])
        context['extra'] = orgstrings
        context['charge_warnings'] = charge_warnings([self.event])
        return context

    def get_form_kwargs(self):
        # The form fills the amount in from the event, and puts the bill on it.
        kwargs = super().get_form_kwargs()
        kwargs['event'] = self.event
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, "Bill added.", extra_tags='success')
        return super().form_valid(form)

    def get_success_url(self):
        if 'save-and-make-email' in self.request.POST:
            return reverse("finance:bill-email", args=(self.kwargs['event'], self.object.pk))
        else:
            return reverse("events:detail", args=(self.kwargs['event'],)) + "#billing"


class BillingUpdate(SaveAnywayMixin, EventBillMixin, BillingPageMixin, SetFormMsgMixin, HasPermMixin, LoginRequiredMixin, UpdateView):
    """ Change an event's bill, until it is paid. """
    model = Billing
    form_class = BillingUpdateForm
    template_name = "finance/bill_form.html"
    msg = "Edit bill"

    def refusal(self, request):
        bill = self.get_queryset().filter(pk=self.kwargs['pk']).first()
        if bill is not None and bill.date_paid:
            return _refuse_paid(request, bill, "changed")
        return None

    def get_queryset(self):
        return Billing.objects.filter(event=self.event)

    def get_object(self, *args, **kwargs):
        """ Validate preconditions for editing a bill """
        obj = super().get_object(*args, **kwargs)
        if obj.event.closed:
            raise PermissionDenied
        else:
            return obj

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['event'] = self.event
        return kwargs

    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        if self.object.isd_number:
            messages.warning(request, isd_warning(self.object))
        return response

    def form_valid(self, form):
        messages.success(self.request, "Bill saved.", extra_tags='success')
        response = super().form_valid(form)
        if self.object.isd_differs:
            messages.warning(self.request, isd_now_differs(self.object))
        return response

    def get_success_url(self):
        return reverse("events:detail", args=(self.kwargs['event'],)) + "#billing"


def _refuse_closed_event(request, event):
    """ Back to a closed event, whose bills can't be made, changed or deleted. """
    messages.error(request, 'Event is closed.')
    return HttpResponseRedirect(reverse('events:detail', args=(event.pk,)))


def _refuse_paid(request, bill, done):
    """
    Back to the bill, saying a paid bill can't be ``done`` and how to get
    there: mark it unpaid first.
    """
    name = _bill_name(bill)
    messages.error(request, "%s was marked paid on %s, so it can't be %s. Mark it unpaid first."
                   % (capfirst(name), date_format(bill.date_paid, 'M j, Y'), done))
    return HttpResponseRedirect(_bill_url(bill))


def isd_left_in_workday(bill):
    """ What to say about a recorded ISD when its bill is deleted, before and after. """
    return ("ISD %s for %s is in Workday, and deleting the bill does not cancel it. Cancel it there, or record it on "
            "the corrected bill." % (bill.isd_number, dollars(bill.isd_amount)))


class DeleteBillMixin:
    """
    Deleting either kind of bill. A paid one is refused. One that has an ISD
    says the ISD is still in Workday, on the way in and on the way out, and
    unlocks the events' worktag form: left locked, a corrected bill would have
    no ISD to remove and the client could not send a worktag for it.
    """

    def get(self, request, *args, **kwargs):
        bill = self.get_object()
        if bill.date_paid:
            return _refuse_paid(request, bill, "deleted")
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        bill = self.get_object()
        if bill.date_paid:
            return _refuse_paid(request, bill, "deleted")
        return super().post(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.object.isd_number:
            context['isd_warning'] = isd_left_in_workday(self.object)
        return context

    def form_valid(self, form):
        bill = self.object
        events = bill_events(bill)
        warning = isd_left_in_workday(bill) if bill.isd_number else None
        response = super().form_valid(form)
        if warning:
            release_events(events)
            messages.warning(self.request, warning)
        return response


class BillingDelete(EventBillMixin, DeleteBillMixin, BillingPageMixin, SetFormMsgMixin, HasPermMixin, LoginRequiredMixin,
                    DeleteView):
    """ Delete an event's bill, until it is paid. """
    model = Billing
    template_name = "finance/bill_confirm_delete.html"
    msg = "Delete this bill?"

    def get_queryset(self):
        return Billing.objects.filter(event=self.event)

    def get_object(self, *args, **kwargs):
        """ Validate preconditions for deleting a bill """
        obj = super().get_object(*args, **kwargs)
        if obj.event.closed:
            raise PermissionDenied
        else:
            return obj

    def get_success_url(self):
        return reverse("events:detail", args=(self.kwargs['event'],)) + "#billing"


class MultiBillingDelete(DeleteBillMixin, BillingPageMixin, SetFormMsgMixin, HasPermMixin, LoginRequiredMixin,
                         DeleteView):
    """ Delete a multi-bill, until it is paid or a payment is linked to it. """
    model = MultiBilling
    template_name = "finance/bill_confirm_delete.html"
    msg = "Delete this multi-bill?"
    perms = 'events.bill_event'

    @property
    def back_label(self):
        """ The multi-bill's name, as its own page is titled. """
        return self.object.display_name

    def get_back_url(self):
        return reverse('finance:multibill-detail', args=(self.kwargs['pk'],))

    def dispatch(self, request, *args, **kwargs):
        """
        Refuse, back on the bill's page, while a payment is linked to it:
        deleting it would leave the money credited to no event. Only once the
        permission is checked: the message names the bill.
        """
        if not request.user.has_perm(self.perms):
            return super().dispatch(request, *args, **kwargs)    # refuses, saying nothing
        if request.method == 'POST':
            lock_books()
        bill = MultiBilling.objects.filter(pk=kwargs.get('pk')).first()
        if bill is not None and bill.subledger_entries.exists():
            messages.error(request, "%s has payments linked to it in the ledger, so it can't be "
                                    "deleted. Link them to its events instead first."
                           % bill.display_name)
            return HttpResponseRedirect(reverse('finance:multibill-detail', args=[bill.pk]))
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, *args, **kwargs):
        """ Validate preconditions for deleting a multibill """
        obj = super().get_object(*args, **kwargs)
        if obj.events.filter(state__in=LOCKED).exists():
            raise PermissionDenied
        else:
            return obj

    def get_success_url(self):
        return reverse("finance:multibill-list")


class BillingEmailCreate(BillingPageMixin, SetFormMsgMixin, HasPermMixin, LoginRequiredMixin, CreateView):
    """ Email an event's bill to its client, starting from the Treasurer's usual words. """
    model = BillingEmail
    form_class = BillingEmailForm
    template_name = "finance/bill_form.html"
    msg = "Email client"
    perms = 'events.bill_event'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.has_perm(self.perms):
            return super().dispatch(request, *args, **kwargs)    # refuses, saying nothing
        self.billing = get_object_or_404(Billing, pk=self.kwargs['billing'], event=row_id(self.kwargs['event']))
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['billing'] = self.billing
        # The Treasurer's usual words (emails/letters.py), filled in for this bill, as a draft to change.
        event = self.billing.event
        key = getattr(event, 'workday_form_hash', None)  # an event from before 2019 has none
        pay = self.request.build_absolute_uri(
            reverse('events:worktag-form', args=[event.pk]) + '?verification=%s' % key) if key else ''
        values = {'client': event.org_to_be_billed or 'client', 'event': event.event_name, 'pay_link': pay,
                  'treasurer': self.request.user.get_full_name()}
        subject, body = letters.words('bill')
        if not key:  # nor a page to pay on, so the sentence that gives its address is left out
            body = re.sub(r'[^\n.!?]*\{pay_link\}[^\n.!?]*[.!?]?', '', body)
        kwargs['initial'] = {'subject': letters.fill_subject(subject, values), 'message': letters.fill(body, values)}
        return kwargs

    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        # The invoice is drawn from the event as it is now, whatever the bill says.
        now = BillItem(None, [self.billing.event], self.billing).price_now
        if now is not None and now != money(self.billing.amount):
            messages.warning(request, "The bill is for %s, but the event now comes to %s, which is what the attached "
                                      "invoice will show. Change one of them first if they should match."
                             % (dollars(self.billing.amount), dollars(now)))
        return response

    def form_valid(self, form):
        messages.success(self.request, "Bill emailed.", extra_tags='success')
        response = super().form_valid(form)
        pdf_handle = generate_event_bill_pdf_standalone(self.billing.event, request=self.request)
        transaction.on_commit(lambda: self.send(form.instance, pdf_handle))
        return response

    def send(self, i, pdf_handle):
        """ Email the bill, once it is saved. See :meth:`MultiBillingEmailCreate.send`. """
        event = self.billing.event
        to = list(i.email_to_users.values_list('email', flat=True))
        to.extend(list(i.email_to_orgs.values_list('exec_email', flat=True)))
        filename = "%s-bill.pdf" % slugify(event.event_name)
        attachments = [{"file_handle": pdf_handle, "name": filename}]
        email = BillingEmailGenerator(event=event, subject=i.subject, body=i.message, to_emails=to, attachments=attachments)
        email.send()
        i.sent_at = timezone.now()
        i.save()
        # Kept as it was sent, with the event's quotes and estimates
        keep(event, Document.Kind.INVOICE, pdf_handle, self.billing.amount, self.request.user, to)

    def get_success_url(self):
        return reverse("events:detail", args=(self.billing.event_id,)) + "#billing"


def charge_warnings(events):
    """
    ``[(event, words)]`` for the events whose funding doesn't fit who pays, such as a student organization about to be
    charged for what SGA usually pays for (``events.clients.sga_warning``).
    """
    return [(event, words) for event in events if (words := sga_warning(event))]


def _shown_multibill(pk):
    """
    A multi-bill to show, with its events and everything their prices are
    worked out from loaded at once. A page that saves its total loads the bill
    plainly instead, so the total is worked out from the rows as they are then.
    """
    bill = get_object_or_404(MultiBilling.objects.select_related('org')
                             .prefetch_related('charges', 'events__kind', 'events__billing_org__category',
                                               'events__org__category'), pk=pk)
    pricing.load(bill.events.all())
    return bill


class MultiBillingEmailCreate(BillingPageMixin, SetFormMsgMixin, HasPermMixin, LoginRequiredMixin, CreateView):
    """ Email a multi-bill to its client, starting from the Treasurer's usual words. """
    model = MultiBillingEmail
    form_class = MultiBillingEmailForm
    template_name = "finance/bill_form.html"
    msg = "Email client"
    perms = 'events.bill_event'

    @property
    def back_label(self):
        """ The multi-bill's name, as its own page is titled. """
        return self.multibilling.display_name

    def get_back_url(self):
        return reverse('finance:multibill-detail', args=(self.kwargs['multibilling'],))

    def dispatch(self, request, *args, **kwargs):
        if not request.user.has_perm(self.perms):
            return super().dispatch(request, *args, **kwargs)    # refuses, saying nothing
        pk = self.kwargs['multibilling']
        self.multibilling = get_object_or_404(MultiBilling, pk=pk) if request.method == 'POST' else _shown_multibill(pk)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['multibilling'] = self.multibilling
        # Written out as for a single bill, so the Treasurer edits a draft
        # rather than starting from nothing every time it is sent.
        breakdown = self.multibilling.breakdown()
        bill, rows = self.multibilling, breakdown['events']
        values = {'client': bill.org or 'client', 'bill': bill.display_name,
                  'what': 'your event' if len(rows) == 1 else 'these %d events' % len(rows),
                  'total': dollars(invoice_total(bill, breakdown)),
                  'events': ['%s (%s)' % (row['event'].event_name, date_format(timezone.localtime(row['event'].datetime_start), 'M j, Y'))
                             for row in rows],
                  'itemized': "Each event's itemized invoice follows it in the same file." if bill.attach_event_invoices
                  else '', 'treasurer': self.request.user.get_full_name()}
        subject, body = letters.words('multibill')
        kwargs['initial'] = {'subject': letters.fill_subject(subject, values), 'message': letters.fill(body, values)}
        return kwargs

    def get_context_data(self, **kwargs):
        return super().get_context_data(charge_warnings=charge_warnings(self.multibilling.events.all()), **kwargs)

    def form_valid(self, form):
        # The first time the client sees it, what they see is what is saved.
        if sent_on(self.multibilling) is None:
            lock_books()
            self.multibilling.refresh_from_db()
            over = too_much(self.multibilling.breakdown()['total'])
            if over:
                form.add_error(None, over)
                return self.form_invalid(form)
            if self.multibilling.recalculate() and self.multibilling.isd_differs:
                messages.warning(self.request, isd_now_differs(self.multibilling))
        messages.success(self.request, "Bill emailed.", extra_tags='success')
        response = super().form_valid(form)
        # Drawn before the books are let go of, so the invoice and the total saved agree.
        pdf_handle = multibill_invoice_pdf(self.multibilling, request=self.request)
        transaction.on_commit(lambda: self.send(form.instance, pdf_handle))
        return response

    def send(self, i, pdf_handle):
        """
        Email the multi-bill, once it is saved and the books are let go of: a slow mail server would keep every other
        change waiting. One that can't be sent shows an error, and the bill lists it as not sent.
        """
        to = list(i.email_to_users.values_list('email', flat=True))
        to.extend(list(i.email_to_orgs.values_list('exec_email', flat=True)))
        attachments = [{"file_handle": pdf_handle, "name": multibill_invoice_name(self.multibilling)}]
        email = DLEG(subject=i.subject, body=i.message, to_emails=to, reply_to=[ClubDetails.load().treasurer_email],
                     bcc=[ClubDetails.load().treasurer_email], attachments=attachments)
        email.send()
        i.sent_at = timezone.now()
        i.invoice.save('invoice.pdf', ContentFile(pdf_handle), save=False)
        i.save()
        # A group's is on its own page too, with its quotes and estimates.
        group = self.multibilling.group
        if group is not None:
            keep(group, Document.Kind.INVOICE, pdf_handle, self.multibilling.amount, self.request.user, to)

    def get_success_url(self):
        return reverse("finance:multibill-detail", args=(self.multibilling.pk,))


# ---------------------------------------------------------------------------
# What a bill is charged to, and events that need no bill
#
# The worktag, when the client sent it by email; then the ISD created in
# Workday for it, with its number. Both kinds of bill take the same forms. And
# the Treasurer's decision that an event will not be billed, which can be
# undone.
# ---------------------------------------------------------------------------

def isd_warning(bill):
    """ What to say before a bill with a recorded ISD is changed. """
    return ("ISD %s was created for %s. If this changes what the bill comes to, the ISD in Workday will no longer "
            "match it: change the ISD in Workday too, then record the new amount."
            % (bill.isd_number, dollars(bill.isd_amount)))


def isd_now_differs(bill):
    """ What to say once a change has left a bill no longer matching its ISD. """
    return ("ISD %s charges %s, but the bill now comes to %s. Change the ISD in Workday, then record the new "
            "amount." % (bill.isd_number, dollars(bill.isd_amount), dollars(bill.amount)))


def _bill_closed(request, bill, events):
    """ The response refusing to change a bill with a closed event, or ``None``. """
    if any(event.closed for event in events):
        messages.error(request, "An event on this bill is closed, so the bill can't be changed.")
        return HttpResponseRedirect(_bill_url(bill))
    return None


def _bill_url(bill):
    if isinstance(bill, MultiBilling):
        return reverse('finance:multibill-detail', args=(bill.pk,))
    return reverse('events:detail', args=(bill.event_id,)) + '#billing'


def _way_back(request, bill, default, event=None):
    """
    ``cancel_url``, and ``back_label`` that says where it goes, for a form several pages open. ``title_of`` and
    ``record_url`` are the event or multi-bill the form is about, or ``event`` for one with no bill.
    """
    url = back_to(request, default)
    record = bill if isinstance(bill, MultiBilling) else event or bill.event
    name = record.display_name if record is bill else record.event_name
    record_url = _bill_url(bill) if bill else reverse('events:detail', args=(record.pk,))
    places = {reverse('finance:billing'): "Billing", reverse('finance:multibill-list'): "Multi-bills",
              reverse('finance:events'): "Events", record_url.split('#')[0]: name}
    return {'cancel_url': url, 'back_label': places.get(url.split('#')[0].split('?')[0], "Back"),
            'title_of': name, 'record_url': record_url}


def _record_workday(request, bill, form_class):
    """
    Record a bill's worktag, or its ISD, with ``form_class``, and go back to
    the Billing page at the stage the bill has reached.

    A paid bill is past both; so is any bill with a closed event, as for every
    other change to a bill. On the ISD form, *Remove the ISD* takes a recorded
    ISD off again.
    """
    events = bill_events(bill)
    refused = _bill_closed(request, bill, events)
    if refused:
        return refused
    if bill.date_paid:
        messages.error(request, "This bill was paid on %s, so what it was charged to can no longer change. "
                                "Mark it unpaid first." % date_format(bill.date_paid, 'M j, Y'))
        return HttpResponseRedirect(_bill_url(bill))
    item = BillItem(None, events, bill)
    name = item.name
    if request.method == 'POST' and 'remove-isd' in request.POST and bill.isd_number:
        number = bill.isd_number
        set_revision_comment("Removed ISD %s from the bill" % number, None)
        clear_isd(bill, events)
        clear_overrides(bill, ('isd-format', 'isd-twice', 'isd-after-today'))
        messages.success(request, "Removed ISD %s from %s. It is back at Create ISD." % (number, name))
        return HttpResponseRedirect(back_to(request, billing_url(CREATE_ISD)))
    posted = _override_posted(request, [bill])
    form = form_class(request.POST or None, bill=bill, events=events)
    if request.method == 'POST' and form.is_valid():
        if form_class is BillISDForm:
            set_revision_comment("Recorded ISD %s" % form.cleaned_data['isd_number'], None)
            form.save(user=request.user)
            _note_saved_past(request, record_overrides([bill], posted.reason_given, request.user,
                                                       rules=form_class.RULES))
            messages.success(request, "Recorded ISD %s for %s. It is waiting on approval."
                             % (bill.isd_number, name))
            if bill.isd_differs:
                messages.warning(request, "The ISD charges %s, and the bill comes to %s."
                                 % (dollars(bill.isd_amount), dollars(bill.amount)))
            return HttpResponseRedirect(back_to(request, billing_url(WAITING_ON_APPROVAL)))
        form.save(user=request.user)
        _note_saved_past(request, record_overrides([bill], posted.reason_given, request.user,
                                                   rules=form_class.RULES))
        messages.success(request, "Recorded worktag %s for %s. It is ready for its ISD." % (bill.worktag_charged, name))
        return HttpResponseRedirect(back_to(request, billing_url(CREATE_ISD)))
    isd = form_class is BillISDForm
    context = _billing_context(
        request, h2="Enter worktag" if not isd else "Change ISD" if bill.isd_number else "Record ISD", bill=bill,
        item=item, form=form, isd=isd, overrides=overrides_for([bill]), **_way_back(request, bill, billing_url()))
    context.update(_override_context(request, posted, form))
    return render(request, 'finance/bill_workday_form.html', context)


def _override_posted(request, records):
    """
    The *Save anyway* box as posted, with ``records`` told which checks it
    lets through; an empty one when nothing was posted.
    """
    if request.method != 'POST':
        return OverrideForm(prefix='override')
    posted = OverrideForm(request.POST, prefix='override')
    acknowledge(records, posted.acknowledged())
    return posted


def _override_context(request, posted, *forms):
    """ ``override`` and ``fixes_needed`` for a page whose save stopped, or the empty box. """
    if request.method != 'POST':
        return {'override': posted, 'fixes_needed': False}
    override, fixes_needed = stopped_page(posted, *forms)
    return {'override': override, 'fixes_needed': fixes_needed}


def _note_saved_past(request, written):
    """ Say so when the save went past a check. """
    if saved_past(written):
        messages.warning(request, "Saved past a check. It is on the bill's page and on the Overrides report.")


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def bill_worktag(request, event, pk):
    """ Record the worktag a client sent by email for their bill. """
    return _record_workday(request, get_object_or_404(Billing, pk=pk, event_id=row_id(event)), BillWorktagForm)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def bill_isd(request, event, pk):
    """ Record the ISD created in Workday for a bill, or change or remove it. """
    return _record_workday(request, get_object_or_404(Billing, pk=pk, event_id=row_id(event)), BillISDForm)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def multibill_worktag(request, pk):
    """ Record the worktag a multi-bill's client sent back. """
    return _record_workday(request, get_object_or_404(MultiBilling, pk=pk), BillWorktagForm)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def multibill_isd(request, pk):
    """ Record the ISD created in Workday for a multi-bill, or change or remove it. """
    return _record_workday(request, get_object_or_404(MultiBilling, pk=pk), BillISDForm)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def no_bill_needed(request, event):
    """
    Decide that an event reviewed for billing will not be billed, and why, or
    change the reason. Only for an event with no bill: one that has a bill is
    being billed.
    """
    event = get_object_or_404(BaseEvent, pk=event)
    page = reverse('events:detail', args=(event.pk,)) + '#billing'
    if event.closed or not event.reviewed:
        messages.error(request, "%s is %s." % (event.event_name,
                                               'closed' if event.closed else 'not reviewed for billing yet'))
        return HttpResponseRedirect(page)
    if latest_bill(event) is not None:
        messages.error(request, "%s has a bill. Delete the bill first if it should not be billed." % event.event_name)
        return HttpResponseRedirect(page)
    decided = no_bill_needed_for(event)
    item = event_item(event, None, no_bill=decided)
    form = NoBillNeededForm(request.POST or None, instance=decided or NoBillNeeded(event=event),
                            suggested=decided is None and item.suggest_no_bill)
    if request.method == 'POST' and form.is_valid():
        record = form.save(commit=False)
        if form.has_changed():
            # The Treasurer's own now, so undoing the review leaves it. Saved as it was, it is still the site's.
            record.automatic = False
        record.decided_by = request.user
        record.decided_on = timezone.now()
        record.save()
        messages.success(request, "%s needs no bill: %s." % (event.event_name, record.get_reason_display()))
        return HttpResponseRedirect(back_to(request, billing_url(READY)))
    context = _billing_context(request, h2="No bill needed", event=event, item=item, form=form, decided=decided,
                               **_way_back(request, None, billing_url(READY), event=event))
    return render(request, 'finance/no_bill_needed_form.html', context)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@require_POST
@locks_books
def no_bill_needed_undo(request, event):
    """ Undo deciding an event needs no bill, so it is ready to bill again. """
    decided = get_object_or_404(NoBillNeeded.objects.select_related('event'), event_id=row_id(event))
    if decided.event.closed:
        messages.error(request, "%s is closed." % decided.event.event_name)
        return HttpResponseRedirect(reverse('events:detail', args=(event,)))
    decided.delete()
    messages.success(request, "%s is ready to bill again." % decided.event.event_name)
    return HttpResponseRedirect(back_to(request, billing_url(NO_BILL_NEEDED)))


# ---------------------------------------------------------------------------
# The Billing page
#
# Every bill by the stage it is at, one tab per stage, longest-waiting first,
# each row with the next thing to do about it. The stages are worked out in
# finance.billing, which the event page's Next step box and the Owed to LNL
# report read too.
# ---------------------------------------------------------------------------

def billing_url(stage=None):
    """ The Billing page, open at a stage's tab. """
    url = reverse('finance:billing')
    return '%s?stage=%s' % (url, stage) if stage else url


@login_required
@permission_required('events.bill_event', raise_exception=True)
def billing_page(request):
    """
    The Billing page: one tab per stage, with how many bills are at each.

    The filter bar's fiscal year narrows the rows to events that started in
    it, and each tab says how many more are waiting in other years, because a
    bill does not stop needing work when the year turns. The partition keeps
    film showings (Projection) apart from everything else. *Paid* and *No bill
    needed* hold years of events, so they are paged; every count is of all of them.
    """
    stage = request.GET.get('stage')
    if stage not in STAGES:
        stage = READY
    state = get_filter_state(request)
    every_year = filter_items(billing_items(request.user), is_projection=state.projection_flag)
    this_year = by_stage(filter_items(every_year, fiscal_year=state.fiscal_year))
    all_years = by_stage(every_year)
    tabs = [{'stage': key, 'label': label, 'count': len(this_year[key]),
             'elsewhere': len(all_years[key]) - len(this_year[key])}
            for key, label in STAGES.items()]
    rows, page = this_year[stage], None
    elsewhere = len(all_years[stage]) - len(rows)
    if stage in CLOSABLE:
        page = Paginator(rows, ROWS_PAGE).get_page(request.GET.get('page'))
        rows = page.object_list
    load_shown(rows)
    if stage in (WAITING_ON_CLIENT, CREATE_ISD, WAITING_ON_APPROVAL):
        attach_payments(rows)
        attach_unconfirmed(rows)
    elif stage in CLOSABLE:
        # Whether each can be closed: nothing still owed, and over.
        attach_closing(rows)
    context = _billing_context(
        request, h2="Billing", stage=stage, stage_label=STAGES[stage], stage_help=STAGE_HELP[stage], tabs=tabs,
        rows=rows, page=page, elsewhere=elsewhere, here=request.get_full_path(),
        can_close=stage in CLOSABLE and request.user.has_perm('events.close_event'))
    if stage == READY:
        context['ready'] = ready_sections(rows)
        context['canceled'] = canceled_with_costs(request.user, state.projection_flag)
    return render(request, 'finance/billing.html', context)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@permission_required('events.close_event', raise_exception=True)
@require_POST
@locks_books
def billing_close(request):
    """
    Close events from the Billing page's Paid and No bill needed tabs: the
    row whose Close button was pressed (``only``), or every ticked row
    (``close``). A multi-bill's row closes each of its events still open.

    Each event is closed exactly as the event page's Close button closes it,
    by the same permission, and named "Closed" in its history. A row with an
    event that isn't over is left alone, and so is one no longer at either
    stage: marked unpaid, or closed since the page was drawn. One with money
    still owed on it is a check: the rest are closed, and a page says how much
    is owed and asks why to close it anyway.
    """
    back = back_to(request, billing_url(PAID))
    keys = list(OrderedDict.fromkeys(request.POST.getlist('only') or request.POST.getlist('close')))
    if not keys:
        messages.info(request, "Tick the events to close first.")
        return HttpResponseRedirect(back)
    items = {item.key: item for item in closable_items(request.user)}
    set_revision_comment("Closed", None)
    posted = _override_posted(request, [items[key].bill for key in keys if key in items and items[key].bill])
    closed, stopped, checks, written, coming, gone = [], [], [], [], [], 0
    for key in keys:
        item = items.get(key)
        if item is None:
            gone += 1
            continue
        if item.not_over:
            coming.append(item.name)
            continue
        if money_refusal(item):
            tripped = trip('closed-money-owed', money_owed_check(item), item.bill, item.owed)
            if tripped is not None:
                stopped.append(item)
                checks.append(tripped)
                continue
        closed.extend(close_item(item, request.user))
        if item.bill is not None:
            written.extend(record_overrides([item.bill], posted.reason_given, request.user,
                                            rules=('closed-money-owed',)))
    if closed:
        messages.success(request, "Closed %s: %s." % (
            counted(len(closed), "event"), ", ".join(event.event_name for event in closed)))
    _note_saved_past(request, written)
    if coming:
        messages.warning(request, "Not closed, because %s: %s. Nobody can check in to a closed event. Close %s "
                                  "once %s over, or from its own page."
                         % (("it isn't over yet", ", ".join(coming), "it", "it's") if len(coming) == 1 else
                            ("they aren't over yet", ", ".join(coming), "each", "it's")))
    if gone:
        messages.warning(request, "%s no longer paid or needing no bill, or already closed, so %s left alone."
                         % (counted(gone, "row was", "rows were"), "it was" if gone == 1 else "they were"))
    if stopped:
        override = posted.for_page(checks)
        override.missing_reason = bool(posted.ticked_without_reason)
        return render(request, 'finance/close_owed.html', _billing_context(
            request, h2="Close with money still owed?", items=stopped, override=override, fixes_needed=False,
            cancel_url=back, back_label="Billing"))
    return HttpResponseRedirect(back)


# ---------------------------------------------------------------------------
# Multi-bills
#
# One bill for several events. Its total is worked out, not typed (see
# MultiBilling.breakdown), and saved whenever its events or charges change
# while it is unpaid. Once it is paid nothing about it can change until it is
# marked unpaid again, and an event on it that has been closed locks it the way
# a closed event locks its own bill.
# ---------------------------------------------------------------------------

def _billing_context(request, **extra):
    """ What a billing page is drawn with: what it passes, and the filter bar. """
    context = dict(extra)
    context.update(filter_context(request))
    return context


def _refuse_change(request, bill):
    """
    Why a multi-bill cannot be changed now, as the response to send instead,
    or ``None`` when it can.

    A closed event locks the bill outright, as it did before multi-bills moved
    here. A paid bill only needs marking unpaid first, so that is said rather
    than refused.
    """
    if bill.events.filter(state__in=LOCKED).exists():
        raise PermissionDenied
    if bill.date_paid:
        messages.error(request, "%s was marked paid on %s, so it can't be changed. Mark it unpaid first."
                       % (bill.display_name, date_format(bill.date_paid, 'M j, Y')))
        return HttpResponseRedirect(reverse('finance:multibill-detail', args=(bill.pk,)))
    return None


@login_required
@permission_required('events.bill_event', raise_exception=True)
def multibill_list(request):
    """ The multi-bills of the year and side the filter bar asks for, newest first, with where each stands. """
    state = get_filter_state(request)
    every_year = filter_multibills(MultiBilling.objects.all(), is_projection=state.projection_flag)
    this_year = filter_multibills(every_year, fiscal_year=state.fiscal_year)
    bills = (MultiBilling.objects.filter(pk__in=this_year.values('pk')).select_related('org')
             .prefetch_related(Prefetch('events', BaseEvent.objects.non_polymorphic()), 'multibillingemail_set')
             .annotate(last_emailed=Max('multibillingemail__sent_at'),
                       closed_events=Count('events', filter=Q(events__state__in=LOCKED), distinct=True))
             .order_by('-date_billed', '-pk'))
    page = Paginator(bills, MULTIBILLS_PAGE).get_page(request.GET.get('page'))
    for bill in page.object_list:
        bill.last_sent = sent_on(bill)
        bill.sent_by_hand = bill.sent_on is not None and bill.sent_on == bill.last_sent
    return render(request, 'finance/multibillings.html',
                  _billing_context(request, h2="Multi-bills", page=page,
                                   elsewhere=every_year.count() - page.paginator.count))


@login_required
@permission_required('events.bill_event', raise_exception=True)
def multibill_detail(request, pk):
    """
    One multi-bill: what it covers, what it comes to and why, who it went to
    and when, and what can be done with it next.
    """
    bill = _shown_multibill(pk)
    breakdown = bill.breakdown()
    saved = money(bill.amount)
    has_closed = any(row['event'].closed for row in breakdown['events'])
    received, last_payment = bill_payments(bill)
    emails = (bill.multibillingemail_set.order_by('-sent_at', '-pk')
              .prefetch_related('email_to_users', 'email_to_orgs'))
    context = _billing_context(
        request, h2=bill.display_name, title_of="Multi-bills", bill=bill, breakdown=breakdown, saved_total=saved,
        total_differs=breakdown['total'] != saved, invoice_keeps=invoice_total(bill, breakdown) == saved,
        clients=client_tally(row['event'] for row in breakdown['events']),
        has_closed_events=has_closed, can_change=not has_closed and not bill.date_paid,
        received=received, last_payment=last_payment, emails=emails,
        charge_warnings=[] if bill.date_paid else charge_warnings(row['event'] for row in breakdown['events']),
        overrides=overrides_for([bill] + list(bill.charges.all())))
    return render(request, 'finance/multibill_detail.html', context)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def multibill_edit(request, pk=None):
    """
    Create a multi-bill, or change an unpaid one: its events, who it is billed
    to, its name. The total follows on its own.
    """
    bill = None
    if pk:
        bill = get_object_or_404(MultiBilling, pk=pk)
        refused = _refuse_change(request, bill)
        if refused:
            return refused
    # The events ticked on the Billing page's Ready to bill tab come ticked
    # here, and the list widens to every billable event when one of them is
    # not marked to be billed in bulk, so it is there to be ticked. They stay
    # in the address the form posts back to, so the list is the same then.
    chosen = [] if bill else row_ids(request.GET.getlist('events'))
    show = request.GET.get('show_nonbulk_events')
    include_unmarked = (show == 'true' if show else
                        BaseEvent.objects.filter(pk__in=chosen, billed_in_bulk=False).exists())
    before = bill_events(bill) if bill else []
    form = MultiBillForm(request.POST or None, instance=bill, include_unmarked=include_unmarked,
                         initial={'events': chosen} if chosen else None)
    posted = _override_posted(request, [form.instance])
    if request.method == 'POST' and form.is_valid():
        # Its history keeps no list of its events (see MultiBilling), so this says which.
        set_revision_comment("%s the multi-bill, for %s" % (
            "Changed" if pk else "Created", ", ".join(event.event_name for event in form.cleaned_data['events'])),
            form)
        saved = form.save()
        if saved.isd_number:
            # Its ISD is no longer an event's that was taken off, and is one's that was added.
            after = bill_events(saved)
            release_events([event for event in before if event not in after])
            set_entered_into_workday([event for event in after if event not in before], True)
        # Only the box this form has: the bill's ISD and dates are other pages'.
        _note_saved_past(request, record_overrides([saved], posted.reason_given, request.user, rules=form.RULES))
        messages.success(request, "%s %s. It comes to %s."
                         % ("Saved" if pk else "Added", saved.display_name, dollars(saved.amount)))
        if saved.isd_differs:
            messages.warning(request, isd_now_differs(saved))
        if 'save-and-email' in request.POST:
            return HttpResponseRedirect(reverse('finance:multibill-email', args=(saved.pk,)))
        return HttpResponseRedirect(reverse('finance:multibill-detail', args=(saved.pk,)))
    cancel_url = (reverse('finance:multibill-detail', args=(bill.pk,)) if bill
                  else reverse('finance:multibill-list'))
    context = _billing_context(
        request, h2="Edit multi-bill" if bill else "Add multi-bill", bill=bill, form=form, include_unmarked=include_unmarked,
        chosen=chosen, cancel_url=cancel_url, back_label=bill.display_name if bill else "Multi-bills",
        title_of=bill.display_name if bill else None)
    context.update(_override_context(request, posted, form))
    return render(request, 'finance/multibill_form.html', context)


def _totals_without(bill, charge):
    """ What ``bill`` comes to now without ``charge``, and what its events do, which a percentage is of. """
    now = bill.breakdown()
    return (sum((row['total'] for row in now['charges'] if row['charge'].pk != charge.pk), now['events_total']),
            now['events_total'])


def _refuse_total(request, bill, total):
    """ Back to the bill, saying why it can't be saved at ``total``, or ``None`` when it can. """
    over = too_much(total)
    if over is None:
        return None
    messages.error(request, over)
    return HttpResponseRedirect(_bill_url(bill))


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def multibill_charge(request, pk, charge_pk=None):
    """ Add one of a multi-bill's own charges, or change one. The total follows. """
    bill = get_object_or_404(MultiBilling, pk=pk)
    refused = _refuse_change(request, bill)
    if refused:
        return refused
    charge = (get_object_or_404(MultiBillingCharge, pk=charge_pk, multibilling=bill) if charge_pk
              else MultiBillingCharge(multibilling=bill))
    posted = _override_posted(request, [charge, bill])
    form = MultiBillChargeForm(request.POST or None, instance=charge)
    if request.method == 'POST' and form.is_valid():
        others, events_total = _totals_without(bill, charge)
        total = others + sum(form.save(commit=False).amounts(events_total))
        over = too_much(total)
        if over:
            form.add_error(None, over)
        # A discount beyond 100% has been asked about already, and means the same.
        if (form.cleaned_data['percent'] or 0) >= -100:
            check_amount(form, total, bill)
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Changed a charge" if charge_pk else "Added a charge", form)
        saved = form.save()
        _note_saved_past(request, record_overrides([saved], posted.reason_given, request.user)
                         + record_overrides([bill], posted.reason_given, request.user, rules=('bill-below-zero',)))
        bill.recalculate()
        messages.success(request, "%s %s. %s now comes to %s."
                         % ("Saved" if charge_pk else "Added", saved.description, bill.display_name,
                            dollars(bill.amount)))
        if bill.isd_differs:
            messages.warning(request, isd_now_differs(bill))
        return HttpResponseRedirect(reverse('finance:multibill-detail', args=(bill.pk,)))
    context = _billing_context(
        request, h2="Edit charge" if charge_pk else "Add charge", bill=bill, form=form,
        cancel_url=reverse('finance:multibill-detail', args=(bill.pk,)), back_label=bill.display_name,
        title_of=bill.display_name, overrides=overrides_for([charge]))
    context.update(_override_context(request, posted, form))
    return render(request, 'finance/multibill_charge_form.html', context)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@require_POST
@locks_books
def multibill_charge_delete(request, pk, charge_pk):
    """ Take one of a multi-bill's own charges off it. The total follows. """
    bill = get_object_or_404(MultiBilling, pk=pk)
    refused = _refuse_change(request, bill)
    if refused:
        return refused
    charge = get_object_or_404(MultiBillingCharge, pk=charge_pk, multibilling=bill)
    refused = _refuse_total(request, bill, _totals_without(bill, charge)[0])
    if refused:
        return refused
    set_revision_comment("Removed the charge %s" % charge.description, None)
    clear_overrides(charge)
    charge.delete()
    bill.recalculate()
    messages.success(request, "Removed %s. %s now comes to %s."
                     % (charge.description, bill.display_name, dollars(bill.amount)))
    if bill.isd_differs:
        messages.warning(request, isd_now_differs(bill))
    return HttpResponseRedirect(reverse('finance:multibill-detail', args=(bill.pk,)))


@login_required
@permission_required('events.bill_event', raise_exception=True)
@require_POST
@locks_books
def multibill_update_total(request, pk):
    """
    Save what an unpaid multi-bill comes to now, after an event's price
    changed since the total was last saved.
    """
    bill = get_object_or_404(MultiBilling, pk=pk)
    refused = _refuse_change(request, bill)
    refused = refused or _refuse_total(request, bill, bill.breakdown()['total'])
    if refused:
        return refused
    before = dollars(bill.amount)
    set_revision_comment("Recalculated the total", None)
    if bill.recalculate():
        messages.success(request, "%s now comes to %s; it was %s."
                         % (bill.display_name, dollars(bill.amount), before))
        if bill.isd_differs:
            messages.warning(request, isd_now_differs(bill))
    else:
        messages.info(request, "%s already comes to %s." % (bill.display_name, before))
    return HttpResponseRedirect(reverse('finance:multibill-detail', args=(bill.pk,)))


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def multibill_mark_paid(request, pk):
    """ The *Mark paid* form for a multi-bill. See :func:`_mark_paid`. """
    bill = get_object_or_404(MultiBilling, pk=pk)
    return _mark_paid(request, bill)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@require_POST
@locks_books
def multibill_mark_unpaid(request, pk):
    """ Undo marking a multi-bill paid, so it can be changed again. """
    bill = get_object_or_404(MultiBilling, pk=pk)
    return _mark_unpaid(request, bill)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def multibill_mark_sent(request, pk):
    """ The *Mark sent* form for a multi-bill. See :func:`_mark_sent`. """
    bill = get_object_or_404(MultiBilling, pk=pk)
    return _mark_sent(request, bill)


# ---------------------------------------------------------------------------
# Marking a bill paid
#
# A bill is marked paid either when the payment settled for it in the ingestion
# queue covers it (the queue offers to, dated the day the money arrived)
# or here. This form is the only other way, for either kind of bill: it
# replaced the events app's one-click Mark Paid, which stamped today's date
# whenever the money had actually arrived, and finance's own Mark bill paid
# button. When no payment received through Workday covers the bill it asks how it
# was paid, so a bill marked paid with nothing behind it always says why.
# ---------------------------------------------------------------------------

def _bill_name(bill):
    """ "the bill for Spring Gala", or a multi-bill's name. """
    if isinstance(bill, MultiBilling):
        return bill.display_name
    return "the bill for %s" % bill.event.event_name


def _mark_paid(request, bill):
    """
    When a bill was paid, and how, if not through Workday.

    The date starts as the day the last of its payment reached Workday when
    the payments received against its events cover it, and today otherwise: a
    check handed over, or a bill from before the books start, has nothing
    received to read a date from, and then how it was paid must be said.
    """
    back = _bill_url(bill)
    refused = _bill_closed(request, bill, bill_events(bill))
    if refused:
        return refused
    name = _bill_name(bill)
    if bill.date_paid:
        messages.info(request, "%s was already marked paid on %s."
                      % (capfirst(name), date_format(bill.date_paid, 'M j, Y')))
        return HttpResponseRedirect(back)
    received, last_payment = bill_payments(bill)
    owed = money(bill.amount)
    covered = owed > 0 and received >= owed and last_payment is not None
    posted = _override_posted(request, [bill])
    form = BillPaidForm(request.POST or None, covered=covered, bill=bill,
                        initial={'date_paid': last_payment if covered else timezone.localdate()})
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Marked paid", None)
        bill.date_paid = form.cleaned_data['date_paid']
        bill.paid_note = form.cleaned_data['paid_note']
        bill.save(update_fields=['date_paid', 'paid_note'])
        _note_saved_past(request, record_overrides([bill], posted.reason_given, request.user,
                                                   rules=BillPaidForm.RULES))
        messages.success(request, "Marked %s paid on %s." % (name, date_format(bill.date_paid, 'M j, Y')))
        return HttpResponseRedirect(back_to(request, back))
    start = books_start_date()
    before_books = start is not None and any(
        timezone.localtime(event.datetime_start).date() < start for event in bill_events(bill))
    context = _billing_context(request, h2="Mark paid", bill=bill, form=form, received=received,
                               owed=owed, covered=covered, last_payment=last_payment, books_start=start,
                               before_books=before_books, is_multibill=isinstance(bill, MultiBilling),
                               **_way_back(request, bill, back))
    context.update(_override_context(request, posted, form))
    return render(request, 'finance/bill_paid_form.html', context)


def _mark_sent(request, bill):
    """
    When a bill reached its client some other way than its email, and how.

    Emailing a bill records that it went out; a bill handed over in person, or
    sent from the Treasurer's own inbox, is marked sent here instead, and moves
    on to *Waiting on client* just the same. *Mark not sent* takes it off
    again. A paid bill is past needing either.
    """
    back = _bill_url(bill)
    refused = _bill_closed(request, bill, bill_events(bill))
    if refused:
        return refused
    name = _bill_name(bill)
    if bill.date_paid:
        messages.info(request, "%s was paid on %s, so it is past being sent."
                      % (capfirst(name), date_format(bill.date_paid, 'M j, Y')))
        return HttpResponseRedirect(back)
    if request.method == 'POST' and 'unsend' in request.POST:
        set_revision_comment("Marked not sent", None)
        bill.sent_on = None
        bill.sent_note = ''
        bill.save(update_fields=['sent_on', 'sent_note'])
        clear_overrides(bill, BillSentForm.RULES)
        messages.success(request, "%s is no longer marked sent." % capfirst(name))
        return HttpResponseRedirect(back_to(request, back))
    posted = _override_posted(request, [bill])
    form = BillSentForm(request.POST or None, bill=bill,
                        initial={'sent_on': bill.sent_on or timezone.localdate(), 'sent_note': bill.sent_note})
    if request.method == 'POST' and form.is_valid():
        set_revision_comment("Marked sent", None)
        bill.sent_on = form.cleaned_data['sent_on']
        bill.sent_note = form.cleaned_data['sent_note']
        bill.save(update_fields=['sent_on', 'sent_note'])
        _note_saved_past(request, record_overrides([bill], posted.reason_given, request.user,
                                                   rules=BillSentForm.RULES))
        messages.success(request, "Marked %s sent on %s." % (name, date_format(bill.sent_on, 'M j, Y')))
        return HttpResponseRedirect(back_to(request, back))
    context = _billing_context(request, h2="Change sent date" if bill.sent_on else "Mark sent", bill=bill, form=form,
                               is_multibill=isinstance(bill, MultiBilling), **_way_back(request, bill, back))
    context.update(_override_context(request, posted, form))
    return render(request, 'finance/bill_sent_form.html', context)


def _mark_unpaid(request, bill):
    """ Take a bill's paid date off, and how it was paid, so it can be changed again. """
    back = _bill_url(bill)
    refused = _bill_closed(request, bill, bill_events(bill))
    if refused:
        return refused
    set_revision_comment("Marked unpaid", None)
    bill.date_paid = None
    bill.paid_note = ''
    bill.save(update_fields=['date_paid', 'paid_note'])
    clear_overrides(bill, BillPaidForm.RULES + ('closed-money-owed',))
    name = _bill_name(bill)
    messages.success(request, "%s is unpaid again." % capfirst(name))
    return HttpResponseRedirect(back_to(request, back))


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def bill_mark_paid(request, event, pk):
    """ The *Mark paid* form for one event's bill. See :func:`_mark_paid`. """
    bill = get_object_or_404(Billing.objects.select_related('event'), event_id=row_id(event), pk=pk)
    return _mark_paid(request, bill)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@locks_books
def bill_mark_sent(request, event, pk):
    """ The *Mark sent* form for one event's bill. See :func:`_mark_sent`. """
    bill = get_object_or_404(Billing.objects.select_related('event'), event_id=row_id(event), pk=pk)
    return _mark_sent(request, bill)


@login_required
@permission_required('events.bill_event', raise_exception=True)
@require_POST
@locks_books
def bill_mark_unpaid(request, event, pk):
    """ Undo marking one event's bill paid. """
    bill = get_object_or_404(Billing.objects.select_related('event'), event_id=row_id(event), pk=pk)
    return _mark_unpaid(request, bill)


# ---------------------------------------------------------------------------
# The multi-bill invoice
#
# Drawn in the 2025 invoice's style, by the same engine (WeasyPrint) and from
# the same stylesheet as the single-event invoice, so the two look alike. When
# the bill says so, each event's own invoice follows it, made by the code that
# makes it when the event is billed alone.
# ---------------------------------------------------------------------------

@login_required
@permission_required('events.view_event_billing', raise_exception=True)
def sent_multibill_pdf(request, pk):
    """ A multi-bill's invoice as one of its emails sent it. """
    email = get_object_or_404(MultiBillingEmail.objects.exclude(invoice=''), pk=pk)
    return serve_file(request, email.invoice, forced_name=multibill_invoice_name(email.multibilling))


@login_required
@permission_required('events.view_event_billing', raise_exception=True)
def generate_multibill_pdf(request, multibilling):
    """ The multi-bill's invoice. ``?raw=true`` gives the bill's own page as HTML, without the events' invoices. """
    multibilling = _shown_multibill(multibilling)
    if request.GET.get('raw'):
        return HttpResponse(render_to_string('finance/multibill_invoice.html', get_multibill_data(multibilling),
                                             request=request))
    resp = HttpResponse(multibill_invoice_pdf(multibilling, request=request), content_type='application/pdf')
    resp['Content-Disposition'] = 'inline; filename="%s"' % multibill_invoice_name(multibilling)
    return resp
