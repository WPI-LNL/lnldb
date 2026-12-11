"""Projection forms: projectionists, PITs, PIT requests, and adding a term's showings."""
from __future__ import division
import datetime

from ajax_select.fields import (AutoCompleteSelectField, AutoCompleteSelectMultipleField)
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Field, Layout, Submit, Hidden
from django import forms
from django.contrib.auth import get_user_model
from django.forms.models import inlineformset_factory
from django.utils import timezone

from events.fields import GroupedModelChoiceField
from events.models import Event2019, EventKind, Location, Service
from projection.models import PitInstance, PITLevel, Projectionist, PitRequest


class ProjectionistUpdateForm(forms.ModelForm):
    """A projectionist's licence number and expiry."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.form_tag = False
        self.helper.layout = Layout(

            # 'pit_level',
            'license_number',
            HTML('<div class="float-end"><a id="resetdate" class="btn btn-outline-secondary">Reset date</a></div>'),
            Field('license_expiry', css_class="datepick"),
        )
        super(ProjectionistUpdateForm, self).__init__(*args, **kwargs)

    class Meta:
        model = Projectionist
        fields = ('license_number', 'license_expiry')


class ProjectionistForm(forms.ModelForm):
    """Add a projectionist: who, and their licence."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.layout = Layout(
            'user',
            # 'pit_level',
            'license_number',
            Field('license_expiry', css_class="datepick"),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(ProjectionistForm, self).__init__(*args, **kwargs)
        self.fields['user'].queryset = get_user_model().objects.exclude(projectionist__isnull=False)

    user = AutoCompleteSelectField('Users', required=True, plugin_options={
        'position': "{ my : \"right top\", at: \"right bottom\", of: \"#id_person_name_text\"},'minlength':4"})

    class Meta:
        model = Projectionist
        fields = ('user', 'license_number', 'license_expiry')


