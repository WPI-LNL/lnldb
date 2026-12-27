"""
Every form the finance pages put in front of a Treasurer.

The organizing idea is Poka-Yoke: wherever a rule can be enforced by the
form not *having* a field, it is enforced that way rather than by
validating one. :class:`BaseAllocationForm` removes expense routing from a
revenue form outright, so a revenue entry cannot carry a spend category even
if the client-side JS is bypassed, which matters, because the database
has a constraint saying the same thing and a stray value would surface as
an IntegrityError rather than a field error.

The custom fields at the top exist for a related reason. A dropdown is a
place to make a quiet mistake, so each one is labeled with whatever makes
the wrong option obviously wrong: the year a funding request belongs to,
how much of a line is left, which purchase a refund is against.
"""
import datetime
import json
from decimal import Decimal, InvalidOperation

from ajax_select.fields import AutoCompleteSelectField
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Div, Layout, LayoutObject
from django import forms
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.core.validators import MinValueValidator
from django.db.models import F, Prefetch, Q, Value
from django.forms.models import BaseInlineFormSet, ModelChoiceIterator, inlineformset_factory
from django.forms.renderers import TemplatesSetting
from django.forms.utils import pretty_name
from django.utils import timezone
from django.utils.formats import date_format, localize
from django.utils.functional import cached_property
from django.utils.html import conditional_escape, format_html
from django.utils.safestring import mark_safe
from mptt.forms import TreeNodeChoiceField

from data.forms import DynamicFieldContainer, LinesInlineFormSet
from data.since_opened import SinceOpened, mark
from data.templatetags.lnldb_tags import share_choices
from events.models import BaseEvent
from finance.checks import check_form, note_override
from finance.filters import plausible_year
from finance.importers import CSV_EXTENSIONS, XLSX_EXTENSIONS
from finance.models import (ZERO, BalanceCheckpoint, BudgetCategory, DrawsOn, Encumbrance,
                            FRLineItem, FundingKind, FundingRequest, FundSource,
                            FundTransfer, MultiBilling, ParsedTransaction, PartitionCode,
                            ProjectTag, RevenueSource, SpendCategory,
                            TransactionStatus,
                            WorkdayTransaction, check_request_ids, current_fiscal_year, dollars,
                            event_passthrough_category, fiscal_year_bounds,
                            fiscal_year_choices, fiscal_year_for, line_charge_problem, money,
                            own_fund_for_account, refund_window, summed_money)
from finance.suggestions import AWARD, lookups_for_form, suggest_all, suggest_description
from helpers.util import row_ids


def finance_form_helper(**attrs):
    """
    The crispy helper every finance form uses, built in one place.

    Two settings are the same on every one of them, and neither is a preference:

    ``form_tag = False``
        The finance templates write their own ``<form>``. A second one nested
        inside it is invalid markup, and the browser closes the outer form at
        the inner one, so the submit button ends up outside the form it is
        meant to submit.

    ``include_media = False``
        ``base.html`` loads ``ajax_select.js`` once for the whole site, after
        jQuery, jQuery UI and the ``window.django.jQuery`` alias it reads (see
        ``partials/_vendor_assets.html``). Crispy's copy of the form media would
        load the script a second time and bind every event picker twice.

    A form that misses these renders correctly right up until someone opens
    the event picker on it, so every finance form gets its helper here.

    Anything else is passed as a keyword and set on the helper.
    """
    helper = FormHelper()
    helper.form_tag = False
    helper.include_media = False
    for name, value in attrs.items():
        setattr(helper, name, value)
    return helper


def _drawn(value):
    """ What ``{{ value }}`` draws in a widget's template. """
    return conditional_escape(str(localize(value)))


def _drawn_attrs(attrs):
    """ What Django's ``attrs.html`` draws: ``True`` is the bare name, ``False`` is left out. """
    return ''.join(' %s' % _drawn(name) if value is True else ' %s="%s"' % (_drawn(name), conditional_escape(str(value)))
                   for name, value in attrs.items() if value is not False)


