"""
Ways through the fixed rules.

A fixed rule (see :mod:`finance.checks`) stays a refusal because breaking it
would make lnldb's own figures contradict each other. Each one names another
way to record what happened, and that way has to exist on a page: the books
must never wait on someone with a shell on the server. Most ways through are
ordinary pages already -- *Mark unpaid*, *Undo No bill needed*, *Opening
balances*. Two were not, and live here:

* **Removing a Workday line.** A line is Workday's record and never changes.
  But an import can still be wrong -- the wrong file, a line read with its
  columns shifted, one doubled -- and the only way to take one out was
  ``hard_delete()`` or the ``repair_misaligned_imports`` command.
  :func:`remove_workday_line` does it from the line's page: its entries are
  withdrawn the way *Remove entry* withdraws one, then the line goes.
* **Moving a funding request, or a budget line, to the other side with its
  money.** A side is fixed once money is charged to it, because every entry
  took its side from it. Changing it meant moving every entry off, changing the
  side and moving them all back. :func:`move_side` does it in one step.

Both need a reason, and both are recorded as a
:class:`~finance.models.RuleOverride` (``line-removed``, ``side-moved``), so
they are on the Overrides report with who and why.
"""
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils.formats import date_format

from finance.models import (ZERO, FRLineItem, FundingRequest, ParsedTransaction, RuleOverride,
                            TransactionStatus, WorkdayTransaction, dollars, money)


def _closed_years(years):
    """ Which of ``years`` have been closed on the Balances tab, earliest first. """
    from finance.models import FiscalYearClose

    return sorted(FiscalYearClose.objects.filter(fiscal_year__in=set(years))
                  .values_list('fiscal_year', flat=True))


def _year_names(years):
    return ', '.join('FY%s' % str(year)[-2:] for year in years)


# ---------------------------------------------------------------------------
# Removing a Workday line
# ---------------------------------------------------------------------------

class LineRemoval(object):
    """
    What removing ``txn`` would do, for the page that asks first, and whether
    ``user`` may.
    """

    def __init__(self, txn, user):
        self.txn = txn
        self.entries = list(txn.slices.select_related('encumbrance', 'fund_source', 'fr_line_target')
                            .order_by('pk'))
        self.settled = [entry for entry in self.entries if entry.status == TransactionStatus.SETTLED]
        self.from_encumbrances = [entry for entry in self.entries if entry.encumbrance_id]
        self.closed_year = bool(_closed_years([txn.fiscal_year]))
        self.blocked = self._why_not(user)

    def _why_not(self, user):
        if not (user.has_perm('finance.import_workdaytransaction')
                and user.has_perm('finance.edit_subledger')):
            return "Removing a Workday line needs permission to import Workday exports."
        if self.settled and not user.has_perm('finance.settle_subledger'):
            return ("This line is settled, and you don't have permission to unsettle it, which "
                    "removing it would do.")
        mine = [entry.pk for entry in self.entries]
        refunded = (ParsedTransaction.objects.filter(refund_of__in=mine)
                    .exclude(parent_transaction=self.txn).select_related('parent_transaction').first())
        if refunded is not None:
            where = (refunded.parent_transaction.reference if refunded.parent_transaction_id
                     else 'an encumbrance')
            return ("A refund on %s gives money back to a purchase on this line. Change or remove "
                    "that refund first, then remove this line." % where)
        return None


def describe_line(txn):
    """ The line in words, for the record kept once it is gone. """
    parts = [date_format(txn.accounting_date, 'M j, Y'), dollars(txn.net_amount),
             txn.payee or txn.description, txn.reference]
    if txn.memo:
        parts.append('“%s”' % txn.memo[:120])
    return ' · '.join(part for part in parts if part)


def remove_workday_line(txn, reason, user):
    """
    Take a Workday line out of the ledger, as a bad import is undone.

    Each entry on it is withdrawn the way *Remove entry* withdraws one: an
    entry matched from an encumbrance goes back on it, a credit that put money
    back on an encumbrance takes it off again, and a bill marked paid from
    this payment is marked unpaid when what is left no longer covers it. Then
    the line is deleted (``hard_delete``) and a ``line-removed`` override
    records it, with ``reason``.

    Importing an export that has the line brings it back, as a new line: this
    undoes an import, it doesn't hide a charge Workday really has.

    :returns: what to tell the person, as a list of sentences.
    """
    from finance.billing import bills_paid_from, unpay_uncovered
    from finance.purchase_orders import take_back_from_encumbrance
    from finance.views.ingest import _put_back_on_encumbrance

    notes = []
    with transaction.atomic():
        RuleOverride.objects.create(
            content_type=ContentType.objects.get_for_model(WorkdayTransaction), object_id=txn.pk,
            rule='line-removed', message=describe_line(txn),
            fingerprint='%s|%s' % (txn.row_fingerprint, txn.fingerprint_ordinal),
            reason=reason, created_by=user)
        entries = list(txn.slices.select_related('encumbrance', 'refund_of').order_by('pk'))
        paid = bills_paid_from(entries)
        # A refund before the purchase it gives back to, or the database
        # refuses to orphan it.
        entries.sort(key=lambda entry: entry.refund_of_id is None)
        for entry in entries:
            if entry.encumbrance_id is not None:
                restored = _put_back_on_encumbrance(entry)
                notes.append("%s is encumbered again on “%s”."
                             % (dollars(abs(restored)), entry.encumbrance.description))
                continue
            taken, taken_from = take_back_from_encumbrance(entry)
            if taken:
                notes.append("%s is no longer encumbered on “%s”: this credit had put it back there."
                             % (dollars(taken), taken_from.description))
            entry.delete()
        WorkdayTransaction.objects.filter(pk=txn.pk).hard_delete()
        notes.extend(unpay_uncovered(paid, user))
    return notes


