"""The new member's welcome page and profile wizard: their details, contact information and, if they ask for texts, a
code sent to their phone to check the number. Home sends a new member here once (``events/views/indices.py``)."""
from random import randint

from crispy_forms.bootstrap import AppendedText
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Div, Field, HTML, Layout, Row
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MinLengthValidator
from django.http import HttpResponseRedirect
from django.shortcuts import render, reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from formtools.wizard.views import SessionWizardView

from emails.generators import generate_sms_email
from helpers.mixins import LoginRequiredMixin

from .ldap import get_student_id
from .models import PhoneVerificationCode, carrier_choices


def _section(title):
    """A section heading inside an onboarding form."""
    return HTML('<h2 class="h5 border-bottom pb-1 mt-4 mb-3">%s</h2>' % title)


def _helper(*layout):
    """A crispy helper for a form rendered inside the page's own <form> (onboarding.html)."""
    helper = FormHelper()
    helper.form_tag = False
    helper.disable_csrf = True
    helper.layout = Layout(*layout)
    return helper


def _hide_labels(form, *names):
    """These fields show only their placeholder; a label above the group names them."""
    for name in names:
        form.fields[name].label = ''


class OnboardingUserInfoForm(forms.ModelForm):
    """Wizard step one: name, nickname, email, class year, student ID and WPI box."""
    first_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'placeholder': 'First Name'}))
    last_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'placeholder': 'Last Name'}))
    nickname = forms.CharField(max_length=32, required=False, widget=forms.TextInput(attrs={'placeholder': 'Nickname'}))
    email = forms.EmailField(required=True)
    class_year = forms.CharField(validators=[MinLengthValidator(4), MaxLengthValidator(4)], required=False,
                                 widget=forms.NumberInput(attrs={'placeholder': 'Class Year'}))
    student_id = forms.CharField(validators=[MinLengthValidator(9), MaxLengthValidator(9)], required=False,
                                 label='Student ID', widget=forms.NumberInput(attrs={'placeholder': 'Student ID'}))
    wpibox = forms.IntegerField(required=False, label='WPI Box number',
                                widget=forms.NumberInput(attrs={'placeholder': 'WPI Box Number'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _hide_labels(self, 'first_name', 'last_name')
        self.helper = _helper(
            _section('Personal Information'),
            HTML('<label class="form-label">Name<span class="asteriskField">*</span></label>'),
            Row(Div('first_name', css_class='col-sm-6'), Div('last_name', css_class='col-sm-6')),
            'nickname',
            'email',
            _section('Student Information'),
            Row(Div('class_year', css_class='col-sm-4')),
            Row(Div('student_id', css_class='col-sm-6'), Div('wpibox', css_class='col-sm-6')),
        )

    def clean_class_year(self):
        return self.cleaned_data['class_year'] or None

    def clean_student_id(self):
        if settings.SYNC_STUDENT_ID:
            uid = get_student_id(self.instance.username)
            if uid and (self.cleaned_data['student_id'] == uid or not self.cleaned_data['student_id']):
                return int(uid)
        if self.cleaned_data['student_id'] not in ['', None]:
            return self.cleaned_data['student_id']
        return None

    class Meta:
        model = get_user_model()
        fields = ('first_name', 'last_name', 'nickname', 'email', 'class_year', 'student_id', 'wpibox')


class OnboardingContactInfoForm(forms.Form):
    """Wizard step two: address, phone, and whether to get texts (which needs a carrier)."""
    address = forms.CharField(max_length=128, required=False, widget=forms.TextInput(attrs={
        'placeholder': 'Street Address / Office #'
    }))
    line_2 = forms.CharField(max_length=32, required=False, widget=forms.TextInput(attrs={
        'placeholder': 'Building, Apt. #, etc.'
    }))
    city = forms.CharField(max_length=32, required=False, widget=forms.TextInput(attrs={'placeholder': 'City'}))
    state = forms.CharField(max_length=32, required=False, widget=forms.TextInput(attrs={'placeholder': 'State'}))
    phone = forms.CharField(required=False, widget=forms.NumberInput(attrs={'placeholder': '10-digit phone number'}),
                            validators=[MinLengthValidator(10), MaxLengthValidator(10)])
    sms = forms.ChoiceField(choices=((True, 'Yes, I consent to receiving text messages from LNL'),
                                     (False, 'No, I do not wish to receive text messages from LNL at this time')),
                            initial=True, required=False, widget=forms.RadioSelect)
    carrier = forms.ChoiceField(choices=(('', 'Please select your carrier...'),) + carrier_choices[1:], required=False)

    def __init__(self, has_address, *args, **kwargs):
        super(OnboardingContactInfoForm, self).__init__(*args, **kwargs)

        _hide_labels(self, 'address', 'line_2', 'city', 'state', 'sms')
        address = 'address'
        rest = ''
        if has_address:
            self.fields['address'].widget.attrs['readonly'] = True
            self.fields['address'].widget.attrs['placeholder'] = 'Already Complete'
            address = AppendedText('address', mark_safe('<i class="bi bi-check-circle" aria-hidden="true"></i>'))
            rest = 'd-none'
        self.helper = _helper(
            _section('Contact Information'),
            HTML('<label class="form-label">Address / Office Location</label>'),
            Row(Div(address, css_class='col-sm-9'), Div(Field('line_2', wrapper_class=rest), css_class='col-sm-3')),
            Row(Div(Field('city', wrapper_class=rest), css_class='col-sm-6'),
                Div(Field('state', wrapper_class=rest), css_class='col-sm-6')),
            'phone',
            HTML('<label class="form-label">Consent to receive text messages from LNL</label>'
                 '<p>LNL may periodically send you SMS text messages containing information about your business with '
                 'us. This method of communication will never be used for marketing purposes and you may opt out at '
                 'any time.</p>'),
            'sms',
            'carrier',
            HTML('<p class="text-body-secondary small pt-2">By clicking next you agree to our '
                 '<a href="https://lnl.wpi.edu/legal/privacy/" target="_blank">Privacy Policy</a></p>'),
        )

    def save(self):
        pass

    def clean_carrier(self):
        sms = self.cleaned_data.get('sms')
        carrier = self.cleaned_data.get('carrier')
        if sms == 'True' and not carrier:
            raise ValidationError('Please select your cellular carrier')
        return carrier

    def clean_phone(self):
        phone = self.cleaned_data.get('phone')
        sms = self.cleaned_data.get('sms')
        if sms == 'True' and phone in [None, '']:
            raise ValidationError('To receive SMS text messages from LNL you must provide your phone number')
        return phone


class SMSVerificationForm(forms.Form):
    """Wizard step three, only if they asked for texts: the code texted to them, valid for 30 minutes."""
    code = forms.CharField(label='', widget=forms.NumberInput,
                           validators=[MinLengthValidator(6), MaxLengthValidator(6)])

    def __init__(self, user, *args, **kwargs):
        super(SMSVerificationForm, self).__init__(*args, **kwargs)
        self.user = user
        self.helper = _helper(
            _section('SMS Verification'),
            HTML('<p>A verification code was just sent to your phone. Check your messages and enter the 6-digit code '
                 'below.</p>'),
            'code',
            HTML('<div class="alert alert-secondary small">Didn\'t get your code? It may take a few minutes, so be '
                 'patient. If after a few minutes you still haven\'t received your code, make sure you\'ve entered '
                 'your phone number correctly then try again.</div>'),
        )

    def clean_code(self):
        code = PhoneVerificationCode.objects.get(user=self.user)
        if int(self.cleaned_data.get('code')) != code.code:
            raise ValidationError('Invalid code')
        if code.timestamp < timezone.now() - timezone.timedelta(minutes=30):
            raise ValidationError('This code has expired. Please go back and try again.')
        return self.cleaned_data.get('code')

    def save(self):
        code = PhoneVerificationCode.objects.get(user=self.user)
        code.delete()


# --- The pages ----------------------------------------------------------------------------------------------------

@login_required
def new_member_welcome(request):
    """ Welcome message for new members that kicks off the onboarding process """
    context = {
        'format': 'title',
        'page': {
            'inverted': True,
            'title': 'Welcome to Lens&nbsp;and&nbsp;Lights!',
            'subtitle': 'Let\'s finish getting you set up',
            'btn_color': 'yellow',
            'btn_txt': 'Get Started',
            'skip_btn': True,
            'skip_color': '#999',
            'skip_href': reverse('home')
        },
        'next_href': reverse('accounts:onboarding-wizard')
    }
    return render(request, 'onboarding.html', context)


class OnboardingWizard(SessionWizardView, LoginRequiredMixin):
    """The new member wizard: their details, contact information and, if they ask for texts, a code sent to their
    phone to check the number."""
    template_name = 'onboarding.html'
    form_list = [OnboardingUserInfoForm, OnboardingContactInfoForm]

    def get_form_instance(self, step):
        self.instance_dict = {'0': self.request.user}
        return super().get_form_instance(step)

    def get_form_initial(self, step):
        if settings.SYNC_STUDENT_ID:
            self.initial_dict = {
                '0': {'student_id': get_student_id(self.request.user.username)},
                '1': {'phone': self.request.user.phone}
            }
        else:
            self.initial_dict = {'1': {'phone': self.request.user.phone}}
        return super().get_form_initial(step)

    def get_form_kwargs(self, step=None):
        if self.request.user.addr and step == '1':
            return {'has_address': True}
        elif step == '1':
            return {'has_address': False}
        if step == '2':
            return {'user': self.request.user}
        return {}

    def process_step(self, form):
        if self.steps.current == '1':
            # The contact step.
            sms_enabled = form.cleaned_data['sms']
            self.request.user.phone = form.cleaned_data['phone']

            # No phone number, no texts.
            if form.cleaned_data['phone'] in [None, '']:
                sms_enabled = 'False'
            if sms_enabled == 'True':
                self.request.user.carrier = form.cleaned_data['carrier']
            else:
                self.request.user.carrier = ''
            self.request.user.save()

            # Add the code step if they want texts, or take it out if they changed their mind.
            end = len(self.form_list)
            exists = False
            for i in range(end):
                if self.form_list[str(i)] == SMSVerificationForm:
                    exists = True
                    if sms_enabled == 'False':
                        del self.form_list[str(i)]
            if sms_enabled == 'True':
                if not exists:
                    self.form_list[str(end)] = SMSVerificationForm

                # Text them a six-digit code, replacing any earlier one.
                code = randint(100000, 999999)
                message = {
                    "user": self.request.user,
                    "message": str(code) + "\nUse this code for LNL verification"
                }
                email = generate_sms_email(message)
                email.send()
                existing_code = PhoneVerificationCode.objects.filter(user=self.request.user).first()
                if existing_code:
                    existing_code.delete()
                PhoneVerificationCode.objects.create(user=self.request.user, code=code)

                # No texts until the code is confirmed: the carrier is cleared now and set again by the code step.
                self.request.user.carrier = ''
                self.request.user.save()
        return self.get_form_step_data(form)

    def done(self, form_list, **kwargs):
        form_data = [form.cleaned_data for form in form_list]
        contact_info = form_data[1]
        for form in form_list:
            form.save()
        if contact_info['address'] or contact_info['city'] or contact_info['state']:
            if contact_info['address'] and contact_info['line_2']:
                line_1 = ', '.join([contact_info['address'], contact_info['line_2']])
            else:
                line_1 = contact_info['address'] + contact_info['line_2']
            if contact_info['city'] and contact_info['state']:
                line_2 = ', '.join([contact_info['city'], contact_info['state']])
            else:
                line_2 = contact_info['city'] + contact_info['state']
            address = '\n'.join([line_1, line_2]).strip('\n')
            self.request.user.addr = address
        if contact_info['sms'] == 'True' and contact_info['phone']:
            self.request.user.carrier = contact_info['carrier']
        self.request.user.onboarded = True
        self.request.user.save()
        messages.success(self.request, 'Success! Your profile has been updated.')
        return HttpResponseRedirect(reverse('home'))
