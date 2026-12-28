"""
SGA funding requests and budgets: the request, its budget categories and
its lines, the figures worked out for them, and SGA's reference numbers.
"""
import datetime
import re
from collections import defaultdict
from decimal import Decimal

import reversion
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Count, OuterRef, Prefetch, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.urls.base import reverse

from finance.checks import check, trip
from finance.models.basics import ZERO, books_start_date, current_fiscal_year, dollars, money, summed_money
from finance.models.projects import nested_option_label
from finance.models.vocabularies import FundingKind, SpendCategory


# ---------------------------------------------------------------------------
# Funding requests and budgets (SGA money granted line by line)
# ---------------------------------------------------------------------------

#: The decimal shape every money annotation in this module declares. Django
#: needs to be told, because a ``Subquery`` has no field of its own to infer
#: from and a ``Coalesce`` over mixed types refuses to guess.
MONEY_FIELD = models.DecimalField(max_digits=12, decimal_places=2)


def _money_subquery(queryset, group_by, column='amount'):
    """
    A correlated ``SUM`` as a subquery, for annotating a parent row.

    Written as a subquery rather than a join because two ``Sum``\\ s over
    different reverse relations in one query multiply each other out: joining
    a request to its lines *and* to the allocations under those lines repeats
    every award once per allocation, so ``total_awarded`` silently reads as a
    multiple of itself. One subquery per figure keeps each ``SUM`` over exactly
    the rows it is about.
    """
    return Coalesce(
        Subquery(queryset.values(group_by).annotate(t=Sum(column)).values('t')[:1],
                 output_field=MONEY_FIELD),
        Value(ZERO), output_field=MONEY_FIELD)


def _count_subquery(queryset, group_by):
    """ A correlated ``COUNT`` as a subquery, for the reason :func:`_money_subquery` gives. """
    return Coalesce(
        Subquery(queryset.values(group_by).annotate(n=Count('pk')).values('n')[:1],
                 output_field=models.IntegerField()),
        Value(0), output_field=models.IntegerField())


def request_charges(requests):
    """
    ``{funding request pk: [(date, amount)]}``: the spending that reached Workday
    against each of these funding requests, less what was refunded of it, oldest
    first, in one query. A refund is always on its purchase's line.
    """
    from finance.models.ledger import ParsedTransaction  # that module imports this one
    out = defaultdict(list)
    for request, date, amount, refunded in (
            ParsedTransaction.objects
            .filter(fr_line_target__funding_request__in=requests, parent_transaction__isnull=False,
                    refund_of__isnull=True)
            .annotate(_refunded=summed_money('refunds__amount'))
            .order_by('effective_date', 'pk')
            .values_list('fr_line_target__funding_request', 'effective_date', 'amount', '_refunded')):
        out[request].append((date, money(amount) + money(refunded)))
    return out


class FundingRequestQuerySet(models.QuerySet):
    """ Annotations for the funding request listings and burndown bars. """

    def with_totals(self):
        """
        Pre-compute awarded, spent and reimbursed, for pages that show many requests.

        Every figure is a property that aggregates, and an aggregate ignores
        ``prefetch_related`` entirely, so without this a listing page would ask
        roughly eight questions of the database for each request. See
        :attr:`FundingRequest.total_awarded`.
        """
        from finance.models.ledger import ParsedTransaction  # that module imports this one
        lines = FRLineItem.objects.filter(funding_request=OuterRef('pk'))
        return self.annotate(
            _awarded_total=_money_subquery(lines, 'funding_request', 'amount_awarded'),
            _requested_total=_money_subquery(lines, 'funding_request', 'amount_requested'),
            _line_count=_count_subquery(lines, 'funding_request'),
            _waiting_count=_count_subquery(lines.filter(amount_awarded__isnull=True),
                                           'funding_request'),
            _requested_missing=_count_subquery(lines.filter(amount_requested__isnull=True),
                                               'funding_request'),
            _deposited_total=_money_subquery(
                ParsedTransaction.objects.filter(funding_request=OuterRef('pk'), amount__gt=0),
                'funding_request'),
            _spent_total=_money_subquery(
                ParsedTransaction.objects.filter(
                    fr_line_target__funding_request=OuterRef('pk')),
                'fr_line_target__funding_request'),
            _charged_total=_money_subquery(
                ParsedTransaction.objects.filter(
                    fr_line_target__funding_request=OuterRef('pk'),
                    parent_transaction__isnull=False),
                'fr_line_target__funding_request'),
            _received_total=_money_subquery(
                ParsedTransaction.objects.filter(funding_request=OuterRef('pk')),
                'funding_request'))

    def with_lines(self):
        """
        Prefetch the line items with their own spend already annotated.

        The plain ``line_items__allocations`` prefetch does not help:
        :attr:`FRLineItem.spent` aggregates, and an aggregate does not read a
        prefetch cache. Going through
        :meth:`FRLineItemQuerySet.with_spend` puts the figure in SQL where the
        property can find it.
        """
        return self.prefetch_related(
            Prefetch('line_items',
                     queryset=FRLineItem.objects.with_spend().select_related('category')
                                                .order_by('sort_order', 'pk')))

    def requests(self):
        """ Funding requests only, without the budgets. """
        return self.filter(kind=FundingKind.REQUEST)

    def budgets(self):
        """ Budgets only. """
        return self.filter(kind=FundingKind.BUDGET)


