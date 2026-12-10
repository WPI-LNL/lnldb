"""Training forms: record a session, edit one, add people, and change, revoke or restore one person's record."""
from datetime import date

from ajax_select.fields import AutoCompleteSelectField, AutoCompleteSelectMultipleField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Submit
from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import dateformat

from .models import TrainingType, Training, Trainee


def trainer_problem(training_type, trainer, day):
    """ Why this trainer shouldn't be recorded as running this type of training on this day, or None if they can """
    if trainer is None:
        if training_type.external:
            return None
        return 'Give the trainer: {} is run by LNL.'.format(training_type)
    for record in trainer.trainings.filter(training__training_type=training_type).select_related('training'):
        if record.was_valid_on(day):
            return None
    return '{} has no {} on record that was valid on {}.'.format(
        trainer, training_type, dateformat.format(day, 'M j, Y'))


class TrainerCheckMixin(forms.Form):
    """ The trainer must have held the training on the day, unless "Record anyway" is ticked.

    The checkbox is only shown once the check has failed (or was already ticked), so the usual case never sees it.
    """
    record_anyway = forms.BooleanField(
        required=False, label='Record anyway',
        help_text='Tick only if the trainer was qualified to run it, for example the first session of a new type or '
                  'a trainer from outside LNL.')

    layout_fields = ()

    def build_helper(self, submit='Save'):
        """The form's layout; Record anyway is added once it has been offered."""
        self.helper = FormHelper()
        self.helper.help_text_inline = True
        self.submit_label = submit
        self.offer_override = self.is_bound and bool(self.data.get(self.add_prefix('record_anyway')))
        self.helper.layout = self._layout()

    def _layout(self):
        fields = list(self.layout_fields)
        if self.offer_override:
            fields.append('record_anyway')
        return Layout(*fields, FormActions(Submit('save', self.submit_label)))

    def check_trainer(self, cleaned_data):
        """Refuse a trainer who wasn't qualified on the day, and offer Record anyway."""
        training_type, trainer, day = (cleaned_data.get(k) for k in ('training_type', 'trainer', 'date'))
        if training_type is None or day is None or 'trainer' not in cleaned_data:
            return
        problem = trainer_problem(training_type, trainer, day)
        if problem and not cleaned_data.get('record_anyway'):
            self.offer_override = True
            self.helper.layout = self._layout()
            self.add_error('trainer', problem + ' If they were qualified anyway, tick "Record anyway" below.')


