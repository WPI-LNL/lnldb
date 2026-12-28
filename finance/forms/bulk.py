"""
The bulk bars of the ledger and the queue, which change, settle or encumber the rows ticked.
"""
from django import forms
from django.utils.formats import date_format

from finance.forms.entries import name_boxes
from finance.forms.fields import (FRLineChoiceField, FundSourceSelect, LineRequestChoiceField, ProjectTagChoiceField,
                                  fr_request_mismatch, offer_fr_lines, open_fr_lines)
from finance.models import (DrawsOn, FundSource, ParsedTransaction, SpendCategory, TransactionStatus, dollars,
                            line_charge_problem)
from helpers.util import row_ids


#: Added where a bulk action refuses something a single row could save past.
BULK_CHECK_HINT = ("If that's right anyway, save it on the line's own row or page, where you can "
                   "tick Save anyway and say why.")


def bulk_refusal(exc):
    """
    A row a bulk action left alone, in words: what the model said, and how to
    save past it when it was only checks (finance.checks).
    """
    from finance.checks import Check

    errors = [error for errors in exc.error_dict.values() for error in errors] \
        if hasattr(exc, 'error_dict') else list(exc.error_list)
    text = '; '.join(message for error in errors for message in error)
    if errors and all(isinstance(error, Check) for error in errors):
        text = "%s %s" % (text, BULK_CHECK_HINT)
    return text


class BulkSelectionForm(forms.Form):
    """
    Shared behavior for the three forms that act on a ticked set of rows.

    All three (the ledger's bulk bar, the queue's bulk reconcile and its
    bulk encumbrance draw) are the same shape: a hidden field that
    JavaScript fills with row ids, and a bar of controls rendered over a dark
    background.
    """

    # Optional so that submitting with nothing ticked reaches the view's
    # "Nothing was selected" message. Required, it fails here instead and the
    # Treasurer is told that a hidden field they have never seen is missing,
    # and the view's own branch for it becomes unreachable.
    selected = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        """
        Build the form, let the subclass finish it, then style what resulted.

        The order is the point. :meth:`BulkReconcileForm.build_fields` swaps
        the fund widget for a :class:`FundSourceSelect`, and a freshly
        constructed widget carries none of the attributes set on the one it
        replaced, so styling before that runs silently loses the class on the
        one control that most needs it. Making it a hook means a subclass
        cannot get that order wrong by forgetting to re-style.
        """
        super().__init__(*args, **kwargs)
        self.build_fields()
        self._style_for_dark_bar()

    def build_fields(self):
        """
        Hook for filling in querysets and swapping widgets, before the bar's
        styling is put on them. No-op by default.
        """

    def _style_for_dark_bar(self):
        """
        Put ``form-control`` (``form-select`` on a select, ``form-check-input`` on
        a tick box) on every visible widget.

        The bar these render into is dark and sets a light text color. A bare
        ``<select>`` inherits that color while keeping the browser's own white
        background, so it comes out white on white. ``form-control`` states
        both. These are plain ``Form``\\ s, so they get none of
        :meth:`BaseAllocationForm._style_widgets`.
        """
        for field in self.fields.values():
            if isinstance(field.widget, forms.HiddenInput):
                continue
            existing = field.widget.attrs.get('class', '')
            # Guarded so calling this twice cannot stack duplicate classes,
            # the same way BaseAllocationForm._style_widgets guards.
            wanted = ('form-check-input' if isinstance(field.widget, forms.CheckboxInput)
                      else 'form-select' if isinstance(field.widget, forms.Select) else 'form-control')
            if wanted not in existing.split():
                field.widget.attrs['class'] = ('%s %s' % (existing, wanted)).strip()

    @property
    def selected_ids(self):
        """
        The ticked row ids, parsed out of the hidden field.

        Fragments that are no row's id (words, a number longer than any id)
        are dropped rather than raising: the value is assembled by JavaScript,
        and a malformed one should narrow the selection, not 500 the page.
        """
        return row_ids(self.cleaned_data.get('selected', '').split(','))


class BulkActionForm(BulkSelectionForm):
    """ Backs the slide-up bulk action bar on the spreadsheet ledger. """
    ACTIONS = (
        ('project_tag', 'Assign project'),
        ('lnl_spend_category', 'Assign spend category'),
        ('fund_source', 'Assign fund'),
        ('status', 'Set status'),
    )

    action = forms.ChoiceField(choices=ACTIONS)
    project_tag = ProjectTagChoiceField()
    lnl_spend_category = forms.ModelChoiceField(
        queryset=SpendCategory.objects.active(), required=False, label="Spend category")
    # Funds that need a line are left out on purpose: the line cannot be
    # chosen in bulk, so applying one would leave every row it touched invalid.
    fund_source = forms.ModelChoiceField(
        queryset=FundSource.objects.active().filter(draws_on=DrawsOn.NOTHING),
        required=False, label="Fund",
        help_text="Funds that draw on a funding request or a budget are set one entry at a "
                  "time, so the line can be named.")
    status = forms.ChoiceField(choices=[('', '---')] + list(TransactionStatus.choices),
                               required=False)

    def build_fields(self):
        """ Name the pickers, which have no labels on the bar. """
        name_boxes(self)

    def clean(self):
        """
        Require a value for whichever action was chosen.

        The bar shows one value field per action and hides the rest, so the
        chosen action's own field is the only one that can be required, and
        which one that is is not known until the form is submitted.
        """
        cleaned = super().clean()
        action = cleaned.get('action')
        if action and not cleaned.get(action):
            self.add_error(action, "Pick a value to apply.")
        return cleaned


