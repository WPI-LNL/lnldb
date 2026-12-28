"""
Adding, editing and duplicating an event, its programs and groups, and its places. ``InternalEventForm`` edits a
2012 ``Event`` and ``InternalEventForm2019`` an ``Event2019``.
"""
import datetime

from ajax_select import make_ajax_field
from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Div, Field, Layout, Submit
from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db.models import Q
from django.forms import ModelChoiceField, ModelMultipleChoiceField, TextInput
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from easymde.widgets import EasyMDEEditor

from data.forms import (DynamicFieldContainer, FieldAccessForm, FieldAccessLevel, SavedLinesFirst, Section,
                        SplitDateTimeField)
from data.since_opened import LineSinceOpened, SinceOpened
from events.fields import GroupedModelChoiceField
from events.forms.basics import (ask_about_far_days, CustomAutoCompleteSelectMultipleField, keep_place, limit_length,
                                 may_move, Times)
from events.forms.calendars import not_the_last_year
from events.models import (BaseEvent, Discount, Event, Event2019, EventGroup, EventKind, EventLocation, EventSubtype,
                           Fee, Location, LocationRole, Program, Service)
from events.states import State
from events.visibility import Visibility


class CrewAssign(forms.ModelForm):
    """The crew list of a 2012 event."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Field('crew'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super().__init__(*args, **kwargs)

    class Meta:
        model = Event
        fields = ("crew",)

    crew = make_ajax_field(Event, 'crew', 'Members', plugin_options={'minLength': 3})


class ProgramForm(LineSinceOpened, forms.ModelForm):
    """A program: its name, who answers for it, and what pays for it."""
    lnl_contact = AutoCompleteSelectField('Members', required=False, label="LNL contact")
    default_payer = AutoCompleteSelectField('Orgs', required=False, label="Usual payer", show_help_text=False,
                                            help_text='Filled in on new events under the program.')

    class Meta:
        model = Program
        fields = ('name', 'lnl_contact', 'default_payer', 'notes')
        widgets = {'notes': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False


class EventGroupForm(LineSinceOpened, forms.ModelForm):
    """A group: its one payer, and the place its events share."""
    payer = AutoCompleteSelectField('Orgs', required=False, show_help_text=False,
                                    help_text="Pays for every event in the group. A show with another payer goes in "
                                              "another group.")
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True).select_related('building'), required=False,
        group_by_field="building", group_label=lambda group: group.name)
    move_events = forms.BooleanField(required=False, initial=True, label="Move its events too",
                                     help_text="Events still at the group's old location go to the new one.")

    class Meta:
        model = EventGroup
        fields = ('name', 'program', 'payer', 'lnl_own', 'location', 'one_survey', 'notes')
        widgets = {'notes': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_place(self)
        if not self.instance.pk:
            del self.fields['move_events']
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False
        names = [name for name in ('name', 'program', 'payer', 'lnl_own', 'location', 'move_events', 'one_survey', 'notes')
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
        empty_label="Choose a location", group_by_field="building", group_label=lambda group: group.name)

    class Meta:
        model = EventLocation
        fields = ('role', 'location')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_place(self)
        # The main place is the event's own Location box.
        self.fields['role'].queryset = LocationRole.objects.exclude(purpose=LocationRole.Purpose.MAIN)
        self.fields['role'].empty_label = "Choose what for"


class EventLocationFormSet(SavedLinesFirst, forms.BaseInlineFormSet):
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


class KindAndVisibility:
    """The kind, sub-type and visibility boxes on an event form. Choosing a visibility by hand makes it stay when the
    event is confirmed. Changing the kind can change who sees the event (``BaseEvent.follow_kind``), unless an officer chose.
    Someone who may not set these doesn't see them, and nothing about them changes."""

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
        if self.cleaned_data.get('kind'):
            return self.cleaned_data['kind']
        return self.instance.kind if self.instance.kind_id else EventKind.for_purpose(EventKind.Purpose.DEFAULT)

    def clean_visibility(self):
        return self.cleaned_data.get('visibility') or self.instance.visibility

    def clean(self):
        cleaned = super().clean()
        kind, subtype = self.cleaned_data.get('kind'), self.cleaned_data.get('subtype')
        if kind and subtype and subtype.kind_id != kind.pk:
            self.add_error('subtype', "%s isn't a sort of %s." % (subtype, kind))
        elif kind and kind.subtype_required and not subtype and 'subtype' in self.fields \
                and (self.instance.pk is None or kind.pk != self.before[0]):
            film = EventKind.for_purpose(EventKind.Purpose.FILM)
            self.add_error('subtype', "Choose what sort of %s event this is.%s" % (
                kind, " A film shown for members is a %s." % film if film and film != kind else ''))
        return cleaned

    def _post_clean(self):
        super()._post_clean()
        kind, subtype, visibility = self.before
        if self.instance.visibility != visibility:
            self.instance.visibility_by_hand = True
        elif self.instance.pk and (self.instance.kind_id, self.instance.subtype_id) != (kind, subtype):
            self.instance.follow_kind(EventKind.objects.filter(pk=kind).first())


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


