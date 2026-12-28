"""
Admin registrations for the finance app.

The admin is the Treasurer's back door, not a second ledger. Day-to-day work
happens on the finance pages; what lives here is the stuff those pages
deliberately do not expose: the settings, the editable vocabularies, the
suggestion rules, the importer's column aliases, and read-only access to the
raw bank rows for when something needs to be looked at rather than changed.
The tables the pages do write (entries, funding requests, balances, transfers)
are here too, for looking things up and for the rare repair the pages do not
offer. Bills, multi-bills and fund transfers are read here, and only a superuser
changes one. A change that moves a closed year's figures, a balance or a bill
already sent is let through and says so. The books file is exported and imported from here as well
(:class:`BooksTransferAdmin`).
"""
import tempfile

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.actions import delete_selected
from django.core.exceptions import PermissionDenied
from django.db import models
from django.db.models import Count, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.http import FileResponse
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.decorators import method_decorator
from django.forms.models import BaseInlineFormSet
from django.utils.html import format_html
from mptt.admin import MPTTModelAdmin

from events.admin import SeesAllOfAnEvent, bill_page
from events.models import BaseEvent, Event2019, Organization
from finance.importers import COLUMN_ALIASES
from finance.locks import locks_books
from finance.models import (BalanceCheckpoint, Billing, BooksTransfer, BudgetCategory, ColumnAlias, FinanceSettings,
                            FiscalYearClose, FRLineItem, FundingRequest, FundSource, FundTransfer, MultiBilling,
                            MultiBillingCharge, KeptReport, ParsedTransaction, PartitionCode, ProjectTag, RevenueSource,
                            RuleOverride, ServiceColor, SpendCategory, SpendingTarget, SuggestionRule, WorkdayFund,
                            WorkdayTransaction, check_request_ids, fiscal_year_for)
from helpers.admin import KeepsMixin, OneRowMixin, ReadOnlyAdmin, SuperuserRepairs, VersionAdmin, cannot_open


class SaysWhatMoves:
    """
    For a list that figures are worked out from: saving a field in ``moves``
    says what else that changes, closed years included.
    """
    #: ``{field: what a change to it does}``.
    moves = {}

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change:
            for name in form.changed_data:
                if name in self.moves:
                    messages.warning(request, "%s: %s" % (obj, self.moves[name]))


# ---------------------------------------------------------------------------
# Editable vocabularies
#
# These are the tables a Treasurer is expected to maintain.
# ---------------------------------------------------------------------------