class QuickSelects(TemplatesSetting):
    """
    Draws a dropdown in Python, and everything else as the site does.

    A page of the queue is twenty-five forms and some 2,600 options, and
    drawing those through the select template was a third of the page's time.
    The markup is the template's, character for character:
    ``tests/test_forms.py`` holds it to what Django draws.
    """

    def render(self, template_name, context, request=None):
        if template_name != forms.Select.template_name:
            return super().render(template_name, context, request)
        widget = context['widget']
        out = ['<select name="%s"%s>' % (_drawn(widget['name']), _drawn_attrs(widget['attrs']))]
        for group, options, _ in widget['optgroups']:
            if group:
                out.append('\n  <optgroup label="%s">' % _drawn(group))
            out.extend('\n  <option value="%s"%s>%s</option>' % (
                conditional_escape(str(option['value'])), _drawn_attrs(option['attrs']), _drawn(option['label']))
                for option in options)
            if group:
                out.append('\n  </optgroup>')
        out.append('\n</select>')
        return mark_safe(''.join(out))


#: One for every form: it keeps nothing of its own.
QUICK_SELECTS = QuickSelects()


def share_row_choices(rows):
    """
    Have the forms on one page read each dropdown once between them, rather
    than once each. Rows can have different fields (money in, money out, a
    refund), so it goes field by field. Called just before they are drawn.
    """
    for name in {name for row in rows for name, field in row.fields.items()
                 if isinstance(field, forms.ModelChoiceField) and not field.widget.is_hidden}:
        # Rows known to offer the same take the first one's choices; the first ones are compared by their queries.
        alike = {}
        for row in rows:
            if name in row.fields:
                key = row.offer_key() if isinstance(row, BaseAllocationForm) else row
                alike.setdefault(key, []).append(row)
        share_choices([same[0] for same in alike.values()], [name])
        for first, *others in alike.values():
            for row in others:
                row.fields[name].widget.choices = first.fields[name].widget.choices


def rows_and_blank(formset):
    """
    The blank row of ``formset`` that a page copies for each one added, once it
    and the rows before it share their dropdowns (:func:`share_row_choices`).
    """
    blank = formset.empty_form
    share_row_choices([*formset, blank])
    return blank


class ProjectTagChoiceField(TreeNodeChoiceField):
    """
    A project picker whose options are nested by depth, so a sub-project is
    never mistaken for a top-level one::

        New Equipment List 2026
            └ D60 Lustr Fixtures

    MPTT's default manager already orders by tree position, so children render
    directly beneath their parent.
    """

    def __init__(self, *args, **kwargs):
        """ Default to the live tags, optional, labeled "Project". """
        kwargs.setdefault('queryset', ProjectTag.objects.filter(archived=False))
        kwargs.setdefault('required', False)
        kwargs.setdefault('label', "Project")
        super().__init__(*args, **kwargs)

    def label_from_instance(self, obj):
        """ Render one option at its depth in the tree. """
        # Overrides TreeNodeChoiceField's dashes; the model owns the format so
        # the raw <select> in the ledger filter stays identical.
        return obj.indented_label


class FRLineSelect(forms.Select):
    """
    Carries each line's expected routing onto its ``<option>``.

    A funding request line was written for a purpose ("Consumables",
    "Software Licenses") and that purpose was already recorded when the award
    was entered. Re-typing it on every transaction charged to the line is
    exactly the double data entry this module exists to avoid, so the browser
    fills it in from here.
    """

    def create_option(self, name, value, *args, **kwargs):
        """
        Attach the line's request and spend category as data attributes.

        The request is how the queue's "Funding request" box narrows this
        picker to one request's lines (routing.js, rule 6), and the kind is
        how the fund narrows it to a budget's lines or a request's (rule 1).
        """
        option = super().create_option(name, value, *args, **kwargs)
        line = getattr(value, 'instance', None)
        if line is not None:
            option['attrs']['data-request'] = str(line.funding_request_id)
            option['attrs']['data-kind'] = line.funding_request.kind
            if line.lnl_spend_category_id:
                option['attrs']['data-spend-category'] = str(line.lnl_spend_category_id)
        return option