class EventAccess(KindAccess):
    """The field rules the 2012 and the 2019 event form share. Each form's ``FieldAccess`` adds the ones that name its
    own fields."""
    internal_notes_write = FieldAccessLevel(
        lambda user, instance: user.has_perm("events.event_view_sensitive", instance),
        enable=('internal_notes',)
    )
    move_end = FieldAccessLevel(may_move, enable=('datetime_end',))
    billing_edit = FieldAccessLevel(
        # Who is billed is for officers, like the price: the site-wide permission, not the event's own people.
        lambda user, instance: user.has_perm('events.edit_event_fund'),
        enable=('billing_org', 'billed_in_bulk')
    )
    change_lnl_contact = FieldAccessLevel(
        lambda user, instance: user.has_perm('events.edit_event_lnl_contact', instance),
        enable=('lnl_contact',)
    )


class InternalEventForm(SinceOpened, KindAndVisibility, FieldAccessForm):
    """The edit form for a 2012 event. Which fields a person can change depends on their permissions on the event
    (``FieldAccess``)."""
    KEEP_OTHERS = True

    def clean(self):
        cleaned = super().clean()
        ask_about_far_days(self, 'datetime_start', 'datetime_end')
        return cleaned

    def __init__(self, request_user, *args, **kwargs):
        super().__init__(request_user, *args, **kwargs)
        keep_place(self)
        if not request_user.has_perm('events.edit_event_text'):
            for name in ('description', 'lighting_reqs', 'sound_reqs', 'proj_reqs', 'otherservice_reqs'):
                limit_length(self.fields[name], getattr(self.instance, name))
        tabs = (
            Section(
                'Name and location',
                'event_name',
                DynamicFieldContainer('kind', 'subtype', 'visibility'),
                'location',
                'lnl_contact',
                Field('description'),
                DynamicFieldContainer('internal_notes'),
                'billed_in_bulk'
            ),
            Section(
                'People',
                'contact',
                'org',
                DynamicFieldContainer('billing_org'),
            ),
            Section(
                'Scheduling',
                Div(
                    Div(Field('datetime_setup_complete'), css_class="padleft"),
                ),
                Div(
                    HTML(
                        '<div class="float-start pushdown"><br />'
                        '<a class="btn btn-outline-secondary" href="#" id="samedate1" title="Copy the date above" '
                        'aria-label="Copy the date above">'
                        '<i class="bi bi-arrows-angle-contract" aria-hidden="true"></i>&nbsp;'
                        '<i class="bi bi-calendar" aria-hidden="true"></i></a></div>'),
                    Div(Field('datetime_start'), css_class="padleft"),
                ),
                Div(
                    HTML(
                        '<div class="float-start pushdown"><br />'
                        '<a class="btn btn-outline-secondary" href="#" id="samedate2" title="Copy the date above" '
                        'aria-label="Copy the date above">'
                        '<i class="bi bi-arrows-angle-contract" aria-hidden="true"></i>&nbsp;'
                        '<i class="bi bi-calendar" aria-hidden="true"></i></a></div>'),
                    Div(Field('datetime_end'), css_class="padleft"),
                ),
            ),
            Section(
                'Lighting',
                'lighting',
                'lighting_reqs'
            ),
            Section(
                'Sound',
                'sound',
                'sound_reqs'
            ),
            Section(
                'Projection',
                'projection',
                'proj_reqs'
            ),
            Section(
                'Other services',
                'otherservices',
                'otherservice_reqs'
            ),
        )
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False
        self.helper.layout = Layout(*tabs)

    class FieldAccess(EventAccess):
        hide_internal_notes = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.event_view_sensitive", instance),
            exclude=('internal_notes',)
        )

        event_times = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_times', instance),
            enable=('datetime_setup_complete',)
        )
        move_start = FieldAccessLevel(lambda user, instance: may_move(user, instance, start=True),
                                      enable=('datetime_start',))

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
            enable=('lighting', 'sound', 'projection', 'otherservices')
        )

        billing_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm('events.view_event_billing', instance),
            exclude=('billing_org', 'billed_in_bulk')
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
        empty_label="Choose a location",
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    kind = ModelChoiceField(queryset=EventKind.objects.all(), required=False, empty_label=None)
    subtype = GroupedModelChoiceField(queryset=EventSubtype.objects.select_related('kind'), group_by_field="kind",
                                      group_label=lambda kind: kind.name, required=False, label="Sub-type")
    visibility = forms.ChoiceField(choices=Visibility.choices, required=False, label="Who can see it",
                                   initial=Visibility.OFFICERS,
                                   help_text="Officers only until it's confirmed, then it opens up by kind. Pick one "
                                             "to keep it.")
    contact = AutoCompleteSelectField('Users', required=False, label="Requester")
    lnl_contact = AutoCompleteSelectField('Members', required=False, label="LNL contact")
    org = CustomAutoCompleteSelectMultipleField('Orgs', required=False, label="Clients")
    billing_org = AutoCompleteSelectField('Orgs', required=False, label="Payer")
    datetime_setup_complete = SplitDateTimeField(
        required=False, label="Setup complete by",
        help_text="Only when the client gave a real deadline. Plan LNL's own setup as an occurrence.")
    datetime_start = SplitDateTimeField(initial=timezone.now, label="Starts")
    datetime_end = SplitDateTimeField(initial=timezone.now, label="Ends")
    otherservices = ModelMultipleChoiceField(queryset=Service.objects.filter(enabled_event2012=True), required=False)