class VocabularyAdmin(SaysWhatMoves, VersionAdmin):
    """
    Shared behavior for the small editable lists (categories, funds, sources).

    ``usage_related_name`` is the reverse accessor that points back at the rows
    using a term (``entries`` for all three), which is all the "Records using it"
    column and the delete guard need to work.
    """
    list_display = ('name', 'slug', 'sort_order', 'is_active', 'in_use')
    list_editable = ('sort_order', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name', 'slug')
    prepopulated_fields = {'slug': ('name',)}
    usage_related_name = 'entries'

    def get_queryset(self, request):
        """ The list counts what uses every term in its one query. """
        return self.with_count(super().get_queryset(request), self.usage_related_name)

    @staticmethod
    def with_count(queryset, name):
        """ ``queryset`` with how many rows point at each of its terms through ``name``, for :meth:`counted`. """
        return queryset.annotate(**{name + '__count': Count(name, distinct=True)})

    @staticmethod
    def counted(obj, name):
        """ How many rows point at this term through ``name``: from the list's query, or asked for one row. """
        count = getattr(obj, name + '__count', None)
        return getattr(obj, name).count() if count is None else count

    @admin.display(description="Records using it")
    def in_use(self, obj):
        """ How many ledger rows currently point at this term. """
        return self.counted(obj, self.usage_related_name)

    def has_delete_permission(self, request, obj=None):
        """ Refuse to delete a term that real money is still charged to. """
        # A category still attached to real money must be retired with the
        # "active" flag rather than deleted; the FK is PROTECT, so a delete
        # would fail anyway: better to not offer it.
        if obj is not None and getattr(obj, self.usage_related_name).exists():
            return False
        return super().has_delete_permission(request, obj)


class SuggestionRuleInline(admin.TabularInline):
    """ Edit a category's auto-suggest rules on the category's own page. """
    model = SuggestionRule
    extra = 0
    fields = ('match_field', 'match_mode', 'pattern', 'confidence', 'priority',
              'is_active', 'notes')


@admin.register(SpendCategory)
class SpendCategoryAdmin(VocabularyAdmin):
    """
    LNL's own spend categories, each with the color it charts in.

    ``is_event_passthrough`` marks the category that naming an event fills in,
    and that the queue's *Which event?* tag watches for. It is on the list view
    too, so which row holds it is a glance.
    """
    list_display = ('name', 'swatch', 'slug', 'is_event_passthrough',
                    'sort_order', 'is_active', 'in_use', 'rule_count')
    fields = ('name', 'slug', 'color', 'description', 'is_event_passthrough',
              'sort_order', 'is_active')
    inlines = (SuggestionRuleInline,)
    goes_back_with = ('suggestion_rules',)

    @admin.display(description="Color")
    def swatch(self, obj):
        """ Preview the category color next to its hex value. """
        return format_html(
            '<span style="display:inline-block;width:14px;height:14px;border-radius:3px;'
            'border:1px solid rgba(0,0,0,.2);background:{}"></span> <code>{}</code>',
            obj.color, obj.color)

    def get_queryset(self, request):
        """ The rules are counted with the list too. """
        return self.with_count(super().get_queryset(request), 'suggestion_rules')

    @admin.display(description="Auto-suggest rules")
    def rule_count(self, obj):
        """ How many suggestion rules point at this category. """
        return self.counted(obj, 'suggestion_rules')


@admin.register(FundSource)
class FundSourceAdmin(VocabularyAdmin):
    """
    Which fund paid, and the Workday values that identify it.

    Two settings with teeth. ``draws_on`` is what makes the allocation form
    ask for a funding request line, or a budget line (a check: it can be saved
    past with a reason). ``is_default`` is what the
    ingestion queue fills the Fund box in with when neither the memo nor the
    Fund worktag identifies one: both are on the list view, because which
    fund holds which is worth being able to see at a glance rather than by
    opening each row.

    The balance page reads two more: which account each fund is held in, and
    what happens to it at year end. The carry-forward fund held in an account
    is that account's own money, so getting these right is what makes the
    balances add up.
    """
    list_display = ('name', 'account', 'behaviour', 'workday_fund_codes',
                    'draws_on', 'is_default', 'sort_order', 'is_active',
                    'in_use')
    list_editable = ('sort_order',)  # retiring one can change which money is an account's own, so it takes the form
    list_filter = ('is_active', 'account', 'behaviour')
    list_select_related = ('account',)
    fieldsets = (
        (None, {'fields': ('name', 'slug', 'description', 'sort_order', 'is_active')}),
        ("Balances", {'fields': ('account', 'behaviour')}),
        ("Settling", {'fields': ('draws_on', 'is_default')}),
        ("What Workday calls it", {'fields': ('workday_fund_codes', 'workday_tracking_values')}),
    )
    moves = dict.fromkeys(('account', 'behaviour', 'is_active'),
                          "the balances of every year are worked out again with this, closed years too. Check Balances.")

    def has_delete_permission(self, request, obj=None):
        """ Not while a source of income credits it: the source would stop filling a fund in, without a word. """
        return (obj is None or not RevenueSource.objects.filter(credits_fund=obj).exists()) \
            and super().has_delete_permission(request, obj)


@admin.register(RevenueSource)
class RevenueSourceAdmin(VocabularyAdmin):
    """
    Where incoming money came from: SGA's three kinds of payment, gifts, sales.

    ``credits_fund`` has teeth: picking a source that names a fund fills that
    fund in, and putting the money anywhere else needs *Save anyway* and a
    reason. The source whose fund draws on funding requests is the one the queue
    offers for an SGA reimbursement, so it is worth seeing on the list.
    """
    list_display = ('name', 'slug', 'credits_fund', 'sort_order', 'is_active', 'in_use')
    list_select_related = ('credits_fund',)
    fields = ('name', 'slug', 'description', 'credits_fund', 'sort_order', 'is_active')


def _having(model, field):
    """ How many rows of ``model`` hold each Workday fund's number in ``field``. """
    rows = model._base_manager.filter(**{field: OuterRef('number')}).order_by().values(field)
    return Coalesce(Subquery(rows.annotate(rows=Count('pk')).values('rows')), 0)


@admin.register(WorkdayFund)
class WorkdayFundAdmin(SaysWhatMoves, VersionAdmin):
    """
    The Workday funds clients pay from, as the worktag forms offer them. Records
    keep a fund's number, so one that is used can be renamed or retired but not
    renumbered or deleted.
    """
    list_display = ('name', 'number', 'is_student_org', 'sort_order', 'is_active', 'clients', 'events', 'bills')
    list_editable = ('sort_order', 'is_active')
    list_filter = ('is_active', 'is_student_org')
    search_fields = ('name', 'number')
    fields = ('number', 'name', 'is_student_org', 'sort_order', 'is_active')
    moves = {'is_student_org': "clients and events on this fund whose category doesn't say what they are now count "
                               "differently, in past years' figures too."}

    def get_queryset(self, request):
        """ The list counts what has each fund in its one query. """
        return super().get_queryset(request).annotate(
            clients=_having(Organization, 'workday_fund'), events=_having(Event2019, 'workday_fund'),
            bills=_having(Billing, 'fund_charged') + _having(MultiBilling, 'fund_charged'))

    @admin.display(description="Clients")
    def clients(self, obj):
        return obj.clients

    @admin.display(description="Events")
    def events(self, obj):
        return obj.events

    @admin.display(description="Bills")
    def bills(self, obj):
        return obj.bills

    @staticmethod
    def used(obj):
        return any(model._base_manager.filter(**{field: obj.number}).exists() for model, field in (
            (Organization, 'workday_fund'), (Event2019, 'workday_fund'), (Billing, 'fund_charged'),
            (MultiBilling, 'fund_charged')))

    def get_readonly_fields(self, request, obj=None):
        return ('number',) if obj is not None and self.used(obj) else ()

    def has_delete_permission(self, request, obj=None):
        return (obj is None or not self.used(obj)) and super().has_delete_permission(request, obj)


@admin.register(SpendingTarget)
class SpendingTargetAdmin(VersionAdmin):
    """ What exec means to spend on each category in a year. Analytics' *Money* tab sets spending beside it. """
    list_display = ('fiscal_year', 'spend_category', 'amount', 'note')
    list_display_links = ('fiscal_year', 'spend_category')
    list_editable = ('amount', 'note')
    list_filter = ('fiscal_year', 'spend_category')
    list_select_related = ('spend_category',)
    search_fields = ('spend_category__name', 'note')


@admin.register(SuggestionRule)
class SuggestionRuleAdmin(VersionAdmin):
    """
    The pattern table behind the queue's suggestions.

    Rules are data rather than code precisely so a Treasurer can teach the
    queue about a new vendor or account without a deploy. Editing ``priority``
    from the list is the usual way to settle a rule that fires too eagerly.
    """
    list_display = ('pattern', 'match_field', 'match_mode', 'fills_in', 'spend_category',
                    'confidence', 'priority', 'is_active')
    list_editable = ('priority', 'is_active')
    list_filter = ('match_field', 'match_mode', 'confidence', 'is_active', 'spend_category')
    search_fields = ('pattern', 'notes', 'spend_category__name')
    list_select_related = ('spend_category',)
    fieldsets = (
        ("When a Workday line has", {'fields': ('match_field', 'match_mode', 'pattern')}),
        ("Suggest", {'fields': ('spend_category', 'confidence', 'priority', 'is_active')}),
        (None, {'fields': ('notes',)}),
    )

    @admin.display(description="Fills the form in", boolean=True)
    def fills_in(self, obj):
        """ Whether a match is treated as evidence or only offered as a chip. """
        return obj.is_lookup


@admin.register(PartitionCode)
class PartitionCodeAdmin(SaysWhatMoves, VersionAdmin):
    """
    The account codes that say which side, Event Production or Projection, a
    Workday line starts on. A starting position, not a lock: see
    :class:`~finance.models.PartitionCode`.
    """
    list_display = ('code', 'partition', 'crossing_requires_reason', 'worktag', 'notes')
    list_filter = ('is_projection', 'crossing_requires_reason')
    search_fields = ('code', 'notes')
    moves = dict.fromkeys(('code', 'worktag'), "which Workday lines are this account's is worked out again with this, "
                                               "in every year. Check Balances.")

    def has_delete_permission(self, request, obj=None):
        """ Not while a fund is held in it: the fund would lose its account without a word, and its balance with it. """
        return (obj is None or not obj.funds.exists()) and super().has_delete_permission(request, obj)

    @admin.display(description="Starts money on", boolean=False)
    def partition(self, obj):
        """ Spell out which side of the partition this code starts money on. """
        return 'Projection' if obj.is_projection else 'Event Production'


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------

class BooksAdmin(VersionAdmin):
    """ The admin for records that figures are worked out from: a change here waits its turn, as on the finance pages. """
    copies = False
    changeform_view = method_decorator(locks_books)(VersionAdmin.changeform_view)
    changelist_view = method_decorator(locks_books)(VersionAdmin.changelist_view)
    delete_view = method_decorator(locks_books)(VersionAdmin.delete_view)
    # Going back to an old version writes it before the form is saved, so these can't leave it to changeform_view.
    revision_view = method_decorator(locks_books)(VersionAdmin.revision_view)
    recover_view = method_decorator(locks_books)(VersionAdmin.recover_view)

    #: The date that says which fiscal year's figures a record is in.
    day_field = None

    def _say_closed(self, request, days):
        """ A closed year isn't locked: its close keeps the figures it had, and the Balances tab shows the difference. """
        years = {fiscal_year_for(day) for day in days if day}
        for year in FiscalYearClose.objects.filter(fiscal_year__in=years).values_list('fiscal_year', flat=True):
            messages.warning(request, "FY%s is closed. Its figures on the Balances tab now differ from what was "
                                      "closed." % str(year)[-2:])

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if self.day_field and form.changed_data:
            # As they were given to the form, since the record holds the new ones by now.
            self._say_closed(request, [form.initial.get(self.day_field), getattr(obj, self.day_field)])

    def delete_model(self, request, obj):
        super().delete_model(request, obj)
        if self.day_field:
            self._say_closed(request, [getattr(obj, self.day_field)])

    def delete_queryset(self, request, queryset):
        days = list(queryset.values_list(self.day_field, flat=True)) if self.day_field else []
        super().delete_queryset(request, queryset)
        self._say_closed(request, days)


@admin.register(WorkdayTransaction)
class WorkdayTransactionAdmin(ReadOnlyAdmin):
    """
    Read-only by design. These rows are the bank's record; the model itself
    refuses updates and deletes, so the admin reflects that rather than
    offering buttons that will raise.
    """
    list_display = ('operational_transaction', 'accounting_date', 'net_amount', 'payee', 'memo',
                    'ledger_account', 'defaults_to_projection')
    list_filter = ('accounting_date',)
    search_fields = ('operational_transaction', 'supplier', 'employee', 'memo')
    date_hierarchy = 'accounting_date'
    readonly_fields = [f.name for f in WorkdayTransaction._meta.fields]

    @admin.display(boolean=True, description="Projection by default")
    def defaults_to_projection(self, obj):
        """ Whether this row's worktags put it on the Projection side. """
        return obj.defaults_to_projection


class FRLineItemInlineFormSet(BaseInlineFormSet):
    """ Holds a budget's lines to one Request ID each, as the budget's own form does. """

    def clean(self):
        super().clean()
        if any(self.errors) or not self.instance.is_budget:
            return
        check_request_ids(((form.cleaned_data.get('number'), form.cleaned_data.get('name'))
                           for form in self.forms
                           if form.cleaned_data and not form.cleaned_data.get('DELETE')),
                          self.instance)


class FRLineItemInline(admin.TabularInline):
    """
    The lines that make up a funding request or a budget: requested and
    approved, and for a budget line its Request ID, side and category.
    """
    model = FRLineItem
    formset = FRLineItemInlineFormSet
    extra = 1
    fields = ('category', 'number', 'name', 'description', 'amount_requested', 'amount_awarded',
              'is_projection', 'lnl_spend_category', 'undergraduates', 'sort_order')
    # A row of ten boxes: at its usual ten lines by forty the description made every line a third of a screen tall.
    formfield_overrides = {models.TextField: {'widget': forms.Textarea(attrs={'rows': 2, 'cols': 24})}}

    def get_queryset(self, request):
        """ Each line is named after its request, so the request comes with the lines. """
        return super().get_queryset(request).select_related('funding_request')

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Offer only the categories of the budget being edited, and read each dropdown once for the page: left as a
        queryset, every line would ask for its own copy.
        """
        if db_field.name == 'category':
            parent = getattr(request, '_finance_admin_parent', None)
            kwargs['queryset'] = (BudgetCategory.objects.filter(funding_request=parent)
                                  if parent is not None else BudgetCategory.objects.none())
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if field is not None:
            field.choices = list(field.choices)
        return field


class BudgetCategoryInline(admin.TabularInline):
    """ A budget's categories. The Treasurer adds them on the budget's own form. """
    model = BudgetCategory
    extra = 0
    fields = ('name', 'sort_order')


@admin.register(FundingRequest)
class FundingRequestAdmin(BooksAdmin):
    """ SGA funding requests and budgets, versioned so changes to what was approved stay traceable. """
    list_display = ('name', 'kind', 'reference', 'fiscal_year', 'requested', 'approved',
                    'total_spent', 'total_remaining', 'total_received', 'awaiting_sga', 'closed')
    list_filter = ('kind', 'fiscal_year', 'closed', 'is_projection')
    search_fields = ('name', 'reference')
    inlines = (BudgetCategoryInline, FRLineItemInline)
    goes_back_with = ('budget_categories', 'line_items')
    fieldsets = (
        (None, {'fields': ('kind', 'name', 'reference', 'fiscal_year', 'is_projection', 'closed')}),
        ("Dates", {'fields': ('date_submitted', 'date_approved')}),
        ("More", {'fields': ('owed_at_books_start', 'notes')}),
    )

    def go_back(self, request, version):
        """
        A version holds every category and line there was, so one added since goes. The type and the sides are fixed
        once money is charged, and the form can't check that here: the saved rows are the old ones by then.
        """
        now = FundingRequest.objects.filter(pk=version.object_id).first()
        if now is not None:
            then = {(row._model, int(row.object_id)): row.field_dict for row in self.own_rows(version)}
            charged = [(line, then.get((FRLineItem, line.pk)))
                       for line in now.line_items.filter(allocations__isnull=False).distinct()]
            if any(old is None for line, old in charged):
                raise cannot_open("Money is charged to a line added since.")
            if (any(line.is_projection != old['is_projection'] for line, old in charged)
                    or now.has_money and any(getattr(now, name) != then[FundingRequest, now.pk][name]
                                             for name in ('kind', 'is_projection'))):
                raise cannot_open("Its type or its side has changed since, and money is charged to it.")
            for rows in (now.line_items, now.budget_categories):
                rows.exclude(pk__in=[pk for model, pk in then if model is rows.model]).delete()
        super().go_back(request, version)

    def get_queryset(self, request):
        """ The list adds up every request in its one query. A request's own page adds up its own, as it is then. """
        queryset = super().get_queryset(request)
        listing = request.resolver_match.url_name.endswith('_changelist')
        return queryset.with_totals() if listing else queryset

    @admin.display(description="Requested")
    def requested(self, obj):
        return obj.total_requested

    @admin.display(description="Approved")
    def approved(self, obj):
        return obj.total_awarded

    def get_form(self, request, obj=None, **kwargs):
        """ Remember which request is open, so the line inline offers only its categories. """
        request._finance_admin_parent = obj
        return super().get_form(request, obj, **kwargs)


@admin.register(ProjectTag)
class ProjectTagAdmin(KeepsMixin, MPTTModelAdmin, VersionAdmin):
    """
    The project tag forest.

    ``MPTTModelAdmin`` comes first so the changelist renders the tree indented;
    ``VersionAdmin`` behind it keeps the history of every reparent.
    """
    list_display = ('name', 'parent', 'is_projection', 'archived')
    list_filter = ('is_projection', 'archived')
    search_fields = ('name',)
    instead = "Tick Archived instead, and it is no longer offered."

    def delete_selected_tree(self, modeladmin, request, queryset):
        """ mptt's action deletes without looking at what is protected, so then Django's says why not. """
        if self.get_deleted_objects(queryset, request)[3]:
            return delete_selected(self, request, queryset)
        return super().delete_selected_tree(modeladmin, request, queryset)

    def go_back(self, request, version):
        """ The tree's bounds are worked out again, since putting a parent back moves its branch. """
        [row] = self.own_rows(version)
        branch = ProjectTag.objects.filter(pk=version.object_id).get_descendants(include_self=True)
        if branch.filter(pk=row.field_dict['parent_id']).exists():
            raise cannot_open("Its parent project then is under it now.")
        super().go_back(request, version)
        ProjectTag.objects.rebuild()


@admin.register(ParsedTransaction)
class ParsedTransactionAdmin(SeesAllOfAnEvent, BooksAdmin):
    """
    Raw access to ledger entries, for repairs the finance pages will not do.

    Five of the links are picked by typing: each points at a table that only
    grows (bank lines, events, multi-bills, entries, people), and a dropdown of
    any of them would make the page slow to the point of timing out.
    """
    list_display = ('__str__', 'description', 'effective_date', 'status', 'is_projection', 'fund_source',
                    'lnl_spend_category', 'project_tag')
    list_filter = ('status', 'is_projection', 'fund_source', 'lnl_spend_category')
    search_fields = ('description', 'audit_explanation', 'linked_event__event_name',
                     'parent_transaction__operational_transaction', 'parent_transaction__memo')
    autocomplete_fields = ('parent_transaction', 'linked_event', 'linked_multibill', 'refund_of', 'created_by')
    list_select_related = ('lnl_spend_category', 'project_tag', 'fund_source', 'parent_transaction')
    date_hierarchy = 'effective_date'
    day_field = 'effective_date'
    fieldsets = (
        (None, {'fields': ('description', 'amount', 'effective_date', 'status', 'is_projection', 'audit_explanation')}),
        ("Charged to", {'fields': ('fund_source', 'lnl_spend_category', 'fr_line_target', 'funding_request',
                                   'project_tag')}),
        ("Linked to", {'fields': ('linked_event', 'linked_multibill', 'non_event_revenue_type', 'refund_of')}),
        ("Where it came from", {'fields': ('parent_transaction', 'encumbrance', 'po_line', 'created_by',
                                           'receipt_file')}),
    )

    #: What the finance pages change together with the rest of a Workday line, an encumbrance or a request.
    MONEY = ('parent_transaction_id', 'amount', 'status', 'encumbrance_id', 'po_line_id', 'fr_line_target_id',
             'funding_request_id', 'refund_of_id')

    def go_back(self, request, version):
        """
        One entry going back leaves the rest of its line or its encumbrance as it is now, which can count money twice.
        That is allowed, and said on the page before the save and again after it.
        """
        now = ParsedTransaction.objects.filter(pk=version.object_id).first()
        super().go_back(request, version)
        [row] = self.own_rows(version)
        if now is not None and any(getattr(now, name) != row.field_dict[name] for name in self.MONEY):
            messages.warning(request, "This entry's amount, status or what it is charged to has changed since this "
                                      "version. Its encumbrance and its Workday line don't go back with it: put "
                                      "them right by hand on the finance pages.")

    def delete_view(self, request, object_id, extra_context=None):
        """ Says first what the finance page's own *Remove* does and this doesn't. """
        if request.method == 'GET':
            messages.warning(request, "Deleting it here only deletes it. Removing it on its finance page also puts its "
                                      "money back on its encumbrance and marks a bill it paid as unpaid.")
        return super().delete_view(request, object_id, extra_context)

    def get_fieldsets(self, request, obj=None):
        """A receipt, its name included, is for whoever may view receipts."""
        if request.user.has_perm('finance.view_subledger_receipts'):
            return self.fieldsets
        return [(title, {**about, 'fields': tuple(name for name in about['fields'] if name != 'receipt_file')})
                for title, about in self.fieldsets]

    def lookup_allowed(self, lookup, value, request):
        """Nor can anyone else narrow the list by it."""
        return (not lookup.startswith('receipt_file') or request.user.has_perm('finance.view_subledger_receipts')) \
            and super().lookup_allowed(lookup, value, request)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """ A request's line and a PO's are named after it too, so it is loaded with them. """
        named_after = {'fr_line_target': 'funding_request', 'po_line': 'purchase_order'}.get(db_field.name)
        if named_after:
            kwargs['queryset'] = db_field.remote_field.model.objects.select_related(named_after)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


# ---------------------------------------------------------------------------
# Settings and the importer's column names
# ---------------------------------------------------------------------------

@admin.register(FinanceSettings)
class FinanceSettingsAdmin(OneRowMixin, SaysWhatMoves, VersionAdmin):
    """
    The one row of finance settings, which half the app reads on every request.
    Only a superuser changes the month the year starts, which moves every
    transaction there is.
    """
    fieldsets = (
        ("Fiscal years", {'fields': ('fiscal_year_start_month', 'fiscal_years_back', 'fiscal_years_forward')}),
        ("Encumbrances", {'fields': ('encumbrance_close_percent', 'encumbrance_stretch_percent')}),
        ("Weekly billing digest", {'fields': ('digest_client_days', 'digest_approval_days')}),
    )
    moves = {'fiscal_year_start_month': "every transaction is now in the fiscal year this month gives it, closed years "
                                        "too. Check Balances."}

    def get_readonly_fields(self, request, obj=None):
        return () if request.user.is_superuser else ('fiscal_year_start_month',)


@admin.register(ServiceColor)
class ServiceColorAdmin(admin.ModelAdmin):
    """
    Chart colors for the events app's service categories. Nothing draws with
    them now (``ServiceColor``).
    """
    list_display = ('category', 'swatch', 'color')
    list_select_related = ('category',)

    @admin.display(description="Color")
    def swatch(self, obj):
        """ Preview the color this service will chart in. """
        return format_html(
            '<span style="display:inline-block;width:34px;height:14px;border-radius:3px;'
            'border:1px solid rgba(0,0,0,.2);background:{};"></span>', obj.color)


@admin.register(ColumnAlias)
class ColumnAliasAdmin(VersionAdmin):
    """
    Maps a Workday column heading onto the field the importer reads it into.

    This is the escape hatch for the day Workday renames a column: add the new
    heading here and the next upload parses without a deploy.
    """
    list_display = ('alias', 'canonical', 'notes')
    list_filter = ('canonical',)
    search_fields = ('alias', 'canonical', 'notes')

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        """
        Offer the importer's own field names for the canonical side.

        Typing it by hand means a single character can point an alias at a
        column nothing reads, and the symptom is a silent one: the import
        succeeds and the value lands in worktags instead of the field.

        The field is constructed here rather than by adding ``choices`` to
        ``kwargs``. ``CharField.formfield()`` hands its own arguments to the
        form field it builds, and a plain ``forms.CharField`` accepts no
        ``choices`` while a choice field accepts no ``max_length``, so going
        through it raises ``TypeError`` either way.
        """
        if db_field.name == 'canonical':
            # Built and returned outright rather than handed to
            # ``CharField.formfield()``, which injects ``max_length``: an
            # argument no choice field accepts.
            return forms.ChoiceField(
                choices=[(name, name.replace('_', ' ').title())
                         for name in sorted(COLUMN_ALIASES)],
                required=not db_field.blank,
                label=db_field.verbose_name.capitalize(),
                help_text=db_field.help_text,
                widget=admin.widgets.AdminRadioSelect(attrs={'class': 'inline'}))
        return super().formfield_for_dbfield(db_field, request, **kwargs)


# ---------------------------------------------------------------------------
# Fund balances
#
# Each of these has a page of its own under Balances, which is where they are
# meant to be entered. They are here for looking things up, and for the rare
# correction the pages do not offer.
# ---------------------------------------------------------------------------

@admin.register(BalanceCheckpoint)
class BalanceCheckpointAdmin(BooksAdmin):
    """ What Workday said each account held, by day. """
    list_display = ('account', 'as_of', 'balance', 'note', 'entered_by')
    list_filter = ('account',)
    date_hierarchy = 'as_of'
    list_select_related = ('account', 'entered_by')
    search_fields = ('note',)
    autocomplete_fields = ('entered_by',)
    day_field = 'as_of'


@admin.register(FundTransfer)
class FundTransferAdmin(SuperuserRepairs, BooksAdmin):
    """ Money moved between funds inside one account. Made and taken back on the Balances tab. """
    list_display = ('date', 'account', 'from_fund', 'to_fund', 'amount', 'kind', 'description')
    list_filter = ('kind', 'account', 'from_fund', 'to_fund')
    date_hierarchy = 'date'
    list_select_related = ('account', 'from_fund', 'to_fund')
    search_fields = ('description',)
    autocomplete_fields = ('created_by',)
    raw_id_fields = ('fiscal_year_close',)  # a box, so one put back for a year reopened since is refused
    day_field = 'date'
    fieldsets = (
        (None, {'fields': ('date', 'account', 'amount', 'from_fund', 'to_fund', 'description')}),
        ("Where it came from", {'fields': ('kind', 'fiscal_year_close', 'created_by')}),
    )

    def view_on_site(self, obj):
        return '%s?fy=%s' % (reverse('finance:balances'), obj.fiscal_year)


@admin.register(FiscalYearClose)
class FiscalYearCloseAdmin(BooksAdmin):
    """
    The record of each closed year. Nothing is added or edited here: closing and
    reopening happen on the balance page, which makes and takes back the year-end
    transfers with it, so a superuser deleting one here reopens the year too. A
    reopened year's close, snapshot and all, stays in the history.
    """
    list_display = ('fiscal_year', 'closed_on', 'closed_by', 'notes')
    list_select_related = ('closed_by',)
    readonly_fields = ('fiscal_year', 'closed_on', 'closed_by', 'snapshot', 'notes')

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def delete_view(self, request, object_id, extra_context=None):
        if request.method == 'GET':
            messages.warning(request, "This reopens the year and takes back its year-end transfers, as Reopen on the "
                                      "Balances tab does.")
        return super().delete_view(request, object_id, extra_context)

    def view_on_site(self, obj):
        return '%s?fy=%s' % (reverse('finance:balances'), obj.fiscal_year)

    def has_add_permission(self, request):
        """ Only the close page creates these. """
        return False


# Bills came from the events app, registered there with the default admin. They
# keep their history now, so the admin shows it. Each event's own admin page
# lists its bills too.
class BillAdmin(SeesAllOfAnEvent, SuperuserRepairs, BooksAdmin):
    """
    What the two kinds of bill share here. They are made, sent and marked paid
    on the Billing pages, which make finance's checks; a superuser can still
    repair one.
    """
    date_hierarchy = 'date_billed'
    list_filter = (('sent_on', admin.EmptyFieldListFilter), ('date_paid', admin.EmptyFieldListFilter), 'date_billed')
    readonly_fields = ('isd_entered_by',)
    CHARGED = ("Charged in Workday", {'fields': ('worktag_charged', 'fund_charged', 'worktag_entered_on', 'isd_number',
                                                 'isd_amount', 'isd_entered_on', 'isd_entered_by')})
    SENT = ("Sent and paid", {'fields': ('sent_on', 'sent_note', 'date_paid', 'paid_note')})

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change and form.changed_data and (form.initial.get('sent_on') or form.initial.get('date_paid')):
            messages.warning(request, "This bill had been %s already. The copy the client has doesn't change." % (
                'paid' if form.initial.get('date_paid') else 'sent'))


@admin.register(Billing)
class BillingAdmin(BillAdmin):
    """ Bills for one event. """
    list_display = ('event', 'amount', 'date_billed', 'sent_on', 'date_paid', 'worktag_charged', 'isd_number')
    list_select_related = ('event',)
    search_fields = ('event__event_name', 'worktag_charged', 'isd_number')
    autocomplete_fields = ('event',)
    fieldsets = ((None, {'fields': ('event', 'amount', 'date_billed')}), BillAdmin.SENT, BillAdmin.CHARGED)

    def view_on_site(self, obj):
        return bill_page(obj)


class MultiBillingChargeInline(admin.TabularInline):
    """ A multi-bill's own charges, to read: changing one works the bill's total out again, which its page does. """
    model = MultiBillingCharge
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(MultiBilling)
class MultiBillingAdmin(BillAdmin):
    """ Bills for several events, with their charges. """
    list_display = ('display_name', 'org', 'amount', 'date_billed', 'sent_on', 'date_paid', 'worktag_charged',
                    'isd_number')
    list_select_related = ('org',)
    search_fields = ('name', 'description', 'org__name', 'events__event_name', 'worktag_charged', 'isd_number')
    autocomplete_fields = ('org', 'events')
    inlines = (MultiBillingChargeInline,)
    goes_back_with = ('charges',)
    fieldsets = ((None, {'fields': ('name', 'description', 'org', 'events', 'attach_event_invoices', 'amount',
                                    'date_billed')}), BillAdmin.SENT, BillAdmin.CHARGED)

    def get_queryset(self, request):
        """ With each bill's events, which name a bill that has no name of its own. """
        return super().get_queryset(request).prefetch_related(
            models.Prefetch('events', BaseEvent.objects.non_polymorphic()))

    def go_back(self, request, version):
        """ The bill's total is of the charges it had then, so one added since goes. """
        then = [row.object_id for row in self.own_rows(version) if row._model is MultiBillingCharge]
        MultiBillingCharge.objects.filter(multibilling_id=version.object_id).exclude(pk__in=then).delete()
        super().go_back(request, version)

    def view_on_site(self, obj):
        return reverse('finance:multibill-detail', args=[obj.pk])


@admin.register(RuleOverride)
class RuleOverrideAdmin(ReadOnlyAdmin):
    """
    Every check someone saved past (finance.checks). Read-only: an override is
    made by saving anyway on a finance page, and a later save that no longer
    breaks the rule clears it.
    """
    list_display = ('created_on', 'rule', 'content_type', 'object_id', 'reason', 'created_by',
                    'cleared_on')
    list_select_related = ('content_type', 'created_by')
    list_filter = ('rule', ('cleared_on', admin.EmptyFieldListFilter), 'created_on')
    search_fields = ('reason', 'message')
    readonly_fields = ('content_type', 'object_id', 'rule', 'message', 'fingerprint', 'reason',
                       'created_by', 'created_on', 'cleared_on')


@admin.register(BooksTransfer)
class BooksTransferAdmin(ReadOnlyAdmin):
    """
    The log of books file exports and imports, and the pages that do both (``finance/books/``).

    Read-only: a row is written by an export or an import. Both need ``finance.transfer_books`` and
    ``finance.view_subledger``, which the Officer group holds; an import also needs a superuser.
    """
    TRANSFER = ('finance.view_subledger', 'finance.transfer_books')
    list_display = ('at', 'direction', 'file_name', 'by', 'with_files', 'format_version', 'release')
    list_filter = ('direction', 'at')
    list_select_related = ('by',)
    search_fields = ('file_name',)
    readonly_fields = ('direction', 'by', 'at', 'file_name', 'sha256', 'format_version', 'release', 'with_files',
                       'counts', 'report', 'decisions')
    change_list_template = 'finance/books/change_list.html'

    def has_view_permission(self, request, obj=None):
        return request.user.has_perms(self.TRANSFER) or super().has_view_permission(request, obj)

    def has_module_permission(self, request):
        return request.user.has_perms(self.TRANSFER) or super().has_module_permission(request)

    def get_urls(self):
        return [path('export/', self.admin_site.admin_view(self.export_view), name='finance_bookstransfer_export'),
                path('import/', self.admin_site.admin_view(self.import_view), name='finance_bookstransfer_import')] \
            + super().get_urls()

    def export_view(self, request):
        """
        Ask whether to put the receipts and the history in, then send the books file. Only someone who may see
        receipts can put them in.
        """
        if not request.user.has_perms(self.TRANSFER):
            raise PermissionDenied
        may_have_files = request.user.has_perm('finance.view_subledger_receipts')
        if request.method == 'POST':
            from finance.books.export import file_name, write_books
            out = tempfile.TemporaryFile()
            name = file_name()
            write_books(out, by=request.user, with_files=may_have_files and bool(request.POST.get('with_files')),
                        name=name, with_history=bool(request.POST.get('with_history')))
            return FileResponse(out, as_attachment=True, filename=name, content_type='application/zip')
        return TemplateResponse(request, 'finance/books/export.html', {
            **self.admin_site.each_context(request), 'opts': self.model._meta, 'title': "Export the books",
            'may_have_files': may_have_files})

    def import_view(self, request):
        """
        Upload a books file, read the check, choose what to do about anything it found, then import. The upload waits
        in private storage between the steps (``finance/books/load.py``, ``stage``), and is deleted once imported.
        """
        if not (request.user.is_superuser and request.user.has_perms(self.TRANSFER)):
            raise PermissionDenied
        from finance.books import load
        context = {**self.admin_site.each_context(request), 'opts': self.model._meta, 'title': "Import a books file",
                   'replace_words': load.REPLACE_WORDS}
        if request.method != 'POST':
            return TemplateResponse(request, 'finance/books/import.html', context)
        token, name = request.POST.get('token', ''), request.POST.get('name', '')[:200]
        if request.FILES.get('books'):
            upload = request.FILES['books']
            token, name = load.stage(upload), upload.name[:200]
        books = load.staged(token)
        if books is None:
            context['error'] = "Choose a books file to upload." if not token else \
                "That upload is no longer waiting here. Upload the file again."
            return TemplateResponse(request, 'finance/books/import.html', context)
        importing = request.POST.get('action') == 'import'
        form = BooksImportForm(request.POST if 'people' in request.POST else None, importing=importing)
        as_check = BooksImportForm(request.POST if 'people' in request.POST else None)
        options = as_check.options() if as_check.is_valid() else load.Options()
        if importing and form.is_valid():
            report, log = load.load(books, options, by=request.user, file_name=name)
            if log is not None:
                load.discard(token)
                return TemplateResponse(request, 'finance/books/imported.html', {**context, 'report': report,
                                                                                   'log': log, 'title': "Imported"})
        else:
            report = load.check(books, options)
        context.update({'report': report, 'form': form if form.is_bound else BooksImportForm(),
                        'token': token, 'name': name, 'title': "Check %s" % name})
        return TemplateResponse(request, 'finance/books/check.html', context)


class BooksImportForm(forms.Form):
    """
    The choices on the check page: what to do with people this database does not have, replacing the books, and
    taking the file's billing.
    """
    people = forms.ChoiceField(
        label="People this database does not have", initial='stop', widget=forms.RadioSelect,
        choices=(('stop', "Stop, so I can add them first"), ('blank', "Leave those rows with no one"),
                 ('credit', "Credit those rows to the username below")))
    credit_to = forms.CharField(label="Username to credit", required=False)
    replace = forms.BooleanField(label="Replace the books that are here", required=False)
    take_billing = forms.BooleanField(
        label="Take the file's billing", required=False,
        help_text="Write its bills, multi-bills, No bill needed and what billing wrote on events over the ones here. "
                  "For the move off the Treasurer's laptop, with billing stopped here.")
    confirm = forms.CharField(label="To replace them, type the words shown", required=False)

    def __init__(self, *args, importing=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.importing = importing

    def clean(self):
        from finance.books.load import REPLACE_WORDS
        data = super().clean()
        if data.get('people') == 'credit' and not data.get('credit_to'):
            self.add_error('credit_to', "Give the username to credit.")
        if self.importing and data.get('replace') and (data.get('confirm') or '').strip().lower() != REPLACE_WORDS:
            self.add_error('confirm', 'Type "%s" to replace the books.' % REPLACE_WORDS)
        return data

    def options(self):
        from finance.books.load import Options
        data = self.cleaned_data
        return Options(people=data['people'], credit_to=data.get('credit_to', ''), replace=bool(data.get('replace')),
                       take_billing=bool(data.get('take_billing')))


class KeptCopyAdmin(VersionAdmin):
    """Reports kept as they stood. They are made on a report's page. Here one can be given a note or deleted, and
    nothing else about it changes. Its figures show only to whoever may read the copy on the site."""
    list_display = ('title', 'period', 'note', 'kept_on', 'kept_by')
    list_filter = ('slug', 'kept_on')
    list_select_related = ('kept_by',)
    search_fields = ('title', 'period', 'note')
    readonly_fields = ('slug', 'title', 'period', 'address', 'filename', 'figures', 'kept_on', 'kept_by')

    def has_add_permission(self, request):
        return False

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        if obj is None or obj.may_read(request.user):
            return fields
        return [name for name in fields if name != 'figures']

    def lookup_allowed(self, lookup, value, request):
        """The list can't be narrowed by the figures."""
        return not lookup.startswith('figures') and super().lookup_allowed(lookup, value, request)


admin.site.register(KeptReport, KeptCopyAdmin)
