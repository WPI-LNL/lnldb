"""Forms for events, clients, crew, hours, reports, check-in and the post-event survey.

Many forms here are ``FieldAccessForm`` (``data/forms.py``): each inner ``FieldAccess`` level is a test on the user
and the object, and says which fields it enables (editable) or excludes (hidden). A field no level enables is shown
read-only. That is how one event form serves a crew chief, the VP and the Treasurer.

``InternalEventForm`` edits a 2012 ``Event`` and ``InternalEventForm2019`` an ``Event2019``. Forms marked unused
below belonged to pages that were removed; they stay until the events overhaul replaces this file.
"""
import datetime
import decimal
import re
import uuid

from ajax_select import make_ajax_field
from ajax_select.fields import (AutoCompleteSelectField,
                                AutoCompleteSelectMultipleField)
from crispy_forms.bootstrap import (FormActions, InlineCheckboxes, InlineRadios, Tab, TabHolder)
from crispy_forms.helper import FormHelper
from crispy_forms.layout import (HTML, Div, Field, Hidden, Layout, Submit)
from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator, validate_email
from django.db import transaction
from django.db.models import Model, Q
from django.forms import ModelChoiceField, ModelMultipleChoiceField, ModelForm, SelectDateWidget, TextInput
from django.utils import timezone
from easymde.widgets import EasyMDEEditor

from data.forms import DynamicFieldContainer, FieldAccessForm, FieldAccessLevel
from events.fields import GroupedModelChoiceField
from events.models import (BaseEvent,
                           Category, CCReport, Event, Event2019, CrewNote, CrewRole, CrewSignup, EventAttachment, EventGroup, FileType, EventKind, EventLocation,
                           EventSubtype, Extra,
                           ExtraInstance, Hours, Lighting, Location, LocationRole, Organization, OrganizationTransfer,
                           OrgBillingVerificationEvent, Position, Program, Projection, Service, ServiceAnswer, ServiceInstance,
                           Sound, StatusChange, SurveyAnswer, SurveyResponse, OfficeHour, Fee, Discount, EventOccurrence, Pricelist, Rental, Vendor)
from events.states import State
from events.visibility import Visibility
from helpers.form_text import markdown_at_msgs

# Choices from the old workorder wizard. Unused.
LIGHT_EXTRAS =Extra.objects.exclude(disappear=True).filter(category__name="Lighting")
LIGHT_EXTRAS_ID_NAME = LIGHT_EXTRAS.values_list('id', 'name')
LIGHT_EXTRAS_NAMES = LIGHT_EXTRAS.values('name')

SOUND_EXTRAS = Extra.objects.exclude(disappear=True).filter(category__name="Sound")
SOUND_EXTRAS_ID_NAME = SOUND_EXTRAS.values_list('id', 'name')
SOUND_EXTRAS_NAMES = SOUND_EXTRAS.values('name')

PROJ_EXTRAS = Extra.objects.exclude(disappear=True).filter(category__name="Projection")
PROJ_EXTRAS_ID_NAME = PROJ_EXTRAS.values_list('id', 'name')
PROJ_EXTRAS_NAMES = PROJ_EXTRAS.values('name')

JOBTYPES = (
    (0, 'Lighting'),
    (1, 'Sound'),
    (2, 'Projection'),
    (3, 'Other Services'),
)

LIGHT_CHOICES = (
    (1, 'L1'),
    (2, 'L2'),
    (3, 'L3'),
    (4, 'L4'),
)

SOUND_CHOICES = (
    (1, 'S1'),
    (2, 'S2'),
    (3, 'S3'),
    (4, 'S4'),
)
PROJ_CHOICES = (
    (16, '16mm'),
    (35, '35mm'),
    ('d', 'Digital'),
)


def get_qs_from_event(event):
    """The services booked on an event, 2012 or 2019, as one ``Service`` queryset. Pickers for crew chiefs, hours
    and attachments offer these."""
    if isinstance(event, Event):
        if event.lighting:
            lighting_id = event.lighting.id
        else:
            lighting_id = None
        if event.sound:
            sound_id = event.sound.id
        else:
            sound_id = None
        if event.projection:
            proj_id = event.projection.id
        else:
            proj_id = None

        return Service.objects.filter(Q(id__in=[lighting_id]) | Q(id__in=[sound_id]) | Q(id__in=[proj_id]) | Q(
            id__in=[i.id for i in event.otherservices.all()]))
    elif isinstance(event, Event2019):
        return Service.objects.filter(pk__in=event.serviceinstance_set.values_list('service', flat=True))


class CustomAutoCompleteSelectMultipleField(AutoCompleteSelectMultipleField):
    """ajax_select's multiple picker, fixed to compare by primary key, so an unchanged list of clients doesn't count
    as a change."""

    def has_changed(self, initial_value, data_value):
        initial_value = [v.pk if isinstance(v, Model) else v for v in (initial_value or [])]
        return AutoCompleteSelectMultipleField.has_changed(self, initial_value, data_value)


class SurveyCustomRadioSelect(forms.widgets.ChoiceWidget):
    """The survey's row of radio buttons, one per rating."""
    input_type = 'radio'
    template_name = 'survey_custom_radio_select.html'
    option_template_name = 'survey_custom_radio_select.html'


class WorkorderSubmit(ModelForm):
    """A 2012 event as one form. Unused."""

    class Meta:
        model = Event
        exclude = ('submitted_by', 'submitted_ip', 'crew', 'crew_chief',
                   'report', 'closed', 'payment_amount', 'paid')

    def __init__(self, *args, **kwargs):
        super(WorkorderSubmit, self).__init__(*args, **kwargs)
        self.fields['datetime_setup_start'].widget = SelectDateWidget()
        # self.fields['datetime_start'].widget = datetime()
        # self.fields['datetime_end'].widget = datetime()


class CrewAssign(forms.ModelForm):
    """The crew list of a 2012 event."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.layout = Layout(
            Field('crew'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(CrewAssign, self).__init__(*args, **kwargs)

    class Meta:
        model = Event
        fields = ("crew",)

    crew = make_ajax_field(Event, 'crew', 'Members', plugin_options={'minLength': 3})


class IOrgForm(FieldAccessForm):
    """The client form officers use. Tabs for notes, contact, options, money and people; each tab's fields are
    shown, read-only or hidden by the user's object permissions on the client (``FieldAccess`` below). A locked
    client's name and owner are read-only."""
    def __init__(self, request_user, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        tabs = []
        if request_user.has_perm('events.view_org_notes'):
            tabs.append(
                Tab(
                    'Notes',
                    'notes',
                    'delinquent'
                )
            )
        read_only = 'rw'
        instance = kwargs['instance']
        if instance is not None and instance.locked is True:
            read_only = 'r'
        tabs.extend([
            Tab(
                'Contact',
                Field('name', css_class=read_only),
                'exec_email',
                'address',
                Field('phone', data_lnl_phone="true"),
            ),
            Tab(
                'Options',
                'associated_orgs',
                Field('personal', )
            ),
            Tab(
                'Money',
                'workday_fund',
                Field('worktag', placeholder='e.g. 1234-CC'),
            ),
            Tab(
                'People',
                Field('user_in_charge', css_class=read_only),
                'associated_users',
            )
        ])
        self.helper.layout = Layout(
            TabHolder(*tabs),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(IOrgForm, self).__init__(request_user, *args, **kwargs)

    def clean_worktag(self):
        """A worktag is digits, a hyphen and two capital letters (``1234-CC``), or blank."""
        pattern = re.compile('[0-9]+-[A-Z][A-Z]')
        if pattern.match(self.cleaned_data['worktag']) is None and self.cleaned_data['worktag'] not in [None, '']:
            raise ValidationError('What you entered is not a valid worktag. Here are some examples of what a worktag '
                                  'looks like: 1234-CC, 123-AG')
        return self.cleaned_data['worktag']

    class Meta:
        model = Organization
        fields = ('name', 'exec_email', 'address', 'phone', 'associated_orgs', 'personal',
                  'workday_fund', 'worktag', 'user_in_charge', 'associated_users', 'notes', 'delinquent')

    # associated_orgs = make_ajax_field(Organization,'associated_orgs','Orgs',plugin_options = {'minLength':2})
    # associated_users = make_ajax_field(Organization,'associated_users','Users',plugin_options = {'minLength':3})
    user_in_charge = AutoCompleteSelectField('Users')
    associated_orgs = AutoCompleteSelectMultipleField('Orgs', required=False)
    associated_users = AutoCompleteSelectMultipleField('Users', required=False)
    worktag = forms.CharField(required=False, help_text='Ends in -AG, -CC, -GF, -GR, or -DE')
    notes = forms.CharField(widget=EasyMDEEditor(), label="Internal notes", required=False)

    class FieldAccess:
        def __init__(self):
            pass

        internal_notes_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.view_org_notes", instance),
            exclude=('notes', 'delinquent')
        )

        internal_notes_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.view_org_notes", instance),
            enable=('notes', 'delinquent')
        )

        billing_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.show_org_billing", instance),
            exclude=('workday_fund', 'worktag')
        )

        billing_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.edit_org_billing", instance),
            enable=('workday_fund', 'worktag')
        )

        members_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.list_org_members", instance),
            exclude=('user_in_charge', 'associated_users',)
        )

        members_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.edit_org_members", instance),
            enable=('associated_users',)
        )

        owner_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.transfer_org_ownership", instance),
            enable=('user_in_charge',)
        )

        everything_else_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.edit_org", instance),
            enable=('name', 'exec_email', 'address', 'phone', 'associated_orgs', 'personal')
        )


