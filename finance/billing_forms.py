"""
The forms for creating, editing and emailing bills and multi-bills.

Two styles live here. The bill and email forms came from the events app with
the bills, so they lay themselves out the way the events app's forms do: each
renders its own ``<form>`` and buttons through crispy, inside
``finance/bill_form.html``. The other forms follow :mod:`finance.forms`: their
templates write the ``<form>`` and the buttons, and the helper comes from
:func:`finance.forms.finance_form_helper`.
"""
import re

from ajax_select.fields import AutoCompleteSelectField, AutoCompleteSelectMultipleField
from crispy_forms.bootstrap import FormActions, PrependedText
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Layout, Submit
from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import prefetch_related_objects
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html

from events.models import BaseEvent, Organization
from events.states import BEFORE_REVIEW
from finance.billing import (bill_label, billable_events, bills_with_isd, client_recipients, client_tally,
                             set_entered_into_workday, too_much, worktag_prefill)
from finance.calculators import latest_bill
from finance.checks import check_form, note_override, stored_overrides, trip
from finance.forms import finance_form_helper
from finance.models import (ISD_NUMBER_FORMAT, ZERO, Billing, BillingEmail, MultiBilling, MultiBillingCharge,
                            MultiBillingEmail, NoBillNeeded, default_rental_fee_percent, dollars, money,
                            normalize_isd_number, workday_fund_choices)
from helpers.util import row_id, row_ids


class TickedRowsField(forms.ModelMultipleChoiceField):
    """ Rows ticked by id. A number longer than any id is no row's, and is told so as a word is: SQLite raises on one. """

    def clean(self, value):
        for pk in value if isinstance(value, (list, tuple)) else ():
            if row_id(str(pk)) is None:
                raise ValidationError(self.error_messages['invalid_pk_value'], code='invalid_pk_value',
                                      params={'pk': pk})
        return super().clean(value)


class CustomOrganizationEmailModelMultipleChoiceField(TickedRowsField):
    """ Each client labeled with the address its copy of the bill goes to. """

    def label_from_instance(self, org):
        return '%s (%s)' % (org.name, org.exec_email)


class SecondarySubmit(Submit):
    """A second way to save, drawn as the site's gray button: a group of buttons has one blue one."""
    field_classes = 'btn btn-outline-secondary'


#: Finance's *Save anyway* box, inside a form crispy writes the ``<form>`` of.
#: Before the save button, at the right, as on every other finance form.
CANCEL = HTML('{% if cancel_url %}<a class="btn btn-outline-secondary me-1" href="{{ cancel_url }}">Cancel</a>{% endif %}')
OVERRIDE_BOX = HTML("{% include 'finance/partials/_override_box.html' %}")


def check_amount(form, amount, bill=None):
    """ A bill below zero is a check: LNL would owe the client. ``bill`` is the form's own record unless it is given. """
    if amount is not None and amount < 0:
        check_form(form, None, 'bill-below-zero', "The bill is below zero: LNL would owe the client %s."
                   % dollars(-amount), money(amount), record=bill)


