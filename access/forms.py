"""The card access forms: adding and changing someone's access, asking for a temp ID and answering it, handing a
card over, moving a key ring and setting its reminder."""
import datetime

from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Field, Layout, Submit
from django import forms
from django.utils import timezone

from events.crew import chiefs_of
from events.models import BaseEvent
from events.states import NOT_OFF
from helpers.widgets import NativeDateInput

from .lockbox import VERBS, expected_in_box, may_hold
from .models import (Access, AccessLevel, AccessReason, BoxEvent, KeyRing, TempCard, TempIDRequest, TempIDSettings,
                     suggest_end)
from .tempids import may_ask, suggest


def end_date(typed, reasons, person):
    """The end date typed, or else the one the reasons suggest: None only when one of them never ends. A
    ValidationError when they can't suggest one."""
    date = typed or suggest_end(reasons, person, datetime.date.today())
    if date is None and not any(reason.ends == AccessReason.NEVER for reason in reasons):
        raise forms.ValidationError("Type an end date: these reasons can't suggest one%s." % (
            '' if person.class_year else ", and %s has no class year" % person))
    return date


class AccessForm(forms.ModelForm):
    """A change to someone's access (new access is ``AddAccessForm``): its reasons, end date and note. The person and
    level are fixed, and the status moves on its own: a new end date on active access goes on the next request to WPI,
    unless *wpi* says WPI's system already has it. While a request waits for WPI the end date can't be changed here.
    Taking access away is ``RemoveAccessForm``; anything else is fixed in the admin. A blank end date is filled in from
    the reasons (``suggest_end``); it stays blank only when a reason never ends."""
    SEND, RECORD = 'send', 'record'
    wpi = forms.ChoiceField(
        label="If the end date changes", widget=forms.RadioSelect, initial=SEND, required=False, choices=(
            (SEND, "Send the new date to WPI on the next request"),
            (RECORD, "It's already changed in WPI's system: only record it")))

    class Meta:
        model = Access
        fields = ('reasons', 'ends', 'note')
        widgets = {'ends': NativeDateInput(), 'reasons': forms.CheckboxSelectMultiple,
                   'note': forms.Textarea(attrs={'rows': 3})}
        help_texts = {'ends': "Leave blank to have it worked out from the reasons."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.was_ending = self.instance.ends
        if self.instance.status != Access.ACTIVE:
            del self.fields['wpi']  # Not sent yet, it goes with whatever date it has; otherwise there's none to send.
        self.helper = FormHelper()
        self.helper.layout = Layout(*(name for name in ('reasons', 'ends', 'wpi', 'note') if name in self.fields),
                                    FormActions(Submit('save', 'Save changes')))

    def clean(self):
        data = super().clean()
        if data.get('reasons'):
            try:
                data['ends'] = end_date(data.get('ends'), data['reasons'], self.instance.person)
            except forms.ValidationError as error:
                self.add_error('ends', error)
        if self.instance.status == Access.REQUESTED and 'ends' in data and data['ends'] != self.was_ending:
            # WPI was sent the old date, and marking the request done would record the new one as WPI's.
            self.add_error('ends', "This access is on a request waiting for WPI, which was sent the date it has now. "
                                   "Mark that request first, then change the date.")
        return data

    @property
    def sends_new_date(self):
        """Whether the end date changed and WPI has still to be sent it."""
        return ('wpi' in self.fields and self.cleaned_data.get('wpi') != self.RECORD and 'ends' in self.cleaned_data
                and self.cleaned_data['ends'] != self.was_ending)

    def save(self, commit=True):
        if self.sends_new_date:
            self.instance.status = Access.TO_REQUEST
        return super().save(commit)


class RemoveAccessForm(forms.Form):
    """Taking access away before its end date, and why: someone who left their position early, or misused it."""
    why = forms.CharField(label="Why", max_length=200, help_text="Kept in the access's note and history.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False  # access_remove.html draws the form and its red button.


class PickPersonForm(forms.Form):
    """Adding access, first: whose. Sent by GET, so the next step's address says who."""
    person = AutoCompleteSelectField('Users')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_method = 'get'
        self.helper.layout = Layout('person', FormActions(Submit('next', 'Next')))


class AddAccessForm(forms.Form):
    """Adding one person to one or more levels at once: for each level they have no row on (but the temp ID level, which
    only the Temp IDs page gives), a tick, its reasons and its end date, with a status and note for them all. A blank
    date is worked out from the reasons (``suggest_end``); it stays blank only when one never ends. ``rows`` is what the
    page lays out, and ``quick`` the dates the reasons suggest for this person, for the buttons under each date."""
    LEVEL_STATUSES = Access.STATUSES[:3]

    status = forms.ChoiceField(choices=LEVEL_STATUSES, initial=Access.TO_REQUEST,
                               help_text="Active, for access already in WPI's system.")
    note = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 2, 'class': 'form-control'}))

    def __init__(self, person, *args, tick=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.person = person
        self.fields['status'].widget.attrs['class'] = 'form-select'
        has = Access.objects.filter(person=person).select_related('level')
        # The temp ID level is given through the Temp IDs page, never here; the admin can still repair a row.
        temp_level = TempIDSettings.load().level_id
        self.levels = list(AccessLevel.objects.exclude(pk__in=has.values('level')).exclude(pk=temp_level))
        self.has = list(has)
        reasons = list(AccessReason.objects.all())
        for level in self.levels:
            pk = level.pk
            self.fields['take_%d' % pk] = forms.BooleanField(
                required=False, label=level.short_name, initial=str(pk) == str(tick),
                widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
            self.fields['reasons_%d' % pk] = forms.ModelMultipleChoiceField(
                AccessReason.objects.all(), required=False, label="Reasons",
                widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}))
            # The boxes are drawn from the list read once; left alone, every level reads the reasons again.
            self.fields['reasons_%d' % pk].choices = [(each.pk, str(each)) for each in reasons]
            self.fields['ends_%d' % pk] = forms.DateField(
                required=False, label="End date", widget=NativeDateInput(attrs={'class': 'form-control'}))
        today = datetime.date.today()
        self.quick = [(reason, date) for reason in reasons
                      for date in [reason.suggest_end(person, today)] if date]
        self.rows = [{'level': level, 'take': self['take_%d' % level.pk], 'reasons': self['reasons_%d' % level.pk],
                      'ends': self['ends_%d' % level.pk]} for level in self.levels]

    def clean(self):
        data = super().clean()
        self.taken = []
        for level in self.levels:
            take, reasons, ends = ('%s_%d' % (name, level.pk) for name in ('take', 'reasons', 'ends'))
            if not data.get(take):
                if data.get(reasons) or data.get(ends):
                    self.add_error(take, "Tick %s to add it, or clear its reasons and date." % level)
                continue
            if not data.get(reasons):
                self.add_error(reasons, "Tick at least one reason.")
                continue
            try:
                date = end_date(data.get(ends), data[reasons], self.person)
            except forms.ValidationError as error:
                self.add_error(ends, error)
                continue
            self.taken.append((level, list(data[reasons]), date))
        if not self.taken and not self.errors:
            raise forms.ValidationError("Tick a level to add.")
        return data

    def save(self):
        made = []
        for level, reasons, ends in self.taken:
            access = Access.objects.create(person=self.person, level=level, ends=ends,
                                           status=self.cleaned_data['status'], note=self.cleaned_data['note'])
            access.reasons.set(reasons)
            made.append(access)
        return made


