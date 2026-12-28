"""
What a page of queue rows reads once for all of them, so each row's
suggestions ask the database nothing more.
"""
from django.db.models import Q
from django.utils.functional import cached_property

from data.dates import day_end, midnight
from events.states import NOT_OFF
from finance.models import Billing, MultiBilling, ParsedTransaction, money, started_between

from finance.suggestions.events import event_names_from_transaction, event_names_in_expense_memo, isd_number_of
from finance.suggestions.refunds import _refund_range, _uncredited


def _same_to_the_database(stored, asked):
    """
    Whether the database's ``iexact`` holds ``stored`` equal to ``asked``:
    ``None`` when only it can say. Every database holds a text equal to
    itself, and two of plain letters that differ by more than their capitals
    apart. The rest is each one's own to say: MySQL takes an accent for the
    same letter where SQLite does not, and a collation can be set to tell a
    capital from a small letter.
    """
    if stored == asked:
        return True
    if stored.isascii() and asked.isascii() and stored.lower() != asked.lower():
        return False
    return None


class Candidates:
    """
    What the suggesters look up for a page of bank lines, read once for the
    page. Alone, each line asks which events its memo names, which bills have
    its ISD number or its amount and which purchases it reverses: four or five
    queries a line, nearly all of which find nothing.

    Each answer is the one the line's own query gives. Where that can't be
    said without asking (a name that differs from an event's only by its
    capitals or has a letter outside ASCII, two events equally near, a number
    on two bills) the answer is ``None`` and the
    suggester asks for itself, so the database's own rules and order decide
    as they would alone. A line that isn't one of ``transactions`` is asked
    for by itself too.
    """

    #: Names in one query: each is a comparison, and SQLite reads no more than 1,000 joined by OR.
    NAMES_A_QUERY = 200

    def __init__(self, transactions):
        self.transactions = list(transactions)
        self._between = {}

    @cached_property
    def _names(self):
        """ Every event name a line's memo might hold, as the suggesters read them. """
        names = set()
        for txn in self.transactions:
            names.update(event_names_from_transaction(txn) if txn.net_amount > 0 else
                         event_names_in_expense_memo(txn) if txn.net_amount < 0 else ())
        return names

    @cached_property
    def _named(self):
        """ The events any of those names is the name of, whenever they ran. """
        from events.models import BaseEvent

        names, found = sorted(self._names), {}
        for start in range(0, len(names), self.NAMES_A_QUERY):
            named = Q()
            for name in names[start:start + self.NAMES_A_QUERY]:
                named |= Q(event_name__iexact=name)
            for event in (BaseEvent.objects.filter(named, NOT_OFF, kind__counts_in_stats=True)
                          .select_related('billing_org')):
                found[event.pk] = event
        return list(found.values())

    def events_named(self, names, days, closest):
        """
        The events one of ``names`` is the name of, case aside, that started
        in ``days`` (a first and last day, or ``None`` for any day), or
        ``None`` to ask the database: for a name it has not looked up, one
        only the database can compare, or two events ``closest`` ranks the
        same, which its order would settle.
        """
        if not self._names.issuperset(names):
            return None
        first, last = (midnight(days[0]), day_end(days[1])) if days else (None, None)
        found = []
        for event in self._named:
            same = [_same_to_the_database(event.event_name, name) for name in names]
            if True not in same:
                if None in same:
                    return None
                continue
            if days is None or (event.datetime_start is not None and first <= event.datetime_start < last):
                found.append(event)
        ranks = sorted(closest(event) for event in found)
        return None if len(ranks) > 1 and ranks[0] == ranks[1] else found

    def events_between(self, days):
        """ The events that started in ``days`` with their hired gear, read once for each stretch of days. """
        from events.models import BaseEvent

        if days not in self._between:
            self._between[days] = list(
                BaseEvent.objects.filter(started_between(*days), NOT_OFF, kind__counts_in_stats=True)
                .prefetch_related('rentals'))
        return self._between[days]

    @cached_property
    def _numbered(self):
        """ ``{ISD number: [bill or multi-bill]}`` for the numbers the lines name, or ``None`` when one can't be placed. """
        bills = {isd_number_of(txn): [] for txn in self.transactions if txn.net_amount > 0}
        bills.pop('', None)
        if bills:
            for bill in (*Billing.objects.filter(isd_number__in=list(bills)).select_related('event'),
                         *MultiBilling.objects.filter(isd_number__in=list(bills)).prefetch_related('events')):
                if bill.isd_number not in bills:
                    # Equal to the database and not here (MySQL sets a trailing space aside).
                    return None
                bills[bill.isd_number].append(bill)
        return bills

    def bills_numbered(self, number):
        """ The one bill with this ISD number, or none, as a list; ``None`` to ask the database, as for two. """
        bills = (self._numbered or {}).get(number)
        return None if bills is None or len(bills) > 1 else bills

    @cached_property
    def _multibills(self):
        amounts = {money(txn.net_amount) for txn in self.transactions if txn.net_amount > 0}
        return list(MultiBilling.objects.filter(amount__in=amounts).prefetch_related('events')) if amounts else []

    def multibills_for(self, amount):
        """ Every multi-bill for exactly ``amount``, with its events. """
        if not any(money(txn.net_amount) == amount for txn in self.transactions):
            return list(MultiBilling.objects.filter(amount=amount).prefetch_related('events'))
        return [bill for bill in self._multibills if money(bill.amount) == amount]

    @cached_property
    def _reversed(self):
        """ The uncredited entries whose line has the memo of one of these credits and the amount of one, newest first. """
        memos = {(txn.memo or '').strip() for txn in self.transactions if txn.net_amount > 0} - {''}
        if not memos:
            return []
        same = Q()
        for memo in sorted(memos):
            same |= Q(parent_transaction__memo__iexact=memo)
        amounts = {-money(txn.net_amount) for txn in self.transactions if txn.net_amount > 0}
        return list(_uncredited(ParsedTransaction.objects
                                .filter(same, parent_transaction__isnull=False, amount__in=amounts)
                                .select_related('parent_transaction').order_by('-effective_date', '-pk')))

    def reversals_of(self, txn, memo):
        """
        The entries :func:`_exact_reversals` reads for a credit with this
        memo, newest first, or ``None`` to ask the database.
        """
        if not any(txn is each for each in self.transactions):
            return None
        first, last = _refund_range(txn)
        amount, found = -money(txn.net_amount), []
        for entry in self._reversed:
            same = _same_to_the_database(entry.parent_transaction.memo, memo)
            if same is None:
                return None
            if (same and money(entry.amount) == amount and first <= entry.effective_date <= last
                    and entry.parent_transaction_id != txn.pk):
                found.append(entry)
        return found