class FRLineChoiceIterator(ModelChoiceIterator):
    """
    Groups the lines under the request each belongs to, one ``<optgroup>`` a
    request, the way the project pickers nest a sub-project under its parent::

        FY26 · F.26.6 A Term Films
            └ Film Rights — $5,000.00 left
            └ Concessions — $120.00 left

    Requests come in the order their lines first appear, which
    :func:`open_fr_lines` makes the order the request box beside the picker
    lists them in.

    A budget can have a hundred lines, so its lines are grouped one heading
    a category instead, the way the budget's own page nests them::

        FY27 · Budget · Consumables
            └ 4521 Gaff tape — $120.00 left
    """

    def __iter__(self):
        if self.field.empty_label is not None:
            yield ("", self.field.empty_label)
        groups = {}
        for line in self.queryset:
            request = line.funding_request
            if request.is_budget:
                key = (request.pk, line.category_id)
                heading = "%s · %s" % (request.short_label,
                                       line.category.name if line.category_id else "No category")
            else:
                key, heading = (request.pk, None), request.short_label
            choices = groups.setdefault(key, (heading, []))[1]
            choices.append(self.choice(line))
        for heading, choices in groups.values():
            yield (heading, choices)


class FRLineChoiceField(forms.ModelChoiceField):
    """
    Funding request lines, each indented under its request.

    Labeled with the two things you can silently get wrong: the fiscal year
    the request belongs to, which is on the request's heading, and how much of
    the line is left, which is on the line. See
    :attr:`finance.models.FRLineItem.nested_label`.

    Every form that picks a line pairs this with a :class:`LineRequestChoiceField`
    and fills both in with :func:`offer_fr_lines`.
    """
    widget = FRLineSelect
    iterator = FRLineChoiceIterator

    def __init__(self, *args, **kwargs):
        """
        Start empty; the form narrows this to the relevant year itself.

        An unfiltered default would offer every line ever awarded, which is
        the mistake :meth:`BaseAllocationForm._narrow_fr_lines` exists to
        prevent.
        """
        kwargs.setdefault('queryset', FRLineItem.objects.none())
        kwargs.setdefault('required', False)
        kwargs.setdefault('label', "Funding request line")
        super().__init__(*args, **kwargs)
        # What routing.js calls the box when the fund draws on budgets.
        self.widget.attrs['data-budget-label'] = "Budget line"

    def label_from_instance(self, obj):
        """ Label the line with what it is for and its remaining balance. """
        return obj.nested_label


class FundingKindSelect(forms.Select):
    """
    Tags each request's ``<option>`` with its kind, so routing.js can offer
    only budgets when the fund draws on budgets, and only funding requests
    when it draws on those.
    """

    def create_option(self, name, value, *args, **kwargs):
        """ Attach ``data-kind``: request or budget. """
        option = super().create_option(name, value, *args, **kwargs)
        request = getattr(value, 'instance', None)
        if request is not None:
            option['attrs']['data-kind'] = request.kind
        return option


class LineRequestChoiceField(forms.ModelChoiceField):
    """
    The request a spending line's FR line is picked from.

    Not a column of its own: the line is what is saved, and it already says
    which request it belongs to. This box exists so the request the memo quotes
    is filled in even when the line it names cannot be worked out, and so the
    line picker beside it can be narrowed to that request's lines. It sits
    beside the line picker on every form that has one, so a line is picked the
    same way everywhere; :func:`offer_fr_lines` keeps its options in step with
    the picker's.
    """

    widget = FundingKindSelect

    def __init__(self, *args, **kwargs):
        """ Start empty; the form narrows this alongside the line picker. """
        kwargs.setdefault('queryset', FundingRequest.objects.none())
        kwargs.setdefault('required', False)
        kwargs.setdefault('label', "Funding request")
        kwargs.setdefault('empty_label', "Any")
        kwargs.setdefault('help_text', "Narrows the lines to pick from below.")
        super().__init__(*args, **kwargs)
        self.widget.attrs['data-budget-label'] = "Budget"

    def label_from_instance(self, obj):
        """ The year and the number, which are what the memo quotes. """
        return obj.short_label


