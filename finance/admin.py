"""
Admin registrations for the finance app.

The admin is the Treasurer's back door, not a second ledger. Day-to-day work
happens on the finance pages; what lives here is the stuff those pages
deliberately do not expose: the settings, the editable vocabularies, the
suggestion rules, the importer's column aliases, and read-only access to the
raw bank rows for when something needs to be looked at rather than changed.
The tables the pages do write (entries, funding requests, balances, transfers)
are here too, for looking things up and for the rare repair the pages do not
offer. The books file is exported and imported from here as well
(:class:`BooksTransferAdmin`).
"""
import tempfile

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import models
from django.db.models import Count
from django.http import FileResponse
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.decorators import method_decorator
from django.forms.models import BaseInlineFormSet
from django.utils.html import format_html
from mptt.admin import MPTTModelAdmin

from events.admin import SeesAllOfAnEvent
from finance.importers import COLUMN_ALIASES
from finance.locks import locks_books
from finance.models import (BalanceCheckpoint, Billing, BooksTransfer, BudgetCategory, ColumnAlias, FinanceSettings,
                            FiscalYearClose, FRLineItem, FundingRequest, FundSource, FundTransfer,
                            ParsedTransaction, PartitionCode, ProjectTag, RevenueSource,
                            RuleOverride, ServiceColor, SpendCategory, SuggestionRule, WorkdayTransaction,
                            check_request_ids)
from helpers.admin import VersionAdmin, cannot_open


# ---------------------------------------------------------------------------
# Editable vocabularies
#
# These are the tables a Treasurer is expected to maintain.
# ---------------------------------------------------------------------------

class VocabularyAdmin(admin.ModelAdmin):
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
    list_display = ('name', 'slug', 'account', 'behaviour', 'workday_fund_codes',
                    'draws_on', 'is_default', 'sort_order', 'is_active',
                    'in_use')
    list_select_related = ('account',)
    fields = ('name', 'slug', 'description', 'account', 'behaviour', 'workday_fund_codes',
              'workday_tracking_values', 'draws_on', 'is_default',
              'sort_order', 'is_active')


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


@admin.register(SuggestionRule)
class SuggestionRuleAdmin(admin.ModelAdmin):
    """
    The pattern table behind the queue's suggestions.

    Rules are data rather than code precisely so a Treasurer can teach the
    queue about a new vendor or account without a deploy. Editing ``priority``
    from the list is the usual way to settle a rule that fires too eagerly.
    """
    list_display = ('pattern', 'match_field', 'match_mode', 'fills_in', 'spend_category',
                    'priority', 'is_active')
    list_editable = ('priority', 'is_active')
    list_filter = ('match_field', 'match_mode', 'confidence', 'is_active', 'spend_category')
    search_fields = ('pattern', 'notes')
    list_select_related = ('spend_category',)

    @admin.display(description="Fills the form in", boolean=True)
    def fills_in(self, obj):
        """ Whether a match is treated as evidence or only offered as a chip. """
        return obj.is_lookup


@admin.register(PartitionCode)
class PartitionCodeAdmin(admin.ModelAdmin):
    """
    The account codes that say which side, Event Production or Projection, a
    Workday line starts on. A starting position, not a lock: see
    :class:`~finance.models.PartitionCode`.
    """
    list_display = ('code', 'partition', 'worktag')
    list_filter = ('is_projection',)
    search_fields = ('code', 'notes')

    @admin.display(description="Starts money on", boolean=False)
    def partition(self, obj):
        """ Spell out which side of the partition this code starts money on. """
        return 'Projection' if obj.is_projection else 'Event Production'


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------

class BooksAdmin(VersionAdmin):
    """ The admin for records that figures are worked out from: a change here waits its turn, as on the finance pages. """
    changeform_view = method_decorator(locks_books)(VersionAdmin.changeform_view)
    changelist_view = method_decorator(locks_books)(VersionAdmin.changelist_view)
    delete_view = method_decorator(locks_books)(VersionAdmin.delete_view)
    # Going back to an old version writes it before the form is saved, so these can't leave it to changeform_view.
    revision_view = method_decorator(locks_books)(VersionAdmin.revision_view)
    recover_view = method_decorator(locks_books)(VersionAdmin.recover_view)


