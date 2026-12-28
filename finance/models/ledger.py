"""
LNL's own account of the money: receipts, encumbrances, and the entries
(``ParsedTransaction``) that settle each Workday line.
"""
import os

import reversion
from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation, ValidationError
from django.db import models
from django.db.models import Q, Sum
from django.urls.base import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import get_valid_filename

from data.storage import PrivateFieldFile, PrivateFileField
from finance.checks import check, note_override
from finance.models.basics import ZERO, dollars, fiscal_year_bounds, fiscal_year_for, money
from finance.models.funding import FRLineItem, FundingRequest
from finance.models.projects import ProjectTag
from finance.models.vocabularies import (
    ClientType,
    FundSource,
    RevenueSource,
    SpendCategory,
    TransactionStatus,
    _services_of,
    client_type_for,
    client_type_for_multibill,
    line_charge_problem,
)
from finance.models.workday import PurchaseOrder, PurchaseOrderLine, WorkdayTransaction


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

class ReceiptFieldFile(PrivateFieldFile):
    """
    A receipt's address is the receipt page (``finance:receipt``), which checks
    who may view it, never the file's own place in the media folder,
    which the web server would hand to anyone who has it. Every link to a
    receipt, the one above the upload box included, goes through ``url``.
    """

    @property
    def url(self):
        self._require_file()
        if self.instance.pk is None:
            return ''
        return reverse('finance:receipt', args=[self.instance.receipt_kind, self.instance.pk])


#: The largest receipt taken. A scan of a long invoice is a few megabytes.
RECEIPT_MAX_BYTES = 25 * 1024 * 1024
#: Web pages and scripts, which a browser runs where it finds them. A receipt that is one is saved as a PDF first.
RECEIPT_REFUSED_EXTENSIONS = ('.html', '.htm', '.xhtml', '.shtml', '.svg', '.svgz', '.xml', '.js', '.mjs')


def is_web_page(name):
    """
    Whether a file kept under this name would be a web page or a script. The
    file store tidies a name first (``get_valid_filename``), so the tidied one
    is looked at.
    """
    try:
        return get_valid_filename(os.path.basename(name)).rstrip('.').lower().endswith(RECEIPT_REFUSED_EXTENSIONS)
    except SuspiciousFileOperation:
        return False  # nothing is left of the name


def check_receipt_upload(receipt):
    """
    What a receipt or quote being uploaded may be: any document or picture up
    to ``RECEIPT_MAX_BYTES``, and never a web page. A file already kept is left
    as it is, so an old entry can still be saved.
    """
    if getattr(receipt, '_committed', True):
        return
    try:
        get_valid_filename(os.path.basename(receipt.name))
    except SuspiciousFileOperation:
        raise ValidationError("This file's name can't be kept. Rename it and attach it again.") from None
    if is_web_page(receipt.name):
        raise ValidationError("A web page can't be kept as a receipt. Save it as a PDF and attach that.")
    if receipt.size > RECEIPT_MAX_BYTES:
        raise ValidationError("This file is larger than %s MB. Attach a smaller scan."
                              % (RECEIPT_MAX_BYTES // (1024 * 1024)))


class ReceiptFileField(PrivateFileField):
    """
    A private file field whose links go to the receipt page; see
    :class:`ReceiptFieldFile`. Every form that takes a receipt checks the
    upload with :func:`check_receipt_upload`.
    """
    attr_class = ReceiptFieldFile
    # Not passed as ``validators=``, which would need a migration for a rule the database never sees.
    default_validators = [check_receipt_upload]


# ---------------------------------------------------------------------------
# Encumbrances
# ---------------------------------------------------------------------------

@reversion.register()
class Encumbrance(models.Model):
    """
    Money set aside for one purchase before it reaches Workday.

    The money itself is on its lines, which are ordinary
    :class:`ParsedTransaction` rows with no bank line yet. One order paid
    partly out of Legacy and partly off a funding request is one encumbrance
    with two lines, each charged to its own fund. Every balance and burndown
    reads the lines and never this row, so a line counts exactly as a
    single-line encumbrance always has.

    A line keeps pointing here after it is matched to a Workday line, so the
    entry it became can say which encumbrance it came from.

    It has no date of its own. Money is encumbered from the moment it is
    logged until its Workday line is matched, so its open lines are dated the
    day it was logged (:attr:`logged_on`) and count on every balance from then.
    A purchase order's lines are dated the day the PO was raised instead, when
    the money was committed in Workday
    (:func:`finance.purchase_orders.encumbrance_date`).
    """
    icon = 'bookmark'
    #: Names the model in the receipt page's address (finance:receipt).
    receipt_kind = 'encumbrance'

    description = models.CharField(max_length=255, help_text="What the purchase is.")
    receipt_file = ReceiptFileField(upload_to='finance/receipts/%Y/%m/', null=True, blank=True,
                                    verbose_name="Receipt or quote")

    created_on = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='encumbrances')
    # Set on the one an upload makes for a PO, and on a hand-made one whose
    # lines were replaced by a PO's. Its lines each name their own PO line.
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.SET_NULL, null=True, blank=True, related_name='encumbrances',
        help_text="The Workday purchase order this encumbrance is for.")

    class Meta:
        ordering = ('-created_on', '-pk')

    def __str__(self):
        return self.description

    def get_absolute_url(self):
        return reverse('finance:encumbrance-edit', args=[self.pk])

    @property
    def logged_on(self):
        """ The day it was logged, which its open lines are dated; today before it is saved. """
        return timezone.localdate(self.created_on) if self.created_on else timezone.localdate()

    def open_lines(self):
        """ The lines still waiting for their Workday charge, in the order they were written. """
        return self.lines.filter(parent_transaction__isnull=True).order_by('pk')