#: How every funding request picker orders requests. The line pickers order
#: their lines request by request in the same order, so the headings there
#: and the options in the request box come in step.
REQUEST_ORDER = ('fiscal_year', 'reference', 'name', 'pk')


def open_fr_lines(keep=None):
    """
    The lines of every open funding request and budget, request by request.

    Lines pending SGA approval, or denied at $0, are listed too, saying so in
    their label: charging one is a check the Treasurer can save past
    (finance.checks), and a line that isn't offered can't be chosen to save
    past it. Nothing fills one in (``finance.suggestions.chargeable_lines``).
    A budget's lines come category by category, in the budget's own order,
    with the lines in no category last. Which kind the picker shows is the
    fund's to say (routing.js, rule 1).

    ``keep`` is the key of a line to list whatever has become of it: the one an
    entry is already charged to. A request is closed once SGA pays it, and the
    entries charged to it still have to open and save.

    Spend is annotated because every option says what is left on its line,
    which would otherwise be a query per line per form.
    """
    lines = FRLineItem.objects.filter(funding_request__closed=False)
    if keep:
        lines = FRLineItem.objects.filter(Q(pk=keep) | Q(pk__in=lines.values('pk')))
    return (lines
            .select_related('funding_request', 'category')
            .with_spend()
            .order_by(*['funding_request__%s' % key for key in REQUEST_ORDER]
                      + [F('category__sort_order').asc(nulls_last=True), 'category__name',
                         'category__pk', 'sort_order', 'pk']))


def offer_fr_lines(form, lines):
    """
    Offer ``lines`` in a form's line picker, and their requests in the box beside it.

    The request box offers exactly the requests the line picker has lines
    from, so the two can never disagree about what is on offer.
    """
    form.fields['fr_line_target'].queryset = lines
    request = form.fields.get('fr_request')
    if request is not None:
        request.queryset = (FundingRequest.objects
                            .filter(pk__in=lines.values('funding_request'))
                            .order_by(*REQUEST_ORDER))


def fr_request_mismatch(line, chosen):
    """
    Why ``line`` cannot be filed with ``chosen`` in the request box, or ``None``.

    The request box only narrows the line picker, and routing.js keeps the two
    in step; a line from another request means one of them was changed without
    the other, and only the Treasurer knows which.
    """
    if chosen is None or line.funding_request_id == chosen.pk:
        return None
    request = line.funding_request.reference or line.funding_request.name
    named = chosen.reference or chosen.name
    return ("The %s line belongs to %s, not to %s chosen beside it. Pick a line of %s, "
            "or change the %s." % (line.label, request, named, named,
                                   "budget" if chosen.is_budget else "request"))


def cross_year_problem(line, entry_year):
    """
    The sentence saying ``line`` belongs to another fiscal year than
    ``entry_year``, the year of the spending charged to it, or ``''``.

    Crossing years is legal but has to be ticked, and is recorded as a
    ``cross-year`` override. The entry forms and the queue's bulk bar both
    ask here, and each adds the name of its own tick box.
    """
    request = line.funding_request
    if request.fiscal_year == entry_year:
        return ''
    return ("This is FY%s spending but %s is an FY%s %s."
            % (str(entry_year)[-2:], request.name, str(request.fiscal_year)[-2:],
               "budget" if request.is_budget else "request"))


class RefundTargetChoiceField(forms.ModelChoiceField):
    """
    The "Refund of" picker.

    Its options are other people's purchases, and a ``ParsedTransaction``
    stringifies as "Expense -129.00", which doesn't say which purchase it is.
    So each option is its :attr:`finance.models.ParsedTransaction.picker_label`.
    """

    def __init__(self, *args, **kwargs):
        """
        Start empty, and say plainly what leaving it blank means.

        The form fills the queryset in from
        :meth:`BaseAllocationForm._refundable_queryset`, which is what keeps
        already-fully-refunded purchases out of it.
        """
        kwargs.setdefault('queryset', ParsedTransaction.objects.none())
        kwargs.setdefault('required', False)
        kwargs.setdefault('label', "Refund of")
        kwargs.setdefault('empty_label', "Not a refund: this is money coming in")
        super().__init__(*args, **kwargs)

    def label_from_instance(self, obj):
        """ Label the option with the purchase, not the word "Expense". """
        return obj.picker_label


