"""
What LNL asks a client to pay: bills, multi-bills and their charges, the
emails that sent them, and events marked No bill needed.
"""
import re
from decimal import ROUND_DOWN, Decimal

import reversion
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls.base import reverse
from django.utils import timezone

from data.storage import PrivateFileField, delete_files_with_rows, random_file_name
from finance.models.basics import CENTS, ZERO, money


# ---------------------------------------------------------------------------
# Bills
#
# What LNL has asked a client to pay for its work: a bill for one event, or a
# multi-bill covering several with a single figure, and the emails that sent
# them. They started out in the events app and moved here, because everything
# after an event is reviewed for billing (the bill, the client's worktag, the
# ISD, the payment) is the Treasurer's. The event keeps its price and its
# review; finance keeps the bill.
#
# The tables kept their events_* names when the models moved (migration
# 0003_bills_from_events), so no row was copied, and the names the events app
# reaches them by (event.billings, event.multibillings) did not change.
#
# Bills, multi-bills and their charges are tracked by django-reversion, like
# the ledger, so every change to one (marked paid or unpaid, sent, its ISD
# recorded or removed, its total recalculated) is in its history, with who
# made it. A deleted bill keeps the history it had, and the admin can recover it.
# ---------------------------------------------------------------------------

#: Why a bill was marked paid without a payment from Workday that covers it.
#: Both kinds of bill carry it, and the *Mark paid* form asks for it then.
PAID_NOTE_HELP = ("How it was paid, when no payment received in Workday covers it: cash, a check, or a bill "
                  "from before the books start.")

#: What a bill's *sent_on* means. A bill is usually sent by its email from
#: lnldb, which records itself; this is for one that reached the client some
#: other way.
SENT_ON_HELP = "When the bill reached the client some other way than its email from lnldb."
SENT_NOTE_HELP = "How the bill reached the client, such as handed over at a meeting."

#: Workday's number for an Internal Service Delivery: digits, then "-ISD", as
#: it appears when the ISD is created and again in the export's Operational
#: Transaction column ("Internal Service Delivery: 25000001-ISD").
ISD_NUMBER_FORMAT = re.compile(r'^\d+-ISD$')


def normalize_isd_number(value):
    """
    An ISD number as Workday writes it: "25000001-isd" and "25000001" both
    become "25000001-ISD". Spaces are dropped. Empty for nothing.
    """
    text = re.sub(r'\s+', '', value or '').upper()
    if text.isdigit():
        text += '-ISD'
    return text


class ISDRecord(models.Model):
    """
    What a bill was charged to in Workday: the worktag and fund, the amount,
    and the number Workday gave the Internal Service Delivery (ISD), and when
    it was created. Both kinds of bill carry it, and each also records who
    recorded the ISD (``isd_entered_by``, declared on each model: the docs
    build cannot describe a relation on an abstract model, which Django never
    resolves).

    The worktag can come before the ISD. When a client replies to the bill by
    email instead of through its form, the Treasurer records the worktag here,
    and the bill is ready for its ISD. One ISD normally pays one bill, because
    the payment that arrives later names it and is matched by it; but that
    and the number's format are checks on the ISD form (finance.checks), not
    rules here, so an ISD Workday made some other way can still be recorded.
    The queue matches a payment to no bill when its ISD is on two.
    """
    worktag_charged = models.CharField(
        max_length=20, blank=True, verbose_name="Worktag",
        help_text="The worktag the ISD charges, such as 1234-CC.")
    fund_charged = models.PositiveIntegerField(null=True, blank=True, verbose_name="Fund",
                                               help_text="The Workday fund the ISD charges, such as 110.")
    worktag_entered_on = models.DateField(
        null=True, blank=True, help_text="When the Treasurer recorded the worktag, for a client who sent it "
                                         "by email rather than through the bill's form.")
    isd_number = models.CharField(
        max_length=20, null=True, blank=True, db_index=True, verbose_name="ISD number",
        help_text="The number Workday gave the Internal Service Delivery, such as 25000001-ISD.")
    isd_amount = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                     verbose_name="ISD amount", help_text="What the ISD charges.")
    isd_entered_on = models.DateField(null=True, blank=True, verbose_name="ISD entered on")

    class Meta:
        abstract = True

    @property
    def fund_label(self):
        """ The fund as Workday writes it ("110-FD"), or ``''``. """
        return '%s-FD' % self.fund_charged if self.fund_charged else ''

    @property
    def isd_differs(self):
        """ Whether the ISD charges something other than what the bill now comes to. """
        return (self.isd_number is not None and self.isd_amount is not None
                and money(self.isd_amount) != money(self.amount))


