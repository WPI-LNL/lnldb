"""
The forms that write one entry.

:class:`BaseAllocationForm` holds the rules every entry form shares. The
Entry page uses :class:`AllocationForm` and the queue :class:`ReconcileForm`.
:class:`KeepsOthers` and :class:`RowSinceOpened` hold a save back only when
two people changed the same box.
"""
import datetime
from decimal import Decimal, InvalidOperation

from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.layout import Layout, LayoutObject
from django import forms
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db.models import F, Q, Value
from django.forms.utils import pretty_name
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from data.forms import DynamicFieldContainer
from data.since_opened import LineSinceOpened, SinceOpened, mark
from finance.checks import check_form, note_override
from finance.forms.fields import (FRLineChoiceField, FundSourceSelect, FundingRequestChoiceField,
                                  LineRequestChoiceField, MultiBillChoiceField, ProjectTagChoiceField, QUICK_SELECTS,
                                  RefundTargetChoiceField, RevenueSourceSelect, cross_year_problem, finance_form_helper,
                                  fr_request_mismatch, offer_fr_lines, open_fr_lines)
from finance.models import (FundingRequest, FundSource, MultiBilling, ParsedTransaction, ProjectTag, RevenueSource,
                            SpendCategory, current_fiscal_year, dollars, event_passthrough_category, fiscal_year_for,
                            line_charge_problem, money, own_fund_for_account, refund_window, summed_money)
from finance.suggestions import AWARD, lookups_for_form, suggest_all, suggest_description


def name_boxes(form):
    """
    Name each box for a screen reader by its field, on a form drawn without labels: a table's row, or a bulk bar.

    The cross-year tick box is left out, because its words are always beside it.
    """
    for name, field in form.fields.items():
        if name != 'allow_cross_year_fr' and not field.widget.is_hidden:
            field.widget.attrs['aria-label'] = field.label or pretty_name(name)


#: What the request pickers offer: every request, closed ones included, newest
#: first, because SGA pays for a request after the spending, often once it is
#: closed. Budgets too, for SGA's deposit and money returned to SGA. Built once:
#: working out its totals' SQL again for each row was a good part of the queue.
REQUESTS_TO_PAY = FundingRequest.objects.with_totals().order_by('-fiscal_year', 'kind', 'reference', 'name')