class TrainingForm(TrainerCheckMixin):
    """ Record a new session and the people trained in it """
    layout_fields = ('training_type', 'date', 'trainer', 'trainees', 'expiration_date', 'notes')

    training_type = forms.ModelChoiceField(queryset=TrainingType.objects.all())
    date = forms.DateField()
    trainer = AutoCompleteSelectField('Users', required=False)
    trainees = AutoCompleteSelectMultipleField('Users', label='People trained')
    expiration_date = forms.DateField(
        required=False, label='Expiry',
        help_text='Given to everyone recorded here. One person\'s expiry can be changed later on its own.')
    notes = forms.CharField(widget=forms.Textarea(), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.build_helper()

    def clean_date(self):
        """A session can't be in the future."""
        if self.cleaned_data['date'] > date.today():
            raise ValidationError('This date must not be in the future.')
        return self.cleaned_data['date']

    def clean(self):
        cleaned_data = super().clean()
        trainer = cleaned_data.get('trainer')
        if trainer is not None and trainer.pk in [int(pk) for pk in cleaned_data.get('trainees') or []]:
            self.add_error('trainees', '{} is the trainer, so they cannot also be trained in this session.'.format(
                trainer))
        self.check_trainer(cleaned_data)
        return cleaned_data


class TrainingEditForm(TrainerCheckMixin, forms.ModelForm):
    """ Change a session's details; optionally pass a new default expiry on to the people who had the old one """
    layout_fields = ('training_type', 'date', 'trainer', 'expiration_date', 'apply_expiry', 'notes')

    trainer = AutoCompleteSelectField('Users', required=False)
    apply_expiry = forms.BooleanField(required=False, initial=True)

    class Meta:
        model = Training
        fields = ('training_type', 'date', 'trainer', 'expiration_date', 'notes')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.old_expiry = self.instance.expiration_date
        self.following = self.instance.trainees.filter(expiration_date=self.old_expiry)
        count = self.following.count()
        self.fields['apply_expiry'].label = 'Also give a new default expiry to the {} {} who still {} the old one'.format(
            count, 'person' if count == 1 else 'people', 'has' if count == 1 else 'have')
        self.fields['apply_expiry'].help_text = 'Anyone whose expiry was changed on its own keeps theirs.'
        self.build_helper()

    def clean_date(self):
        """A session can't be in the future."""
        if self.cleaned_data['date'] > date.today():
            raise ValidationError('This date must not be in the future.')
        return self.cleaned_data['date']

    def clean(self):
        """The trainer can't also be trained in the session, and must pass the trainer check."""
        cleaned_data = super().clean()
        trainer = cleaned_data.get('trainer')
        if trainer is not None and self.instance.trainees.filter(person=trainer).exists():
            self.add_error('trainer', '{} was trained in this session, so they cannot also be its trainer.'.format(
                trainer))
        self.check_trainer(cleaned_data)
        return cleaned_data

    def save(self, commit=True):
        """Save; if asked, move the people who still had the old default expiry to the new one."""
        training = super().save(commit=commit)
        if commit and self.cleaned_data.get('apply_expiry') and training.expiration_date != self.old_expiry:
            for trainee in self.following:
                trainee.expiration_date = training.expiration_date
                trainee.save()
        return training


class AddPeopleForm(forms.Form):
    """ Add people to a session that was already recorded """
    people = AutoCompleteSelectMultipleField('Users', label='People trained')
    expiration_date = forms.DateField(required=False, label='Expiry')

    def __init__(self, *args, training=None, **kwargs):
        self.training = training
        super().__init__(*args, **kwargs)
        self.fields['expiration_date'].initial = training.expiration_date
        self.fields['expiration_date'].help_text = 'The session\'s default expiry, unless you change it here.'
        self.helper = FormHelper()
        self.helper.layout = Layout('people', 'expiration_date', FormActions(Submit('save', 'Add')))

    def clean_people(self):
        """Nobody already in the session, and not the trainer."""
        people = get_user_model().objects.filter(pk__in=self.cleaned_data['people'])
        if self.training.trainer_id and any(p.pk == self.training.trainer_id for p in people):
            raise ValidationError('{} is the trainer, so they cannot also be trained in this session.'.format(
                self.training.trainer))
        already = [str(p) for p in people if self.training.trainees.filter(person=p).exists()]
        if already:
            raise ValidationError('Already recorded in this session: {}.'.format(', '.join(already)))
        return list(people)


class TraineeForm(forms.ModelForm):
    """ One person's record: their expiry and notes (each only for those allowed to change it) """
    class Meta:
        model = Trainee
        fields = ('expiration_date', 'notes')
        widgets = {'notes': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *args, can_edit_expiry=True, can_edit_notes=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not can_edit_expiry:
            del self.fields['expiration_date']
        else:
            self.fields['expiration_date'].help_text = 'Only this person\'s; the rest of the session keep theirs.'
        if not can_edit_notes:
            del self.fields['notes']
        self.helper = FormHelper()
        self.helper.layout = Layout(*self.fields, FormActions(Submit('save', 'Save')))


class ReasonForm(forms.Form):
    """ Revoking a training, or undoing that, asks why """
    reason = forms.CharField(widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, *args, submit='Save', help_text='', **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['reason'].help_text = help_text
        self.helper = FormHelper()
        self.helper.layout = Layout('reason', FormActions(Submit('save', submit)))
