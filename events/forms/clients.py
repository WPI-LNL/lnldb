"""
Client forms: adding and editing a client, what it counts as, checking its billing, handing it to a new owner,
asking for one, and the client's Workday form.
"""
import uuid

from ajax_select.fields import AutoCompleteSelectField, AutoCompleteSelectMultipleField
from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Field, Layout, Submit
from django import forms
from django.db.models import prefetch_related_objects
from easymde.widgets import EasyMDEEditor

from data.forms import FieldAccessForm, FieldAccessLevel, Section
from events.fields import WorkdayFundField, keep_fund
from events.forms.basics import check_worktag
from events.models import ClientCategory, Event2019, Organization, OrganizationTransfer, OrgBillingVerificationEvent


class IOrgForm(FieldAccessForm):
    """The client form officers use. In parts (contact, money, people and notes), listed beside it; each part's fields
    are shown, read-only or hidden by the user's object permissions on the client (``FieldAccess`` below). A locked
    client's name and owner are read-only."""
    def __init__(self, request_user, *args, **kwargs):
        self.helper = FormHelper()
        read_only = 'rw'
        instance = kwargs['instance']
        if instance is not None and instance.locked is True:
            read_only = 'r'
        tabs = [
            Section(
                'Contact',
                Field('name', css_class=read_only),
                'category',
                'exec_email',
                Field('address', rows=3),
                Field('phone', data_lnl_phone="true"),
                'associated_orgs',
            ),
            Section(
                'Money',
                'workday_fund',
                Field('worktag', placeholder='Such as 1234-CC'),
            ),
            Section(
                'People',
                Field('user_in_charge', css_class=read_only),
                'associated_users',
            ),
            Section('Notes', 'notes', 'delinquent'),
        ]
        self.helper.layout = Layout(
            *tabs,
            # One form adds a client and edits one; its button says which.
            FormActions(Submit('save', 'Save changes' if getattr(kwargs.get('instance'), 'pk', None) else 'Add client'),
                        css_class='lnl-form-actions lnl-form-actions-sticky'),
        )
        super().__init__(request_user, *args, **kwargs)
        keep_fund(self)
        if 'category' in self.fields:
            self.fields['category'].empty_label = "No category"
        # The box prints each person's groups, which is a query a person unless they are fetched together.
        prefetch_related_objects(list(self.initial.get('associated_users') or []), 'groups')
        if read_only == 'r':
            for name in {'name', 'user_in_charge'} & set(self.fields):
                self.fields[name].disabled = True  # for everyone, until it is unlocked in the admin

    def clean_worktag(self):
        return check_worktag(self.cleaned_data['worktag'])

    class Meta:
        model = Organization
        fields = ('name', 'category', 'exec_email', 'address', 'phone', 'associated_orgs',
                  'workday_fund', 'worktag', 'user_in_charge', 'associated_users', 'notes', 'delinquent')

    user_in_charge = AutoCompleteSelectField('Users', label="Owner")
    associated_orgs = AutoCompleteSelectMultipleField('Orgs', required=False, label="Related clients")
    associated_users = AutoCompleteSelectMultipleField('Users', required=False, label="People")
    workday_fund = WorkdayFundField(required=False)
    worktag = forms.CharField(required=False, help_text='Ends in two letters, such as -AG, -CC, -GF, -GR or -DE')
    notes = forms.CharField(widget=EasyMDEEditor(), label="Internal notes", required=False)

    class FieldAccess:
        internal_notes_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.view_org_notes", instance),
            exclude=('notes', 'delinquent')
        )

        internal_notes_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.view_org_notes", instance),
            enable=('notes', 'delinquent')
        )

        billing_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.show_org_billing", instance),
            exclude=('workday_fund', 'worktag')
        )

        billing_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.edit_org_billing", instance),
            enable=('workday_fund', 'worktag')
        )

        members_view = FieldAccessLevel(
            lambda user, instance: not user.has_perm("events.list_org_members", instance),
            exclude=('user_in_charge', 'associated_users',)
        )

        members_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.edit_org_members", instance),
            enable=('associated_users',)
        )

        owner_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.transfer_org_ownership", instance),
            enable=('user_in_charge',)
        )

        everything_else_edit = FieldAccessLevel(
            lambda user, instance: user.has_perm("events.edit_org", instance),
            enable=('name', 'category', 'exec_email', 'address', 'phone', 'associated_orgs')
        )


class CountsAsForm(forms.Form):
    """Count one event under another category than its client's, with the reason, or clear it to count as its client does.
    A category that counts as nothing isn't offered, and nor are LNL's own: the event's LNL's own box says that."""
    category = forms.ModelChoiceField(queryset=None, required=False, empty_label="As its client", label="Counts as",
                                      widget=forms.Select(attrs={'class': 'form-select'}))
    reason = forms.CharField(max_length=200, required=False, label="Why",
                             widget=forms.TextInput(attrs={'class': 'form-control'}))

    def __init__(self, *args, event, **kwargs):
        kwargs.setdefault('initial', {'category': event.category_override_id, 'reason': event.category_reason})
        super().__init__(*args, prefix='counts', **kwargs)
        self.fields['category'].queryset = ClientCategory.objects.exclude(counts_as='').exclude(
            counts_as=ClientCategory.CountsAs.INTERNAL)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('category') is not None and not cleaned.get('reason'):
            self.add_error('reason', "Say why this event doesn't count as its client does.")
        return cleaned