#: SGA's number for a funding request: ``A.27.16``. The letter is the body
#: that heard it, which depends on the size of the ask; the middle figure is
#: the fiscal year (FY2027 is 27); the last counts up within that body and
#: year. So A.27.16 and F.27.16 are two different requests, not one request
#: written two ways; see :func:`finance.suggestions.near_miss_funding_request`
#: for what the queue does when a memo's letter and lnldb's disagree.
#:
#: SGA's numbering sometimes goes wrong and hands out ``?.27.16`` instead of a
#: letter. That is still the request's number (it is what SGA's own memos
#: quote) so it is accepted as written, and names no body.
#:
#: SGA has also approved a request without ever numbering it (a film
#: request), and LNL's own records write the missing number as ``X``. So
#: either part may be ``?`` or ``X`` (:data:`UNKNOWN_PARTS`) meaning "SGA
#: never said": ``?.25.X``. The year is never unknown; it is the request's own
#: fiscal year, which has a box of its own.
SGA_REFERENCE = re.compile(r'^([AEFSX?])\.(\d{2})\.(\d+|[X?])$')

#: What stands in for a part of a request number SGA never gave. The two mean
#: the same, and are compared as the same (:func:`reference_key`).
UNKNOWN_PARTS = frozenset('?X')

#: Who each letter means: A, F and S by the size of the ask, smallest first
#: (nearly every request is heard by one of those) then the rare Exec. SGA's
#: Cabinet and chair-exec hear requests too, almost never; their letters are
#: not known, so they are not accepted until one is seen.
SGA_BODIES = {
    'A': 'Appropriations Committee',
    'F': 'Financial Board',
    'S': 'Senate',
    'E': 'Exec',
}


def normalize_sga_reference(value):
    """
    Strip whitespace and upper-case a request number so it can be compared.

    Treasurers write the same reference as "F.26.6", "f.26.6" and "F. 26. 6";
    all three are the one stored on the funding request.
    """
    return re.sub(r'\s+', '', (value or '')).upper()


def reference_key(value):
    """
    A request number as it is compared: normalized, with every part SGA never
    gave written ``?``.

    ``?.25.X`` and ``?.25.?`` are one number written two ways (LNL's records
    use ``X`` where SGA's use ``?``) so a memo quoting either finds a request
    saved with the other. Anything not in SGA's format is only normalized.
    """
    normalized = normalize_sga_reference(value)
    match = SGA_REFERENCE.match(normalized)
    if match is None:
        return normalized
    letter, year, number = match.groups()
    return '%s.%s.%s' % ('?' if letter in UNKNOWN_PARTS else letter, year,
                         '?' if number in UNKNOWN_PARTS else number)


def reference_number(value):
    """
    The request's number within its body and year as an integer, or ``None``
    when SGA never gave one or ``value`` is not in SGA's format.
    """
    match = SGA_REFERENCE.match(normalize_sga_reference(value))
    if match is None or match.group(3) in UNKNOWN_PARTS:
        return None
    return int(match.group(3))


#: A budget line's number as SGA gives it: four digits, e.g. 4521. Budgets
#: have no request number of their own; each of their lines has one of these.
BUDGET_LINE_NUMBER = re.compile(r'^\d{4}$')

#: A fiscal year written into a name: FY27, FY 27, fy2027.
FISCAL_YEAR_IN_TEXT = re.compile(r'\bFY\s*(\d{4}|\d{2})\b', re.IGNORECASE)


def check_request_ids(rows, budget):
    """
    Check that no two of a budget's lines share a Request ID, which is how a
    memo names a line. ``rows`` is every line being saved, as ``(Request ID,
    name)``; ``budget`` is the budget they are lines of, which holds any
    override. A check (finance.checks): while two lines share an ID, a memo
    quoting it fills in neither.

    Asked of a whole form rather than of each line, because two lines can swap
    their IDs, or a new line take a removed one's, in a single save.
    """
    seen = {}
    problems = []
    for number, name in rows:
        if not number:
            continue
        if number in seen:
            tripped = trip('request-id-twice', (
                "“%s” and “%s” both have the Request ID %s. Each line of a budget normally has "
                "its own, and while two share one, a memo quoting it fills in neither."
                % (seen[number], name, number)), budget, fingerprint=number)
            if tripped is not None:
                problems.append(tripped)
            continue
        seen[number] = name
    if problems:
        raise ValidationError(problems)