# ---------------------------------------------------------------------------
# Table B: the mutable allocation slice
# ---------------------------------------------------------------------------

class ParsedTransactionQuerySet(models.QuerySet):
    """ The filters behind the global filter bar and the ledger page. """

    def for_fiscal_year(self, fiscal_year):
        """ Entries dated inside one fiscal year; a falsy year means all of them. """
        if not fiscal_year:
            return self
        start, end = fiscal_year_bounds(fiscal_year)
        return self.filter(effective_date__range=(start, end))

    def partition(self, is_projection):
        """ The Event | Projection partition switch. ``None`` means no filter. """
        if is_projection is None:
            return self
        return self.filter(is_projection=is_projection)

    def revenue(self):
        """
        Money coming in.

        Refunds are excluded despite being positive: a credit back on a
        purchase is a reduction in spending, not income, and counting it as
        income would overstate both sides of the dashboard at once.
        """
        return self.filter(amount__gt=0, refund_of__isnull=True)

    def expenses(self):
        """
        Money going out, including the refunds that offset it and anything
        still only encumbered. The ledger lists these. For what has actually
        been spent, use :meth:`spending`.
        """
        return self.filter(Q(amount__lt=0) | Q(refund_of__isnull=False))

    def spending(self):
        """
        Money that has left the account: :meth:`expenses` with a bank line.
        An open encumbrance has none, because it hasn't been spent yet.
        """
        return self.expenses().filter(parent_transaction__isnull=False)

    def taken_back_by_sga(self):
        """
        The part of :meth:`spending` that is SGA's reclaiming what it paid
        for a request or a budget. It undoes income, so the dashboard and the
        reports take it off money in and leave it out of money out.
        """
        return self.spending().filter(funding_request__isnull=False)

    def of_type(self, entry_type):
        """
        The entries whose Type column reads ``entry_type``: exactly one of
        :attr:`ParsedTransaction.ENTRY_TYPE_LABELS`, and nothing else. Unlike
        :meth:`expenses`, ``'expense'`` leaves out refunds and encumbrances,
        which the column calls by their own names.
        """
        return self.filter(ParsedTransaction.entry_type_q(entry_type))


