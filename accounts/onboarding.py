"""The new member's welcome page and profile wizard: their details, their contact information, then the LNL Repeater
Guidelines to agree to or skip (``docs/plans/radios.md``, R12). Home sends a new member here once after each login,
until they finish (``events/views/indices.py``)."""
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
from formtools.wizard.views import SessionWizardView

from helpers.mixins import LoginRequiredMixin

from . import graph, radios
from .forms import SECTION_HEADING, RepeaterAgreementForm
from .ldap import get_student_id


def _section(title):
    """A section heading inside an onboarding form."""
    return HTML(SECTION_HEADING % title)


def _helper(*layout):
    """A crispy helper for a form rendered inside the page's own <form> (onboarding.html)."""
    helper = FormHelper()
    helper.form_tag = False
    helper.disable_csrf = True
    helper.layout = Layout(*layout)
    return helper


class OnboardingUserInfoForm(forms.ModelForm):
    """Wizard step one: name, nickname, email, class year, WPI ID (while there is none on record) and WPI box."""
    # Every box keeps its label: a placeholder is gone once the box is filled, and the names come filled in from WPI
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    nickname = forms.CharField(max_length=32, required=False,
                               help_text="What people call you, if not your first name. Shown with your name.")
    email = forms.EmailField(required=True, help_text="Where LNL writes to you.")
    class_year = forms.IntegerField(min_value=1962, required=False, help_text="The year you graduate.")
    # A text box: a number box adds spinners, which mean nothing for an ID
    student_id = forms.CharField(validators=[MinLengthValidator(9), MaxLengthValidator(9)], required=False,
                                 label='WPI ID', widget=forms.TextInput(attrs={'inputmode': 'numeric'}))
    wpibox = forms.IntegerField(required=False, label='WPI box number', help_text="Your campus mailbox, if you have one.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.student_id:
            del self.fields['student_id']
        self.helper = _helper(
            _section('Personal information'),
            Row(Div('first_name', css_class='col-sm-6'), Div('last_name', css_class='col-sm-6')),
            'nickname',
            'email',
            _section('WPI information'),
            Row(Div('class_year', css_class='col-sm-4')),
            Row(*(Div(name, css_class='col-sm-6') for name in ('student_id', 'wpibox') if name in self.fields)),
            HTML('{% load lnldb_tags %}{% club_details as club %}'
                 '<p class="text-body-secondary small pt-2">We keep these details as our '
                 '<a href="{{ club.privacy_url }}" target="_blank" rel="noopener">Privacy Policy<span class="visually-hidden"> (opens in a new tab)</span></a> says.</p>'),
        )

    def clean_student_id(self):
        return graph.wpi_id_for_form(self.instance, self.cleaned_data['student_id'])

    class Meta:
        model = get_user_model()
        fields = ('first_name', 'last_name', 'nickname', 'email', 'class_year', 'student_id', 'wpibox')


class OnboardingContactInfoForm(forms.Form):
    """Wizard step two: address and phone."""
    address = forms.CharField(max_length=128, required=False, label='Street address or office')
    line_2 = forms.CharField(max_length=32, required=False, label='Building or apartment')
    city = forms.CharField(max_length=32, required=False)
    state = forms.CharField(max_length=32, required=False)
    # A text box, as on the profile: lnl.js writes the number as (508) 555-0100, which a number box would empty
    phone = forms.CharField(max_length=24, required=False, label='Phone number', widget=forms.TextInput(attrs={
        'inputmode': 'tel', 'autocomplete': 'tel'}))

    def __init__(self, has_address, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if has_address:
            # The address on file is shown, not offered again: it changes on the profile
            for name in ('address', 'line_2', 'city', 'state'):
                del self.fields[name]
            address = HTML('<p>On file: {{ user.addr|linebreaksbr }}. <a href="{% url \'accounts:update\' user.pk %}">'
                           'Change it on your profile.</a></p>')
        else:
            address = Layout(Row(Div('address', css_class='col-sm-9'), Div('line_2', css_class='col-sm-3')),
                             Row(Div('city', css_class='col-sm-6'), Div('state', css_class='col-sm-6')))
        self.helper = _helper(
            _section('Contact information'),
            address,
            Field('phone', data_lnl_phone="true"),
        )

    def save(self):
        pass


# --- The pages ----------------------------------------------------------------------------------------------------

@login_required
def new_member_welcome(request):
    """ Welcome message for new members that kicks off the onboarding process """
    if not request.user.is_lnl:
        return HttpResponseRedirect(reverse('home'))
    return render(request, 'onboarding.html', {'inverted': True, 'next_href': reverse('accounts:onboarding-wizard')})


class OnboardingWizard(LoginRequiredMixin, SessionWizardView):
    """The new member wizard: their details, their contact information, then the repeater guidelines, which someone
    who has already agreed, or whose access was revoked, doesn't see. Someone whose profile is
    locked is sent back to Home, and so is anyone not in LNL: the profile form keeps class year, WPI box and WPI ID to
    members, and the guidelines are theirs to answer."""
    template_name = 'onboarding.html'
    form_list = [OnboardingUserInfoForm, OnboardingContactInfoForm, RepeaterAgreementForm]
    condition_dict = {'2': lambda wizard: not wizard.request.user.repeater_ok
                      and wizard.request.user.repeater_agreement != wizard.request.user.REVOKED}

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.locked:
            messages.info(request, "Your profile is locked. Write to the Secretary to change it.")
            return HttpResponseRedirect(reverse('home'))
        if request.user.is_authenticated and not request.user.is_lnl:
            return HttpResponseRedirect(reverse('home'))
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        """Open at the first step with what was typed so far, since going back or a second tab asks for the page again.
        formtools would empty every step. What was typed is kept with the login, and goes once the wizard is finished
        or someone else signs in."""
        return self.render_goto_step(self.steps.first)

    def get_form_instance(self, step):
        self.instance_dict = {'0': self.request.user}
        return super().get_form_instance(step)

    def get_form_initial(self, step):
        self.initial_dict = {'1': {'phone': self.request.user.phone}}
        if settings.SYNC_STUDENT_ID:
            self.initial_dict['0'] = {'student_id': get_student_id(self.request.user.username)}
        return super().get_form_initial(step)

    def get_form_kwargs(self, step=None):
        if step == '1':
            return {'has_address': bool(self.request.user.addr)}
        if step == '2':
            return {'onboarding': True}
        return {}

    def process_step(self, form):
        """Save each step's details as it is passed, so leaving with Maybe later keeps them. The repeater guidelines
        are the last step, and their answer is saved by ``done``."""
        user = self.request.user
        if self.steps.current == '0':
            form.save()
        elif self.steps.current == '1':
            contact_info = form.cleaned_data
            if any(contact_info.get(name) for name in ('address', 'line_2', 'city', 'state')):
                # Two lines, "street, building" then "city, state", leaving out whatever is blank.
                lines = (', '.join(filter(None, (contact_info[one], contact_info[other])))
                         for one, other in (('address', 'line_2'), ('city', 'state')))
                user.addr = '\n'.join(filter(None, lines))
            user.phone = contact_info['phone']
            user.save(update_fields=['addr', 'phone'])
        return super().process_step(form)

    def done(self, form_list, **kwargs):
        self.request.user.onboarded = True
        self.request.user.save(update_fields=['onboarded'])
        # The step is left out for someone who has already agreed, and formtools can't read a step it left out
        agreement = self.get_cleaned_data_for_step('2') if '2' in self.get_form_list() else None
        if agreement:
            radios.record_agreement(self.request.user, agreement['answer'])
        messages.success(self.request, "You're all set. Find something to do under Events > Crew wanted.")
        return HttpResponseRedirect(reverse('home'))