def budget_name(fiscal_year):
    """ The name a new budget starts with: ``FY27 SGA Budget``. """
    return "FY%s SGA Budget" % str(fiscal_year)[-2:]


def fiscal_years_named(text):
    """ Every fiscal year ``text`` names, as four-digit years: "FY27 SGA Budget" -> [2027]. """
    years = []
    for written in FISCAL_YEAR_IN_TEXT.findall(text or ''):
        years.append(int(written) if len(written) == 4 else 2000 + int(written))
    return years


@reversion.register(follow=['line_items', 'budget_categories'])
class FundingRequest(models.Model):
    """
    SGA money granted line by line: an out-of-cycle funding request, or the
    year's budget (see :class:`FundingKind`). The parent of a set of line items.
    """
    icon = 'inbox'

    kind = models.CharField(
        max_length=16, choices=FundingKind.choices, default=FundingKind.REQUEST,
        db_index=True, verbose_name="Type",
        help_text="A funding request is for one purpose and paid back after the spending; a "
                  "budget covers the whole fiscal year and is deposited at its start.")
    name = models.CharField(max_length=192)
    reference = models.CharField(
        max_length=64, blank=True, verbose_name="SGA reference #",
        help_text="As SGA numbers it: the body that approved it (A for Appropriations "
                  "Committee, F for Financial Board, S for Senate, E for Exec), the fiscal "
                  "year, and the request's number, such as A.27.16. When SGA's number came "
                  "with ? for the letter, enter it that way.")
    fiscal_year = models.PositiveIntegerField(default=current_fiscal_year, db_index=True)
    date_submitted = models.DateField(null=True, blank=True)
    date_approved = models.DateField(null=True, blank=True)
    is_projection = models.BooleanField(default=False, verbose_name="Projection request")
    closed = models.BooleanField(
        default=False,
        help_text="A closed request leaves the dashboard burndown and is no longer offered for new spending.")
    notes = models.TextField(blank=True)
    owed_at_books_start = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('0.00'),
        verbose_name="Owed by SGA when the books started",
        help_text="Only for a request whose spending began before the subledger's books start: "
                  "what SGA still owed LNL for it on that day, spent and not yet reimbursed. A "
                  "negative figure is what SGA had overpaid. Leave at zero when every charge "
                  "against the request is in the ledger.")

    created_on = models.DateTimeField(auto_now_add=True)

    objects = FundingRequestQuerySet.as_manager()

    class Meta:
        ordering = ('-fiscal_year', 'name')
        verbose_name = "funding request"
        # Django supplies add/change/delete/view_fundingrequest automatically.
        permissions = (
            ('manage_fundingrequest', 'Create and edit funding requests'),
        )

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        """ This request's detail page, line items and all. """
        return reverse('finance:fr-detail', args=[self.pk])

    @property
    def is_budget(self):
        """ Whether this is the year's SGA budget rather than a funding request. """
        return self.kind == FundingKind.BUDGET

    @property
    def has_money(self):
        """
        Whether anything is charged to its lines or SGA has paid for it. Its
        type is fixed from then on: the money was charged to the fund that
        draws on that type.
        """
        from finance.models.ledger import ParsedTransaction  # that module imports this one
        if self.pk is None:
            return False
        return (ParsedTransaction.objects.filter(fr_line_target__funding_request=self).exists()
                or self.sga_payments.exists())

    def clean(self):
        """
        Hold a request's number to SGA's format, and a budget to its year.

        A request's number is how a Workday memo names it, so one written any
        other way is one the queue can never match a charge to. The year in it
        is checked against the request's own because the two are the same fact
        written twice, and a disagreement means one of them is a typo. A budget
        has no number (its lines do) and there is one a year, whose name
        says which.

        Those are all checks the Treasurer can save past (finance.checks).
        The type and the side, once money depends on them, are fixed rules:
        every entry took them when it was saved.
        """
        super().clean()
        if self.pk is not None:
            saved = (FundingRequest.objects.filter(pk=self.pk)
                     .values('kind', 'is_projection').first())
            if saved is not None and saved['kind'] != self.kind and self.has_money:
                raise ValidationError({'kind': (
                    "Money is already charged to this %s or paid for it by SGA, so it can't "
                    "become a %s." % (FundingKind(saved['kind']).label.lower(),
                                      FundingKind(self.kind).label.lower()))})
            if (saved is not None and not self.is_budget
                    and saved['is_projection'] != self.is_projection and self.has_money):
                # Every entry took its side from the request when it was saved.
                raise ValidationError({'is_projection': (
                    "Money is already charged to this request or paid for it by SGA, and each "
                    "entry took its side from the request, so the side can't change here. To move "
                    "it with its money, use “Move to %s” on the request's page."
                    % ('Projection' if self.is_projection else 'Event Production'))})
        if self.is_budget:
            self._clean_budget()
            return
        self.reference = normalize_sga_reference(self.reference)
        if not self.reference:
            return
        # Both are checks (finance.checks): SGA has numbered requests in ways
        # nobody predicted, and the books must not wait on a code change.
        errors = {}
        match = SGA_REFERENCE.match(self.reference)
        if match is None:
            check(errors, 'reference', self, 'reference-format', (
                "%s isn't how SGA numbers requests: A.27.16, with A, F, S or E for the body "
                "that approved it, the fiscal year, then the request's number. Write ? or X "
                "for a part SGA never gave, e.g. ?.27.16 or ?.25.X." % self.reference),
                fingerprint=self.reference)
        elif self.fiscal_year and int(match.group(2)) != int(self.fiscal_year) % 100:
            message = ("%s is an FY%s number, but this request is for FY%s. Fix whichever "
                       "one is wrong." % (self.reference, match.group(2),
                                          str(self.fiscal_year)[-2:]))
            check(errors, 'reference', self, 'reference-year', message,
                  fingerprint='%s|%s' % (self.reference, self.fiscal_year))
        if errors:
            raise ValidationError(errors)

    def _clean_budget(self):
        """
        One budget a year, named for its own year. A budget has no number,
        no side and nothing owed when the books started: its lines carry the
        number and the side, and SGA deposits it rather than paying it back.
        """
        self.reference = ''
        self.is_projection = False
        self.owed_at_books_start = ZERO
        # All three are checks (finance.checks): a second budget in a year, or
        # one named some other way, is unusual but not impossible.
        errors = {}
        year = int(self.fiscal_year) if self.fiscal_year else None
        if year is not None:
            others = FundingRequest.objects.budgets().filter(fiscal_year=year).exclude(pk=self.pk)
            existing = others.first()
            if existing is not None:
                check(errors, 'fiscal_year', self, 'one-budget-a-year', (
                    "There is already a budget for FY%s: %s. A year normally has one budget; "
                    "add these lines to that one, unless SGA really gave LNL two."
                    % (str(year)[-2:], existing.name)),
                    fingerprint=str(year))
            named = fiscal_years_named(self.name)
            if not named:
                check(errors, 'name', self, 'budget-name-year',
                      "Put the fiscal year in the name, e.g. %s." % budget_name(year),
                      fingerprint='%s|%s' % (self.name, year))
            elif any(other != year for other in named):
                check(errors, 'name', self, 'budget-name-year', (
                    "The name says FY%s, but this budget is for FY%s. Fix whichever one is "
                    "wrong." % (str([y for y in named if y != year][0])[-2:], str(year)[-2:])),
                    fingerprint='%s|%s' % (self.name, year))
        if errors:
            raise ValidationError(errors)

    @property
    def approving_body(self):
        """
        Which part of SGA heard this request, read off its number, or ``''``.

        ``''`` for a ``?`` or ``X`` letter too: SGA left nothing to read.
        """
        match = SGA_REFERENCE.match(normalize_sga_reference(self.reference))
        return SGA_BODIES.get(match.group(1), '') if match else ''

    @property
    def is_unnumbered(self):
        """
        Whether SGA approved this request without giving it a number: its
        reference says so with ``?`` or ``X`` where the number goes. Not the
        same as a blank reference, which is one nobody has entered yet.
        """
        match = SGA_REFERENCE.match(normalize_sga_reference(self.reference))
        return match is not None and match.group(3) in UNKNOWN_PARTS

    @property
    def total_awarded(self):
        """
        Everything SGA granted across this request's lines.

        Uses :meth:`FundingRequestQuerySet.with_totals` when the row was loaded
        through it. Every listing asks this of every request, and the
        aggregate below cannot be prefetched away: the same trap
        :attr:`FRLineItem.spent` avoids.
        """
        annotated = getattr(self, '_awarded_total', None)
        if annotated is not None:
            return money(annotated)
        return money(self.line_items.aggregate(t=Sum('amount_awarded'))['t'])

    # -- requested and approved -------------------------------------------
    # A line's approved amount is blank while it is pending SGA approval,
    # which is not the same as SGA approving nothing: $0 is a line SGA
    # denied. So the totals add up the lines SGA has decided and count the
    # pending ones, and only a request with every line pending has an
    # approved total of "not known yet". The requested amount works the same
    # way: it is blank on lines entered before it was asked for.

    @property
    def total_requested(self):
        """ What LNL asked SGA for, across the lines that say. """
        annotated = getattr(self, '_requested_total', None)
        if annotated is not None:
            return money(annotated)
        return money(self.line_items.aggregate(t=Sum('amount_requested'))['t'])

    @property
    def line_count(self):
        annotated = getattr(self, '_line_count', None)
        if annotated is not None:
            return annotated
        return self.line_items.count()

    @property
    def waiting_count(self):
        """ How many lines are pending SGA approval: no approved amount. """
        annotated = getattr(self, '_waiting_count', None)
        if annotated is not None:
            return annotated
        return self.line_items.filter(amount_awarded__isnull=True).count()

    @property
    def requested_missing_count(self):
        """ How many lines have no requested amount. """
        annotated = getattr(self, '_requested_missing', None)
        if annotated is not None:
            return annotated
        return self.line_items.filter(amount_requested__isnull=True).count()

    @property
    def approved_known(self):
        """ Whether SGA has decided at least one line, so the approved total means something. """
        return not (self.line_count and self.waiting_count == self.line_count)

    @property
    def requested_known(self):
        """ Whether at least one line says what was requested. """
        return not (self.line_count and self.requested_missing_count == self.line_count)

    @property
    def total_spent(self):
        """
        Positive figure. Refunds against these lines reduce it automatically.

        Prefers the ``with_totals()`` annotation, as :attr:`total_awarded` does.
        """
        from finance.models.ledger import ParsedTransaction  # that module imports this one
        annotated = getattr(self, '_spent_total', None)
        if annotated is not None:
            return -money(annotated)
        return -money(ParsedTransaction.objects.filter(
            fr_line_target__funding_request=self).aggregate(t=Sum('amount'))['t'])

    @property
    def total_remaining(self):
        """
        Approved less spent. Negative means the request is overspent; ``None``
        while SGA has decided none of its lines, as nothing is left of nothing
        yet decided.
        """
        if not self.approved_known:
            return None
        return self.total_awarded - self.total_spent

    @property
    def percent_spent(self):
        """
        Spend as a 0-100 integer, for the burndown bar.

        Clamped, so an overspend reads as a full bar; the overage itself is
        reported separately rather than as a percentage over 100.
        """
        awarded = self.total_awarded
        if not awarded:
            return 0
        return max(0, min(100, int(round(self.total_spent / awarded * 100))))

    @property
    def is_overspent(self):
        """ Whether this request has been charged more than was approved. """
        remaining = self.total_remaining
        return remaining is not None and remaining < 0

    # -- what SGA owes for it ----------------------------------------------
    # SGA reimburses what was actually spent, never the award, and only once
    # the spending has happened. So the figure that matters is spending that
    # has reached Workday (an encumbrance is money not yet spent and nothing
    # SGA will pay for) set against what SGA has paid in, net of anything it
    # took back.

    @property
    def total_charged(self):
        """
        Spending against this request that has reached Workday, net of refunds.

        :attr:`total_spent` less what is only encumbered. Positive.
        """
        from finance.models.ledger import ParsedTransaction  # that module imports this one
        annotated = getattr(self, '_charged_total', None)
        if annotated is not None:
            return -money(annotated)
        return -money(ParsedTransaction.objects.filter(
            fr_line_target__funding_request=self,
            parent_transaction__isnull=False).aggregate(t=Sum('amount'))['t'])

    @property
    def total_received(self):
        """
        What SGA has paid LNL for this request, less anything it took back.

        Reimbursements are positive entries naming the request, and money SGA
        reclaims (a payment made twice, say) is a negative one, so the sum
        is the net.
        """
        annotated = getattr(self, '_received_total', None)
        if annotated is not None:
            return money(annotated)
        return money(self.sga_payments.aggregate(t=Sum('amount'))['t'])

    @property
    def awaiting_sga(self):
        """
        What SGA still owes LNL for this request. Negative means SGA overpaid.

        Whatever was owed when the books started, plus the spending since,
        less what SGA has paid.
        """
        return money(self.owed_at_books_start) + self.total_charged - self.total_received

    # -- a budget's deposit ------------------------------------------------
    # SGA deposits a budget before the spending, and takes back whatever is
    # unspent at year end. Both are SGA's payments naming the budget, the
    # same box a reimbursement uses for a request: money in is the deposit,
    # money out is money returned.

    @property
    def total_deposited(self):
        """ What SGA has deposited for this budget. """
        annotated = getattr(self, '_deposited_total', None)
        if annotated is not None:
            return money(annotated)
        return money(self.sga_payments.filter(amount__gt=0).aggregate(t=Sum('amount'))['t'])

    @property
    def total_returned(self):
        """ What has gone back to SGA from this budget. Positive. """
        return self.total_deposited - self.total_received

    @property
    def left_in_account(self):
        """ Deposited, less returned, less what has reached Workday. Negative is overspent. """
        return self.total_received - self.total_charged

    @property
    def year_over(self):
        """ Whether the fiscal year this is for has ended. """
        return int(self.fiscal_year) < current_fiscal_year()

    @property
    def deposit_status(self):
        """ The line under a budget's Deposited figure. """
        deposited, returned, left = self.total_deposited, self.total_returned, self.left_in_account
        if not deposited and not returned:
            return "Not deposited yet"
        if self.year_over and left > 0:
            return "%s goes back to SGA" % dollars(left)
        if returned:
            return "Returned %s to SGA" % dollars(returned)
        approved = self.total_awarded
        if deposited < approved:
            return "%s of %s deposited" % (dollars(deposited), dollars(approved))
        return "Deposited"

    @property
    def budget_status(self):
        """
        What the money left of a budget's deposit means, in the balance page's
        words for SGA's budget fund (:attr:`finance.balances.FundRow.status`).
        """
        left = self.left_in_account
        if not any((self.total_deposited, self.total_returned, self.total_charged)):
            return "Nothing in or out yet"
        if left > 0:
            return "Goes back to SGA" if self.year_over else "Left to spend this year"
        if left < 0:
            return "Overspent: cover it from money that carries forward"
        return "The rest went back to SGA" if self.total_returned else "Fully spent"

    @property
    def reimbursement_status(self):
        """ :attr:`awaiting_sga` in words. """
        awaiting = self.awaiting_sga
        if awaiting > 0:
            return "Awaiting %s from SGA" % dollars(awaiting)
        if awaiting < 0:
            return "SGA overpaid by %s" % dollars(-awaiting)
        if self.total_charged or self.total_received or self.owed_at_books_start:
            return "Fully reimbursed"
        return "Nothing spent yet"

    def unreimbursed_since(self, books_start=None, charged=None):
        """
        The date of the oldest charge SGA has not yet paid for, or ``None``.

        Payments are taken to settle the oldest charges first, which is how a
        receivable ages: whatever is still owed is the most recent spending,
        and the date returned is when the oldest of that was spent. Money owed
        when the books started counts as spent the day before they did.
        ``charged`` is this request's :func:`request_charges`, when the caller
        has read them for many requests at once.
        """
        if self.awaiting_sga <= 0:
            return None
        charges = []
        opening = money(self.owed_at_books_start)
        if opening > 0:
            start = books_start or books_start_date()
            if start is not None:
                charges.append((start - datetime.timedelta(days=1), opening))
        for date, amount in request_charges([self])[self.pk] if charged is None else charged:
            charges.append((date, -money(amount)))
        paid = self.total_received + max(-opening, ZERO)
        for date, amount in sorted(charges, key=lambda c: c[0]):
            if not amount:
                # Refunded in full.
                continue
            if paid >= amount:
                paid -= amount
                continue
            return date
        return None

    @property
    def short_label(self):
        """
        The year and the number, which are what a memo quotes::

            FY26 · F.26.6 A Term Films

        Every funding request picker starts from this, so a request reads the
        same wherever it is offered: as the heading its lines sit under in a
        line picker (:class:`finance.forms.FRLineChoiceField`), as the whole
        option in the request box beside one, and as the front of
        :attr:`picker_label`.

        A budget is ``FY27 · Budget``: there is one a year, so that says which.
        """
        if self.is_budget:
            return "FY%s · Budget" % str(self.fiscal_year)[-2:]
        name = "%s %s" % (self.reference, self.name) if self.reference else self.name
        return "FY%s · %s" % (str(self.fiscal_year)[-2:], name)

    @property
    def picker_label(self):
        """
        How this request reads in the reimbursement picker.

        The year and what SGA still owes are on it because a reimbursement
        names the request it repays, and the one still owed money is nearly
        always the one being repaid. A budget says what SGA has deposited for
        it instead, as SGA deposits a budget rather than paying it back.
        """
        status = self.deposit_status if self.is_budget else self.reimbursement_status
        if not status.startswith('SGA'):
            status = status[:1].lower() + status[1:]
        return "%s · %s" % (self.short_label, status)