class FundingRequestChoiceField(forms.ModelChoiceField):
    """
    The request an SGA payment is for, labeled with what SGA still owes on it.

    Every request is offered, open or closed, because a reimbursement routinely
    arrives after a request is closed for spending. See
    :attr:`finance.models.FundingRequest.picker_label`. Budgets are offered
    too, for SGA's deposit and money returned to SGA; routing.js shows
    whichever kind the fund draws on.
    """
    widget = FundingKindSelect

    def __init__(self, *args, **kwargs):
        """ Start empty; the form fills the queryset in. """
        kwargs.setdefault('queryset', FundingRequest.objects.none())
        kwargs.setdefault('required', False)
        kwargs.setdefault('label', "SGA funding request")
        super().__init__(*args, **kwargs)
        self.widget.attrs.setdefault('data-budget-label', "SGA budget")

    def label_from_instance(self, obj):
        """ Label the request with its year and what SGA owes on it. """
        return obj.picker_label


class MultiBillChoiceIterator(ModelChoiceIterator):
    """
    The list only counts each bill's events, for a bill named by them, so it
    reads no more of them than that. The bill chosen is fetched whole.
    """

    def __init__(self, field):
        super().__init__(field)
        self.queryset = self.queryset.prefetch_related(None).prefetch_related(
            Prefetch('events', BaseEvent.objects.non_polymorphic().only('pk')))


class MultiBillChoiceField(forms.ModelChoiceField):
    """
    The multi-bill a payment is for, labeled with its name, the date on it
    and what it came to: the three things a Treasurer matches a payment by.
    """
    iterator = MultiBillChoiceIterator

    def __init__(self, *args, **kwargs):
        """ Start empty; the form fills the queryset in. """
        kwargs.setdefault('queryset', MultiBilling.objects.none())
        kwargs.setdefault('required', False)
        kwargs.setdefault('label', "Linked multi-bill")
        super().__init__(*args, **kwargs)

    def label_from_instance(self, obj):
        """ "Fall films · Oct 3, 2026 · $1,200.00", and "paid" once it is. """
        label = "%s · %s · %s" % (obj.display_name, date_format(obj.date_billed, 'M j, Y'),
                                  dollars(obj.amount))
        return label + " · paid" if obj.date_paid else label


class RevenueSourceSelect(forms.Select):
    """
    Carries the fund each kind of income goes into onto its ``<option>``.

    Picking "SGA Budget" has exactly one right answer for the fund, and
    routing.js fills it in from here: the same way an FR line fills in its
    spend category.
    """

    def create_option(self, name, value, *args, **kwargs):
        """ Attach the fund this source pays into. """
        option = super().create_option(name, value, *args, **kwargs)
        source = getattr(value, 'instance', None)
        if source is not None and source.credits_fund_id:
            option['attrs']['data-credits-fund'] = str(source.credits_fund_id)
        return option


class FundSourceSelect(forms.Select):
    """
    Tags each option with whose lines that fund is charged to, if any, so the
    browser can show or hide the line picker without a round trip. The server
    re-checks regardless; this only saves the Treasurer from being offered a
    field that shouldn't be filled in.
    """

    def create_option(self, name, value, *args, **kwargs):
        """
        Flag the funds that need a line, and say whose: ``data-draws-on`` is
        ``request`` or ``budget``, which routing.js matches against each line's
        ``data-kind``.
        """
        option = super().create_option(name, value, *args, **kwargs)
        fund = getattr(value, 'instance', None)
        if fund is not None and getattr(fund, 'draws_on', ''):
            option['attrs']['data-requires-fr'] = '1'
            option['attrs']['data-draws-on'] = fund.draws_on
        return option