class InstanceForm(forms.ModelForm):
    """One PIT in a projectionist's PIT formset: level, date, valid."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Field('pit_level'),
            Field('created_on'),
            Field('valid'),
            HTML('<hr>'),
        )
        super(InstanceForm, self).__init__(*args, **kwargs)

    created_on = forms.DateField(widget=forms.TextInput(attrs={'class': 'dateinput'}))

    class Meta:
        model = PitInstance
        fields = ('pit_level', 'created_on', 'valid')


class BulkUpdateForm(forms.Form):
    """Give one PIT level, on one date, to several people at once (making them projectionists if needed)."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Field('users'),
            Field('date', css_class="datepick"),
            Field('pit_level'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super(BulkUpdateForm, self).__init__(*args, **kwargs)

    users = AutoCompleteSelectMultipleField('Users', required=True, plugin_options={
        'position': "{ my : \"right top\", at: \"right bottom\", of: \"#id_person_name_text\"},'minlength':4"})
    date = forms.DateField()
    pit_level = forms.ModelChoiceField(queryset=PITLevel.objects.all(), empty_label=None)

    def create_updates(self):
        """Record the PIT for each person picked."""
        i = self.cleaned_data
        for user in i['users']:
            p, created = Projectionist.objects.get_or_create(user_id=user)
            PitInstance.objects.create(projectionist=p, pit_level=i['pit_level'], created_on=i['date'])


PITFormset = inlineformset_factory(Projectionist, PitInstance, extra=1, form=InstanceForm)


class BulkCreateForm(forms.Form):
    """Step one of adding a term's showings: contact, client to bill, place, service, date range, and (for people
    who approve events) whether to approve them. The place and service start as the last bulk showing's."""

    def __init__(self, *args, user=None, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = "GET"
        if user and user.has_perm('events.approve_event'):
            self.helper.layout = Layout(
                HTML('<div class="alert alert-info">Create movies for all weekends containing Saturdays in the specified range.</div>'),
                Field('contact'),
                Field('billing'),
                Field('location'),
                Field('service'),
                Field('date_first', css_class="datepick", ),
                Field('date_second', css_class="datepick", ),
                Field('auto_approve'),
                FormActions(
                    Submit('save', 'Continue'),
                )
            )
        else:
            self.helper.layout = Layout(
                HTML('<div class="alert alert-info">Create movies for all weekends containing Saturdays in the specified range.</div>'),
                Field('contact'),
                Field('billing'),
                Field('location'),
                Field('service'),
                Field('date_first', css_class="datepick", ),
                Field('date_second', css_class="datepick", ),
                FormActions(
                    Submit('save', 'Continue'),
                )
            )
        super(BulkCreateForm, self).__init__(*args, **kwargs)

        last = Event2019.objects.filter(billed_in_bulk=True, serviceinstance__service__in=self.fields['service'].queryset) \
            .order_by('-datetime_start').first()
        movie = EventKind.for_purpose(EventKind.Purpose.MOVIE)
        if movie is not None and movie.default_location_id:
            self.fields['location'].initial = movie.default_location_id
        elif last is not None:
            self.fields['location'].initial = last.location_id
        if last is not None:
            self.fields['service'].initial = last.serviceinstance_set.filter(
                service__in=self.fields['service'].queryset).first().service_id

    contact = AutoCompleteSelectField('Users', required=True, plugin_options={
        'position': "{ my : \"right top\", at: \"right bottom\", of: \"#id_person_name_text\"},'minlength':4"})
    billing = AutoCompleteSelectField('Orgs', required=True, plugin_options={
        'position': "{ my : \"right top\", at: \"right bottom\", of: \"#id_person_name_text\"},'minlength':4"})
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True),
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    service = forms.ModelChoiceField(
        queryset=Service.objects.filter(category__is_projection=True, enabled_event2019=True).order_by('longname'))
    date_first = forms.DateField(label="Date of first movie")
    date_second = forms.DateField(label="Date of last movie")
    auto_approve = forms.BooleanField(label="Auto-approve events", initial=True, required=False)


class DateEntryFormSetBase(forms.Form):
    """Step two: one week, by its Saturday. A film name, and a tick for each showing."""

    # Each showing's time relative to Saturday evening's. The names match the tick boxes below.
    time_offsets = {
        'matinee': datetime.timedelta(hours=-6),
        'friday': datetime.timedelta(days=-1),
        'saturday': datetime.timedelta(days=0),
        'sunday': datetime.timedelta(days=1)
    }

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.template = 'formset_crispy_generic.html'
        self.helper.layout = Layout(
            Field('date'),
            Field('name'),
            *self.time_offsets
        )

        super(DateEntryFormSetBase, self).__init__(*args, **kwargs)

        self.fields['date'].widget.attrs['readonly'] = True

    date = forms.DateField()
    name = forms.CharField(required=False)

    friday = forms.BooleanField(required=False)
    matinee = forms.BooleanField(required=False)
    saturday = forms.BooleanField(required=False, initial=True)
    sunday = forms.BooleanField(required=False, initial=True)

    def save_objects(self, user, contact, org, location, service, ip=None, approve=False):
        """Make a 2019 event for each ticked showing: at ``location``, billed in bulk to ``org``, with ``service``
        booked, and approved if asked and allowed. A week with no film name makes nothing."""
        out = []
        tz = timezone.get_current_timezone()
        if not self.is_valid():
            return out
        if not self.cleaned_data['name']:
            return out
        movie = EventKind.for_purpose(EventKind.Purpose.MOVIE)
        kwargs = {
            'kind': movie,
            'event_name': self.cleaned_data['name'],
            'contact': contact,
            'submitted_by': user,
            'submitted_ip': ip,
            'location': location,
            'billed_in_bulk': True,
            'billing_org': org,
            'send_survey': False
        }
        # Approve here, since there is no way to approve many events at once.
        if approve and user.has_perm('events.approve_event'):
            kwargs['event_status'] = 'Confirmed'
            kwargs['approved_by'] = user
            kwargs['approved_on'] = timezone.now()
            kwargs['approved'] = True

        date = self.cleaned_data['date']

        # Saturday's showing, at the Movie kind's usual times (set in the admin). Other showings are offsets from it.
        start = movie and movie.default_start or datetime.time(20)
        end = movie and movie.default_end or datetime.time(23)
        dt_start = datetime.datetime.combine(date, start)
        dt_end = datetime.datetime.combine(date, end)
        if dt_end <= dt_start:
            dt_end += datetime.timedelta(days=1)  # a showing that ends after midnight
        dt_setupcomplete = dt_start - datetime.timedelta(minutes=30)

        for offset_name in self.time_offsets.keys():
            if not self.cleaned_data[offset_name]:
                continue

            offset = self.time_offsets[offset_name]
            kwargs['datetime_setup_complete'] = dt_setupcomplete.astimezone(tz) + offset
            kwargs['datetime_start'] = dt_start.astimezone(tz) + offset
            kwargs['datetime_end'] = dt_end.astimezone(tz) + offset

            e = Event2019.objects.create(**kwargs)
            e.org.add(org)
            e.serviceinstance_set.create(service=service)
            out.append(e)
        return out


class PITRequestForm(forms.ModelForm):
    """A member asks for a PIT level, with a preferred time."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_class = "form-horizontal"
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Field('level'),
            HTML('<div style="max-width: 30rem">'),
            Field('scheduled_for', css_class="form-control"),
            HTML('</div><br><br>'),
            Hidden('approved', False),
            FormActions(
                Submit('save', 'Submit request'),
            )
        )
        super(PITRequestForm, self).__init__(*args, **kwargs)

    level = forms.ModelChoiceField(queryset=PITLevel.objects.all(), empty_label=None, label="PIT")
    scheduled_for = forms.SplitDateTimeField(label="Request date / time", required=False)

    class Meta:
        model = PitRequest
        fields = ('level', 'scheduled_for', 'approved')


class PITRequestAdminForm(PITRequestForm):
    """The Head Projectionist's version: also approve and schedule."""

    def __init__(self, *args, **kwargs):
        super(PITRequestAdminForm, self).__init__(*args, **kwargs)
        self.helper.layout = Layout(
            Field('level'),
            HTML('<div style="max-width: 30rem">'),
            Field('scheduled_for', css_class="form-control"),
            HTML('</div><br><br>'),
            Field('approved'),
            FormActions(
                Submit('save', 'Update'),
            )
        )

    scheduled_for = forms.SplitDateTimeField(label="Date / time", required=True)
    approved = forms.BooleanField(label="Approve", required=False, help_text="Select this to approve the request "
                                                                             "and schedule this PIT")