# ---------------------------------------------------------------------------
# Moving a request or a budget line to the other side, with its money
# ---------------------------------------------------------------------------

def side_name(is_projection):
    return 'Projection' if is_projection else 'Event Production'


class SideMove(object):
    """
    What moving ``record`` -- a funding request, or a budget's line -- to the
    other side would do, and whether ``user`` may.
    """

    def __init__(self, record, user):
        self.record = record
        if isinstance(record, FundingRequest):
            self.request = record
            self.now = record.is_projection
            self.entries = list(ParsedTransaction.objects.filter(
                _request_money(record)).select_related('parent_transaction').order_by('effective_date', 'pk'))
        else:
            self.request = record.funding_request
            self.now = record.is_projection
            self.entries = list(record.allocations.select_related('parent_transaction')
                                .order_by('effective_date', 'pk'))
        self.to = not self.now
        self.total = sum((money(entry.amount) for entry in self.entries), ZERO)
        self.settled = [entry for entry in self.entries if entry.status == TransactionStatus.SETTLED]
        self.closed_years = _closed_years(entry.fiscal_year for entry in self.entries)
        self.crossing = [entry for entry in self.entries if self._will_need_reason(entry)]
        self.blocked = self._why_not(user)

    @property
    def name(self):
        if isinstance(self.record, FundingRequest):
            return self.record.short_label
        return '%s, a line of %s' % (self.record.label, self.request.short_label)

    @property
    def closed_year_names(self):
        return _year_names(self.closed_years)

    def _will_need_reason(self, entry):
        """ Whether the entry will count on the other side from its account, which needs a reason. """
        parent = entry.parent_transaction
        if parent is None or parent.default_partition is None or not parent.crossing_requires_reason:
            return False
        return (parent.default_partition == 'projection') != self.to and not entry.audit_explanation

    def _why_not(self, user):
        if isinstance(self.record, FundingRequest) and self.record.is_budget:
            return "A budget has no side of its own: each of its lines has one. Move a line instead."
        if isinstance(self.record, FRLineItem) and not self.request.is_budget:
            return "A funding request's lines are on its request's side. Move the request instead."
        if not (user.has_perm('finance.manage_fundingrequest') and user.has_perm('finance.edit_subledger')):
            return "Moving it needs permission to edit funding requests and the ledger."
        if self.settled and not user.has_perm('finance.settle_subledger'):
            return ("Some of its entries are settled, and you don't have permission to change "
                    "settled entries.")
        return None


def _request_money(request):
    """ Everything that took its side from ``request``: spending on its lines, and SGA's payments for it. """
    from django.db.models import Q

    return Q(fr_line_target__funding_request=request) | Q(funding_request=request)


def move_side(record, reason, user):
    """
    Move a funding request, or a budget line, to the other side, and every
    entry that took its side from it with it.

    Each entry is saved again, which takes the new side from the request
    (:meth:`~finance.models.ParsedTransaction.save`). One that now counts on
    the other side from an account where that has to be explained -- 315-AG
    money counted as Event Production -- gets ``reason`` as its explanation, and
    that is recorded as it would be from the entry's own page. A
    ``side-moved`` override on the record says what moved, and why.

    :returns: the :class:`SideMove` it carried out.
    """
    from finance.checks import note_override, record_overrides

    with transaction.atomic():
        plan = SideMove(record, user)
        message = "Moved from %s to %s with %s entr%s, %s in all." % (
            side_name(plan.now), side_name(plan.to), len(plan.entries),
            'y' if len(plan.entries) == 1 else 'ies', dollars(plan.total))
        RuleOverride.objects.create(
            content_type=ContentType.objects.get_for_model(record), object_id=record.pk,
            rule='side-moved', message=message, fingerprint=side_name(plan.to),
            reason=reason, created_by=user)
        record.is_projection = plan.to
        record.save(update_fields=['is_projection'])
        crossing = {entry.pk for entry in plan.crossing}
        for entry in ParsedTransaction.objects.filter(pk__in=[e.pk for e in plan.entries]):
            if entry.pk in crossing:
                explanation = "Moved with %s: %s" % (plan.name, reason)
                entry.audit_explanation = explanation
                note_override(entry, 'partition-crossed',
                              "This is %s money counted as %s spending."
                              % (entry.parent_transaction.partition_code_label, side_name(plan.to)),
                              fingerprint='%s|%s' % (plan.to, ' '.join(entry.audit_explanation.split())),
                              reason=entry.audit_explanation)
            entry.save()
            if entry.pk in crossing:
                record_overrides([entry], reason, user, rules=())
    return plan
