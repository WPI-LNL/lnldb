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
from crispy_forms.layout import (HTML, Div, Row, Column, Field, Hidden, Layout, Submit)
from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db.models import Model, Q
from django.forms import ModelChoiceField, ModelMultipleChoiceField, ModelForm, SelectDateWidget, TextInput
from django.utils import timezone
from easymde.widgets import EasyMDEEditor

from data.forms import DynamicFieldContainer, FieldAccessForm, FieldAccessLevel
from events.fields import GroupedModelChoiceField
from events.models import (BaseEvent,
                           Category, CCReport, Event, Event2019, EventAttachment, EventCCInstance, EventKind, EventLocation,
                           EventSubtype, Extra,
                           ExtraInstance, Hours, Lighting, Location, LocationRole, Organization, OrganizationTransfer,
                           OrgBillingVerificationEvent, Projection, Service, ServiceInstance,
                           Sound, StatusChange, PostEventSurvey, OfficeHour, Fee, Discount, EventOccurrence, Pricelist)
from events.states import State
from events.visibility import Visibility
from events.widgets import ValueSelectField
from helpers.form_text import markdown_at_msgs
from helpers.util import curry_class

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
        exclude = ('submitted_by', 'submitted_ip', 'approved', 'crew', 'crew_chief',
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


class CrewChiefAssign(forms.ModelForm):
    """The crew chief list of a 2012 event. Unused: chiefs are ``EventCCInstance`` rows now (``CCIForm``)."""
    crew_chief = make_ajax_field(Event, 'crew_chief', 'Members', plugin_options={'minLength': 3})

    class Meta:
        model = Event
        fields = ("crew_chief",)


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
        tabs = (
            Tab(
                'Name and location',
                'event_name',
                DynamicFieldContainer('kind', 'subtype', 'visibility'),
                DynamicFieldContainer('starts_as'),
                'location',
                'lnl_contact',
                'pricelist',
                'applied_fees',
                'applied_discounts',
                'is_sga_funded',
                DynamicFieldContainer('lnl_own'),
                'reference_code',
                Field('description'),
                DynamicFieldContainer('internal_notes'),
                HTML('<div style="width: 50%">'),
                'max_crew',
                'cancelled_reason',
                HTML('</div>'),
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
                    'lighting_reqs', 'sound_reqs', 'proj_reqs', 'otherservice_reqs', 'max_crew')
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
                  'datetime_end', 'time_unknown', 'lnl_own', 'kind', 'subtype', 'visibility',
                  'entered_into_workday', 'send_survey', 'max_crew','cancelled_reason',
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
    max_crew = forms.IntegerField(label="Maximum crew", help_text="Include this to enforce an occupancy limit",
                                  required=False)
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


class InternalReportForm(FieldAccessForm):
    """A crew chief report. People with ``events.add_event_report`` can write one for any chief; everyone else
    writes their own."""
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
        if 'crew_chief' in self.fields and not self.fields['crew_chief'].initial:
            self.fields['crew_chief'].initial = self.user.pk

    def save(self, commit=True):
        obj = super(InternalReportForm, self).save(commit=False)
        if 'crew_chief' not in self.cleaned_data:
            self.instance.crew_chief = self.user  # FieldAccessForm keeps the person filling it in as self.user
        obj.event = self.event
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
    def __init__(self, event, *args, **kwargs):
        self.event = event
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
        if self.event.hours.filter(same, user=user).exclude(pk=self.instance.pk).exists():
            raise ValidationError("User already has hours for this category/service. Edit those instead")

    def save(self, commit=True):
        obj = super(MKHoursForm, self).save(commit=False)
        if obj.category is None and obj.service is not None:
            obj.category = obj.service.category
        obj.event = self.event
        if commit:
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


class CCIForm(forms.ModelForm):
    """One crew chief row in the crew chief formset: who, for which service (2012) or category (2019), and, if the
    chief has their own, where and when setup starts. Both can stay empty: setup is planned as an occurrence named
    "Setup"."""
    def __init__(self, event, *args, **kwargs):
        self.event = event
        self.helper = FormHelper()
        self.helper.form_class = "lnl-form-inline"
        self.helper.template = 'bootstrap/table_inline_formset.html'
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Field('crew_chief', placeholder="Crew Chief", title=""),
            Field('service' if isinstance(event, Event) else 'category'),
            Field('setup_location'),
            Field('setup_start', css_class="dtp"),
            HTML('<hr>'),
        )
        super(CCIForm, self).__init__(*args, **kwargs)

        self.fields['service'].queryset = get_qs_from_event(event)
        if isinstance(event, Event2019):
            self.fields['category'].queryset = Category.objects.filter(
                pk__in=event.serviceinstance_set.values_list('service__category', flat=True))

    def clean(self):
        cleaned_data = super(CCIForm, self).clean()
        if cleaned_data.get('category') is None and cleaned_data.get('service') is None:
            self.add_error('category', 'category/service is a required field')
            self.add_error('service', 'category/service is a required field')
        return cleaned_data

    def save(self, commit=True):
        obj = super(CCIForm, self).save(commit=False)
        try:
            obj.category
        except Category.DoesNotExist:
            try:
                obj.category = obj.service.category
            except Service.DoesNotExist:
                pass
        obj.event = self.event
        if commit:
            obj.save()
        return obj

    class Meta:
        model = EventCCInstance
        fields = ('category', 'crew_chief', 'service', 'setup_location', 'setup_start')

    crew_chief = AutoCompleteSelectField('Members', required=True)
    setup_start = forms.SplitDateTimeField(required=False)
    setup_location = GroupedModelChoiceField(
        required=False,
        queryset=Location.objects.filter(setup_only=True).select_related('building'),
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    category = ModelChoiceField(queryset=Category.objects.all(), required=False)
    service = ModelChoiceField(queryset=Service.objects.all(), required=False)  # narrowed to the event's in __init__


class AttachmentForm(forms.ModelForm):
    """One attachment row in the attachments formset, tagged with the event's services it is for."""

    def __init__(self, event, externally_uploaded=False, *args, **kwargs):
        self.event = event
        self.helper = FormHelper()
        self.helper.form_class = "lnl-form-inline"
        self.helper.template = 'bootstrap/table_inline_formset.html'
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Field('for_service'),
            Field('attachment'),
            Field('note', size="2"),
            Hidden('externally_uploaded', externally_uploaded),
            HTML('<hr>'),
        )
        super(AttachmentForm, self).__init__(*args, **kwargs)

        self.fields['for_service'].queryset = get_qs_from_event(event)

    def save(self, commit=True):
        obj = super(AttachmentForm, self).save(commit=False)
        obj.event = self.event
        if commit:
            obj.save()
            self.save_m2m()
        return obj

    class Meta:
        model = EventAttachment
        fields = ('for_service', 'attachment', 'note')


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
        fields = ('name', 'start', 'end', 'display_on_cal')

    start = forms.SplitDateTimeField()
    end = forms.SplitDateTimeField()


# Views build the crew chief formset themselves:
# CrewChiefFS = inlineformset_factory(Event, EventCCInstance, extra=3, exclude=[])
# CrewChiefFS.form = curry_class(CCIForm, event=event)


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


class PostEventSurveyForm(forms.ModelForm):
    """The client's post-event survey. Labels and choices come from ``PostEventSurvey``'s fields; the workorder
    questions stay hidden until the client says they used the website."""

    def __init__(self, event, *args, **kwargs):
        self.event = event
        self.helper = FormHelper()
        self.helper.form_class = "custom-survey-form"
        self.helper.layout = Layout(
            Div(
                Div(
                    HTML('<div class="striped">'),
                    'services_quality',
                    HTML('</div>'),
                    'lighting_quality',
                    HTML('<div class="striped">'),
                    'sound_quality',
                    HTML('</div>'),
                    HTML(
                        '<div class="row" style="padding-top: 1%; padding-bottom: 1%; padding-left: 1%">'
                        '<div class="col-md-4">'
                    ),
                    'work_order_method',
                    HTML('</div></div>'),
                    HTML('<div style="border-bottom: 2px solid gray; padding-bottom: 1%; margin: 0"></div>'),
                    HTML('<div id="workorder" style="display: none"><div class="striped">'),
                    'work_order_experience',
                    HTML('</div>'),
                    'work_order_ease',
                    HTML('<div class="striped" style="padding-bottom: 1%; margin-bottom: 1%">'),
                    Field('work_order_comments', style='max-width: 75%; margin: 1%;'),
                    HTML('</div></div>'),
                    css_class='col'
                ),
                css_class='row'
            ),
            Div(
                Div(
                    HTML('<br><br><h2>Please rate your level of agreement with the following statements.</h2><br>'),
                    HTML('<div class="striped">'),
                    'communication_responsiveness',
                    HTML('</div>'),
                    'pricelist_ux',
                    HTML('<div class="striped">'),
                    'setup_on_time',
                    HTML('</div>'),
                    'crew_respectfulness',
                    HTML('<div class="striped">'),
                    'price_appropriate',
                    HTML('</div>'),
                    'customer_would_return',
                    HTML('<br>'),
                    css_class='col'
                ),
                css_class='row'
            ),
            Div(
                Div(
                    HTML('<h2>Additional Comments</h2>'),
                    'comments',
                    css_class='col'
                ),
                css_class='row'
            ),
            FormActions(
                Submit('save', 'Submit'),
            ),
        )
        super(PostEventSurveyForm, self).__init__(*args, **kwargs)

    def save(self, commit=True):
        obj = super(PostEventSurveyForm, self).save(commit=False)
        obj.event = self.event
        if commit:
            obj.save()
        return obj

    class Meta:
        model = PostEventSurvey
        fields = ('services_quality', 'lighting_quality', 'sound_quality', 'work_order_method', 'work_order_experience',
                  'work_order_ease', 'work_order_comments', 'communication_responsiveness', 'pricelist_ux',
                  'setup_on_time', 'crew_respectfulness', 'price_appropriate', 'customer_would_return', 'comments')

    services_quality = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('services_quality').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('services_quality').choices,
    )

    lighting_quality = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('lighting_quality').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('lighting_quality').choices,
    )

    sound_quality = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('sound_quality').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('sound_quality').choices,
    )

    work_order_method = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('work_order_method').verbose_name,
        widget=forms.Select,
        choices=PostEventSurvey._meta.get_field('work_order_method').choices,
    )

    work_order_ease = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('work_order_ease').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('work_order_ease').choices,
    )

    work_order_experience = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('work_order_experience').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('work_order_experience').choices,
    )

    communication_responsiveness = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('communication_responsiveness').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('communication_responsiveness').choices,
    )

    pricelist_ux = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('pricelist_ux').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('pricelist_ux').choices,
    )

    setup_on_time = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('setup_on_time').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('setup_on_time').choices,
    )

    crew_respectfulness = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('crew_respectfulness').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('crew_respectfulness').choices,
    )

    price_appropriate = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('price_appropriate').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('price_appropriate').choices,
    )

    customer_would_return = forms.ChoiceField(
        label=PostEventSurvey._meta.get_field('customer_would_return').verbose_name,
        widget=SurveyCustomRadioSelect,
        choices=PostEventSurvey._meta.get_field('customer_would_return').choices,
    )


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
    """Pick the event to check in to, from the events on now. Events with a crew limit show the places left."""

    def __init__(self, *args, **kwargs):
        events = kwargs.pop('events')
        title = kwargs.pop('title')
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal col-md-6 m-auto"
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.layout = Layout(
            HTML('<h2 class="h3">' + title + '</h2><br>'),
            Field('event'),
            HTML('<hr>'),
            FormActions(
                Submit('save', 'Submit')
            )
        )
        super(CrewCheckinForm, self).__init__(*args, **kwargs)

        options = []
        for event in events:
            if event.max_crew:
                options.append(
                    (event.pk, " %s (%i spots remaining)" %
                     (event.event_name, event.max_crew - event.crew_attendance.filter(active=True).count())))
            else:
                options.append((event.pk, " %s" % event.event_name))

        self.fields['event'] = forms.ChoiceField(choices=options, label="Select event", widget=forms.RadioSelect)