class BaseAllocationForm(forms.ModelForm):
    """
    Shared behavior for editing a :class:`ParsedTransaction`.

    The Poka-Yoke rule (revenue routing and expense routing are mutually
    exclusive) is enforced by *removing* the irrelevant fields from the form
    entirely, so a revenue form is structurally incapable of submitting a spend
    category even if the client-side JS is bypassed.

    The fields in ``ParsedTransaction.SHARED_FIELDS`` are the exceptions, and
    appear on both: ``linked_event`` (revenue earned by an event, costs
    incurred for one), ``fund_source`` (money leaving a fund, money arriving in
    one) and ``funding_request`` (SGA's reimbursement in, money SGA takes back
    out).
    """
    # The queue draws this form twenty-five times a page. A formset names its own: see the factories below.
    default_renderer = QUICK_SELECTS

    linked_event = AutoCompleteSelectField('Events', required=False, label="Linked event",
                                           help_text="Search by event name or client", show_help_text=False)
    project_tag = ProjectTagChoiceField()
    # Not saved: the line says which request it is on. It narrows the line
    # picker to that request's lines, and in the queue it is filled in from the
    # memo's request number even when the line cannot be. See
    # LineRequestChoiceField.
    fr_request = LineRequestChoiceField()
    fr_line_target = FRLineChoiceField()

    # Ticking this widens the FR picker to other years. It is not a model
    # field: charging across fiscal years is legal, it just has to be meant.
    allow_cross_year_fr = forms.BooleanField(
        required=False, label="Charge another year",
        help_text="Only if the spending belongs to another year's request.")

    # Required on every expense-side form. Left off revenue forms entirely,
    # because a DB constraint forbids revenue from carrying expense routing.
    REQUIRED_ON_EXPENSES = ()
    # Required when the row is money coming in. Only the fund can be: it is
    # the one routing field both directions share that every line must name.
    REQUIRED_ON_REVENUE = ()

    class Meta:
        model = ParsedTransaction
        fields = ('amount', 'effective_date', 'description', 'linked_event', 'linked_multibill',
                  'non_event_revenue_type', 'fund_source', 'lnl_spend_category',
                  'fr_line_target', 'funding_request', 'project_tag', 'is_projection',
                  'refund_of', 'audit_explanation', 'receipt_file')
        widgets = {
            'effective_date': forms.DateInput(attrs={'type': 'date'}),
            'audit_explanation': forms.Textarea(attrs={'rows': 3}),
            'description': forms.TextInput(attrs={'placeholder': 'Short label for the ledger'}),
        }
        # Through ``field_classes`` rather than declared on the class, because a
        # declared field is added to every subclass whatever its ``Meta.fields``
        # says, and two of the subclasses here leave these out on purpose.
        # An encumbrance has no money to give back and cannot be SGA's payment,
        # so EncumbranceLineForm has neither; the split form has no refund column,
        # so SplitLineForm has no ``refund_of``.
        field_classes = {'refund_of': RefundTargetChoiceField,
                         'funding_request': FundingRequestChoiceField,
                         'linked_multibill': MultiBillChoiceField}

    def __init__(self, *args, **kwargs):
        """
        Build the form, then narrow it down to the fields this entry may use.

        Order matters in the block below and the steps are not
        interchangeable: the direction rules delete fields, so everything
        that reads or fills a field has to run after them. Prefilling is last
        of all, so it can only ever touch a field that survived.
        """
        self.parent_transaction = kwargs.pop('parent_transaction', None)
        # Precomputed by callers that render many rows, so the queue works out
        # each line's routing once instead of once per form.
        self._suggestions = kwargs.pop('suggestions', None)
        # The same dict for every new row on a page, so each question
        # _offers() asks the database is asked once.
        offered = kwargs.pop('offered', None)
        self._offered = {} if offered is None else offered
        #: ``{field name: Suggestion}`` for whatever was filled in from the
        #: export, so templates can say so beside the box. Never a guess.
        self.autofilled = {}
        super().__init__(*args, **kwargs)

        if self.parent_transaction is None and self.instance.pk:
            self.parent_transaction = self.instance.parent_transaction

        # Subclasses narrow Meta.fields, so every lookup here is optional.
        self._narrow('refund_of', self._refundable_queryset())
        # Retired vocabulary rows stay on existing records but stop being
        # offered for new ones; that is what the admin's "active" flag means.
        # So does an archived project.
        self._narrow('lnl_spend_category',
                     self._live_or_saved('lnl_spend_category', SpendCategory.objects.active()))
        self._narrow('fund_source', self._live_or_saved('fund_source', FundSource.objects.active()))
        self._narrow('non_event_revenue_type',
                     self._live_or_saved('non_event_revenue_type', RevenueSource.objects.active())
                     .select_related('credits_fund'))
        self._narrow('project_tag',
                     self._live_or_saved('project_tag', ProjectTag.objects.filter(archived=False)))
        self._narrow('funding_request', REQUESTS_TO_PAY)
        # Paid ones too: the payment that pays a bill is often settled after
        # the bill was marked paid by hand.
        self._narrow('linked_multibill', MultiBilling.objects.select_related('org')
                     .prefetch_related('events').order_by('-date_billed', '-pk'))

        fund = self.fields.get('fund_source')
        if fund is not None:
            fund.widget = FundSourceSelect(attrs={'class': 'fin-fund-source'})
            fund.widget.choices = fund.choices
        source = self.fields.get('non_event_revenue_type')
        if source is not None:
            source.widget = RevenueSourceSelect()
            source.widget.choices = source.choices

        self._style_widgets()
        self._narrow_fr_lines()
        self._apply_direction_rules()
        self._seat_fr_pickers()
        self._apply_partition_default()
        self._apply_required_fields()
        self._seed_description()
        # Last, so it only ever fills fields that survived the steps above.
        self._prefill_from_workday()

    def _style_widgets(self):
        """
        Put ``form-control`` on every text-like widget, ``form-select`` on a select.

        Django renders a bare ``<select>``, crispy adds the class itself, and
        django-ajax-selects does its own thing, so without this the same field
        would look different from page to page. A tick box gets ``form-check-input``, and
        a file input is left alone: Bootstrap's ``form-control`` is wrong for both. A select needs Bootstrap 5's
        ``form-select``, which draws its arrow; ``form-control`` hides it.
        """
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.FileInput, forms.RadioSelect, forms.HiddenInput)):
                continue
            existing = widget.attrs.get('class', '')
            wanted = ('form-check-input' if isinstance(widget, forms.CheckboxInput)
                      else 'form-select' if isinstance(widget, forms.Select) else 'form-control')
            if wanted not in existing.split():
                widget.attrs['class'] = (existing + ' ' + wanted).strip()

    # -- fiscal year --------------------------------------------------------
    def _entry_fiscal_year(self):
        """
        The year this slice belongs to: its own date, else the bank line's.

        Used to decide which funding requests are the obvious ones to offer.
        """
        for date in (self.instance.effective_date if self.instance.pk else None,
                     getattr(self.parent_transaction, 'accounting_date', None)):
            if date:
                return fiscal_year_for(date)
        return current_fiscal_year()

    def _cross_year_requested(self):
        """
        Whether the "charge another year" box is ticked.

        Read straight from the raw data rather than from ``cleaned_data``,
        because this runs during ``__init__`` to decide which funding request
        lines to even offer: long before validation.
        """
        if self.data:
            return bool(self.data.get(self.add_prefix('allow_cross_year_fr')))
        return bool(self.initial.get('allow_cross_year_fr'))

    def offer_key(self):
        """
        What decides the choices this row's dropdowns offer. New rows of one
        year offer the same ones, so a page reads them once; a saved or
        submitted row can offer something only it holds, so it stands alone.
        """
        if self.instance.pk or self.is_bound:
            return self
        return type(self), self._entry_fiscal_year(), self._cross_year_requested()

    def _narrow_fr_lines(self):
        """
        Offer the lines of this year's open funding requests.

        Charging an FY25 transaction to an FY26 request is legitimate now and
        then (an invoice lands late, an award is carried over) but it is far
        more often a mistake, and one that quietly corrupts two years' burndown
        at once. So the other years are behind a tick box rather than sitting in
        the same dropdown one scroll away.
        """
        field = self.fields.get('fr_line_target')
        if field is None:
            return
        offer_fr_lines(self, self._offer_lines(field))

        # A saved line names its request, so the request box starts on it and
        # the line picker opens on that request's lines: the way a queue row
        # opens on the request its memo quotes.
        current = self.instance.fr_line_target if self.instance.pk else None
        if current is not None and 'fr_request' in self.fields:
            self.initial.setdefault('fr_request', current.funding_request_id)

    def _offer_lines(self, field):
        """ The lines the FR line picker offers; see :meth:`_narrow_fr_lines`. """
        lines = open_fr_lines(keep=self.instance.fr_line_target_id if self.instance.pk else None)
        fiscal_year = self._entry_fiscal_year()

        # A submitted form keeps the full list so that picking another year
        # fails in clean() with an explanation, rather than as a bare "select a
        # valid choice". The narrowing below is about what gets *offered*.
        asked = self.is_bound or self._cross_year_requested()
        same_year = lines.filter(funding_request__fiscal_year=fiscal_year)
        # Whatever is already saved stays selectable, or editing an entry that
        # was deliberately charged across years would silently drop its line.
        current = self.instance.fr_line_target_id if self.instance.pk else None
        crossing = current and not same_year.filter(pk=current).exists()
        if crossing:
            self.initial.setdefault('allow_cross_year_fr', True)
        if asked:
            field.help_text = ("Every open funding request is listed, so check the year on the "
                               "request you pick from.")
            return lines
        if crossing:
            field.help_text = "This entry is deliberately charged to another fiscal year."
            return lines.filter(Q(funding_request__fiscal_year=fiscal_year) | Q(pk=current))
        field.help_text = ("FY%s requests. Tick the box below to use another year."
                           % str(fiscal_year)[-2:])
        return same_year

    def _seat_fr_pickers(self):
        """
        Put the request box, the line picker and the cross-year tick box together.

        Two of the three are not model fields, and a ModelForm puts declared
        extras after every model field, so on a page crispy renders whole,
        the box that narrows the line picker and the one that widens it would
        come out at the bottom of the form, under the receipt. The queue and the
        split form place each field by hand, and are unaffected.
        """
        if 'fr_line_target' not in self.fields:
            return
        group = [name for name in ('fr_request', 'fr_line_target', 'allow_cross_year_fr')
                 if name in self.fields]
        order = []
        for name in self.fields:
            if name == 'fr_line_target':
                order.extend(group)
            elif name not in group:
                order.append(name)
        self.order_fields(order)

    def _refundable_queryset(self):
        """
        Expenses this could be a refund of.

        Restricted to this fiscal year and the one before (:func:`refund_window`):
        a credit note lands within weeks of the purchase, so an older match is
        nearly always the wrong row picked out of a long list, but a few weeks
        can cross June 30.

        Three kinds of row are left out because choosing them could only ever
        fail validation, and an option that cannot be picked is worse than no
        option; it reads as a bug in the ledger rather than a rule:

        * encumbrances, where no money has left the account to come back;
        * this entry itself, which cannot be its own refund;
        * anything already credited back in full, by refunds other than this
          one. The purchase this entry already refunds is always offered, even
          when this refund is what credited it in full, or saving the entry
          again would lose it.

        ``parent_transaction`` is selected because every label reads the
        payee off it, and a dropdown of forty purchases is otherwise forty
        queries.
        """
        try:
            start, end = refund_window(self._entry_fiscal_year())
        except ValueError:
            # A date in the year 1 or 9999 has no year before or after it. The page still opens, to put the date right.
            start, end = datetime.date.max, datetime.date.min
        qs = (ParsedTransaction.objects
              .filter(amount__lt=0, parent_transaction__isnull=False)
              .annotate(_credited=summed_money('refunds__amount'))
              .filter(Q(effective_date__range=(start, end), _credited__lt=F('amount') * Value(-1))
                      | Q(pk=self.instance.refund_of_id))
              .select_related('parent_transaction')
              .order_by('-effective_date', '-pk'))
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        return qs

    def _apply_required_fields(self):
        """
        Mark this direction's mandatory fields, if this form renders them.

        Money SGA takes back is the one expense that needs no spend category:
        nothing was bought, and filing it under one would put SGA's correction
        on the spending chart.
        """
        direction = self._direction()
        if direction is None:
            return
        names = self.REQUIRED_ON_REVENUE if direction == 'revenue' else self.REQUIRED_ON_EXPENSES
        if direction == 'expense' and self._sga_return_selected():
            names = tuple(name for name in names if name != 'lnl_spend_category')
        for name in names:
            field = self.fields.get(name)
            if field is not None:
                field.required = True

    def _sga_return_selected(self):
        """
        Whether this expense names the request SGA took money back for.

        Read from the raw data, like :meth:`_refund_selected`, because it
        decides which fields are required before validation runs.
        """
        if 'funding_request' not in self.fields:
            return False
        if self.data:
            return bool(self.data.get(self.add_prefix('funding_request')))
        return bool(self.instance.funding_request_id or self.initial.get('funding_request'))

    # -- filling in from the export -----------------------------------------
    def suggestions(self):
        """ The routing this bank line implies, worked out once per form. """
        if self._suggestions is None and self.parent_transaction is not None:
            self._suggestions = suggest_all(self.parent_transaction)
        return self._suggestions or {}

    def _prefill_from_workday(self):
        """
        Select every answer the line already carries, so reconciling is reading.

        What lands here is whatever :mod:`finance.suggestions` did not have to
        guess at: the spend category a funding request line was awarded for,
        the routing LNL wrote into the Workday memo, an LNL category mapped to
        a Workday account, and the fund a Treasurer nominated as the fallback. Each arrives with a note saying
        which of those it was, which the queue prints under the box: a filled
        box is allowed, a filled box that overstates where it came from is not.

        A guess (a word noticed in some prose, a resemblance between two
        purchases) stays a chip to click and fills in nothing, because a
        pre-selected dropdown gets accepted without being read.

        Skipped entirely for a bound form (the Treasurer's own submission wins)
        and for a saved entry (it already has answers). A form with no bank
        line can still be handed suggestions to fill in: a purchase order
        upload's encumbrance lines are (see :class:`POEncumbranceLineForm`).
        """
        if self.is_bound or self.instance.pk:
            return
        if self.parent_transaction is None and self._suggestions is None:
            return

        for name, suggestion in lookups_for_form(self.suggestions()).items():
            field = self.fields.get(name)
            # Absent because this direction has no such field, or because the
            # subclass does not render it.
            if field is None or self.initial.get(name):
                continue
            asked = (name, suggestion.value, self.offer_key())
            if asked not in self._offered:
                self._offered[asked] = self._offers(field, suggestion.value)
            if not self._offered[asked]:
                continue
            self.initial[name] = suggestion.value
            self.autofilled[name] = suggestion
            self._mark_inherited(field, suggestion, name)

    @staticmethod
    def _mark_inherited(field, suggestion, name=None):
        """
        Tell routing.js which pre-filled boxes may give way to a chosen line.

        Rule 2 in ``static/js/routing.js`` fills the spend category
        in from whichever FR line is chosen, and it will only ever overwrite a
        box it filled in itself: a value the Treasurer picked by hand survives
        switching lines. A box *this* method filled in belongs in the first
        group, not the second: nobody chose it by hand. Saying so is one data
        attribute, which is what jQuery's ``.data('fin-inherited')`` reads.

        The spend category is marked whatever answered it. One that came off
        the award is the same answer from the same place and has to follow the
        line; one read off Workday's category is weaker than the award of the
        line the Treasurer then picks, and must give way to it; otherwise a
        wrong guess from the export outlives the line that corrects it.

        A filled-in fund is marked whatever answered it, for rule 5: choosing
        the kind of income decides the fund, and a fund nobody chose by hand
        must give way to that rather than be stopped by a check on save.
        """
        if (suggestion.source != AWARD
                and name not in ('fund_source', 'lnl_spend_category')):
            return
        widget = getattr(field, 'widget', None)
        if widget is not None:
            widget.attrs['data-fin-inherited'] = str(suggestion.value)

    @staticmethod
    def _offers(field, value):
        """
        Whether ``field`` can actually be set to ``value``.

        A funding request line from another fiscal year is deliberately not in
        the picker, and pre-filling a value the dropdown does not contain would
        render as an empty box that silently disagrees with the badge next to
        it. So the suggestion is dropped and its chip is left to be clicked,
        which is the path that also asks for the cross-year tick box.
        """
        queryset = getattr(field, 'queryset', None)
        if queryset is None:
            return True
        # Not exists(): it selects no columns, and MySQL refuses the refund picker's comparison of a total with one it can't see.
        return queryset.filter(pk=value).first() is not None

    def _seed_description(self):
        """
        Pre-fill Description from the memo, minus the routing written into it.

        LNL writes its memos as ``{description}, {FR line}, {FR code}``, so the
        whole memo is the wrong thing to copy here: the two fields after the
        comma are about to be recorded in columns of their own, and repeating
        them in prose is how a description column stops being read. See
        :func:`finance.suggestions.parse_memo`.

        Only for a brand-new slice, so it never overwrites what the Treasurer
        already typed.
        """
        field = self.fields.get('description')
        if field is None or self.instance.pk or self.parent_transaction is None:
            return
        if not self.initial.get('description'):
            self.initial['description'] = suggest_description(self.parent_transaction)

    def _live_or_saved(self, name, live):
        """
        ``live``, plus whatever this entry already holds in ``name``.

        A choice that isn't on offer posts back blank, or is refused. So
        without this, fixing a typo on an entry whose project was since
        archived would quietly clear the project.
        """
        saved = getattr(self.instance, '%s_id' % name, None) if self.instance.pk else None
        if saved is None:
            return live
        return live.model.objects.filter(Q(pk=saved) | Q(pk__in=live.values('pk')))

    def _narrow(self, name, queryset):
        """ Restrict a choice field's queryset if this subclass renders it. """
        field = self.fields.get(name)
        if field is not None:
            field.queryset = queryset

    # -- direction ----------------------------------------------------------
    def _refund_selected(self):
        """
        Whether this row is being filed as a credit against an earlier purchase.

        Read from the raw data rather than ``cleaned_data`` because the answer
        is needed in ``__init__``, long before validation: it decides which
        fields the form even has. A box posted empty was cleared, so the saved
        purchase only counts for a form without the box. Subclasses that fix
        the direction from the bank line still have to consult it, so it lives
        here rather than inline in :meth:`_direction`.
        """
        key = self.add_prefix('refund_of')
        return bool(self.data.get(key) if key in self.data else self.instance.refund_of_id)

    def _direction(self):
        """ ``'revenue'`` or ``'expense'`` for the row being edited. """
        amount = None
        if self.data:
            raw = self.data.get(self.add_prefix('amount'))
            try:
                amount = Decimal(raw) if raw not in (None, '') else None
            except (InvalidOperation, TypeError, ValueError):
                amount = None
            if amount is not None and not amount.is_finite():
                # "nan" is a Decimal, but can't be compared.
                amount = None
        if amount is None and self.instance.pk:
            amount = self.instance.amount
        if amount is None and self.parent_transaction is not None:
            amount = self.parent_transaction.net_amount
        if amount is None:
            return None

        if amount > 0 and not self._refund_selected():
            return 'revenue'
        return 'expense'

    def _apply_direction_rules(self):
        """
        Delete whichever half of the routing fields cannot apply.

        This is the structural half of the Poka-Yoke rule described in the
        class docstring: a revenue form does not validate away a spend
        category, it has no spend category field at all. The shared fields
        (``linked_event``, ``fund_source`` and ``funding_request``) survive on
        both sides, and each is relabeled on the side where it means something
        different.
        """
        direction = self._direction()
        request = self.fields.get('funding_request')
        if direction == 'revenue':
            for name in ParsedTransaction.EXPENSE_FIELDS:
                self.fields.pop(name, None)
            fund = self.fields.get('fund_source')
            if fund is not None:
                fund.label = "Into fund"
                fund.help_text = self._revenue_fund_help()
            multibill = self.fields.get('linked_multibill')
            if multibill is not None:
                multibill.help_text = ("For one payment covering a multi-bill, in place of an event. "
                                       "Each event on the bill is credited with its share, by price.")
            if request is not None:
                request.label = "Reimburses request"
                request.help_text = ("The funding request SGA is paying back, or the budget SGA "
                                     "is depositing. Needed whenever the money goes into a fund "
                                     "that draws on requests or budgets.")
                request.widget.attrs['data-budget-label'] = "Deposit for budget"
        elif direction == 'expense':
            for name in ParsedTransaction.REVENUE_FIELDS:
                self.fields.pop(name, None)
            fund = self.fields.get('fund_source')
            if fund is not None:
                fund.help_text = "The fund this money came out of."
            if request is not None:
                request.label = "SGA took back money for"
                request.help_text = ("Only when SGA is reclaiming money it paid, such as a "
                                     "reimbursement made twice, or a budget's unspent money "
                                     "at year end. Ordinary spending names a line instead.")
                request.widget.attrs['data-budget-label'] = "Returned to SGA from budget"
            # linked_event stays: a sub-rental hired for one show is that
            # show's cost, passed straight through. It means something
            # different here than on revenue, so it says so.
            event = self.fields.get('linked_event')
            if event is not None:
                event.label = "Incurred for event"
                event.help_text = ("For costs billed straight through to one event, such as a "
                                   "sub-rental or a one-off hire. Leave blank for general "
                                   "club spending.")
        # direction is None (no amount typed, no saved entry and no bank line; an
        # encumbrance line always says expense): keep everything and let clean() arbitrate.

        # The cross-year opt-in and the request box are meaningless without the
        # picker they widen and narrow.
        if 'fr_line_target' not in self.fields:
            self.fields.pop('allow_cross_year_fr', None)
            self.fields.pop('fr_request', None)

    def _revenue_fund_help(self):
        """
        What choosing a fund for money coming in means, for this line's account.

        Two answers cover nearly every line, and the help says which is which:
        an SGA reimbursement repays a funding request, and everything else
        (event billing above all) is the account's own money.

        Crispy prints a help text as it is, so the names typed in the admin go
        in with ``format_html``, here and in :meth:`_apply_partition_default`.
        """
        own = own_fund_for_account(getattr(self.parent_transaction, 'partition_code_label', ''))
        tail = format_html(" For anything else, pick {}.", own) if own is not None else ""
        return format_html("For an SGA reimbursement, pick the fund that paid for the purchase.{}", tail)

    def _apply_partition_default(self):
        """
        Start the Projection tick box from the org code the money left, and say
        what changing it means.

        The code only sets the starting position, and the Treasurer has the
        final say: a Projection purchase bought out of the main account on an
        SGA funding request is 226-AG money and Projection spending at the same
        time. Crossing shows a warning, and on the account SGA funds directly
        for Projection it needs a written reason.
        """
        parent = self.parent_transaction
        field = self.fields.get('is_projection')
        if field is None:
            return
        if parent is None:
            field.help_text = "Tick this if the money is for Projection."
            return

        match = parent.matched_partition_code
        if match is None:
            return
        if not self.instance.pk:
            field.initial = bool(match['is_projection'])
        side, press, other = (("Projection", "Untick", "Event Production") if match['is_projection']
                              else ("Event Production", "Tick", "Projection"))
        why = ", and say why in the audit note" if match.get('crossing_requires_reason') else ""
        field.help_text = format_html("{} is {}'s account. {} this if the money is for {}{}.",
                                      match['code'], side, press, other, why)

    def clean(self):
        """
        Reconcile the trimmed-down form with the full model.

        The model knows about fields this form may have deleted, so they are
        explicitly nulled on the instance first; otherwise a form that
        dropped ``lnl_spend_category`` would leave a stale value on an edited
        row and model validation would see a revenue entry carrying expense
        routing. The flip side: a subclass that leaves a routing field out of
        ``Meta.fields`` clears it on every save, so a field an entry must keep
        has to be rendered.
        """
        cleaned = super().clean()
        # Fields stripped above are absent from cleaned_data; re-assert them as
        # None on the instance so model validation sees a consistent picture.
        for name in (ParsedTransaction.REVENUE_FIELDS + ParsedTransaction.EXPENSE_FIELDS
                     + ParsedTransaction.SHARED_FIELDS):
            if name not in self.fields:
                setattr(self.instance, name, None)
        if self.parent_transaction is not None:
            self.instance.parent_transaction = self.parent_transaction
        # Rendering the tick box means a human saw it and the answer stands,
        # including a deliberate "no". A form without it lets the org code
        # decide, which is what the split form wants.
        if 'is_projection' in self.fields:
            self.instance.state_partition()
        self._default_fund_from_source(cleaned)
        self._check_fund_and_fr_line(cleaned)
        self._default_event_expense_category(cleaned)
        self._check_amount_seen(cleaned)
        return cleaned

    def _remember_amount(self):
        """
        Send the amount the page was drawn with back beside the one typed, so
        a page left open can't write an old figure over what a match has since
        left of an encumbrance. See :meth:`_check_amount_seen`.
        """
        if self.instance.pk:
            self.fields['amount_seen'] = forms.DecimalField(
                required=False, max_digits=12, decimal_places=2, widget=forms.HiddenInput,
                initial=self.instance.amount)

    def _check_amount_seen(self, cleaned):
        """
        Refuse an amount typed over one that has changed since the page was
        drawn. Typing what it is already is fine: a second click on Save does.
        """
        seen, typed = cleaned.get('amount_seen'), cleaned.get('amount')
        if None not in (seen, typed) and money(self.instance.amount) not in (money(seen), money(typed)):
            self.add_error('amount', (
                "This was %s when you opened the page and is %s now: someone has drawn on it or changed it "
                "since. Open the page again to change it."
                % (dollars(abs(seen)), dollars(abs(self.instance.amount)))))

    def _default_fund_from_source(self, cleaned):
        """
        Fill the fund in from the kind of income, when that decides it.

        SGA pays each of its three kinds of money into its own fund, so the
        source and the fund are one answer given twice. routing.js fills the
        box in the browser; this covers a form posted without it. Only a blank
        is filled: a fund that disagrees is for the model's check to stop, by name.
        """
        if 'fund_source' not in self.fields or cleaned.get('fund_source'):
            return
        source = cleaned.get('non_event_revenue_type')
        if source is None or source.credits_fund_id is None:
            return
        cleaned['fund_source'] = source.credits_fund
        self.instance.fund_source = source.credits_fund
        self.errors.pop('fund_source', None)

    def _default_event_expense_category(self, cleaned):
        """
        Fill the spend category for a cost billed straight to an event.

        The linked event already says what the money was for, so making the
        Treasurer also pick a category is a question with no useful answer.
        Which category that is comes from the ``is_event_passthrough`` flag on
        the row, so it is renameable and retirable like any other.

        Only ever fills a blank: an explicit choice is never overwritten.
        """
        if 'lnl_spend_category' not in self.fields or cleaned.get('lnl_spend_category'):
            return
        if not cleaned.get('linked_event'):
            return
        category = event_passthrough_category()
        if category is None:
            return
        cleaned['lnl_spend_category'] = category
        self.instance.lnl_spend_category = category
        # It was required for expenses, and it is now supplied.
        self.errors.pop('lnl_spend_category', None)

    def _check_fund_and_fr_line(self, cleaned):
        """
        Say plainly, field by field, what the model would otherwise reject.

        The same rules live in ``ParsedTransaction.clean()`` so they hold for
        the shell and for bulk actions; here they are attached to the field the
        Treasurer has to change, and the cross-year rule is added on top.
        """
        if 'fr_line_target' not in self.fields:
            return

        fund = cleaned.get('fund_source')
        line = cleaned.get('fr_line_target')

        # Money SGA took back names the request or budget instead of a line.
        # Checks the Treasurer can save past, with the model's codes and values,
        # so one acknowledgment covers the model's copy of each too.
        problem = line_charge_problem(fund, line,
                                      paying_back=bool(cleaned.get('funding_request')))
        if problem and line is None:
            # An encumbrance has no box for it: SGA's money has to have reached Workday.
            if 'funding_request' in self.fields:
                what, box = (("budget", "Returned to SGA from budget") if fund.draws_on_budget
                             else ("request", "SGA took back money for"))
                problem = "%s If SGA is taking money back, name the %s under “%s” instead." % (problem, what, box)
            if check_form(self, 'fr_line_target', 'sga-spending-no-line', problem,
                          fingerprint=fund.pk):
                return
        elif problem:
            if check_form(self, 'fr_line_target', 'line-wrong-fund', problem,
                          fingerprint='%s|%s' % (line.pk, fund.pk if fund is not None else '')):
                return
        if line is None:
            return

        mismatch = fr_request_mismatch(line, cleaned.get('fr_request'))
        if mismatch:
            self.add_error('fr_line_target', mismatch)
            return

        # Crossing fiscal years is legal, but has to be deliberate: the tick
        # box is this rule's Save anyway, and it is recorded like one.
        # By the date being saved, where the form has one, not the date it had.
        dated = cleaned.get('effective_date')
        entry_year = fiscal_year_for(dated) if dated else self._entry_fiscal_year()
        said = cross_year_problem(line, entry_year)
        if said:
            if cleaned.get('allow_cross_year_fr'):
                note_override(self.instance, 'cross-year', said, fingerprint=line.pk,
                              reason="Ticked “Charge another year”")
            else:
                self.add_error('fr_line_target', "%s If that is right, tick “Charge "
                                                 "another year”." % said)

    def _drop_inherited_routing(self):
        """
        Take the boxes off for what a refund takes from its purchase: the
        purchase already holds the one right answer for each.
        """
        for name in ParsedTransaction.REFUND_INHERITED + ('allow_cross_year_fr', 'fr_request'):
            self.fields.pop(name, None)

    def _update_errors(self, errors):
        """
        Model validation can key an error to a field this subclass doesn't
        render (e.g. ``amount`` on the queue's routing-only form). Django raises
        ValueError in that case, turning a validation problem into a 500, so
        those get rerouted to non-field errors instead.
        """
        if hasattr(errors, 'error_dict'):
            rehomed = {}
            for field, messages in errors.error_dict.items():
                target = field if (field in self.fields or field == NON_FIELD_ERRORS) \
                    else NON_FIELD_ERRORS
                rehomed.setdefault(target, []).extend(messages)
            errors = ValidationError(rehomed)
        return super()._update_errors(errors)


