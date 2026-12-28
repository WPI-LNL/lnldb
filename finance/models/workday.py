"""
The bank's record: one row per line of a Workday journal export, which
nothing but the importer writes, and Workday's purchase orders and their
lines.
"""
import reversion
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Count, Q, Sum
from django.urls.base import reverse
from django.utils import timezone

from finance.models.basics import (
    MEMO_SEPARATOR,
    ZERO,
    dollars,
    fiscal_year_for,
    money,
    org_code_matches,
    summed_money,
    workday_fingerprint,
    worktag_value,
)
from finance.models.vocabularies import TransactionStatus, partition_codes, partition_worktag_keys


# ---------------------------------------------------------------------------
# Table A: the immutable bank truth
# ---------------------------------------------------------------------------

class WorkdayTransactionQuerySet(models.QuerySet):
    """
    Closes the back door in the immutability guarantee.

    ``Model.delete()`` and ``Model.save()`` are overridden below, but Django's
    queryset ``.delete()`` and ``.update()`` never call them, so without this
    a single ``objects.filter(...).update(...)`` could silently rewrite the
    bank's record of events.
    """
    def delete(self):
        """ Refuse. :meth:`hard_delete` is the deliberate way to do this. """
        raise ValidationError(
            "WorkdayTransaction rows are immutable. To undo a bad import, use “Remove this "
            "line” on the line's page (finance.corrections), or .hard_delete().")

    def update(self, **kwargs):
        """ Refuse: a bulk update would bypass every guard on the model. """
        raise ValidationError(
            "WorkdayTransaction rows are immutable. Correct the record in Workday and "
            "re-import, or adjust its entries instead.")

    def hard_delete(self):
        """
        Delete the lines, and their entries with them. The deliberate way to
        take out a line imported by mistake;
        :func:`finance.corrections.remove_workday_line` uses it and records why.
        """
        return super().delete()

    def with_allocation(self):
        """
        Annotate the reconciliation state in SQL.

        Without this, asking each row whether it is reconciled costs three
        queries apiece (an aggregate and two counts), because aggregates
        ignore ``prefetch_related``. On a few hundred bank lines that alone was
        several hundred queries per dashboard render.
        """
        return self.annotate(
            _allocated=summed_money('slices__amount'),
            _slice_count=Count('slices'),
            _pending_count=Count('slices', filter=Q(slices__status=TransactionStatus.PENDING)),
        )

    def unreconciled(self):
        """
        Bank lines that still need a human: no slices at all, slices that don't
        add up to the bank amount, or slices left Pending.
        """
        return self.with_allocation().exclude(
            Q(_slice_count__gt=0) & Q(_pending_count=0) & Q(_allocated=models.F('net_amount')))

    def reconciled(self):
        """ The exact complement of :meth:`unreconciled`: done, and balanced. """
        return self.with_allocation().filter(
            Q(_slice_count__gt=0) & Q(_pending_count=0) & Q(_allocated=models.F('net_amount')))


WorkdayTransactionManager = models.Manager.from_queryset(WorkdayTransactionQuerySet)


class AccountLine:
    """
    Which account a line from Workday belongs to, read off its worktags.

    Shared by a journal line and a purchase order line, which both carry the
    org code in the same worktag, so a PO line starts on the same side with the
    same fund as the journal line it will become. Needs ``worktag()``.
    """

    @property
    def partition_worktag(self):
        """
        The org code Workday assigned, e.g. ``226-AG Lens & Light Club``.

        Which worktag holds it is configured per :class:`PartitionCode`, so a
        deployment that files these somewhere other than Student Organization
        needs no code change.
        """
        for worktag in partition_worktag_keys():
            value = self.worktag(worktag)
            if value:
                return value
        return ''

    @property
    def matched_partition_code(self):
        """
        The :class:`PartitionCode` row this line falls under, if any.

        Which account the money came out of. It decides where a slice of this
        line starts, and nothing more; see :class:`PartitionCode` for why it
        is not a lock.
        """
        for entry in partition_codes():
            if org_code_matches(self.worktag(entry['worktag']), entry['code']):
                return entry
        return None

    @property
    def default_partition(self):
        """ ``'projection'``, ``'event'``, or ``None`` when the code says nothing. """
        match = self.matched_partition_code
        if match is None:
            return None
        return 'projection' if match['is_projection'] else 'event'

    @property
    def defaults_to_projection(self):
        """
        Whether this line starts life on the Projection side.

        A starting position only: the org code the money left says where it
        probably belongs, and the Treasurer has the final say.
        """
        match = self.matched_partition_code
        return bool(match and match['is_projection'])

    @property
    def crossing_requires_reason(self):
        """
        Whether filing this line on the other side has to be justified.

        True for the account SGA funds for Projection directly: money leaving
        that side is the direction that would breach the isolation rule.
        """
        match = self.matched_partition_code
        return bool(match and match.get('crossing_requires_reason'))

    @property
    def partition_code_label(self):
        """ The org code itself, for messages and badges. """
        match = self.matched_partition_code
        return match['code'] if match else ''


