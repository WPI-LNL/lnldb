"""
Splitting one bank line into several entries, which must add up to it to the cent.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.forms.models import inlineformset_factory
from django.utils.functional import cached_property

from data.forms import LinesInlineFormSet
from finance.forms.entries import BaseAllocationForm, RowSinceOpened, name_boxes
from finance.forms.fields import QUICK_SELECTS
from finance.models import ParsedTransaction, TransactionStatus, WorkdayTransaction, dollars
from finance.suggestions import suggest_all


class SplitLineForm(RowSinceOpened, BaseAllocationForm):
    """
    One entry on the split form.

    The form has no date column (an entry happened when the purchase did)
    so, like :class:`ReconcileForm`, the date is inherited from the bank line
    rather than typed.
    """
    REQUIRED_ON_EXPENSES = ('fund_source',)
    REQUIRED_ON_REVENUE = ('fund_source',)
    #: What an empty box says in a cell that holds more than one box, in place of Django's dashes.
    EMPTY_BOXES = {'linked_multibill': "No multi-bill", 'non_event_revenue_type': "No revenue type",
                   'funding_request': "No request", 'fr_line_target': "No line"}

    class Meta(BaseAllocationForm.Meta):
        fields = ('amount', 'description', 'fund_source', 'lnl_spend_category',
                  'fr_line_target', 'funding_request', 'project_tag', 'linked_event',
                  'linked_multibill', 'non_event_revenue_type', 'audit_explanation')

    def has_changed(self):
        """
        Treat a new row with no amount as the blank row it is.

        Blank rows are drawn with the fund and category filled in from the bank
        line, and a posted form isn't filled in again. So without this every
        row left unused looks half-finished, and refuses the save for its
        missing amount. A row with no amount puts nothing on the line.
        """
        if not self.instance.pk and not (self.data.get(self.add_prefix('amount')) or '').strip():
            return False
        return super().has_changed()

    def _inherit_effective_date(self):
        """
        Take the date from the bank line being split.

        ``effective_date`` carries a ``default=timezone.localdate``, so a slice
        built by this form is never missing one: it silently has *today's*,
        which can be a whole fiscal year after the purchase. The date is not a
        preference here, it is a property of the purchase, so it is taken
        outright rather than filled in only when blank.
        """
        parent = self._parent()
        if parent is not None:
            self.instance.effective_date = parent.accounting_date

    def _parent(self):
        """ The bank line being split: the one the form was given, or else the entry's own. """
        return self.parent_transaction or self.instance.parent_transaction

    def _direction(self):
        """
        Take the direction from the bank line, not from the typed amount.

        Every slice has to run the same way as the line it splits, so the sign
        tells the form nothing it does not already know, and read from what
        was typed, a cost entered as ``4400.40`` became a revenue row and lost
        its spend category. A refund is the exception, as on a queue row: money
        coming in that belongs on the expense side.
        """
        parent = self._parent()
        if parent is not None:
            positive = parent.net_amount > 0
            return 'revenue' if positive and not self._refund_selected() else 'expense'
        return super()._direction()

    def _keep_refund_routing(self):
        """
        Keep the routing a refund took from its purchase.

        The table shows the columns of the line's own direction, and a refund
        on money coming in is an expense: its spend category and FR line aren't
        on the row, so they come back blank. Put into ``cleaned_data`` before
        the checks run, so a refund on a funding request still names its line.
        """
        if not self.instance.refund_of_id:
            return
        original = self.instance.refund_of
        for name in ParsedTransaction.REFUND_INHERITED:
            if name in self.fields:
                self.cleaned_data[name] = getattr(original, name)
            setattr(self.instance, name, getattr(original, name))

    def clean_amount(self):
        """
        Give the amount the bank line's sign, whichever sign was typed.

        Amounts are typed as they read on the receipt, as the encumbrance form
        takes them; ``-4400.40`` out of habit is the same answer.
        """
        amount = self.cleaned_data.get('amount')
        parent = self._parent()
        if amount is None or parent is None:
            return amount
        return -abs(amount) if parent.net_amount < 0 else abs(amount)

    def clean(self):
        """
        Inherit the purchase date before the model gets a look at it, and
        reopen the slice.

        Re-saving a split reopens it, and the page settles it again once every
        slice is saved. Checked while still Settled, each slice is weighed
        against its siblings' *old* amounts, so moving money from one settled
        slice to another could never balance one slice at a time.
        """
        self._keep_refund_routing()
        cleaned = super().clean()
        self._inherit_effective_date()
        self.instance.status = TransactionStatus.PENDING
        return cleaned

    def save(self, commit=True):
        """ Re-inherit the date, then full-clean before writing. """
        instance = super().save(commit=False)
        self._inherit_effective_date()
        if commit:
            instance.full_clean()
            instance.save()
        return instance

    def __init__(self, *args, **kwargs):
        """ Mark the amount box so the split form's running total can find it. """
        super().__init__(*args, **kwargs)
        # Shown unsigned, as it is typed: see clean_amount().
        if self.initial.get('amount') is not None:
            self.initial['amount'] = abs(Decimal(str(self.initial['amount'])))
        # Appended, not assigned: _style_widgets() has already put
        # form-control here and replacing the attribute would strip it.
        amount = self.fields['amount'].widget
        amount.attrs['step'] = '0.01'
        amount.attrs['class'] = (amount.attrs.get('class', '') + ' split-amount').strip()
        # A table cell, not a paragraph. Every field in Meta.fields has to be
        # on screen: one the table leaves out is posted blank, and the formset
        # saves that blank over whatever the slice already held.
        note = self.fields.get('audit_explanation')
        if note is not None:
            note.widget.attrs['rows'] = 1
            note.widget.attrs.setdefault('placeholder', 'Why, if it needs saying')
        # These share a table cell with other boxes, so an empty one says which box it is.
        for name, nothing in self.EMPTY_BOXES.items():
            if name in self.fields:
                self.fields[name].empty_label = nothing
        name_boxes(self)