class BillingForm(forms.ModelForm):
    """
    A new bill for one event, filled in with its price as it is now. Billing
    an event that isn't reviewed, or one that has a bill already, is a check.
    """
    RULES = ('bill-below-zero', 'bill-not-reviewed', 'second-bill')

    def __init__(self, event, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.event = event
        self.helper.layout = Layout(
            'date_billed',
            PrependedText('amount', '$'),
            OVERRIDE_BOX,
            FormActions(
                CANCEL,
                Submit('save-and-return', 'Save and return'),
                SecondarySubmit('save-and-make-email', 'Save and make email'),
                css_class='text-end',
            )
        )
        super().__init__(*args, **kwargs)

        self.fields['amount'].initial = "%.2f" % event.cost_total
        self.fields['amount'].help_text = "Filled in: what the event comes to now."
        self.fields['date_billed'].initial = timezone.localdate()

    def clean(self):
        cleaned = super().clean()
        check_amount(self, cleaned.get('amount'))
        event = self.event
        if event.cancelled and not event.costs_billed:
            check_form(self, None, 'bill-not-reviewed', "%s was canceled." % event.event_name, event.state)
        elif event.state in BEFORE_REVIEW:
            check_form(self, None, 'bill-not-reviewed',
                       "%s isn't reviewed for billing yet, so its price may still change." % event.event_name,
                       event.state)
        # The bill that stands for the event is its latest by date (calculators.latest_bill).
        last, day = latest_bill(event), cleaned.get('date_billed')
        if last is not None and day:
            check_form(self, None, 'second-bill', "%s already has a bill: %s, %s. %s" % (
                event.event_name, dollars(last.amount), date_format(last.date_billed, 'M j, Y'),
                "This one replaces it." if day >= last.date_billed else
                "That one still counts, since this one is dated earlier."), last.pk)
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.event = self.event
        if commit:
            obj.save()
        return obj

    class Meta:
        model = Billing
        fields = ('date_billed', 'amount')


class BillingUpdateForm(forms.ModelForm):
    """
    The bill's amount. Whether it is paid is not here: marking a bill paid,
    and saying how when no payment from Workday covers it, is the *Mark paid*
    form's (:class:`BillPaidForm`).
    """
    RULES = ('bill-below-zero',)

    def __init__(self, event, *args, **kwargs):
        self.event = event
        self.helper = FormHelper()
        self.helper.form_method = "post"
        self.helper.form_action = ""

        self.helper.layout = Layout(
            PrependedText('amount', '$'),
            OVERRIDE_BOX,
            FormActions(
                CANCEL,
                Submit('save', 'Save changes'),
                css_class='text-end',
            )
        )
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        check_amount(self, cleaned.get('amount'))
        return cleaned

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.event = self.event
        if commit:
            obj.save()
        return obj

    class Meta:
        model = Billing
        fields = ('amount',)


class BillableEventField(TickedRowsField):
    """ Each event labeled with who it would be billed to and when it ran. """

    def label_from_instance(self, event):
        client = event.org_to_be_billed
        when = date_format(timezone.localtime(event.datetime_start), 'M j, Y')
        return '%s — %s (%s)' % (event.event_name, client.retname if client else 'no client on file', when)


class MultiBillForm(forms.ModelForm):
    """
    Creating a multi-bill, or changing one that is not paid yet: the events it
    covers, who it is billed to, what it is called, and whether its invoice
    carries each event's own.

    There is no total to type. The bill comes to its events' prices plus its
    own charges, worked out by :meth:`MultiBilling.breakdown` and saved when
    the form is.

    Events with different clients may share a bill (a run of films booked
    partly under "LNL" and partly under "LNL + Film Society" is one bill)
    but only once the Treasurer has seen the clients listed and ticked the
    box. The box appears only when the chosen events disagree.
    """
    RULES = ('mixed-clients', 'bill-below-zero')

    events = BillableEventField(queryset=BaseEvent.objects.none(), widget=forms.CheckboxSelectMultiple)
    org = AutoCompleteSelectField('Orgs', required=False, label="Bill to", show_help_text=False,
                                  help_text="Leave blank to bill the client most of these events are for.")
    confirm_mixed_clients = forms.BooleanField(required=False)

    class Meta:
        model = MultiBilling
        fields = ('events', 'org', 'name', 'description', 'date_billed', 'attach_event_invoices')
        widgets = {'date_billed': forms.DateInput(attrs={'type': 'date'}),
                   'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, include_unmarked=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['events'].queryset = billable_events(self.instance, include_unmarked)
        self.fields['events'].help_text = (
            "Reviewed events with no bill yet. Events already on another multi-bill are not listed."
            if include_unmarked else
            "Reviewed events marked to be billed in bulk, with no bill yet. Events already on another "
            "multi-bill are not listed.")
        if not self.fields['events'].queryset.exists():
            # No boxes are drawn, so the label would stand over nothing.
            self.fields['events'].help_text = "None waiting. " + self.fields['events'].help_text
        if not self.instance.pk:
            self.fields['date_billed'].initial = timezone.localdate()

        # The box is offered only when the events disagree about their client:
        # the ones submitted, or, before anything is, the ones already on the
        # bill (which were confirmed when it was made, so the box starts
        # ticked) or the ones ticked on the Billing page, which were not.
        self.clients = self._submitted_clients()
        fields = ['events', 'org']
        if len(self.clients) > 1:
            self.fields['confirm_mixed_clients'].label = "Bill these together: they are for %s" % ', '.join(
                '%s (%s event%s)' % (org.retname, count, '' if count == 1 else 's') for org, count in self.clients)
            self.fields['confirm_mixed_clients'].initial = not self.is_bound and bool(self.instance.pk)
            fields.append('confirm_mixed_clients')
        self.helper = finance_form_helper()
        self.helper.layout = Layout(*(fields + ['name', 'description', 'date_billed', 'attach_event_invoices']))

    def _submitted_clients(self):
        """
        The client tally of the events in the submitted data, before it is
        validated, or, on a form not yet submitted, of the bill's own events,
        or of the events it starts with ticked.
        """
        if not self.is_bound:
            if self.instance.pk:
                return client_tally(self.instance.events.all())
            chosen = self.initial.get('events') or []
            return client_tally(self.fields['events'].queryset.filter(pk__in=chosen)) if chosen else []
        submitted = self.fields['events'].widget.value_from_datadict(self.data, self.files, self.add_prefix('events'))
        pks = row_ids(map(str, submitted or []))
        return client_tally(self.fields['events'].queryset.filter(pk__in=pks)) if pks else []

    def clean(self):
        cleaned = super().clean()
        events = cleaned.get('events')
        if not events:
            if not self.fields['events'].queryset:  # a box's error is drawn beside the last one, and there are none
                self.add_error(None, "There are no events to put on this bill.")
            return cleaned
        tally = client_tally(events)
        if cleaned.get('org') is None:
            if not tally:
                self.add_error('org', "None of these events has a client on file, so choose who to bill.")
            else:
                cleaned['org'] = tally[0][0]
        if len(tally) > 1:
            if not cleaned.get('confirm_mixed_clients'):
                self.add_error('confirm_mixed_clients',
                               "These events are for different clients. Tick the box to bill them together.")
            else:
                note_override(self.instance, 'mixed-clients',
                              "These events are for different clients: %s."
                              % ', '.join(org.retname for org, _ in tally),
                              fingerprint=','.join(str(pk) for pk in sorted(org.pk for org, _ in tally)),
                              reason="Ticked “Bill these together”")
        events_total = sum((money(event.cost_total) for event in events), ZERO)
        charges = self.instance.charges.all() if self.instance.pk else ()
        total = events_total + sum(sum(charge.amounts(events_total)) for charge in charges)
        over = too_much(total)
        if over:
            self.add_error(None, over)
        check_amount(self, total)
        return cleaned

    def save(self, commit=True):
        bill = super().save(commit=False)
        if bill.amount is None:
            bill.amount = ZERO
        if commit:
            bill.save()
            self.save_m2m()
            bill.recalculate()
        return bill


class MultiBillChargeForm(forms.ModelForm):
    """
    One of a multi-bill's own charges. Which boxes matter depends on the kind:
    quantity and price for a one-off or a rental, a percentage for a fee or
    discount. The ones that do not apply are cleared rather than kept, because
    the database refuses a charge priced both ways.
    """
    add_rental_fee = forms.BooleanField(required=False, initial=True)

    class Meta:
        model = MultiBillingCharge
        fields = ('kind', 'description', 'quantity', 'unit_price', 'percent')
        labels = {'unit_price': "Price each", 'percent': "Percent"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        rate = self.instance.rental_fee_percent
        if rate is None:
            rate = default_rental_fee_percent()
        # Fixed-point: normalize() alone writes 20 as 2E+1.
        self.fields['add_rental_fee'].label = "Add the %s%% sub-rental fee" % format(rate.normalize(), 'f')
        self.fields['add_rental_fee'].help_text = "Sub-rentals only, as on an event."
        if self.instance.pk:
            self.fields['add_rental_fee'].initial = self.instance.rental_fee_percent is not None
        self.fields['quantity'].min_value = 1
        # Only the boxes of the kind chosen are on screen (lnl.js, data-shown-for); clean() clears the rest.
        priced = '%s,%s' % (MultiBillingCharge.ONE_OFF, MultiBillingCharge.RENTAL)
        for name, kinds in (('quantity', priced), ('unit_price', priced),
                            ('add_rental_fee', MultiBillingCharge.RENTAL), ('percent', MultiBillingCharge.PERCENT)):
            self.fields[name].widget.attrs['data-shown-for'] = 'kind:%s' % kinds
        self.helper = finance_form_helper()
        self.helper.layout = Layout('kind', 'description', 'quantity', 'unit_price', 'add_rental_fee', 'percent')

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get('kind')
        if kind == MultiBillingCharge.PERCENT:
            percent = cleaned.get('percent')
            if percent is None:
                self.add_error('percent', "Enter the percentage: 10 for a fee, -10 for a discount.")
            elif percent == 0:
                self.add_error('percent', "A 0% charge changes nothing. Enter the percentage, or delete "
                                          "the charge.")
            elif not -100 <= percent <= 100:
                kind_word = 'discount' if percent < 0 else 'fee'
                size = format(abs(percent).normalize(), 'f')
                check_form(self, 'percent', 'percent-range',
                           "A %s of %s%% is more than the events cost. Fees and discounts are normally "
                           "between -100%% and 100%%." % (kind_word, size),
                           fingerprint=format(percent.normalize(), 'f'))
            cleaned['unit_price'] = None
            cleaned['quantity'] = 1
            cleaned['add_rental_fee'] = False
            unused = ('unit_price', 'quantity')
        elif kind:
            if cleaned.get('unit_price') is None:
                if 'unit_price' not in self.errors:
                    self.add_error('unit_price', "Enter the price of one.")
            elif kind == MultiBillingCharge.RENTAL and cleaned['unit_price'] < 0:
                check_form(self, 'unit_price', 'rental-credit',
                           "A sub-rental is normally a charge, not a credit. A credit is normally a one-off "
                           "charge below zero.", fingerprint=money(cleaned['unit_price']))
            if not cleaned.get('quantity') and 'quantity' not in self.errors:
                self.add_error('quantity', "Enter how many.")
            cleaned['percent'] = None
            if kind != MultiBillingCharge.RENTAL:
                cleaned['add_rental_fee'] = False
            unused = ('percent',)
        else:
            unused = ()
        # A box this kind doesn't use is off the screen and cleared above, so what it held can't stop the save.
        for name in unused:
            self.errors.pop(name, None)
        return cleaned

    def save(self, commit=True):
        charge = super().save(commit=False)
        if not self.cleaned_data.get('add_rental_fee'):
            charge.rental_fee_percent = None
        elif charge.rental_fee_percent is None:
            # Fixed when the fee is first added, so a later change to the
            # default pricelist does not reprice a bill already sent.
            charge.rental_fee_percent = default_rental_fee_percent()
        if commit:
            charge.save()
        return charge


class BillSentForm(forms.Form):
    """
    When a bill (or a multi-bill) reached its client some other way than its
    email from lnldb, and how: handed over at a meeting, or sent from the
    Treasurer's own inbox. It moves the bill on to *Waiting on client*, as the
    email would.
    """
    sent_on = forms.DateField(label="Sent on", widget=forms.DateInput(attrs={'type': 'date'}))
    sent_note = forms.CharField(required=False, max_length=200, label="How it was sent",
                                help_text="Such as handed over at a meeting, or emailed from your own inbox.")

    def __init__(self, *args, **kwargs):
        self.bill = kwargs.pop('bill')
        super().__init__(*args, **kwargs)
        self.helper = finance_form_helper()

    #: The checks this form asks, for clearing ones it no longer trips.
    RULES = ('sent-after-today', 'sent-before-billed')

    def clean_sent_on(self):
        day = self.cleaned_data['sent_on']
        if day > timezone.localdate():
            _raise_check('sent-after-today', "%s is after today. A bill is normally marked sent once it "
                                             "has gone." % date_format(day, 'M j, Y'), self.bill, day)
        if day < self.bill.date_billed:
            _raise_check('sent-before-billed', "The bill was made on %s, and normally isn't sent before "
                                               "then." % date_format(self.bill.date_billed, 'M j, Y'),
                         self.bill, day)
        return day


def _raise_check(rule, message, record, fingerprint):
    """ In a form's ``clean_<field>()``: raise the check, unless it is overridden. """
    tripped = trip(rule, message, record, fingerprint)
    if tripped is not None:
        raise tripped


class BillPaidForm(forms.Form):
    """
    When a bill (or a multi-bill) was paid, and how, when it was not through
    Workday.

    ``covered`` says whether the payments received against the bill add up to
    it. When they do, how it was paid may be left blank. When they do not
    (cash, a check, a bill from before the books start) it must be said, so
    that a bill marked paid with no payment behind it always says why.
    """
    date_paid = forms.DateField(label="Paid on", widget=forms.DateInput(attrs={'type': 'date'}))
    paid_note = forms.CharField(required=False, max_length=200, label="How it was paid")

    RULES = ('paid-after-today',)

    def __init__(self, *args, **kwargs):
        covered = kwargs.pop('covered', False)
        self.bill = kwargs.pop('bill')
        super().__init__(*args, **kwargs)
        self.helper = finance_form_helper()
        note = self.fields['paid_note']
        if covered:
            note.help_text = "Only if it was not paid through Workday."
        else:
            note.required = True
            note.help_text = ("No payment received in Workday covers this bill, so say how it was paid: cash, a "
                              "check, or a bill from before the books start.")
            note.error_messages['required'] = "Say how it was paid. No payment received in Workday covers it."

    def clean_date_paid(self):
        day = self.cleaned_data['date_paid']
        if day > timezone.localdate():
            _raise_check('paid-after-today', "%s is after today. A bill is normally marked paid once the "
                                             "money is in." % date_format(day, 'M j, Y'), self.bill, day)
        return day


# ---------------------------------------------------------------------------
# What a bill is charged to in Workday
#
# The worktag usually comes back through the bill's own form, on the event. A
# client who replies by email instead (and every multi-bill's client, since
# a multi-bill has no form) has it recorded by the Treasurer. Recording the
# ISD then takes the worktag, the fund and the amount it charged, and the
# number Workday gave it.
# ---------------------------------------------------------------------------

#: A worktag as the client's own form accepts it: "1234-CC", "123-AG".
WORKTAG_FORMAT = re.compile(r'[0-9]+-[A-Z][A-Z]')


def _fund_choices(*kept):
    """ The funds the client's own worktag form offers, after a blank, and those already on the bill or its event. """
    return [('', '---------'), *workday_fund_choices(*kept)]


class BillWorktagForm(forms.Form):
    """
    The worktag and fund to charge, for a client who replied to the bill by
    email. Saving it moves the bill to *Create ISD*.

    The worktag is confirmed with the client for every event, so one that came
    neither through the client's form nor with *The client confirmed this
    worktag* ticked is a check: the Treasurer can go ahead by saying why.
    """
    #: Before the worktag, whose check reads it.
    confirmed = forms.BooleanField(required=False, label="The client confirmed this worktag")
    worktag = forms.CharField(max_length=20, help_text="Such as 1234-CC.")
    fund = forms.TypedChoiceField(coerce=int, choices=(), label="Funding source")

    RULES = ('worktag-format', 'worktag-unconfirmed')

    def __init__(self, *args, bill=None, events=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.bill = bill
        self.events = list(events)
        self.fields['fund'].choices = _fund_choices(
            bill.fund_charged, *(getattr(event, 'workday_fund', None) for event in self.events))
        worktag, fund, source = worktag_prefill(bill, self.events)
        if not self.is_bound:
            self.initial.setdefault('worktag', worktag)
            self.initial.setdefault('fund', fund)
        if source:
            # A help text is HTML, so a name goes into one with format_html.
            self.fields['worktag'].help_text = format_html("Filled in: {}", source)
        self.helper = finance_form_helper()
        self.helper.layout = Layout(*self.layout_fields())

    def layout_fields(self):
        return ['worktag', 'fund', 'confirmed']

    def clean_worktag(self):
        worktag = re.sub(r'\s+', '', self.cleaned_data['worktag']).upper()
        # Both added rather than raised, so one page shows them together.
        if not WORKTAG_FORMAT.fullmatch(worktag):
            check_form(self, 'worktag', 'worktag-format',
                       "%s doesn't look like a worktag. Worktags normally look like 1234-CC or 123-AG." % worktag,
                       worktag, record=self.bill)
        if not self._client_confirmed(worktag):
            check_form(self, 'worktag', 'worktag-unconfirmed',
                       "The client hasn't confirmed %s. A worktag is normally confirmed for every event, even one "
                       "already on file." % worktag, worktag, record=self.bill)
        return worktag

    def _client_confirmed(self, worktag):
        """
        Whether the client gave ``worktag``: ticked here, sent through the
        bill's form, or recorded on the bill before and not as unconfirmed.
        """
        if self.cleaned_data.get('confirmed'):
            return True
        if not isinstance(self.bill, MultiBilling) and self.events:
            if (getattr(self.events[0], 'worktag', None) or '').upper() == worktag:
                return True
        return (self.bill.worktag_charged == worktag
                and not stored_overrides(self.bill).filter(rule='worktag-unconfirmed').exists())

    def save(self, user=None):
        bill = self.bill
        worktag, fund = self.cleaned_data['worktag'], self.cleaned_data['fund']
        if (bill.worktag_charged, bill.fund_charged) != (worktag, fund) or not bill.worktag_entered_on:
            bill.worktag_entered_on = timezone.localdate()
        bill.worktag_charged, bill.fund_charged = worktag, fund
        bill.save(update_fields=['worktag_charged', 'fund_charged', 'worktag_entered_on'])
        return bill


class BillISDForm(BillWorktagForm):
    """
    The Internal Service Delivery created in Workday for a bill: the number
    Workday gave it, the worktag, fund and amount it charges, and the day.

    Saving it moves the bill to *Waiting on approval*, and marks each of its
    events entered into Workday, which locks the client's worktag form as it
    always has once the ISD exists.
    """
    amount = forms.DecimalField(max_digits=8, decimal_places=2, label="Amount charged")
    isd_number = forms.CharField(max_length=20, label="ISD number", help_text="Such as 25000001-ISD.")
    entered_on = forms.DateField(label="Created in Workday on", widget=forms.DateInput(attrs={'type': 'date'}))

    RULES = BillWorktagForm.RULES + ('isd-format', 'isd-twice', 'isd-after-today')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        bill = self.bill
        if not self.is_bound:
            self.initial.setdefault('amount', money(bill.isd_amount if bill.isd_amount is not None else bill.amount))
            self.initial.setdefault('isd_number', bill.isd_number or '')
            self.initial.setdefault('entered_on', bill.isd_entered_on or timezone.localdate())
        if bill.isd_amount is None:
            self.fields['amount'].help_text = "Filled in: what the client was billed."
        self.fields['confirmed'].help_text = "Only for a worktag that isn't already on the bill or in the client's form."

    def layout_fields(self):
        return ['isd_number', 'worktag', 'fund', 'confirmed', 'amount', 'entered_on']

    def clean_entered_on(self):
        entered_on = self.cleaned_data['entered_on']
        if entered_on > timezone.localdate():
            _raise_check('isd-after-today', "%s is after today. An ISD is normally recorded once Workday "
                                            "has created it." % date_format(entered_on, 'M j, Y'),
                         self.bill, entered_on)
        return entered_on

    def clean_isd_number(self):
        number = normalize_isd_number(self.cleaned_data['isd_number'])
        if not ISD_NUMBER_FORMAT.match(number):
            _raise_check('isd-format', "%s doesn't look like an ISD number. Workday's are normally digits, "
                                       "then -ISD, such as 25000001-ISD." % number, self.bill, number)
        others = bills_with_isd(number, besides=self.bill)
        if others:
            _raise_check('isd-twice', "%s is already recorded on %s. One ISD normally pays one bill. If it "
                                      "pays both, the queue won't match its payment to either: you split "
                                      "it between them."
                         % (number, ' and '.join(bill_label(other) for other in others)),
                         self.bill, number)
        return number

    def save(self, user=None):
        bill = self.bill
        bill.worktag_charged, bill.fund_charged = self.cleaned_data['worktag'], self.cleaned_data['fund']
        bill.isd_number = self.cleaned_data['isd_number']
        bill.isd_amount = self.cleaned_data['amount']
        bill.isd_entered_on = self.cleaned_data['entered_on']
        bill.isd_entered_by = user
        bill.save(update_fields=['worktag_charged', 'fund_charged', 'isd_number', 'isd_amount', 'isd_entered_on',
                                 'isd_entered_by'])
        set_entered_into_workday(self.events, True)
        return bill


class NoBillNeededForm(forms.ModelForm):
    """
    Why an event reviewed for billing is not being billed. Offered with
    SGA-funded already chosen when the event is marked SGA-funded and comes to
    $0, and saying so; never saved without the Treasurer.
    """

    class Meta:
        model = NoBillNeeded
        fields = ('reason', 'note')
        widgets = {'note': forms.Textarea(attrs={'rows': 3}), 'reason': forms.RadioSelect}

    def __init__(self, *args, suggested=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['reason'].choices = NoBillNeeded.REASONS  # no "---------" among the radio buttons
        if suggested and not self.is_bound and not self.instance.pk:
            self.initial['reason'] = NoBillNeeded.SGA_FUNDED
            self.fields['reason'].help_text = ("Filled in: the event is marked SGA-funded and has no sub-rentals or "
                                               "one-off charges, so it comes to $0.")
        self.helper = finance_form_helper()
        self.helper.layout = Layout('reason', 'note')

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('reason') == NoBillNeeded.OTHER and not (cleaned.get('note') or '').strip():
            self.add_error('note', "Say why, when the reason is Other.")
        return cleaned


class BillEmailRecipientsForm(forms.ModelForm):
    """ Who an emailed bill goes to, people and clients: at least one, and each with an address to send to. """
    email_to_users = AutoCompleteSelectMultipleField('Users', required=False, label="User recipients")
    email_to_orgs = CustomOrganizationEmailModelMultipleChoiceField(
        queryset=Organization.objects.all(),
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'checkbox'}),
        required=False, label="Client recipients",
        help_text="The client's exec email alias on file."
    )

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get('email_to_users', None) and not cleaned_data.get('email_to_orgs', None):
            raise ValidationError('No recipients')
        for user_id in cleaned_data.get('email_to_users', []):
            user = get_user_model().objects.get(id=user_id)
            if not user.email:
                raise ValidationError('User %s has no email address on file' % user.get_full_name())
        for org in cleaned_data.get('email_to_orgs', []):
            if not org.exec_email:
                raise ValidationError('Organization %s has no email address on file' % org.name)
        return cleaned_data


class BillingEmailForm(BillEmailRecipientsForm):
    """ The email an event's bill goes out in. """
    def __init__(self, billing, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.billing = billing
        orgs = client_recipients([billing.event])
        self.fields["email_to_orgs"].queryset = orgs
        self.fields["email_to_orgs"].initial = orgs
        if billing.event.contact:
            self.fields["email_to_users"].initial = [billing.event.contact.pk]
        self.helper = FormHelper()
        self.helper.layout = Layout(
            HTML('<p class="text-body-secondary">The bill PDF is attached. A <em>Pay with Workday</em> button and the '
                 'event\'s details follow your message.</p>'),
            'subject',
            'message',
            'email_to_users',
            'email_to_orgs',
            FormActions(
                CANCEL,
                Submit('save', 'Send email'),
                css_class='text-end',
            )
        )

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.billing = self.billing
        if commit:
            instance.save()
            self.save_m2m()
        return instance

    class Meta:
        model = BillingEmail
        fields = ('subject', 'message', 'email_to_users', 'email_to_orgs')


class MultiBillingEmailForm(BillEmailRecipientsForm):
    """ The email a multi-bill goes out in. """
    def __init__(self, multibilling, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.multibilling = multibilling
        events = multibilling.events.all()
        prefetch_related_objects(events, 'org')
        orgs = client_recipients(events, payer=multibilling.org)
        # One person can be the contact for several of the events; they get the email once.
        contacts = list(dict.fromkeys(event.contact_id for event in events if event.contact_id))
        self.fields["email_to_orgs"].queryset = orgs
        self.fields["email_to_orgs"].initial = multibilling.org
        self.fields["email_to_users"].initial = contacts
        self.helper = FormHelper()
        self.helper.layout = Layout(
            HTML('<p class="text-body-secondary">The bill PDF is attached.</p>'),
            'subject',
            'message',
            'email_to_users',
            'email_to_orgs',
            FormActions(
                CANCEL,
                Submit('save', 'Send email'),
                css_class='text-end',
            )
        )

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.multibilling = self.multibilling
        if commit:
            instance.save()
            self.save_m2m()
        return instance

    class Meta:
        model = MultiBillingEmail
        fields = ('subject', 'message', 'email_to_users', 'email_to_orgs')