class CrewCheckoutForm(forms.Form):
    """Check-out, step one: confirm the check-in and check-out times. A check-out in the future is refused."""
    checkin = forms.SplitDateTimeField(required=True, label="Verify checkin time")
    checkout = forms.SplitDateTimeField(required=True, label="Confirm checkout time")

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal container"
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.layout = Layout(
            HTML('<br><h2 class="h3">Does this look correct?</h2><p>Review the checkin and checkout times listed '
                 'below and verify that they are accurate. Once you submit, you will not be able to edit this '
                 'information.<br><br></p>'),
            Field('checkin', css_class="control mb-2"),
            Field('checkout', css_class="control mb-2"),
            FormActions(
                Submit('save', 'Confirm')
            )
        )
        super(CrewCheckoutForm, self).__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super(CrewCheckoutForm, self).clean()
        if cleaned_data['checkout'] > timezone.now():
            raise ValidationError('Ha, nice try. Unless you\'ve figured out time travel, you cannot submit a '
                                  'checkout time in the future.')


class CheckoutHoursForm(forms.Form):
    """Check-out, step two: split the hours worked across the event's service categories (one ``hours_<category>``
    field each). Optional, but if any are filled in they must add up to the total."""
    disabled_widget = forms.NumberInput(attrs={'readonly': True, 'step': 0.25})
    total = forms.DecimalField(label="Total", decimal_places=2, widget=disabled_widget, required=False)

    def __init__(self, *args, **kwargs):
        categories = kwargs.pop('categories')
        self.total_hrs = kwargs.pop('total_hrs')
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal container"
        self.helper.form_method = "post"
        self.helper.form_action = ""
        hour_set = Row(css_class="justify-between")
        self.helper.layout = Layout(
            HTML('<br><h2 class="h3">Submit Hours</h2><p>If you\'d like to log the hours you have worked, please '
                 'indicate which services you helped provide.<br><br></p>'),
            hour_set,
            HTML('<hr>'),
            FormActions(
                Submit('save', 'Submit')
            )
        )
        super(CheckoutHoursForm, self).__init__(*args, **kwargs)

        self.fields['total'].initial = self.total_hrs
        for category in categories:
            self.fields['hours_%s' % category.name] = forms.DecimalField(label=category.name, required=False,
                                                                         min_value=0)
            hour_set.fields.append(Column('hours_%s' % category.name, css_class="mx-2"))
        hour_set.fields.append(Column('total', css_class="mx-2"))

    def clean(self):
        cleaned_data = super(CheckoutHoursForm, self).clean()
        hour_fields = []
        for field in self.fields:
            if "hour" in field:
                hour_fields.append(field)
        total = 0
        for field in hour_fields:
            if cleaned_data[field]:
                total += self.cleaned_data[field]
        if total != self.total_hrs and total > 0:
            raise ValidationError('Hour totals do not match')


