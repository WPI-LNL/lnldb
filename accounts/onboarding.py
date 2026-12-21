"""The new member's welcome page and profile wizard: their details, their contact information, then the LNL Repeater
Guidelines to agree to or skip (``docs/plans/radios.md``, R12). Home sends a new member here once after each login,
until they finish (``events/views/indices.py``)."""
from crispy_forms.bootstrap import AppendedText
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Div, Field, HTML, Layout, Row
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.validators import MaxLengthValidator, MinLengthValidator
from django.http import HttpResponseRedirect
from django.shortcuts import render, reverse
from django.utils.safestring import mark_safe
from formtools.wizard.views import SessionWizardView

from helpers.mixins import LoginRequiredMixin

from . import graph, radios
from .forms import RepeaterAgreementForm
from .ldap import get_student_id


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
    """These fields show only their placeholder, which names them to a screen reader too; a label above the group
    names them all."""
    for name in names:
        attrs = form.fields[name].widget.attrs
        form.fields[name].label = ''
        attrs['aria-label'] = attrs['placeholder']


class OnboardingUserInfoForm(forms.ModelForm):
    """Wizard step one: name, nickname, email, class year, student ID (while there is none on record) and WPI box."""
    first_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'placeholder': 'First name'}))
    last_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'placeholder': 'Last name'}))
    nickname = forms.CharField(max_length=32, required=False, widget=forms.TextInput(attrs={'placeholder': 'Nickname'}))
    email = forms.EmailField(required=True)
    class_year = forms.CharField(validators=[MinLengthValidator(4), MaxLengthValidator(4)], required=False,
                                 widget=forms.NumberInput(attrs={'placeholder': 'Class year'}))
    student_id = forms.CharField(validators=[MinLengthValidator(9), MaxLengthValidator(9)], required=False,
                                 label='Student ID', widget=forms.NumberInput(attrs={'placeholder': 'Student ID'}))
    wpibox = forms.IntegerField(required=False, label='WPI Box number',
                                widget=forms.NumberInput(attrs={'placeholder': 'WPI Box number'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _hide_labels(self, 'first_name', 'last_name')
        if self.instance.student_id:
            del self.fields['student_id']
        self.helper = _helper(
            _section('Personal information'),
            HTML('<label class="form-label">Name<span class="asteriskField">*</span></label>'),
            Row(Div('first_name', css_class='col-sm-6'), Div('last_name', css_class='col-sm-6')),
            'nickname',
            'email',
            _section('Student information'),
            Row(Div('class_year', css_class='col-sm-4')),
            Row(*(Div(name, css_class='col-sm-6') for name in ('student_id', 'wpibox') if name in self.fields)),
        )

    def clean_class_year(self):
        return self.cleaned_data['class_year'] or None

    def clean_student_id(self):
        student_id = graph.typed_wpi_id(self.instance, self.cleaned_data['student_id'])
        if not student_id and settings.SYNC_STUDENT_ID:
            uid = graph.wpi_id(get_student_id(self.instance.username))
            if uid and not graph.taken(self.instance, uid):
                return uid
        return student_id

    class Meta:
        model = get_user_model()
        fields = ('first_name', 'last_name', 'nickname', 'email', 'class_year', 'student_id', 'wpibox')


class OnboardingContactInfoForm(forms.Form):
    """Wizard step two: address and phone."""
    address = forms.CharField(max_length=128, required=False, widget=forms.TextInput(attrs={
        'placeholder': 'Street address / office #'
    }))
    line_2 = forms.CharField(max_length=32, required=False, widget=forms.TextInput(attrs={
        'placeholder': 'Building, apt. #, etc.'
    }))
    city = forms.CharField(max_length=32, required=False, widget=forms.TextInput(attrs={'placeholder': 'City'}))
    state = forms.CharField(max_length=32, required=False, widget=forms.TextInput(attrs={'placeholder': 'State'}))
    # A text box, as on the profile: lnl.js writes the number as (508) 555-0100, which a number box would empty
    phone = forms.CharField(max_length=24, required=False, widget=forms.TextInput(attrs={
        'placeholder': 'Phone number', 'inputmode': 'tel', 'autocomplete': 'tel'}))

    def __init__(self, has_address, *args, **kwargs):
        super().__init__(*args, **kwargs)

        _hide_labels(self, 'address', 'line_2', 'city', 'state')
        address = 'address'
        rest = ''
        if has_address:
            self.fields['address'].widget.attrs['readonly'] = True
            self.fields['address'].widget.attrs['placeholder'] = 'Already complete'
            address = AppendedText('address', mark_safe('<i class="bi bi-check-circle" aria-hidden="true"></i>'))
            rest = 'd-none'
        self.helper = _helper(
            _section('Contact information'),
            HTML('<label class="form-label">Address / office location</label>'),
            Row(Div(address, css_class='col-sm-9'), Div(Field('line_2', wrapper_class=rest), css_class='col-sm-3')),
            Row(Div(Field('city', wrapper_class=rest), css_class='col-sm-6'),
                Div(Field('state', wrapper_class=rest), css_class='col-sm-6')),
            Field('phone', data_lnl_phone="true"),
            HTML('<p class="text-body-secondary small pt-2">By clicking next you agree to our '
                 '<a href="https://lnl.wpi.edu/legal/privacy/" target="_blank">Privacy Policy</a></p>'),
        )

    def save(self):
        pass


# --- The pages ----------------------------------------------------------------------------------------------------

@login_required
def new_member_welcome(request):
    """ Welcome message for new members that kicks off the onboarding process """
    return render(request, 'onboarding.html', {'inverted': True, 'next_href': reverse('accounts:onboarding-wizard')})


class OnboardingWizard(LoginRequiredMixin, SessionWizardView):
    """The new member wizard: their details, their contact information, then the repeater guidelines, which someone
    who has already agreed doesn't see. Someone whose profile is locked is sent back to Home."""
    template_name = 'onboarding.html'
    form_list = [OnboardingUserInfoForm, OnboardingContactInfoForm, RepeaterAgreementForm]
    condition_dict = {'2': lambda wizard: not wizard.request.user.repeater_ok}

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.locked:
            messages.info(request, "Your profile is locked. Write to the Secretary to change it.")
            return HttpResponseRedirect(reverse('home'))
        return super().dispatch(request, *args, **kwargs)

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
        elif step == '2':
            return {'onboarding': True}
        return {}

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
        self.request.user.phone = contact_info['phone']
        self.request.user.onboarded = True
        self.request.user.save()
        # The step is left out for someone who has already agreed, and formtools can't read a step it left out
        agreement = self.get_cleaned_data_for_step('2') if '2' in self.get_form_list() else None
        if agreement:
            radios.record_agreement(self.request.user, agreement['answer'])
        messages.success(self.request, 'Profile saved.')
        return HttpResponseRedirect(reverse('home'))