class IOrgVerificationForm(forms.ModelForm):
    """Records that someone checked a client's billing details on a date (``OrgBillingVerificationEvent``)."""
    def __init__(self, org, *args, **kwargs):
        self.helper = FormHelper()
        self.org = org
        self.helper.layout = Layout(
            Field('date'),
            Field('verified_by'),
            Field('note', rows=3),
            FormActions(
                Submit('save', 'Mark as valid'),
            )
        )
        super().__init__(*args, **kwargs)

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.org = self.org
        if commit:
            obj.save()
        return obj

    class Meta:
        model = OrgBillingVerificationEvent
        fields = ('date', 'verified_by', 'note')
        widgets = {'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    verified_by = AutoCompleteSelectField('Officers')


class AddToClientsForm(forms.Form):
    """Asks whether to add an event's requester to the clients they aren't a member of: one unticked box each."""

    def __init__(self, *args, person, clients, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['clients'] = forms.ModelMultipleChoiceField(
            queryset=clients, required=False, widget=forms.CheckboxSelectMultiple,
            label="Add %s to" % person,
            help_text="Members can see the client's events and billing, and act for it.")
        self.helper = FormHelper()
        self.helper.form_tag = False


class ExternalOrgUpdateForm(forms.ModelForm):
    """The client form a client's own people use: contact details, who is associated, and the fund and worktag."""
    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.layout = Layout(
            'exec_email',
            Field('address', rows=3),
            Field('phone', data_lnl_phone="true"),
            'associated_users',
            'workday_fund',
            Field('worktag', placeholder='Such as 1234-CC'),
            FormActions(
                Submit('save', 'Save changes'),
            )
        )
        super().__init__(*args, **kwargs)
        prefetch_related_objects(list(self.initial.get('associated_users') or []), 'groups')  # as in IOrgForm
        keep_fund(self)

    associated_users = AutoCompleteSelectMultipleField('Users', required=True, label="People")
    workday_fund = WorkdayFundField(required=False)
    worktag = forms.CharField(required=False, help_text='Ends in two letters, such as -AG, -CC, -GF, -GR or -DE')

    def clean_worktag(self):
        return check_worktag(self.cleaned_data['worktag'])

    class Meta:
        model = Organization
        fields = ('exec_email', 'address', 'phone', 'associated_users', 'workday_fund', 'worktag')


class OrgXFerForm(forms.ModelForm):
    """Start handing a client to another of its associated people. Saving makes an ``OrganizationTransfer`` with a
    new link ID; the view emails the link."""
    def __init__(self, org, user, *args, **kwargs):
        self.user = user
        self.org = org
        self.helper = FormHelper()
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.layout = Layout(
            'new_user_in_charge',
            FormActions(
                Submit('save', 'Ask to transfer'),
            )
        )
        super().__init__(*args, **kwargs)

        self.fields['new_user_in_charge'].queryset = org.associated_users.exclude(id=org.user_in_charge_id)
        self.fields['new_user_in_charge'].empty_label = "Choose a person"
        self.fields['new_user_in_charge'].label = "New owner"
        self.fields['new_user_in_charge'].help_text = (
            "Someone already among its people. A link that finishes the transfer is emailed to the current owner "
            "and to its email address.")

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.initiator = self.user
        obj.old_user_in_charge = self.org.user_in_charge
        obj.org = self.org
        if not obj.uuid:
            obj.uuid = uuid.uuid4()
        if commit:
            obj.save()
        return obj

    class Meta:
        model = OrganizationTransfer
        fields = ('new_user_in_charge',)


class SelfServiceOrgRequestForm(forms.Form):
    """Someone outside LNL asks for a new client to be set up. The view emails the request; nothing is saved."""

    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.form_method = 'post'
        self.helper.form_action = ''
        self.helper.layout = Layout(
            'client_name',
            'email',
            'address',
            Field('phone', data_lnl_phone="true"),
            FormActions(
                Submit('save', 'Send request'),
            )
        )
        super().__init__(*args, **kwargs)

    client_name = forms.CharField(max_length=128, label="Organization name", help_text='Such as Lens & Lights.')
    email = forms.EmailField(help_text='Your exec board alias, such as lnl@wpi.edu.')
    address = forms.CharField(widget=forms.Textarea(attrs={'rows': 3}), help_text='Such as Campus Center 339.')
    phone = forms.CharField(max_length=15, help_text='Such as (508) 555-0100.')


class WorkdayForm(forms.ModelForm):
    """The client's bill payment form (``WorkdayEntry``): fund, worktag and comments. Unlike the client forms, the
    worktag is required here."""
    def __init__(self, *args, **kwargs):
        self.helper = FormHelper()
        self.helper.layout = Layout(
            'workday_fund',
            Field('worktag', placeholder='Such as 1234-CC'),
            'workday_form_comments',
            FormActions(
                Submit('submit', 'Pay'),
            )
        )
        super().__init__(*args, **kwargs)
        keep_fund(self)
        self.fields['workday_form_comments'].label = 'Comments'

    def clean_worktag(self):
        return check_worktag(self.cleaned_data['worktag'])

    class Meta:
        model = Event2019
        fields = 'workday_fund', 'worktag', 'workday_form_comments'

    workday_fund = WorkdayFundField(label='Funding source')
    worktag = forms.CharField(required=True, help_text='Ends in two letters, such as -AG, -CC, -GF, -GR or -DE')
