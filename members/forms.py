from django import forms
from datetime import date
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from ajax_select.fields import AutoCompleteSelectField, AutoCompleteSelectMultipleField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Layout, Submit

from .models import TrainingType, Trainee


class TrainingForm(forms.Form):
    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.help_text_inline = True
        self.helper.layout = Layout(
            'training_type',
            'date',
            'trainer',
            'trainees',
            'expiration_date',
            'notes',
            FormActions(
                Submit('save', 'Save'),
            )
        )
        super(TrainingForm, self).__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super(TrainingForm, self).clean()
        if cleaned_data['date'] > date.today():
            raise ValidationError('This date must not be in the future.')
        return cleaned_data

    def clean_trainer(self):
        if not 'training_type' in self.cleaned_data:
            return self.cleaned_data['trainer']
        if self.cleaned_data['trainer'] is None:
            if self.cleaned_data['training_type'].external:
                return self.cleaned_data['trainer']
            raise ValidationError('The trainer must be specified for internal trainings.')
        for training in self.cleaned_data['trainer'].trainings.filter(training__training_type=self.cleaned_data['training_type']):
            if training.was_valid_on(self.cleaned_data['date']):
                return self.cleaned_data['trainer']
        raise ValidationError('The trainer did not possess valid {} on the date specified.'.format(self.cleaned_data['training_type']))

    def clean_trainees(self):
        if 'trainer' in self.cleaned_data and self.cleaned_data['trainer'] in get_user_model().objects.filter(id__in=self.cleaned_data['trainees']):
            raise ValidationError('{} is the trainer, so they cannot also be trained in this session.'.format(
                self.cleaned_data['trainer']))
        return self.cleaned_data['trainees']

    training_type = forms.ModelChoiceField(queryset=TrainingType.objects.all())
    date = forms.DateField()
    trainer = AutoCompleteSelectField('Users', required=False)
    trainees = AutoCompleteSelectMultipleField('Users')
    expiration_date = forms.DateField(
        required=False, label='Expiry',
        help_text='Given to everyone recorded here. One person\'s expiry can be changed later on its own.')
    notes = forms.CharField(widget=forms.Textarea(), required=False)


class TraineeNotesForm(forms.ModelForm):
    class Meta:
        model = Trainee
        fields = 'notes',

    def __init__(self, *args, **kwargs):
        super(TraineeNotesForm, self).__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.help_text_inline = True
        self.helper.layout = Layout(
            HTML('<h4>Edit notes on {} for {}</h4>'.format(self.instance.person, self.instance.training)),
            'notes',
            FormActions(
                Submit('save', 'Save'),
            )
        )
