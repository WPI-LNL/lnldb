"""Forms for people: LNL's radios and members', the repeater guidelines, login, the profile form, adding an account,
Preferences and officer photos."""
import json
import re

from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Div, Field, Layout, Row, Submit
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db import transaction
from django.db.models import Q
from django import forms
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.functional import cached_property

from ajax_select.fields import AutoCompleteSelectField

from data.forms import FieldAccessForm, FieldAccessLevel, LinesModelFormSet, Section
from data.since_opened import SinceOpened
from helpers.moves import TickedMoveForm
from meetings.models import MeetingType
from . import graph, radios
from .mdc import members_by_mdc
from .models import Officer, ProfilePhoto, Radio, event_fields, mdc_key, UserPreferences


class _Opened(forms.CharField):
    """What a row's boxes held when the page was opened. Never a change to the row."""
    widget = forms.HiddenInput

    def has_changed(self, initial, data):
        return False


class RadioForm(SinceOpened, forms.ModelForm):
    """One of LNL's own radios. Its MDC can't be one a member already sends, since radios use the first four characters
    and couldn't tell the two apart. ``RadioFormSet`` checks the radios against each other. Each row
    carries its own marks of what it held (``opened``), and a box that was changed since is one to fix, once."""
    KEEP_OTHERS = True

    opened = _Opened(required=False)

    class Meta:
        model = Radio
        fields = ('name', 'mdc', 'checkout', 'notes')

    def __init__(self, *args, table=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.table = table  # the RadioFormSet it is a row of, which reads the members once for every row
        self.fields['name'].required = self.fields['mdc'].required = True  # blank only on members' radios
        self.initial['opened'] = json.dumps(self._marks)

    @property
    def _marks(self):
        return {name: held for name, held in super()._marks.items() if name != 'opened'}

    @cached_property
    def opened_with(self):
        return self.data.get(self.add_prefix('opened'), '') if self.is_bound else self.initial['opened']

    def clean(self):
        data = super().clean()
        if self.held_back():
            for name in self.overtaken:
                self.add_error(name, "Changed while you had the page open. It is now: %s. Save again to keep yours."
                               % (self.saved_as(name)[1] or "empty"))
            self.data = self.data.copy()
            self.data[self.add_prefix('opened')] = self.initial['opened']
        return data

    def clean_mdc(self):
        mdc = self.cleaned_data['mdc'].strip()
        key = mdc_key(mdc)
        members = (self.table.members_by_mdc if self.table else members_by_mdc()).get(key)
        if members:
            raise forms.ValidationError("%s already has %s. Change theirs first if it is moving to this radio." % (
                ' and '.join(members), key))
        return mdc

    def validate_unique(self):
        # Not against the saved MDCs: one may be moving away in the same save (RadioFormSet).
        try:
            self.instance.validate_unique(exclude=self._get_validation_exclusions() | {'mdc'})
        except forms.ValidationError as error:
            self._update_errors(error)


class RadioFormSet(LinesModelFormSet):
    """The Edit radios table. No two radios may share an MDC, judged by what the table holds after the save, so an MDC
    can move from one radio to another, or two can swap, in one save. A radio that is out, or has a log, can't be
    removed, so the log keeps what happened to it; untick *Can be checked out* instead."""

    def validate_unique(self):
        """MDC is a radio's only unique field, and ``clean`` checks it more strictly (the first four characters)."""

    @cached_property
    def members_by_mdc(self):
        return members_by_mdc()

    def get_form_kwargs(self, index):
        return {**super().get_form_kwargs(index), 'table': self}

    def clean(self):
        super().clean()
        rows = [(form, mdc_key(form.cleaned_data['mdc']), form.cleaned_data.get('name') or 'Another radio')
                for form in self.forms if form not in self.deleted_forms and form.cleaned_data.get('mdc')]
        # A radio added since this table was opened isn't one of its rows, and its MDC is taken all the same.
        held = [form.instance.pk for form in self.forms if form.instance.pk]
        rows += [(None, mdc_key(mdc), name or 'Another radio') for name, mdc in
                 Radio.objects.lnl().exclude(pk__in=held).values_list('name', 'mdc') if mdc_key(mdc)]
        for form, key, name in rows:
            others = [other_name for other, other_key, other_name in rows if other is not form and other_key == key]
            if form and others:
                form.add_error('mdc', "%s has %s too. Radios only read the first four characters." % (
                    ' and '.join(others), key))
        kept = [form.instance.name for form in self.deleted_forms
                if form.instance.pk and (form.instance.holder_id or form.instance.moves.exists())]
        if kept:
            raise forms.ValidationError("%s can't be removed, since the radio log has it. Untick Can be checked out "
                                        "instead." % ' and '.join(kept))

    @transaction.atomic
    def save(self, commit=True):
        # MDCs are unique in the database, so free each one that is moving or going before any radio takes it.
        for form in self.initial_forms:
            if form.instance.pk and (form in self.deleted_forms or 'mdc' in form.changed_data):
                Radio.objects.filter(pk=form.instance.pk).update(mdc='~%d' % form.instance.pk)
        return super().save(commit)


class RadioMoveForm(TickedMoveForm):
    """Checking a radio out or in, with the other radios in the charger, which start unticked so each is looked for;
    or handing it off, to whom."""
    in_charger = forms.ModelMultipleChoiceField(
        Radio.objects.none(), required=False, widget=forms.CheckboxSelectMultiple,
        label="Tick each radio you can see in the charger",
        help_text="Any not ticked show as missing until a later check finds them.")
    ticks = 'in_charger'

    def __init__(self, radio, kind, *args, **kwargs):
        super().__init__(radios.expected_in_charger(radio), kind, *args, **kwargs)

    def clean_to(self):
        to = self.cleaned_data['to']
        if not radios.may_hold(to):
            raise forms.ValidationError("%s may not use LNL's radios or hasn't agreed to the repeater guidelines." % to)
        return to


#: The link to the guidelines, for a layout's ``HTML``, which is drawn as a template.
GUIDELINES_LINK = ('{% load lnldb_tags %}{% club_details as club %}<a href="{{ club.repeater_guidelines_url }}" '
                   'target="_blank" rel="noopener">LNL Repeater Guidelines<span class="visually-hidden"> (opens in a new tab)</span></a>')
#: Django's own, without the "Required." that the label's star already says.
USERNAME_HELP = "150 characters or fewer. Letters, digits and @/./+/-/_ only."
#: A section heading inside a form of the new member wizard.
SECTION_HEADING = '<h2 class="border-bottom pb-1 mt-4 mb-3">%s</h2>'


class RepeaterAgreementForm(forms.Form):
    """Agreeing to the LNL Repeater Guidelines, or not now (docs/plans/radios.md, R10 and R12): an onboarding step,
    and its own page for agreeing later."""
    answer = forms.ChoiceField(label="Do you agree?", widget=forms.RadioSelect,
                               choices=((get_user_model().AGREED, "I agree"), (get_user_model().NOT_NOW, "Not now")))

    def __init__(self, *args, onboarding=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = not onboarding
        self.helper.disable_csrf = onboarding
        text = HTML(
            '%s<p>To use LNL&rsquo;s radios and repeater, read the %s.</p><p>By agreeing, I acknowledge that I have read, fully understood, and will abide by the '
            'LNL Repeater Guidelines. I understand that my LNL repeater access can be revoked under the guidelines or '
            'at the discretion of the LNL Executive Board at any time.</p>' % (
                SECTION_HEADING % 'Radios' if onboarding else '', GUIDELINES_LINK))
        if onboarding:
            # A link, not a menu path: Associates don't have the Radios menu yet, but may open this page
            self.fields['answer'].help_text = format_html('You can agree later on the <a href="{}">repeater guidelines page</a>.',
                                                          reverse('accounts:radio-agreement'))
        self.helper.layout = Layout(text, 'answer', *([] if onboarding else [FormActions(Submit('save', 'Save answer'))]))

    def save(self):
        pass  # the wizard saves every step's form; the answer is saved with radios.record_agreement


class MemberRadioForm(forms.ModelForm):
    """A member adding their own radio (R15), with the paper form's acknowledgment, which also records their agreement
    to the repeater guidelines if they hadn't given it."""
    note = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 2}),
                           help_text="Anything the Repeater Manager should know.")
    agree = forms.BooleanField(label="I agree")

    class Meta:
        model = Radio
        fields = ('manufacturer', 'radio_model', 'serial', 'needs_help')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('manufacturer', 'radio_model', 'serial'):
            self.fields[name].required = True
        self.helper = FormHelper()
        self.helper.layout = Layout(
            'manufacturer', 'radio_model', 'serial', 'needs_help', 'note',
            HTML('<p class="mt-3">By ticking below, I acknowledge that I have read, fully understood, and will abide by '
                 'the %s. I understand that my LNL '
                 'repeater access can be revoked under the guidelines or at the discretion of the LNL Executive Board '
                 'at any time. The information I have provided above is accurate and complete.</p>'
                 % GUIDELINES_LINK),
            'agree', FormActions(Submit('save', 'Add radio')))


