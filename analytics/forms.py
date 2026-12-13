"""The forms on analytics' editing pages: a charge line's classification and splits, the rules, the equipment types, and
leaving an event out."""
from decimal import Decimal

from django import forms

from analytics.models import (ChargeClassification, ChargeKind, ChargeSplit, ClassificationRule, EquipmentType,
                              EventExclusion)
from events.models import Vendor

SELECT = {'class': 'form-select'}
TEXT = {'class': 'form-control'}


class LineForm(forms.Form):
    """What one charge line is. Saving it makes the line a person's choice."""
    kind = forms.ModelChoiceField(ChargeKind.objects.none(), widget=forms.Select(attrs=SELECT))
    equipment_type = forms.ModelChoiceField(EquipmentType.objects.none(), required=False,
                                            empty_label='No equipment type', widget=forms.Select(attrs=SELECT))
    vendor = forms.ModelChoiceField(Vendor.objects.none(), required=False, empty_label='No vendor',
                                    widget=forms.Select(attrs=SELECT))

    def __init__(self, *args, current=None, form_id='', **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if form_id:
                field.widget.attrs['form'] = form_id
            # A row of boxes in a table has no labels on screen, so each says what it is to a screen reader.
            field.widget.attrs['aria-label'] = field.label or name.replace('_', ' ').capitalize()
            field.widget.attrs['class'] = 'form-select lnl-row-select'
        self.fields['kind'].queryset = ChargeKind.objects.all()
        self.fields['equipment_type'].queryset = EquipmentType.objects.all()
        self.fields['vendor'].queryset = Vendor.objects.all()
        if current is not None:
            self.fields['kind'].initial = current.kind
            self.fields['equipment_type'].initial = current.equipment_type
            self.fields['vendor'].initial = current.vendor

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get('kind')
        if kind is not None and not kind.takes_equipment_type:
            cleaned['equipment_type'] = None
        return cleaned


class SplitForm(forms.ModelForm):
    class Meta:
        model = ChargeSplit
        fields = ('equipment_type', 'amount', 'notes')
        widgets = {'equipment_type': forms.Select(attrs=SELECT),
                   'amount': forms.NumberInput(attrs=dict(TEXT, step='0.01', **{'data-split-amount': 'true'})),
                   'notes': forms.TextInput(attrs=TEXT)}


SplitFormSet = forms.inlineformset_factory(ChargeClassification, ChargeSplit, form=SplitForm, extra=2,
                                           can_delete=True)


class SplitNoteForm(forms.Form):
    """Why splits that don't add up are right anyway."""
    split_note = forms.CharField(required=False, label="Why they don't add up",
                                 widget=forms.Textarea(attrs=dict(TEXT, rows=2)))


class RuleForm(forms.ModelForm):
    class Meta:
        model = ClassificationRule
        fields = ('priority', 'active', 'match_on', 'pattern', 'applies_to', 'event_kind', 'min_value', 'max_value',
                  'kind', 'equipment_type', 'collect', 'notes')
        widgets = {
            'priority': forms.NumberInput(attrs=TEXT), 'match_on': forms.Select(attrs=SELECT),
            'pattern': forms.TextInput(attrs=TEXT), 'applies_to': forms.Select(attrs=SELECT),
            'event_kind': forms.Select(attrs=SELECT), 'min_value': forms.NumberInput(attrs=TEXT),
            'max_value': forms.NumberInput(attrs=TEXT), 'kind': forms.Select(attrs=SELECT),
            'equipment_type': forms.Select(attrs=SELECT), 'notes': forms.Textarea(attrs=dict(TEXT, rows=2)),
        }


class EquipmentForm(forms.ModelForm):
    class Meta:
        model = EquipmentType
        fields = ('purchase_price', 'yearly_upkeep', 'replace_share', 'notes')
        widgets = {'purchase_price': forms.NumberInput(attrs=dict(TEXT, step='0.01')),
                   'yearly_upkeep': forms.NumberInput(attrs=dict(TEXT, step='0.01')),
                   'replace_share': forms.NumberInput(attrs=dict(TEXT, step='0.05', min='0', max='1')),
                   'notes': forms.TextInput(attrs=TEXT)}

    def clean_replace_share(self):
        share = self.cleaned_data['replace_share']
        if share is None or not (Decimal('0') <= share <= Decimal('1')):
            raise forms.ValidationError('Give a share from 0 to 1.')
        return share


EquipmentFormSet = forms.modelformset_factory(EquipmentType, form=EquipmentForm, extra=0)


class ExclusionForm(forms.ModelForm):
    class Meta:
        model = EventExclusion
        fields = ('reason',)
        widgets = {'reason': forms.TextInput(attrs=TEXT)}
        labels = {'reason': 'Why leave it out'}

    def clean_reason(self):
        reason = (self.cleaned_data.get('reason') or '').strip()
        if not reason:
            raise forms.ValidationError('Say why it is left out.')
        return reason