class EventTicks(forms.CheckboxSelectMultiple):
    """The events to tick, each carrying the dates suggested for it alone (``data-temp-id-starts`` and ``-ends``), so
    ``temp-id-dates.js`` can fill in From and To as events are ticked."""

    class Media:
        js = ('js/temp-id-dates.js',)

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        dates = suggest([value.instance], self.settings) if hasattr(value, 'instance') else None
        if dates:
            option['attrs'].update({'data-temp-id-starts': dates[0].isoformat(),
                                    'data-temp-id-ends': dates[1].isoformat()})
        return option


class TempIDForm(forms.ModelForm):
    """Asking for a temp ID. ``person`` is who it is for: the one asking, unless they may ask for others
    (``ask_for_others``), who pick. The events offered are that person's coming events as crew chief. The dates start
    as the ones suggested for the ticked events (``tempids.suggest``), filled in as events are ticked, and can be
    changed to anything; left blank, they are worked out when it is saved. Whoever it is for must be someone who could
    ask for themselves (``tempids.may_ask``)."""
    person = AutoCompleteSelectField('Members')

    class Meta:
        model = TempIDRequest
        fields = ('person', 'events', 'starts', 'ends', 'why', 'physical')
        widgets = {'starts': NativeDateInput(), 'ends': NativeDateInput(), 'events': EventTicks,
                   'why': forms.Textarea(attrs={'rows': 3})}
        labels = {'starts': "From", 'ends': "To", 'why': "Why it's needed"}
        help_texts = {'events': "The events it's for, if any. Ticking them fills in the dates."}

    def __init__(self, *args, person, ask_for_others=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['events'].queryset = BaseEvent.objects.filter(
            NOT_OFF, pk__in=chiefs_of(person).values('event'),
            datetime_end__gte=timezone.now()).order_by('datetime_start')
        if not self.fields['events'].queryset.exists():
            self.fields['events'].help_text = "No events coming up as crew chief."
        self.fields['events'].label_from_instance = lambda event: '%s (%s)' % (event.event_name, event.datetime_nice)
        self.fields['events'].required = False
        self.fields['events'].widget.settings = TempIDSettings.load()
        if not self.is_bound and self.initial.get('events'):
            dates = suggest(self.fields['events'].queryset.filter(pk__in=self.initial['events']),
                            self.fields['events'].widget.settings)
            if dates:
                self.initial.setdefault('starts', dates[0])
                self.initial.setdefault('ends', dates[1])
        self.fields['starts'].required = self.fields['ends'].required = False
        if not ask_for_others:
            del self.fields['person']
        self.helper = FormHelper()
        self.helper.layout = Layout(*self.fields, FormActions(Submit('save', 'Ask')))

    def clean_person(self):
        person = self.cleaned_data['person']
        if not may_ask(person):
            raise forms.ValidationError("Only Active members, officers and alumni can have a temp ID.")
        return person

    def clean(self):
        data = super().clean()
        if not (data.get('starts') and data.get('ends')):
            dates = suggest(data.get('events') or [])
            if dates:
                data['starts'] = data.get('starts') or dates[0]
                data['ends'] = data.get('ends') or dates[1]
            else:
                self.add_error('starts', "Give the dates, or tick the events it's for.")
        if data.get('starts') and data.get('ends') and data['ends'] < data['starts']:
            self.add_error('ends', "The end is before the start.")
        return data


class DeclineForm(forms.Form):
    """Why a temp ID is declined; the person is told."""
    because = forms.CharField(widget=forms.Textarea(attrs={'rows': 3}), label="Why",
                              help_text="The person is told this.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('because', FormActions(Submit('save', 'Decline')))


class HandOverForm(forms.Form):
    """Which stored physical card is handed over."""
    card = forms.ModelChoiceField(TempCard.objects.filter(state=TempCard.STORED), empty_label=None,
                                  help_text="Only stored cards are offered.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('card', FormActions(Submit('save', 'Hand over')))


class MoveForm(forms.Form):
    """Checking a key ring out or in, with the other rings in the box, which start unticked so each is looked for; or
    handing it off, to whom."""
    to = AutoCompleteSelectField('Members', label="Hand it to")
    in_box = forms.ModelMultipleChoiceField(
        KeyRing.objects.none(), required=False, widget=forms.CheckboxSelectMultiple,
        label="Tick each ring you can see in the box", help_text="Exec are told of any that aren't there.")
    shown = forms.CharField(required=False, widget=forms.HiddenInput)  # the rings the page asks about

    def __init__(self, ring, kind, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['in_box'].queryset = expected_in_box(ring)
        self.fields['shown'].initial = ' '.join(str(other.pk) for other in self.fields['in_box'].queryset)
        if kind != BoxEvent.HAND_OFF:
            del self.fields['to']
        if kind == BoxEvent.HAND_OFF or not self.fields['in_box'].queryset.exists():
            del self.fields['in_box']  # A hand-off happens away from the box; with every other ring out, none to tick.
        self.helper = FormHelper()
        self.helper.layout = Layout(*(Field(name, wrapper_class='lnl-tick-tiles') if name == 'in_box' else name
                                      for name in self.fields), FormActions(Submit('save', VERBS[kind])))

    def clean_to(self):
        to = self.cleaned_data['to']
        if not may_hold(to):
            raise forms.ValidationError("Only an Active member, officer or alum can be handed a ring.")
        return to

    def clean_shown(self):
        """The rings the page asked about, or None when it didn't say."""
        return self.cleaned_data['shown'].split() if self.add_prefix('shown') in self.data else None


class RemindForm(forms.ModelForm):
    """How long a key ring may be out before its owner is reminded who has it, set by the owner."""
    class Meta:
        model = KeyRing
        fields = ('remind_days',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('remind_days', FormActions(Submit('save', 'Save')))
