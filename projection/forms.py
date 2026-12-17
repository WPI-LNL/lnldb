"""Projection forms: projectionists, PITs, PIT requests, and adding a term's showings."""
from __future__ import division
import datetime

from ajax_select.fields import (AutoCompleteSelectField, AutoCompleteSelectMultipleField)
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Field, Layout, Submit
from django import forms
from django.contrib.auth import get_user_model
from django.forms.models import inlineformset_factory
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from data.forms import LinesInlineFormSet, form_footer
from events.fields import GroupedModelChoiceField
from events.making import prepare, settle
from events.models import Event2019, EventGroup, EventKind, Location, Service
from events.states import State
from events.workflow import move
from projection import films
from projection.models import Film, PitInstance, PITLevel, Projectionist, PitRequest, Showing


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

    created_on = forms.DateField()  # the site's date box (helpers/widgets.py), with its calendar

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


PITFormset = inlineformset_factory(Projectionist, PitInstance, form=InstanceForm, formset=LinesInlineFormSet)


class BulkCreateForm(forms.Form):
    """Step one of adding a term's showings: who is showing them, requester, payer, place, service, rights, date range, and
    (for people who confirm events) whether to confirm them. The place and service start as the last bulk showing's.

    LNL's own movies bill nobody: they need no payer and book no service. Another organization pays for the service
    chosen, or has it covered by SGA, and pays for the rights at cost when LNL gets them."""
    LNL, CLIENT = 'lnl', 'client'

    def __init__(self, *args, user=None, **kwargs):
        super(BulkCreateForm, self).__init__(*args, **kwargs)
        if not (user and user.has_perm('events.approve_event')):
            del self.fields['auto_approve']
        self.helper = FormHelper()
        self.helper.form_method = "GET"
        dates = ('date_first', 'date_second')
        self.helper.layout = Layout(
            HTML('<div class="alert alert-info">Create movies for all weekends containing Saturdays in the specified '
                 'range.</div>'),
            *[Field(name, css_class="datepick") if name in dates else Field(name) for name in self.fields],
            FormActions(Submit('save', 'Continue')))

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

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('showing') == self.CLIENT:
            for name in ('billing', 'service'):
                if not cleaned.get(name) and name not in self.errors:
                    self.add_error(name, "Needed when another organization is showing the movies.")
            if cleaned.get('gets_rights') and not cleaned.get('rights_cost') and 'rights_cost' not in self.errors:
                self.add_error('rights_cost', "Put the estimate for one film. It can be changed on each one later.")
        return cleaned

    showing = forms.ChoiceField(label="Who is showing the movies?", initial=LNL, widget=forms.RadioSelect,
                                choices=((LNL, "LNL"), (CLIENT, "Another organization")))
    contact = AutoCompleteSelectField('Users', required=True, label="Requester", plugin_options={
        'position': "{ my : \"right top\", at: \"right bottom\", of: \"#id_person_name_text\"},'minlength':4"})
    billing = AutoCompleteSelectField('Orgs', required=False, label="Payer", help_text="Not needed for LNL's own.", show_help_text=False, plugin_options={
        'position': "{ my : \"right top\", at: \"right bottom\", of: \"#id_person_name_text\"},'minlength':4"})
    sga_funded = forms.BooleanField(label="SGA-funded", required=False,
                                    help_text="For another organization whose showings SGA covers in full.")
    gets_rights = forms.BooleanField(
        label="LNL gets the rights", required=False,
        help_text="For another organization's movies. They pay what the rights cost, SGA-funded or not. Leave it unticked "
                  "when they get the rights themselves.")
    rights_cost = forms.DecimalField(
        label="Rights for each film", required=False, min_value=0, max_digits=8, decimal_places=2,
        help_text="The estimate. It goes on the first showing of each film; change it there to what the rights company "
                  "charged before billing.")
    program = forms.CharField(label="Program", required=False, max_length=128,
                              help_text="The term's program, such as C27 Films. It is made if there isn't one yet.")
    location = GroupedModelChoiceField(
        queryset=Location.objects.filter(show_in_wo_form=True),
        group_by_field="building",
        group_label=lambda group: group.name,
    )
    service = forms.ModelChoiceField(
        queryset=Service.objects.filter(category__is_projection=True, enabled_event2019=True).order_by('longname'),
        required=False, help_text="Booked on each showing for another organization, at today's price list. LNL doesn't "
                                  "charge itself.")
    date_first = forms.DateField(label="Date of first movie")
    date_second = forms.DateField(label="Date of last movie")
    auto_approve = forms.BooleanField(label="Confirm them now", initial=True, required=False)


