from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Layout
from django import forms
from multiupload.fields import MultiFileField


class TicketSubmissionForm(forms.Form):
    subject = forms.CharField(max_length=100)
    description = forms.CharField(widget=forms.Textarea, label="Please describe your problem or request in detail.")
    attachments = MultiFileField(max_file_size=1024 * 1024 * 20, required=False)  # 20 MB limit

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.disable_csrf = True
        self.helper.layout = Layout(
            HTML('<p class="text-body-secondary fst-italic">Your name and contact information will automatically be '
                 'shared with our support team when you submit this form.</p>'),
            'subject',
            'description',
            'attachments',
        )


class AuthTokenForm(forms.Form):
    token = forms.CharField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.disable_csrf = True
        self.helper.layout = Layout(
            HTML("<p>To continue, you'll need to create an Auth Token in RT. For instructions on how to do this, "
                 "<a href='https://lnldb.readthedocs.io/en/latest/help/accounts/linking-rt.html'>click here</a>.</p>"),
            'token',
        )
