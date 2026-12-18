"""The card access forms: one person's access to a level, and uploading the card access report."""
import datetime

from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Submit
from django import forms
from django.utils import timezone

from events.crew import chiefs_of
from events.models import BaseEvent
from helpers.widgets import NativeDateInput

from .lockbox import VERBS, expected_in_box
from .models import Access, AccessReason, BoxEvent, KeyRing, TempCard, TempIDRequest, suggest_end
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


class ReportForm(forms.Form):
    """The card access report, as downloaded from WPI's system (.xlsx)."""
    report = forms.FileField(help_text="The .xlsx report of LNL's readers. Each level named in it gets exactly its "
                                       "readers; levels the site doesn't have are skipped.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('report', FormActions(Submit('save', 'Upload')))


class TempIDForm(forms.ModelForm):
    """Asking for a temp ID. ``person`` is who it is for: the one asking, unless they may ask for others
    (``ask_for_others``), who pick. The events offered are that person's coming events as crew chief. Dates left blank
    are suggested from the ticked events (``tempids.suggest``); they can be anything."""
    person = AutoCompleteSelectField('Users')

    class Meta:
        model = TempIDRequest
        fields = ('person', 'events', 'starts', 'ends', 'why', 'physical')
        widgets = {'starts': NativeDateInput(), 'ends': NativeDateInput(), 'events': forms.CheckboxSelectMultiple,
                   'why': forms.Textarea(attrs={'rows': 3})}
        labels = {'starts': "From", 'ends': "To", 'why': "Why it's needed"}
        help_texts = {'starts': "Leave both dates blank to have them worked out from the events: a week before the "
                                "first to two days after the last.",
                      'events': "The events it's for, if any."}

    def __init__(self, *args, person, ask_for_others=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['events'].queryset = BaseEvent.objects.filter(
            pk__in=chiefs_of(person).values('event'), datetime_end__gte=timezone.now()).order_by('datetime_start')
        self.fields['events'].label_from_instance = lambda event: '%s (%s)' % (event.event_name, event.datetime_nice)
        self.fields['events'].required = False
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


class TempCardForm(forms.ModelForm):
    """A new physical temp card, stored."""
    class Meta:
        model = TempCard
        fields = ('label',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('label', FormActions(Submit('save', 'Add card')))


class MoveForm(forms.Form):
    """Checking a key ring out, in or handing it off: who to, for a hand-off; the seal, for a sealed ring checked in;
    and the other rings in the box, which start unticked so each is looked for."""
    to = AutoCompleteSelectField('Users', label="Hand it to")
    seal_there = forms.BooleanField(required=False)
    in_box = forms.ModelMultipleChoiceField(
        KeyRing.objects.none(), required=False, widget=forms.CheckboxSelectMultiple, label="Rings in the box",
        help_text="Tick each ring you can see in the box. Exec are told of any that aren't.")

    def __init__(self, ring, kind, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['in_box'].queryset = expected_in_box(ring)
        if kind != BoxEvent.HAND_OFF:
            del self.fields['to']
        if kind == BoxEvent.IN and ring.sealed:
            self.fields['seal_there'].label = "The seal (No. %s) is there" % ring.seal
        else:
            del self.fields['seal_there']
        self.helper = FormHelper()
        self.helper.layout = Layout(*self.fields, FormActions(Submit('save', VERBS[kind])))


class RemindForm(forms.ModelForm):
    """How long a key ring may be out before whoever has it is reminded, set by its officer."""
    class Meta:
        model = KeyRing
        fields = ('remind_days',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout('remind_days', FormActions(Submit('save', 'Save')))
