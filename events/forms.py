"""Forms for events, clients, crew, hours, reports, check-in and the post-event survey.

Many forms here are ``FieldAccessForm`` (``data/forms.py``): each inner ``FieldAccess`` level is a test on the user
and the object, and says which fields it enables (editable) or excludes (hidden). A field no level enables is shown
read-only. That is how one event form serves a crew chief, the VP and the Treasurer.

``InternalEventForm`` edits a 2012 ``Event`` and ``InternalEventForm2019`` an ``Event2019``.
"""
import datetime
import decimal
import hashlib
import json
import re
import uuid
from operator import attrgetter

from ajax_select import make_ajax_field, registry
from ajax_select.fields import (AutoCompleteSelectField,
                                AutoCompleteSelectMultipleField)
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Div, Field, Layout, Submit
from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import transaction
from django.db.models import Model, Q, prefetch_related_objects
from django.forms import ModelChoiceField, ModelMultipleChoiceField, TextInput
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.functional import cached_property
from django.utils.html import format_html, format_html_join
from easymde.widgets import EasyMDEEditor

from accounts.lookups import load_picked
from data.forms import (DynamicFieldContainer, FieldAccessForm, FieldAccessLevel, SavedLinesFirst, Section,
                        SplitDateTimeField, form_footer)
from data.templatetags.lnldb_tags import format_range, when
from events.fields import GroupedModelChoiceField
from events.models import (BaseEvent, CalendarNote, Category, CCReport, ClientCategory, CrewNote, CrewSignup,
                           Discount, Event, Event2019, EventAttachment, EventGroup, EventKind, EventLocation, EventOccurrence,
                           EventSubtype, Extra, ExtraInstance, Fee, Hours, Location, LocationRole, OfficeHour,
                           Organization, OrganizationTransfer, OrgBillingVerificationEvent, Position,
                           Program, PullItem, Rental, Service, ServiceAnswer, ServiceInstance, StatusChange,
                           SurveyAnswer, SurveyResponse, Term, rows_of)
from events.states import UNDECIDED, State
from events.visibility import Visibility
from helpers.form_text import markdown_at_msgs
from helpers.util import curry_class


def get_qs_from_event(event):
    """The services booked on an event, 2012 or 2019, as one ``Service`` queryset, which typing in hours picks from."""
    if isinstance(event, Event):
        booked = [event.lighting, event.sound, event.projection, *event.otherservices.all()]
        return Service.objects.filter(pk__in=[service.pk for service in booked if service])
    elif isinstance(event, Event2019):
        return Service.objects.filter(pk__in=event.serviceinstance_set.values_list('service', flat=True))


def services_offered(event):
    """The services that can be booked on a 2019 event: its price list's, or every one of today's without one."""
    return event.pricelist.services.all() if event.pricelist else Service.objects.filter(enabled_event2019=True)


def keep_place(form, offered=Q(show_in_wo_form=True)):
    """Offer the places in ``offered`` and the one the row already has, so one that was taken off the forms isn't lost at
    the next save."""
    if 'location' in form.fields:
        form.fields['location'].queryset = Location.objects.filter(
            offered | Q(pk=form.instance.location_id)).select_related('building')


def check_worktag(worktag):
    """A worktag is digits, a hyphen and two capital letters (``1234-CC``), or blank where the form lets it be. Returns
    it, or refuses anything else."""
    if worktag and re.fullmatch('[0-9]+-[A-Z][A-Z]', worktag) is None:
        raise ValidationError('What you entered is not a valid worktag. Here are some examples of what a worktag '
                              'looks like: 1234-CC, 123-AG')
    return worktag


#: The longest description or notes on a service a client may type, in characters. Anything longer goes in a file.
LONGEST_TEXT = 20000


def limit_length(field, before):
    """Refuse more than ``LONGEST_TEXT`` in a form's text field, unless it is the text it had ``before``."""
    def check(text):
        if len(text) > LONGEST_TEXT and text.splitlines() != (before or '').strip().splitlines():
            raise ValidationError("That's {:,} characters. Keep it under {:,}, and attach anything longer as a file.".format(
                len(text), LONGEST_TEXT))
    field.validators.append(check)


def _mark(value):
    """A short mark of what a box holds, the same whether it was read from the database or sent back by the browser."""
    if isinstance(value, datetime.datetime):
        value = value.astimezone(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M')
    elif isinstance(value, Model):
        value = value.pk
    elif value is not None and not isinstance(value, str) and hasattr(value, '__iter__'):
        value = sorted(str(getattr(each, 'pk', each)) for each in value)
    text = '' if value is None else str(value).replace('\r\n', '\n').strip()
    return hashlib.sha256(text.encode()).hexdigest()[:12]


class SinceOpened:
    """Stops a save from undoing what someone else saved while the page was open.

    The page carries ``opened_with``, a mark of what each box held (``partials/_since_opened.html``). When a save would
    write over something that changed since (``held_back``), the view makes the form again from what is saved now, puts
    back what this person typed (``put_back``) and saves nothing. That page carries new marks, so pressing Save again
    goes through. A page that sent no marks saves as if it was just opened."""

    #: Boxes the site fills by itself too: confirming an event sets who can see it, and saving its services its automatic
    #: discounts. One this person didn't touch keeps what it holds now.
    SITE_SETS = ('visibility', 'applied_discounts')

    def full_clean(self):
        for name in set(self.SITE_SETS) & set(self.fields) if self.is_bound else ():
            now, before = self.get_initial_for_field(self.fields[name], name), self._opened.get(name)
            if _mark(now) != before == _mark(self[name].data):
                self.data = self.data.copy()
                self.data.setlist(name, [each.pk for each in now] if isinstance(now, list) else [now])
        super().full_clean()

    @property
    def _marks(self):
        return {name: _mark(self.get_initial_for_field(field, name)) for name, field in self.fields.items()
                if not field.disabled}

    @cached_property
    def opened_with(self):
        """What the page's hidden box holds. A page sent back with something to fix still says what it was opened with."""
        return self.data.get('opened', '') if self.is_bound else json.dumps({**self._marks, 'page': get_random_string(8)})

    @cached_property
    def _opened(self):
        try:
            opened = json.loads(self.opened_with or '{}')
        except (ValueError, RecursionError):
            return {}
        return opened if isinstance(opened, dict) else {}

    def held_back(self, request):
        """Whether a valid form has to wait, because it would write over boxes that changed since the page was opened
        (``overtaken``). What the same page saved itself doesn't count, for someone who goes Back to it to mend a word."""
        opened, page = self._opened, self._opened.get('page')
        sent = {name: _mark(self.cleaned_data.get(name)) for name in self.changed_data}
        last, mine = request.session.get('saved_from', (None, {}))
        if last != page:
            mine = {}
        self.overtaken = [name for name, now in self._marks.items()
                          if sent.get(name, now) != now != opened.get(name, now) and mine.get(name) != now]
        if page:
            request.session['saved_from'] = [page, {**mine, **sent}]
        return bool(self.overtaken)

    def _typed(self):
        """What this person changed on the page, by box, as an unsent form takes it. For a form that is valid."""
        typed = {name: self.cleaned_data.get(name) for name in self.changed_data}
        return {name: value.pk if isinstance(value, Model) else value for name, value in typed.items()
                if _mark(value) != self._opened.get(name)}

    def put_back(self, sent):
        """On a form just made from what is saved now: put back what was typed on ``sent``, and say what had changed, as
        ``(box, what it holds now, whether theirs is in the box instead)``."""
        may = json.loads(self.opened_with)  # the marks of what is saved, before the boxes take what was typed
        typed = {name: value for name, value in sent._typed().items() if name in may}
        changed = {self.saved_as(name): name in typed for name in sent.overtaken if name in may}
        self.initial.update(typed)
        return [(*saved, theirs) for saved, theirs in changed.items()]

    def saved_as(self, name):
        """A box's label and what it holds, in words."""
        field, value = self.fields[name], self.get_initial_for_field(self.fields[name], name)
        if hasattr(field, 'channel') or isinstance(field, ModelChoiceField):
            keys = [getattr(each, 'pk', each) for each in (value if isinstance(value, (list, tuple)) else [value]) if each]
            found = registry.get(field.channel).get_objects(keys) if hasattr(field, 'channel') \
                else field.queryset.filter(pk__in=keys)
            value = ', '.join(str(each) for each in found)
        elif isinstance(field, forms.ChoiceField):
            value = dict(field.choices).get(value, value)
        elif isinstance(field, forms.BooleanField):
            value = "ticked" if value else "not ticked"
        return str(self[name].label), when(value)


def may_move(user, event, start=False):
    """Whether someone may change an event's dates (its ``start``, or its end), for ``event`` or a new one (None). Being
    the event's own client is enough (``edit_event_times``) except on two that are past undecided: the dates of a rental
    of LNL's gear, which decide what it costs, and the start of an event that has started. Those take
    ``adjust_event_charges``, which officers have, and the event's crew chiefs until it is reviewed."""
    if not user.has_perm('events.edit_event_times', event):
        return False
    fixed = event is not None and event.state not in UNDECIDED and (
        event.kind.priced_by_gear or (start and event.datetime_start <= timezone.now()))
    return not fixed or user.has_perm('events.adjust_event_charges', event)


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
    use_fieldset = True  # so a screen reader says the question with each of its choices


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


class IOrgForm(FieldAccessForm):
    """The client form officers use. In parts (notes, contact, options, money and people), listed beside it; each
    part's fields are shown, read-only or hidden by the user's object permissions on the client (``FieldAccess`` below). A locked
    client's name and owner are read-only."""
    def __init__(self, request_user, *args, **kwargs):
        self.helper = FormHelper()
        tabs = []
        if request_user.has_perm('events.view_org_notes'):
            tabs.append(
                Section(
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
            Section(
                'Contact',
                Field('name', css_class=read_only),
                'category',
                'exec_email',
                'address',
                Field('phone', data_lnl_phone="true"),
            ),
            Section(
                'Options',
                'associated_orgs',
            ),
            Section(
                'Money',
                'workday_fund',
                Field('worktag', placeholder='e.g. 1234-CC'),
            ),
            Section(
                'People',
                Field('user_in_charge', css_class=read_only),
                'associated_users',
            )
        ])
        self.helper.layout = Layout(
            *tabs,
            # One form adds a client and edits one; its button says which.
            FormActions(Submit('save', 'Save changes' if getattr(kwargs.get('instance'), 'pk', None) else 'Add client'),
                        css_class='lnl-form-actions lnl-form-actions-sticky'),
        )
        super().__init__(request_user, *args, **kwargs)
        # The box prints each person's groups, which is a query a person unless they are fetched together.
        prefetch_related_objects(list(self.initial.get('associated_users') or []), 'groups')
        if read_only == 'r':
            for name in {'name', 'user_in_charge'} & set(self.fields):
                self.fields[name].disabled = True  # for everyone, until it is unlocked in the admin

    def clean_worktag(self):
        return check_worktag(self.cleaned_data['worktag'])

    class Meta:
        model = Organization
        fields = ('name', 'category', 'exec_email', 'address', 'phone', 'associated_orgs',
                  'workday_fund', 'worktag', 'user_in_charge', 'associated_users', 'notes', 'delinquent')

    user_in_charge = AutoCompleteSelectField('Users', label="Person in charge")
    associated_orgs = AutoCompleteSelectMultipleField('Orgs', required=False)
    associated_users = AutoCompleteSelectMultipleField('Users', required=False)
    worktag = forms.CharField(required=False, help_text='Ends in two letters, such as -AG, -CC, -GF, -GR or -DE')
    notes = forms.CharField(widget=EasyMDEEditor(), label="Internal notes", required=False)

    class FieldAccess:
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
            enable=('name', 'category', 'exec_email', 'address', 'phone', 'associated_orgs')
        )