class WorkdayTransaction(AccountLine, models.Model):
    """
    A single line from a Workday journal export. Written *only* by the
    importer and read-only forever after; this is the bank's version of
    events, and the subledger is not allowed to rewrite history.

    Mutable interpretation lives on :class:`ParsedTransaction`.
    """
    icon = 'bank'

    operational_transaction = models.CharField(
        max_length=128, blank=True, db_index=True, verbose_name="Operational Transaction",
        help_text="Workday's reference for the document this line belongs to. One invoice "
                  "covers many lines, and journal entries carry none at all, so this is a "
                  "grouping label, not an identifier.")
    accounting_date = models.DateField(db_index=True)
    net_amount = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Net amount",
        help_text="Workday 'Credit Minus Debit'. Positive = revenue, negative = expense.")

    supplier = models.CharField(max_length=255, blank=True)
    employee = models.CharField(max_length=255, blank=True)
    memo = models.TextField(blank=True, help_text="Journal Line Memo + Header Memo, concatenated")

    worktags_json = models.JSONField(
        default=dict, blank=True, verbose_name="Workday worktags",
        help_text='The other Workday columns (fund, cost center, ledger account, spend category, program...), kept '
                  'as exported for suggestions and checks.')

    # -- identity -----------------------------------------------------------
    # See workday_fingerprint() for what goes into the hash, and
    # finance.importers for how the ordinal is assigned.
    row_fingerprint = models.CharField(
        max_length=64, blank=True, db_index=True, editable=False,
        verbose_name="Row fingerprint",
        help_text="Content hash of the exported line: date, amount, payee, memo and worktags")
    fingerprint_ordinal = models.PositiveIntegerField(
        default=1, editable=False, verbose_name="Occurrence",
        help_text="Which occurrence of an otherwise identical line this is. Two separate "
                  "charges that Workday exports identically are occurrence 1 and 2.")

    # Import provenance
    imported_on = models.DateTimeField(auto_now_add=True)
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                    null=True, blank=True, related_name='workday_imports')
    source_file = models.CharField(max_length=255, blank=True)

    objects = WorkdayTransactionManager()

    class Meta:
        ordering = ('-accounting_date', '-pk')
        verbose_name = "Workday transaction"
        permissions = (
            ('import_workdaytransaction', 'Import Workday CSV exports'),
        )
        constraints = (
            # The duplicate guard, at the level that actually holds: a given
            # line may exist as occurrence 1, 2, 3... but each occurrence only
            # once, so re-uploading a file cannot double the ledger even if two
            # people upload it at the same moment.
            models.UniqueConstraint(
                fields=('row_fingerprint', 'fingerprint_ordinal'),
                name='finance_workday_line_occurrence_once'),
        )

    def __str__(self):
        return "%s – %s (%s)" % (self.reference, self.description, self.net_amount)

    def get_absolute_url(self):
        """ The detail page for this bank line and its slices. """
        return reverse('finance:txn-detail', args=[self.pk])

    # -- identity -----------------------------------------------------------
    def compute_fingerprint(self):
        """
        The content hash that decides whether this row is already in the ledger.

        Derived from the fields Workday itself fills in, never from anything
        LNL adds afterwards, so re-importing an overlapping export recognizes
        rows it has already seen. See :func:`workday_fingerprint`.
        """
        return workday_fingerprint(
            self.accounting_date, self.net_amount, self.operational_transaction,
            self.supplier, self.employee, self.memo, self.worktags_json)

    def assign_identity(self, ordinal=None):
        """
        Fill in the fingerprint, and the occurrence number if not supplied.

        The importer works out ordinals for a whole file at once, because it
        alone can tell "this file lists the charge twice" from "this file is a
        re-upload". A one-off insert (the admin, a test, a shell) has no such
        context, so it takes the next free occurrence.

        "Next free" is one past the highest occurrence on file, not one past
        the count of them: after a ``hard_delete()`` of anything but the last
        copy those two disagree, and counting would hand back a number a
        surviving row already holds.
        """
        self.row_fingerprint = self.compute_fingerprint()
        if ordinal is not None:
            self.fingerprint_ordinal = ordinal
        else:
            highest = WorkdayTransaction.objects.filter(
                row_fingerprint=self.row_fingerprint).aggregate(
                    top=models.Max('fingerprint_ordinal'))['top']
            self.fingerprint_ordinal = (highest or 0) + 1
        return self

    # -- immutability -------------------------------------------------------
    def save(self, *args, **kwargs):
        """ Allow the initial insert; refuse every subsequent write. """
        if self.pk is not None and not kwargs.pop('_allow_update', False):
            raise ValidationError(
                "WorkdayTransaction rows are immutable. Correct the record in Workday and "
                "re-import, or adjust its entries instead.")
        if not self.row_fingerprint:
            self.assign_identity()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """ Refuse. Delete the slices instead, or use the queryset escape hatch. """
        raise ValidationError(
            "WorkdayTransaction rows are immutable and cannot be deleted. Delete its "
            "entries if you need to settle it again, or use “Remove this line” on its page "
            "if it was imported by mistake.")

    # -- convenience --------------------------------------------------------
    @property
    def description(self):
        """
        The best short label this row can offer.

        Who was paid, failing that the start of the memo, failing that an
        honest admission: a Workday line is not guaranteed to carry either.
        """
        return self.payee or (self.memo[:60] if self.memo else "(no description)")

    @property
    def document_type(self):
        """
        What kind of Workday document this line came off.

        The Operational Transaction reads "Internal Service Delivery:
        25000001-ISD" or "Expense Report: 25085678-EXP", so the part before the
        colon names the document. Journal entry lines have no Operational
        Transaction at all and are identified by having a journal instead.
        """
        reference = (self.operational_transaction or '').strip()
        if ':' in reference:
            return reference.split(':', 1)[0].strip()
        if reference:
            return reference
        return "Journal Entry" if self.journal_reference else ''

    @property
    def payee(self):
        """
        Who the money went to or came from, as far as the export says.

        Internal Service Deliveries (LNL billing a department, catering,
        campus shipping) carry neither a Supplier nor an Employee, because
        both sides are WPI. Falling through to "(no payee)" told the Treasurer
        nothing; naming the document type at least says what kind of movement
        it is, and the memo carries the rest.
        """
        named = self.supplier or self.employee
        if named:
            return named
        return self.document_type or ''

    @property
    def fiscal_year(self):
        """ The fiscal year Workday posted this line in. """
        return fiscal_year_for(self.accounting_date)

    @property
    def is_revenue(self):
        """ Money in. The sign is the bank's, and is not ours to argue with. """
        return self.net_amount > 0

    def worktag(self, key, default=''):
        """ Case/format tolerant lookup into ``worktags_json``. """
        return worktag_value(self.worktags_json, key, default)

    @property
    def journal_reference(self):
        """
        The journal's own number, e.g. ``25099012-JE``.

        Workday exports the journal as a sentence: "25099012-JE - Worcester
        Polytechnic Institute - WPI - 08/31/2025", and only the first field
        identifies anything.
        """
        journal = self.worktag('journal')
        return journal.split(' - ')[0].strip() if journal else ''

    @property
    def reference(self):
        """
        What to call this line on screen.

        Journal entry lines carry no Operational Transaction at all, so falling
        back to the journal number keeps every row nameable.
        """
        return self.operational_transaction or self.journal_reference or "(no reference)"

    @property
    def ledger_account(self):
        """ Workday's GL account, e.g. ``71100:Supplies``. """
        return self.worktag('ledger_account')

    @property
    def journal_line_memo(self):
        """
        The CSV's Journal Line Memo on its own.

        Newer imports keep it as its own worktag. Rows imported before that
        only have the concatenated ``memo``, so fall back to the part before
        the separator that :func:`finance.importers.build_memo` joins on.
        """
        stored = self.worktag('journal_line_memo')
        if stored:
            return stored
        return (self.memo or '').split(MEMO_SEPARATOR)[0].strip()

    # -- reconciliation -----------------------------------------------------
    # Each of these prefers the annotation left by ``with_allocation()`` and
    # falls back to its own query, so a single object still behaves correctly
    # while a listing costs one query for the whole page.
    @property
    def allocated_amount(self):
        """ How much of this line has been written up as ledger entries. """
        cached = getattr(self, '_allocated', None)
        if cached is not None:
            return money(cached)
        return money(self.slices.aggregate(t=Sum('amount'))['t'])

    @property
    def unallocated_amount(self):
        """ What's left to carve up. Zero means the line is ready to settle. """
        return money(self.net_amount) - self.allocated_amount

    @property
    def is_fully_allocated(self):
        """ Whether the slices account for the line to the cent. """
        return self.unallocated_amount == ZERO

    @property
    def slice_count(self):
        """ How many ledger entries have been written against this line. """
        cached = getattr(self, '_slice_count', None)
        if cached is not None:
            return cached
        return self.slices.count()

    @property
    def pending_slice_count(self):
        """ How many of those entries are not settled yet. """
        cached = getattr(self, '_pending_count', None)
        if cached is not None:
            return cached
        return self.slices.exclude(status=TransactionStatus.SETTLED).count()

    @property
    def is_reconciled(self):
        """
        Whether this line is finished with.

        All three conditions are required: something was written against it,
        nothing is still pending, and the amounts balance exactly.
        """
        return (self.slice_count > 0
                and self.pending_slice_count == 0
                and self.is_fully_allocated)

    @property
    def is_split(self):
        """ Whether this one charge was carved up into several entries. """
        return self.slice_count > 1

    @transaction.atomic
    def settle(self):
        """ Mark every slice settled. Refuses unless the split balances exactly. """
        if not self.slices.exists():
            raise ValidationError("Cannot settle a line with no entries.")
        if not self.is_fully_allocated:
            raise ValidationError(
                "Cannot settle: the entries add up to %s but the line is %s (%s left to settle). "
                "Put the difference on an entry of its own, such as Adjustments."
                % (dollars(self.allocated_amount), dollars(self.net_amount), dollars(self.unallocated_amount)))
        self.slices.update(status=TransactionStatus.SETTLED)
        # update() skips save(), so django-reversion doesn't see it, and whoever
        # edited an entry next would be shown settling it. Each entry goes into
        # the revision already open (the request's, which wrote it when the queue
        # has just settled it) or into one of its own outside a request.
        with reversion.create_revision():
            if not reversion.get_comment():
                reversion.set_comment("Settled")
            for entry in self.slices.all():
                reversion.add_to_revision(entry)


