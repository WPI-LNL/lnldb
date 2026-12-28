"""
SGA funding requests and budgets, their lines and categories, and project tags.
"""
from decimal import Decimal, InvalidOperation

from crispy_forms.layout import Div, Layout
from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.forms.models import BaseInlineFormSet, inlineformset_factory

from data.forms import LinesInlineFormSet
from finance.checks import check_form
from finance.filters import plausible_year
from finance.forms.entries import name_boxes
from finance.forms.fields import ProjectTagChoiceField, finance_form_helper
from finance.models import (ZERO, BudgetCategory, FRLineItem, FundingKind, FundingRequest, ParsedTransaction,
                            ProjectTag, check_request_ids, current_fiscal_year, dollars, fiscal_year_choices, money)
from helpers.util import row_ids


def kind_for(data, instance):
    """
    The type a funding request form is for, before the form is validated.

    The line formset has to know it to be built at all (a budget's lines
    have a number, a side and a category, a request's do not) so it is read
    off the submitted data, falling back to what the request already is, and
    for a new one to a funding request. A request with money charged to it
    keeps its type whatever was posted: :class:`FundingRequestForm` locks it.
    """
    saved = instance is not None and instance.pk is not None
    if saved and instance.has_money:
        return instance.kind
    posted = (data.get('kind') or '') if data else ''
    if posted in FundingKind.values:
        return posted
    return instance.kind if saved else FundingKind.REQUEST


class FundingRequestForm(forms.ModelForm):
    """
    The header half of a funding request or a budget; the lines are a formset.

    One form for both, with the type at the top. A budget has no request
    number, side or opening figure of its own (its lines carry the number
    and the side) so those boxes are hidden for it (the layout wraps each of
    :attr:`REQUEST_ONLY` in a ``fin-request-only`` cell) and cleared on save by
    :meth:`finance.models.FundingRequest._clean_budget`.
    """
    REQUEST_ONLY = ('reference', 'is_projection', 'owed_at_books_start')

    class Meta:
        model = FundingRequest
        fields = ('kind', 'name', 'reference', 'fiscal_year', 'date_submitted', 'date_approved',
                  'is_projection', 'closed', 'owed_at_books_start', 'notes')
        widgets = {
            'kind': forms.RadioSelect,
            'date_submitted': forms.DateInput(attrs={'type': 'date'}),
            'date_approved': forms.DateInput(attrs={'type': 'date'}),
            'notes': forms.Textarea(attrs={'rows': 3}),
        }
        help_texts = {
            'reference': "E.g. A.27.16: the body (A, F, S or E), the year and the number. Write ? "
                         "or X for a part SGA never gave: ?.27.16, or ?.25.X if SGA never "
                         "numbered it.",
            'owed_at_books_start': "Only if spending began before the books start. Below zero is "
                                   "what SGA had overpaid.",
        }

    def __init__(self, *args, **kwargs):
        """
        Replace the plain year box with the same list the filter bar uses,
        and lock the type once money depends on it.

        Rebuilt per instance because the choices depend on the configured
        fiscal year start month, which is editable from the admin.
        """
        super().__init__(*args, **kwargs)
        # The one it has is offered however old: with it missing, the browser
        # would send the first in the list instead.
        years = [str(year) for year in (self.initial.get('fiscal_year'), self.data.get(self.add_prefix('fiscal_year')))
                 if year]
        self.fields['fiscal_year'] = forms.ChoiceField(
            choices=fiscal_year_choices(also=[year for year in row_ids(years) if plausible_year(year)]),
            initial=current_fiscal_year(), label="Fiscal year")
        # Almost always zero, so a blank box means zero rather than an error.
        self.fields['owed_at_books_start'].required = False
        kind = self.fields['kind']
        kind.required = False
        if self.instance.pk is not None and self.instance.has_money:
            # The money was charged to the fund that draws on this type, so
            # changing it would leave every entry on the wrong side of a rule.
            kind.disabled = True
            kind.help_text = ("Money is charged to it or SGA has paid for it, so its type can't "
                              "change.")
            # Each entry took its side from the request when it was saved.
            side = self.fields['is_projection']
            side.disabled = True
            side.help_text = ("Money is charged to it or SGA has paid for it, so its side can't "
                              "change here. Move it from its page, with its entries.")
        self.helper = finance_form_helper()
        # In a grid, so the lines, which are what this page is mostly for, start
        # on the first screen and not under a page of full-width boxes. Each
        # request-only box is a grid cell of its own, marked so the page can put
        # the whole cell away for a budget, however crispy wraps the field.
        def cell(name):
            return Div(name, css_class='fin-request-only') if name in self.REQUEST_ONLY else name
        self.helper.layout = Layout(Div(*[cell(name) for name in self._meta.fields],
                                        css_class='fin-form-grid'))

    def clean_kind(self):
        """ Nothing posted keeps the type it had, or makes a funding request. """
        return self.cleaned_data.get('kind') or self.instance.kind or FundingKind.REQUEST

    def clean_owed_at_books_start(self):
        """ A blank is zero: nothing was owed before the books started. """
        return self.cleaned_data.get('owed_at_books_start') or Decimal('0.00')