class BulkReconcileForm(BulkSelectionForm):
    """
    Reconcile a batch of queue rows that all take the same routing.

    A monthly export arrives with a dozen Amazon supply orders on it, and every
    one of them is Consumables out of Legacy. Answering the same
    two questions twelve times is the work this page exists to remove, not the
    work it exists to make.

    Deliberately expense-only. "The same settings" for money coming in means
    "the same event", which is a different question with a different picker and
    is rarely true of a batch; revenue rows in a selection are reported and left
    alone rather than being quietly given expense routing that the database
    would refuse anyway.
    """
    # Required for the same reason ReconcileForm requires it: an expense that
    # does not say where the money came from is not reconciled, it is filed.
    #
    # Every active fund is offered, funding-request money included: a batch
    # charged to one award is the ordinary shape of a funding request being
    # spent. Such a fund needs an FR line named beside it, which is what the
    # line picker below is for.
    fund_source = forms.ModelChoiceField(
        queryset=FundSource.objects.none(), label="Fund")
    # Blank unless the chosen fund needs them, which is also when routing.js
    # unhides them: exactly as on a queue row, request box included, so a
    # line is picked here the way it is picked everywhere else. clean() below
    # pairs the line with the fund and with the request.
    fr_request = LineRequestChoiceField()
    fr_line_target = FRLineChoiceField()
    # The same tick box the per-row form carries, for the same reason: charging
    # spending to another year's request is legitimate (a late invoice, a
    # carried-over award) but it has to be meant rather than mis-picked.
    allow_cross_year_fr = forms.BooleanField(
        required=False, label="Other year",
        help_text="Only if the spending belongs to another year's request.")
    lnl_spend_category = forms.ModelChoiceField(
        queryset=SpendCategory.objects.none(), required=False, label="Spend category")
    project_tag = ProjectTagChoiceField()

    def build_fields(self):
        """ Fill in the querysets and fit the two routing pickers. """
        self.fields['fund_source'].queryset = FundSource.objects.active()
        self.fields['lnl_spend_category'].queryset = SpendCategory.objects.active()

        # Every open request, not one fiscal year's, because a selection has no
        # one year to narrow to: the rows in it can be from either side of a
        # July. Each request leads with its year (FundingRequest.short_label)
        # and the view checks the year row by row, so nothing crosses unnoticed.
        offer_fr_lines(self, open_fr_lines())
        self.fields['fr_line_target'].help_text = (
            "Every open funding request is listed, so check the year on the request you "
            "pick from.")

        fund = self.fields['fund_source']
        fund.widget = FundSourceSelect(attrs={'class': 'fin-fund-source'})
        fund.widget.choices = fund.choices

    def clean(self):
        """
        Fund and FR line are a pair, and the bar has to say so itself.

        The view validates every row it writes, so a mismatched pair would be
        caught, but as the same refusal repeated once per selected line, with
        the fix being a field on a bar that has already been dismissed. Said
        here it is one error against the box to change, before anything is
        written. The rules are ParsedTransaction.clean()'s, worded as
        BaseAllocationForm._check_fund_and_fr_line words them, and the line has
        to be on the request chosen beside it, as on a queue row.
        """
        cleaned = super().clean()
        fund = cleaned.get('fund_source')
        line = cleaned.get('fr_line_target')

        problem = line_charge_problem(fund, line)
        if problem:
            # A check the row can save past, but there's no bulk override: one
            # reason shouldn't cover rows nobody looked at (finance.checks).
            self.add_error('fr_line_target', "%s %s" % (problem, BULK_CHECK_HINT))
        elif line is not None:
            mismatch = fr_request_mismatch(line, cleaned.get('fr_request'))
            if mismatch:
                self.add_error('fr_line_target', mismatch)
        return cleaned


class OpenEncumbranceChoiceField(forms.ModelChoiceField):
    """ Open encumbrance lines, labeled with what is left rather than what was asked for. """

    def label_from_instance(self, obj):
        """ ``Spring gear order · Lights · $296.45 still encumbered · Aug 20, 2025``. """
        return "%s · %s still encumbered · %s" % (
            obj.encumbrance_label, dollars(abs(obj.amount)),
            date_format(obj.effective_date, 'M j, Y'))


class BulkEncumbranceForm(BulkSelectionForm):
    """
    Draw one encumbrance down across a whole selection of queue rows.

    The case this exists for: a single encumbrance is written for a job, and
    Workday then delivers it as ten separate invoice lines. Matching them one
    at a time works (the encumbrance survives each draw) but it is the same
    ten-times-over interaction the bulk bar exists to remove, and the balance to
    keep track of between clicks is the thing most likely to be got wrong.

    No routing fields, unlike :class:`BulkReconcileForm`: the answer to "where
    does this money go" is already written on the encumbrance, and asking it
    again here would let a bulk action contradict the thing it is drawing from.
    """
    encumbrance = OpenEncumbranceChoiceField(
        queryset=ParsedTransaction.objects.none(), required=False,
        label="Encumbrance", empty_label="Draw from encumbrance…")

    def build_fields(self):
        """ Resolve the open encumbrances per instance, newest first. """
        self.fields['encumbrance'].queryset = (
            ParsedTransaction.objects
            .filter(parent_transaction__isnull=True,
                    status=TransactionStatus.PENDING,
                    amount__lt=0)
            .select_related('encumbrance')
            .order_by('-effective_date', 'encumbrance', 'pk'))
        name_boxes(self)