# ---------------------------------------------------------------------------
# Purchase orders
#
# Workday's Purchase Order Status report, one row per PO line, kept as Workday
# last showed it. Unlike a journal line this is a status report: it changes
# between exports (a line is invoiced, the PO closes), so each upload updates it
# in place and django-reversion keeps what it said before. No money lives here.
# The encumbrances made from it are ordinary encumbrance lines, which point back
# at their PO line. See finance.purchase_orders.
# ---------------------------------------------------------------------------

#: PO statuses after which nothing more will be charged, in lower case.
PO_FINISHED_STATUSES = ('closed', 'canceled', 'cancelled')


@reversion.register()
class PurchaseOrder(models.Model):
    """ One Workday purchase order, as the last upload of the report showed it. """
    icon = 'cart'

    number = models.CharField(max_length=32, unique=True, help_text="Workday's number, e.g. 26100578-PO.")
    supplier = models.CharField(max_length=255, blank=True)
    requester = models.CharField(max_length=255, blank=True)
    document_date = models.DateField(null=True, blank=True,
                                     help_text="The day the PO was raised: when the money was committed.")
    status = models.CharField(max_length=32, blank=True, help_text="Workday's PO Status: Issued, Closed…")
    total = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                verbose_name="Total PO amount")

    first_seen_on = models.DateTimeField(auto_now_add=True)
    last_seen_on = models.DateTimeField(null=True, blank=True,
                                        help_text="The last upload of the report that listed it.")
    last_seen_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                     blank=True, related_name='+')
    source_file = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ('-document_date', '-number')
        verbose_name = "purchase order"

    def __str__(self):
        return "%s %s" % (self.supplier, self.number) if self.supplier else self.number

    @property
    def is_finished(self):
        """ Whether Workday has closed or canceled it, so nothing more will be charged. """
        return (self.status or '').strip().lower() in PO_FINISHED_STATUSES

    @property
    def encumbrance_name(self):
        """ What the encumbrance made for this PO is called: supplier, then number. """
        return str(self)[:255]