class FRLineItemForm(forms.ModelForm):
    """
    One line inside a funding request or a budget.

    Rendered as a row in a formset, so the overrides below are about the row
    being *blank*: ``sort_order`` carries a model default, and a default is
    enough to make Django think an untouched row was filled in.

    A budget line has two more things: a four-digit Request ID and a side.
    It is nested under one of the budget's categories, which the form takes
    as ``category_key`` (a saved category's pk, or the key the page gave a
    category added on it and not saved yet) because the category may not
    exist until the form is saved (see :meth:`BaseFRLineItemFormSet.assign_categories`).
    The page fills it in from the category the row sits under. A request's
    lines have none of the three, so they are cleared for one.
    """
    #: The table's headings (partials/_fr_line_row.html).
    COLUMNS = {'number': "Request ID", 'name': "Name", 'description': "Description",
               'amount_requested': "Requested", 'amount_awarded': "Approved", 'is_projection': "Projection",
               'lnl_spend_category': "Spend category", 'sort_order': "Order"}

    category_key = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = FRLineItem
        fields = ('number', 'name', 'description', 'amount_requested', 'amount_awarded',
                  'is_projection', 'lnl_spend_category', 'sort_order')
        widgets = {
            'description': forms.Textarea(attrs={
                'rows': 2, 'placeholder': 'What this line covers'}),
            # No placeholder: a gray 4521 in an empty box reads as the line's own.
            'number': forms.TextInput(attrs={'inputmode': 'numeric', 'maxlength': '4',
                                             'size': '5'}),
            # No placeholder either: gray words in an empty box read as a
            # dropdown's prompt. Blank is pending SGA approval, which the tag
            # under the box says (approval_state), so it is never read as $0.
            'amount_requested': forms.NumberInput(attrs={'title': 'Amount asked of SGA, in dollars'}),
            # The site's dropdown, with its arrow, like Fiscal year above the table.
            'lnl_spend_category': forms.Select(attrs={'class': 'form-select'}),
            'is_projection': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'amount_awarded': forms.NumberInput(attrs={
                'title': 'Amount SGA approved, in dollars. Leave blank while pending SGA approval; '
                         'enter 0 if SGA denied it.'}),
        }

    def __init__(self, *args, **kwargs):
        """ Stop Django demanding a hand-typed sort order on every row. """
        self.kind = kwargs.pop('kind', None) or FundingKind.REQUEST
        super().__init__(*args, **kwargs)
        # sort_order carries a model default, but Django still renders it as
        # mandatory, which meant no line could be saved without hand-typing a
        # number. The formset fills it in from row position instead.
        self.fields['sort_order'].required = False
        self.fields['sort_order'].help_text = ""
        # The model refuses it too, but only after clean() has asked to save past a line overspent by it. No min on the
        # box: the browser would refuse the page for a row that was removed, and is off the screen.
        self.fields['amount_awarded'].validators.append(MinValueValidator(ZERO))
        # Each box is called what its column is, for a screen reader and in an error.
        for name, column in self.COLUMNS.items():
            self.fields[name].label = column
        name_boxes(self)
        if self.instance.pk is not None:
            self.initial.setdefault('category_key', str(self.instance.category_id or ''))

    @property
    def approval_state(self):
        """
        What the Approved box says as it stands: 'pending' when blank, 'denied'
        at 0, '' for an amount (or anything not a number, which clean() will
        reject). Read by the row's tag; js/fr_lines.js keeps it current.
        """
        value = self['amount_awarded'].value()
        if value is None or str(value).strip() == '':
            return 'pending'
        try:
            return 'denied' if Decimal(str(value).strip()) == 0 else ''
        except (InvalidOperation, ValueError):
            return ''

    def has_changed(self):
        """
        Decide "is this row blank?" on what the user actually typed.

        ``sort_order`` carries a model default of 0, and the page writes the
        order and the category into every row it sends, so on a new row they
        count as changed the moment it is rendered, which made an untouched
        row look filled in and demand a name. On a saved line they are real
        changes: the line was moved.
        """
        if self.instance.pk is not None:
            return super().has_changed()
        return bool(set(self.changed_data) - {'sort_order', 'category_key'})

    def clean(self):
        """
        Check an approved amount cut below what has already been spent
        against it, or taken back to pending once anything is charged.

        Both are checks (finance.checks), not refusals: SGA can approve less
        than LNL has already spent, which only leaves the line overspent, and
        can take a decision back.
        """
        cleaned = super().clean()
        if self.kind != FundingKind.BUDGET:
            cleaned['category_key'] = ''
            cleaned['number'] = ''
            cleaned['is_projection'] = False
        if self.instance.pk and not cleaned.get('DELETE') and 'amount_awarded' not in self.errors:
            awarded = cleaned.get('amount_awarded')
            if awarded is None:
                if self.instance.allocations.exists():
                    check_form(self, 'amount_awarded', 'pending-with-money', (
                        "Money is charged to %s, so putting it back to pending SGA approval "
                        "leaves that money on a line with nothing approved. Enter what SGA "
                        "approved, unless SGA really took its decision back." % self.instance.name))
            else:
                spent = self.instance.spent
                if awarded < spent:
                    message = ("%s is already spent against %s, so approving %s leaves it "
                               "overspent by %s." % (dollars(spent), self.instance.name,
                                                     dollars(awarded), dollars(spent - awarded)))
                    check_form(self, 'amount_awarded', 'approved-below-spent', message,
                               fingerprint=money(awarded))
        return cleaned


