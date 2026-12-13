"""
What a charge line is: its kind, and for gear its equipment type, decided by the rules people edit.

A **charge line** is anything on an event or a bill that is not a service or an extra: a rental (``events.Rental``), a
one-off charge (``events.EventArbitrary``), a charge on a multi-bill that belongs to none of its events
(``finance.MultiBillingCharge``), or the rental fee, which is worked out and never stored. :class:`ChargeLine` is one of
them in the same shape, whatever it came from.

The rules (``ClassificationRule``) are read in two passes, both in order of priority:

* **The kind.** The first active rule that matches and names a kind decides it. With none, the kind marked
  ``fallback`` (Other charge).
* **The equipment type**, only for a kind that takes one. A matching rule that names a type and doesn't ``collect``
  decides it, the first in order winning. Otherwise every matching ``collect`` rule is gathered, in order: one type found is the type; more than
  one is a mixed package, unless every other type found ``goes with`` the first (a lighting package with its own power
  cable is lighting). With none, the type marked ``fallback`` (Other).

Classifying writes nothing. :func:`ensure_classified` keeps the stored rows in step: it creates or updates rows a rule
decided, and never touches one a person set or accepted (A12 in the plan).
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from analytics.models import (ChargeClassification, ChargeKind, ClassificationRule, EquipmentType)

ZERO = Decimal('0.00')


@dataclass
class ChargeLine:
    """One charge line, from whichever source. ``row`` is the stored row (``None`` for the rental fee)."""
    source: str
    item: str
    amount: Decimal
    row: object = None
    event: object = None
    bill: object = None
    event_name: str = ''
    event_kind_id: int = None
    is_rental: bool = False
    vendor: object = None
    classification: object = None
    splits: list = field(default_factory=list)
    # What it is, and where that came from: 'auto' or 'hand' for a stored row, or the rules' answer, not saved.
    kind: object = None
    equipment_type: object = None
    decided_by: str = ''
    # The event it counts with, and the fiscal year it counts in (analytics.facts sets these).
    fact: object = None
    fiscal_year: int = None

    @property
    def key(self):
        """``(source, pk)``, or for the rental fee ``('rental-fee', event pk)``."""
        return (self.source, self.row.pk if self.row is not None else self.event.pk)


@dataclass
class Decision:
    """What the rules make of a line."""
    kind: object
    equipment_type: object = None
    rule: object = None


def _amount(price, quantity):
    """Price times quantity as a Decimal: a row just made from strings hasn't been turned into numbers yet."""
    return Decimal(str(price)) * int(quantity)


def _event_kind_id(event):
    return getattr(event, 'kind_id', None)


def line_for_rental(rental, event=None):
    event = event or rental.event
    return ChargeLine(ChargeClassification.RENTAL, rental.name, _amount(rental.cost, rental.quantity), rental, event,
                      event_name=event.event_name, event_kind_id=_event_kind_id(event), is_rental=True,
                      vendor=rental.vendor)


def line_for_oneoff(oneoff, event=None):
    event = event or oneoff.event
    return ChargeLine(ChargeClassification.ONEOFF, oneoff.key_name, _amount(oneoff.key_value, oneoff.key_quantity),
                      oneoff, event, event_name=event.event_name, event_kind_id=_event_kind_id(event))


def multibill_charge_amount(charge, prices=None):
    """What a multi-bill charge comes to, its rental fee left out (that is a line of its own). A percentage is of the
    bill's events, priced as the bill prices them (``finance.calculators.event_prices``)."""
    if charge.kind == charge.PERCENT:
        from finance.calculators import event_prices
        bill = charge.multibilling
        events = list(bill.events.all())
        prices = event_prices([event.pk for event in events], prices)
        total = sum((prices.get(event.pk, ZERO) for event in events), ZERO)
        return charge.amounts(total)[0]
    return charge.amounts(ZERO)[0]


def line_for_multibill_charge(charge, prices=None):
    bill = charge.multibilling
    return ChargeLine(ChargeClassification.MULTIBILL, charge.description, multibill_charge_amount(charge, prices),
                      charge, bill=bill, event_name=bill.name or '', is_rental=charge.kind == charge.RENTAL)


def line_for_stored(row):
    """The line for a stored rental, one-off or multi-bill charge."""
    from events.models import EventArbitrary, Rental
    if isinstance(row, Rental):
        return line_for_rental(row)
    if isinstance(row, EventArbitrary):
        return line_for_oneoff(row)
    return line_for_multibill_charge(row)


