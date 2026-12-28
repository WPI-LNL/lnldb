"""
An encumbrance and its lines, written by hand or proposed by a purchase order upload.
"""
from crispy_forms.layout import Div, Layout
from django import forms
from django.core.exceptions import ValidationError
from django.forms.models import inlineformset_factory

from data.forms import LinesInlineFormSet
from finance.forms.entries import BaseAllocationForm, RowSinceOpened, name_boxes
from finance.forms.fields import QUICK_SELECTS, finance_form_helper
from finance.models import Encumbrance, ParsedTransaction, TransactionStatus, fiscal_year_for


def unname_receipt(form):
    """
    The receipt box for someone who may not view receipts: the plain upload
    box, without the line above it that names the file kept. A new upload
    still replaces it; taking it off is left to someone who can see what it is.
    """
    form.fields['receipt_file'].widget = forms.FileInput()


class EncumbranceForm(RowSinceOpened, forms.ModelForm):
    """
    What an encumbrance's lines share: what the purchase is and the quote. The
    money itself is on the lines; see :class:`EncumbranceLineFormSet`.

    One description is all it asks for.
    """

    class Meta:
        model = Encumbrance
        fields = ('description', 'receipt_file')
        widgets = {
            'description': forms.TextInput(attrs={'placeholder': 'e.g. Spring gear order'}),
        }
        help_texts = {'description': ''}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = finance_form_helper()
        self.helper.layout = Layout(Div('description', 'receipt_file', css_class='fin-form-grid is-two'))


class EncumbranceLineForm(RowSinceOpened, BaseAllocationForm):
    """
    One line of an encumbrance: an amount, and where it is charged.

    Always an expense, always Pending, and never on a bank line. The date is the
    day the encumbrance was logged, as a split's entries take the bank line's. A
    line left without a description of its own takes the encumbrance's, so the ledger
    never shows a blank; and the box starts empty again on the edit page when
    the line only ever had that, so renaming the encumbrance renames it too.
    """
    # The receipt is not asked for: the purchase has not happened yet, and the
    # quote, if there is one, is the encumbrance's.
    REQUIRED_ON_EXPENSES = ('fund_source', 'lnl_spend_category')

    amount = forms.DecimalField(max_digits=12, decimal_places=2, label="Amount")

    class Meta(BaseAllocationForm.Meta):
        # linked_event has to be listed here, not only declared on the base
        # class: a ModelForm only saves the fields in Meta.fields. A sub-rental
        # is usually booked before its invoice exists, so encumbering it is
        # exactly when somebody knows which show it is for.
        fields = ('amount', 'description', 'fund_source', 'lnl_spend_category',
                  'fr_line_target', 'project_tag', 'linked_event', 'is_projection')
        widgets = dict(BaseAllocationForm.Meta.widgets, description=forms.TextInput(
            attrs={'placeholder': 'Same as the encumbrance'}))

    def __init__(self, *args, **kwargs):
        self.encumbrance_date = kwargs.pop('encumbrance_date', None)
        self.encumbrance_description = kwargs.pop('encumbrance_description', '')
        called = kwargs.pop('encumbrance_called', self.encumbrance_description)
        super().__init__(*args, **kwargs)
        # Shown unsigned, as it is typed: see clean_amount().
        if self.instance.pk:
            self.initial['amount'] = abs(self.instance.amount)
            if self.instance.description == called:
                self.initial['description'] = ''
        amount = self.fields['amount'].widget
        amount.attrs['step'] = '0.01'
        amount.attrs['class'] = (amount.attrs.get('class', '') + ' fin-line-amount').strip()
        name_boxes(self)
        self._remember_amount()

    def _entry_fiscal_year(self):
        """
        The encumbrance's year: a new line has no date of its own yet. A saved
        line of a purchase order keeps the PO's date, so its own year.
        """
        if self.encumbrance_date and not (self.instance.pk and self.instance.po_line_id):
            return fiscal_year_for(self.encumbrance_date)
        return super()._entry_fiscal_year()

    def _direction(self):
        """ Always an expense: you cannot encumber money coming in. """
        return 'expense'

    def clean_amount(self):
        """ Reject zero, and normalize whatever sign was typed to negative. """
        amount = self.cleaned_data['amount']
        if amount == 0:
            raise ValidationError("Enter a non-zero amount.")
        # Encumbrances are always outgoing money; accept either sign from the
        # user and normalize, rather than making them remember the convention.
        return -abs(amount)

    def clean(self):
        """ Take the day the encumbrance was logged, and its description when the line has none. """
        cleaned = super().clean()
        # A line from a purchase order keeps the PO's date when edited later.
        if self.encumbrance_date and not self.instance.po_line_id:
            self.instance.effective_date = self.encumbrance_date
        if not (cleaned.get('description') or '').strip():
            cleaned['description'] = self.encumbrance_description
            self.instance.description = self.encumbrance_description
        self.instance.parent_transaction = None
        self.instance.status = TransactionStatus.PENDING
        return cleaned