class IOrgVerificationForm(forms.ModelForm):
    """Records that someone checked a client's billing details on a date (``OrgBillingVerificationEvent``)."""
    def __init__(self, org, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.org = org
        self.helper.layout = Layout(
            Field('date', css_class="datepick"),
            Field('verified_by'),
            Field('note', size="5"),
            FormActions(
                Submit('save', 'Verify'),
            )
        )
        super(IOrgVerificationForm, self).__init__(*args, **kwargs)

    def save(self, commit=True):
        obj = super(IOrgVerificationForm, self).save(commit=False)
        obj.org = self.org
        if commit:
            obj.save()
        return obj

    class Meta:
        model = OrgBillingVerificationEvent
        fields = ('date', 'verified_by', 'note')

    verified_by = AutoCompleteSelectField('Officers')


class Times:
    """The date and time boxes on an event form. With "Time not known yet" ticked, only the dates are read: the event
    fills its whole days until real times are entered and the box is unticked."""

    def __init__(self, *args, **kwargs):
        position = 1 if args and not hasattr(args[0], 'keys') else 0  # a FieldAccessForm takes the person first
        data = kwargs.get('data') if 'data' in kwargs else args[position] if len(args) > position else None
        if data and data.get('time_unknown'):
            data = data.copy()
            for name, time in (('datetime_start', '00:00'), ('datetime_end', '23:59')):
                data[name + '_1'] = time
            data['datetime_end_0'] = data.get('datetime_end_0') or data.get('datetime_start_0')
            if 'data' in kwargs:
                kwargs['data'] = data
            else:
                args = (*args[:position], data, *args[position + 1:])
        super().__init__(*args, **kwargs)


class EventApprovalForm(Times, forms.ModelForm):
    """What the VP can change while confirming: description, notes, times, clients and bulk billing, plus the
    service levels on a 2012 event. A 2019 event's services are a formset beside this form."""

    def __init__(self, *args, **kwargs):
        super(EventApprovalForm, self).__init__(*args, **kwargs)
        tabs = (
            Tab(
                "Standard fields",
                Field('description', label="Description (optional)", css_class="col-md-6"),
                Field('internal_notes', label="Internal notes", css_class="col-md-6"),
                markdown_at_msgs,
                'time_unknown',
                Field('datetime_start', label="Event start", css_class="dtp"),
                Field('datetime_end', label="Event end", css_class="dtp"),
                Field('datetime_setup_complete', label="Setup finish", css_class="dtp"),
                'org',
                'billing_org',
                'lnl_contact',
                'billed_in_bulk',
                # Field('datetime_setup_start',label="Setup start",css_class="dtp"),
                active=True
            ),
        )
        if isinstance(self.instance, Event):
            tabs += (
                Tab(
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
        self.helper.form_class = "form-horizontal"
        self.helper.layout = Layout(*tabs)

    class Meta:
        model = Event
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

    org = AutoCompleteSelectMultipleField('Orgs', required=False, label='Client(s)')
    billing_org = AutoCompleteSelectField('Orgs', required=False, label='Payer')
    datetime_start = forms.SplitDateTimeField(initial=timezone.now, label="Event start")
    datetime_end = forms.SplitDateTimeField(initial=timezone.now, label="Event end")
    datetime_setup_complete = forms.SplitDateTimeField(required=False, label="Setup complete by",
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


class AddToClientsForm(forms.Form):
    """Asks whether to add an event's requester to the clients they aren't a member of: one unticked box each."""

    def __init__(self, *args, person, clients, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['clients'] = forms.ModelMultipleChoiceField(
            queryset=clients, required=False, widget=forms.CheckboxSelectMultiple,
            label="Add %s to" % person,
            help_text="Members of a client can see its events and its billing, and act for it.")
        self.helper = FormHelper()
        self.helper.form_tag = False


class ProgramForm(forms.ModelForm):
    """A program: its name, who answers for it, and what pays for it."""
    lnl_contact = AutoCompleteSelectField('Members', required=False, label="LNL contact")
    default_payer = AutoCompleteSelectField('Orgs', required=False, label="Usual payer",
                                            help_text="Filled in on a new event straight under the program.")

    class Meta:
        model = Program
        fields = ('name', 'lnl_contact', 'default_payer', 'funding_request', 'notes')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False


class EventGroupForm(forms.ModelForm):
    """A group: its one payer, and the place its events share."""
    payer = AutoCompleteSelectField('Orgs', required=False,
                                    help_text="Pays for every event in the group. A show with another payer goes in "
                                              "another group.")
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True).select_related('building'), required=False,
        group_by_field="building", group_label=lambda group: group.name)
    move_events = forms.BooleanField(required=False, initial=True, label="Move its events too",
                                     help_text="Events still at the group's old place go to the new one.")

    class Meta:
        model = EventGroup
        fields = ('name', 'program', 'payer', 'lnl_own', 'location', 'notes')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            del self.fields['move_events']
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False
        names = [name for name in ('name', 'program', 'payer', 'lnl_own', 'location', 'move_events', 'notes')
                 if name in self.fields]
        self.helper.layout = Layout(*names)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('lnl_own') and cleaned.get('payer'):
            self.add_error('payer', "Nobody pays for LNL's own events. Leave this empty, or untick the box.")
        elif not cleaned.get('lnl_own') and not cleaned.get('payer') and 'payer' not in self.errors:
            self.add_error('payer', "Choose who pays for these events, or tick that they are LNL's own.")
        return cleaned


class EventLocationForm(forms.ModelForm):
    """Another place an event uses, and what for."""
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True).select_related('building'),
        group_by_field="building", group_label=lambda group: group.name)

    class Meta:
        model = EventLocation
        fields = ('role', 'location')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The main place is the event's own Location box.
        self.fields['role'].queryset = LocationRole.objects.exclude(purpose=LocationRole.Purpose.MAIN)


class EventLocationFormSet(forms.BaseInlineFormSet):
    """An event's other places. One rain location at most, and it can't change while the event is in it."""

    def clean(self):
        super().clean()
        rain = 0
        for form in self.forms:
            data = getattr(form, 'cleaned_data', None)
            if not data or not data.get('role'):
                continue
            if form.instance.active and (form.has_changed() or data.get('DELETE')):
                raise ValidationError("The event is in its rain location now. Call the rain plan off first.")
            rain += data['role'].purpose == LocationRole.Purpose.RAIN and not data.get('DELETE')
        if rain > 1:
            raise ValidationError("An event has one rain location.")


class CancelForm(StepForm):
    """Cancel an event: who called it off, why, and whether to email the contact. Someone cancelling their own event is
    only asked why."""
    called_off_by = forms.ChoiceField(label="Who called it off?", widget=forms.RadioSelect,
                                      choices=((StatusChange.CLIENT, "The client"), (StatusChange.LNL, "LNL")))
    notify = forms.BooleanField(required=False, label="Email the event's contact")
    field_order = ['called_off_by', 'note', 'notify']

    def __init__(self, *args, officer, **kwargs):
        super().__init__(*args, **kwargs)
        if not officer:
            del self.fields['called_off_by'], self.fields['notify']


class ReopenForm(StepForm):
    """Reopen an event: why, and which status to go back to when there is a choice."""
    to = forms.ChoiceField(label="Goes back to")
    field_order = ['to', 'note']

    def __init__(self, *args, choices, **kwargs):
        super().__init__(*args, reason_required=True, **kwargs)
        self.fields['to'].choices = [(state.value, state.label) for state in choices]
        self.fields['to'].initial = choices[0].value


class EventDenialForm(forms.ModelForm):
    """Decline a request: an optional reason, and whether to email it to the contact."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.layout = Layout(
            Field('cancelled_reason', label="Reason (optional)", css_class="col-md-6"),
            Field('send_email', css_class=""),
            HTML('Please note that the reason will be included in the email to the event contact. <p />'),
            FormActions(
                Submit('save', 'Decline event'),
            ),
        )
        super(EventDenialForm, self).__init__(*args, **kwargs)

    send_email = forms.BooleanField(required=False, label="Email the event contact")

    class Meta:
        model = BaseEvent
        fields = ['cancelled_reason', 'send_email']
        widgets = {
            'cancelled_reason': EasyMDEEditor()
        }


class EventMeetingForm(forms.ModelForm):
    """Setup times and crew of a 2012 event, from a meeting. Unused."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.layout = Layout(
            Field('datetime_setup_start', label="Setup start", css_class="dtp"),
            Field('datetime_setup_complete', label="Setup finish", css_class="dtp"),
            Field('crew_chief', label="Crew chief"),
            Field('crew', label="Crew"),
            FormActions(
                Submit('save', 'Update event and return'),
            )
        )
        super(EventMeetingForm, self).__init__(*args, **kwargs)

    class Meta:
        model = Event
        fields = ['datetime_setup_start', 'datetime_setup_complete', 'crew_chief', 'crew']

    datetime_setup_start = forms.SplitDateTimeField(initial=timezone.now)
    datetime_setup_complete = forms.SplitDateTimeField(initial=timezone.now)
    crew_chief = AutoCompleteSelectMultipleField('Users', required=False)
    crew = AutoCompleteSelectMultipleField('3', required=False)