class KeepsOthers(SinceOpened):
    """
    :class:`data.since_opened.SinceOpened` for the ledger: a save is held back
    only when two people changed the same box. A receipt isn't compared: an
    empty upload box keeps the file there is. The two boxes that find a funding
    request line aren't saved, so they go with whichever line is in its box.
    """
    KEEP_OTHERS = True
    WITH_LINE = ('fr_request', 'allow_cross_year_fr')

    @property
    def _marks(self):
        return {name: mark(self.get_initial_for_field(field, name)) for name, field in self.fields.items()
                if not field.disabled and not isinstance(field, forms.FileField) and name not in self.WITH_LINE}

    def _fill(self, name):
        for each in (name, *self.WITH_LINE) if name == 'fr_line_target' else (name,):
            super()._fill(each)

    def put_back(self, sent):
        changed = super().put_back(sent)
        if all('fr_line_target' in form.fields for form in (self, sent)) and sent.touched('fr_line_target'):
            self.initial.update({name: sent[name].data for name in self.WITH_LINE})
            self._narrow_fr_lines()  # so a line of another year is among the choices
        return changed


class RowSinceOpened(LineSinceOpened, KeepsOthers):
    """ :class:`KeepsOthers` for a page of several forms, such as a table of lines, which says so at the box. """