class RadioNoteForm(forms.Form):
    """A note on retiring a radio, or on the Repeater Manager's decision. ``kind`` is the button's class: Decline and
    Retire aren't blue."""
    note = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, *args, button='Approve', kind=Submit, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('note', FormActions(kind('save', button)))


class RadioTransferForm(RadioNoteForm):
    """The owner asking to give their radio to another member."""
    to = AutoCompleteSelectField('Members', label="Transfer it to")

    def __init__(self, radio, *args, **kwargs):
        super().__init__(*args, button='Ask to transfer', **kwargs)
        self.radio = radio
        self.helper.layout.insert(0, 'to')

    def clean_to(self):
        to = self.cleaned_data['to']
        if not radios.may_transfer_to(to, self.radio):
            raise forms.ValidationError("They need to be in LNL and to have agreed to the repeater guidelines.")
        return to


class LoginForm(AuthenticationForm):
    """The local login form (for accounts with an LNLDB password)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.add_input(Submit('submit', 'Log in', css_class="w-100"))


class UserEditForm(SinceOpened, FieldAccessForm):
    """A person's profile form. Who can change what (``FieldAccess``):

    - the person themselves, unless their account is locked: their name, email and contact details, WPI box, class year,
      nickname and pronouns, and their WPI ID while it is blank;
    - someone with ``accounts.change_user``: another person's name, contact details, WPI box, class year and WPI ID,
      and their email when ``User.may_change_login`` allows it (a superuser's, an officer's or that of anyone with an LNLDB
      password is theirs or a superuser's to change);
    - ``accounts.change_membership``: groups, away date and officer title;
    - ``accounts.edit_mdc``: the radio ID and the repeater guidelines answer (the Repeater Manager), but not a locked
      person's own, nor their own answer once it is Revoked.

    On someone else's profile, a person with only the last two gets only the fields they may change. A username shows and
    nobody but a superuser changes it. A membership field that someone may not change is left out, but their away date
    when they have one, since the profile doesn't show it. People outside LNL never see the student and internal fields.
    Choosing an officer title moves that position (and its photo) to this person. Whoever may change the name has to
    give a first name.
    """
    KEEP_OTHERS = True

    title = forms.ModelChoiceField(queryset=Officer.objects.filter(user__isnull=True), required=False,
                                   label="Officer title")

    def __init__(self, *args, **kwargs):
        request_user = kwargs['request_user']
        instance_user = kwargs['instance']
        self.helper = FormHelper()
        about = ['first_name', 'last_name', 'username', 'email', 'nickname', 'pronouns']
        if instance_user == request_user or request_user.is_superuser:
            about.append(HTML("""<p class="mb-3">
            <a class="lnl-section-more" href="{% url 'accounts:password' object.pk %}">Set an LNLDB password</a></p>"""))
        # In parts, listed beside the form (data.forms.Section), as every form in parts is.
        layout = [
            HTML("{% include 'partials/_since_opened.html' %}"),
            HTML("{% include 'partials/_form_refused.html' with what='The profile' own_errors=True %}"),
            Section("Name and login", *about),
            Section("Contact", Field('phone', data_lnl_phone="true"), Field('addr', rows=3)),
        ]
        if request_user.is_lnl:
            layout.extend([
                Section("Student", 'wpibox', 'class_year', 'student_id'),
                Section("Membership", 'title', 'mdc', 'repeater_agreement', 'groups', 'away_exp'),
            ])
        layout.append(FormActions(Submit('save', 'Save changes'), css_class='lnl-form-actions lnl-form-actions-sticky'))
        self.helper.layout = Layout(*layout)
        super().__init__(*args, **kwargs)

        if not self.fields['first_name'].disabled:
            self.fields['first_name'].required = True
        self.fields['title'].queryset = Officer.objects.filter(Q(user__isnull=True) | Q(user=instance_user))
        self.fields['title'].initial = Officer.objects.filter(user=instance_user).first()

        if request_user != instance_user and not request_user.has_perm('accounts.change_user', instance_user):
            for name in [name for name, field in self.fields.items() if field.disabled]:
                del self.fields[name]
        for name in ('title', 'mdc', 'repeater_agreement', 'groups', 'away_exp'):
            if name in self.fields and self.fields[name].disabled and not (name == 'away_exp' and instance_user.away_exp):
                del self.fields[name]
        if 'username' in self.fields:
            self.fields['username'].help_text = '' if self.fields['username'].disabled else USERNAME_HELP
        if request_user != instance_user and 'email' in self.fields and self.fields['email'].disabled:
            self.fields['email'].help_text = "Only they or the Webmaster can change it."

    def clean_student_id(self):
        """One ID, one account, and nine digits as typed (a number would drop its leading zeros). The directory's can be
        shorter, so one left as it was still saves. A member who leaves it blank gets their ID from WPI's servers, when
        ``SYNC_STUDENT_ID`` is on."""
        typed = str(self.data.get(self.add_prefix('student_id')) or '').strip()
        if 'student_id' in self.changed_data and typed and not re.fullmatch('[0-9]{9}', typed):
            raise forms.ValidationError("A WPI ID has nine digits.")
        return graph.wpi_id_for_form(self.instance, self.cleaned_data.get('student_id'), lookup=self.instance.is_lnl)

    def save(self, commit=True):
        if 'repeater_agreement' in self.changed_data:
            self.instance.repeater_agreed_on = timezone.localdate() \
                if self.instance.repeater_agreement == self.instance.AGREED else None
        super().save(commit)

        if 'title' in self.changed_data:
            held = Officer.objects.filter(user=self.instance).first()
            if held:
                held.vacate()
            if self.cleaned_data['title']:
                Officer.objects.get(pk=self.cleaned_data['title'].pk).give_to(self.instance)
        return self.instance

    class Meta:
        model = get_user_model()
        fields = ['username', 'email', 'first_name', 'last_name', 'nickname', 'pronouns', 'groups', 'addr',
                  'wpibox', 'mdc', 'repeater_agreement', 'phone', 'class_year', 'student_id', 'away_exp', 'title']
        # Sentence case, as every label on the site; the model's own names stay for the admin.
        labels = {'phone': "Phone number", 'addr': "Address or office", 'student_id': "WPI ID",
                  'wpibox': "WPI box number", 'away_exp': "Away until", 'mdc': "MDC"}
        # In place of Django's line about permissions, written for the admin
        help_texts = {'groups': "Active, Officer, Associate, Away, Inactive and Alumni are memberships. "
                                "The rest give extra permissions."}
        widgets = {'groups': forms.CheckboxSelectMultiple}

    class FieldAccess:
        thisisme = FieldAccessLevel(
            lambda user, instance: (user == instance) and not user.locked,
            enable=('email', 'first_name', 'last_name', 'addr', 'wpibox', 'phone', 'class_year', 'nickname',
                    'pronouns')
        )
        hasperm = FieldAccessLevel(
            lambda user, instance: (user != instance) and user.has_perm('accounts.change_user', instance),
            enable=('first_name', 'last_name', 'addr', 'wpibox', 'phone', 'class_year')
        )
        edit_email = FieldAccessLevel(
            lambda user, instance: ((user != instance) and user.has_perm('accounts.change_user', instance)
                                    and user.may_change_login(instance)),
            enable=('email',)
        )
        edit_groups = FieldAccessLevel(
            lambda user, instance: not (user == instance and user.locked) and
            user.has_perm('accounts.change_membership', instance),
            enable=('groups', 'away_exp', 'title')
        )
        edit_mdc = FieldAccessLevel(
            lambda user, instance: not (user == instance and user.locked) and
            user.has_perm('accounts.edit_mdc', instance),
            enable=('mdc',)
        )
        edit_repeater = FieldAccessLevel(
            lambda user, instance: user.has_perm('accounts.edit_mdc', instance) and not (
                user == instance and (user.locked or instance.repeater_agreement == instance.REVOKED)),
            enable=('repeater_agreement',)
        )
        edit_student_id = FieldAccessLevel(
            # One already on record changes only with accounts.change_user; your own can be filled in while blank.
            lambda user, instance: not (user == instance and user.locked) and (
                user.has_perm('accounts.change_user', instance) or (user == instance and not instance.student_id)),
            enable=('student_id',)
        )
        unaffiliated = FieldAccessLevel(
            lambda user, instance: not user.is_lnl,
            exclude=('wpibox', 'class_year', 'student_id', 'mdc', 'groups',)
        )


class UserAddForm(UserCreationForm):
    """Make an account by hand. Rarely needed: accounts are made when someone first logs in with WPI, or is
    picked from the WPI directory. Only a superuser gets the password boxes, as on the page that sets someone
    else's password (``views.PasswordSetView``), and may leave them empty: the person then logs in with WPI."""
    error_messages = {
        'password_mismatch': "The two password fields didn't match.",
    }

    class Meta:
        model = get_user_model()
        fields = ['username', 'email', 'first_name', 'last_name']

    def __init__(self, request_user, *args, **kwargs):
        self.base_fields['password1'].required = False
        self.base_fields['password2'].required = False
        self.helper = FormHelper()
        self.helper.form_method = 'post'
        self.helper.form_action = ''

        self.helper.layout = Layout(
            HTML('<div class="alert alert-warning">An account is made automatically the first time someone logs in '
                 'with their WPI account, or when hours or attendance are entered for them. Use this form only when '
                 'that is broken.</div>'),
            Row(Div('first_name', css_class='col-md-6'),
                Div('last_name', css_class='col-md-6')),
            'username',
            'email',
            Row(Div('password1', css_class='col-md-6'),
                Div('password2', css_class='col-md-6')) if request_user.is_superuser else
            HTML('<p class="text-body-secondary">They log in with their WPI Microsoft account. For someone without one, '
                 'ask the Webmaster to set a password on their profile.</p>'),

            FormActions(
                Submit('save', 'Add user'),
            )
        )
        super().__init__(*args, **kwargs)
        self.fields['username'].help_text = USERNAME_HELP
        if not request_user.is_superuser:
            del self.fields['password1'], self.fields['password2']

    # Passwords are optional: __init__ makes both boxes not required, and Django's own
    # validate_passwords only complains when both are filled in and differ.

    def save(self, commit=True):
        """Save the account with the password typed, or an unusable one if none was. Skips UserCreationForm's save, which
        expects one."""
        user = forms.ModelForm.save(self, commit=False)
        user.set_password(self.cleaned_data.get('password1') or None)
        if commit:
            user.save()
        return user


#: Changes to these always notify the chiefs of an event; the rest are each person's choice.
EVENT_FIELDS_ALWAYS = ['location', 'datetime_setup_complete', 'datetime_start', 'datetime_end']
#: How the preferences page names each event field.
EVENT_FIELD_LABELS = {
    'event_name': 'Name', 'event_status': 'Status', 'description': 'Description', 'location': 'Location',
    'contact': 'Requester', 'lnl_contact': 'LNL contact', 'billing_org': 'Payer',
    'datetime_setup_complete': 'Setup complete by', 'datetime_start': 'Starts', 'datetime_end': 'Ends',
    'internal_notes': 'Internal notes', 'billed_in_bulk': 'Billed in bulk', 'org': 'Client',
    'services': 'Services and extras',
}


class UserPreferencesForm(forms.ModelForm):
    """
    How LNLDB reaches someone: by email, Slack or both, for each kind of notification; which changes to an event
    they hear about; and which meetings send them a calendar invite. Drawn by preferences.html as one table.

    Report reminders and event changes are stored as one value (email, slack or all), so at least one of their two
    boxes must be ticked. Calendar invites are on while any meeting type is ticked, or *Every kind of meeting*, which
    takes in kinds made later and keeps the ticked kinds for when it is unticked.
    """
    cc_add_email = forms.BooleanField(required=False)
    cc_add_slack = forms.BooleanField(required=False)
    cc_report_email = forms.BooleanField(required=False)
    cc_report_slack = forms.BooleanField(required=False)
    event_edit_email = forms.BooleanField(required=False)
    event_edit_slack = forms.BooleanField(required=False)
    event_edited_field_subscriptions = forms.MultipleChoiceField(
        choices=[(key, EVENT_FIELD_LABELS.get(key, label)) for key, label in event_fields
                 if key not in EVENT_FIELDS_ALWAYS],
        required=False, widget=forms.CheckboxSelectMultiple)
    meeting_invite_subscriptions = forms.ModelMultipleChoiceField(
        queryset=MeetingType.objects.filter(archived=False).order_by('name'), required=False,
        widget=forms.CheckboxSelectMultiple)
    meeting_invites_all = forms.BooleanField(required=False, label='Every kind of meeting, new kinds too')
    crew_invites = forms.BooleanField(required=False, label="Events I'm on the crew of")
    ignore_user_action = forms.BooleanField(required=False)

    class Media:
        js = ('js/meeting-invites.js',)

    class Meta:
        model = UserPreferences
        fields = ('event_edited_field_subscriptions', 'meeting_invite_subscriptions', 'meeting_invites_all',
                  'crew_invites', 'ignore_user_action')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        prefs = self.instance
        if not prefs.user.has_perm('meetings.view_mtg'):  # the kinds send_invite would send them
            kinds = self.fields['meeting_invite_subscriptions']
            kinds.queryset = kinds.queryset.filter(public_calendar=True)
        added = list(prefs.cc_add_subscriptions or [])
        self.initial.update({
            'cc_add_email': 'email' in added, 'cc_add_slack': 'slack' in added,
            'cc_report_email': prefs.cc_report_reminders in ('email', 'all'),
            'cc_report_slack': prefs.cc_report_reminders in ('slack', 'all'),
            'event_edit_email': prefs.event_edited_notification_methods in ('email', 'all'),
            'event_edit_slack': prefs.event_edited_notification_methods in ('slack', 'all'),
            'event_edited_field_subscriptions': [f for f in (prefs.event_edited_field_subscriptions or [])
                                                 if f not in EVENT_FIELDS_ALWAYS],
        })
        if self.is_bound and self.data.get(self.add_prefix('meeting_invites_all')):
            # The page locks the kinds while every kind is ticked, so none were sent; drawn again after an error,
            # they show the saved ones, which unticking every kind brings back
            self.data = self.data.copy()
            self.data.setlist(self.add_prefix('meeting_invite_subscriptions'),
                              [str(pk) for pk in self.saved_kinds()])

    def clean(self):
        """Report reminders and event changes have no "off", so each needs email, Slack or both. With every kind of
        meeting ticked, the kinds already saved are kept, since the page locks those boxes (``meeting-invites.js``).
        A saved kind the page doesn't offer, such as an archived one, is always kept."""
        data = super().clean()
        if not self.fields['meeting_invite_subscriptions'].queryset.exists():
            # The page draws no "every kind" box when it has no kinds to offer, so a missing tick says nothing.
            data['meeting_invites_all'] = self.instance.meeting_invites_all
        kept = MeetingType.objects.filter(pk__in=self.saved_kinds())
        if data.get('meeting_invites_all'):
            data['meeting_invite_subscriptions'] = list(kept)
        elif 'meeting_invite_subscriptions' in data:
            offered = self.fields['meeting_invite_subscriptions'].queryset.values('pk')
            data['meeting_invite_subscriptions'] = [*data['meeting_invite_subscriptions'],
                                                    *kept.exclude(pk__in=offered)]
        for key, what in (('cc_report', 'Report reminders'), ('event_edit', 'Event changes')):
            if not data.get(key + '_email') and not data.get(key + '_slack'):
                self.add_error(key + '_email', '%s need email, Slack or both.' % what)
        return data

    def saved_kinds(self):
        """The meeting kinds the person has saved, kept while every kind is ticked."""
        prefs = self.instance
        if not prefs.pk:
            return []
        return list(prefs.meeting_invite_subscriptions.values_list('pk', flat=True))

    @staticmethod
    def _method(email, slack):
        """Two tick boxes as the stored value: ``all``, ``email`` or ``slack``."""
        return 'all' if email and slack else 'email' if email else 'slack'

    def save(self, commit=True):
        """Turn the tick boxes back into the stored values; the always-sent event fields are added back."""
        prefs = super().save(commit=False)
        data = self.cleaned_data
        prefs.cc_add_subscriptions = [c for c in ('email', 'slack') if data['cc_add_' + c]]
        prefs.cc_report_reminders = self._method(data['cc_report_email'], data['cc_report_slack'])
        prefs.event_edited_notification_methods = self._method(data['event_edit_email'], data['event_edit_slack'])
        prefs.event_edited_field_subscriptions = list(data['event_edited_field_subscriptions']) + EVENT_FIELDS_ALWAYS
        if commit:
            prefs.save()
            self.save_m2m()
        return prefs

    def always_fields(self):
        """The names of the event fields every chief is always told about, for the page's fixed ticks."""
        return [EVENT_FIELD_LABELS[key] for key in EVENT_FIELDS_ALWAYS]


class OfficerPhotoForm(forms.ModelForm):
    """Upload or remove an officer's headshot."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.layout = Layout(
            'img',
            FormActions(
                Submit('save', 'Save changes'),
                *([HTML('<input type="submit" name="save" value="Remove" class="btn btn-link text-danger" '
                        'data-confirm="Remove this photo?" data-confirm-button="Remove" data-confirm-danger>')]
                  if kwargs.get('instance') else []))
        )
        super().__init__(*args, **kwargs)

    class Meta:
        model = ProfilePhoto
        fields = ['img']
        labels = {'img': "Photo"}