class BaseSplitFormSet(LinesInlineFormSet):
    """
    Enforces the split-purchase mandate: the slices must add up to the bank
    line to the cent. This is the formset-level guard behind the disabled
    'Save' button in the UI.
    """
    def __init__(self, *args, **kwargs):
        """
        Accept the bank line being split, which every slice needs, and whether
        the person saving may settle, without which a settled entry can't be
        removed.
        """
        self.parent_transaction = kwargs.pop('parent_transaction', None)
        self.can_settle = kwargs.pop('can_settle', True)
        self._offered = {}
        super().__init__(*args, **kwargs)
        # Two blank rows to split into; a line already split opens with its entries alone.
        if not self.is_bound and not self.initial_form_count():
            self.extra = 2

    def get_form_kwargs(self, index):
        """ Pass the parent line down to each slice form. """
        kwargs = super().get_form_kwargs(index)
        kwargs['parent_transaction'] = self.parent_transaction or self.instance
        if not self.is_bound:
            # The same line on every row, so its routing is worked out once.
            kwargs.update(suggestions=self.suggestions, offered=self._offered)
        return kwargs

    @cached_property
    def suggestions(self):
        """ The routing the bank line implies, for the rows and for the page. """
        return suggest_all(self.parent_transaction or self.instance)

    def clean(self):
        """
        Require the slices to add up to the bank line, to the cent.

        Returns early when individual forms already have errors: a slice that
        failed its own validation has no amount to add up, and complaining
        about the total on top of that hides the error that matters.
        """
        super().clean()
        if any(form.instance.pk is None and not self._should_delete_form(form) for form in self.initial_forms):
            raise ValidationError(
                "An entry here was removed since you opened the page. Open the page again to change how it is split.")
        if any(self.errors):
            return

        parent = self.parent_transaction or self.instance
        if parent is None or parent.pk is None:
            return

        # Entries written since the page was drawn aren't in the total below,
        # so the line would come to more than Workday charged.
        on_page = [form.instance.pk for form in self.forms if form.instance.pk]
        if parent.slices.exclude(pk__in=on_page).exists():
            raise ValidationError(
                "This line has entries that weren't here when you opened the page. Open the page again to "
                "change how it is split.")

        for form in self.forms:
            if not form.cleaned_data or not form.cleaned_data.get('DELETE') or form.instance.pk is None:
                continue
            # The database won't orphan a refund, so its purchase stays until
            # the refund goes.
            if form.instance.refunds.exists():
                raise ValidationError(
                    "%s has a refund recorded against it. Remove the refund first."
                    % (form.instance.description or "An entry you deleted"))
            # Read from the database: SplitLineForm.clean() has already set
            # every row to Pending, to be settled again once saved.
            if not self.can_settle and ParsedTransaction.objects.filter(
                    pk=form.instance.pk, status=TransactionStatus.SETTLED).exists():
                raise ValidationError(
                    "%s is settled, and you don't have permission to unsettle it."
                    % (form.instance.description or "An entry you deleted"))

        total = Decimal('0.00')
        live_forms = 0
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get('DELETE'):
                continue
            amount = form.cleaned_data.get('amount')
            if amount is None:
                continue
            total += amount
            live_forms += 1

        if live_forms == 0:
            raise ValidationError("A line needs at least one entry.")

        if total != parent.net_amount:
            # Unsigned, as the amounts are typed.
            remainder = abs(parent.net_amount) - abs(total)
            raise ValidationError(
                "The entries add up to %s but the line is %s: %s. "
                "They must add up to the line exactly before it can be saved: put any difference "
                "on an entry of its own, such as Adjustments."
                % (dollars(abs(total)), dollars(abs(parent.net_amount)),
                   "%s is left to settle" % dollars(remainder) if remainder > 0
                   else "%s too much is entered" % dollars(-remainder)))
        # No check that every slice runs the line's way: SplitLineForm gives
        # each one the line's sign and direction, so half an expense cannot be
        # turned into revenue by splitting it.


SplitFormSet = inlineformset_factory(
    WorkdayTransaction, ParsedTransaction, form=SplitLineForm, formset=BaseSplitFormSet,
    fk_name='parent_transaction', extra=2, can_delete=True,
    renderer=QUICK_SELECTS,
)
