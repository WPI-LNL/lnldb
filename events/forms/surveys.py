"""
The client's survey after an event.
"""
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Div, Layout, Submit
from django import forms
from django.db import transaction

from events.models import SurveyAnswer, SurveyResponse


class SurveyCustomRadioSelect(forms.widgets.ChoiceWidget):
    """The survey's row of radio buttons, one per rating."""
    input_type = 'radio'
    template_name = 'survey_custom_radio_select.html'
    option_template_name = 'survey_custom_radio_select.html'
    use_fieldset = True  # so a screen reader says the question with each of its choices


class SurveyForm(forms.Form):
    """The client's post-event survey: one field for each question asked about the event (``events/surveys.py``)."""

    def __init__(self, questions, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.questions = {'question_%d' % question.pk: question for question in questions}
        layout = []
        for name, question in self.questions.items():
            if question.is_rating:
                field = forms.TypedChoiceField(choices=question.options, coerce=int, widget=SurveyCustomRadioSelect)
            elif question.type == question.Type.CHOICE:
                field = forms.ChoiceField(choices=[('', 'Choose one'), *question.options], required=False)
            else:
                field = forms.CharField(widget=forms.Textarea(attrs={'rows': 4}), required=False)
            field.label = question.text
            self.fields[name] = field
            layout.append(Div(name))
        self.helper = FormHelper()
        self.helper.form_class = "custom-survey-form"
        self.helper.layout = Layout(*layout, FormActions(Submit('save', 'Send answers')))

    def save(self, event, person, group=None):
        """With ``group``, answers about the whole group, kept on ``event``, its last (``surveys.filed_on``)."""
        with transaction.atomic():
            response = SurveyResponse.objects.create(event=event, person=person, group=group)
            answers = []
            for name, question in self.questions.items():
                answer = self.cleaned_data[name]
                if answer not in ('', None):
                    answers.append(SurveyAnswer(response=response, question=question,
                                                score=answer if question.is_rating else None,
                                                text='' if question.is_rating else answer))
            SurveyAnswer.objects.bulk_create(answers)
        return response