class FoldedBoxes(LayoutObject):
    """ Boxes few entries need, folded under one line. Open when one is filled in or has an error. """

    def __init__(self, about, *fields):
        self.about, self.fields = about, fields

    def render(self, form, context, template_pack='bootstrap5', **kwargs):
        inside = DynamicFieldContainer(*self.fields).render(form, context, template_pack)
        used = any(form[name].value() or name in form.errors for name in self.fields)
        return format_html(
            '<details class="lnl-fold mb-3"{}><summary><span class="lnl-fold-sum">{}</span>'
            '<span class="lnl-fold-show">Show</span><span class="lnl-fold-hide">Hide</span></summary>'
            '<div class="lnl-fold-body">{}</div></details>', mark_safe(' open') if used else '', self.about, mark_safe(inside))


class AllocationForm(KeepsOthers, BaseAllocationForm):
    """
    Full-page edit of a single slice (the Entry page).

    This is where an expense gets its final shape: where the money came from
    and what it was for. Both are structural (reports group by them and a
    blank makes a line uncountable) so both are required.

    The audit explanation and the receipt are not. This page's most common job
    is fixing a spend category picked wrong three weeks ago, which must not
    need a receipt for somebody else's purchase. A line missing its paperwork
    is a line to chase, not a line to lock, so the page asks for both, says
    which are missing, and saves either way.
    """
    REQUIRED_ON_EXPENSES = ('fund_source', 'lnl_spend_category')
    REQUIRED_ON_REVENUE = ('fund_source',)

    def __init__(self, *args, **kwargs):
        """
        Say out loud that the paperwork fields are optional.

        Without the help text a blank box reads as an oversight rather than
        as a choice. This form is for fixing a wrongly settled category, which
        should not need somebody else's receipt.
        """
        super().__init__(*args, **kwargs)
        receipt = self.fields.get('receipt_file')
        if receipt is not None and not receipt.required:
            receipt.help_text = "Strongly encouraged, but you can save without one."
        explanation = self.fields.get('audit_explanation')
        if explanation is not None and not explanation.required:
            explanation.help_text = "Optional, but the first thing an auditor asks for."
        if self._is_encumbrance() or self._runs_with_line():
            self.fields['amount'].help_text = ''  # either sign does: see clean_amount
        self._remember_amount()
        for name, label in self.LABELS.items():
            if name in self.fields:
                self.fields[name].label = label
        if 'fund_source' in self.fields and self._direction() != 'revenue':
            self.fields['fund_source'].label = "Fund"
        self.helper = finance_form_helper()
        self.helper.layout = self._layout()

    #: The words the ledger, the queue and the split page use for the same boxes.
    LABELS = {'effective_date': "Date", 'lnl_spend_category': "Spend category", 'fr_line_target': "SGA line",
              'project_tag': "Project", 'audit_explanation': "Note", 'is_projection': "Projection"}

    #: What money coming in can be for. An entry is for one, so once one is filled in the others are folded away.
    MONEY_IN_IS_FOR = {'linked_event': "an event", 'linked_multibill': "a multi-bill",
                       'non_event_revenue_type': "other income", 'refund_of': "a refund"}

    def _layout(self):
        """ Every box in its order, with the ones this entry's money in isn't for folded after the rest of the routing. """
        names = list(self.fields)
        about = [name for name in self.MONEY_IN_IS_FOR if name in self.fields]
        empty = [name for name in about if not self.get_initial_for_field(self.fields[name], name)]
        if self._direction() != 'revenue' or empty == about:
            return Layout(*names)
        shown = [name for name in names if name not in empty]
        words = [self.MONEY_IN_IS_FOR[name] for name in empty]
        fold = FoldedBoxes("If it's really for %s" % (", ".join(words[:-1]) + " or " + words[-1] if words[1:] else words[0]), *empty)
        paperwork = shown.index('audit_explanation')
        return Layout(*shown[:paperwork], fold, *shown[paperwork:])

    def _apply_direction_rules(self):
        """
        Take the routing boxes off a refund, as the queue does.

        A refund is charged wherever its purchase is, and the model copies that
        on every save, so a box here could only be changed and then put back.
        The page shows the purchase's routing instead. Read from what was
        submitted, so clearing the purchase brings the boxes back to file the
        money as something else.
        """
        super()._apply_direction_rules()
        # Only money coming in can be a refund.
        if self._direction() == 'expense' and not self._refund_selected():
            self.fields.pop('refund_of', None)
        if self.is_bound:
            refund = self.data.get(self.add_prefix('refund_of'))
        else:
            refund = self.instance.refund_of_id or self.initial.get('refund_of')
        if refund:
            self._drop_inherited_routing()

    def _is_encumbrance(self):
        return self.instance.pk is not None and self.instance.entry_type == ParsedTransaction.ENCUMBRANCE

    def _runs_with_line(self):
        """
        Whether the Workday line's sign settles this entry's. Not for one saved
        the other way round (a credit netted off a bill, entered in the admin):
        the sign typed is the only thing that says so.
        """
        line, entry = self.parent_transaction, self.instance
        return line is not None and (entry.pk is None or (entry.amount > 0) == (line.net_amount > 0))

    def _direction(self):
        """
        An encumbrance is money going out, and an entry on a Workday line runs
        the line's way, whichever sign was typed. Read from the typed sign, an
        expense typed without its minus came back as revenue, without its spend
        category and line. A refund is the exception, as on the split page.
        """
        if self._is_encumbrance():
            return 'expense'
        if self._runs_with_line():
            return 'revenue' if self.parent_transaction.net_amount > 0 and not self._refund_selected() else 'expense'
        return super()._direction()

    def clean_amount(self):
        """
        An encumbrance's amount takes either sign, as on the encumbrance's own
        page, and so does an entry's on a Workday line, as on the split page.
        """
        amount = self.cleaned_data['amount']
        if amount is None or not (self._is_encumbrance() or self._runs_with_line()):
            return amount
        return -abs(amount) if self._is_encumbrance() or self.parent_transaction.net_amount <= 0 else abs(amount)