class DateEntryFormSetBase(forms.Form):
    """Step two: one week, by its Saturday. A film, typed as ``projection.films.film_for`` reads it (or ``TBD`` when it
    isn't chosen yet), and a tick for each showing."""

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
    # Wide enough to read a title on a phone, where the table scrolls sideways
    name = forms.CharField(required=False, label="Film", widget=forms.TextInput(attrs={'style': 'min-width: 12rem'}))

    friday = forms.BooleanField(required=False)
    matinee = forms.BooleanField(required=False)
    saturday = forms.BooleanField(required=False, initial=True)
    sunday = forms.BooleanField(required=False, initial=True)

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        self.film = None if not name or films.is_tbd(films.read_name(name)['title']) else films.film_for(name)
        return name

    def save_objects(self, user, basics, ip=None, program=None):
        """Make an event for each ticked showing, from what step one was told (``basics``, its ``cleaned_data``). The week's
        showings go in a group named for the film, under ``program`` if there is one. LNL's own bill nobody and book no
        service. Otherwise they are billed together to the payer, with the service on each and the rights, if LNL gets them,
        on the first. They are confirmed if that was asked and allowed. A week with no film name makes nothing.

        Each event is a showing of the week's film, made first if it is new, and named from it with the number of the
        film's showing (``LNL Presents: Die Hard (35mm) #3``). A film typed as TBD makes events named ``Movie TBD #1``
        with no film; attaching one to a film later renames it."""
        if not self.is_valid() or not self.cleaned_data['name']:
            return []
        film = self.film
        if film is not None and film.pk is None:
            try:  # Looked up again, so a new film typed in two weeks of one batch is made once
                film = films.film_for(self.cleaned_data['name'])
            except ValidationError:
                pass  # the batch has made others with the title, each with its year, so this is the one without
        saturday = self.cleaned_data['date']
        showings = [offset for name, offset in self.time_offsets.items() if self.cleaned_data[name]]
        if not showings:
            return []
        lnl_own, payer = basics.get('showing') == BulkCreateForm.LNL, basics.get('billing')
        movie = EventKind.for_purpose(EventKind.Purpose.MOVIE)
        # Saturday's showing, at the Movie kind's usual times (set in the admin). Other showings are offsets from it.
        start = datetime.datetime.combine(saturday, movie and movie.default_start or datetime.time(20))
        end = datetime.datetime.combine(saturday, movie and movie.default_end or datetime.time(23))
        if end <= start:
            end += datetime.timedelta(days=1)  # a showing that ends after midnight

        out = []
        with transaction.atomic():
            if film is not None and film.pk is None:
                film.save()
            first = films.next_number(film) if film is not None else 1
            group = EventGroup.objects.create(name=film.title if film else films.TBD_NAME, program=program, payer=None if lnl_own else payer,
                                              lnl_own=lnl_own, location=basics['location'])
            for n, offset in enumerate(sorted(showings), start=first):
                event = prepare(Event2019(
                    kind=movie, event_name=films.showing_name(film, n) if film else '%s #%d' % (films.TBD_NAME, n), contact=basics['contact'], location=basics['location'], program=program,
                    lnl_own=lnl_own, is_sga_funded=bool(basics.get('sga_funded')) and not lnl_own, send_survey=False,
                    datetime_start=timezone.make_aware(start + offset), datetime_end=timezone.make_aware(end + offset)),
                    user, ip)
                event.save()
                if film is not None:
                    Showing.objects.create(event=event, film=film)
                if payer is not None:
                    event.org.add(payer)
                if not lnl_own:
                    event.serviceinstance_set.create(service=basics['service'])
                    if basics.get('gets_rights') and not out:
                        # Passed on at cost, so with no LNL fee on it
                        event.rentals.create(name=films.rights_name(film or films.TBD_NAME), cost=basics['rights_cost'],
                                             rental_fee_applied=False)
                settle(event, user, group)
                # Confirmed here, since there is no way to confirm many events at once.
                if basics.get('auto_approve') and user.has_perm('events.approve_event'):
                    move(event, State.CONFIRMED, user, note='Added by the bulk movie form.', quiet=True)
                out.append(event)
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
            FormActions(
                Submit('save', 'Submit request'),
            )
        )
        super(PITRequestForm, self).__init__(*args, **kwargs)

    level = forms.ModelChoiceField(queryset=PITLevel.objects.all(), empty_label=None, label="PIT")
    scheduled_for = forms.SplitDateTimeField(label="Request date / time", required=False)

    class Meta:
        model = PitRequest
        fields = ('level', 'scheduled_for')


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
                Submit('save', 'Save changes'),
            )
        )

    scheduled_for = forms.SplitDateTimeField(label="Date / time", required=True)
    approved = forms.BooleanField(label="Approve", required=False, help_text="Select this to approve the request "
                                                                             "and schedule this PIT")

    class Meta(PITRequestForm.Meta):
        fields = ('level', 'scheduled_for', 'approved')


class FilmForm(forms.ModelForm):
    """A film's details, poster and whether it is advertised (``docs/plans/films.md``)."""

    class Meta:
        model = Film
        fields = ('title', 'year', 'format', 'presents', 'rating', 'runtime', 'blurb', 'poster', 'advertised')
        widgets = {'blurb': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *args, **kwargs):
        super(FilmForm, self).__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(*self.Meta.fields, form_footer("Save film"))


class EventFilmForm(forms.Form):
    """The film an event shows, chosen on the event's page."""
    film = forms.ModelChoiceField(queryset=Film.objects.all())

    def __init__(self, *args, **kwargs):
        super(EventFilmForm, self).__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('film', form_footer("Attach"))


class ShowingForm(forms.ModelForm):
    """A showing's MyWPI link."""

    class Meta:
        model = Showing
        fields = ('mywpi_url',)

    def __init__(self, *args, **kwargs):
        super(ShowingForm, self).__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('mywpi_url', form_footer("Save changes"))