class InternalEventForm2019(SinceOpened, Times, KindAndVisibility, FieldAccessForm):
    """The new and edit form for a 2019 event, used by ``events.views.mkedrm.eventnew``. Services aren't on it: they
    have their own page (``ServicesForm``). The page (``site_tmpl/event_form.html``) draws the fields itself, one section after another as
    ``SECTIONS`` lists them, so the form has no layout of its own.

    Fields open up by permission (``FieldAccess``): the kind, visibility, price list, fees, discounts and SGA-funded for
    officers, times and the 25Live code with ``edit_event_times`` (and see ``may_move``), the payer with ``edit_event_fund``, the Workday flag with the site-wide
    ``bill_event``, the survey switch until the survey is sent, and the cancellation reason once the event is canceled, with the site-wide ``cancel_event`` (whoever sees the internal notes can read it).
    """

    KEEP_OTHERS = True

    # The sections of the page (site_tmpl/event_form.html), in order, and the fields in each. The page draws them; the
    # view counts each section's errors from this, so the list beside the form can say where to look.
    SECTIONS = (
        ('event', "Event", ('event_name', 'kind', 'subtype', 'starts_as', 'group', 'program', 'description',
                            'cancelled_reason')),
        ('when', "When and where", ('datetime_start', 'datetime_end', 'time_unknown', 'datetime_setup_complete',
                                    'location', 'reference_code')),
        ('people', "People", ('contact', 'org', 'lnl_contact')),
        ('billing', "Billing", ('billing_org', 'pricelist', 'applied_fees', 'applied_discounts', 'is_sga_funded',
                                'lnl_own', 'billed_in_bulk', 'entered_into_workday')),
        ('notes', "Visibility and notes", ('visibility', 'send_survey', 'internal_notes')),
    )

    def __init__(self, request_user, *args, **kwargs):
        super().__init__(request_user, *args, **kwargs)
        keep_place(self)
        if not request_user.has_perm('events.edit_event_text'):
            limit_length(self.fields['description'], self.instance.description)
        for name in ('datetime_start', 'datetime_end'):
            if self.fields[name].disabled and self.instance.pk \
                    and request_user.has_perm('events.edit_event_times', self.instance):
                self.fields[name].help_text = "Ask LNL to change this."
        if not request_user.is_lnl:
            self.fields['datetime_setup_complete'].help_text = "Only if you need LNL set up by a certain time."
        for name, nothing in (('subtype', "No sub-type"), ('group', "No group"), ('program', "No program"),
                              ('pricelist', "No price list")):
            if name in self.fields:
                self.fields[name].empty_label = nothing
        if 'group' in self.fields:  # next year's groups may have this year's names
            self.fields['group'].queryset = self.fields['group'].queryset.select_related('program')
            self.fields['group'].label_from_instance = lambda group: group.full_name
        if self.instance.pk:
            self.fields.pop('starts_as', None)  # its status changes on the event's page from here on
            night = getattr(self.instance, 'night', None) if 'event_name' in self.fields else None
            if night is not None:
                self.fields['event_name'].help_text = format_html(
                    'A night of {}. To change the film\'s title, <a href="{}">edit the film showing</a>: the public '
                    'films page shows its title, and it can rename every night. A name changed here is only this '
                    'event\'s.', night.film_showing, reverse('projection:film-showing-edit', args=[night.film_showing_id]))
        else:
            self.fields.pop('entered_into_workday', None)  # the Treasurer's, and a new event has nothing to enter yet
        if not self.instance.cancelled or (self.is_bound and 'cancelled_reason' not in self.data):
            self.fields.pop('cancelled_reason', None)  # a page opened before it was canceled had no box for one
        if self.instance.group_id:
            # The group decides these for all its events.
            for name in ('billing_org', 'billed_in_bulk', 'lnl_own', 'program'):
                self.fields.pop(name, None)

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

    class FieldAccess(EventAccess):
        hide_internal_notes = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.event_view_sensitive", instance),
            exclude=('internal_notes', 'cancelled_reason')
        )

        event_times = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_times', instance),
            enable=('datetime_setup_complete', 'reference_code')
        )
        move_start = FieldAccessLevel(lambda user, instance: may_move(user, instance, start=True),
                                      enable=('datetime_start', 'time_unknown'))  # ticking it moves the start too

        edit_descriptions = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_text', instance),
            enable=('event_name', 'location', 'description')
        )

        change_owner = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.adjust_event_owner', instance),
            enable=('contact', 'org', 'reference_code')
        )

        # These decide what the client pays, so like the kind they take the site-wide permission. Being the event's own
        # client or crew chief isn't enough.
        price_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm('events.edit_event_fund'),
            enable=('pricelist', 'applied_fees', 'applied_discounts', 'is_sga_funded')
        )

        billing_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm('events.view_event_billing', instance),
            exclude=('billing_org', 'billed_in_bulk', 'entered_into_workday', 'pricelist', 'applied_fees', 'applied_discounts', 'is_sga_funded')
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

        # For the Treasurer. The payer's people have bill_event on the event, to see their bill, so it asks site-wide.
        change_entered_into_workday = FieldAccessLevel(lambda user, instance: user.has_perm('events.bill_event'),
                                                       enable=('entered_into_workday',))
        hide_entered_into_workday = FieldAccessLevel(lambda user, instance: not user.has_perm('events.bill_event'),
                                                     exclude=('entered_into_workday',))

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
        labels = {
            'event_name': "Name",
            'pricelist': "Price list",
            'is_sga_funded': "SGA-funded",
            'entered_into_workday': "Entered into Workday",
            'send_survey': "Send the survey",
        }
        help_texts = {
            'pricelist': "The prices this event is charged at.",
            'is_sga_funded': "SGA pays for LNL's services and gear. The client still pays sub-rentals, without the fee, and one-off "
                             "charges.",
            'billed_in_bulk': "Held back to go on one bill with other events, instead of a bill of its own.",
            'entered_into_workday': "The Treasurer has made this event's Internal Service Delivery in Workday.",
            'send_survey': "Email the requester the client survey after the event.",
        }

    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True),
        empty_label="Choose a location",
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    kind = ModelChoiceField(queryset=EventKind.objects.all(), required=False, empty_label=None)
    subtype = GroupedModelChoiceField(queryset=EventSubtype.objects.select_related('kind'), group_by_field="kind",
                                      group_label=lambda kind: kind.name, required=False, label="Sub-type")
    visibility = forms.ChoiceField(choices=Visibility.choices, required=False, label="Who can see it",
                                   initial=Visibility.OFFICERS,
                                   help_text="Officers only until it's confirmed, then it opens up by kind. Pick one "
                                             "to keep it.")
    contact = AutoCompleteSelectField('Users', required=False, label="Requester", show_help_text=False,
                                      help_text="The one person LNL talks to about the event.")
    starts_as = forms.ChoiceField(
        label="Has the client asked?", required=False, initial=State.REQUESTED.value, widget=forms.RadioSelect,
        choices=((State.REQUESTED.value, "Yes, it is requested"), (State.EXPECTED.value, "Not yet, but we expect it")))
    lnl_contact = AutoCompleteSelectField(
        'Members', label="LNL contact", required=False, show_help_text=False,
        help_text="Responsible for the whole event. Left empty on a new event, it's the one its program names, or the "
                  "officer its kind names.")
    org = CustomAutoCompleteSelectMultipleField(
        'Orgs', required=False, label="Clients", show_help_text=False,
        help_text="Who the event is for. Type a name and pick it from the list.")
    billing_org = AutoCompleteSelectField(
        'Orgs', required=False, label="Payer", show_help_text=False,
        help_text="If not the client. Left empty on a new event, it's the payer its program or kind names, if any.")
    datetime_setup_complete = SplitDateTimeField(
        required=False, label="Setup complete by",
        help_text="Only when the client gave a real deadline. Plan LNL's own setup as an occurrence.")
    # No starting value: a new event's times are chosen, never "now" because nobody changed them.
    datetime_start = SplitDateTimeField(label="Starts")
    datetime_end = SplitDateTimeField(label="Ends")
    cancelled_reason = forms.CharField(label="Why it was canceled", required=False)
    # A 25Live reservation code: the year, a hyphen and six capital letters, for example 2022-ABNXQQ.
    reference_code = forms.CharField(
        validators=[RegexValidator(regex=r"^[0-9]{4}-[A-Z]{6}$", message="A 25Live code looks like 2026-ABCDEF.")],
        required=False, label="25Live reference code", help_text="On the event's 25Live page, such as 2026-ABCDEF.")
    applied_fees = ModelMultipleChoiceField(
        queryset=Fee.objects.all(), label="Fees",
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'checkbox'}),
        required=False
    )
    applied_discounts = ModelMultipleChoiceField(
        queryset=Discount.objects.all(), label="Discounts",
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'checkbox'}),
        required=False
    )