@reversion.register(follow=['funding_request'])
class BudgetCategory(models.Model):
    """
    A group of a budget's lines, named by the Treasurer.

    A budget can run to a hundred lines, many of them alike, so the
    Treasurer makes categories for each budget and nests its lines under them,
    one level deep, the way a project's parts sit under it. They are nothing
    to do with :class:`SpendCategory`, which says what money was spent on
    across the whole ledger; a line has one of each.
    """
    funding_request = models.ForeignKey(FundingRequest, on_delete=models.CASCADE,
                                        related_name='budget_categories')
    name = models.CharField(max_length=96)
    sort_order = models.PositiveIntegerField(default=0, verbose_name="Order")

    class Meta:
        ordering = ('sort_order', 'name', 'pk')
        verbose_name = "budget category"
        verbose_name_plural = "budget categories"
        constraints = [
            models.UniqueConstraint(fields=('funding_request', 'name'),
                                    name='finance_budget_category_name_unique'),
        ]

    def __str__(self):
        return self.name


class FRLineItemQuerySet(models.QuerySet):
    """ Annotations for the funding request pickers and burndown bars. """

    def with_spend(self):
        """ Pre-compute what each line has spent, for pickers that show it. """
        return self.annotate(_allocated_total=Coalesce(
            Sum('allocations__amount'),
            Value(Decimal('0.00')),
            output_field=models.DecimalField(max_digits=12, decimal_places=2)))

    def chargeable(self):
        """
        Lines SGA has approved money for. A line pending SGA approval, or
        one SGA denied ($0), has nothing to charge to.
        """
        return self.filter(amount_awarded__gt=0)