@reversion.register()
class PurchaseOrderLine(AccountLine, models.Model):
    """
    One line of a purchase order, as the last upload showed it.

    It also reads like a Workday journal line to :func:`finance.suggestions.suggest_all`
    (memo, supplier, worktags, date and amount) because it is the line that
    will arrive in the journal later, with the same memo. So the encumbrance
    made from it is filled in by exactly the rules the queue uses.
    """
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name='lines')
    line_number = models.PositiveIntegerField()
    item = models.TextField(blank=True, verbose_name="Item description")
    memo = models.TextField(blank=True, verbose_name="Line memo")
    workday_spend_category = models.CharField(max_length=128, blank=True)

    extended = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                   verbose_name="Extended amount", help_text="The goods.")
    freight = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                  help_text="This line's share of the PO's freight, by size.")
    tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    other = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name="Other charges")
    obligation = models.DecimalField(
        max_digits=12, decimal_places=2, default=0, verbose_name="Obligation amount",
        help_text="Goods, freight, tax and other charges: what Workday will charge for the line.")
    invoiced = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                   verbose_name="Invoiced PO amount")
    workday_remaining = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                            verbose_name="Obligation amount remaining")
    last_obligation = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        help_text="The obligation amount the upload before the last one showed, to tell a changed line.")

    receipt_status = models.CharField(max_length=64, blank=True)
    payment_status = models.CharField(max_length=64, blank=True)
    invoices = models.JSONField(
        default=list, blank=True,
        help_text='Every supplier invoice on the line: [{"kind", "number", "amount"}].')
    worktags = models.JSONField(default=dict, blank=True,
                                help_text="The Worktags column (Tracking, Student Organization…), verbatim.")

    class Meta:
        ordering = ('purchase_order', 'line_number')
        verbose_name = "purchase order line"
        constraints = (
            models.UniqueConstraint(fields=('purchase_order', 'line_number'),
                                    name='finance_po_line_once'),
        )

    def __str__(self):
        return self.reference

    @property
    def reference(self):
        """ ``26100578-PO · line 2`` """
        return "%s · line %s" % (self.purchase_order.number, self.line_number)

    @property
    def extras(self):
        """ Freight, tax and other charges together: what the line costs beyond its goods. """
        return money(self.freight) + money(self.tax) + money(self.other)

    # -- what a Workday journal line shows the suggestion engine ------------
    employee = ''
    ledger_account = ''
    document_type = 'Purchase Order'

    @property
    def net_amount(self):
        """ What the line will cost, as money out. """
        return -money(self.obligation)

    @property
    def accounting_date(self):
        return self.purchase_order.document_date or timezone.localdate()

    @property
    def journal_line_memo(self):
        """ The journal line the charge arrives as carries this same memo. """
        return self.memo

    @property
    def supplier(self):
        return self.purchase_order.supplier

    @property
    def payee(self):
        return self.supplier

    @property
    def description(self):
        return self.supplier or self.memo[:60]

    @property
    def operational_transaction(self):
        return "Purchase Order: %s" % self.purchase_order.number

    @property
    def worktags_json(self):
        """ The worktags, with Workday's spend category and the memo, as a journal line keeps them. """
        tags = dict(self.worktags or {})
        if self.workday_spend_category:
            tags['spend_category'] = self.workday_spend_category
        if self.memo:
            tags['journal_line_memo'] = self.memo
        return tags

    def worktag(self, key, default=''):
        return worktag_value(self.worktags_json, key, default)