@admin.register(WorkdayTransaction)
class WorkdayTransactionAdmin(admin.ModelAdmin):
    """
    Read-only by design. These rows are the bank's record; the model itself
    refuses updates and deletes, so the admin reflects that rather than
    offering buttons that will raise.
    """
    list_display = ('operational_transaction', 'accounting_date', 'net_amount', 'payee',
                    'ledger_account', 'defaults_to_projection')
    list_filter = ('accounting_date',)
    search_fields = ('operational_transaction', 'supplier', 'employee', 'memo')
    date_hierarchy = 'accounting_date'
    readonly_fields = [f.name for f in WorkdayTransaction._meta.fields]

    def has_add_permission(self, request):
        """ Never: rows arrive only via the importer. """
        return False

    def has_change_permission(self, request, obj=None):
        """ Never: the bank's record is not ours to edit. """
        return False

    def has_delete_permission(self, request, obj=None):
        """ Never: the model itself raises on delete. """
        return False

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
class ProjectTagAdmin(MPTTModelAdmin, VersionAdmin):
    """
    The project tag forest.

    ``MPTTModelAdmin`` comes first so the changelist renders the tree indented;
    ``VersionAdmin`` behind it keeps the history of every reparent.
    """
    list_display = ('name', 'parent', 'is_projection', 'archived')
    list_filter = ('is_projection', 'archived')
    search_fields = ('name',)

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

    ``raw_id_fields`` rather than dropdowns on five of the FKs: each points at a
    table that only grows (bank lines, events, multi-bills, entries, people) and a
    ``<select>`` over all of them would make the page slow to the point of
    timing out.
    """
    list_display = ('__str__', 'effective_date', 'amount', 'status', 'is_projection',
                    'lnl_spend_category', 'project_tag')
    list_filter = ('status', 'is_projection', 'fund_source', 'lnl_spend_category')
    search_fields = ('description', 'audit_explanation',
                     'parent_transaction__operational_transaction')
    raw_id_fields = ('parent_transaction', 'linked_event', 'linked_multibill', 'refund_of', 'created_by')
    list_select_related = ('lnl_spend_category', 'project_tag')
    date_hierarchy = 'effective_date'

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

    def get_exclude(self, request, obj=None):
        """A receipt, its name included, is for whoever may view receipts."""
        return () if request.user.has_perm('finance.view_subledger_receipts') else ('receipt_file',)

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
class FinanceSettingsAdmin(admin.ModelAdmin):
    """
    One row, so the changelist goes straight to it. Nothing can delete it, and
    adding is offered only while it is missing.
    """

    def has_add_permission(self, request):
        """ Only while the singleton row does not exist yet. """
        return not FinanceSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        """ Never: half the app reads these values on every request. """
        return False

    def changelist_view(self, request, extra_context=None):
        """ Skip the one-row list and open the settings form directly. """
        from django.shortcuts import redirect
        from django.urls import reverse
        settings_row = FinanceSettings.load()
        return redirect(reverse('admin:finance_financesettings_change',
                                args=[settings_row.pk]))


@admin.register(ServiceColor)
class ServiceColorAdmin(admin.ModelAdmin):
    """
    Chart colors for the events app's service categories.

    A category with no row here falls back to the shared ramp, so this table
    only needs the services worth pinning to a recognizable color.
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
class ColumnAliasAdmin(admin.ModelAdmin):
    """
    Maps a Workday column heading onto the field the importer reads it into.

    This is the escape hatch for the day Workday renames a column: add the new
    heading here and the next upload parses without a deploy.
    """
    list_display = ('alias', 'canonical', 'notes')
    search_fields = ('alias', 'canonical')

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
    raw_id_fields = ('entered_by',)


@admin.register(FundTransfer)
class FundTransferAdmin(BooksAdmin):
    """ Money moved between funds inside one account. """
    list_display = ('date', 'account', 'from_fund', 'to_fund', 'amount', 'kind', 'description')
    list_filter = ('kind', 'account', 'from_fund', 'to_fund')
    date_hierarchy = 'date'
    list_select_related = ('account', 'from_fund', 'to_fund')
    raw_id_fields = ('created_by', 'fiscal_year_close')


@admin.register(FiscalYearClose)
class FiscalYearCloseAdmin(BooksAdmin):
    """
    The record of each closed year. Nothing is added or edited here: closing and
    reopening happen on the balance page, which makes and takes back the year-end
    transfers with it. Deleting one here reopens the year too, since its transfers
    go with it. A reopened year's close, snapshot and all, stays in the history.
    """
    list_display = ('fiscal_year', 'closed_on', 'closed_by')
    readonly_fields = ('fiscal_year', 'closed_on', 'closed_by', 'snapshot', 'notes')

    def has_add_permission(self, request):
        """ Only the close page creates these. """
        return False


# Bills came from the events app, registered there with the default admin. They
# keep their history now, so the admin shows it. Each event's own admin page
# lists its bills too.
@admin.register(Billing)
class BillingAdmin(SeesAllOfAnEvent, BooksAdmin):
    """ Bills for one event. The event is typed as a number, since a dropdown would list every event there is. """
    list_select_related = ('event',)
    raw_id_fields = ('event',)


@admin.register(RuleOverride)
class RuleOverrideAdmin(admin.ModelAdmin):
    """
    Every check someone saved past (finance.checks). Read-only: an override is
    made by saving anyway on a finance page, and a later save that no longer
    breaks the rule clears it.
    """
    list_display = ('created_on', 'rule', 'content_type', 'object_id', 'reason', 'created_by',
                    'cleared_on')
    list_select_related = ('content_type', 'created_by')
    list_filter = ('rule',)
    search_fields = ('reason', 'message')
    readonly_fields = ('content_type', 'object_id', 'rule', 'message', 'fingerprint', 'reason',
                       'created_by', 'created_on', 'cleared_on')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BooksTransfer)
class BooksTransferAdmin(admin.ModelAdmin):
    """
    The log of books file exports and imports, and the pages that do both (``finance/books/``).

    Read-only: a row is written by an export or an import. Both need ``finance.transfer_books`` and
    ``finance.view_subledger``, which the Officer group holds; an import also needs a superuser.
    """
    TRANSFER = ('finance.view_subledger', 'finance.transfer_books')
    list_display = ('at', 'direction', 'file_name', 'by', 'with_files', 'format_version', 'release')
    list_filter = ('direction',)
    readonly_fields = ('direction', 'by', 'at', 'file_name', 'sha256', 'format_version', 'release', 'with_files',
                       'counts', 'report', 'decisions')
    change_list_template = 'finance/books/change_list.html'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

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
