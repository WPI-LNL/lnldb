"""Every charge on events, and what each was for.

The rules (``ChargeRule``) are read in order, twice. **The kind** is the first match's that names one, else the kind marked
for charges no rule places. **The equipment type**, only for a kind that is gear, is the first match's that decides alone.
With none, the words that match are gathered: one type is the type, and several are a mixed charge, unless the others go
with the first. A charge above zero on an event whose kind is priced by its gear is LNL's own gear rented out, whatever
it is called, unless it is a sub-rental. What a person said (``ChargeChoice``) comes before all of it. Working this out
writes nothing.

The Money tab's *Sub-rentals* and *Buy or rent* (``money.py``), the Sub-rentals and other charges report and the workbook read these. A person
sorts them in ``charge_views.py``.
"""
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Min
from django.utils import timezone

from events.models import BaseEvent, EventArbitrary, PullItem, Rental
from events.states import WENT_AHEAD
from finance.calculators import event_prices
from finance.models import ZERO, MultiBilling, MultiBillingCharge, fiscal_year_for, money, started_between
from finance.reports import plural

from .charts import day_of, narrowing
from .models import ChargeChoice, ChargeKind, ChargeRule, EquipmentType

#: The three tables of charges a person can say something about, by the name each has in an address and on ``ChargeChoice``.
TABLES = {'rental': Rental, 'oneoff': EventArbitrary, 'multibill': MultiBillingCharge}
#: What a charge with no kind is counted under: no rule placed it, and the kind for that is gone from the admin.
NO_KIND = 'No kind'


@dataclass
class Charge:
    """One charge, wherever it is. ``source`` is what it is to a rule (``rental``, ``oneoff``, ``multibill``, ``fee`` or
    ``gear``). ``table`` and ``pk`` name its row: a rental on a multi-bill is a ``rental`` in the ``multibill`` table. One
    with no ``pk`` can't be changed here. ``explained`` says a person wrote why its parts don't add up."""
    source: str
    item: str
    amount: Decimal
    event: str
    event_pk: int = None
    day: object = None
    by_gear: bool = False
    table: str = ''
    pk: int = None
    kind: object = None
    equipment: object = None
    chosen: bool = False
    explained: bool = False
    splits: list = field(default_factory=list)

    @property
    def year(self):
        return fiscal_year_for(self.day)

    @property
    def is_hired(self):
        """Whether it is gear hired in, which buy or rent weighs."""
        return self.kind is not None and self.kind.purpose == ChargeKind.Purpose.HIRED

    @property
    def parts(self):
        """Its equipment types and how much of it each was. Parts that don't add up leave the rest under its own type."""
        if not self.splits:
            return [(self.equipment, self.amount)]
        return self.splits + ([(self.equipment, self.rest)] if self.rest else [])

    @property
    def rest(self):
        """What its parts leave out of it."""
        return self.amount - sum((amount for _, amount in self.splits), ZERO)

    @property
    def unsure(self):
        """Whether a person should look: no rule placed it, it is several sorts of gear nobody has split, or its price
        has changed since it was split."""
        if self.pk is None:
            return False
        if self.chosen:
            return bool(self.splits and self.rest and not self.explained)
        return (self.kind is None or self.kind.purpose == ChargeKind.Purpose.UNKNOWN
                or self.equipment is not None and bool(self.equipment.purpose))


class Rules:
    """Every active rule and the rows code has to pick itself, read once."""

    def __init__(self):
        self.kinds = {kind.pk: kind for kind in ChargeKind.objects.all()}
        self.types = {row.pk: row for row in EquipmentType.objects.prefetch_related('goes_with')}
        self.goes_with = {pk: {other.pk for other in row.goes_with.all()} for pk, row in self.types.items()}
        self.rules = [(rule, self._words(rule.pattern), self._words(rule.event_pattern))
                      for rule in ChargeRule.objects.filter(active=True)]

    @staticmethod
    def _words(pattern):
        return re.compile(pattern, re.IGNORECASE) if pattern else None

    def kind_for(self, purpose):
        return next((kind for kind in self.kinds.values() if kind.purpose == purpose), None)

    def type_for(self, purpose):
        return next((row for row in self.types.values() if row.purpose == purpose), None)

    def _matches(self, charge):
        for rule, words, event_words in self.rules:
            if (rule.source and rule.source != charge.source or rule.credit and charge.amount >= 0
                    or words and not words.search(charge.item) or event_words and not event_words.search(charge.event)):
                continue
            yield rule

    def place(self, charge):
        """Say what a charge is, going by the rules."""
        found = list(self._matches(charge))
        if charge.by_gear and charge.amount > 0 and charge.source != 'rental':
            charge.kind = self.kind_for(ChargeKind.Purpose.OWN_GEAR)
        else:
            kind = next((rule.kind_id for rule in found if rule.kind_id), None)
            charge.kind = self.kinds.get(kind) or self.kind_for(ChargeKind.Purpose.UNKNOWN)
        if charge.kind is not None and charge.kind.takes_equipment:
            charge.equipment = self._equipment([rule for rule in found if rule.equipment_id])

    def _equipment(self, found):
        """The equipment type these rules, each of which names one, come to."""
        alone = next((rule for rule in found if not rule.is_word), None)
        if alone is not None:
            return self.types[alone.equipment_id]
        words = list(dict.fromkeys(rule.equipment_id for rule in found))
        if not words:
            return self.type_for(EquipmentType.Purpose.UNKNOWN)
        if set(words[1:]) <= self.goes_with[words[0]]:
            return self.types[words[0]]
        return self.type_for(EquipmentType.Purpose.MIXED) or self.types[words[0]]

    def follow(self, charge, choice):
        """Say what a charge is, as a person did."""
        charge.chosen, charge.explained = True, bool(choice.split_note)
        charge.kind, charge.equipment = self.kinds[choice.kind_id], self.types.get(choice.equipment_id)
        charge.splits = [(self.types[split.equipment_id], split.amount) for split in choice.splits.all()]