class CountsAsForm(forms.Form):
    """Count one event under another category than its client's, with the reason, or clear it to count as its client does.
    A category that counts as nothing isn't offered, and nor are LNL's own: the event's LNL's own box says that."""
    category = forms.ModelChoiceField(queryset=None, required=False, empty_label="As its client", label="Counts as",
                                      widget=forms.Select(attrs={'class': 'form-select'}))
    reason = forms.CharField(max_length=200, required=False, label="Why",
                             widget=forms.TextInput(attrs={'class': 'form-control'}))

    def __init__(self, *args, event, **kwargs):
        kwargs.setdefault('initial', {'category': event.category_override_id, 'reason': event.category_reason})
        super().__init__(*args, prefix='counts', **kwargs)
        self.fields['category'].queryset = ClientCategory.objects.exclude(counts_as='').exclude(
            counts_as=ClientCategory.CountsAs.INTERNAL)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('category') is not None and not cleaned.get('reason'):
            self.add_error('reason', "Say why this event doesn't count as its client does.")
        return cleaned


class IOrgVerificationForm(forms.ModelForm):
    """Records that someone checked a client's billing details on a date (``OrgBillingVerificationEvent``)."""
    def __init__(self, org, *args, **kwargs):
        self.helper = FormHelper()
        self.org = org
        self.helper.layout = Layout(
            Field('date', css_class="datepick"),
            Field('verified_by'),
            Field('note', size="5"),
            FormActions(
                Submit('save', 'Verify'),
            )
        )
        super().__init__(*args, **kwargs)

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.org = self.org
        if commit:
            obj.save()
        return obj

    class Meta:
        model = OrgBillingVerificationEvent
        fields = ('date', 'verified_by', 'note')

    verified_by = AutoCompleteSelectField('Officers')


def check_order(form, start, end, hint="Is the end date the next day?"):
    """Refuse an ``end`` before the ``start``, when either was changed: an old backwards one doesn't stop the rest from
    being edited. The two may be the same."""
    if {start, end} & set(form.errors) or not {start, end} & set(form.changed_data):
        return
    # A box someone can't change isn't in what was sent
    starts, ends = (form.cleaned_data.get(name, getattr(form.instance, name)) for name in (start, end))
    if starts and ends and ends < starts:
        form.add_error(end if end in form.fields else start, "It ends before it starts. %s" % hint)