@reversion.register(follow=['funding_request'])
class FRLineItem(models.Model):
    """
    A single line inside a funding request or a budget. Balances are live.

    Registered with reversion in its own right: :class:`FundingRequest` follows
    ``line_items``, and reversion refuses to serialize a followed model it does
    not know about. Following the parent back means editing one line records the
    whole request, so a version can be restored as a complete set.
    """
    funding_request = models.ForeignKey(FundingRequest, on_delete=models.CASCADE,
                                        related_name='line_items')
    name = models.CharField(max_length=192)
    description = models.TextField(
        blank=True,
        help_text="What this line covers, in the words used on the SGA request")
    amount_requested = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.00'))], verbose_name="Requested",
        help_text="What LNL asked SGA for on this line.")
    # Blank is a line pending SGA approval, which is not the same as $0: a
    # line SGA denied. See FundingRequest.approved_known.
    amount_awarded = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.00'))], verbose_name="Approved",
        help_text="What SGA approved. Leave blank while the line is pending SGA approval; enter 0 "
                  "if SGA denied it.")
    lnl_spend_category = models.ForeignKey(
        SpendCategory, on_delete=models.PROTECT, null=True, blank=True,
        related_name='fr_line_items', verbose_name="Expected spend category")
    sort_order = models.PositiveIntegerField(default=0)

    # -- budget lines only ---------------------------------------------------
    # The line's own number from SGA, which SGA calls its Request ID. Kept as
    # ``number`` here: ``request_id`` would read as a key to a request.
    number = models.CharField(
        max_length=4, blank=True, verbose_name="Request ID",
        validators=[RegexValidator(BUDGET_LINE_NUMBER.pattern,
                                   "A budget line's Request ID is four digits, like 4521.")],
        help_text="A budget line's four-digit Request ID, as SGA gives it. Workday memos quote "
                  "it: Velcro restock, consumables, (4521).")
    is_projection = models.BooleanField(
        default=False, verbose_name="Projection",
        help_text="A budget line's side. A funding request's lines are on its request's side.")
    category = models.ForeignKey(
        BudgetCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name='lines',
        help_text="The category a budget line is nested under.")
    undergraduates = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Undergraduates who benefited",
        help_text="SGA's Budget Report Form asks for it for each line.")

    objects = FRLineItemQuerySet.as_manager()

    class Meta:
        ordering = ('sort_order', 'pk')
        verbose_name = "funding request line item"

    def __str__(self):
        return "%s – %s" % (self.funding_request.name, self.name)

    def clean(self):
        """
        Keep a line on its side once anything is charged to it. Each entry took
        its side from the line when it was saved, and moving them all would
        reach into settled entries, closed years included.
        """
        super().clean()
        if self.pk is None:
            return
        saved = FRLineItem.objects.filter(pk=self.pk).values_list('is_projection', flat=True).first()
        if saved is not None and saved != self.is_projection and self.allocations.exists():
            raise ValidationError({'is_projection': (
                "Money is already charged to this line, and each entry took its side from the "
                "line, so the side can't change here. To move it with its money, open the line "
                "on the budget's page and use “Move this line to %s”."
                % ('Projection' if self.is_projection else 'Event Production'))})

    @property
    def spent(self):
        """
        Positive figure. Expenses are stored negative and refunds positive, so a
        return credit mathematically restores this line's balance for free.

        Uses :meth:`FRLineItemQuerySet.with_spend` if the row was loaded through
        it: the allocation picker puts this figure on every option, which would
        otherwise be a query per line per form per row of the queue.
        """
        annotated = getattr(self, '_allocated_total', None)
        if annotated is not None:
            return -money(annotated)
        return -money(self.allocations.aggregate(t=Sum('amount'))['t'])

    @property
    def is_budget_line(self):
        """ Whether this line is a budget's. """
        return self.funding_request.is_budget

    @property
    def side_is_projection(self):
        """
        The side spending charged to this line is on: a budget line's own, a
        funding request line's request's.
        """
        if self.funding_request.is_budget:
            return self.is_projection
        return self.funding_request.is_projection

    @property
    def is_waiting(self):
        """ Whether the line is pending SGA approval: no approved amount yet. """
        return self.amount_awarded is None

    @property
    def is_turned_down(self):
        """ Whether SGA denied the line: approved at $0. """
        return self.amount_awarded is not None and money(self.amount_awarded) == ZERO

    @property
    def remaining(self):
        """
        What is left on this line. Negative means it is overspent; ``None``
        while it is pending SGA approval, as there is nothing to be left of yet.
        """
        if self.amount_awarded is None:
            return None
        return self.amount_awarded - self.spent

    @property
    def percent_spent(self):
        """ Spend on this line as a clamped 0-100 integer. """
        if not self.amount_awarded:
            return 0
        return max(0, min(100, int(round(self.spent / self.amount_awarded * 100))))

    @property
    def is_overspent(self):
        """ Whether more has been charged here than was approved. """
        remaining = self.remaining
        return remaining is not None and remaining < 0

    @property
    def overspent_by(self):
        """ How far over, as a positive figure; zero when within what was approved. """
        return -self.remaining if self.is_overspent else Decimal('0.00')

    @property
    def balance_label(self):
        """ ``$120.00 left``, or ``OVER by $29.00`` rather than a negative. """
        if self.is_waiting:
            return "pending SGA approval"
        if self.is_turned_down and not self.spent:
            return "denied by SGA"
        remaining = self.remaining
        if remaining < 0:
            return "OVER by %s" % dollars(-remaining)
        return "%s left" % dollars(remaining)

    @property
    def label(self):
        """ A budget line leads with its number: ``4521 Gaff tape``. """
        return "%s %s" % (self.number, self.name) if self.number else self.name

    @property
    def nested_label(self):
        """
        How this line reads in a line picker, indented under its request::

            FY26 · F.26.6 A Term Films
                └ Film Rights · $5,000.00 left

        The request heading carries the year, so the line itself only has to
        say what it is for and what is left: the remaining balance because
        pushing a line past its award is easy to do without noticing. A budget
        line leads with its Request ID, under its category's heading::

            FY27 · Budget · Consumables
                └ 4521 Gaff tape · $120.00 left
        """
        return nested_option_label('%s · %s' % (self.label, self.balance_label), 1)

    @property
    def picker_label(self):
        """
        How this line reads on its own, where its request is not beside it:
        a suggestion offered under the box, say.

        The fiscal year and the remaining balance are both on the label because
        both are things you can get wrong without noticing: charging FY26 money
        to an FY25 request, or pushing a line past its award.
        """
        return "%s · %s · %s" % (self.funding_request.short_label, self.label,
                                 self.balance_label)