class ReconcileForm(BaseAllocationForm):
    """
    The fast single-line form used in the queue.

    Amount and date are inherited from the bank line, so the Treasurer only
    supplies routing.
    """
    # Every line leaving the queue must at least say which fund the money came
    # out of or went into. The receipt is deferred to the Entry page, and so is
    # the explanation unless counting the line on the other side needs one.
    # A refund names none of its own: it inherits the purchase's.
    REQUIRED_ON_EXPENSES = ('fund_source',)
    REQUIRED_ON_REVENUE = ('fund_source',)

    class Meta(BaseAllocationForm.Meta):
        fields = ('refund_of', 'linked_event', 'linked_multibill', 'non_event_revenue_type',
                  'fund_source', 'funding_request', 'lnl_spend_category', 'fr_line_target', 'project_tag',
                  'is_projection', 'audit_explanation')

    def __init__(self, *args, **kwargs):
        """ Compact styling: this form is rendered many times down one page. """
        super().__init__(*args, **kwargs)
        self.helper = finance_form_helper()
        for field in self.fields.values():
            if getattr(field, 'empty_label', None) == '---------':
                field.empty_label = ''  # nothing chosen shows as an empty box, not Django's dashes
        if 'audit_explanation' in self.fields:
            self.fields['audit_explanation'].widget.attrs['rows'] = 2

    def _refundable_queryset(self):
        """
        Nothing to offer against a debit line.

        A refund is money coming back, so the picker means something only on a
        positive line. :meth:`_apply_direction_rules` drops the field from a
        debit row outright, which is what actually keeps the query from ever
        running: a queryset is lazy, and an unrendered field never evaluates
        one. This is a second guard behind that one: should the field ever
        survive onto a debit row, it offers nothing rather than offering
        purchases that could only fail validation on the way back.
        """
        if self.parent_transaction is not None and self.parent_transaction.net_amount <= 0:
            return ParsedTransaction.objects.none()
        return super()._refundable_queryset()

    def _direction(self):
        """
        Take the direction from the bank line, which cannot be argued with.

        The base class infers it from the typed amount; here there is no
        amount box, and the sign Workday recorded is authoritative.

        The one thing that *can* argue with it is the Treasurer naming the
        purchase this credit reverses. A refund is money arriving that belongs
        on the expense side (it has to land on the fund and the funding
        request line it is giving back to) so a positive line with a refund
        target is an expense, exactly as the base class has it.
        """
        if self.parent_transaction is not None:
            positive = self.parent_transaction.net_amount > 0
            return 'revenue' if positive and not self._refund_selected() else 'expense'
        return super()._direction()

    def _apply_direction_rules(self):
        """
        Strip the queue row down to the one question each kind of line asks.

        Two subtractions on top of the base rules, both of which exist so that
        no row ever renders a box it cannot honor:

        * A **debit** line loses the refund picker. Money going out is not a
          credit against anything, and the database says so (a refund must be
          positive) so offering the field could only ever produce an error.

        * A **refund** loses the expense routing. Those fields are not blank
          for it to fill; they are already answered by the purchase being
          reversed, and :meth:`_inherit_refund_routing` copies them across.
          Leaving them on screen would ask the Treasurer to retype an answer
          the ledger holds, and let them get it wrong, and because
          ``fund_source`` is required on the expense side, a refund chosen from
          a row that renders as revenue would otherwise bounce with an error
          against a box that was never on screen to fill in.
        """
        super()._apply_direction_rules()

        if self.parent_transaction is not None and self.parent_transaction.net_amount <= 0:
            self.fields.pop('refund_of', None)
        elif self._refund_selected():
            self._drop_inherited_routing()

    def _inherit_refund_routing(self, original):
        """
        Point the credit at everything the original purchase was charged to.

        Runs after :meth:`BaseAllocationForm.clean`, which nulls every routing
        field the form does not render, which, on a refund, is all of them.
        Filling them in first would be undone.
        """
        if original is None:
            return
        for name in ParsedTransaction.REFUND_INHERITED:
            setattr(self.instance, name, getattr(original, name))

    def _inherit_from_parent(self):
        """
        Amount and date are never typed here: they come from the bank line.
        They have to land on the instance *before* model validation runs, or
        Model.clean() sees a null amount.

        The amount taken is what is *left* on the line, not its full value: a
        line already part-allocated from the split page still appears in the
        queue, and allocating the whole amount again would put more against it
        than the bank ever paid. A line with nothing left is refused, or it
        would take a second copy of itself.
        """
        parent = self.parent_transaction
        if parent is None:
            return
        self.instance.parent_transaction = parent
        remaining = parent.unallocated_amount
        if not remaining:
            raise ValidationError(
                "%s already has entries for its whole amount, so there is nothing left to settle. "
                "Open the line to change how it is split." % parent.reference)
        self.instance.amount = remaining
        self.instance.effective_date = parent.accounting_date
        if not self.instance.description:
            # The memo's first field: what the line was for, without the FR
            # line and request number that follow it in LNL's house format and
            # are about to be recorded as routing. Falls back to the payee.
            self.instance.description = suggest_description(parent) or parent.description

    def clean(self):
        """
        Inherit amount, date and refund routing before the model looks.

        The refund target is read out of ``cleaned_data`` rather than off the
        instance: ``ModelForm`` only writes the form's values onto the instance
        in ``_post_clean``, which has not run yet.
        """
        cleaned = super().clean()
        self._inherit_from_parent()
        self._inherit_refund_routing((cleaned or {}).get('refund_of'))
        return cleaned

    def save(self, commit=True):
        """
        Re-inherit from the parent, then full-clean before writing.

        ``_inherit_from_parent`` runs again rather than being trusted from
        ``clean()``: ``save(commit=False)`` rebuilds the instance from
        ``cleaned_data``, which has no amount or date in it, and rebuilding
        it drops the routing copied off the refund target too, so that is
        redone here for the same reason.
        """
        instance = super().save(commit=False)
        self._inherit_from_parent()
        self._inherit_refund_routing(instance.refund_of if instance.refund_of_id else None)
        if commit:
            instance.full_clean()
            instance.save()
        return instance