class CopyForm(forms.Form):
    """When a copy of an event or a group is, what comes along, and whether to repeat it (``events/copying.py``)."""
    name = forms.CharField(max_length=128)
    date = forms.DateField(label="Starts on", help_text='Everything moves by the same number of days, to the same '
                                                        'weekday next year.', widget=forms.DateInput(attrs={'type': 'date'}),
                           validators=[not_the_last_year])
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True).select_related('building'), label="Location",
        group_by_field="building", group_label=lambda group: group.name)
    starts_as = forms.ChoiceField(label="Status")
    visibility = forms.ChoiceField(label="Who can see it", required=False)
    rescheduled = forms.BooleanField(required=False, initial=True, label="It replaces this canceled event",
                                     help_text="Each links to the other.")
    times = forms.BooleanField(required=False, initial=True, label="Times",
                               help_text="Without them, the copy has a date and \"time not known yet\".")
    occurrences = forms.BooleanField(required=False, initial=True, label="Schedule", help_text="Setup, strike and its other "
                                     "occurrences. Needs the times.")
    places = forms.BooleanField(required=False, initial=True, label="Rain plan and other places")
    lines = forms.BooleanField(required=False, initial=True, label="What's booked",
                               help_text="Services, extras, sub-rentals and charges, at today's price list.")
    positions = forms.ChoiceField(label="Crew", initial='open', choices=(
        ('', "Don't copy them"), ('open', 'As wanted rows'), ('people', 'With the people in them')), required=False)
    files = forms.BooleanField(required=False, label="Files and pull list")
    notes = forms.BooleanField(required=False, initial=True, label="Internal notes")
    repeat = forms.TypedChoiceField(coerce=int, empty_value=0, required=False, choices=(
        (0, "Just once"), (7, "Every week"), (14, "Every two weeks")), label="Repeat")
    count = forms.IntegerField(required=False, min_value=2, max_value=30, label="How many",
                               help_text="For a series, such as a term's films or weekly trainings.")

    def __init__(self, *args, about, user, first, **kwargs):
        from events import copying
        super().__init__(*args, **kwargs)
        event = about if isinstance(about, BaseEvent) else None
        self.first = first
        self.fields['name'].initial = str(about)
        self.fields['date'].initial = first + datetime.timedelta(weeks=52) if first else None
        choices = [(state.value, state.label) for state in (State.REQUESTED, State.EXPECTED)]
        if user.has_perm('events.approve_event'):
            choices.append((State.CONFIRMED.value, State.CONFIRMED.label))
        self.fields['starts_as'].choices = choices
        if not user.has_perm('events.edit_event_visibility'):
            del self.fields['visibility']
        elif event is None:
            self.fields['visibility'].choices = [
                (copying.AS_IT_WAS, "The usual for each event, and any an officer hid stays hidden"),
                (copying.USUAL, "The usual for every event, once it's confirmed"), *Visibility.choices]
            self.fields['visibility'].initial = copying.AS_IT_WAS
            self.fields['visibility'].help_text = "Any other choice sets every event in the group, straight away."
        else:
            self.fields['visibility'].choices = [
                (copying.USUAL, "The usual for %s: %s, once it's confirmed" % (
                    event.subtype or event.kind, Visibility(event.default_visibility).label.lower())), *Visibility.choices]
            hidden = copying.hidden_by_hand(event)
            self.fields['visibility'].initial = hidden
            self.fields['visibility'].help_text = (
                "It starts hidden the way the original is. " if hidden else "") + \
                "Picking one sets it straight away, and confirming the copy doesn't change it."
        if event is None:
            for name in ('location', 'rescheduled', 'repeat', 'count'):
                del self.fields[name]
        else:
            home = copying.home_of(event).pk  # not the rain place it may be in now
            self.fields['location'].queryset = Location.objects.filter(
                Q(show_in_wo_form=True) | Q(pk__in=[home, event.location_id])).select_related('building')
            self.fields['location'].initial = home
            if event.state != State.CANCELLED:
                del self.fields['rescheduled']
            group = event.group
            if group is not None and user.has_perm('events.edit_event_groups') and not group.is_billed:
                self.fields['in_group'] = forms.BooleanField(
                    required=False, initial=True, label="Put the copies in %s" % group,
                    help_text="They take its payer and crew and are billed with it. Untick for events of their own.")
        if not user.has_perm('events.assign_positions'):
            del self.fields['positions']
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.include_media = False

    def clean(self):
        cleaned = super().clean()
        ask_about_far_days(self, 'date')
        if cleaned.get('repeat') and not cleaned.get('count') and 'count' not in self.errors:
            self.add_error('count', "Say how many there are.")
        return cleaned

    @property
    def days(self):
        return (self.cleaned_data['date'] - self.first).days

    def what(self):
        from events.copying import AS_IT_WAS, What
        data = self.cleaned_data
        # Someone who can't choose who sees events can't un-hide one by copying it.
        return What(starts_as=data['starts_as'], positions=data.get('positions', ''),
                    visibility=data.get('visibility', AS_IT_WAS), **{
            name: data[name] for name in ('times', 'occurrences', 'places', 'lines', 'files', 'notes')})