@reversion.register()
class Billing(ISDRecord):
    """ A bill for one event, sent to its client """
    date_billed = models.DateField()
    date_paid = models.DateField(null=True, blank=True)
    paid_note = models.CharField(max_length=200, blank=True, verbose_name="How it was paid",
                                 help_text=PAID_NOTE_HELP)
    sent_on = models.DateField(null=True, blank=True, verbose_name="Sent on", help_text=SENT_ON_HELP)
    sent_note = models.CharField(max_length=200, blank=True, verbose_name="How it was sent",
                                 help_text=SENT_NOTE_HELP)
    event = models.ForeignKey('events.BaseEvent', on_delete=models.CASCADE, related_name="billings")
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    # Who recorded the ISD. Set by the page that records it, never typed: left
    # out of forms and the admin, which would otherwise offer every user in a
    # drop-down.
    isd_entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, editable=False, related_name='+',
                                       verbose_name="ISD entered by")

    def __str__(self):
        out = "Bill for %s" % self.event.event_name
        if self.date_paid:
            out += " (PAID)"
        return out

    class Meta:
        verbose_name = 'bill'
        db_table = 'events_billing'
        ordering = ("-date_billed", "date_paid")


def default_rental_fee_percent():
    """
    The rental fee an event on the default pricelist would pay, as a percent.

    15 when no pricelist is marked default, which is the figure
    ``Event2019.rental_fee_percent`` falls back to for an event with none.
    """
    from events.models import Pricelist

    percent = (Pricelist.objects.filter(is_default_pricelist=True)
               .values_list('rental_fee_percentage', flat=True).first())
    return Decimal('15') if percent is None else Decimal(percent)


def _cents_down(value):
    """
    Rounded down to the cent, toward zero.

    The events app rounds an event's own fees, discounts and rental fee this
    way, so a fee on a multi-bill comes out the same as that fee on one event.
    """
    return Decimal(value).quantize(CENTS, rounding=ROUND_DOWN)


