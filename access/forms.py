"""The card access forms: one person's access to a level, and uploading the card access report."""
import datetime

from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Field, Layout, Submit
from django import forms
from django.utils import timezone

from events.crew import chiefs_of
from events.models import BaseEvent
from helpers.widgets import NativeDateInput

from .lockbox import VERBS, expected_in_box, may_hold
from .models import Access, AccessReason, BoxEvent, KeyRing, TempCard, TempIDRequest, TempIDSettings, suggest_end
from .tempids import suggest


class AccessForm(forms.ModelForm):
    """New access, or a change to it. A blank end date is filled in from the reasons (``suggest_end``); it stays
    blank only when a reason never ends. Once saved, the person and the level are fixed."""
    person = AutoCompleteSelectField('Users')

    class Meta:
        model = Access
        fields = ('person', 'level', 'reasons', 'ends', 'status', 'note')
        widgets = {'ends': NativeDateInput(), 'reasons': forms.CheckboxSelectMultiple,
                   'note': forms.Textarea(attrs={'rows': 3})}
        help_texts = {'ends': "Leave blank to have it worked out from the reasons."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            for name in ('person', 'level'):
                self.fields[name].disabled = True
        self.helper = FormHelper()
        self.helper.layout = Layout(*self.fields, FormActions(Submit('save', 'Save')))

    def clean(self):
        data = super().clean()
        person, reasons = data.get('person'), data.get('reasons')
        if person and reasons and not data.get('ends'):
            data['ends'] = suggest_end(reasons, person, datetime.date.today())
            if data['ends'] is None and not any(r.ends == AccessReason.NEVER for r in reasons):
                self.add_error('ends', "Type an end date: these reasons can't suggest one%s." % (
                    '' if person.class_year else ", and %s has no class year" % person))
        return data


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
    changed to anything; left blank, they are worked out when it is saved."""
    person = AutoCompleteSelectField('Users')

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
            pk__in=chiefs_of(person).values('event'), datetime_end__gte=timezone.now()).order_by('datetime_start')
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
    to = AutoCompleteSelectField('Users', label="Hand it to")
    in_box = forms.ModelMultipleChoiceField(
        KeyRing.objects.none(), required=False, widget=forms.CheckboxSelectMultiple, label="Rings in the box",
        help_text="Tick each ring you can see in the box. Exec are told of any that aren't.")

    def __init__(self, ring, kind, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['in_box'].queryset = expected_in_box(ring)
        if kind == BoxEvent.HAND_OFF:
            del self.fields['in_box']  # A hand-off happens away from the box.
        else:
            del self.fields['to']
        self.helper = FormHelper()
        self.helper.layout = Layout(*(Field(name, wrapper_class='lnl-tick-tiles') if name == 'in_box' else name
                                      for name in self.fields), FormActions(Submit('save', VERBS[kind])))

    def clean_to(self):
        to = self.cleaned_data['to']
        if not may_hold(to):
            raise forms.ValidationError("Only an Active member, officer or alum can be handed a ring.")
        return to


class RemindForm(forms.ModelForm):
    """How long a key ring may be out before its owner is reminded who has it, set by the owner."""
    class Meta:
        model = KeyRing
        fields = ('remind_days',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('remind_days', FormActions(Submit('save', 'Save')))