class Times:
    """The date and time boxes on an event form. With "Time not known yet" ticked, only the dates are read: the event
    fills its whole days until real times are entered and the box is unticked."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.data.get('time_unknown'):
            self.data = self.data.copy()
            self.data['datetime_start_1'], self.data['datetime_end_1'] = '00:00', '23:59'
            self.data['datetime_end_0'] = self.data.get('datetime_end_0') or self.data.get('datetime_start_0')

    def clean(self):
        cleaned = super().clean()
        check_order(self, 'datetime_start', 'datetime_end')
        return cleaned


class EventApprovalForm(SinceOpened, Times, forms.ModelForm):
    """What the VP can change while confirming: description, notes, times, clients, the LNL contact, and the payer and
    bulk billing unless the event's group decides them, plus the
    service levels on a 2012 event. A 2019 event's services are listed on the page, which links to their own."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.group_id:  # its group decides who pays, and bills them together
            del self.fields['billing_org'], self.fields['billed_in_bulk']
        tabs = (
            Section(
                "Event",
                'description',
                'internal_notes',
                Div(markdown_at_msgs, css_class='mb-3'),
                'time_unknown',
                'datetime_start',
                'datetime_end',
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


class AddToClientsForm(forms.Form):
    """Asks whether to add an event's requester to the clients they aren't a member of: one unticked box each."""

    def __init__(self, *args, person, clients, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['clients'] = forms.ModelMultipleChoiceField(
            queryset=clients, required=False, widget=forms.CheckboxSelectMultiple,
            label="Add %s to" % person,
            help_text="Members can see the client's events and billing, and act for it.")
        self.helper = FormHelper()
        self.helper.form_tag = False


class TermForm(forms.ModelForm):
    """A term's days of classes, from WPI's academic calendar. Which term and year it is stays as it was made."""

    class Meta:
        model = Term
        fields = ('classes_start', 'classes_end', 'counts_from')
        widgets = {name: forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d') for name in fields}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()  # drawn on form_crispy.html, which leaves the form tag and its Save to the form
        self.helper.layout = Layout(*self.Meta.fields, form_footer('Save changes'))


class TermYearForm(forms.Form):
    """The six terms of a new academic year, typed in from WPI's academic calendar: the first and last day of classes
    of each. A to D-Term are needed; an E-Term can be left out and added later in the admin. Saving makes the ``Term``
    rows, A and B in the year it starts and C to E-Term 2 in the next."""
    TERMS = Term.LETTERS

    def __init__(self, year, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.year = year
        for letter, label in self.TERMS:
            needed = letter in ('A', 'B', 'C', 'D')
            for part, word in (('start', 'first day'), ('end', 'last day')):
                self.fields['%s_%s' % (letter, part)] = forms.DateField(
                    required=needed, label='%s, %s of classes' % (label, word),
                    widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control',
                                                  'aria-label': '%s, %s of classes' % (label, word)},
                                           format='%Y-%m-%d'))

    def year_of(self, letter):
        return self.year if letter in ('A', 'B') else self.year + 1

    def rows(self):
        """``(letter, label, first box, last box)`` for each term, for the page to lay out a row each."""
        return [(letter, label, self['%s_start' % letter], self['%s_end' % letter]) for letter, label in self.TERMS]

    def clean(self):
        cleaned = super().clean()
        self.terms = []
        for letter, label in self.TERMS:
            start, end = cleaned.get('%s_start' % letter), cleaned.get('%s_end' % letter)
            if start is None and end is None:
                continue
            if start is None or end is None:
                self.add_error('%s_%s' % (letter, 'start' if start is None else 'end'),
                               "Give both days of %s, or neither." % label)
                continue
            term = Term(term=letter, year=self.year_of(letter), classes_start=start, classes_end=end)
            if Term.objects.filter(term=letter, year=term.year).exists():
                self.add_error('%s_start' % letter, "%s is already typed in." % term.code)
                continue
            try:
                term.full_clean()
            except ValidationError as error:
                self.add_error('%s_start' % letter, ' '.join(error.messages))
                continue
            self.terms.append(term)
        return cleaned

    def save(self):
        with transaction.atomic():
            for term in self.terms:
                term.save()
        return self.terms


def not_the_last_year(day):
    """Refuse a day in the year 9999, which has no day after it to work out."""
    if day.year == datetime.MAXYEAR:
        raise ValidationError("Check the year.")


class CalendarNoteForm(forms.ModelForm):
    """A note for calendars: what it says, its days and who sees it."""

    class Meta:
        model = CalendarNote
        fields = ('title', 'start', 'end', 'audience')
        labels = {'start': "First day", 'end': "Last day", 'audience': "Who sees it"}
        help_texts = {'title': "Such as Spring break or Reading day.",
                      'audience': "Public shows it on the public calendar too."}
        widgets = {'start': forms.DateInput(attrs={'type': 'date'}), 'end': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['end'].required = False
        self.fields['end'].help_text = "Leave it empty for a single day."
        self.helper = FormHelper()
        self.helper.form_tag = False

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('start') and not cleaned.get('end'):
            cleaned['end'] = cleaned['start']
            self.instance.end = cleaned['start']
        return cleaned


class ProgramForm(forms.ModelForm):
    """A program: its name, who answers for it, and what pays for it."""
    lnl_contact = AutoCompleteSelectField('Members', required=False, label="LNL contact")
    default_payer = AutoCompleteSelectField('Orgs', required=False, label="Usual payer", show_help_text=False,
                                            help_text='Filled in on new events under the program.')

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
    payer = AutoCompleteSelectField('Orgs', required=False, show_help_text=False,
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
        keep_place(self)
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
        keep_place(self)
        # The main place is the event's own Location box.
        self.fields['role'].queryset = LocationRole.objects.exclude(purpose=LocationRole.Purpose.MAIN)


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


class EventDenialForm(forms.ModelForm):
    """Decline a request, with an optional reason for the record. The client is told by a person."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Field('cancelled_reason', css_class="col-md-6"),
            FormActions(
                Submit('save', 'Decline event'),
            ),
        )
        super().__init__(*args, **kwargs)

    class Meta:
        model = BaseEvent
        fields = ['cancelled_reason']
        labels = {'cancelled_reason': "Reason (optional)"}
        widgets = {
            'cancelled_reason': EasyMDEEditor()
        }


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
                'Contact',
                'contact',
                'org',
                DynamicFieldContainer('billing_org'),
            ),
            Section(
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
    contact = AutoCompleteSelectField('Users', required=False)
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
        if self.instance.pk:
            self.fields.pop('starts_as', None)  # its status changes on the event's page from here on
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
        help_text="The organizations it is for. Type a name and pick it from the list.")
    billing_org = AutoCompleteSelectField(
        'Orgs', required=False, label="Payer", show_help_text=False,
        help_text="If not the client. Left empty on a new event, it's the payer its program or kind names, if any.")
    datetime_setup_complete = SplitDateTimeField(
        required=False, label="Setup complete by",
        help_text="Only when the client gave a real deadline. Plan LNL's own setup as an occurrence.")
    # No starting value: a new event's times are chosen, never "now" because nobody changed them.
    datetime_start = SplitDateTimeField(label="Starts")
    datetime_end = SplitDateTimeField(label="Ends")
    cancelled_reason = forms.CharField(label="Reason for cancellation", required=False)
    # A 25Live reservation code: the year, a hyphen and six capital letters, for example 2022-ABNXQQ.
    reference_code = forms.CharField(
        validators=[RegexValidator(regex=r"^[0-9]{4}-[A-Z]{6}$", message="A 25Live code looks like 2026-ABCDEF.")],
        required=False, label="25Live reference code", help_text="On the event's 25Live page, like 2026-ABCDEF.")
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
            Field('internal_notes', css_class="col-md-6", size="15"),
            'note',
            FormActions(
                Submit('save', 'Mark as reviewed', css_class='btn btn-primary'),
                HTML(
                    '<a class="btn btn-outline-secondary" href="{%% url "events:detail" %s %%}">Cancel</a>'
                    % event.id),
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


class ReportEditor(EasyMDEEditor):
    """The box a crew chief report is written in: the site's markdown editor, taller, with a placeholder, and
    ``js/report_autosave.js``, which keeps what is typed (``cc_report.html`` says how)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, easymde_options={
            'minHeight': '240px', 'placeholder': "Plain sentences are fine. Use the buttons above for bold or a list."},
            **kwargs)

    @property
    def media(self):
        return super().media + forms.Media(js=('js/report_autosave.js',))


#: What the line beside a report's buttons says while typing isn't saved as it goes (``js/report_autosave.js``).
LOCAL_COPY = "Changes are saved when you click Save. Until then, this browser keeps a copy."


def report_prompts():
    """The suggestions above a report box, from ``ReportPrompt`` rows (edited in the admin), as a list."""
    from events.models import ReportPrompt
    return format_html('<ul class="lnl-report-prompts">{}</ul>', format_html_join(
        '', '<li>{}</li>', ((prompt.text,) for prompt in ReportPrompt.objects.all()))) \
        if ReportPrompt.objects.exists() else ''


class ReportForm(SinceOpened, forms.ModelForm):
    """A crew chief report, on the one page everyone writes and changes them on (``events/views/reports.py``). Officers
    who can add reports also say whose a new one is (``choose``): empty means their own, unless it is ``someone_else``'s
    page, where a name is needed. A report already handed in keeps its author."""
    crew_chief = AutoCompleteSelectField('Members', required=False, label="Whose report", show_help_text=False)

    class Meta:
        model = CCReport
        fields = ('report',)
        widgets = {'report': ReportEditor()}

    def __init__(self, *args, choose=False, someone_else=False, **kwargs):
        super().__init__(*args, **kwargs)
        if choose:
            self.fields['crew_chief'].required = someone_else
            self.fields['crew_chief'].initial = self.instance.crew_chief_id
            self.fields['crew_chief'].help_text = "Whoever wrote it, such as a crew chief who sent theirs by email." \
                if someone_else else "You, unless you're adding someone else's, such as one sent by email."
            self.order_fields(['crew_chief', 'report'])
        else:
            del self.fields['crew_chief']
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


class ExternalOrgUpdateForm(forms.ModelForm):
    """The client form a client's own people use: contact details, who is associated, and the fund and worktag."""
    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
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
        super().__init__(*args, **kwargs)
        prefetch_related_objects(list(self.initial.get('associated_users') or []), 'groups')  # as in IOrgForm

    associated_users = AutoCompleteSelectMultipleField('Users', required=True)
    worktag = forms.CharField(required=False, help_text='Ends in two letters, such as -AG, -CC, -GF, -GR or -DE')

    def clean_worktag(self):
        return check_worktag(self.cleaned_data['worktag'])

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
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.layout = Layout(
            'new_user_in_charge',
            FormActions(
                Submit('save', 'Submit transfer'),
            )
        )
        super().__init__(*args, **kwargs)

        self.fields['new_user_in_charge'].queryset = org.associated_users.exclude(id=org.user_in_charge_id)
        self.fields['new_user_in_charge'].label = "New owner"
        self.fields['new_user_in_charge'].help_text = (
            "Someone already among its people. A link that finishes the transfer is emailed to the current owner "
            "and to its email address.")

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.initiator = self.user
        obj.old_user_in_charge = self.org.user_in_charge
        obj.org = self.org
        if not obj.uuid:
            obj.uuid = uuid.uuid4()
        if commit:
            obj.save()
        return obj

    class Meta:
        model = OrganizationTransfer
        fields = ('new_user_in_charge',)


class SelfServiceOrgRequestForm(forms.Form):
    """Someone outside LNL asks for a new client to be set up. The view emails the request; nothing is saved."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.layout = Layout(
            'client_name',
            'email',
            'address',
            Field('phone', data_lnl_phone="true"),
            FormActions(
                Submit('save', 'Send request'),
            )
        )
        super().__init__(*args, **kwargs)

    client_name = forms.CharField(max_length=128, label="Client name", help_text='Such as Lens & Lights.')
    email = forms.EmailField(help_text='Your exec board alias, such as lnl@wpi.edu.')
    address = forms.CharField(widget=forms.Textarea, help_text='Such as Campus Center 339.')
    phone = forms.CharField(max_length=15, help_text='Such as (508) 555-0100.')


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
        super().__init__(*args, **kwargs)
        self.fields['workday_fund'].label = 'Funding source'
        self.fields['workday_fund'].required = True
        self.fields['workday_form_comments'].label = 'Comments'

    def clean_worktag(self):
        return check_worktag(self.cleaned_data['worktag'])

    class Meta:
        model = Event2019
        fields = 'workday_fund', 'worktag', 'workday_form_comments'

    worktag = forms.CharField(required=True, help_text='Ends in two letters, such as -AG, -CC, -GF, -GR or -DE')


class MKHoursForm(forms.ModelForm):
    """One person's hours on an event, under a service or a category it has (``crew.categories_on``). A person can have
    only one row per category and service; the form refuses a second."""
    going = ()  # the rows the same save removes (HoursFormSet)
    filed = None  # the hours the event has already, read once for a table of rows (HoursFormSet)

    def __init__(self, event, *args, typed_by=None, offered=None, **kwargs):
        self.event, self.typed_by = event, typed_by
        self.helper = FormHelper()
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
        super().__init__(*args, **kwargs)
        services, categories = offered or self.offered(event)
        self.fields['service'].queryset = services
        if categories is not None:
            # The same ones check-out offers, and the one the row has already, so old hours can always be saved again.
            self.fields['category'].queryset = Category.objects.filter(Q(pk__in=categories) | Q(pk=self.instance.category_id))

    @staticmethod
    def offered(event):
        """What every row of an event's hours picks from: its services, and the ids of the categories hours on it can
        go under (None on a 2012 event, which offers every category). The same for every row, so a table of rows works
        it out once and hands it to each (``views.flow.hours_bulk_page``)."""
        from events.crew import categories_on
        return (get_qs_from_event(event),
                list(categories_on(event).order_by().values_list('pk', flat=True)) if isinstance(event, Event2019) else None)

    def clean(self):
        super().clean()
        category = self.cleaned_data.get('category')
        service = self.cleaned_data.get('service')
        user = self.cleaned_data.get('user')
        if user is None:
            # The required user field already reports this.
            return
        if category is None and service is not None:
            category = service.category  # save() fills it in the same way
        filed = self.filed
        if filed is None:
            filed = HoursFormSet.filed_on(self.event, user)
        # The same category and service, or the same service whatever its category says: the database allows one row
        # per service. An empty row is what an old check-in left behind. It holds nothing, so it isn't among these.
        if any(person == user.pk and row not in (self.instance.pk, *self.going)
               and row_service == (service and service.pk) and (service is not None or row_category == (category and category.pk))
               for row, person, row_category, row_service in filed):
            raise ValidationError("This person already has hours for this category or service. Edit those instead.")

    def validate_unique(self):
        """``clean`` asks this, and Django's own check doesn't know which rows give way."""

    def save(self, commit=True):
        obj = super().save(commit=False)
        if obj.category is None and obj.service is not None:
            obj.category = obj.service.category
        obj.event = self.event
        if self.has_changed():
            obj.typed_by = self.typed_by
        if commit:
            # The removed rows go first: a row above one of them can take its service
            self.event.hours.filter(Q(user=obj.user, hours__isnull=True) | Q(pk__in=self.going)).exclude(pk=obj.pk).delete()
            obj.save()
        return obj

    class Meta:
        model = Hours
        fields = ('user', 'hours', 'category', 'service')

    user = AutoCompleteSelectField('Users', required=True, label="Member")
    hours = forms.DecimalField(min_value=decimal.Decimal("0.00"))
    category = ModelChoiceField(queryset=Category.objects.all(), required=False)
    service = ModelChoiceField(queryset=Service.objects.all(), required=False)  # narrowed to the event's in __init__


class HoursFormSet(SavedLinesFirst, forms.BaseInlineFormSet):
    """Hours rows for one event. Refuses two rows for the same person and category sent together. Django refuses two for
    the same service itself, from the database's unique rule, which a row with no service is not covered by."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            load_picked(self.forms, 'user')

    @staticmethod
    def filed_on(event, person=None):
        """The hours an event has, of one person or everyone, as ``(row, person, category, service)`` ids, for
        ``MKHoursForm.clean`` to look for a second row in. Not the empty rows old check-ins left."""
        rows = event.hours.filter(hours__isnull=False)
        return list((rows.filter(user=person) if person else rows).values_list('pk', 'user_id', 'category_id', 'service_id'))

    def full_clean(self):
        # Before the rows are checked, so one being removed doesn't refuse the one that takes its place
        if self.is_bound:
            going = [form.instance.pk for form in self.initial_forms if form['DELETE'].data]
            filed = self.filed_on(self.instance)  # read once, not once for each row
            for form in self.forms:
                form.going, form.filed = going, filed
        super().full_clean()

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
        self.helper.form_method = "post"
        self.helper.form_action = ""
        self.helper.layout = Layout(
            Field('hours'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super().__init__(*args, **kwargs)

    class Meta:
        model = Hours
        fields = ('hours',)

    hours = forms.DecimalField(min_value=0, max_digits=7, decimal_places=2)


#: One function for every row, so the table reads the parts once (``lnldb_tags.share_choices``).
_part_name = attrgetter('name')


class PositionForm(forms.ModelForm):
    """One person in one department of the crew of an event, or of a group: crew chief or assigned crew, their job as free
    text, whether they lead the department, and when they are called. Leave the person empty while somebody is still
    wanted. Someone in two departments has two rows. A crew chief who isn't an active member, alumni or an officer
    (``events.crew.may_be_chief``) is stopped once, and saved when *Save anyway* is ticked (``CrewFormSet``)."""
    needs_anyway = False  # this row was stopped for a crew chief who isn't usually one
    person = AutoCompleteSelectField('Users', required=False)
    department = forms.ModelChoiceField(queryset=Category.objects.all(), label="Department", required=False)
    role = forms.CharField(max_length=64, required=False, label="Role",
                           help_text="Their job, such as LD or A1.")
    lead = forms.BooleanField(required=False, label="Lead",
                              help_text="In charge of the department. Crew chiefs only, and only a label.")
    call_time = SplitDateTimeField(required=False, label="Call time",
                                   help_text="Optional. Leave it empty when nobody gave them a time.")

    class Meta:
        model = Position
        fields = ('tier', 'person', 'department', 'role', 'lead', 'call_time', 'occurrences')
        widgets = {'occurrences': forms.CheckboxSelectMultiple}

    def __init__(self, parent, departments, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            area = next(iter(rows_of(self.instance.areas, 'category')), None)
            if area is not None:
                self.initial['department'] = area.category
                self.initial['lead'] = area.is_lead
        else:
            self.initial.setdefault('tier', Position.CHIEF)  # most rows added are crew chiefs
        field = self.fields['department']
        field.choices = [('', field.empty_label), *departments]
        if isinstance(parent, EventGroup):
            # A group's events each have their own times and parts.
            del self.fields['call_time'], self.fields['occurrences']
        elif parent.occurrences.all():
            self.fields['occurrences'].queryset = parent.occurrences.all()
            self.fields['occurrences'].label_from_instance = _part_name
            # Folded on Edit crew to one line (lnldb_tags.line_cell); none ticked means all of it.
            self.fields['occurrences'].none_text = self.fields['occurrences'].all_text = 'All occurrences'
        else:
            del self.fields['occurrences']

    @staticmethod
    def departments_for(parent):
        """The departments every row offers: those the event books first, and every other one under them, since crew are
        often picked before the services are settled, and a stage manager may have nothing to book. A group, or an event
        that books nothing, gets one plain list."""
        from events.crew import booked
        everything = list(Category.objects.all())
        theirs = {category.pk for category in booked(parent)} if isinstance(parent, BaseEvent) else None
        if not theirs:
            return [(c.pk, c.name) for c in everything]
        return [("Booked on this event", [(c.pk, c.name) for c in everything if c.pk in theirs]),
                ("Other departments", [(c.pk, c.name) for c in everything if c.pk not in theirs])]

    def has_changed(self):
        """A new row left alone isn't a row, even though it starts as a crew chief."""
        if not self.instance.pk:
            return any(name != 'tier' and name in self.changed_data for name in self.fields)
        return super().has_changed()

    def clean(self):
        from events.crew import NOT_A_CHIEF, may_be_chief
        cleaned = super().clean()
        if self.cleaned_data.get('DELETE') or not self.has_changed() and not self.instance.pk:
            return cleaned
        tier, role = cleaned.get('tier'), (cleaned.get('role') or '').strip()
        cleaned['role'] = role
        if cleaned.get('department') is None:
            self.add_error('department', "Pick a department.")
        if cleaned.get('lead') and tier != Position.CHIEF:
            self.add_error('lead', "Only a crew chief can be the lead of a department.")
        person = cleaned.get('person')
        # A chief who has left the club since stays on the events they did
        if tier == Position.CHIEF and person is not None and {'person', 'tier'} & set(self.changed_data) \
                and not may_be_chief(person):
            self.needs_anyway = True
            if CrewFormSet.ANYWAY not in self.data:
                self.add_error('person', NOT_A_CHIEF % person)
        return cleaned

    def _save_m2m(self):
        """The parts as a form saves them, then the department, which is a row of its own."""
        from events.crew import set_area
        super()._save_m2m()
        set_area(self.instance, self.cleaned_data['department'], self.cleaned_data.get('lead', False))


class CrewFormSet(SavedLinesFirst, forms.BaseInlineFormSet):
    """The crew of an event or a group. A person is in each department once; someone in two departments has two rows."""
    ANYWAY = 'chief_anyway'  # the page's tick that saves a crew chief who isn't usually one

    @property
    def offers_anyway(self):
        """Whether to show *Save anyway*: only once a row was stopped for it, so the usual case never sees it."""
        return self.is_bound and any(form.needs_anyway for form in self.forms)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            load_picked(self.forms, 'person')

    def clean(self):
        seen = set()
        for form in self.forms:
            data = getattr(form, 'cleaned_data', None)
            if not data or data.get('DELETE') or not data.get('person') or not data.get('department'):
                continue
            key = (data['person'].pk, data['department'].pk)
            if key in seen:
                raise ValidationError("%s is in %s twice. Give them one row there." % (data['person'], data['department']))
            seen.add(key)
        super().clean()


class ChooseForm(forms.Form):
    """Which of the people who asked for a wanted crew row gets it. Someone who isn't usually a crew chief is stopped once
    for a chief's row, and gets it when *Give it to them anyway* is ticked."""
    person = forms.ChoiceField(label="Give it to", widget=forms.RadioSelect)
    anyway = forms.BooleanField(label="Give it to them anyway", required=False)

    def __init__(self, *args, people, **kwargs):
        super().__init__(*args, **kwargs)
        self.people = {str(candidate['person'].pk): candidate for candidate in people}
        self.fields['person'].choices = [(pk, str(candidate['person'])) for pk, candidate in self.people.items()]
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout('person')

    def clean(self):
        cleaned = super().clean()
        candidate = self.people.get(cleaned.get('person'))
        if candidate:
            cleaned['person'] = candidate['person']
            if candidate['warning']:
                self.helper.layout = Layout('person', 'anyway')  # offered only once it is needed
                if not cleaned.get('anyway'):
                    self.add_error('person', candidate['warning'])
        return cleaned


class SignupForm(forms.ModelForm):
    """ "I'm coming": which parts of the event, whether they're there the whole time or late or leaving early (with the
    time, picked as a time of day and put on the day of those parts by ``crew.on_the_day``), and a note for the crew
    chiefs. The time boxes for a choice that doesn't need them are hidden by static/js/signup-times.js and ignored here."""
    WHOLE, LATE, EARLY, BOTH = 'whole', 'late', 'early', 'both'
    PLANS = ((WHOLE, "The whole time"), (LATE, "I'll be late"), (EARLY, "I have to leave early"),
             (BOTH, "Late, and leaving early"))

    plan = forms.ChoiceField(label="How long can you stay?", choices=PLANS, initial=WHOLE, required=False,
                             widget=forms.RadioSelect(attrs={'data-signup-plan': ''}))
    arrive_time = forms.TimeField(label="I'll get there at", required=False,
                                  widget=forms.TimeInput(attrs={'type': 'time', 'data-signup-for': 'late both'}))
    leave_time = forms.TimeField(label="I have to leave at", required=False,
                                 widget=forms.TimeInput(attrs={'type': 'time', 'data-signup-for': 'early both'}))

    field_order = ('occurrences', 'plan', 'arrive_time', 'leave_time', 'note')

    class Meta:
        model = CrewSignup
        fields = ('occurrences', 'note')
        widgets = {'occurrences': forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        signup = self.instance
        parts = signup.event.occurrences.all()
        if parts:
            self.fields['occurrences'].queryset = parts
            # The page is already about the event, so a part goes by its own name and when it is
            self.fields['occurrences'].label_from_instance = lambda part: "%s, %s" % (
                part.name, format_range(part.start, part.end))
            self.fields['occurrences'].label = "Which parts?"
            self.fields['occurrences'].help_text = "Tick none if you aren't sure yet."
        else:
            del self.fields['occurrences']
        if signup.arrives or signup.leaves:
            self.initial['plan'] = {(True, False): self.LATE, (False, True): self.EARLY, (True, True): self.BOTH}[
                (bool(signup.arrives), bool(signup.leaves))]
        if signup.arrives:
            self.initial['arrive_time'] = timezone.localtime(signup.arrives).time()
        if signup.leaves:
            self.initial['leave_time'] = timezone.localtime(signup.leaves).time()
        self.fields['note'].label = "Anything the crew chiefs should know?"
        self.fields['note'].required = False
        self.helper = FormHelper()
        self.helper.form_tag = False

    def clean(self):
        from events.crew import on_the_day
        cleaned = super().clean()
        plan, event = cleaned.get('plan'), self.instance.event
        late, early = plan in (self.LATE, self.BOTH), plan in (self.EARLY, self.BOTH)
        if late and not cleaned.get('arrive_time'):
            self.add_error('arrive_time', "When will you get there?")
        if early and not cleaned.get('leave_time'):
            self.add_error('leave_time', "When do you have to leave?")
        parts = cleaned.get('occurrences') or ()
        arrives = on_the_day(event, cleaned['arrive_time'], parts) if late and cleaned.get('arrive_time') else None
        leaves = on_the_day(event, cleaned['leave_time'], parts) if early and cleaned.get('leave_time') else None
        if arrives and leaves and leaves <= arrives:
            self.add_error('leave_time', "That's before you get there.")
        self.instance.arrives, self.instance.leaves = arrives, leaves
        return cleaned

    def outside_the_event(self):
        """The times they gave that fall outside the event, to warn about after saving."""
        from events.crew import outside_the_event
        signup = self.instance
        return [moment for moment in (signup.arrives, signup.leaves)
                if moment and outside_the_event(signup.event, moment, signup.occurrences.all())]


#: In an empty notes box. The notes are drawn with the "notes" markdown style, where a pasted link can be clicked.
NOTES_PLACEHOLDER = "Anything the crew should know. Paste a link to a plot or rider."


class ServicesForm(SinceOpened, forms.Form):
    """Everything about an event's services on one page (``views/lines.services``), one part per category: every
    category the price list offers something in, and any with something booked. A part has its booked services, each
    with the service itself, anything else the client said and the answers to its questions, in an order that can be
    dragged; a formset that adds services in that category (``new``, prefix ``new_<category>``); and the category's
    extras (those the price list offers, as a number or a tick).

    ``charges`` (``adjust_event_charges``) opens the services, their order and the extras; ``text``
    (``edit_event_text``) opens the notes and answers. Someone with only ``text`` sees the services and extras as text.
    An extra belongs to its category, not to any one service."""

    def __init__(self, *args, event, charges, text, **kwargs):
        super().__init__(*args, **kwargs)
        self.event, self.charges, self.text = event, charges, text
        self.lines = list(event.serviceinstance_set.select_related('service__category').prefetch_related(
            'answers', 'service__prompts'))
        pricelist = event.pricelist
        services = services_offered(event)
        booked_extras = {}
        for booked in event.extrainstance_set.select_related('extra'):
            first = booked_extras.setdefault(booked.extra_id, booked)
            if first is not booked:
                first.quant += booked.quant  # an old event can hold one extra on two rows; the box says what is charged
        self.booked_extras = booked_extras
        offered = (pricelist.extras.all() if pricelist else Extra.objects.all()).filter(disappear=False)
        self.extras = list(Extra.objects.filter(Q(pk__in=offered) | Q(pk__in=booked_extras))
                           .select_related('category').order_by('category__order', 'category__name', 'name'))
        prices = {}
        if pricelist:
            prefetch_related_objects([pricelist], 'extraprice_set')  # each booked extra's price reads it too
            prices = {row.extra_id: row.cost for row in pricelist.extraprice_set.all()}

        lines_in, extras_in = {}, {}
        listed = {service.pk: service for service in services}
        every = sorted({**listed, **{line.service_id: line.service for line in self.lines}}.items())
        for line in self.lines:
            row = self._line(line, services)
            if row['service']:
                # What the field's queryset holds, without asking for it again on each line
                self.fields[row['service']].choices = [
                    (pk, str(service)) for pk, service in every
                    if pk == line.service_id or pk in listed and service.category_id == line.service.category_id]
            lines_in.setdefault(line.service.category_id, []).append(row)
        for extra in self.extras:
            extras_in.setdefault(extra.category_id, []).append(self._extra(extra, prices))
        offered_in = {service.category_id for service in listed.values()}
        self.groups, self.new_services = [], []
        for category in Category.objects.filter(pk__in=offered_in | set(lines_in) | set(extras_in)):
            extras = extras_in.get(category.pk, [])
            group = {'category': category, 'lines': lines_in.get(category.pk, []), 'extras': extras, 'new': None,
                     'booked_extras': sum(1 for extra in extras if extra['booked']),
                     'add_label': 'Add a %s service' % category.name.lower()}
            if charges and category.pk in offered_in:
                made = forms.inlineformset_factory(BaseEvent, ServiceInstance, extra=0, exclude=[])
                made.form = curry_class(NewServiceForm, event=event, category=category)
                group['new'] = made(*args, instance=event, queryset=ServiceInstance.objects.none(),
                                    prefix='new_%d' % category.pk)
                self.new_services.append(group['new'])
            self.groups.append(group)

    def _line(self, line, services):
        """The boxes for one booked service. Its service can only change to another in its category."""
        prefix = 'line_%d_' % line.pk
        row = {'line': line, 'service': None, 'remove': None, 'order': None, 'detail': None, 'answers': []}
        if self.charges:
            self.fields[prefix + 'service'] = ModelChoiceField(
                # By id: OR-ing the price list's services (joined through their prices) would list a service once
                # for every price list it is on, and choosing it would then find more than one
                queryset=Service.objects.filter(Q(pk__in=services.filter(category=line.service.category_id).values('pk'))
                                                | Q(pk=line.service_id)),
                initial=line.service_id, label="Service", widget=forms.Select(attrs={'class': 'form-select'}))
            self.fields[prefix + 'remove'] = forms.BooleanField(
                required=False, label="Remove", widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
            # Rewritten by line_order.js as the services are dragged
            self.fields[prefix + 'order'] = forms.IntegerField(
                required=False, initial=line.order, widget=forms.HiddenInput(attrs={'data-order': ''}),
                validators=ServiceInstance._meta.get_field('order').validators)  # no number the column can't hold
            row.update(service=prefix + 'service', remove=prefix + 'remove', order=prefix + 'order')
        answers = {answer.prompt_id: answer.text for answer in line.answers.all()}
        for prompt in line.service.prompts.all():
            if prompt.active or prompt.pk in answers:
                name = '%sanswer_%d' % (prefix, prompt.pk)
                self.fields[name] = forms.CharField(label=prompt.question, initial=answers.get(prompt.pk, ''),
                                                    required=False, max_length=255, disabled=not self.text)
                row['answers'].append((name, prompt))
        self.fields[prefix + 'detail'] = forms.CharField(
            label="Notes", initial=line.detail, required=False, disabled=not self.text,
            widget=forms.Textarea(attrs={'rows': 2, 'placeholder': NOTES_PLACEHOLDER}))
        if not self.charges:
            limit_length(self.fields[prefix + 'detail'], line.detail)
        row['detail'] = prefix + 'detail'
        if self.is_bound and prefix + ('service' if self.charges else 'detail') not in self.data:
            # Booked since the page was opened: it had no boxes on it, so it goes in as it is
            self.data = self.data.copy()
            self.data.update({name: self.get_initial_for_field(self.fields[name], name)
                              for name in (row['service'], row['order'], row['detail'], *(name for name, _ in row['answers']))
                              if name and name not in self.data})
        return row

    @property
    def gone(self):
        """Whether the page sent something in a box that is gone: its service was removed since, or swapped for one with
        other questions."""
        return any(text and name not in self.fields and re.match(r'line_[0-9]+_', name) for name, text in self.data.items())

    def _extra(self, extra, prices):
        """The box for one extra: a tick for a yes-or-no extra, else how many. Only for ``charges``."""
        name, booked = 'extra_%d' % extra.pk, self.booked_extras.get(extra.pk)
        price = booked.cost if booked is not None else prices.get(extra.pk, extra.cost)
        if extra.checkbox:
            field = forms.BooleanField(required=False, initial=booked is not None,
                                       widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
        else:
            field = forms.IntegerField(required=False, initial=booked.quant if booked else 0,
                                       validators=ExtraInstance._meta.get_field('quant').validators,
                                       widget=forms.NumberInput(attrs={'class': 'form-control lnl-qty', 'min': 0}))
        field.label, field.disabled = extra.name, not self.charges
        self.fields[name] = field
        return {'name': name, 'extra': extra, 'price': price, 'booked': booked}

    def is_valid(self):
        valid = super().is_valid()
        return all([formset.is_valid() for formset in self.new_services]) and valid

    def put_back(self, sent):
        """The services typed on ``sent`` too, each in its category."""
        added = {group['category']: group['new'] for group in sent.groups if group['new'] is not None}
        for group in self.groups:
            if group['new'] is not None:
                group['new'] = added.get(group['category'], group['new'])
        return super().put_back(sent)

    def saved_as(self, name):
        label, value = super().saved_as(name)
        if name.endswith('_order'):
            return "The order", "changed"
        line = next((line for line in self.lines if name.startswith('line_%d_' % line.pk)), None)
        return "%s: %s" % (line.service, label) if line else label, value

    def _drawn(self, groups):
        def bound(name):
            return name and self[name]
        return [dict(group, lines=[dict(row, service=bound(row['service']), remove=bound(row['remove']),
                                        order=bound(row['order']), detail=self[row['detail']],
                                        answers=[self[name] for name, _ in row['answers']]) for row in group['lines']],
                     extras=[dict(extra, field=self[extra['name']]) for extra in group['extras']])
                for group in groups]

    def parts(self):
        """The categories, ready to draw: their services with their boxes, the box that adds one, and their extras. A
        part's extras start open when one of them has an error; ``errors`` counts its boxes that need fixing, for the
        list of categories beside the page."""
        drawn = self._drawn(self.groups)
        for group in drawn:
            group['extras_open'] = any(extra['field'].errors for extra in group['extras'])
            boxes = [box for row in group['lines'] for box in (row['service'], row['detail'], *row['answers']) if box]
            new = group['new'].forms if group['new'] is not None and group['new'].is_bound else []
            group['errors'] = (sum(1 for box in boxes if box.errors) + (1 if group['extras_open'] else 0)
                               + sum(1 for form in new if form.errors))
        return drawn

    def save(self):
        """Make the changes, and say whether anything changed and which services now have questions to answer: new ones,
        and those changed to another service."""
        changed, to_answer = False, []

        def asks(line):
            if line.service.prompts.filter(active=True).exists():
                to_answer.append(line)

        for line in self.lines:
            if self.charges and self.cleaned_data.get('line_%d_remove' % line.pk):
                line.delete()
                changed = True
                continue
            edited = self._read_line(line)
            if self._change_service(line):
                changed = True
                asks(line)
                continue
            if edited:
                line.save()
            if self._save_answers(line) or edited:
                changed = True
        if self.charges:
            for name in self.changed_data:
                if name.startswith('extra_'):
                    changed = True
                    self._save_extra(int(name[len('extra_'):]), self.cleaned_data[name])
            last = max([line.order for line in self.lines] + [0])
            for formset in self.new_services:
                for line in formset.save(commit=False):
                    last += 1
                    line.event, line.order = self.event, last
                    line.save()
                    changed = True
                    asks(line)
        return changed, to_answer

    def _read_line(self, line):
        """Put a booked service's notes and place on it, not saved yet, and say whether either changed."""
        prefix, edited = 'line_%d_' % line.pk, False
        # A line booked since the page was opened has no boxes on it, which isn't the same as emptied ones
        if self.text and prefix + 'detail' in self.data and prefix + 'detail' in self.changed_data:
            line.detail = self.cleaned_data[prefix + 'detail']
            edited = True
        order = self.cleaned_data.get(prefix + 'order')
        if self.charges and order is not None and order != line.order:
            line.order = order
            edited = True
        return edited

    def _change_service(self, line):
        """Swap a booked service for another in its category, if one was chosen, and save it. The old service's questions
        don't fit the new one, so what was said, as it is on the page now, moves into the notes."""
        new_service = self.cleaned_data.get('line_%d_service' % line.pk)
        if not self.charges or new_service is None or new_service.pk == line.service_id:
            return False
        said, kept = {answer.prompt_id: answer.text for answer in line.answers.all()}, []
        for prompt in line.service.prompts.all():
            name = 'line_%d_answer_%d' % (line.pk, prompt.pk)
            text = self.cleaned_data.get(name) if name in self.data else said.get(prompt.pk)
            if text:
                kept.append('%s %s' % (prompt, text))
        line.detail = '\n\n'.join(part for part in [line.detail, '\n'.join(kept)] if part)
        line.answers.all().delete()
        line.service = new_service
        line.save()
        return True

    def _save_answers(self, line):
        """Save the answers that changed to a booked service's questions, and say whether any did. An emptied one goes."""
        if not self.text:
            return False
        changed = [name for name in self.changed_data
                   if name.startswith('line_%d_answer_' % line.pk) and name in self.data]
        for name in changed:
            prompt_id = int(name.rsplit('_', 1)[1])
            if self.cleaned_data[name]:
                ServiceAnswer.objects.update_or_create(line=line, prompt_id=prompt_id,
                                                       defaults={'text': self.cleaned_data[name]})
            else:
                ServiceAnswer.objects.filter(line=line, prompt_id=prompt_id).delete()
        return bool(changed)

    def _save_extra(self, extra_id, value):
        """Book, change or take away one extra. A new one goes where the page lists it, and one on two lines becomes one."""
        quant = (1 if value else 0) if isinstance(value, bool) else (value or 0)
        booked = self.booked_extras.get(extra_id)
        if not quant:
            self.event.extrainstance_set.filter(extra_id=extra_id).delete()
        elif booked is None:
            listed = [extra.pk for extra in self.extras]
            ExtraInstance.objects.create(event=self.event, extra_id=extra_id, quant=quant,
                                         order=listed.index(extra_id) + 1 if extra_id in listed else 0)
        else:
            booked.quant = quant
            booked.save()
            self.event.extrainstance_set.filter(extra_id=extra_id).exclude(pk=booked.pk).delete()


class CopyForm(forms.Form):
    """When a copy of an event or a group is, what comes along, and whether to repeat it (``events/copying.py``)."""
    name = forms.CharField(max_length=128)
    date = forms.DateField(label="Starts on", help_text='Everything moves by the same number of days, to the same '
                                                        'weekday next year.', widget=forms.DateInput(attrs={'type': 'date'}),
                           validators=[not_the_last_year])
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True).select_related('building'), label="Place",
        group_by_field="building", group_label=lambda group: group.name)
    starts_as = forms.ChoiceField(label="Status")
    visibility = forms.ChoiceField(label="Who can see it", required=False)
    rescheduled = forms.BooleanField(required=False, initial=True, label="It replaces this canceled event",
                                     help_text="Each links to the other.")
    times = forms.BooleanField(required=False, initial=True, label="Times",
                               help_text="Without them, the copy has a date and \"time not known yet\".")
    occurrences = forms.BooleanField(required=False, initial=True, label="Schedule", help_text="Setup, strike and its other "
                                     "parts. Needs the times.")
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
            self.fields['visibility'].help_text = "Public to Officers only sets every event in the group, straight away."
        else:
            self.fields['visibility'].choices = [
                (copying.USUAL, "The usual for %s: %s, once it's confirmed" % (
                    event.subtype or event.kind, Visibility(event.default_visibility).label.lower())), *Visibility.choices]
            self.fields['visibility'].initial = copying.hidden_by_hand(event)
            self.fields['visibility'].help_text = (
                "It starts hidden the way the original is. " if copying.hidden_by_hand(event) else "") + \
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
        from events.copying import AS_IT_WAS, What
        data = self.cleaned_data
        # Someone who can't choose who sees events can't un-hide one by copying it.
        return What(starts_as=data['starts_as'], positions=data.get('positions', ''),
                    visibility=data.get('visibility', AS_IT_WAS), **{
            name: data[name] for name in ('times', 'occurrences', 'places', 'lines', 'files', 'notes')})


class MakeDocumentForm(forms.Form):
    """Making an estimate or a quote when something is wrong with the price: the reason, kept in the event's history."""
    reason = forms.CharField(required=False, label="Reason", help_text="Kept in the event's history.")

    def __init__(self, *args, reason_required=False, **kwargs):
        super().__init__(*args, **kwargs)
        if reason_required:
            self.fields['reason'].required = True
        else:
            del self.fields['reason']
        self.helper = FormHelper()
        self.helper.form_tag = False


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
    """One file on an event, or a link to one, with a note. The services a file is for are not asked any more; the ones
    tagged before stay, and the workorder still marks them."""

    def __init__(self, event, *args, **kwargs):
        self.event = event
        super().__init__(*args, **kwargs)

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.event = self.event
        if commit:
            obj.save()
            self.save_m2m()
        return obj

    class Meta:
        model = EventAttachment
        fields = ('attachment', 'link', 'note')
        widgets = {'note': forms.Textarea(attrs={'rows': 2, 'placeholder': 'What it is, such as Stage plot'})}


class PullItemForm(forms.ModelForm):
    """One line of a pull list. It can be pulled from any place that holds gear, and keeps one that no longer does.

    ``priced`` is for an event whose kind is priced item by item: the line has a price too, which only someone who can
    change what the client pays (``adjust_event_charges``) may set, so for anyone else it is shown but can't be changed
    (``may_price``), and a Back box beside Pulled. They can't change how many there are of a line that has a price, or
    remove it, either. On any other event the line has neither. A saved line's Pulled and Back are ticked on the event's
    page, never here, so saving the table can't undo what was ticked since it was opened.
    """

    def __init__(self, *args, priced=False, may_price=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.price_is_fixed = priced and not may_price and self.instance.charged
        if not priced:
            for name in ('unit_price', 'per', 'periods', 'returned'):
                del self.fields[name]
        else:
            self.fields['unit_price'].widget.attrs.update({'min': 0, 'step': '0.01'})
            self.fields['periods'].widget.attrs['placeholder'] = 'From dates'
            if not may_price:
                for name in ('unit_price', 'per', 'periods'):
                    self.fields[name].disabled = True
                self.fields['quantity'].disabled = self.price_is_fixed
        for name in ('pulled', 'returned'):
            if self.instance.pk and name in self.fields:
                self.fields[name].disabled = True
        self.fields['source'].queryset = Location.objects.filter(
            Q(holds_equipment=True) | Q(pk=self.instance.source_id)).order_by('name')
        self.fields['source'].empty_label = "Not said"

    def clean(self):
        cleaned = super().clean()
        if self.price_is_fixed and cleaned.pop('DELETE', False):
            # Taken out of what was sent too: the formset passes over the errors of a line it is told to remove
            self.data = self.data.copy()
            del self.data[self.add_prefix('DELETE')]
            self.add_error(None, "This line has a price, so only an officer, or a crew chief before the review, can "
                                 "remove it.")
        return cleaned

    @classmethod
    def for_adding(cls, event):
        """The short form under the event's pull list: how many, what, and from where, which starts at the place of the
        line added last."""
        last = event.pull_list.exclude(source=None).order_by('-pk').first()
        form = cls(prefix='pull', initial={'source': last.source_id if last else None})
        form.fields['quantity'].widget.attrs.update({'class': 'form-control', 'min': 1})
        form.fields['item'].widget.attrs.update({'class': 'form-control', 'placeholder': 'What to bring'})
        form.fields['source'].widget.attrs.update({'class': 'form-select'})
        form.fields['source'].empty_label = "Pull from…"
        return form

    class Meta:
        model = PullItem
        fields = ('quantity', 'item', 'source', 'note', 'unit_price', 'per', 'periods', 'pulled', 'returned')


class RentalForm(forms.ModelForm):
    """One sub-rental row: gear LNL hires in for the event."""

    class Meta:
        model = Rental
        fields = ('name', 'cost', 'quantity', 'rental_fee_applied')


class ExtraForm(forms.ModelForm):
    """One extra row in a 2012 event's extras formset. A 2019 event's extras are on its services page."""

    class Meta:
        model = ExtraInstance
        fields = ('extra', 'quant')

    extra = GroupedModelChoiceField(
        queryset=Extra.objects.filter(disappear=False),
        group_by_field="category",
        group_label=lambda group: group.name,
    )


class NewServiceForm(forms.ModelForm):
    """A service added on the services page under its category (``category``): the service, from those the event's price
    list has in that category, and a short note. Its questions come once it is saved."""

    def __init__(self, event, *args, category, **kwargs):
        self.event = event
        super().__init__(*args, **kwargs)
        self.fields['service'].queryset = Service.objects.filter(
            pk__in=services_offered(event).filter(category=category).values('pk'))

    def save(self, commit=True):
        line = super().save(commit=False)
        line.event = self.event
        if commit:
            line.save()
        return line

    class Meta:
        model = ServiceInstance
        fields = ('service', 'detail')
        widgets = {'detail': forms.Textarea(attrs={'rows': 2, 'class': 'form-control', 'placeholder': NOTES_PLACEHOLDER})}

    service = ModelChoiceField(queryset=Service.objects.none(), empty_label="Choose a service",
                               widget=forms.Select(attrs={'class': 'form-select'}))


class EventOccurrenceForm(forms.ModelForm):
    """One part of a multi-part event: name, start, end, a place of its own if it has one, and whether it shows on
    calendars."""

    class Meta:
        model = EventOccurrence
        fields = ('name', 'start', 'end', 'location', 'display_on_cal')

    start = SplitDateTimeField()
    end = SplitDateTimeField()
    location = GroupedModelChoiceField(
        queryset=Location.objects.all(), required=False, group_by_field="building", group_label=lambda group: group.name)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_place(self, Q(show_in_wo_form=True) | Q(setup_only=True))

    def clean(self):
        cleaned = super().clean()
        check_order(self, 'start', 'end')
        return cleaned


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
        self.helper.layout = Layout(*layout, FormActions(Submit('save', 'Send answers')))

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
        super().__init__(*args, **kwargs)
        keep_place(self, Q(setup_only=True))

    def clean(self):
        cleaned = super().clean()
        check_order(self, 'hour_start', 'hour_end', "If it ends at midnight, put 11:59 PM.")
        return cleaned

    class Meta:
        model = OfficeHour
        fields = ('day', 'location', 'hour_start', 'hour_end')
        labels = {'hour_start': "Start time", 'hour_end': "End time"}  # the model's names are in Title Case


class CrewCheckinForm(forms.Form):
    """Pick the event to check in to, or to open bulk check-in for (``title`` says which, and names the button), from
    the events on now. With one, it is already picked."""

    def __init__(self, *args, events, title, **kwargs):
        super().__init__(*args, **kwargs)
        options = [(str(event.pk), event.event_name) for event in events]
        self.fields['event'] = forms.ChoiceField(choices=options, label="Select event", widget=forms.RadioSelect,
                                                 initial=options[0][0] if len(options) == 1 else None)
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            Field('event'),
            FormActions(Submit('save', 'Check in' if title == 'Check in' else 'Open', css_class='w-100')))


class CrewCheckoutForm(forms.Form):
    """Check-out, step one: when you came and when you left. A check-out in the future is refused."""
    checkin = SplitDateTimeField(required=True, label="Came")
    checkout = SplitDateTimeField(required=True, label="Left")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            HTML('<h2 class="h3 mb-3">Does this look correct?</h2>'),
            Field('checkin', css_class="mb-2"),
            Field('checkout', css_class="mb-2"),
            FormActions(Submit('save', 'Next', css_class='w-100')))

    def clean(self):
        cleaned_data = super().clean()
        came, left = cleaned_data.get('checkin'), cleaned_data.get('checkout')
        if left and left > timezone.now():
            raise ValidationError('Ha, nice try. Unless you\'ve figured out time travel, you cannot submit a '
                                  'checkout time in the future.')
        if came and left and left < came:
            raise ValidationError("You can't have left before you came.")
        return cleaned_data


class CheckoutHoursForm(forms.Form):
    """What someone's time on an event went on, one box for each category and one for General, adding up to ``total_hrs``.
    ``split`` fills them in. It is step two of checking out, with ``retime`` to go back to step one, and the page that shares
    hours out again afterwards."""

    def __init__(self, *args, categories, total_hrs, split=None, retime=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.total_hrs = total_hrs
        self.categories = {'hours_%d' % category.pk: category for category in categories}
        self.categories['hours_general'] = None
        split = split or {}
        for name, category in self.categories.items():
            self.fields[name] = forms.DecimalField(
                label=category.name if category else 'General', required=False, min_value=0, decimal_places=2,
                initial=split.get(category),
                widget=forms.NumberInput(attrs={'step': '0.25', 'inputmode': 'decimal'}))
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form"
        self.helper.form_method = "post"
        self.helper.layout = Layout(
            HTML('<h2 class="h3">What did you work on?</h2>'
                 '<p>You were here for <strong>%s</strong>. Split that between what you helped with. General is '
                 'for anything else.</p>' % self.total_words),
            *self.categories,
            FormActions(Submit('save', 'Check out' if retime else 'Save', css_class='w-100')))
        if retime:
            self.helper.layout.append(HTML('<p class="mt-3 text-center"><a href="?again=1">Change the times</a></p>'))

    @property
    def total_words(self):
        """The total as people say it, such as "1 hour" or "2.5 hours"."""
        return '%s hour%s' % (format(self.total_hrs.normalize(), 'f'), '' if self.total_hrs == 1 else 's')

    def split(self):
        """``{category or None: hours}`` for what was filled in."""
        return {category: self.cleaned_data[name] for name, category in self.categories.items()
                if self.cleaned_data.get(name)}

    def clean(self):
        cleaned_data = super().clean()
        if not self.errors and sum(self.split().values()) != self.total_hrs:
            raise ValidationError('These have to add up to %s.' % self.total_words)
        return cleaned_data


class BulkCheckinForm(forms.Form):
    """The ID swipe box for checking crew in and out at the door, with the result of the last swipe above it. The
    box is a password field so the ID number isn't shown on screen."""
    # A phone shows its number pad, and no browser offers to save an ID number as a password
    secure_widget = forms.PasswordInput(attrs={'autofocus': 'autofocus', 'inputmode': 'numeric', 'autocomplete': 'off'})
    id = forms.IntegerField(required=True, label="Scan or swipe WPI ID", widget=secure_widget)

    #: What to say after a swipe: the alert's color and its words.
    RESULTS = {
        'checkin-success': ('success', "Welcome {{ form.user_name }}"),
        'checkin-fail': ('danger', "Not checked in. They are checked in to another event."),
        'not-involved': ('warning', "Not checked in. Only the people working on this event can check in to it. A crew "
                                    "chief can add their hours afterwards."),
        'checkout-success': ('success', "Bye. Thanks for your help!"),
        'fail': ('danger', "Invalid ID"),
    }

    def __init__(self, *args, **kwargs):
        result = kwargs.pop('result')
        # Names are people's own words, so the page escapes them rather than building them into a template
        self.event_name, self.user_name = kwargs.pop('event'), kwargs.pop('user_name')
        self.helper = FormHelper()
        self.helper.form_class = "lnl-checkin-form lnl-bulk-checkin"
        self.helper.form_method = 'post'
        self.helper.form_action = ""
        output = HTML("")
        if result:
            color, words = self.RESULTS.get(result, ('danger', "An unknown error occurred."))
            output = HTML('<div class="alert alert-%s lnl-bulk-result" role="status">%s</div>' % (color, words))
        # The result sits above the box, where the keyboard of a phone or tablet doesn't cover it.
        self.helper.layout = Layout(
            output,
            Field('id'),
            FormActions(Submit('save', 'Check in', css_class="d-none")),
        )
        super().__init__(*args, **kwargs)