# ---------------------------------------------------------------------------
# Finding them
# ---------------------------------------------------------------------------

def _on_events(events):
    """The sub-rentals and one-off charges on these events."""
    about = ('event__event_name', 'event', 'event__datetime_start', 'event__kind__priced_by_gear')
    for table, columns in (('rental', ('name', 'cost', 'quantity')), ('oneoff', ('key_name', 'key_value', 'key_quantity'))):
        rows = TABLES[table].objects.filter(event__in=events.values('pk')).values_list('pk', *columns, *about)
        for pk, item, price, number, name, event, start, by_gear in rows:
            yield Charge(table, item, money(price * number), name, event, day_of(start), by_gear, table=table, pk=pk)


def _on_multibills(events):
    """The charges on multi-bills, each counted once, on the day of the bill's first event, and LNL's fees on the gear
    hired in there: ``(charges, fees)``."""
    first = dict(MultiBilling.objects.filter(charges__isnull=False).order_by().annotate(
        first=Min('events__datetime_start')).values_list('pk', 'first'))
    held = dict(events.filter(multibillings__in=first).values_list('multibillings', 'event_name'))
    rows = list(MultiBillingCharge.objects.filter(multibilling__in=held))
    totals = bill_totals({row.multibilling_id for row in rows if row.kind == row.PERCENT})
    charges, fees = [], []
    for row in rows:
        bill = row.multibilling_id
        amount, fee = row.amounts(totals.get(bill, ZERO))
        event, day = held[bill], day_of(first[bill])
        charges.append(Charge('rental' if row.kind == row.RENTAL else 'multibill', row.description, amount, event, day=day,
                              table='multibill', pk=row.pk))
        if fee:
            fees.append(Charge('fee', row.description, fee, event, day=day))
    return charges, fees


def bill_totals(bills):
    """What the events on each of these multi-bills come to, which a percentage on it is of. Priced all at once."""
    on = list(MultiBilling.objects.filter(pk__in=bills).order_by().values_list('pk', 'events')) if bills else []
    prices, totals = event_prices({event for _, event in on if event is not None}), Counter()
    for bill, event in on:
        totals[bill] += prices.get(event, ZERO)
    return totals


def _own_gear(events):
    """The priced lines of the pull lists of events priced by their gear."""
    for line in PullItem.objects.filter(event__in=events.values('pk'), event__kind__priced_by_gear=True,
                                        unit_price__isnull=False).select_related('event'):
        yield Charge('gear', line.item, money(line.totalcost), line.event.event_name, line.event_id,
                     day_of(line.event.datetime_start), True)


def _choices():
    """What people said about charges, by the table and id of each."""
    return {(table, getattr(choice, table + '_id')): choice
            for choice in ChargeChoice.objects.prefetch_related('splits')
            for table in TABLES if getattr(choice, table + '_id')}


def load(first, last, narrowed=()):
    """Every charge on the events held between two days, each placed by a person or by the rules. LNL's fee on what is
    hired in for one event isn't here: it is worked out from the show (``Work.rental_fee``)."""
    rules = Rules()
    events = BaseEvent.objects.filter(WENT_AHEAD, started_between(first, last), *narrowed, kind__counts_in_stats=True,
                                      datetime_start__lte=timezone.now()).order_by()
    on_bills, fees = _on_multibills(events)
    found = [*_on_events(events), *on_bills]
    choices = _choices()
    for charge in found:
        choice = choices.get((charge.table, charge.pk))
        if choice is None:
            rules.place(charge)
        else:
            rules.follow(charge, choice)
    for fee in fees:
        fee.kind = rules.kind_for(ChargeKind.Purpose.RENTAL_FEE)
    for charge in _own_gear(events):
        rules.place(charge)
        found.append(charge)
    return [charge for charge in found if charge.amount] + fees


def for_page(ask):
    """The charges of the fiscal years a page was asked for, narrowed as the rest of it is."""
    return load(ask.first_day, ask.today, narrowing(ask, ask.first_day))


# ---------------------------------------------------------------------------
# Adding them up
# ---------------------------------------------------------------------------

def hired_by_type(charges):
    """What gear hired in came to each fiscal year, by equipment type: ``{its name: {year: amount}}``."""
    found = defaultdict(Counter)
    for charge in charges:
        if charge.is_hired:
            for equipment, amount in charge.parts:
                found[str(equipment or 'No type')][charge.year] += amount
    return found


def to_sort(charges):
    """How many of these a person should look at, as a sentence, or '' for none."""
    unsure = sum(1 for charge in charges if charge.unsure)
    return plural(unsure, 'charge needs a person to say what it was for.',
                  'charges need a person to say what they were for.') if unsure else ''
