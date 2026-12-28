"""
Terms, calendar notes, an event's parts, and office hours.
"""
import datetime

from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Field, Layout, Submit
from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from data.forms import SplitDateTimeField, form_footer
from events.fields import GroupedModelChoiceField
from events.forms.basics import check_order, keep_place
from events.models import DAYS_OF_WEEK, CalendarNote, EventOccurrence, Location, OfficeHour, Term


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


class EventOccurrenceForm(forms.ModelForm):
    """One part of a multi-part event: name, start, end, a place of its own if it has one, and whether it shows on
    calendars."""

    class Meta:
        model = EventOccurrence
        fields = ('name', 'start', 'end', 'location', 'display_on_cal')

    start = SplitDateTimeField()
    end = SplitDateTimeField()
    location = GroupedModelChoiceField(
        queryset=Location.objects.all(), required=False, empty_label="The event's own", group_by_field="building",
        group_label=lambda group: group.name)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        keep_place(self, Q(show_in_wo_form=True) | Q(setup_only=True))

    def clean(self):
        cleaned = super().clean()
        check_order(self, 'start', 'end')
        return cleaned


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
        self.fields['location'].empty_label = "Choose a location"
        self.fields['day'].choices = [('', "Choose a day"), *DAYS_OF_WEEK]

    def clean(self):
        cleaned = super().clean()
        check_order(self, 'hour_start', 'hour_end', "If it ends at midnight, put 11:59 PM.")
        return cleaned

    class Meta:
        model = OfficeHour
        fields = ('day', 'location', 'hour_start', 'hour_end')
        labels = {'hour_start': "Start time", 'hour_end': "End time"}  # the model's names are in Title Case