class LineTotals:
    """
    The figures of a set of lines (a budget's, one side of it, one category
    of it) under the same names :class:`FundingRequest` gives its own, so a
    template shows either without knowing which it has.

    ``lines`` should come through :meth:`FRLineItemQuerySet.with_spend`, or
    each line's spend is a query of its own.
    """

    def __init__(self, lines):
        self.lines = list(lines)
        self.line_count = len(self.lines)
        self.waiting_count = sum(1 for line in self.lines if line.is_waiting)
        self.requested_missing_count = sum(1 for line in self.lines
                                           if line.amount_requested is None)
        self.total_requested = sum((money(line.amount_requested) for line in self.lines
                                    if line.amount_requested is not None), ZERO)
        self.total_awarded = sum((money(line.amount_awarded) for line in self.lines
                                  if line.amount_awarded is not None), ZERO)
        self.total_spent = sum((line.spent for line in self.lines), ZERO)

    @classmethod
    def for_side(cls, lines, projection):
        """
        The figures of the ``lines`` on one side: Projection's (``True``),
        Event Production's (``False``) or all of them (``None``, the filter
        bar's Both). ``None`` when there are lines but none on that side, so
        a budget with nothing there is left off the list.
        """
        if projection is None:
            return cls(lines)
        side = [line for line in lines if line.is_projection == projection]
        if lines and not side:
            return None
        return cls(side)

    approved_known = FundingRequest.approved_known
    total_remaining = FundingRequest.total_remaining
    requested_known = FundingRequest.requested_known
    percent_spent = FundingRequest.percent_spent
    is_overspent = FundingRequest.is_overspent