# ---------------------------------------------------------------------------
# Uploading a Workday export (CSV or .xlsx)
# ---------------------------------------------------------------------------

class MultipleFileInput(forms.FileInput):
    """ A file picker that takes several files at once. """
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """ A file field whose cleaned value is a list of the files chosen, one or more. """

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            if not data:
                return [single(None, initial)]
            return [single(item, initial) for item in data]
        return [single(data, initial)]


class WorkdayCSVUploadForm(forms.Form):
    """
    The file picker at the top of the ingestion queue.

    Takes a journal export, Workday's Purchase Order Status report, or one of
    each at once. Validation here is only what can be judged from the file
    itself: extension and size. Whether the contents are really an export is
    the importer's call, and it can say something far more useful about a file
    that is not.
    """
    csv_file = MultipleFileField(
        label="Workday export",
        help_text='A .csv or .xlsx from Workday: the journal export, the Purchase Order Status report, or both. '
                  'Lines already imported are skipped.',
        widget=MultipleFileInput(attrs={
            'accept': ('.csv,.tsv,.txt,.xlsx,.xlsm,text/csv,'
                       'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            'class': 'hidden-file-input'}))
    dry_run = forms.BooleanField(
        required=False, initial=False, label="Preview only",
        help_text='Check the file without saving anything.')

    def __init__(self, *args, **kwargs):
        """ Render without a ``<form>`` tag; the template supplies one. """
        super().__init__(*args, **kwargs)
        self.helper = finance_form_helper()

    def clean_csv_file(self):
        """
        Reject anything that is obviously not a Workday export, and more than two files.

        The size cap is a sanity check rather than a real limit: a year of
        journal lines is a few hundred kilobytes, so 15 MB means somebody
        picked the wrong file.
        """
        files = self.cleaned_data['csv_file']
        if len(files) > 2:
            raise ValidationError("Upload one journal export and one purchase order report at a time.")
        for f in files:
            name = (f.name or '').lower()
            if not name.endswith(CSV_EXTENSIONS + XLSX_EXTENSIONS):
                raise ValidationError(
                    "%s is neither a CSV nor an .xlsx workbook. Export it from Workday in either "
                    "format. (Old .xls files need saving as .xlsx first.)" % (f.name or "That file"))
            if f.size > 15 * 1024 * 1024:
                raise ValidationError("%s is larger than 15 MB. Check that it is a Workday export."
                                      % (f.name or "That file"))
        return files


# ---------------------------------------------------------------------------
# Allocation slices
# ---------------------------------------------------------------------------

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


class RowSinceOpened(KeepsOthers):
    """
    :class:`KeepsOthers` for a page of several forms, such as
    a table of lines: each carries its own marks, and one that would write over
    what someone else saved in the same box says so at the box. Saving again
    keeps this person's.
    """

    @cached_property
    def opened_with(self):
        return self.data.get(self.add_prefix('opened'), '') if self.is_bound else json.dumps(self._marks)

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk and self._opened and self.held_back():
            for name in self.overtaken:
                self.add_error(name, "Changed while you had the page open. It is now: %s. Save again to keep yours."
                               % (self.saved_as(name)[1] or "empty"))
                self._opened[name] = self._marks[name]
            self.opened_with = json.dumps(self._opened)
        return cleaned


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


# ---------------------------------------------------------------------------
# Split purchases
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Bulk actions
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Funding requests
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Fund balances
# ---------------------------------------------------------------------------

def _money_field(label, help_text='', required=False, **kwargs):
    """ A two-decimal amount box, styled like the rest of the finance forms. """
    return forms.DecimalField(
        label=label, help_text=help_text, required=required, max_digits=12,
        decimal_places=2, widget=forms.NumberInput(attrs={'step': '0.01',
                                                          'class': 'form-control'}),
        **kwargs)


class BalanceCheckpointForm(forms.ModelForm):
    """ Write down what Workday says one account holds on one day. """

    class Meta:
        model = BalanceCheckpoint
        fields = ('account', 'as_of', 'balance', 'note')
        widgets = {'as_of': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        """ Default to today: the figure a Treasurer usually has open is today's. """
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields['as_of'].initial = timezone.localdate()
        self.fields['account'].queryset = PartitionCode.objects.order_by('code')
        self.helper = finance_form_helper()


class FundTransferForm(forms.ModelForm):
    """
    Move money between two funds inside one account.

    Only the ordinary kind is made here. Opening splits and year-end transfers
    are written by their own pages, which know what they are replacing.
    """

    class Meta:
        model = FundTransfer
        fields = ('account', 'date', 'from_fund', 'to_fund', 'amount', 'description')
        widgets = {'date': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *args, **kwargs):
        """ Offer only funds still in use. """
        self.books_start = kwargs.pop('books_start', None)
        super().__init__(*args, **kwargs)
        funds = FundSource.objects.active()
        self.fields['from_fund'].queryset = funds
        self.fields['to_fund'].queryset = funds
        self.fields['account'].queryset = PartitionCode.objects.order_by('code')
        self.helper = finance_form_helper()

    def clean_date(self):
        """
        Refuse a date before the books start.

        Nothing before that day is counted, so a transfer dated earlier would
        silently do nothing. What each fund held on the first day is the
        opening split, which has a page of its own.
        """
        date = self.cleaned_data['date']
        if self.books_start and date < self.books_start:
            raise ValidationError(
                "The books start on %s, and nothing before that counts. To say what each "
                "fund held on that day, use Opening balances instead."
                % date_format(self.books_start, 'M j, Y'))
        return date

    def clean(self):
        """
        Check a fund held in another account, unless it has money in this one (finance.checks: it can be saved past).

        The transfer moves money inside the account it names. A fund held in
        another account has nothing here to move: the transfer would give the
        other fund a row on this account and leave its real balance untouched,
        and the money would appear out of nowhere. The exception is a fund this
        account's own lines were charged to (a funding request paid out of
        315-AG, say) whose row here the year-end close squares the same way.
        """
        cleaned = super().clean()
        account = cleaned.get('account')
        if account is None:
            return cleaned
        elsewhere = [(name, cleaned[name]) for name in ('from_fund', 'to_fund')
                     if cleaned.get(name) is not None
                     and cleaned[name].account_id not in (None, account.pk)]
        if not elsewhere:
            return cleaned
        from finance.balances import Books

        here, _, _ = Books().positions(account.code, cleaned.get('date') or timezone.localdate())
        for name, fund in elsewhere:
            if fund.pk not in here:
                check_form(self, name, 'transfer-fund-elsewhere',
                           "%s is held in %s, and nothing in %s is charged to it, so it normally has "
                           "nothing here to move. A transfer is normally between funds held in %s, or "
                           "recorded on %s."
                           % (fund, fund.account.code, account.code, account.code, fund.account.code),
                           fingerprint='%s|%s' % (account.pk, fund.pk))
        return cleaned


class OpeningBalancesForm(forms.Form):
    """
    What each account held the night before the books started, and how it split.

    One amount per account, which is a Workday balance, and one per fund held
    in that account other than its own money. The own fund is never asked for:
    it is whatever the others leave, which is what makes the split add up to
    Workday's figure whatever is typed.
    """

    def __init__(self, *args, **kwargs):
        """ One section per account that has money of its own to split. """
        self.books_start = kwargs.pop('books_start')
        accounts = kwargs.pop('accounts')
        super().__init__(*args, **kwargs)
        night_before = self.books_start - datetime.timedelta(days=1)
        self.sections = []
        for account, own, funds, cash, existing in accounts:
            cash_name = 'cash_%s' % account.pk
            self.fields[cash_name] = _money_field(
                "Workday balance at the end of %s" % date_format(night_before, 'M j, Y'),
                help_text='Leave blank if you only have a later balance: enter that as a Workday balance and this is '
                          'worked out from it.',
                initial=cash)
            names = []
            for fund in funds:
                name = 'fund_%s_%s' % (account.pk, fund.pk)
                self.fields[name] = _money_field(
                    fund.name, initial=existing.get(fund.pk) or None,
                    help_text=("Negative for spending SGA had not reimbursed yet."
                               if fund.is_reimbursed else ''))
                names.append((fund, name))
            # Bound fields for the template, names for section_values().
            self.sections.append({'account': account, 'own': own, 'cash_name': cash_name,
                                  'cash': self[cash_name], 'fund_names': names,
                                  'funds': [(fund, self[name]) for fund, name in names]})

    def section_values(self):
        """ ``[(account, own fund, cash or None, {fund: amount})]`` once valid. """
        out = []
        for section in self.sections:
            amounts = {fund: money(self.cleaned_data.get(name))
                       for fund, name in section['fund_names']}
            out.append((section['account'], section['own'],
                        self.cleaned_data.get(section['cash_name']), amounts))
        return out


class YearCloseForm(forms.Form):
    """
    The few answers closing a year needs from a person.

    Each account's Workday balance on June 30, so the close can say whether the
    ledger agrees with the bank; whether to cover each budget overspend from
    the account's own money; and how much of each unpaid reimbursement, if any,
    to give up on.
    """
    notes = forms.CharField(
        required=False, label="Notes",
        widget=forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        help_text="Anything the next Treasurer should know about this year.")

    def __init__(self, *args, **kwargs):
        """ Build one question per account, and one per balance that needs an answer. """
        self.year = kwargs.pop('year')
        self.proposals = kwargs.pop('proposals')
        super().__init__(*args, **kwargs)
        year_end = fiscal_year_bounds(self.year.fiscal_year)[1]
        self.workday_fields = []
        for account in self.year.accounts:
            name = 'workday_%s' % account.account.pk
            existing = next((row.checkpoint.balance for row in account.checkpoints
                             if row.checkpoint.as_of == year_end), None)
            self.fields[name] = _money_field(
                "%s on %s" % (account.code, date_format(year_end, 'M j, Y')), initial=existing,
                help_text="Type Workday's balance here. Optional, but it's the only check that no line is missing.")
            self.workday_fields.append((account, name))

        for proposal in self.proposals:
            key = '%s_%s' % (proposal['account'].account.pk, proposal['row'].fund.pk)
            if proposal['kind'] == 'cover':
                proposal['field'] = 'cover_%s' % key
                self.fields[proposal['field']] = forms.BooleanField(
                    required=False, initial=True,
                    label="Cover the %s overspend from %s" % (
                        dollars(proposal['amount']), proposal['account'].own_fund))
            else:
                proposal['field'] = 'write_off_%s' % key
                self.fields[proposal['field']] = _money_field(
                    "Write off", min_value=ZERO, max_value=money(proposal['amount']),
                    help_text="Only what SGA will not pay. The rest carries forward, still "
                              "owed to LNL.")
            proposal['bound_field'] = self[proposal['field']]

    @property
    def workday_rows(self):
        """ ``[(account statement, bound field)]`` for the template. """
        return [(account, self[name]) for account, name in self.workday_fields]

    def workday_balances(self):
        """ ``[(account statement, balance)]`` for each balance typed in. """
        return [(account, self.cleaned_data.get(name)) for account, name in self.workday_fields
                if self.cleaned_data.get(name) is not None]

    def transfers(self):
        """ ``[(account statement, fund, amount, description)]`` the close should make. """
        short_year = str(self.year.fiscal_year)[-2:]
        out = []
        for proposal in self.proposals:
            account, row = proposal['account'], proposal['row']
            if proposal['kind'] == 'cover':
                if self.cleaned_data.get(proposal['field']):
                    out.append((account, row.fund, money(proposal['amount']),
                                "FY%s %s overspend covered from %s"
                                % (short_year, row.fund, account.own_fund)))
            else:
                amount = money(self.cleaned_data.get(proposal['field']))
                if amount > 0:
                    out.append((account, row.fund, amount,
                                "FY%s %s that SGA will not reimburse, written off to %s"
                                % (short_year, row.fund, account.own_fund)))
        return out