class KindAndVisibility:
    """The kind, sub-type and visibility boxes on an event form. Choosing a visibility by hand makes it stay when the
    event is confirmed. Changing the kind of an approved event moves it to the new kind's visibility, unless an officer
    chose one. Someone who may not set these doesn't see them, and nothing about them changes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.before = (self.instance.kind_id, self.instance.subtype_id, self.instance.visibility)
        if 'kind' in self.fields:
            kinds = EventKind.objects.filter(Q(active=True) | Q(pk=self.instance.kind_id))
            self.fields['kind'].queryset = kinds
            self.fields['subtype'].queryset = EventSubtype.objects.filter(
                Q(active=True) | Q(pk=self.instance.subtype_id), kind__in=kinds).select_related('kind')
            if self.instance.kind_id is None and 'kind' not in self.initial:
                self.initial['kind'] = EventKind.for_purpose(EventKind.Purpose.DEFAULT)

    def clean_kind(self):
        return self.cleaned_data.get('kind') or self.instance.kind_id and self.instance.kind \
            or EventKind.for_purpose(EventKind.Purpose.DEFAULT)

    def clean_visibility(self):
        return self.cleaned_data.get('visibility') or self.instance.visibility

    def clean(self):
        cleaned = super().clean()
        kind, subtype = self.cleaned_data.get('kind'), self.cleaned_data.get('subtype')
        if kind and subtype and subtype.kind_id != kind.pk:
            self.add_error('subtype', "%s isn't a sort of %s." % (subtype, kind))
        return cleaned

    def _post_clean(self):
        super()._post_clean()
        kind, subtype, visibility = self.before
        if self.instance.visibility != visibility:
            self.instance.visibility_by_hand = True
        elif self.instance.approved and (self.instance.kind_id, self.instance.subtype_id) != (kind, subtype):
            self.instance.publish()


class KindAccess:
    """The field rules for ``KindAndVisibility``, for a form's ``FieldAccess`` to build on. Both permissions are asked
    for about every event, not one, because being someone's own client or the person who entered the event is not
    enough: the kind decides whether an event is billed at all, and the visibility can put it on the public calendar."""
    kind_edit = FieldAccessLevel(lambda user, instance: user.has_perm('events.edit_event_flags'),
                                 enable=('kind', 'subtype'))
    kind_hide = FieldAccessLevel(lambda user, instance: not user.has_perm('events.edit_event_flags'),
                                 exclude=('kind', 'subtype'))
    visibility_edit = FieldAccessLevel(lambda user, instance: user.has_perm('events.edit_event_visibility'),
                                       enable=('visibility',))
    visibility_hide = FieldAccessLevel(lambda user, instance: not user.has_perm('events.edit_event_visibility'),
                                       exclude=('visibility',))


class InternalEventForm(KindAndVisibility, FieldAccessForm):
    """The edit form for a 2012 event. Which fields a person can change depends on their permissions on the event
    (``FieldAccess``)."""

    def __init__(self, request_user, *args, **kwargs):
        super(InternalEventForm, self).__init__(request_user, *args, **kwargs)
        tabs = (
            Tab(
                'Name and location',
                'event_name',
                DynamicFieldContainer('kind', 'subtype', 'visibility'),
                'location',
                'lnl_contact',
                Field('description'),
                DynamicFieldContainer('internal_notes'),
                'billed_in_bulk',
                active=True
            ),
            Tab(
                'Contact',
                'contact',
                'org',
                DynamicFieldContainer('billing_org'),
            ),
            Tab(
                'Scheduling',
                Div(
                    Div(Field('datetime_setup_complete', css_class='dtp', title="Setup Completed By"),
                        css_class="padleft"),
                ),
                Div(
                    HTML(
                        '<div class="float-start pushdown"><br />'
                        '<a class="btn btn-primary" href="#" id="samedate1" title="Cascade Dates">'
                        '<i class="bi bi-arrows-angle-contract" aria-hidden="true"></i>&nbsp;'
                        '<i class="bi bi-calendar" aria-hidden="true"></i></a></div>'),
                    Div(Field('datetime_start', css_class='dtp'), css_class="padleft"),
                ),
                Div(
                    HTML(
                        '<div class="float-start pushdown"><br />'
                        '<a class="btn btn-primary" href="#" id="samedate2" title="Cascade Dates">'
                        '<i class="bi bi-arrows-angle-contract" aria-hidden="true"></i>&nbsp;'
                        '<i class="bi bi-calendar" aria-hidden="true"></i></a></div>'),
                    Div(Field('datetime_end', css_class='dtp'), css_class="padleft"),
                ),
            ),
            Tab(
                'Lighting',
                'lighting',
                'lighting_reqs'
            ),
            Tab(
                'Sound',
                'sound',
                'sound_reqs'
            ),
            Tab(
                'Projection',
                'projection',
                'proj_reqs'
            ),
            Tab(
                'Other services',
                'otherservices',
                'otherservice_reqs'
            ),
        )
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False
        self.helper.layout = Layout(*tabs)

    class FieldAccess(KindAccess):
        def __init__(self):
            pass

        internal_notes_write = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.event_view_sensitive", instance),
            enable=('internal_notes',)
        )

        hide_internal_notes = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.event_view_sensitive", instance),
            exclude=('internal_notes',)
        )

        event_times = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_times', instance),
            enable=('datetime_start', 'datetime_setup_complete', 'datetime_end')
        )

        edit_descriptions = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_text', instance),
            enable=('event_name', 'location', 'description',
                    'lighting_reqs', 'sound_reqs', 'proj_reqs', 'otherservice_reqs')
        )

        change_owner = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.adjust_event_owner', instance),
            enable=('contact', 'org')
        )

        change_type = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.adjust_event_charges', instance),
            enable=('lighting', 'sound', 'projection', 'otherservices', 'billed_in_bulk')
        )

        billing_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_fund', instance),
            enable=('billing_org', 'billed_in_bulk')
        )

        billing_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm('events.view_event_billing', instance),
            exclude=('billing_org', 'billed_in_bulk')
        )

        change_lnl_contact = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_lnl_contact', instance),
            enable=('lnl_contact',)
        )
        

    class Meta:
        model = Event
        fields = ('event_name', 'location', 'lnl_contact', 'description', 'internal_notes', 'billing_org', 'billed_in_bulk', 'contact',
                  'org', 'datetime_setup_complete', 'datetime_start', 'datetime_end', 'lighting', 'lighting_reqs',
                  'sound', 'sound_reqs', 'projection', 'proj_reqs', 'otherservices', 'otherservice_reqs', 'kind',
                  'subtype', 'visibility')
        widgets = {
            'description': EasyMDEEditor(),
            'internal_notes': EasyMDEEditor(),
            'lighting_reqs': EasyMDEEditor(),
            'sound_reqs': EasyMDEEditor(),
            'proj_reqs': EasyMDEEditor(),
            'otherservice_reqs': EasyMDEEditor()
        }

    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True),
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    kind = ModelChoiceField(queryset=EventKind.objects.all(), required=False, empty_label=None)
    subtype = GroupedModelChoiceField(queryset=EventSubtype.objects.select_related('kind'), group_by_field="kind",
                                      group_label=lambda kind: kind.name, required=False, label="Sub-type")
    visibility = forms.ChoiceField(choices=Visibility.choices, required=False, label="Who can see it",
                                   initial=Visibility.OFFICERS,
                                   help_text="Starts as officers only and opens up by kind when the event is "
                                             "approved. Choose one here to keep it.")
    contact = AutoCompleteSelectField('Users', required=False)
    lnl_contact = AutoCompleteSelectField('Members', required=False)
    org = CustomAutoCompleteSelectMultipleField('Orgs', required=False, label="Client(s)")
    billing_org = AutoCompleteSelectField('Orgs', required=False, label="Payer")
    datetime_setup_complete = forms.SplitDateTimeField(
        required=False, label="Setup complete by",
        help_text="Only when the client gave a real deadline. Plan LNL's own setup as an occurrence.")
    datetime_start = forms.SplitDateTimeField(initial=timezone.now, label="Event start")
    datetime_end = forms.SplitDateTimeField(initial=timezone.now, label="Event end")
    otherservices = ModelMultipleChoiceField(queryset=Service.objects.filter(enabled_event2012=True), required=False)


class InternalEventForm2019(Times, KindAndVisibility, FieldAccessForm):
    """The new and edit form for a 2019 event, used by ``events.views.mkedrm.eventnew``. Services are a formset
    beside it.

    Fields open up by permission (``FieldAccess``): the kind and visibility for officers, times and the 25Live code with ``edit_event_times``, pricing and
    the SGA-funded flag with ``edit_event_fund``, the Workday flag with ``bill_event``, the survey switch until the
    survey is sent, and the cancellation reason once the event is cancelled.
    """

    def __init__(self, request_user, *args, **kwargs):
        super(InternalEventForm2019, self).__init__(request_user, *args, **kwargs)
        if self.instance.pk:
            self.fields.pop('starts_as', None)  # its status changes on the event's page from here on
        if self.instance.group_id:
            # The group decides these for all its events.
            for name in ('billing_org', 'lnl_own', 'program'):
                self.fields.pop(name, None)
        tabs = (
            Tab(
                'Name and location',
                'event_name',
                DynamicFieldContainer('kind', 'subtype', 'visibility'),
                DynamicFieldContainer('starts_as'),
                'location',
                'lnl_contact',
                DynamicFieldContainer('group', 'program'),
                'pricelist',
                'applied_fees',
                'applied_discounts',
                'is_sga_funded',
                DynamicFieldContainer('lnl_own'),
                'reference_code',
                Field('description'),
                DynamicFieldContainer('internal_notes'),
                'cancelled_reason',
                'billed_in_bulk',
                'entered_into_workday',
                'send_survey',
                active=True
            ),
            Tab(
                'Contact',
                'contact',
                'org',
                DynamicFieldContainer('billing_org'),
            ),
            Tab(
                'Scheduling',
                'time_unknown',
                Div(
                    Div(Field('datetime_start', css_class='dtp'), css_class="padleft"),
                ),
                Div(
                    HTML(
                        '<div class="float-start pushdown"><br />'
                        '<a class="btn btn-primary" href="#" id="samedate2" title="Cascade Dates">'
                        '<i class="bi bi-arrows-angle-contract" aria-hidden="true"></i>&nbsp;'
                        '<i class="bi bi-calendar" aria-hidden="true"></i></a></div>'),
                    Div(Field('datetime_end', css_class='dtp'), css_class="padleft"),
                ),
                Div(Field('datetime_setup_complete', css_class='dtp', title="Setup Completed By"), css_class="padleft"),
            ),
        )
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False
        self.helper.layout = Layout(*tabs)


    def clean(self):
        cleaned = super().clean()
        group = self.cleaned_data.get('group')
        if 'group' in self.changed_data:
            from events.groups import why_not_join
            refusal = why_not_join(self.instance, group) if group else None
            if group is None and self.instance.pk and self.instance.multibillings.exists():
                refusal = "This event is on its group's bill."
            if refusal:
                self.add_error('group', refusal)
        if self.cleaned_data.get('lnl_own') and 'lnl_own' in self.changed_data and self.instance.pk:
            from finance.calculators import latest_bill
            if latest_bill(self.instance) is not None:
                self.add_error('lnl_own', "This event already has a bill. Deal with the bill first.")
        return cleaned

    def _post_clean(self):
        super()._post_clean()
        if self.instance.lnl_own:
            self.instance.is_sga_funded = False  # nobody is billed, so whose money it is doesn't arise
        if self.instance.pk is None and self.cleaned_data.get('starts_as'):
            self.instance.state = self.cleaned_data['starts_as']

    class FieldAccess(KindAccess):
        def __init__(self):
            pass

        internal_notes_write = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.event_view_sensitive", instance),
            enable=('internal_notes',)
        )

        hide_internal_notes = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.event_view_sensitive", instance),
            exclude=('internal_notes',)
        )

        event_times = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_times', instance),
            enable=('datetime_start', 'datetime_setup_complete', 'datetime_end', 'time_unknown',
                'reference_code')
        )

        edit_descriptions = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_text', instance),
            enable=('event_name', 'location', 'description',
                    'lighting_reqs', 'sound_reqs', 'proj_reqs', 'otherservice_reqs')
        )

        change_owner = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.adjust_event_owner', instance),
            enable=('contact', 'org', 'reference_code')
        )

        change_type = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.adjust_event_charges', instance),
            enable=('lighting', 'sound', 'projection', 'otherservices', 'billed_in_bulk', 'pricelist')
        )

        billing_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_fund', instance),
            enable=('billing_org', 'billed_in_bulk', 'pricelist', 'applied_fees', 'applied_discounts', 'is_sga_funded')
        )

        billing_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm('events.view_event_billing', instance),
            exclude=('billing_org', 'billed_in_bulk', 'entered_into_workday', 'pricelist', 'applied_fees', 'applied_discounts', 'is_sga_funded')
        )

        change_lnl_contact = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_lnl_contact', instance),
            enable=('lnl_contact',)
        )
        
        group_edit = FieldAccessLevel(lambda user, instance: user.has_perm('events.edit_event_groups'),
                                      enable=('group', 'program'))
        group_hide = FieldAccessLevel(lambda user, instance: not user.has_perm('events.edit_event_groups'),
                                      exclude=('group', 'program'))

        # LNL's own event is never billed, so like the kind it takes the site-wide permission.
        own_edit = FieldAccessLevel(lambda user, instance: user.has_perm('events.edit_event_flags'),
                                    enable=('lnl_own',))
        own_hide = FieldAccessLevel(lambda user, instance: not user.has_perm('events.edit_event_flags'),
                                    exclude=('lnl_own',))

        starts_as = FieldAccessLevel(lambda user, instance: instance is None, enable=('starts_as',))
        started = FieldAccessLevel(lambda user, instance: instance is not None, exclude=('starts_as',))

        change_entered_into_workday = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.bill_event', instance),
            enable=('entered_into_workday',)
        )

        survey_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.view_posteventsurveyresults') and \
                                   (instance is None or not instance.survey_sent), enable=('send_survey',)
        )

        survey_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm('events.view_posteventsurveyresults'),
            exclude=('send_survey',)
        )

        cancelled_reason_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.cancel_event') and \
                                   (instance is not None and instance.cancelled), enable=('cancelled_reason',)
        )

    class Meta:
        model = Event2019
        fields = ('event_name', 'location', 'lnl_contact', 'description', 'internal_notes', 'billing_org',
                  'billed_in_bulk', 'contact', 'org', 'datetime_setup_complete', 'datetime_start',
                  'datetime_end', 'time_unknown', 'lnl_own', 'group', 'program', 'kind', 'subtype', 'visibility',
                  'entered_into_workday', 'send_survey', 'cancelled_reason',
                  'reference_code', 'pricelist', 'applied_fees', 'applied_discounts', 'is_sga_funded')
        widgets = {
            'description': EasyMDEEditor(),
            'internal_notes': EasyMDEEditor(),
            'cancelled_reason': TextInput(),
        }

    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True),
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    kind = ModelChoiceField(queryset=EventKind.objects.all(), required=False, empty_label=None)
    subtype = GroupedModelChoiceField(queryset=EventSubtype.objects.select_related('kind'), group_by_field="kind",
                                      group_label=lambda kind: kind.name, required=False, label="Sub-type")
    visibility = forms.ChoiceField(choices=Visibility.choices, required=False, label="Who can see it",
                                   initial=Visibility.OFFICERS,
                                   help_text="Starts as officers only and opens up by kind when the event is "
                                             "approved. Choose one here to keep it.")
    contact = AutoCompleteSelectField('Users', required=False, label="Requester",
                                      help_text="The one person LNL talks to about the event.")
    starts_as = forms.ChoiceField(
        label="Has the client asked?", required=False, initial=State.REQUESTED.value,
        choices=((State.REQUESTED.value, "Yes, it is requested"), (State.EXPECTED.value, "Not yet, but we expect it")))
    lnl_contact = AutoCompleteSelectField(
        'Members', label="LNL contact", required=False,
        help_text="Responsible for the event overall. Left empty on a new event, it goes to the officer its kind names.")
    org = CustomAutoCompleteSelectMultipleField('Orgs', required=False, label="Client(s)")
    billing_org = AutoCompleteSelectField('Orgs', required=False, label="Payer")
    datetime_setup_complete = forms.SplitDateTimeField(
        required=False, label="Setup complete by",
        help_text="Only when the client gave a real deadline. Plan LNL's own setup as an occurrence.")
    datetime_start = forms.SplitDateTimeField(initial=timezone.now, label="Event start")
    datetime_end = forms.SplitDateTimeField(initial=timezone.now, label="Event end")
    cancelled_reason = forms.CharField(label="Reason for cancellation", required=False)
    # A 25Live reservation code: the year, a hyphen and six capital letters, for example 2022-ABNXQQ.
    reference_code = forms.CharField(validators=[RegexValidator(regex=r"[0-9]{4}-[A-Z]{6}")], required = False)
    applied_fees = ModelMultipleChoiceField(
        queryset=Fee.objects.all(),
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'checkbox'}),
        required=False
    )
    applied_discounts = ModelMultipleChoiceField(
        queryset=Discount.objects.all(),
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'checkbox'}),
        required=False
    )


class EventReviewForm(forms.ModelForm):
    """Review for billing: confirm the clients, the client to bill and the internal notes. The note goes in the status
    log, and is required when a warning asks for a reason."""

    def __init__(self, *args, **kwargs):
        event = kwargs.pop('event')
        cautions = kwargs.pop('cautions', ())
        self.helper = FormHelper()
        self.helper.layout = Layout(
            'org',
            'billing_org',
            Field('internal_notes', css_class="col-md-6", size="15"),
            'note',
            FormActions(
                HTML('<h4> Does this look good to you?</h4>'),
                Submit('save', 'Yes!', css_class='btn btn-primary'),
                HTML(
                    '<a class="btn btn-outline-secondary" href="{%% url "events:detail" %s %%}">Cancel</a>'
                    % event.id),
            ),
        )
        super(EventReviewForm, self).__init__(*args, **kwargs)
        # An event that is never billed, such as a training, may have no client.
        self.fields['org'].required = event.kind.billable
        if any(caution.reason for caution in cautions):
            self.fields['note'].required = True
            self.fields['note'].label = "Reason"

    class Meta:
        model = Event
        fields = ('org', 'billing_org', 'internal_notes')
        widgets = {
            'internal_notes': EasyMDEEditor()
        }

    org = AutoCompleteSelectMultipleField('Orgs', required=True, label="Client(s)")
    note = forms.CharField(widget=forms.Textarea(attrs={'rows': 2}), required=False, label="Note",
                           help_text="Kept in the event's status log.")
    billing_org = AutoCompleteSelectField('Orgs', required=False, label="Payer")


class MyReportForm(forms.ModelForm):
    """Someone's own crew chief report (``events/views/reports.py``)."""

    class Meta:
        model = CCReport
        fields = ('report',)
        widgets = {'report': EasyMDEEditor()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['report'].help_text = "A paragraph or two is plenty."
        self.helper = FormHelper()
        self.helper.form_tag = False


class CrewNoteForm(forms.ModelForm):
    """A crew member's note about an event for next time."""

    class Meta:
        model = CrewNote
        fields = ('text',)
        labels = {'text': 'Note'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['text'].widget.attrs['rows'] = 5
        self.helper = FormHelper()
        self.helper.form_tag = False


class InternalReportForm(FieldAccessForm):
    """Any crew chief's report, for those with ``events.add_event_report``."""
    def __init__(self, event, *args, **kwargs):
        self.event = event
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.layout = Layout(
            DynamicFieldContainer('crew_chief'),
            HTML('<h4>What you might put in the report:</h4>'
                 '<ul><li>How was the event set up?</li>'
                 '<li>Roughly what equipment was used?</li>'
                 '<li>Were there any last minute changes?</li>'
                 '<li>Did you come across any issues?</li>'
                 '<li>Would you classify this event as the level it was booked under?</li>'
                 '<li>What information would be useful for somebody next year?</li></ul>'),
            Field('report', css_class="col-md-10"),
            markdown_at_msgs,
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(InternalReportForm, self).__init__(*args, **kwargs)
        self.instance.event = event
        if 'crew_chief' in self.fields and not self.fields['crew_chief'].initial:
            self.fields['crew_chief'].initial = self.user.pk

    def save(self, commit=True):
        obj = super(InternalReportForm, self).save(commit=False)
        if 'crew_chief' not in self.cleaned_data:
            self.instance.crew_chief = self.user  # FieldAccessForm keeps the person filling it in as self.user
        if commit:
            obj.save()
            self.save_m2m()
        return obj

    class Meta:
        model = CCReport
        fields = ('crew_chief', 'report')
        widgets = {
            'report': EasyMDEEditor()
        }

    crew_chief = AutoCompleteSelectField('Members', required=False)

    class FieldAccess:
        def __init__(self):
            pass

        avg_user = FieldAccessLevel(
            lambda user, instance: not user.has_perm('events.add_event_report'),
            exclude=('crew_chief',)
        )
        admin = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.add_event_report'),
            enable=('crew_chief',)
        )
        all = FieldAccessLevel(lambda user, instance: True, enable=('report',))


class ExternalOrgUpdateForm(forms.ModelForm):
    """The client form a client's own people use: contact details, who is associated, and the fund and worktag."""
    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.layout = Layout(
            'exec_email',
            'address',
            Field('phone', data_lnl_phone="true"),
            'associated_users',
            'workday_fund',
            Field('worktag', placeholder='e.g. 1234-CC'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(ExternalOrgUpdateForm, self).__init__(*args, **kwargs)

    associated_users = AutoCompleteSelectMultipleField('Users', required=True)
    worktag = forms.CharField(required=False, help_text='Ends in -AG, -CC, -GF, -GR, or -DE')

    def clean_worktag(self):
        """Same rule as ``IOrgForm.clean_worktag``."""
        pattern = re.compile('[0-9]+-[A-Z][A-Z]')
        if pattern.match(self.cleaned_data['worktag']) is None and self.cleaned_data['worktag'] not in [None, '']:
            raise ValidationError('What you entered is not a valid worktag. Here are some examples of what a worktag '
                                  'looks like: 1234-CC, 123-AG')
        return self.cleaned_data['worktag']

    class Meta:
        model = Organization
        fields = ('exec_email', 'address', 'phone', 'associated_users', 'workday_fund', 'worktag')


class ClientCheckForm(ExternalOrgUpdateForm):
    """The yearly check: the same details, with a button that says they are right."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper.form_tag = False
        self.helper.layout = Layout('exec_email', 'address', Field('phone', data_lnl_phone="true"), 'associated_users',
                                    'workday_fund', 'worktag')
        self.fields['exec_email'].help_text = "An address your officers read, so it outlives any one of you."
        self.fields['associated_users'].label = "Who can act for it"
        self.fields['associated_users'].help_text = "They can see its events and bills, and accept quotes. Take off " \
                                                    "anyone who has left."

    def clean_workday_fund(self):
        """A fund of the other kind would reclassify all the client's past events, so the Treasurer has to change it."""
        from finance.models import changes_client_type
        fund = self.cleaned_data['workday_fund']
        if changes_client_type(Organization.objects.get(pk=self.instance.pk), fund):
            raise ValidationError("That would change whether you're a student organization. Email the Treasurer at "
                                  "lnl-t@wpi.edu to change it.")
        return fund


class OrgXFerForm(forms.ModelForm):
    """Start handing a client to another of its associated people. Saving makes an ``OrganizationTransfer`` with a
    new link ID; the view emails the link."""
    def __init__(self, org, user, *args, **kwargs):
        self.user = user
        self.org = org
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.layout = Layout(
            'new_user_in_charge',
            HTML(
                '<p class="text-muted">'
                'This form will transfer ownership of this Organization to another user associated '
                'with the Organization. A confirmation E-Mail will be sent with a link to confirm the '
                'transfer.</p>'),
            FormActions(
                Submit('save', 'Submit transfer'),
            )
        )
        super(OrgXFerForm, self).__init__(*args, **kwargs)

        self.fields['new_user_in_charge'].queryset = org.associated_users.exclude(id=org.user_in_charge_id)

    def save(self, commit=True):
        obj = super(OrgXFerForm, self).save(commit=False)
        obj.initiator = self.user
        obj.old_user_in_charge = self.org.user_in_charge
        obj.org = self.org
        if not obj.uuid:
            obj.uuid = uuid.uuid4()
        if commit:
            obj.save()
        return obj

    # new_user_in_charge = AutoCompleteSelectField('Users', required=True,
    # plugin_options={'position':"{ my : \"right top\", at: \"right bottom\",
    # of: \"#id_person_name_text\"},'minlength':4"})
    class Meta:
        model = OrganizationTransfer
        fields = ('new_user_in_charge',)


class SelfServiceOrgRequestForm(forms.Form):
    """Someone outside LNL asks for a new client to be set up. The view emails the request; nothing is saved."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.help_text_inline = True
        self.helper.layout = Layout(
            Field('client_name', help_text_inline=True),
            'email',
            'address',
            Field('phone', data_lnl_phone="true"),
            FormActions(
                Submit('save', 'Submit request'),
            )
        )
        super(SelfServiceOrgRequestForm, self).__init__(*args, **kwargs)

    client_name = forms.CharField(max_length=128, label="Client name", help_text="EX: Lens & Lights")
    email = forms.EmailField(help_text="EX: lnl@wpi.edu (This should be your exec board alias)")
    address = forms.CharField(widget=forms.Textarea, help_text="EX: Campus Center 339")
    phone = forms.CharField(max_length=15, help_text="EX: (508) - 867 - 5309")


class WorkdayForm(forms.ModelForm):
    """The client's bill payment form (``WorkdayEntry``): fund, worktag and comments. Unlike the client forms, the
    worktag is required here."""
    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.layout = Layout(
            'workday_fund',
            Field('worktag', placeholder='e.g. 1234-CC'),
            'workday_form_comments',
            FormActions(
                Submit('submit', 'Pay'),
            )
        )
        super(WorkdayForm, self).__init__(*args, **kwargs)
        self.fields['workday_fund'].label = 'Funding source'
        self.fields['workday_fund'].required = True
        self.fields['workday_form_comments'].label = 'Comments'

    def clean_worktag(self):
        pattern = re.compile('[0-9]+-[A-Z][A-Z]')
        if pattern.match(self.cleaned_data['worktag']) is None:
            raise ValidationError('What you entered is not a valid worktag. Here are some examples of what a worktag '
                                  'looks like: 1234-CC, 123-AG')
        return self.cleaned_data['worktag']

    class Meta:
        model = Event2019
        fields = 'workday_fund', 'worktag', 'workday_form_comments'

    worktag = forms.CharField(required=True, help_text='Ends in -AG, -CC, -GF, -GR, or -DE')


class MKHoursForm(forms.ModelForm):
    """One person's hours on an event, for a service or category the event has. A person can have only one row per
    category and service; the form refuses a second."""
    def __init__(self, event, *args, typed_by=None, **kwargs):
        self.event, self.typed_by = event, typed_by
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.layout = Layout(
            Field('user'),
            Field('hours'),
            Field('service'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(MKHoursForm, self).__init__(*args, **kwargs)
        self.fields['service'].queryset = get_qs_from_event(event)
        if isinstance(event, Event2019):
            self.fields['category'].queryset = Category.objects.filter(
                pk__in=event.serviceinstance_set.values_list('service__category', flat=True))

    def clean(self):
        super(MKHoursForm, self).clean()
        category = self.cleaned_data.get('category')
        service = self.cleaned_data.get('service')
        user = self.cleaned_data.get('user')
        if user is None:
            # The required user field already reports this.
            return
        if category is None and service is not None:
            category = service.category  # save() fills it in the same way
        same = Q(category=category, service=service)
        if service is not None:
            same |= Q(service=service)  # the database allows one row per service, whatever its category says
        # An empty row is what an old check-in left behind. It holds nothing, so it gives way.
        if self.event.hours.filter(same, user=user, hours__isnull=False).exclude(pk=self.instance.pk).exists():
            raise ValidationError("User already has hours for this category/service. Edit those instead")

    def save(self, commit=True):
        obj = super(MKHoursForm, self).save(commit=False)
        if obj.category is None and obj.service is not None:
            obj.category = obj.service.category
        obj.event = self.event
        if self.has_changed():
            obj.typed_by = self.typed_by
        if commit:
            self.event.hours.filter(user=obj.user, hours__isnull=True).exclude(pk=obj.pk).delete()
            obj.save()
        return obj

    class Meta:
        model = Hours
        fields = ('user', 'hours', 'category', 'service')

    user = AutoCompleteSelectField('Users', required=True)
    hours = forms.DecimalField(min_value=decimal.Decimal("0.00"))
    category = ModelChoiceField(queryset=Category.objects.all(), required=False)
    service = ModelChoiceField(queryset=Service.objects.all(), required=False)  # narrowed to the event's in __init__


class HoursFormSet(forms.BaseInlineFormSet):
    """Hours rows for one event. Refuses two rows for the same person and category sent together. Django refuses two for
    the same service itself, from the database's unique rule, which a row with no service is not covered by."""

    def clean(self):
        super().clean()
        seen = set()
        for form in self.forms:
            data = getattr(form, 'cleaned_data', None)
            if not data or data.get('DELETE') or data.get('user') is None:
                continue
            if data.get('service') is not None:
                continue
            key = (data['user'], data.get('category'))
            if key in seen:
                form.add_error(None, "%s has this category twice. Put their hours in one row." % data['user'])
            seen.add(key)


class EditHoursForm(forms.ModelForm):
    """Change the number on an existing hours row."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.layout = Layout(
            Field('hours'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(EditHoursForm, self).__init__(*args, **kwargs)

    class Meta:
        model = Hours
        fields = ('hours',)


class PositionForm(forms.ModelForm):
    """One position on an event, or on a group: the job, who has it, and when they are called. Leave the person empty for
    an open position. Someone the role isn't meant for (``events.crew.assignment_cautions``) needs a reason."""
    person = AutoCompleteSelectField('Users', required=False)
    call_time = forms.SplitDateTimeField(required=False)

    class Meta:
        model = Position
        fields = ('role', 'person', 'note', 'call_time', 'occurrences', 'override_reason')
        widgets = {'occurrences': forms.CheckboxSelectMultiple}

    def __init__(self, parent, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].queryset = CrewRole.objects.filter(Q(active=True) | Q(pk=self.instance.role_id))
        parts = EventOccurrence.objects.filter(event=parent.pk) if isinstance(parent, BaseEvent) \
            else EventOccurrence.objects.none()
        if isinstance(parent, EventGroup):
            # A group's events each have their own times and parts.
            del self.fields['call_time'], self.fields['occurrences']
        elif parts.exists():
            self.fields['occurrences'].queryset = parts
            self.fields['occurrences'].label_from_instance = lambda part: part.name
        else:
            del self.fields['occurrences']

    def clean(self):
        from events.crew import assignment_cautions
        cleaned = super().clean()
        cautions = assignment_cautions(cleaned.get('role'), cleaned.get('person'))
        if cautions and not cleaned.get('override_reason'):
            self.add_error('override_reason', ' '.join(caution.text for caution in cautions) + ' Say why to go ahead.')
        return cleaned


class ChooseForm(forms.Form):
    """Which of the people who asked for a position gets it. Someone the role isn't meant for needs a reason."""
    person = forms.ChoiceField(label="Give it to", widget=forms.RadioSelect)
    reason = forms.CharField(max_length=255, required=False, label="Reason, if asked")

    def __init__(self, *args, people, **kwargs):
        super().__init__(*args, **kwargs)
        self.people = {str(candidate['person'].pk): candidate for candidate in people}
        self.fields['person'].choices = [(pk, str(candidate['person'])) for pk, candidate in self.people.items()]
        self.helper = FormHelper()
        self.helper.form_tag = False

    def clean(self):
        cleaned = super().clean()
        candidate = self.people.get(cleaned.get('person'))
        if candidate:
            cleaned['person'] = candidate['person']
            if candidate['cautions'] and not cleaned.get('reason'):
                self.add_error('reason', ' '.join(caution.text for caution in candidate['cautions'])
                               + ' Say why to go ahead.')
        return cleaned


class SignupForm(forms.ModelForm):
    """ "I'm coming": which parts of the event, and a note for its leads."""

    class Meta:
        model = CrewSignup
        fields = ('occurrences', 'note')
        widgets = {'occurrences': forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        parts = self.instance.event.occurrences.all()
        if parts:
            self.fields['occurrences'].queryset = parts
            self.fields['occurrences'].label = "Which parts?"
            self.fields['occurrences'].help_text = "Tick none if you aren't sure yet."
        else:
            del self.fields['occurrences']
        self.fields['note'].label = "Anything the crew chiefs should know?"
        self.fields['note'].required = False
        self.helper = FormHelper()
        self.helper.form_tag = False


class RequestsForm(forms.Form):
    """What the client needs from each booked service: a box for each of its questions (``ServicePrompt``), and one for
    anything else. A retired question stays while it has an answer."""

    def __init__(self, *args, services, **kwargs):
        super().__init__(*args, **kwargs)
        self.services = {'service_%d' % booked.pk: booked for booked in services}
        self.prompts = {}
        layout = []
        for name, booked in self.services.items():
            answers = {answer.prompt_id: answer.text for answer in booked.answers.all()}
            boxes = []
            for prompt in booked.service.prompts.all():
                if prompt.active or prompt.pk in answers:
                    box = 'answer_%d_%d' % (booked.pk, prompt.pk)
                    self.prompts[box] = (booked, prompt)
                    self.fields[box] = forms.CharField(label=prompt.question, initial=answers.get(prompt.pk, ''),
                                                       required=False, max_length=255)
                    boxes.append(box)
            self.fields[name] = forms.CharField(label="Anything else" if boxes else "Notes", initial=booked.detail,
                                                required=False, widget=forms.Textarea(attrs={'rows': 3}))
            layout += [HTML('<h2 class="lnl-section-title mt-4">{{ form.services.%s.service }}</h2>'
                            '<p class="text-body-secondary">{{ form.services.%s.service.help_desc|default:"" }}</p>' % (
                                name, name)), *boxes, name]
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(*layout)

    def save(self):
        for name in self.changed_data:
            if name in self.services:
                booked = self.services[name]
                booked.detail = self.cleaned_data[name]
                booked.save()
            else:
                booked, prompt = self.prompts[name]
                if self.cleaned_data[name]:
                    ServiceAnswer.objects.update_or_create(line=booked, prompt=prompt,
                                                           defaults={'text': self.cleaned_data[name]})
                else:
                    ServiceAnswer.objects.filter(line=booked, prompt=prompt).delete()


class CopyForm(forms.Form):
    """When a copy of an event or a group is, what comes along, and whether to repeat it (``events/copying.py``)."""
    name = forms.CharField(max_length=128)
    date = forms.DateField(label="Starts on", help_text="Everything moves by the same number of days. It begins at the "
                           "same weekday next year.", widget=forms.DateInput(attrs={'type': 'date'}))
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True).select_related('building'), label="Place",
        group_by_field="building", group_label=lambda group: group.name)
    starts_as = forms.ChoiceField(label="Status")
    rescheduled = forms.BooleanField(required=False, initial=True, label="It replaces this cancelled event",
                                     help_text="Each links to the other.")
    times = forms.BooleanField(required=False, initial=True, label="Times",
                               help_text="Without them, the copy has a date and \"time not known yet\".")
    occurrences = forms.BooleanField(required=False, initial=True, label="Schedule", help_text="Setup, strike and its other "
                                     "parts. Needs the times.")
    places = forms.BooleanField(required=False, initial=True, label="Rain plan and other places")
    lines = forms.BooleanField(required=False, initial=True, label="What's booked",
                               help_text="Services, extras, rentals and charges, at today's price list.")
    positions = forms.ChoiceField(label="Positions", initial='open', choices=(
        ('', "Don't copy them"), ('open', 'As open positions'), ('people', 'With the people in them')), required=False)
    files = forms.BooleanField(required=False, label="Files, patch and pull list")
    notes = forms.BooleanField(required=False, initial=True, label="Internal notes")
    repeat = forms.TypedChoiceField(coerce=int, empty_value=0, required=False, choices=(
        (0, "Just once"), (7, "Every week"), (14, "Every two weeks")), label="Repeat")
    count = forms.IntegerField(required=False, min_value=2, max_value=30, label="How many",
                               help_text="For a series, such as a term's movies or weekly trainings.")

    def __init__(self, *args, about, user, first, **kwargs):
        super().__init__(*args, **kwargs)
        event = about if isinstance(about, BaseEvent) else None
        self.first = first
        self.fields['name'].initial = str(about)
        self.fields['date'].initial = first + datetime.timedelta(weeks=52) if first else None
        choices = [(state.value, state.label) for state in (State.REQUESTED, State.EXPECTED)]
        if user.has_perm('events.approve_event'):
            choices.append((State.CONFIRMED.value, State.CONFIRMED.label))
        self.fields['starts_as'].choices = choices
        if event is None:
            for name in ('location', 'rescheduled', 'repeat', 'count'):
                del self.fields[name]
        else:
            self.fields['location'].queryset = (
                self.fields['location'].queryset | Location.objects.filter(pk=event.location_id)).distinct()
            self.fields['location'].initial = event.location_id
            if event.state != State.CANCELLED:
                del self.fields['rescheduled']
        if not user.has_perm('events.assign_positions'):
            del self.fields['positions']
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('repeat') and not cleaned.get('count') and 'count' not in self.errors:
            self.add_error('count', "Say how many there are.")
        return cleaned

    @property
    def days(self):
        return (self.cleaned_data['date'] - self.first).days

    def what(self):
        from events.copying import What
        data = self.cleaned_data
        return What(starts_as=data['starts_as'], positions=data.get('positions', ''), **{
            name: data[name] for name in ('times', 'occurrences', 'places', 'lines', 'files', 'notes')})


class SendDocumentForm(forms.Form):
    """Who an estimate or a quote goes to, and what the email says. With nobody picked it is only kept."""
    to = forms.MultipleChoiceField(widget=forms.CheckboxSelectMultiple, required=False, label="Email it to")
    others = forms.CharField(required=False, label="Other addresses", help_text="Separate them with commas. With nobody "
                             "picked, it is kept for you to download and hand over.")
    message = forms.CharField(widget=forms.Textarea(attrs={'rows': 7}), required=False)
    reason = forms.CharField(required=False, label="Reason", help_text="Kept in the event's history.")

    def __init__(self, *args, about, kind, recipients, reason_required=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['to'].choices = [(address, '%s (%s)' % (address, who)) for address, who in recipients]
        self.fields['to'].initial = [address for address, _ in recipients]
        if not recipients:
            del self.fields['to']
        self.fields['message'].initial = (
            'Hello,\n\nAttached is our %s for %s.%s\n\nWPI Lens and Lights' % (
                kind, about, ' Reply to this email to accept it, or if anything needs to change.' if kind == 'quote'
                else ' You can attach it to a funding request. Reply to this email with any questions.'))
        if reason_required:
            self.fields['reason'].required = True
        else:
            del self.fields['reason']
        self.helper = FormHelper()
        self.helper.form_tag = False

    def clean_others(self):
        self.more = [address.strip() for address in self.cleaned_data['others'].replace(';', ',').split(',')
                     if address.strip()]
        for address in self.more:
            validate_email(address)
        return self.cleaned_data['others']

    @property
    def addresses(self):
        return list(dict.fromkeys([*self.cleaned_data.get('to', []), *self.more]))


class AcceptQuoteForm(forms.Form):
    """Who said yes to a quote, and anything they added."""
    who = forms.CharField(max_length=128, label="Who accepted it?")
    note = forms.CharField(max_length=255, required=False, label="What they said",
                           help_text="For example \"by email, if we can start at 6\".")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False


class RepriceForm(forms.Form):
    """Why an event is being priced again."""
    reason = forms.CharField(max_length=255, help_text="Kept in the event's history.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False


class AttachmentForm(forms.ModelForm):
    """One file on an event, or a link to one, tagged with the event's services it is for. With ``categories``, it has to be
    for a service in one of those."""

    def __init__(self, event, categories=None, *args, **kwargs):
        self.event = event
        super(AttachmentForm, self).__init__(*args, **kwargs)
        self.fields['type'].queryset = FileType.objects.filter(Q(active=True) | Q(pk=self.instance.type_id))
        self.fields['for_service'].queryset = get_qs_from_event(event)
        if categories is not None:
            self.fields['for_service'].queryset = get_qs_from_event(event).filter(category__in=categories)
            self.fields['for_service'].required = True

    def save(self, commit=True):
        obj = super(AttachmentForm, self).save(commit=False)
        obj.event = self.event
        if commit:
            obj.save()
            self.save_m2m()
        return obj

    class Meta:
        model = EventAttachment
        fields = ('type', 'for_service', 'attachment', 'link', 'note')


class ManyFilesInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class ManyPhotosField(forms.ImageField):
    """Several pictures at once. Each is checked to be one."""
    widget = ManyFilesInput

    def clean(self, data, initial=None):
        one = super().clean
        return [one(each, initial) for each in data] if isinstance(data, (list, tuple)) and data else [one(data, initial)]


class PhotosForm(forms.Form):
    """Photos of an event, from anyone who was there."""
    photos = ManyPhotosField(help_text="You can pick several.")
    note = forms.CharField(max_length=255, required=False, label="What they show")
    may_market = forms.BooleanField(required=False, label="These may be used for marketing",
                                    help_text="On LNL's website and social media. Only tick it if everyone in them is "
                                              "fine with that.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False


class RentalForm(forms.ModelForm):
    """One rental row. A vendor that is no longer used stays on the rentals that have it."""

    class Meta:
        model = Rental
        fields = ('name', 'cost', 'quantity', 'rental_fee_applied', 'vendor')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['vendor'].queryset = Vendor.objects.filter(Q(active=True) | Q(pk=self.instance.vendor_id))


class ExtraForm(forms.ModelForm):
    """One extra row in the extras formset. A 2019 event with a price list offers only that list's extras."""

    def __init__(self, event, *args, **kwargs):
        self.event = event
        super(ExtraForm, self).__init__(*args, **kwargs)

        if isinstance(self.event, Event2019):
            pricelist = None
            if not self.event:
                try:
                    pricelist = Pricelist.objects.get(is_default_pricelist=True)
                except (Pricelist.DoesNotExist, Pricelist.MultipleObjectsReturned):
                    pricelist = Pricelist.objects.last()
            elif self.event and self.event.pricelist:
                pricelist = self.event.pricelist

            if pricelist:
                self.fields['extra'].queryset = pricelist.extras.all()

    class Meta:
        model = ExtraInstance
        fields = ('extra', 'quant')

    extra = GroupedModelChoiceField(
        queryset=Extra.objects.filter(disappear=False),
        group_by_field="category",
        group_label=lambda group: group.name,
    )


class ServiceInstanceForm(forms.ModelForm):
    """One service row on a 2019 event, with the client's notes for it. Offers the event's price list's services;
    with no event yet, the default price list's (or the newest list's, if no single default exists)."""

    def __init__(self, event, *args, **kwargs):
        self.event = event
        super(ServiceInstanceForm, self).__init__(*args, **kwargs)

        pricelist = None
        if not self.event:
            try:
                pricelist = Pricelist.objects.get(is_default_pricelist=True)
            except (Pricelist.DoesNotExist, Pricelist.MultipleObjectsReturned):
                pricelist = Pricelist.objects.last()
        elif self.event and self.event.pricelist:
            pricelist = self.event.pricelist

        if pricelist:
            self.fields['service'].queryset = pricelist.services.all()

    def save(self, commit=True):
        obj = super(ServiceInstanceForm, self).save(commit=False)
        obj.event = self.event
        if commit:
            obj.save()
        return obj

    class Meta:
        model = ServiceInstance
        fields = ('service', 'detail')
        widgets = {
            'detail': EasyMDEEditor(attrs={"show_preview":False}),
        }

    service = ModelChoiceField(queryset=Service.objects.filter(enabled_event2019=True))

class EventOccurrenceForm(forms.ModelForm):
    """One part of a multi-part event: name, start, end, and whether it shows on calendars."""

    class Meta:
        model = EventOccurrence
        fields = ('name', 'start', 'end', 'location', 'display_on_cal')

    start = forms.SplitDateTimeField()
    end = forms.SplitDateTimeField()
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(Q(show_in_wo_form=True) | Q(setup_only=True)).select_related('building'),
        required=False, group_by_field="building", group_label=lambda group: group.name)


class WorkorderRepeatForm(forms.ModelForm):
    """A 2012 workorder copied from an earlier one. Unused."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.layout = Layout(
            Field('location'),
            Field('event_name'),
            TabHolder(
                Tab(
                    "Main information",
                    Field('description', label="Description (optional)", css_class="col-md-6"),
                    Field('datetime_setup_complete', label="Setup finish", css_class="dtp"),
                    Field('datetime_start', label="Event start", css_class="dtp"),
                    Field('datetime_end', label="Event end", css_class="dtp"),
                ),
                Tab(
                    "Lighting",
                    InlineRadios('lighting', title="Lighting", empty_label=None),
                    Field('lighting_reqs', css_class="col-md-8"),
                ),
                Tab(
                    "Sound",
                    InlineRadios('sound', title="Sound"),
                    Field('sound_reqs', css_class="col-md-8"),
                ),
                Tab(
                    "Projection",
                    InlineRadios('projection', title="Projection"),
                    Field('proj_reqs', css_class="col-md-8"),
                ),
                Tab(
                    "Additional information",
                    InlineCheckboxes('otherservices'),
                    Field('otherservice_reqs', css_class="col-md-8")
                ),
            ),
            FormActions(
                Submit('save', 'Repeat event'),
            ),
        )
        super(WorkorderRepeatForm, self).__init__(*args, **kwargs)

    datetime_setup_complete = forms.SplitDateTimeField(label="Setup completed by", required=True)
    datetime_start = forms.SplitDateTimeField(label="Event starts")
    datetime_end = forms.SplitDateTimeField(label="Event ends")
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True),
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    lighting = forms.ModelChoiceField(
        empty_label=None,
        queryset=Lighting.objects.all(),
        widget=forms.RadioSelect(attrs={'class': 'radio itt'}),
        required=False
    )
    sound = forms.ModelChoiceField(
        empty_label=None,
        queryset=Sound.objects.all(),
        widget=forms.RadioSelect(attrs={'class': 'radio itt'}),
        required=False
    )
    projection = forms.ModelChoiceField(
        empty_label=None,
        queryset=Projection.objects.all(),
        widget=forms.RadioSelect(attrs={'class': 'radio itt'}),
        required=False
    )
    otherservices = forms.ModelMultipleChoiceField(
        queryset=Service.objects.filter(category__name__in=["Misc", "Power"]),
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'checkbox'}),
        required=False
    )

    class Meta:
        model = Event
        fields = ['location', 'event_name', 'description', 'datetime_start', 'datetime_end', 'datetime_setup_complete',
                  'lighting', 'lighting_reqs', 'sound', 'sound_reqs', 'projection', 'proj_reqs', 'otherservices',
                  'otherservice_reqs']

    def clean(self):
        """Times must be in order and in the future, and at least one service must be picked."""
        cleaned_data = super(WorkorderRepeatForm, self).clean()

        setup_complete = cleaned_data.get("datetime_setup_complete")
        event_start = cleaned_data.get("datetime_start")
        event_end = cleaned_data.get("datetime_end")

        if not setup_complete or not event_start or not event_end:
            raise ValidationError('Please enter in a valid time in each field')
        if event_start > event_end:
            raise ValidationError('You cannot start after you finish')
        if setup_complete > event_start:
            raise ValidationError('You cannot setup after you finish')
        if setup_complete < datetime.datetime.now(datetime.timezone.utc):
            raise ValidationError('Stop trying to time travel')

        lighting = cleaned_data.get("lighting", None)
        sound = cleaned_data.get("sound", None)
        projection = cleaned_data.get("projection", None)
        otherservices = cleaned_data.get("otherservices", None)

        if not (lighting or sound or projection or not otherservices):
            raise ValidationError(
                'Please select at least one service, %s %s %s %s' % (lighting, sound, projection, otherservices))

        return cleaned_data


class SurveyForm(forms.Form):
    """The client's post-event survey: one field for each question asked about the event (``events/surveys.py``)."""

    def __init__(self, questions, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.questions = {'question_%d' % question.pk: question for question in questions}
        layout = []
        for index, (name, question) in enumerate(self.questions.items()):
            if question.is_rating:
                field = forms.TypedChoiceField(choices=question.options, coerce=int, widget=SurveyCustomRadioSelect)
            elif question.type == question.Type.CHOICE:
                field = forms.ChoiceField(choices=[('', 'Please select...'), *question.options], required=False)
            else:
                field = forms.CharField(widget=forms.Textarea(attrs={'rows': 4}), required=False)
            field.label = question.text
            self.fields[name] = field
            layout.append(Div(name, css_class='striped' if index % 2 == 0 else ''))
        self.helper = FormHelper()
        self.helper.form_class = "custom-survey-form"
        self.helper.layout = Layout(*layout, FormActions(Submit('save', 'Submit')))

    def save(self, event, person):
        with transaction.atomic():
            response = SurveyResponse.objects.create(event=event, person=person)
            SurveyAnswer.objects.bulk_create(
                SurveyAnswer(response=response, question=question, score=answer if question.is_rating else None,
                             text='' if question.is_rating else answer)
                for name, question in self.questions.items()
                for answer in [self.cleaned_data[name]] if answer not in ('', None))
        return response


class OfficeHoursForm(forms.ModelForm):
    """One office hours slot. The places offered are the setup-only locations (LNL's own rooms)."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.form_show_labels = False
        self.helper.layout = Layout(
            Field('day'),
            Field('location'),
            Field('hour_start'),
            Field('hour_end'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(OfficeHoursForm, self).__init__(*args, **kwargs)
        self.fields['location'].queryset = Location.objects.filter(setup_only=True)

    class Meta:
        model = OfficeHour
        fields = ('day', 'location', 'hour_start', 'hour_end')


class CrewCheckinForm(forms.Form):
    """Pick the event to check in to, from the events on now. With one, it is already picked."""

    def __init__(self, *args, events, title, **kwargs):
        super(CrewCheckinForm, self).__init__(*args, **kwargs)
        options = [(str(event.pk), event.event_name) for event in events]
        self.fields['event'] = forms.ChoiceField(choices=options, label="Select event", widget=forms.RadioSelect,
                                                 initial=options[0][0] if len(options) == 1 else None)
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            HTML('<h2 class="h3 mb-3">' + title + '</h2>'),
            Field('event'),
            FormActions(Submit('save', 'Check in' if title == 'Check in' else 'Open', css_class='w-100')))


class CrewCheckoutForm(forms.Form):
    """Check-out, step one: when you came and when you left. A check-out in the future is refused."""
    checkin = forms.SplitDateTimeField(required=True, label="Came")
    checkout = forms.SplitDateTimeField(required=True, label="Left")

    def __init__(self, *args, **kwargs):
        super(CrewCheckoutForm, self).__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            HTML('<h2 class="h3 mb-3">Does this look correct?</h2>'),
            Field('checkin', css_class="mb-2"),
            Field('checkout', css_class="mb-2"),
            FormActions(Submit('save', 'Next', css_class='w-100')))

    def clean(self):
        cleaned_data = super(CrewCheckoutForm, self).clean()
        came, left = cleaned_data.get('checkin'), cleaned_data.get('checkout')
        if left and left > timezone.now():
            raise ValidationError('Ha, nice try. Unless you\'ve figured out time travel, you cannot submit a '
                                  'checkout time in the future.')
        if came and left and left < came:
            raise ValidationError("You can't have left before you came.")
        return cleaned_data


class CheckoutHoursForm(forms.Form):
    """Check-out, step two: what the time went on, one box for each category and one for General. They have to add up to
    the time between coming and leaving. ``split`` fills them in."""

    def __init__(self, *args, categories, total_hrs, split=None, **kwargs):
        super(CheckoutHoursForm, self).__init__(*args, **kwargs)
        self.total_hrs = total_hrs
        self.categories = {'hours_%d' % category.pk: category for category in categories}
        self.categories['hours_general'] = None
        split = split or {}
        for name, category in self.categories.items():
            self.fields[name] = forms.DecimalField(
                label=category.name if category else 'General', required=False, min_value=0, decimal_places=2,
                initial=split.get(category.pk) if category else None,
                widget=forms.NumberInput(attrs={'step': '0.25', 'inputmode': 'decimal'}))
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            HTML('<h2 class="h3">What did you work on?</h2>'
                 '<p>You were here for <strong>%s hours</strong>. Split them between what you helped with. General is '
                 'for anything else.</p>' % format(total_hrs.normalize(), 'f')),
            *self.categories,
            FormActions(Submit('save', 'Check out', css_class='w-100')),
            HTML('<p class="mt-3 text-center"><a href="?again=1">Change the times</a></p>'))

    def split(self):
        """``{category or None: hours}`` for what was filled in."""
        return {category: self.cleaned_data[name] for name, category in self.categories.items()
                if self.cleaned_data.get(name)}

    def clean(self):
        cleaned_data = super(CheckoutHoursForm, self).clean()
        if not self.errors and sum(self.split().values()) != self.total_hrs:
            raise ValidationError('These have to add up to %s hours.' % format(self.total_hrs.normalize(), 'f'))
        return cleaned_data


class BulkCheckinForm(forms.Form):
    """The ID swipe box for checking crew in and out at the door, with the result of the last swipe above it. The
    box is a password field so the ID number isn't shown on screen."""
    secure_widget = forms.PasswordInput(attrs={'autofocus': 'autofocus'})
    id = forms.IntegerField(required=True, label="Scan / swipe student ID", widget=secure_widget)

    def __init__(self, *args, **kwargs):
        result = kwargs.pop('result')
        # Names are people's own words, so the page escapes them rather than building them into a template
        self.event_name, self.user_name = kwargs.pop('event'), kwargs.pop('user_name')
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal col-md-8 m-auto"
        self.helper.form_method = 'post'
        self.helper.form_action = ""
        output = HTML("")
        if result == 'checkin-success':
            output = HTML("<div class='alert alert-success w-75 m-auto'>Welcome {{ form.user_name }}</div>")
        elif result == 'checkin-fail':
            output = HTML("<div class='alert alert-danger w-75 m-auto'>Checkin Failed - User is checked into "
                          "another event</div>")
        elif result == 'not-involved':
            output = HTML("<div class='alert alert-warning w-100 m-auto'>Checkin Failed - Only the people working on "
                          "this event can check in to it. A crew chief can add their hours afterwards.</div>")
        elif result == 'checkout-success':
            output = HTML("<div class='alert alert-success w-75 m-auto'>Bye. Thanks for your help!</div>")
        elif result == 'fail':
            output = HTML("<div class='alert alert-danger w-75 m-auto'>Invalid ID</div>")
        elif result:
            output = HTML("<div class='alert w-75 m-auto' style='background-color: black; color: white'>"
                          "An unknown error occurred.</div>")
        self.helper.layout = Layout(
            HTML('<h2 class="h6"><strong>Event:</strong> {{ form.event_name }}</h2><br>'),
            Field('id'),
            FormActions(
                Submit('save', 'Enter', css_class="d-none")
            ),
            Div(output, css_class="mt-4 text-center")
        )
        super(BulkCheckinForm, self).__init__(*args, **kwargs)


# Old workorder wizard text. Unused.
SERVICE_INFO_HELP_TEXT = """
Note: Any riders or documentation provided to you from the artist/performer which may help LNL
determine the technical needs of your event may be attached to this request once it is submitted by
going to your LNL account and selecting "Previous Workorders".
"""