def stored_lines(everything=False):
    """Every rental, one-off charge and multi-bill charge as a line; without ``everything``, only those with no
    classification yet."""
    from events.models import EventArbitrary, Rental
    from finance.models import MultiBillingCharge
    rentals = Rental.objects.select_related('event', 'vendor')
    oneoffs = EventArbitrary.objects.select_related('event')
    charges = MultiBillingCharge.objects.select_related('multibilling')
    if not everything:
        rentals = rentals.filter(classification__isnull=True)
        oneoffs = oneoffs.filter(classification__isnull=True)
        charges = charges.filter(classification__isnull=True)
    prices = {}
    lines = [line_for_rental(row) for row in rentals] + [line_for_oneoff(row) for row in oneoffs]
    return lines + [line_for_multibill_charge(row, prices) for row in charges]


class Rules(object):
    """Every active rule, and the kinds and types code has to pick itself, read once."""

    def __init__(self):
        self.rules = list(ClassificationRule.objects.filter(active=True)
                          .select_related('kind', 'equipment_type').order_by('priority', 'pk'))
        for rule in self.rules:
            rule.compiled = re.compile(rule.pattern, re.IGNORECASE) if rule.pattern else None
        self.kinds = {kind.purpose: kind for kind in ChargeKind.objects.exclude(purpose='')}
        self.types = {kind.purpose: kind for kind in EquipmentType.objects.exclude(purpose='')}
        self.goes_with = {}
        for kind in EquipmentType.objects.prefetch_related('goes_with'):
            self.goes_with[kind.pk] = {other.pk for other in kind.goes_with.all()}

    @property
    def rental_fee_kind(self):
        return self.kinds.get(ChargeKind.RENTAL_FEE)

    def decide(self, line):
        kind_rule = next((rule for rule in self.rules if rule.kind_id and rule.matches(line)), None)
        kind = kind_rule.kind if kind_rule else self.kinds.get(ChargeKind.FALLBACK)
        if kind is None or not kind.takes_equipment_type:
            return Decision(kind, None, kind_rule)
        return Decision(kind, self.equipment_type_of(line), kind_rule)

    def equipment_type_of(self, line):
        matching = [rule for rule in self.rules if rule.equipment_type_id and rule.matches(line)]
        decided = next((rule for rule in matching if not rule.collect), None)
        if decided is not None:
            return decided.equipment_type
        found = []
        for rule in matching:
            if rule.equipment_type not in found:
                found.append(rule.equipment_type)
        if not found:
            return self.types.get(EquipmentType.FALLBACK)
        first = found[0]
        if len(found) == 1 or all(other.pk in self.goes_with.get(first.pk, ()) for other in found[1:]):
            return first
        return self.types.get(EquipmentType.MIXED, first)


def classify(line, rules=None):
    """What the rules make of ``line``: a :class:`Decision`. Writes nothing."""
    return (rules or Rules()).decide(line)


def _row_filter(line):
    return {line.source: line.row}


def ensure_classified(lines, rules=None, dry_run=False):
    """Create or update the stored classification of each stored line a rule decides, and return what changed as
    ``(line, before, after)``. A row a person set (``hand``) or accepted (``reviewed``) is never touched."""
    rules = rules or Rules()
    changed = []
    with transaction.atomic():
        for line in lines:
            if line.row is None:
                continue
            decision = rules.decide(line)
            if decision.kind is None:
                continue
            row = ChargeClassification.objects.filter(**_row_filter(line)).first()
            if row is not None and (row.source == ChargeClassification.HAND or row.reviewed):
                continue
            after = (decision.kind.pk, getattr(decision.equipment_type, 'pk', None),
                     getattr(decision.rule, 'pk', None))
            before = (row.kind_id, row.equipment_type_id, row.rule_id) if row is not None else None
            if before == after:
                continue
            changed.append((line, before, decision))
            if dry_run:
                continue
            if row is None:
                row = ChargeClassification(**_row_filter(line))
            row.kind, row.equipment_type, row.rule = decision.kind, decision.equipment_type, decision.rule
            row.source = ChargeClassification.AUTO
            row.save()
        if dry_run:
            transaction.set_rollback(True)
    return changed