# Its events are left out of its history: django-reversion serializes them
# through the polymorphic event manager, which cannot read an event back with
# only its key. The page that changes them names them in the comment instead.
@reversion.register(follow=['charges'], exclude=['events'])
class MultiBilling(ISDRecord):
    """
    One bill covering several events, sent to one client.

    ``amount`` is the total, and it is worked out rather than typed: the
    events' prices plus the bill's own charges, laid out by :meth:`breakdown`.
    It is still saved, because finance matches incoming payments against it
    and splits it between the events, and that figure must not drift once the
    client has it. :meth:`recalculate` brings it up to date, and only while the
    bill is unpaid.
    """
    name = models.CharField(max_length=128, blank=True,
                            help_text="What the bill is for, such as \"Fall films\". Shown on the "
                                      "invoice and in the email's subject.")
    description = models.TextField(blank=True, help_text="Shown on the invoice under the name.")
    attach_event_invoices = models.BooleanField(
        default=False, verbose_name="Add each event's invoice",
        help_text="Follow the bill's invoice with each event's own itemized invoice. The download and "
                  "every email get the same document.")
    date_billed = models.DateField()
    date_paid = models.DateField(null=True, blank=True)
    paid_note = models.CharField(max_length=200, blank=True, verbose_name="How it was paid",
                                 help_text=PAID_NOTE_HELP)
    sent_on = models.DateField(null=True, blank=True, verbose_name="Sent on", help_text=SENT_ON_HELP)
    sent_note = models.CharField(max_length=200, blank=True, verbose_name="How it was sent",
                                 help_text=SENT_NOTE_HELP)
    org = models.ForeignKey('events.Organization', on_delete=models.PROTECT, null=True,
                            related_name='multibillings', verbose_name="Bill to")
    events = models.ManyToManyField('events.BaseEvent', related_name='multibillings',
                                    db_table='events_multibilling_events')
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    # Who recorded the ISD. Set by the page that records it, never typed: left
    # out of forms and the admin, which would otherwise offer every user in a
    # drop-down.
    isd_entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, editable=False, related_name='+',
                                       verbose_name="ISD entered by")

    def __str__(self):
        out = 'MultiBill: %s' % self.display_name
        if self.date_paid:
            out += ' (PAID)'
        return out

    class Meta:
        db_table = 'events_multibilling'
        verbose_name = 'multi-bill'
        ordering = ('-date_billed', 'date_paid')

    @property
    def display_name(self):
        """ Its name, or what it covers when it has none: "3 events for Film Society". """
        if self.name:
            return self.name
        count = len(self.events.all())
        return '%s event%s for %s' % (count, '' if count == 1 else 's',
                                      self.org.retname if self.org_id else 'no client')

    @property
    def group(self):
        """ The group of events it bills, when every event on it is in the same one, else ``None``. """
        groups = {event.group for event in self.events.select_related('group')}
        return groups.pop() if len(groups) == 1 else None

    def breakdown(self):
        """
        What the bill comes to, line by line, as a dict.

        ``events`` is each event with its price (``cost_total``, what it would
        be billed on its own), earliest first, and ``events_total`` their sum.
        ``charges`` is each of the bill's own charges with its ``subtotal``,
        its rental ``fee`` and its ``total``; a percentage is of the events'
        total. ``rentals_total`` is the part of the charges that is hired-in
        gear, fee included. ``total`` is what the bill comes to now, which is
        what :meth:`recalculate` saves.
        """
        events = sorted(self.events.all(), key=lambda e: (e.datetime_start, e.pk))
        rows = [{'event': event, 'client': event.org_to_be_billed, 'price': money(event.cost_total)}
                for event in events]
        events_total = sum((row['price'] for row in rows), ZERO)
        charges, charges_total, rentals_total = [], ZERO, ZERO
        for charge in self.charges.all():
            subtotal, fee = charge.amounts(events_total)
            charges.append({'charge': charge, 'subtotal': subtotal, 'fee': fee, 'total': subtotal + fee})
            charges_total += subtotal + fee
            if charge.kind == MultiBillingCharge.RENTAL:
                rentals_total += subtotal + fee
        return {'events': rows, 'events_total': events_total, 'charges': charges,
                'charges_total': charges_total, 'rentals_total': rentals_total,
                'total': events_total + charges_total}

    def rental_charges_total(self):
        """ The bill's own rentals, fees included, without pricing its events. """
        return sum((sum(c.amounts(ZERO), ZERO) for c in self.charges.all()
                    if c.kind == MultiBillingCharge.RENTAL), ZERO)

    def recalculate(self):
        """
        Save the total the events and charges come to now. Returns whether it
        changed.

        Nothing happens once the bill is paid: the client paid the figure they
        were sent, and a later change to an event's price must not rewrite it.
        """
        if self.date_paid is not None:
            return False
        total = self.breakdown()['total']
        if self.amount is not None and money(self.amount) == total:
            return False
        self.amount = total
        self.save(update_fields=['amount'])
        return True


@reversion.register()
class MultiBillingCharge(models.Model):
    """
    A line on a multi-bill that is not one of its events.

    A one-off charge or credit, gear hired in for the whole run, or a fee or
    discount as a percentage of the events' total. Each is priced the way the
    same charge on one event would be (see :func:`_cents_down`).
    """
    ONE_OFF, RENTAL, PERCENT = 'oneoff', 'rental', 'percent'
    KIND_CHOICES = (
        (ONE_OFF, "One-off charge or credit"),
        (RENTAL, "Sub-rental"),
        (PERCENT, "Percentage fee or discount"),
    )

    multibilling = models.ForeignKey(MultiBilling, on_delete=models.CASCADE, related_name='charges')
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default=ONE_OFF)
    description = models.CharField(max_length=128)
    quantity = models.PositiveSmallIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                     help_text="Negative for a credit.")
    rental_fee_percent = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True,
        help_text="The sub-rental fee added to a sub-rental, fixed when the fee was added so a later "
                  "change to the default pricelist does not reprice the bill.")
    percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
                                  help_text="Of the events' total. Negative for a discount.")

    class Meta:
        ordering = ('pk',)
        verbose_name = "multi-bill charge"
        constraints = (
            models.CheckConstraint(
                condition=(Q(kind='percent', percent__isnull=False, unit_price__isnull=True)
                           | (~Q(kind='percent') & Q(unit_price__isnull=False, percent__isnull=True))),
                name='finance_multibill_charge_priced_by_kind'),
            models.CheckConstraint(
                condition=Q(kind='rental') | Q(rental_fee_percent__isnull=True),
                name='finance_multibill_charge_fee_on_rentals_only'),
        )

    def __str__(self):
        return self.description

    def amounts(self, events_total):
        """ ``(subtotal, fee)`` this line adds to a bill whose events come to ``events_total``. """
        if self.kind == self.PERCENT:
            return _cents_down(events_total * self.percent / 100), ZERO
        subtotal = money(self.unit_price * self.quantity)
        fee = ZERO
        if self.kind == self.RENTAL and self.rental_fee_percent:
            fee = _cents_down(subtotal * self.rental_fee_percent / 100)
        return subtotal, fee