class BaseFRLineItemFormSet(LinesInlineFormSet):
    """
    A request's or a budget's lines. Numbers them by where they sit in the
    table, unless told otherwise, and nests a budget's lines under their
    categories.

    ``kind`` is the type the lines are for; see :func:`kind_for`. Left out, it
    is the saved request's own.
    """

    def __init__(self, *args, **kwargs):
        self.kind = kwargs.pop('kind', None)
        super().__init__(*args, **kwargs)
        saved = self.instance is not None and self.instance.pk is not None
        if self.kind is None:
            self.kind = self.instance.kind if saved else FundingKind.REQUEST
        # Asked once here rather than by each of a hundred rows.
        self.charged = set()
        if saved:
            self.charged = set(ParsedTransaction.objects
                               .filter(fr_line_target__funding_request=self.instance)
                               .values_list('fr_line_target_id', flat=True))

    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        kwargs['kind'] = self.kind
        return kwargs

    def add_fields(self, form, index):
        """ Lock the side of a line with money on it (see :class:`FRLineItem`). """
        super().add_fields(form, index)
        if form.instance.pk in self.charged:
            side = form.fields['is_projection']
            side.disabled = True
            side.widget.attrs['title'] = ("Money is charged to this line, so its side can't "
                                          "change here. Move it from the budget's page, with its money.")

    @property
    def is_budget(self):
        return self.kind == FundingKind.BUDGET

    def _live_forms(self):
        """ The rows that will be saved: filled in and not being removed. """
        return [form for form in self.forms
                if form.cleaned_data and not form.cleaned_data.get('DELETE')]

    def clean(self):
        """
        Refuse to delete a line anything is charged to, check two budget
        lines with one Request ID (finance.checks), and number any line that was left without
        an explicit order.
        """
        super().clean()
        if any(self.errors):
            return
        for form in self.forms:
            if (form.cleaned_data and form.cleaned_data.get('DELETE') and form.instance.pk
                    and form.instance.allocations.exists()):
                raise ValidationError(
                    "“%s” can't be deleted: entries or encumbrances are charged to it. Move them "
                    "to another line first." % form.instance.name)
        if self.is_budget:
            check_request_ids(((form.cleaned_data.get('number'), form.cleaned_data.get('name'))
                               for form in self._live_forms()), self.instance)
        position = 0
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get('DELETE'):
                continue
            if form.cleaned_data.get('sort_order') in (None, ''):
                form.instance.sort_order = position
            position += 1

    def assign_categories(self, categories):
        """
        Nest each line under the category its row sat under, before the lines
        are saved. ``categories`` is ``{key: BudgetCategory or None}`` from
        :meth:`BaseBudgetCategoryFormSet.by_key`; a key it does not know (a
        category removed on the page) leaves the line with no category. A
        request's lines have none.
        """
        for form in self._live_forms():
            key = form.cleaned_data.get('category_key') or ''
            form.instance.category = categories.get(key) if self.is_budget else None


