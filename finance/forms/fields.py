"""
What every finance form shares: the crispy helper, dropdowns drawn without
the templates and shared between the rows of one page, and the pickers that
label each option so the wrong one looks wrong (requests, FR lines, refunds,
multi-bills, funds and revenue sources).
"""
from crispy_forms.helper import FormHelper
from django import forms
from django.db.models import F, Prefetch, Q
from django.forms.models import ModelChoiceIterator
from django.forms.renderers import TemplatesSetting
from django.utils.formats import localize
from django.utils.html import conditional_escape
from django.utils.safestring import mark_safe
from mptt.forms import TreeNodeChoiceField

from data.templatetags.lnldb_tags import share_choices
from events.models import BaseEvent
from finance.models import FRLineItem, FundingRequest, MultiBilling, ParsedTransaction, ProjectTag, date_words, dollars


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


def style_widgets(form):
    """
    Put ``form-control`` on every text-like widget of ``form``, ``form-select``
    on a select and ``form-check-input`` on a tick box, so the same field looks
    the same on every page. Django renders a bare ``<select>``, crispy adds the
    class itself, and django-ajax-selects does its own thing. A select needs
    Bootstrap 5's ``form-select``, which draws its arrow; ``form-control``
    hides it. File inputs, radio buttons and hidden inputs are left alone.
    Safe to call twice: a class already there is not added again.
    """
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, (forms.FileInput, forms.RadioSelect, forms.HiddenInput)):
            continue
        existing = widget.attrs.get('class', '')
        wanted = ('form-check-input' if isinstance(widget, forms.CheckboxInput)
                  else 'form-select' if isinstance(widget, forms.Select) else 'form-control')
        if wanted not in existing.split():
            widget.attrs['class'] = (existing + ' ' + wanted).strip()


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
    from finance.forms.entries import BaseAllocationForm  # inside: entries imports this module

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
        label = "%s · %s · %s" % (obj.display_name, date_words(obj.date_billed),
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
        if fund is not None and fund.draws_on:
            option['attrs']['data-requires-fr'] = '1'
            option['attrs']['data-draws-on'] = fund.draws_on
        return option