@reversion.register()
class ParsedTransaction(models.Model):
    """
    One allocation slice of internal meaning. Many slices may point at a single
    :class:`WorkdayTransaction` (the split-purchase case), or at none at all
    (an encumbrance logged before the bank feed catches up).

    Four shapes, distinguished by :attr:`entry_type`:

    * **Revenue**: ``amount > 0``, routes to an event, a multi-bill or a
      non-event source, and names the fund it adds to. SGA's own payment also
      names the funding request or budget it is for.
    * **Expense**: ``amount < 0``, routes to a fund/spend category/FR line,
      and may name the event it was incurred for.
    * **Refund**: ``amount > 0`` *and* ``refund_of`` set. A return credit.
      It carries expense routing, not revenue routing, so that crediting money
      back restores the budget line it originally came out of.
    * **Encumbrance**: no bank line yet. Money set aside for a purchase,
      routed like an expense, and always Pending until the real charge is
      matched to it.
    """
    icon = 'card-list'
    #: Names the model in the receipt page's address (finance:receipt).
    receipt_kind = 'entry'

    parent_transaction = models.ForeignKey(
        WorkdayTransaction, on_delete=models.CASCADE, null=True, blank=True, related_name='slices',
        help_text="The Workday line this entry belongs to. Blank while this is a pending encumbrance.")

    amount = models.DecimalField(
        max_digits=12, decimal_places=2,
        help_text="Positive = money in, negative = money out. Must be non-zero.")
    status = models.CharField(max_length=16, choices=TransactionStatus.choices,
                              default=TransactionStatus.PENDING, db_index=True)
    is_projection = models.BooleanField(
        default=False, db_index=True, verbose_name="Projection partition",
        help_text="Which activity the money was for, which is not always which account paid. "
                  "Starts from the org code on the bank line and from the funding request, "
                  "and can be changed.")

    # Denormalized so the ledger can sort/filter by date without joining, and so
    # encumbrances (which have no bank line yet) still land in a fiscal year.
    effective_date = models.DateField(db_index=True, default=timezone.localdate)

    description = models.CharField(max_length=255, blank=True)
    audit_explanation = models.TextField(
        blank=True, help_text="Why this money moved. Shown to auditors.")
    receipt_file = ReceiptFileField(upload_to='finance/receipts/%Y/%m/', null=True, blank=True,
                                    verbose_name="Receipt")

    # -- Revenue routing (mutually exclusive with expense routing) ----------
    # Except linked_event, which an expense may carry too: see SHARED_FIELDS.
    linked_event = models.ForeignKey('events.BaseEvent', on_delete=models.PROTECT,
                                     null=True, blank=True, related_name='subledger_entries',
                                     verbose_name="Linked event")
    # One payment for a bill that covered several shows. It stays one entry,
    # and each show is credited with its share by price, as the bill is split:
    # see finance.calculators.multibill_income.
    linked_multibill = models.ForeignKey(
        'MultiBilling', on_delete=models.PROTECT, null=True, blank=True,
        related_name='subledger_entries', verbose_name="Linked multi-bill",
        help_text="A payment for a multi-bill. Each of its events is credited with its share, "
                  "by price, as the bill is split.")
    non_event_revenue_type = models.ForeignKey(
        RevenueSource, on_delete=models.PROTECT, null=True, blank=True,
        related_name='entries', verbose_name="Non-event revenue type")

    # -- Expense routing (mutually exclusive with revenue routing) ----------
    # PROTECT rather than CASCADE: retiring a category from the admin must not
    # be able to silently delete the money filed under it.
    #
    # fund_source is the exception, and belongs to both directions: money
    # leaves a fund and money arrives in one. See SHARED_FIELDS below.
    fund_source = models.ForeignKey(
        FundSource, on_delete=models.PROTECT, null=True, blank=True, related_name='entries',
        help_text="The fund this money came out of, or, for money coming in, the fund it adds to.")
    lnl_spend_category = models.ForeignKey(
        SpendCategory, on_delete=models.PROTECT, null=True, blank=True,
        related_name='entries', verbose_name="LNL spend category")
    fr_line_target = models.ForeignKey(FRLineItem, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name='allocations', verbose_name="Funding request line")

    # -- SGA's own payments -------------------------------------------------
    # Spending against a request names one of its lines. SGA paying for that
    # spending names the request itself: a reimbursement on the way in, and
    # money SGA takes back (a reimbursement paid twice) on the way out. The
    # two are kept apart so a request's spending and what SGA has paid for it
    # can be set against each other.
    funding_request = models.ForeignKey(
        FundingRequest, on_delete=models.PROTECT, null=True, blank=True,
        related_name='sga_payments', verbose_name="SGA funding request",
        help_text="SGA's own payment for a funding request: the request a reimbursement repays, "
                  "or the one SGA took money back for. Spending against a request names one of "
                  "its lines instead.")

    # -- Refunds ------------------------------------------------------------
    refund_of = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='refunds', verbose_name="Refund of",
                                  help_text="The original purchase this credit reverses")

    project_tag = models.ForeignKey(ProjectTag, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='transactions')

    # Set on an encumbrance's lines, and kept once a line is matched, so the
    # entry it became still says where it came from.
    encumbrance = models.ForeignKey(
        Encumbrance, on_delete=models.SET_NULL, null=True, blank=True, related_name='lines',
        help_text="The encumbrance this entry was written as a line of.")
    # Set on an encumbrance line made from a purchase order line, and kept once
    # it is matched, like ``encumbrance``.
    po_line = models.ForeignKey(
        PurchaseOrderLine, on_delete=models.SET_NULL, null=True, blank=True, related_name='entries',
        verbose_name="PO line", help_text="The Workday purchase order line this was encumbered for.")
    # On the row rather than read from its history: a bulk draw writes a line
    # down several times in one revision, which keeps only the last of them.
    held_before_match = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, editable=False,
        help_text="What this encumbrance line held just before the charge that finished it, "
                  "which is what undoing that charge puts back.")
    # A supplier that bills for a wrong shipment and then credits the bill:
    # the bill drew on the PO line's encumbrance, so its credit puts the money
    # back there (finance.purchase_orders.give_back_to_encumbrance). Kept here
    # so undoing the credit takes exactly that much off again.
    returned_to_encumbrance = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, editable=False,
        help_text="What this credit put back on the encumbrance its purchase was drawn from, "
                  "which undoing the credit takes off again.")

    created_on = models.DateTimeField(auto_now_add=True)
    updated_on = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='subledger_entries')

    objects = ParsedTransactionQuerySet.as_manager()

    # Field groups reused by the forms and the tests.
    #
    # linked_event belongs to neither side. On revenue it means "this is what
    # the event earned"; on an expense it means "this cost was incurred for
    # that event", such as a sub-rental billed straight through, where LNL hires a
    # console for one show and the cost is that show's, not the club's. The
    # sign of the amount already distinguishes the two readings.
    #
    # fund_source is shared for the same reason. Spending comes out of a fund
    # and income goes into one, and the fund balances cannot be worked out
    # without both: an SGA reimbursement lands in the funding-request fund and
    # brings its balance back to zero, and the budget's annual deposit is what
    # the year's budget spending draws down.
    #
    # funding_request is shared too. A reimbursement coming in names the
    # request it repays; money SGA takes back going out names the request it
    # was taken back from. Both are SGA's payments, not LNL's spending.
    #
    # linked_multibill is revenue only. A payment for a multi-bill names the
    # bill in place of one event; costs for the shows still name each show.
    REVENUE_FIELDS = ('non_event_revenue_type', 'linked_multibill')
    EXPENSE_FIELDS = ('lnl_spend_category', 'fr_line_target')
    SHARED_FIELDS = ('linked_event', 'fund_source', 'funding_request')

    #: Routing a refund takes from the purchase it reverses. A refund charged
    #: anywhere other than where the money went does not undo the spending:
    #: the fund keeps the charge, the funding request line keeps the draw, and
    #: only the grand total nets out. So a refund never has routing of its own
    #: (see :meth:`_take_routing_from_purchase`).
    REFUND_INHERITED = ('fund_source', 'lnl_spend_category', 'fr_line_target',
                        'funding_request', 'linked_event', 'project_tag', 'is_projection')

    class Meta:
        ordering = ('-effective_date', '-pk')
        verbose_name = "subledger entry"
        verbose_name_plural = "subledger entries"
        permissions = (
            ('view_subledger', 'View the financial subledger'),
            ('edit_subledger', 'Create and edit subledger entries'),
            ('settle_subledger', 'Settle Workday lines'),
            ('view_subledger_receipts', 'View uploaded receipts'),
        )
        constraints = [
            # A zero-amount slice is always a data-entry mistake.
            models.CheckConstraint(condition=~Q(amount=0), name='finance_slice_amount_nonzero'),
            # Encumbrances have no bank line yet, so they cannot be settled.
            models.CheckConstraint(
                condition=Q(parent_transaction__isnull=False) | Q(status='pending'),
                name='finance_encumbrance_must_be_pending'),
            # Expenses and refunds may not be classified as non-event revenue,
            # nor be a multi-bill's payment. linked_event is deliberately
            # absent: an expense may name the event it was incurred for. See
            # SHARED_FIELDS above.
            models.CheckConstraint(
                condition=(Q(amount__gt=0, refund_of__isnull=True)
                           | Q(non_event_revenue_type__isnull=True, linked_multibill__isnull=True)),
                name='finance_no_revenue_routing_on_expense'),
            # A multi-bill's payment names the bill, and nothing else that says
            # where the money came from: its events take their shares from it.
            models.CheckConstraint(
                condition=(Q(linked_multibill__isnull=True)
                           | Q(linked_event__isnull=True, non_event_revenue_type__isnull=True)),
                name='finance_multibill_payment_names_only_the_bill'),
            # Revenue may not carry expense routing. fund_source is absent for
            # the same reason linked_event is above: income goes into a fund.
            models.CheckConstraint(
                condition=(Q(amount__lt=0)
                           | Q(refund_of__isnull=False)
                           | Q(lnl_spend_category__isnull=True, fr_line_target__isnull=True)),
                name='finance_no_expense_routing_on_revenue'),
            # A refund credits money back; it can never be negative.
            models.CheckConstraint(
                condition=Q(refund_of__isnull=True) | Q(amount__gt=0),
                name='finance_refund_must_be_positive'),
            # Spending against a request names its line; SGA paying for that
            # spending names the request. One entry is one or the other, or a
            # reimbursement would also count as a draw on the award.
            models.CheckConstraint(
                condition=Q(funding_request__isnull=True) | Q(fr_line_target__isnull=True),
                name='finance_sga_payment_is_not_a_charge'),
        ]

    def __str__(self):
        return "%s %s" % (self.get_entry_type_display(), money(self.amount))

    def get_absolute_url(self):
        """ This entry's own page, with its audit trail. """
        return reverse('finance:entry-detail', args=[self.pk])

    @property
    def picker_label(self):
        """
        How this line reads in a dropdown that offers other people's rows.

        ``__str__`` is "Expense -129.00", which doesn't say which purchase it
        was. The label carries what identifies one to the person choosing: when
        it was, who was paid, what it was for, and how much of it is still
        refundable, since a partly-credited line is the easiest one to pick by
        mistake.
        """
        parts = []
        if self.effective_date:
            parts.append(date_format(self.effective_date, 'M j'))
        who = self.payee_label
        if who:
            parts.append(who)
        what = (self.description or '').strip()
        # The payee is often repeated verbatim as the description; saying it
        # twice in one option costs the width the amount needs.
        if what and what.lower() != who.lower():
            parts.append(what)

        gross = abs(money(self.amount))
        left = self.refundable_remaining
        if self.amount is None or self.amount >= 0 or left == gross:
            tail = dollars(gross)
        elif left:
            tail = "%s, %s left to refund" % (dollars(gross), dollars(left))
        else:
            tail = "%s, fully refunded" % dollars(gross)

        parts.append(tail)
        return " · ".join(parts)

    @property
    def payee_label(self):
        """ Who the money went to, from the bank line when there is one. """
        parent = self.parent_transaction
        if parent is not None and parent.payee:
            return parent.payee
        return ''

    @property
    def encumbrance_label(self):
        """
        How an encumbrance line reads in a picker: the encumbrance, then the
        line's own description when it says something more.
        """
        head = self.encumbrance.description if self.encumbrance_id else ''
        own = (self.description or '').strip()
        if head and own and own.lower() != head.lower():
            return "%s · %s" % (head, own)
        return head or own or "(no description)"

    @property
    def refundable_remaining(self):
        """
        How much of this expense has not been credited back yet.

        Positive, and zero once the whole thing has been returned. Mirrors the
        rule enforced in :meth:`clean`: refunds may not exceed the original.

        Uses the ``_credited`` annotation when the row was loaded through the
        refund picker's queryset. Every option in that dropdown asks this
        question, and without the annotation a list of forty purchases is forty
        extra aggregates: the same trap :meth:`FRLineItem.spent` avoids.
        """
        if self.amount is None or self.amount >= 0:
            return ZERO
        annotated = getattr(self, '_credited', None)
        if annotated is not None:
            already = money(annotated)
        elif self.pk:
            already = money(self.refunds.aggregate(t=Sum('amount'))['t'])
        else:
            already = ZERO
        return max(ZERO, -money(self.amount) - already)

    # -- classification -----------------------------------------------------
    REVENUE, EXPENSE, REFUND, ENCUMBRANCE = 'revenue', 'expense', 'refund', 'encumbrance'

    @property
    def entry_type(self):
        """
        What this row *is*, in the words the ledger uses for it.

        An encumbrance is money set aside for a purchase that has not happened
        yet, and it is not interchangeable with an expense: no money has left
        the account, there is no bank line behind it, and it disappears again
        when the real charge arrives. The Type column calls it Encumbrance, so the
        two can be told apart.

        It is deliberately checked before the sign, because an encumbrance is
        always negative and would otherwise read as an ordinary expense.
        """
        if self.refund_of_id is not None:
            return self.REFUND
        if self.parent_transaction_id is None:
            return self.ENCUMBRANCE
        return self.REVENUE if (self.amount or 0) > 0 else self.EXPENSE

    @classmethod
    def entry_type_q(cls, entry_type):
        """
        :attr:`entry_type` as a query, so the database can filter and sort on
        it. The same tests in the same order (refund, then no bank line, then
        the sign) so a row is matched by the type its badge shows.
        """
        not_refund = Q(refund_of__isnull=True)
        has_line = not_refund & Q(parent_transaction__isnull=False)
        return {
            cls.REVENUE: has_line & Q(amount__gt=0),
            cls.EXPENSE: has_line & Q(amount__lte=0),
            cls.REFUND: Q(refund_of__isnull=False),
            cls.ENCUMBRANCE: not_refund & Q(parent_transaction__isnull=True),
        }[entry_type]

    #: In the order the ledger's Type dropdown lists them, which is also the
    #: order sorting the Type column ascending puts them in.
    ENTRY_TYPE_LABELS = {
        REVENUE: 'Revenue',
        EXPENSE: 'Expense',
        REFUND: 'Refund',
        ENCUMBRANCE: 'Encumbrance',
    }

    def get_entry_type_display(self):
        """
        The human label for :attr:`entry_type`.

        Written out by hand rather than generated, because ``entry_type`` is
        derived from the amount and the links rather than stored in a field
        with choices, so Django's own ``get_FOO_display`` does not exist here.
        """
        return self.ENTRY_TYPE_LABELS[self.entry_type]

    @property
    def is_revenue(self):
        """ Money in, as opposed to spending, a refund or an encumbrance. """
        return self.entry_type == self.REVENUE

    @property
    def is_expense(self):
        """
        Everything that is not money coming in.

        Refunds are contra-expenses and encumbrances are expenses that have not
        happened yet; both carry expense routing, so both answer yes. Only the
        Type column distinguishes them, and it does that through
        :attr:`entry_type`.
        """
        return self.entry_type != self.REVENUE

    @property
    def is_encumbrance(self):
        """ Money set aside for a purchase that has not reached Workday yet. """
        return self.entry_type == self.ENCUMBRANCE

    @property
    def fiscal_year(self):
        """
        The fiscal year this entry falls in.

        Taken from ``effective_date``, which for a slice of a bank line is the
        date of the purchase rather than the date somebody got round to
        filing it.
        """
        return fiscal_year_for(self.effective_date)

    # -- inherited event metadata (zero double data entry) ------------------
    @property
    def client_type(self):
        """
        What sort of client the linked event was for, rather than typed again
        by the Treasurer.

        The rule itself lives in :func:`client_type_answer`, so this answer and
        the dashboard's cannot drift apart. A multi-bill's payment is
        classified by the bill's client, who paid it.
        """
        if self.linked_multibill_id:
            return client_type_for_multibill(self.linked_multibill)
        return client_type_for(self.linked_event)

    @property
    def client_type_display(self):
        """ :attr:`client_type` in the words the dashboard and the reports use for the four groups
        (``finance.activity.CLIENT_GROUPS``): an outside client counts with the departments, so the group is
        never called just "Department". The stored value and the choices are unchanged. """
        from finance.activity import CLIENT_GROUPS  # that module imports this one
        return CLIENT_GROUPS[ClientType(self.client_type)]

    @property
    def event_services(self):
        """
        The service breakdown (Lighting, Sound, ...) inherited from the event,
        or from every event on the multi-bill this pays.
        """
        if self.linked_multibill_id:
            return sorted(set(name for event in self.linked_multibill.events.all()
                              for name in _services_of(event)))
        if self.linked_event is None:
            return []
        return _services_of(self.linked_event)

    @property
    def event_services_display(self):
        """ The inherited service list as one comma-separated string. """
        return ", ".join(self.event_services)

    # -- validation ---------------------------------------------------------
    def _normalize_blanks(self):
        """
        Collapse '' to None on the routing links so the DB constraints read
        cleanly. These are foreign keys now, so a blank arrives as an empty
        ``*_id`` rather than an empty string, but both are worth catching.
        """
        for field in ('non_event_revenue_type', 'linked_multibill', 'fund_source',
                      'lnl_spend_category', 'funding_request'):
            if getattr(self, '%s_id' % field, None) == '':
                setattr(self, '%s_id' % field, None)

    def _routing_attnames(self):
        """ :attr:`REFUND_INHERITED` as the columns that hold them. """
        return [self._meta.get_field(name).attname for name in self.REFUND_INHERITED]

    def _take_routing_from_purchase(self):
        """
        Charge a refund exactly where its purchase was.

        Read from the database rather than off ``refund_of``, which may be a
        copy loaded before the purchase last changed. Applied on every save as
        well as in ``clean()``, so no form, bulk action or shell write can move
        a refund away from its purchase; :meth:`_carry_routing_to_refunds` takes
        a change to the purchase to its refunds.
        """
        if self.refund_of_id is None:
            return
        routing = (ParsedTransaction.objects.filter(pk=self.refund_of_id)
                   .values(*self._routing_attnames()).first())
        for attname, value in (routing or {}).items():
            setattr(self, attname, value)

    def _newly_names_its_line(self):
        """
        Whether this save charges a line it wasn't on. A refund follows its
        purchase, and an entry already on a line stays editable.
        """
        if self.refund_of_id is not None:
            return False
        inherited = getattr(self, '_inherited', None)
        if inherited is not None:
            # Copied from an entry already on the line (checks.inherit_overrides),
            # which is when it was decided. Asked again only to carry over an
            # override of this check, with its reason.
            return any((override.rule, override.fingerprint) == ('line-not-approved', str(self.fr_line_target_id))
                       for override in inherited)
        if self.pk is None:
            return True
        saved = (ParsedTransaction.objects.filter(pk=self.pk)
                 .values_list('fr_line_target_id', flat=True).first())
        return saved != self.fr_line_target_id

    def _carry_routing_to_refunds(self):
        """ Move every refund of this purchase to wherever the purchase is now charged. """
        attnames = self._routing_attnames()
        for refund in self.refunds.all():
            if any(getattr(refund, name) != getattr(self, name) for name in attnames):
                refund.save()

    def clean(self):
        """
        Enforce the rules that keep the ledger auditable.

        Errors are collected per field and raised together rather than one at
        a time, so a half-filled form comes back with everything wrong with it
        marked at once. The amount is the exception: with no amount there is
        no direction, and every rule below depends on knowing the direction.

        Each rule is a method below, which adds what it finds to ``errors``.
        They run in this order: the funding rules fill in a blank fund, and
        the partition is settled before the rules that depend on it. Three
        keep the numbers ``test_models`` uses for them (Rule 1, a split
        balances before it settles; Rule 2, revenue and expense routing are
        mutually exclusive; Rule 3, a refund reverses a real expense).

        Database constraints (see ``Meta``) back up the simplest of these
        (a non-zero amount, routing on the right side, a positive refund, an
        unmatched encumbrance left Pending) because bulk actions and shell
        writes never call ``full_clean()``. The rest hold wherever it runs:
        every finance form and the admin.
        """
        self._normalize_blanks()
        errors = {}

        if self.amount is None or self.amount == 0:
            errors['amount'] = "Amount must be non-zero."
            raise ValidationError(errors)

        # A refund's routing is its purchase's, so the rules below check that.
        self._take_routing_from_purchase()
        self._check_routing_side(errors)
        self._check_refund(errors)
        self._check_funding(errors)
        self._check_sga_payment(errors)

        # An SGA award was heard as either a Projection request or an Event
        # Production one, and that decision is more specific than the account
        # the money happened to leave from. So the award settles the side
        # rather than arguing with it: buying Projection gear out of 226-AG on
        # a Projection funding request is the normal way LNL does it.
        self._apply_partition_default()
        self._adopt_partition_from_funding_request()
        self._check_partition_crossing(errors)
        self._check_split_balances(errors)

        if errors:
            raise ValidationError(errors)

    def _check_routing_side(self, errors):
        """ Rule 2: revenue and expense routing are mutually exclusive. """
        if self.entry_type == self.REVENUE:
            for field in self.EXPENSE_FIELDS:
                if getattr(self, field) is not None:
                    errors[field] = "Revenue entries cannot carry expense routing."
            if (self.linked_event is None and self.linked_multibill is None
                    and self.non_event_revenue_type is None):
                errors['linked_event'] = (
                    "Revenue must link to an Event or a multi-bill, or be classified as "
                    "non-event revenue.")
            if self.linked_multibill is not None and self.linked_event is not None:
                errors['linked_multibill'] = (
                    "Pick either a linked Event or a multi-bill, not both. A multi-bill's "
                    "payment counts toward each of its events already.")
            elif self.linked_multibill is not None and self.non_event_revenue_type is not None:
                errors['non_event_revenue_type'] = (
                    "Pick either a multi-bill or a non-event revenue type, not both.")
            elif self.linked_event is not None and self.non_event_revenue_type is not None:
                errors['non_event_revenue_type'] = (
                    "Pick either a linked Event or a non-event revenue type, not both.")
        else:
            for field in self.REVENUE_FIELDS:
                if getattr(self, field) is not None:
                    errors[field] = "Expense entries cannot carry revenue routing."

    def _check_refund(self, errors):
        """
        Rule 3: a refund points at a real expense, and no more comes back
        against a purchase than was spent on it.
        """
        if self.refund_of_id is not None:
            original = self.refund_of
            if original.pk == self.pk:
                errors['refund_of'] = "A transaction cannot be a refund of itself."
            elif not original.is_expense:
                errors['refund_of'] = "Refunds may only reverse an expense line."
            else:
                # You cannot get more money back than you spent. Anything beyond
                # the original is revenue, and belongs on its own line.
                already = money(original.refunds.exclude(pk=self.pk).aggregate(
                    t=Sum('amount'))['t'])
                refundable = -original.amount - already
                if self.amount > refundable:
                    errors['amount'] = (
                        "That is more than is left to refund. The original expense was %s and "
                        "%s has already been credited back, leaving %s. Record the rest as income "
                        "on an entry of its own."
                        % (dollars(-original.amount), dollars(already), dollars(refundable)))
        elif self.pk is not None:
            # And the other way round: a purchase can't fall below what has
            # come back against it (re-split smaller, or retyped as money
            # coming in) or its fund and FR line get back more than was spent.
            credited = money(self.refunds.aggregate(t=Sum('amount'))['t'])
            if credited > ZERO and self.amount > 0:
                errors['amount'] = (
                    "%s has been credited back against this purchase, so it has to stay money "
                    "going out. Remove the refund first." % dollars(credited))
            elif credited > ZERO and -self.amount < credited:
                errors['amount'] = (
                    "%s has been credited back against this purchase, so it can't come to less "
                    "than that. Reduce or remove the refund first." % dollars(credited))

    def _check_funding(self, errors):
        """
        The fund, and the funding request line or request that goes with it.

        A fund that draws on funding requests is money awarded for a named
        purpose, so spending from it burns down one of a request's lines, and
        a fund that draws on budgets one of a budget's. Any other fund names
        no line, or a line's balance would change without any award behind it
        (:func:`line_charge_problem`).

        SGA's own payments into and out of that fund name the request rather
        than a line: what SGA reimbursed, or took back. Without the request a
        reimbursement is money in the fund that no request can be credited
        with, and what SGA still owes for each one cannot be worked out.

        All of these are checks the Treasurer can save past (finance.checks):
        SGA pays into the wrong account, lumps two requests into one deposit,
        or approves a line after the money was spent.
        """
        fund = self.fund_source
        payment_for = self.funding_request
        if self.entry_type == self.REVENUE:
            # SGA pays each kind of money into its own pot, so the source of
            # the income decides the fund. Filled in when blank; checked when
            # it disagrees, because a reimbursement filed to Legacy leaves the
            # request looking unpaid for ever.
            source = self.non_event_revenue_type
            if source is not None and source.credits_fund_id is not None:
                if fund is None:
                    self.fund_source = fund = source.credits_fund
                elif fund.pk != source.credits_fund_id:
                    check(errors, 'fund_source', self, 'source-fund', (
                        "%s goes into %s, not %s. Pick %s, unless the money really went into "
                        "%s." % (source, source.credits_fund, fund, source.credits_fund, fund)),
                        fingerprint='%s|%s' % (source.pk, fund.pk))
            if fund is not None and fund.requires_funding_request and payment_for is None:
                check(errors, 'funding_request', self, 'sga-money-unnamed', (
                    "Money coming into %s normally names the request SGA is reimbursing, so "
                    "the request is credited with it. A supplier's credit is not a "
                    "reimbursement: record it as a refund of the purchase instead." % fund),
                    fingerprint=fund.pk)
            elif fund is not None and fund.draws_on_budget and payment_for is None:
                check(errors, 'funding_request', self, 'sga-money-unnamed', (
                    "Money coming into %s normally names the budget SGA deposited it for. A "
                    "supplier's credit is not a deposit: record it as a refund of the "
                    "purchase instead." % fund),
                    fingerprint=fund.pk)
        else:
            line = self.fr_line_target
            problem = line_charge_problem(fund, line, paying_back=payment_for is not None)
            if problem and line is None:
                what = "budget" if fund.draws_on_budget else "request"
                check(errors, 'fr_line_target', self, 'sga-spending-no-line', (
                    "%s If SGA is taking money back, name the %s under “%s” instead."
                    % (problem, what, "Returned to SGA from budget" if fund.draws_on_budget
                       else "SGA took back money for")),
                    fingerprint=fund.pk)
            elif problem:
                check(errors, 'fr_line_target', self, 'line-wrong-fund', problem,
                      fingerprint='%s|%s' % (line.pk, fund.pk if fund is not None else ''))
            elif line is not None and not line.amount_awarded and self._newly_names_its_line():
                check(errors, 'fr_line_target', self, 'line-not-approved', (
                    "%s is %s, so nothing is approved to charge to it. Charge another line, "
                    "unless SGA has really agreed to this one."
                    % (line.label, "pending SGA approval" if line.is_waiting else "denied by SGA")),
                    fingerprint=line.pk)

    def _check_sga_payment(self, errors):
        """
        What an entry naming a request as SGA's own payment has to be. Two
        are fixed rules, because breaking one would leave the entry saying two
        contradictory things: a line and a request named together, and a
        payment that hasn't reached Workday.
        """
        fund, payment_for = self.fund_source, self.funding_request
        if payment_for is not None and 'funding_request' not in errors:
            word = "budget" if payment_for.is_budget else "funding request"
            noun = "budget" if payment_for.is_budget else "request"
            if self.fr_line_target_id is not None:
                errors['funding_request'] = (
                    "This is charged to a %s line, which already names its %s. Name the %s "
                    "here only for SGA's own payments." % (word, noun, noun))
            elif fund is None or fund.draws_on != payment_for.kind:
                check(errors, 'funding_request', self, 'payment-wrong-fund', (
                    "Only money in a fund that draws on %ss is normally SGA's payment for "
                    "one%s. Change the fund, or clear this, unless SGA really paid it that way."
                    % (word, ", and %s does not" % fund if fund is not None else "")),
                    fingerprint='%s|%s' % (payment_for.pk, fund.pk if fund is not None else ''))
            elif self.parent_transaction_id is None:
                errors['funding_request'] = (
                    "SGA's money has to have reached Workday. An encumbrance cannot be a "
                    "%s: name it on the entry once its Workday line is imported."
                    % ("deposit or a return" if payment_for.is_budget else "reimbursement"))

    def _check_partition_crossing(self, errors):
        """ Money counted on the other side from an account where that has to be explained. """
        parent = self.parent_transaction
        if parent is not None and self.crosses_partition and parent.crossing_requires_reason:
            explanation = ' '.join((self.audit_explanation or '').split())
            if explanation:
                # The reason box is this rule's own Save anyway: recorded like one.
                note_override(self, 'partition-crossed', (
                    "This is %s money counted as %s spending."
                    % (parent.partition_code_label,
                       "Projection" if self.is_projection else "Event Production")),
                    fingerprint='%s|%s' % (bool(self.is_projection), explanation),
                    reason=explanation)
            else:
                errors['audit_explanation'] = (
                    "This is %s money being counted as %s spending. That is allowed, but say "
                    "why here: %s is funded by SGA for Projection, so money leaving that "
                    "side has to be explained." % (
                        parent.partition_code_label,
                        "Projection" if self.is_projection else "Event Production",
                        parent.partition_code_label))

    def _check_split_balances(self, errors):
        """ Rule 1: a split must balance exactly before anything settles. """
        parent = self.parent_transaction
        if self.status == TransactionStatus.SETTLED:
            if parent is None:
                errors['status'] = (
                    "An encumbrance cannot be settled until it is matched to an imported "
                    "Workday transaction.")
            else:
                siblings = money(parent.slices.exclude(pk=self.pk).aggregate(
                    t=Sum('amount'))['t'])
                allocated = siblings + money(self.amount)
                if allocated != money(parent.net_amount):
                    errors['status'] = (
                        "The entries add up to %s but the line is %s. Settle only once they "
                        "add up to the line exactly: put any difference on an entry of its own."
                        % (dollars(allocated), dollars(parent.net_amount)))

    def __init__(self, *args, **kwargs):
        """
        Remember whether anyone actually chose a side.

        ``is_projection`` is a plain boolean, so "Event Production" and "nobody
        said" look identical on the instance. Rows loaded from the database
        arrive positionally with every field filled, and are stated by
        definition; a caller passing the keyword has stated it too. Everything
        else gets the org code's answer; see :meth:`_apply_partition_default`.
        """
        self._partition_was_stated = bool(args) or 'is_projection' in kwargs
        super().__init__(*args, **kwargs)

    def state_partition(self):
        """
        Mark the side as deliberately chosen.

        Called by any form that puts the tick box in front of a human. A form
        that does not render it (the split form, which has no room for a
        column nobody usually changes) deliberately does not call this, so
        its slices inherit the account's side instead.
        """
        self._partition_was_stated = True

    def _apply_partition_default(self):
        """
        Start an unanswered new entry on the side its account belongs to. A
        refund is on its purchase's side, whatever account the credit landed in.
        """
        if not self._state.adding or getattr(self, '_partition_was_stated', True):
            return
        if self.refund_of_id is not None:
            return
        if self.parent_transaction_id is None:
            return
        default = self.parent_transaction.default_partition
        if default is not None:
            self.is_projection = (default == 'projection')

    def save(self, *args, **kwargs):
        """
        Settle the partition and the date before writing.

        This runs on every save, including one that skips validation (the
        shell), which is why the funding request's side is applied here and not
        only in ``clean()``. The written reason for counting on the other side
        from the account is asked only in ``clean()``. See the comment below for
        which of the two sources of a partition is allowed to override a
        deliberate answer, and which is not.
        """
        self._normalize_blanks()
        self._take_routing_from_purchase()
        self._apply_partition_default()
        # A funding request names its side explicitly, so it is applied here as
        # well as in clean(): bulk actions and shell writes skip full_clean(),
        # and an award silently paid from the wrong partition corrupts two
        # burndowns at once. The org code, by contrast, is only ever a starting
        # position, and must never overwrite a deliberate answer.
        self._adopt_partition_from_funding_request()
        if self.parent_transaction_id is not None and not self.effective_date:
            self.effective_date = self.parent_transaction.accounting_date
        adding = self._state.adding
        result = super().save(*args, **kwargs)
        # Only spending that was already saved can have been refunded.
        if not adding and self.amount is not None and money(self.amount) < 0:
            self._carry_routing_to_refunds()
        return result

    def _adopt_partition_from_funding_request(self):
        """
        Take the side from the funding request, when there is one.

        Through the line for spending, and directly for SGA's payment: a
        reimbursement for a Projection request is Projection money coming back.
        A budget line has a side of its own. A budget does not, so SGA's deposit
        and money returned to SGA stay on the side of the account they moved in.
        """
        if self.fr_line_target_id is not None:
            self.is_projection = self.fr_line_target.side_is_projection
        elif self.funding_request_id is not None and not self.funding_request.is_budget:
            self.is_projection = self.funding_request.is_projection

    @property
    def is_sga_return(self):
        """
        Money SGA took back for a funding request (a payment it had made twice,
        say) or a budget (what was unspent at year end).

        Filed on the expense side because money left the account, but it is
        not LNL spending anything, so it carries no spend category of its own.
        """
        return (self.funding_request_id is not None and self.refund_of_id is None
                and (self.amount or 0) < 0)

    @property
    def crosses_partition(self):
        """
        True when this entry sits on the opposite side from the account it was
        paid out of. Legitimate and common; worth showing on screen.
        """
        parent = self.parent_transaction if self.parent_transaction_id else None
        if parent is None:
            return False
        default = parent.default_partition
        if default is None:
            return False
        return (default == 'projection') != bool(self.is_projection)

    @property
    def partition_note(self):
        """ One sentence for the badge, or ``''`` when nothing crossed. """
        if not self.crosses_partition:
            return ''
        return ("%s money, counted as %s."
                % (self.parent_transaction.partition_code_label,
                   "Projection" if self.is_projection else "Event Production"))