# Opens with its saved lines, or one blank line when there are none
# (data.forms.LinesInlineFormSet). The form's "Add" buttons raise TOTAL_FORMS
# at runtime, so a request can carry as many lines as it needs.
FRLineItemFormSet = inlineformset_factory(
    FundingRequest, FRLineItem, form=FRLineItemForm, formset=BaseFRLineItemFormSet, can_delete=True)


class BudgetCategoryForm(forms.ModelForm):
    """
    One of a budget's categories: its name, and where it sits among the rest.

    ``key`` is how the lines nested under it name it before it is saved: a
    saved category's pk, or ``new-3`` for one added on the page. The page
    keeps it and ``sort_order`` up to date, so neither is typed.
    """
    key = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = BudgetCategory
        fields = ('name', 'sort_order')
        widgets = {
            'name': forms.TextInput(attrs={'placeholder': 'Category name',
                                           'class': 'fin-category-name'}),
            'sort_order': forms.HiddenInput,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['sort_order'].required = False
        # Checked in clean_name, to say what to do about it.
        self.fields['name'].required = False
        self.fields['name'].label = "Category name"
        name_boxes(self)
        if self.instance.pk is not None:
            self.initial.setdefault('key', str(self.instance.pk))

    def has_changed(self):
        """
        A category the page added has a key, and is there to be saved; the
        empty one the page clones new categories from has none.
        """
        if self.instance.pk is not None:
            return super().has_changed()
        return bool(set(self.changed_data) - {'sort_order'})

    def clean_name(self):
        name = ' '.join((self.cleaned_data.get('name') or '').split())
        if not name:
            raise ValidationError("Every category needs a name. Name it, or remove it.")
        return name

    def clean_sort_order(self):
        value = self.cleaned_data.get('sort_order')
        return self.instance.sort_order if value is None else value


class BaseBudgetCategoryFormSet(BaseInlineFormSet):
    """
    A budget's categories, one level deep: each holds lines, never another
    category. Added, renamed, reordered and removed on the budget's form;
    removing one leaves its lines with no category.
    """

    def clean(self):
        """ Refuse two categories with one name, whatever the case. """
        super().clean()
        if any(self.errors):
            return
        seen = set()
        for form in self.forms:
            data = form.cleaned_data or {}
            if data.get('DELETE') or not data.get('name'):
                continue
            name = data['name']
            if name.lower() in seen:
                raise ValidationError(
                    "Two categories are both called “%s”. Rename one, or move the lines of one "
                    "into the other and remove it." % name)
            seen.add(name.lower())

    def save(self, commit=True):
        """
        Free the names being changed or removed first. Categories are saved one
        at a time, so two swapping names would stop on "one name per budget".
        """
        if commit:
            for form in self.initial_forms:
                if 'name' in form.changed_data or form in self.deleted_forms:
                    BudgetCategory.objects.filter(pk=form.instance.pk).update(name='~%s' % form.instance.pk)
        return super().save(commit)

    def by_key(self):
        """
        ``{key: BudgetCategory or None}`` once the formset is saved: what each
        key the lines may carry now means. A removed category means ``None``,
        so its lines are left with no category.
        """
        found = {'': None}
        for form in self.forms:
            data = form.cleaned_data or {}
            kept = form.instance.pk is not None and not data.get('DELETE')
            category = form.instance if kept else None
            if data.get('key'):
                found[data['key']] = category
            if category is not None:
                found[str(category.pk)] = category
        return found


BudgetCategoryFormSet = inlineformset_factory(
    FundingRequest, BudgetCategory, form=BudgetCategoryForm, formset=BaseBudgetCategoryFormSet,
    extra=0, can_delete=True)


# ---------------------------------------------------------------------------
# Project tags
# ---------------------------------------------------------------------------

class ProjectTagForm(forms.ModelForm):
    """ Create or rename one node of the project tag forest. """
    parent = ProjectTagChoiceField(
        queryset=ProjectTag.objects.all(), label="Parent project",
        help_text="Leave blank for a top-level project. A parent's cost includes everything under it.")

    class Meta:
        model = ProjectTag
        fields = ('name', 'parent', 'description', 'is_projection', 'archived')
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        """ Keep the tag, and everything under it, out of its own parent list. """
        super().__init__(*args, **kwargs)
        qs = ProjectTag.objects.all()
        if self.instance.pk:
            # Prevent making a node its own ancestor.
            qs = qs.exclude(pk__in=self.instance.get_descendants(include_self=True))
        self.fields['parent'].queryset = qs
        self.fields['is_projection'].help_text = "Its spending is Projection's."
        self.helper = finance_form_helper()
