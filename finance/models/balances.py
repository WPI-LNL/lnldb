"""
What fund balances are proven from: balance checkpoints, transfers between
funds and the record of each closed year.
"""
import reversion
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.formats import date_format

from finance.models.basics import CENTS, dollars, fiscal_year_for
from finance.models.vocabularies import FundSource, PartitionCode


# ---------------------------------------------------------------------------
# Fund balances
#
# Workday is the double-entry system of record, and it reports one figure per
# account: 226-AG holds this much, 315-AG holds that. What it cannot say is
# how much of that figure is Legacy and how much is this year's SGA budget, and
# that split is the whole question at June 30, because the two behave
# oppositely: one carries forward and the other goes back to SGA.
#
# So the subledger keeps the split, and proves it against Workday rather than
# replacing it. Three small tables do it:
#
# * BalanceCheckpoint: what Workday said an account held on a day. The first
#   one anchors the arithmetic; every later one checks it.
# * FundTransfer: money moving between two funds inside one account, which
#   Workday never sees because no cash moves: covering a budget overspend from
#   Legacy, writing off a reimbursement SGA will not pay, the split of the
#   opening balance on the day the books start.
# * FiscalYearClose: the record that a year was closed, with what it looked
#   like at the time, so a late import that changes a closed year is noticed.
#
# The balances themselves are never stored. They are worked out from these and
# the ledger every time (finance/balances.py), which is what lets a line
# imported in August for a June purchase correct last year's closing balance
# and next year's opening at once.
# ---------------------------------------------------------------------------

@reversion.register()
class BalanceCheckpoint(models.Model):
    """
    What Workday reported one account holding at the end of one day.

    The earliest checkpoint for an account anchors its cash: every other day's
    balance is that figure plus or minus the imported lines in between. Every
    later checkpoint is a test of that arithmetic, and a disagreement means
    lines are missing from the ledger or a balance was copied down wrong.
    """
    icon = 'piggy-bank'

    account = models.ForeignKey(PartitionCode, on_delete=models.PROTECT,
                                related_name='checkpoints')
    as_of = models.DateField(
        verbose_name="As of the end of",
        help_text="The day Workday's figure is for. Lines dated that day are counted in it.")
    balance = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Workday balance",
        help_text="The account's balance exactly as Workday shows it.")
    note = models.CharField(max_length=255, blank=True,
                            help_text="Where the figure came from, if that is worth saying.")
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='finance_checkpoints')
    entered_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('account__code', '-as_of')
        verbose_name = "Workday balance"
        constraints = (
            # Two figures for one account on one day cannot both be right.
            models.UniqueConstraint(fields=('account', 'as_of'),
                                    name='finance_one_balance_per_account_per_day'),
        )

    def __str__(self):
        return "%s on %s: %s" % (self.account.code, date_format(self.as_of, 'M j, Y'),
                                 dollars(self.balance))


@reversion.register()
class FundTransfer(models.Model):
    """
    Money moving from one fund to another inside one Workday account.

    No cash moves, so Workday never sees it, and the account's total is
    unchanged by construction: one row takes the amount from one fund and gives
    it to the other. That is the only double-entry idea this app needs, and it
    needs it here because this is the only place money changes hands without a
    bank line to show for it.
    """
    icon = 'arrow-left-right'

    #: What prompted it. Opening and year-end transfers are written by their
    #: own pages. The opening split finds and replaces its own by this; a
    #: year's close reaches its own through ``fiscal_year_close``. A plain
    #: transfer is anything a Treasurer records by hand.
    TRANSFER, OPENING, YEAR_END = 'transfer', 'opening', 'year_end'
    KIND_CHOICES = (
        (TRANSFER, 'Transfer'),
        (OPENING, 'Opening balance'),
        (YEAR_END, 'Year-end close'),
    )

    account = models.ForeignKey(PartitionCode, on_delete=models.PROTECT,
                                related_name='fund_transfers')
    date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=12, decimal_places=2,
                                 validators=[MinValueValidator(CENTS)])
    from_fund = models.ForeignKey(FundSource, on_delete=models.PROTECT,
                                  related_name='transfers_out', verbose_name="From")
    to_fund = models.ForeignKey(FundSource, on_delete=models.PROTECT,
                                related_name='transfers_in', verbose_name="To")
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default=TRANSFER)
    description = models.CharField(max_length=255,
                                   help_text="Why the money moved. Shown to auditors.")
    fiscal_year_close = models.ForeignKey(
        'FiscalYearClose', on_delete=models.CASCADE, null=True, blank=True,
        related_name='transfers',
        help_text="The close that wrote this, which takes it away again if reopened.")

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='finance_transfers')
    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-date', '-pk')
        verbose_name = "fund transfer"
        constraints = (
            models.CheckConstraint(condition=Q(amount__gt=0),
                                   name='finance_transfer_amount_positive'),
            models.CheckConstraint(condition=~Q(from_fund=models.F('to_fund')),
                                   name='finance_transfer_between_two_funds'),
        )

    def __str__(self):
        return "%s: %s from %s to %s" % (self.account.code, dollars(self.amount),
                                         self.from_fund, self.to_fund)

    def clean(self):
        """ Refuse moving money to the fund it is already in. """
        super().clean()
        if (self.from_fund_id and self.to_fund_id
                and self.from_fund_id == self.to_fund_id):
            raise ValidationError({'to_fund': "Pick two different funds."})

    @property
    def fiscal_year(self):
        """ The fiscal year the transfer is dated in. """
        return fiscal_year_for(self.date)


@reversion.register()
class FiscalYearClose(models.Model):
    """
    The record that a fiscal year's books were closed.

    Closing locks nothing. Workday keeps posting into a year for weeks after it
    ends, and refusing those lines would only push them into the wrong year. A
    close is a dated statement instead: what each fund held, what Workday said,
    and the year-end transfers made to square it. When the arithmetic later
    disagrees with the snapshot, the balance page says so and by how much.
    """
    icon = 'lock'

    fiscal_year = models.PositiveIntegerField(unique=True)
    closed_on = models.DateTimeField(auto_now_add=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                  null=True, blank=True, related_name='finance_year_closes')
    snapshot = models.JSONField(
        default=dict, blank=True,
        help_text="Every account's cash and fund balances at the moment of closing.")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ('-fiscal_year',)
        verbose_name = "fiscal year close"
        permissions = (
            ('close_fiscalyear', 'Close a fiscal year and record its year-end transfers'),
        )

    def __str__(self):
        return "FY%s closed" % str(self.fiscal_year)[-2:]
