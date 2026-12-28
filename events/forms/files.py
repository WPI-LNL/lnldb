"""
Quotes and documents, attachments and the pull list.
"""
from crispy_forms.helper import FormHelper
from django import forms
from django.db.models import Q

from events.models import EventAttachment, Location, PullItem


class MakeDocumentForm(forms.Form):
    """Making an estimate or a quote when something is wrong with the price: the reason, kept in the event's history."""
    reason = forms.CharField(required=False, label="Reason", help_text="Kept in the event's history.")

    def __init__(self, *args, reason_required=False, **kwargs):
        super().__init__(*args, **kwargs)
        if reason_required:
            self.fields['reason'].required = True
        else:
            del self.fields['reason']
        self.helper = FormHelper()
        self.helper.form_tag = False


class AcceptQuoteForm(forms.Form):
    """Who said yes to a quote, and anything they added."""
    who = forms.CharField(max_length=128, label="Who accepted it?")
    note = forms.CharField(max_length=255, required=False, label="What they said",
                           help_text="For example \"by email, if we can start at 6\".")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False


class AttachmentForm(forms.ModelForm):
    """One file on an event, or a link to one, with a note. The services a file is for are not asked any more; the ones
    tagged before stay."""

    def __init__(self, event, *args, **kwargs):
        self.event = event
        super().__init__(*args, **kwargs)

    def full_clean(self):
        """A link or file that was refused is empty to the model, which would then ask for one as well."""
        super().full_clean()
        if {'attachment', 'link'} & self.errors.keys():
            self.errors.pop(forms.forms.NON_FIELD_ERRORS, None)

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.event = self.event
        if commit:
            obj.save()
            self.save_m2m()
        return obj

    class Meta:
        model = EventAttachment
        fields = ('attachment', 'link', 'note')
        widgets = {'note': forms.Textarea(attrs={'rows': 2, 'placeholder': 'What it is, such as Stage plot'})}


class PullItemForm(forms.ModelForm):
    """One line of a pull list. It can be pulled from any place that holds gear, and keeps one that no longer does.

    ``priced`` is for an event whose kind is priced item by item: the line has a price too, which only someone who can
    change what the client pays (``adjust_event_charges``) may set, so for anyone else it is shown but can't be changed
    (``may_price``), and a Back box beside Pulled. They can't change how many there are of a line that has a price, or
    remove it, either. On any other event the line has neither. A saved line's Pulled and Back are ticked on the event's
    page, never here, so saving the table can't undo what was ticked since it was opened.
    """

    def __init__(self, *args, priced=False, may_price=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.price_is_fixed = priced and not may_price and self.instance.charged
        if not priced:
            for name in ('unit_price', 'per', 'periods', 'returned'):
                del self.fields[name]
        else:
            self.fields['unit_price'].widget.attrs.update({'min': 0, 'step': '0.01'})
            self.fields['periods'].widget.attrs['placeholder'] = 'From dates'
            if not may_price:
                for name in ('unit_price', 'per', 'periods'):
                    self.fields[name].disabled = True
                self.fields['quantity'].disabled = self.price_is_fixed
        for name in ('pulled', 'returned'):
            if self.instance.pk and name in self.fields:
                self.fields[name].disabled = True
        self.fields['source'].queryset = Location.objects.filter(
            Q(holds_equipment=True) | Q(pk=self.instance.source_id)).order_by('name')
        self.fields['source'].empty_label = "Not said"

    def clean(self):
        cleaned = super().clean()
        if self.price_is_fixed and cleaned.pop('DELETE', False):
            # Taken out of what was sent too: the formset passes over the errors of a line it is told to remove
            self.data = self.data.copy()
            del self.data[self.add_prefix('DELETE')]
            self.add_error(None, "This line has a price, so only an officer, or a crew chief before the review, can "
                                 "remove it.")
        return cleaned

    @classmethod
    def for_adding(cls, event):
        """The short form under the event's pull list: how many, what, and from where, which starts at the place of the
        line added last."""
        last = event.pull_list.exclude(source=None).order_by('-pk').first()
        form = cls(prefix='pull', initial={'source': last.source_id if last else None})
        form.fields['quantity'].widget.attrs.update({'class': 'form-control', 'min': 1})
        form.fields['item'].widget.attrs.update({'class': 'form-control', 'placeholder': 'What to bring'})
        form.fields['source'].widget.attrs.update({'class': 'form-select'})
        form.fields['source'].empty_label = "Pull from…"
        return form

    class Meta:
        model = PullItem
        fields = ('quantity', 'item', 'source', 'note', 'unit_price', 'per', 'periods', 'pulled', 'returned')
