"""The card access forms: one person's access to a level, and uploading the card access report."""
import datetime

from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Submit
from django import forms

from helpers.widgets import NativeDateInput

from .models import Access, AccessReason, suggest_end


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