class BulkCheckinForm(forms.Form):
    """The ID swipe box for checking crew in and out at the door, with the result of the last swipe above it. The
    box is a password field so the ID number isn't shown on screen."""
    secure_widget = forms.PasswordInput(attrs={'autofocus': 'autofocus'})
    id = forms.IntegerField(required=True, label="Scan / swipe student ID", widget=secure_widget)

    def __init__(self, *args, **kwargs):
        event = kwargs.pop('event')
        result = kwargs.pop('result')
        user_name = kwargs.pop('user_name')
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal col-md-8 m-auto"
        self.helper.form_method = 'post'
        self.helper.form_action = ""
        output = HTML("")
        if result == 'checkin-success':
            output = HTML("<div class='alert alert-success w-75 m-auto'>Welcome " + user_name + "</div>")
        elif result == 'checkin-fail':
            output = HTML("<div class='alert alert-danger w-75 m-auto'>Checkin Failed - User is checked into "
                          "another event</div>")
        elif result == 'checkin-limit':
            output = HTML("<div class='alert alert-warning w-100 m-auto'>Checkin Failed - This event has reached its "
                          "crew member or occupancy limit</div>")
        elif result == 'checkout-success':
            output = HTML("<div class='alert alert-success w-75 m-auto'>Bye. Thanks for your help!</div>")
        elif result == 'fail':
            output = HTML("<div class='alert alert-danger w-75 m-auto'>Invalid ID</div>")
        elif result:
            output = HTML("<div class='alert w-75 m-auto' style='background-color: black; color: white'>"
                          "An unknown error occurred.</div>")
        self.helper.layout = Layout(
            HTML('<h2 class="h6"><strong>Event:</strong> ' + event + '</h2><br>'),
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
