"""
The forms that move an event along: approving, the plain step, canceling, reopening and reviewing.
"""
from ajax_select.fields import AutoCompleteSelectField, AutoCompleteSelectMultipleField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Field, Layout, Submit
from django import forms
from django.utils import timezone
from easymde.widgets import EasyMDEEditor

from data.forms import DynamicFieldContainer, Section, SplitDateTimeField
from data.since_opened import SinceOpened
from events.forms.basics import Times
from events.models import Event, StatusChange
from events.visibility import Visibility


class EventApprovalForm(SinceOpened, Times, forms.ModelForm):
    """What the VP can change while confirming: description, notes, times, clients, the LNL contact, and the payer and
    bulk billing unless the event's group decides them, plus the service levels on a 2012 event. A 2019 event's
    services are listed on the page, which links to their own."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.group_id:  # its group decides who pays, and bills them together
            del self.fields['billing_org'], self.fields['billed_in_bulk']
        tabs = (
            Section(
                "Event",
                'description',
                'internal_notes',
                'datetime_start',
                'datetime_end',
                'time_unknown',
                'datetime_setup_complete',
                'org',
                DynamicFieldContainer('billing_org'),
                'lnl_contact',
                DynamicFieldContainer('billed_in_bulk')
            ),
        )
        if isinstance(self.instance, Event):
            tabs += (
                Section(
                    "Services",
                    Field('lighting'),
                    Field('lighting_reqs', css_class="col-md-8"),
                    Field('sound'),
                    Field('sound_reqs', css_class="col-md-8"),
                    Field('projection'),
                    Field('proj_reqs', css_class="col-md-8"),
                    Field('otherservices'),
                    Field('otherservice_reqs', css_class="col-md-8")
                ),
            )
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False
        self.helper.layout = Layout(*tabs)

    class Meta:
        model = Event
        help_texts = {
            'billed_in_bulk': "Held back to go on one bill with other events, instead of a bill of its own.",
        }
        fields = ['description', 'internal_notes', 'datetime_start', 'datetime_end', 'org', 'billing_org',
                  'billed_in_bulk', 'datetime_setup_complete', 'time_unknown', 'lnl_contact', 'lighting', 'lighting_reqs',
                  'sound', 'sound_reqs', 'projection', 'proj_reqs', 'otherservices', 'otherservice_reqs']
        widgets = {
            'description': EasyMDEEditor(),
            'internal_notes': EasyMDEEditor(),
            'lighting_reqs': EasyMDEEditor(),
            'sound_reqs': EasyMDEEditor(),
            'proj_reqs': EasyMDEEditor(),
            'otherservice_reqs': EasyMDEEditor()
        }

    org = AutoCompleteSelectMultipleField('Orgs', required=False, label='Clients')
    billing_org = AutoCompleteSelectField('Orgs', required=False, label='Payer')
    datetime_start = SplitDateTimeField(initial=timezone.now, label="Starts")
    datetime_end = SplitDateTimeField(initial=timezone.now, label="Ends")
    datetime_setup_complete = SplitDateTimeField(required=False, label="Setup complete by",
                                                 help_text="Only when the client gave a real deadline.")
    lnl_contact = AutoCompleteSelectField('Members', label="LNL contact", required=False)


class StepForm(forms.Form):
    """What moving an event to another status asks for: a note for the status log, required when a warning asks for a
    reason. Confirming also offers to keep the event hidden."""
    note = forms.CharField(widget=forms.Textarea(attrs={'rows': 3}), required=False, label="Reason or note",
                           help_text="Kept in the event's status log.")
    keep_hidden = forms.BooleanField(required=False, label="Keep it hidden for now")

    def __init__(self, *args, cautions=(), reason_required=False, confirming=None, **kwargs):
        super().__init__(*args, **kwargs)
        if reason_required or any(caution.reason for caution in cautions):
            # While confirming, the client can still be filled in on the same page, so the view asks again on save.
            self.fields['note'].required = confirming is None
            self.fields['note'].label = "Reason"
        if confirming is None or confirming.visibility_by_hand:
            del self.fields['keep_hidden']
        else:
            self.fields['keep_hidden'].help_text = "Otherwise who can see it becomes: %s." % \
                Visibility(confirming.default_visibility).label.lower()
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False

    def clean(self):
        cleaned = super().clean()
        cleaned.setdefault('keep_hidden', False)
        return cleaned

    def needs_reason(self, cautions):
        """Whether these warnings ask for a reason that wasn't given. Adds the error if so."""
        if any(caution.reason for caution in cautions) and not self.cleaned_data.get('note'):
            self.add_error('note', "Say why it should go ahead anyway.")
            return True
        return False


class CancelForm(StepForm):
    """Cancel an event: who called it off and why."""
    called_off_by = forms.ChoiceField(label="Who called it off?", widget=forms.RadioSelect,
                                      choices=((StatusChange.CLIENT, "The client"), (StatusChange.LNL, "LNL")))
    field_order = ['called_off_by', 'note']


class ReopenForm(StepForm):
    """Reopen an event: why, and which status to go back to when there is a choice."""
    to = forms.ChoiceField(label="Goes back to")
    field_order = ['to', 'note']

    def __init__(self, *args, choices, **kwargs):
        super().__init__(*args, reason_required=True, **kwargs)
        self.fields['to'].choices = [(state.value, state.label) for state in choices]
        self.fields['to'].initial = choices[0].value


class EventReviewForm(SinceOpened, forms.ModelForm):
    """Review for billing: confirm the clients, the client to bill and the internal notes. The note goes in the status
    log, and is required when a warning asks for a reason."""

    def __init__(self, *args, **kwargs):
        event = kwargs.pop('event')
        cautions = kwargs.pop('cautions', ())
        self.helper = FormHelper()
        self.helper.layout = Layout(
            HTML('<input type="hidden" name="opened" value="{{ formset.opened_with }}">'),
            'org',
            DynamicFieldContainer('billing_org'),
            'internal_notes',
            'note',
            FormActions(
                Submit('save', 'Mark as reviewed'),
                HTML(
                    '<a class="btn btn-outline-secondary" href="{%% url "events:detail" %s %%}">Cancel</a>'
                    % event.id),
                css_class='lnl-form-actions',
            ),
        )
        super().__init__(*args, **kwargs)
        # One nobody is billed for, such as a training or LNL's own film, may have no client.
        self.fields['org'].required = event.kind.billable and not event.lnl_own
        if event.group_id:
            del self.fields['billing_org']  # the group's
        if any(caution.reason for caution in cautions):
            self.fields['note'].required = True
            self.fields['note'].label = "Reason"

    class Meta:
        model = Event
        fields = ('org', 'billing_org', 'internal_notes')
        widgets = {
            'internal_notes': EasyMDEEditor()
        }

    org = AutoCompleteSelectMultipleField('Orgs', required=True, label="Clients")
    note = forms.CharField(widget=forms.Textarea(attrs={'rows': 2}), required=False, label="Note",
                           help_text="Kept in the event's status log.")
    billing_org = AutoCompleteSelectField('Orgs', required=False, label="Payer")