class BillingEmail(models.Model):
    """ An email that sent a bill to its client """
    billing = models.ForeignKey(Billing, on_delete=models.CASCADE)
    subject = models.CharField(max_length=128)
    message = models.TextField()
    email_to_users = models.ManyToManyField(settings.AUTH_USER_MODEL,
                                            db_table='events_billingemail_email_to_users')
    email_to_orgs = models.ManyToManyField('events.Organization',
                                           db_table='events_billingemail_email_to_orgs')
    sent_at = models.DateTimeField(null=True)

    def __str__(self):
        return 'Billing email sent %s for %s' % (self.sent_at if self.sent_at is not None else 'never',
                                                 self.billing.event.event_name)

    class Meta:
        db_table = 'events_billingemail'


def sent_invoice_name(instance, filename):
    """ Where an emailed invoice is kept: a name nobody can guess. """
    return 'finance/invoices/' + random_file_name(filename)


class MultiBillingEmail(models.Model):
    """
    An email that sent a multi-bill to its client, with the invoice exactly as
    it went out. The bill's own PDF is drawn again each time it is opened, so
    this is the only copy of what the client was told. Emails from before
    invoices were kept have none.
    """
    multibilling = models.ForeignKey(MultiBilling, on_delete=models.CASCADE)
    subject = models.CharField(max_length=128)
    message = models.TextField()
    email_to_users = models.ManyToManyField(settings.AUTH_USER_MODEL,
                                            db_table='events_multibillingemail_email_to_users')
    email_to_orgs = models.ManyToManyField('events.Organization',
                                           db_table='events_multibillingemail_email_to_orgs')
    sent_at = models.DateTimeField(null=True)
    invoice = PrivateFileField(upload_to=sent_invoice_name, blank=True, editable=False)

    def private_file_url(self):
        return reverse('finance:multibill-sent-pdf', args=[self.pk])

    def __str__(self):
        return 'MultiBilling email sent %s for %s' % (
            self.sent_at if self.sent_at is not None else 'never',
            ', '.join(map(lambda event: event.event_name, self.multibilling.events.all())))

    class Meta:
        db_table = 'events_multibillingemail'
        verbose_name = 'multi-bill email'


delete_files_with_rows(MultiBillingEmail, 'invoice')


@reversion.register()
class NoBillNeeded(models.Model):
    """
    The decision that an event reviewed for billing will not be billed, and
    why.

    The Treasurer makes it on the Billing page. An event that comes to $0 when
    it is reviewed gets it without being asked (:func:`finance.billing.record_free_event`),
    because the review is the check and the Treasurer doesn't want a second
    look at each, and one ticked as LNL's own event gets it with the tick
    (:func:`finance.billing.sync_lnl_own`). Those are marked ``automatic``, and
    undoing the review, or the tick, takes them back. Undoing the decision
    deletes the record, and the event is ready to bill again.
    """
    SGA_FUNDED, NOT_APPLICABLE, LNL_EVENT, OTHER = 'sga-funded', 'not-applicable', 'lnl', 'other'
    REASONS = (
        (SGA_FUNDED, "SGA-funded"),
        (NOT_APPLICABLE, "Billing not applicable"),
        (LNL_EVENT, "LNL's own event"),
        (OTHER, "Other"),
    )

    event = models.OneToOneField('events.BaseEvent', on_delete=models.CASCADE, related_name='no_bill_needed')
    reason = models.CharField(max_length=16, choices=REASONS)
    note = models.TextField(blank=True, help_text="Why, in a sentence. Needed when the reason is Other.")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    decided_on = models.DateTimeField(default=timezone.now)
    automatic = models.BooleanField(
        default=False, editable=False,
        help_text="Recorded by the site, not chosen by the Treasurer.")

    class Meta:
        verbose_name = "no bill needed"
        verbose_name_plural = "no bill needed"
        constraints = (
            models.CheckConstraint(condition=~Q(reason='other') | ~Q(note=''),
                                   name='finance_no_bill_needed_other_has_a_note'),
        )

    def __str__(self):
        return 'No bill needed for %s: %s' % (self.event.event_name, self.get_reason_display())


def no_bill_needed_for(event):
    """ An event's *No bill needed* record, or ``None``. """
    try:
        return event.no_bill_needed
    except NoBillNeeded.DoesNotExist:
        return None