class POEncumbranceLineForm(EncumbranceLineForm):
    """
    One encumbrance line a purchase order upload proposes, on its review page.

    The same form as a hand-made encumbrance's line, filled in from the PO line
    the way the queue fills in a Workday line (the PO line reads like one, and
    its suggestions are handed in already worked out) and starting on the side
    of the account the PO line is in. Pass ``po_line`` and ``suggestions``.
    """

    def __init__(self, *args, **kwargs):
        # Before the base runs: it sets the side while building the form.
        self.po_line = kwargs.pop('po_line')
        super().__init__(*args, **kwargs)

    def _apply_partition_default(self):
        """ Start on the PO line's account's side, as its journal line will. """
        saved, self.parent_transaction = self.parent_transaction, self.po_line
        try:
            super()._apply_partition_default()
        finally:
            self.parent_transaction = saved


class BaseEncumbranceLineFormSet(LinesInlineFormSet):
    """
    The lines of one encumbrance that are still open.

    A line already matched to its Workday charge is an ordinary entry now, and
    is changed from its own page; offering it here would let one form undo a
    match by editing the amount.
    """

    def __init__(self, *args, **kwargs):
        self.encumbrance_date = kwargs.pop('encumbrance_date', None)
        self.encumbrance_description = kwargs.pop('encumbrance_description', '')
        # What it was called before this save, which a line with nothing of its own is drawn blank for.
        self.encumbrance_called = kwargs.pop('encumbrance_called', self.encumbrance_description)
        super().__init__(*args, **kwargs)
        # One empty line to fill in on a new encumbrance; none under the lines
        # an existing one already has. "Add a line" adds more.
        self.extra = 0 if self.instance.pk else 1

    def get_queryset(self):
        # Kept, as Django keeps its own: it is asked for once a line, and a new queryset would read them all again.
        if not hasattr(self, '_open_lines'):
            self._open_lines = super().get_queryset().filter(parent_transaction__isnull=True).order_by('pk')
        return self._open_lines

    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        kwargs['encumbrance_date'] = self.encumbrance_date
        kwargs['encumbrance_description'] = self.encumbrance_description
        kwargs['encumbrance_called'] = self.encumbrance_called
        return kwargs

    def clean(self):
        """
        An encumbrance with no money on it sets nothing aside. And a line gone
        from it since the page was drawn stops the save, which would otherwise
        leave out what was typed on that line and say nothing.
        """
        super().clean()
        if any(form.instance.pk is None and not self._should_delete_form(form) for form in self.initial_forms):
            raise ValidationError(
                "A line here was matched to its Workday charge or removed since you opened the page. Open the "
                "page again to change the rest.")
        if any(self.errors):
            return
        live = [form for form in self.forms
                if form.cleaned_data and not form.cleaned_data.get('DELETE')]
        if live:
            return
        if self.instance.pk and self.instance.lines.filter(parent_transaction__isnull=False).exists():
            # Every open line was taken off, but some were matched already:
            # what is left is done.
            return
        raise ValidationError("An encumbrance needs at least one line with an amount. To "
                              "cancel it altogether, delete it instead.")


EncumbranceLineFormSet = inlineformset_factory(
    Encumbrance, ParsedTransaction, form=EncumbranceLineForm,
    formset=BaseEncumbranceLineFormSet, fk_name='encumbrance', extra=1, can_delete=True,
    renderer=QUICK_SELECTS,
)
