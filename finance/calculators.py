"""
Derived figures: the dashboard's, each event's, and what LNL is owed.

The dashboard's figures take the same ``(fiscal_year, is_projection)`` pair the
global filter bar produces, so every widget on the page answers the same
question for the same slice of the ledger. The rest are about one thing rather
than one year: what an event was billed, received and cost
(:func:`event_financials`, and :func:`event_pnl_rows` for the Events tab), and
what SGA and clients owe today (:func:`sga_receivables`,
:func:`billing_receivables`). The reports and the events app's own Billing
tab read the same functions, so a figure means the same thing wherever it
appears.
"""
import datetime
import logging
from collections import OrderedDict, namedtuple
from decimal import Decimal
from itertools import chain

from django.db.models import Count, Max, Prefetch, Q, Sum, prefetch_related_objects
from django.db.models.functions import TruncMonth
from django.utils import timezone

from finance.models import (ZERO, Billing, ClientType, FundBehaviour, FundingRequest, MultiBilling,
                            ParsedTransaction, as_lists, books_start_date, client_of, client_type_for,
                            fiscal_year_bounds, held, local_day, money, no_bill_needed_for, request_charges,
                            service_colors, started_between)
from events.states import NOT_OFF, OFF

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Palette
#
# A colorblind-safe qualitative ramp for anything open-ended: clients and
# projects cycle through it by rank. Spend categories carry their own color on
# the SpendCategory row so the Treasurer can recolor a slice from the admin,
# and it stays the same slice on every chart. No purple: it means Projection
# (DESIGN.md, "The two sides").
# ---------------------------------------------------------------------------

SERIES_COLORS = (
    '#4E79A7', '#F28E2B', '#59A14F', '#E15759', '#8A8D2F',
    '#76B7B2', '#EDC948', '#9C755F', '#FF9DA7', '#86BCB6',
)

FALLBACK_COLOR = '#BAB0AC'

# Service colors come from finance.models.service_colors(): defaults for
# Lighting, Sound and Projection, overridden by any row in the ServiceColor
# table (keyed to the events app's own Category rows). A category in neither
# falls back to the ramp above, so adding a service needs no code and no data.

CLIENT_TYPE_COLORS = {
    ClientType.STUDENT_ORG: '#59A14F',
    ClientType.DEPARTMENT: '#4E79A7',
    ClientType.INTERNAL: '#8A8D2F',
    ClientType.UNKNOWN: FALLBACK_COLOR,
}


def series_color(index):
    """
    The ramp color for the ``index``-th series, wrapping when it runs out.

    Callers pass a rank, not an id, so the biggest slice is always the same
    color from one page load to the next.
    """
    return SERIES_COLORS[index % len(SERIES_COLORS)]


def _scoped(queryset, fiscal_year=None, is_projection=None):
    """ Apply the global filter bar to a ParsedTransaction queryset. """
    if fiscal_year:
        start, end = fiscal_year_bounds(fiscal_year)
        queryset = queryset.filter(effective_date__range=(start, end))
    if is_projection is not None:
        queryset = queryset.filter(is_projection=is_projection)
    return queryset


def percent(part, whole):
    """
    ``part`` as a percentage of ``whole``, to one decimal place.

    A zero denominator yields ``0.0`` rather than raising: an empty year is a
    perfectly normal thing for the dashboard to be asked to draw.
    """
    if not whole:
        return Decimal('0.0')
    return (Decimal(part) / Decimal(whole) * 100).quantize(Decimal('0.1'))


# ---------------------------------------------------------------------------
# Spending by LNL category (the original pie)
# ---------------------------------------------------------------------------

def spend_by_category(fiscal_year=None, is_projection=None):
    """
    Spending grouped by LNL spend category. Positive figures, largest first,
    uncategorized excluded. An open encumbrance is not spending yet.
    """
    qs = _scoped(ParsedTransaction.objects.spending().exclude(lnl_spend_category__isnull=True),
                 fiscal_year, is_projection)

    # Name, slug and color all come from the category row, so renaming or
    # recoloring one in the admin flows straight through to the chart.
    rows = (qs.values('lnl_spend_category__slug', 'lnl_spend_category__name',
                      'lnl_spend_category__color')
              .annotate(total=Sum('amount')).order_by('total'))
    out = []
    for row in rows:
        amount = -money(row['total'])
        if amount <= 0:
            continue
        out.append({
            'key': row['lnl_spend_category__slug'],
            'label': row['lnl_spend_category__name'],
            'amount': amount,
            'color': row['lnl_spend_category__color'] or FALLBACK_COLOR,
        })
    grand = sum((r['amount'] for r in out), Decimal('0.00'))
    for row in out:
        row['percent'] = percent(row['amount'], grand)
    return out


# ---------------------------------------------------------------------------
# Cash flow over time
# ---------------------------------------------------------------------------

def cash_flow_by_month(fiscal_year=None, is_projection=None, months=12):
    """
    Money in and money out per calendar month, oldest first.

    When a fiscal year is selected the series covers exactly that year so the
    columns line up with the rest of the dashboard; otherwise it shows the last
    ``months`` months up to today.
    """
    qs = _scoped(ParsedTransaction.objects.all(), fiscal_year, is_projection)

    if fiscal_year:
        start, end = fiscal_year_bounds(fiscal_year)
    else:
        end = timezone.localdate()
        # Step back whole months rather than approximating with 31-day jumps,
        # which overshoots and yields months + 1 buckets.
        ordinal = end.year * 12 + (end.month - 1) - (months - 1)
        start = datetime.date(ordinal // 12, ordinal % 12 + 1, 1)
        qs = qs.filter(effective_date__range=(start, end))

    # Money in and money out are summed separately: netting them per month
    # would hide a month that had heavy activity in both directions.
    revenue_agg = (qs.revenue().annotate(month=TruncMonth('effective_date'))
                     .values('month').annotate(total=Sum('amount')))
    expense_agg = (qs.spending().annotate(month=TruncMonth('effective_date'))
                     .values('month').annotate(total=Sum('amount')))

    revenue_by = {r['month']: money(r['total']) for r in revenue_agg}
    expense_by = {r['month']: -money(r['total']) for r in expense_agg}
    # What SGA took back undoes income, so it comes off both in the month it left.
    for row in (qs.taken_back_by_sga().annotate(month=TruncMonth('effective_date'))
                  .values('month').annotate(total=Sum('amount'))):
        taken = -money(row['total'])
        revenue_by[row['month']] = revenue_by.get(row['month'], ZERO) - taken
        expense_by[row['month']] = expense_by.get(row['month'], ZERO) - taken

    buckets = OrderedDict()
    cursor = datetime.date(start.year, start.month, 1)
    last = datetime.date(end.year, end.month, 1)
    while cursor <= last:
        buckets[cursor] = {'label': cursor.strftime('%b %y'),
                           'revenue': Decimal('0.00'), 'expense': Decimal('0.00')}
        cursor = datetime.date(cursor.year + (cursor.month // 12), (cursor.month % 12) + 1, 1)

    for month, amount in revenue_by.items():
        key = month.date() if hasattr(month, 'date') else month
        if key in buckets:
            buckets[key]['revenue'] = amount
    for month, amount in expense_by.items():
        key = month.date() if hasattr(month, 'date') else month
        if key in buckets:
            buckets[key]['expense'] = amount

    out = list(buckets.values())
    for row in out:
        row['net'] = row['revenue'] - row['expense']
    return out


# ---------------------------------------------------------------------------
# Revenue analysis
#
# Revenue routing is per-entry and depends on the linked Event's client and
# services, which live on a polymorphic model. Rather than three separate
# query passes, one enriched pass feeds every revenue widget.
# ---------------------------------------------------------------------------

def _service_costs(event):
    """
    ``{category name: list price}`` for a show, used purely as relative weights.

    List price (``Service.base_cost``) is deliberate: the pricelist lookup on
    ``ServiceInstance.cost`` issues a query per instance, and only the ratio
    between services matters here.
    """
    costs = {}
    instances = getattr(event, 'serviceinstance_set', None)
    if instances is not None:
        for instance in instances.all():
            service = instance.service
            if service is None:
                continue
            name = service.category.name if service.category_id else 'Other'
            costs[name] = costs.get(name, Decimal('0.00')) + (service.base_cost or Decimal('0.00'))
    if costs:
        return costs

    # Legacy Event: one flat service per slot.
    for attr, label in (('lighting', 'Lighting'), ('sound', 'Sound'), ('projection', 'Projection')):
        service = getattr(event, attr, None)
        if service is not None:
            costs[label] = costs.get(label, Decimal('0.00')) + (service.base_cost or Decimal('0.00'))
    return costs


def revenue_rows(fiscal_year=None, is_projection=None, prices=None):
    """
    Every revenue slice with its Event resolved to a concrete subclass.

    ``select_related`` on a polymorphic FK hands back base instances, which
    would hide ``Event2019.workday_fund``, so the events are re-fetched through
    the polymorphic manager and joined up in Python.

    A payment linked to a multi-bill is one row per event on the bill, each
    with its share (see :func:`multibill_income`), as if it had been split by
    hand. ``prices`` is as in :func:`event_pnl_rows`.
    """
    from events.models import BaseEvent

    scoped = _scoped(ParsedTransaction.objects.revenue(), fiscal_year, is_projection)
    entries = list(scoped.filter(linked_multibill__isnull=True).select_related('non_event_revenue_type'))
    shared = multibill_income(scoped, prices)
    event_ids = ({e.linked_event_id for e in entries if e.linked_event_id}
                 | {event.pk for _, event, _ in shared})

    events = {}
    if event_ids:
        qs = (BaseEvent.objects.filter(pk__in=event_ids)
              .select_related('billing_org')
              .prefetch_related('org', 'serviceinstance_set__service__category',
                                'billings', 'multibillings__org'))
        events = {event.pk: event for event in qs}

    rows = []
    for entry in entries:
        event = events.get(entry.linked_event_id)
        rows.append({'entry': entry, 'event': event, 'amount': entry.amount})
    for entry, event, share in shared:
        rows.append({'entry': entry, 'event': events.get(event.pk), 'amount': share})
    return rows


def revenue_by_client(fiscal_year=None, is_projection=None, limit=8, rows=None):
    """ Where the money came from, biggest first, with a rolled-up "Others". """
    rows = revenue_rows(fiscal_year, is_projection) if rows is None else rows

    totals, shows = {}, {}

    for row in rows:
        event = row['event']
        if event is not None:
            org = payer_of(event)
            label = org.retname if org else '(no client on file)'
        else:
            source = row['entry'].non_event_revenue_type
            label = str(source) if source else 'Other non-event'
        totals[label] = totals.get(label, Decimal('0.00')) + row['amount']
        shows[label] = shows.get(label, 0) + 1

    ordered = sorted(totals.items(), key=lambda kv: -kv[1])
    grand = sum(totals.values(), Decimal('0.00'))

    out = []
    for index, (label, amount) in enumerate(ordered[:limit]):
        out.append({'label': label, 'amount': amount, 'entries': shows[label],
                    'color': series_color(index), 'percent': percent(amount, grand)})

    remainder = ordered[limit:]
    if remainder:
        amount = sum((a for _, a in remainder), Decimal('0.00'))
        out.append({'label': '%s others' % len(remainder), 'amount': amount,
                    'entries': sum(shows[name] for name, _ in remainder),
                    'color': FALLBACK_COLOR, 'percent': percent(amount, grand)})
    return out


def client_type_breakdown(fiscal_year=None, is_projection=None, rows=None):
    """
    Clients by type (departments against student organizations), by revenue and by number of shows.

    Non-event revenue (SGA's payments, gifts) has no client and is excluded
    rather than silently bucketed as "Unknown".
    """
    rows = revenue_rows(fiscal_year, is_projection) if rows is None else rows

    totals = OrderedDict((k, Decimal('0.00')) for k in
                         (ClientType.STUDENT_ORG, ClientType.DEPARTMENT, ClientType.INTERNAL, ClientType.UNKNOWN))
    events_seen = {k: set() for k in totals}

    for row in rows:
        event = row['event']
        if event is None:
            continue
        kind = client_type_for(event)
        totals[kind] += row['amount']
        events_seen[kind].add(event.pk)

    grand = sum(totals.values(), Decimal('0.00'))
    out = []
    for kind, amount in totals.items():
        if amount == 0 and not events_seen[kind]:
            continue
        out.append({
            'key': kind,
            'label': ClientType(kind).label,
            'amount': amount,
            'shows': len(events_seen[kind]),
            'color': CLIENT_TYPE_COLORS.get(kind, FALLBACK_COLOR),
            'percent': percent(amount, grand),
        })
    return out


def service_mix(fiscal_year=None, is_projection=None, rows=None):
    """
    Revenue attributed to Lighting / Sound / Projection / other.

    A show's revenue is split across its service categories in proportion to
    their list prices, so a two-service show contributes to both rather than
    being filed under whichever service happens to be first. Shows with no
    recorded services are grouped as "Unspecified" instead of being dropped.
    """
    rows = revenue_rows(fiscal_year, is_projection) if rows is None else rows

    totals, shows = {}, {}
    for row in rows:
        event = row['event']
        if event is None:
            continue
        costs = _service_costs(event)
        if not costs:
            totals['Unspecified'] = totals.get('Unspecified', Decimal('0.00')) + row['amount']
            shows.setdefault('Unspecified', set()).add(event.pk)
            continue

        weight_total = sum(costs.values())
        names = list(costs.keys())
        for index, name in enumerate(names):
            if weight_total > 0:
                share = row['amount'] * (costs[name] / weight_total)
            else:
                share = row['amount'] / len(names)
            # Each share is rounded to the cent on its own, so a show's parts
            # can miss its total by a cent or two. Nothing absorbs the drift:
            # this feeds a chart of proportions, where a cent does not show.
            share = share.quantize(Decimal('0.01'))
            totals[name] = totals.get(name, Decimal('0.00')) + share
            shows.setdefault(name, set()).add(event.pk)

    ordered = sorted(totals.items(), key=lambda kv: -kv[1])
    grand = sum(totals.values(), Decimal('0.00'))
    out = []
    for index, (name, amount) in enumerate(ordered):
        out.append({
            'label': name,
            'amount': amount,
            'shows': len(shows[name]),
            'color': service_colors().get(name, series_color(index + 3)),
            'percent': percent(amount, grand),
        })
    return out


# ---------------------------------------------------------------------------
# What one event made or lost
#
# An event's P&L is what its linked entries say, set against what the events
# app says it was billed. Three things about it are decisions rather than
# arithmetic, and each is easy to get wrong:
#
# * **Which year.** An event belongs to the fiscal year it *ran* in, and all of
#   its entries come with it whenever they landed. A late-June show is billed
#   in July; filing its revenue and its rental under different years would
#   report half a show twice.
# * **What was billed.** The most recent bill, not the sum of them. A bill is
#   reissued when it was wrong, so two Billing rows for one show are usually
#   one bill and its correction. A multi-bill covers several shows with one
#   figure, so each show's share is split by what it would have cost alone.
# * **What counts as a cost.** Linked expenses that have reached Workday, net
#   of refunds. An encumbrance is reported beside it as *encumbered*, because it
#   is money not yet spent, and adding it in would show a loss that may never
#   happen.
#
# A cost filed to a fund SGA pays (a funding request, or a budget) is still
# a cost of the event, but it is not LNL's: SGA pays for it, whether before
# the spending or after. So a show with a $2,000 hire on a request and no bill
# has not lost $2,000. The margin is what came in less what LNL itself paid, and
# the part SGA paid for is reported beside it.
# ---------------------------------------------------------------------------

#: The three ways a linked entry can bear on an event (money in, a cost, an
#: encumbrance) as filters over ParsedTransaction, plus the pass-through
#: part of the costs. Kept in one place so the single-event figure and the
#: whole-year table cannot disagree about what a cost is.
_EVENT_REVENUE = Q(amount__gt=0, refund_of__isnull=True)
_EVENT_COST = Q(parent_transaction__isnull=False) & (Q(amount__lt=0) | Q(refund_of__isnull=False))
_EVENT_RESERVED = Q(parent_transaction__isnull=True, refund_of__isnull=True, amount__lt=0)
#: Everything an event has cost: spent, or encumbered and not charged yet.
EVENT_SPENDING = _EVENT_COST | _EVENT_RESERVED
_EVENT_PASSTHROUGH = _EVENT_COST & Q(lnl_spend_category__is_event_passthrough=True)

#: Funds whose money SGA provides for a purpose: a cost filed there is paid by
#: SGA rather than by LNL. Money that carries forward (Legacy, and
#: Projection's mandatory transfer) is LNL's own.
SGA_PAID_BEHAVIOURS = (FundBehaviour.REIMBURSED, FundBehaviour.RETURNS)
_PAID_BY_SGA = Q(fund_source__behaviour__in=SGA_PAID_BEHAVIOURS)
_EVENT_SGA_COST = _EVENT_COST & _PAID_BY_SGA
_EVENT_SGA_PASSTHROUGH = _EVENT_PASSTHROUGH & _PAID_BY_SGA


def _event_aggregates():
    """
    The sums an event's figures are built from, as keyword arguments to
    ``aggregate`` or ``annotate`` over its linked entries. One definition for
    the single event and the whole year, so the two cannot disagree.
    """
    return {
        'received': Sum('amount', filter=_EVENT_REVENUE),
        'costs': Sum('amount', filter=_EVENT_COST),
        'sga_costs': Sum('amount', filter=_EVENT_SGA_COST),
        'reserved': Sum('amount', filter=_EVENT_RESERVED),
        'passthrough': Sum('amount', filter=_EVENT_PASSTHROUGH),
        'sga_passthrough': Sum('amount', filter=_EVENT_SGA_PASSTHROUGH),
        'entries': Count('pk'),
    }


#: How each flag reads on screen.
EVENT_FLAGS = OrderedDict((
    ('loss', 'Cost LNL more than it brought in'),
    ('rental_under_billed', 'Rental cost more than was billed for it'),
    ('billed_not_received', 'Billed, not yet received'),
    ('received_without_bill', 'Received with no bill in lnldb'),
    ('not_marked_paid', 'Paid in full, bill not marked paid'),
    ('paid_not_received', 'Marked paid, no payment received'),
))

#: Where an event's bill stands, as the P&L and the event page say it.
PAYMENT_STATES = {
    'not_billed': 'Not billed',
    'not_billable': 'Not billable',
    'no_bill_needed': 'No bill needed',
    'awaiting': 'Billed, nothing received',
    'part': 'Part received',
    'paid': 'Received in full',
    'unbilled_income': 'Received, no bill',
}


def _event_sums(queryset):
    """ The sums an event's figures are built from, over its linked entries. """
    return queryset.aggregate(**_event_aggregates())


def multibill_shares(multibilling, prices=None):
    """
    ``{event pk: share}`` of one multi-bill, splitting its single figure.

    Weighted by what each show would have been billed on its own
    (``cost_total``), and split evenly when none of them has a price. The cents
    left over go to the shows that lost most to rounding, so the shares add up
    to the bill to the cent. The bill's own charges are in that figure, so they are shared
    out the same way.
    """
    return split_by_price(multibilling, money(multibilling.amount), prices)


def event_prices(event_ids, prices=None, loaded=()):
    """
    ``{event pk: price}``: what the events app charges for each event
    (``cost_total``, to the cent), added to ``prices`` and returned. An event
    already in ``prices`` is not priced again, so one dict can be handed
    around a page to price each event once. ``loaded`` is shows the caller has
    from :func:`finance.activity.priced_shows`, priced without loading them again.

    Pricing an event through the model costs a query or two for every service
    and extra on it, and a page that shares out every multi-bill prices
    hundreds. Here every price list is loaded once and each kind of event in
    one go with what it is priced from (:func:`finance.activity.priced_shows`),
    then priced in memory by :func:`finance.activity.event_price`: about a
    dozen queries however many events there are. A price that cannot be worked
    out is $0, not a crash on a finance page.
    """
    from finance.activity import Prices, event_price, priced_shows

    prices = Prices() if prices is None else prices
    wanted = set(event_ids) - set(prices)
    if not wanted:
        return prices
    book = prices.book
    loaded = [event for event in loaded if event.pk in wanted]
    for event in chain(loaded, priced_shows(Q(pk__in=wanted - {event.pk for event in loaded}))):
        try:
            prices[event.pk] = money(event_price(event, book))
        except Exception:
            # Not a crash on a page about other events too, but $0 is also its share of a multi-bill's payment
            logger.exception("Event %s could not be priced, so it counts as $0", event.pk)
            prices[event.pk] = ZERO
    for pk in wanted - set(prices):
        prices[pk] = ZERO
    return prices


def price_multibilled(events, prices, loaded=()):
    """
    Price at once every event on the multi-bill that stands for any of
    ``events`` (:func:`latest_bill`), into ``prices``, so sharing those bills
    out one event at a time asks nothing more of the database. ``events``
    come with ``billings`` and ``multibillings__events`` prefetched.
    ``loaded`` is as in :func:`event_prices`.
    """
    ids = set()
    for event in events:
        bill = latest_bill(event)
        if isinstance(bill, MultiBilling):
            ids.update(other.pk for other in bill.events.all())
    return event_prices(ids, prices, loaded)


def split_by_price(multibilling, amount, prices=None):
    """
    ``{event pk: share}`` of ``amount``, shared across a multi-bill's events
    the way :func:`multibill_shares` shares out the bill. ``prices`` is an
    :func:`event_prices` dict to read the events' prices from and add to.
    """
    from finance.activity import _allocate

    events = sorted(multibilling.events.all(), key=lambda e: e.pk)
    if not events:
        return {}
    prices = event_prices([event.pk for event in events], prices)
    weights = [max(prices.get(event.pk, ZERO), ZERO) for event in events]
    if not any(weights):
        # No event has a price: shared evenly.
        weights = [Decimal(1) for _ in events]
    amount = money(amount)
    # The cents go by largest remainder, so a free event gets exactly nothing.
    sign = -1 if amount < 0 else 1
    return {event.pk: sign * share
            for event, share in zip(events, _allocate(abs(amount), weights))}


#: A payment linked to a multi-bill or to one event: what makes income event billing.
_EVENT_INCOME = Q(linked_event__isnull=False) | Q(linked_multibill__isnull=False)


def multibill_income(entries, prices=None):
    """
    ``[(entry, event, share)]`` for each payment among ``entries`` linked to a
    multi-bill rather than to one event: a row for each event on the bill,
    with its share of the payment.

    Shared by price, as :func:`split_by_price` shares out the bill itself, so
    each show is credited as the P&L says it was billed and the shares add up
    to the payment to the cent. A show whose share is $0 gets no row. This is
    how every per-event figure (the P&L, what a bill has received, the
    Balances tab) reads a payment that was linked rather than split.
    """
    from events.models import BaseEvent

    entries = list(entries.filter(linked_multibill__isnull=False))
    if not entries:
        return []
    # As plain events: what reads the rows wants their pk, name and dates.
    bills = (MultiBilling.objects.prefetch_related(Prefetch('events', BaseEvent.objects.non_polymorphic()))
             .in_bulk({entry.linked_multibill_id for entry in entries}))
    prices = event_prices({event.pk for bill in bills.values() for event in bill.events.all()},
                          prices)
    cache, out = {}, []
    for entry in entries:
        bill = bills.get(entry.linked_multibill_id)
        if bill is None:
            continue
        key = (bill.pk, money(entry.amount))
        if key not in cache:
            cache[key] = split_by_price(bill, entry.amount, prices)
        shares = cache[key]
        for event in sorted(bill.events.all(), key=lambda e: e.pk):
            share = shares.get(event.pk)
            if share:
                out.append((entry, event, share))
    return out


def _add_multibill_income(sums, share):
    """ Count one event's ``share`` of a multi-bill's payment into its :func:`_event_aggregates` sums. """
    sums['received'] = money(sums.get('received')) + share
    sums['entries'] = (sums.get('entries') or 0) + 1


def latest_bill(event):
    """
    The bill that stands for an event: its latest own bill, else its latest
    multi-bill, else ``None``. The same choice :func:`event_billed` makes.
    """
    bills = sorted(held(event, 'billings'), key=lambda b: (b.date_billed, b.pk))
    if bills:
        return bills[-1]
    multis = sorted(held(event, 'multibillings'), key=lambda m: (m.date_billed, m.pk))
    return multis[-1] if multis else None


#: What :func:`latest_bills` gives for one event: ``Billing`` or ``MultiBilling``, and the bill's own columns.
LatestBill = namedtuple('LatestBill', 'model pk date_billed date_paid amount')


def latest_bills(event_ids):
    """
    ``{event pk: LatestBill}``: the bill :func:`latest_bill` picks for each of
    these events, in two queries and without loading a model, for what looks
    through every event billed to find the few that matter. An event with no
    bill is left out.
    """
    ids, out = list(event_ids), {}
    # The last row an event has is its latest bill, and one of its own comes before any multi-bill.
    for model, event in ((MultiBilling, 'events'), (Billing, 'event')):
        for event_id, *bill in (model.objects.filter(**{event + '__in': ids}).order_by('date_billed', 'pk')
                                .values_list(event, 'pk', 'date_billed', 'date_paid', 'amount')):
            out[event_id] = LatestBill(model, *bill)
    return out


def event_billed(event, _cache=None):
    """
    What lnldb says this event was billed, and how: ``(amount, source)``.

    ``source`` is ``'bill'`` for a bill of its own, ``'multibill'`` for its
    share of one covering several shows, or ``None`` with an amount of ``None``
    when it was never billed. See the section comment for why it is the most
    recent bill rather than the total of them.
    """
    from finance.activity import Prices

    latest = latest_bill(event)
    if latest is None:
        return None, None
    if not isinstance(latest, MultiBilling):
        return money(latest.amount), 'bill'
    cache = {} if _cache is None else _cache
    if latest.pk not in cache:
        cache[latest.pk] = multibill_shares(latest, cache.setdefault('prices', Prices()))
    return cache[latest.pk].get(event.pk, ZERO), 'multibill'


def payer_of(event):
    """
    Who paid for an event: the *Bill to* of the multi-bill it went out on,
    else :func:`~finance.models.client_of`.

    They differ when one multi-bill covers events booked under different
    clients: a run of films, some under "LNL" and some under "LNL +
    Film Society", billed to one of them. The money came from the bill's
    client, so that is who revenue by client credits.
    """
    bill = latest_bill(event)
    if isinstance(bill, MultiBilling) and bill.org_id:
        return bill.org
    return client_of(event)


def received_by_event(event_ids, prices=None, day=None):
    """
    ``{event pk: (received, last_day)}`` of the payments received against each of
    these events, with no query for each event. ``last_day`` is when the last of the money
    reached Workday. An event with nothing filed is left out. A payment linked
    to a multi-bill counts toward each event on it by its share (see
    :func:`multibill_income`, which ``prices`` is for). ``day`` counts only
    what had arrived by then.
    """
    ids = set(event_ids)
    payments = ParsedTransaction.objects.revenue().filter(parent_transaction__isnull=False)
    if day is not None:
        payments = payments.filter(effective_date__lte=day)
    rows = (payments.filter(linked_event_id__in=list(ids))
            .values('linked_event').annotate(received=Sum('amount'), last=Max('effective_date')))
    out = {row['linked_event']: (money(row['received']), row['last']) for row in rows}
    shared = payments.filter(linked_multibill__events__in=list(ids)).distinct()
    for entry, event, share in multibill_income(shared, prices):
        if event.pk not in ids:
            continue
        received, last = out.get(event.pk, (ZERO, None))
        out[event.pk] = (received + share, max(day for day in (last, entry.effective_date) if day))
    return out


def bill_payments(bill):
    """
    ``(received, last_day)`` of the payments received against what a bill covers.

    A multi-bill counts every event on it, because one payment settles all of
    them. ``last_day`` is when the last of it reached Workday, or ``None``
    when nothing has been filed.
    """
    if isinstance(bill, MultiBilling):
        shows = [event.pk for event in bill.events.all()]
    else:
        shows = [bill.event_id]
    filed = received_by_event(shows).values()
    days = [last for _, last in filed if last is not None]
    return sum((received for received, _ in filed), ZERO), (max(days) if days else None)


def multibill_owed(multibills, cache, day=None):
    """
    ``{multi-bill pk: {event pk: owed}}``: what each show on these multi-bills
    still owes, adding up to what the bill does (:func:`bill_payments`).

    A show owes its share of the bill less what it has received. When a payment
    filed on one show came to more than its share, the rest of it paid for the
    others, so the shows still short divide what is left of the bill between
    them, each in proportion to what it is short. ``cache`` is
    :func:`event_billed`'s, and ``day`` counts only what had arrived by then.
    """
    from finance.activity import Prices

    multibills = list(multibills)
    wanted = {bill.pk: bill for bill in multibills if ('owed', bill.pk) not in cache}
    prices = cache.setdefault('prices', Prices())
    received = received_by_event({event.pk for bill in wanted.values() for event in bill.events.all()}, prices, day) \
        if wanted else {}
    for pk, bill in wanted.items():
        if pk not in cache:
            cache[pk] = multibill_shares(bill, prices)
        gaps = {event: share - received.get(event, (ZERO, None))[0] for event, share in cache[pk].items()}
        left = max(sum(gaps.values(), ZERO), ZERO)
        short = {event: gap for event, gap in gaps.items() if gap > 0}
        weight, owed = sum(short.values(), ZERO), {}
        for event, gap in short.items():
            # Out of what is left each time, so the last takes the rounding.
            owed[event] = money(left * gap / weight)
            left, weight = left - owed[event], weight - gap
        cache['owed', pk] = owed
    return {bill.pk: cache['owed', bill.pk] for bill in multibills}


def days_owed(bill, owed, today=None):
    """
    How many days ``bill`` has been owed: from the day it was billed to
    ``today``, or ``None`` when nothing (``owed``) is owed on it. The Owed to
    LNL report and the Billing page both count it this way, so they agree.
    """
    if owed <= 0 or bill is None or not bill.date_billed:
        return None
    return ((today or timezone.localdate()) - bill.date_billed).days


def _share_of_bill_rentals(event, multibill, cache):
    """
    An event's share of the gear hired in on its multi-bill, fee included,
    shared out as the bill is: a whole run of shows can be billed for it
    once, rather than each show for its own.
    """
    from finance.activity import Prices

    key = ('rentals', multibill.pk)
    if key not in cache:
        on_bill = multibill.rental_charges_total()
        cache[key] = (split_by_price(multibill, on_bill, cache.setdefault('prices', Prices()))
                      if on_bill else {})
    return cache[key].get(event.pk, ZERO)


def _payment_state(event, billed, received, owed):
    """ Where an event's payment stands, one of :data:`PAYMENT_STATES`. """
    if billed is not None:
        # Its multi-bill's payment may be filed on another of its shows.
        if billed > 0 and not owed:
            return 'paid'
        if received <= 0:
            return 'awaiting'
        return 'part' if received < billed else 'paid'
    if received > 0:
        return 'unbilled_income'
    # A training or a placeholder is never billed at all, so it isn't revenue
    # that went missing. The Treasurer deciding it is not billed is different
    # from not having got round to it.
    if not event.kind.billable:
        return 'not_billable'
    return 'no_bill_needed' if no_bill_needed_for(event) is not None else 'not_billed'


def _event_figures(event, sums, multibill_cache=None, books_start=None, today=None):
    """
    One event's row, from its sums and the events app's own records.

    ``books_start`` is when the ledger starts accounting for every line. An
    event that ran before then has no payment in the ledger to find, so its
    bill marked paid is not flagged for lacking one.
    """
    from finance.activity import CLIENT_GROUPS, _rental_fee

    received = money(sums.get('received'))
    costs = -money(sums.get('costs'))
    sga_funded = -money(sums.get('sga_costs'))
    lnl_costs = costs - sga_funded
    reserved = -money(sums.get('reserved'))
    # Only what LNL paid for the hire has to be recovered from the client.
    passthrough = -money(sums.get('passthrough')) + money(sums.get('sga_passthrough'))
    cache = {} if multibill_cache is None else multibill_cache
    billed, billed_source = event_billed(event, cache)

    rentals = held(event, 'rentals')
    rentals_billed = sum((money(r.totalcost) for r in rentals), ZERO)
    # Asked only of a show that hired something in: its price list, which has
    # the fee, is loaded only for those.
    rental_fee = money(_rental_fee(event, rentals)) if rentals else ZERO
    bill = latest_bill(event)
    bill_rentals = _share_of_bill_rentals(event, bill, cache) if billed_source == 'multibill' else ZERO
    rentals_billed += bill_rentals
    if billed_source == 'multibill':
        owed = multibill_owed([bill], cache)[bill.pk].get(event.pk, ZERO)
    else:
        owed = max(billed - received, ZERO) if billed is not None else ZERO

    margin = received - lnl_costs
    org = client_of(event)
    kind = client_type_for(event)

    flags = []
    if lnl_costs > 0 and margin < 0:
        flags.append('loss')
    # The fee is part of what the client paid for the hire, so the hire is
    # covered when the two together are at least what the gear cost. Only
    # asked of an event whose rentals were itemized, on it or on its
    # multi-bill: with none recorded there is no billed figure to fall short
    # of, and a hire nobody billed for already shows up as the loss it is.
    rentals_recovered = rentals_billed + rental_fee
    if (rentals or bill_rentals) and passthrough > rentals_recovered:
        flags.append('rental_under_billed')
    if owed > 0:
        flags.append('billed_not_received')
    if billed is None and received > 0:
        flags.append('received_without_bill')

    # Where the bill stands. lnldb's own "paid" date is the events app's
    # record; the ledger's is what actually arrived. Each is checked against
    # the other, and neither is changed here: marking a bill paid is a
    # button, pressed by a person.
    paid_on = getattr(bill, 'date_paid', None)
    state = _payment_state(event, billed, received, owed)
    if state == 'paid' and bill is not None and paid_on is None:
        flags.append('not_marked_paid')
    in_books = books_start is None or local_day(event.datetime_start) >= books_start
    if paid_on is not None and received <= 0 and owed and in_books:
        flags.append('paid_not_received')

    return {
        'event': event,
        'client': org.retname if org else '',
        'client_type': CLIENT_GROUPS[ClientType(kind)],  # the group in the reports' words
        'billed': billed,
        'billed_source': billed_source,
        'received': received,
        'costs': costs,
        'sga_funded': sga_funded,
        'lnl_costs': lnl_costs,
        'reserved': reserved,
        'margin': margin,
        'margin_percent': percent(margin, received) if received > 0 else None,
        'rentals_billed': rentals_billed,
        'rental_fee': rental_fee,
        'rentals_recovered': rentals_recovered,
        'passthrough_cost': passthrough,
        'flags': [(key, EVENT_FLAGS[key]) for key in flags],
        'flag_keys': flags,
        'entries': sums.get('entries') or 0,
        'bill': bill,
        'bill_paid_on': paid_on,
        'payment_state': state,
        'payment_state_label': PAYMENT_STATES[state],
        'owed': owed,
        'days_owed': days_owed(bill, owed, today),
        'can_mark_paid': 'not_marked_paid' in flags,
    }


def _event_queryset(lists=False):
    """
    Events with everything the figures read, through the polymorphic manager.
    ``lists`` loads their clients, hired gear, bills and multi-bills as plain
    lists (:func:`finance.models.as_lists`), for a list of every event there is.
    """
    from events.models import BaseEvent

    # Re-fetched through the polymorphic manager for the same reason as
    # revenue_rows(): a base BaseEvent hides Event2019's workday_fund, and with
    # it the client type, and its rental fee. The other events on its
    # multi-bills are plain ones: a share, what is owed and a bill's stage
    # read only which they are and when they start.
    multibills = 'held_multibillings' if lists else 'multibillings'
    return BaseEvent.objects.prefetch_related(
        'billing_org', 'kind',
        *(as_lists('org', 'rentals', 'billings', 'multibillings') if lists else ('org', 'rentals', 'billings')),
        Prefetch('%s__events' % multibills, BaseEvent.objects.non_polymorphic()), '%s__charges' % multibills,
        'no_bill_needed')


def event_financials(event, is_projection=None):
    """
    What one event was billed, brought in and cost, as a dict.

    Every linked entry counts whatever fiscal year it landed in; see the
    section comment above. ``is_projection`` narrows the entries to one side of
    the partition, as the filter bar does everywhere else.
    """
    entries = ParsedTransaction.objects.all()
    if is_projection is not None:
        entries = entries.filter(is_projection=is_projection)
    sums = _event_sums(entries.filter(linked_event_id=event.pk))
    for _, shown, share in multibill_income(entries.filter(linked_multibill__events=event)):
        if shown.pk == event.pk:
            _add_multibill_income(sums, share)
    fresh = _event_queryset().filter(pk=event.pk).first() or event
    return _event_figures(fresh, sums, books_start=books_start_date())


def event_entries(event):
    """
    ``[(entry, share)]``: the subledger entries an event's figures are built
    from, oldest first.

    ``share`` is ``None`` for an entry linked to the event itself, and the
    event's share of the payment for one linked to a multi-bill it is on (see
    :func:`multibill_income`), so the list is what :func:`event_financials`
    counts.
    """
    entries = ParsedTransaction.objects.select_related('parent_transaction', 'linked_multibill')
    rows = [(entry, None) for entry in entries.filter(linked_event_id=event.pk)]
    rows += [(entry, share) for entry, shown, share
             in multibill_income(entries.filter(linked_multibill__events=event))
             if shown.pk == event.pk]
    return sorted(rows, key=lambda row: (row[0].effective_date or datetime.date.min, row[0].pk))


def costs_of(events):
    """
    What these events have cost, as entries: what has been paid, and what is
    encumbered and not charged yet, oldest first. For the event and group
    pages, which show it to officers who can't open the subledger.
    """
    return list(ParsedTransaction.objects.filter(linked_event__in=[event.pk for event in events])
                .filter(EVENT_SPENDING)
                .select_related('parent_transaction', 'linked_event').order_by('effective_date', 'pk'))


def _received(sums, event):
    """ What one event brought in, from :func:`_sums_by_event`'s sums. """
    return money(sums.get(event, {}).get('received'))


def _billed_by_event(event_ids, sums, cache):
    """
    ``{event pk: (billed, owed, LatestBill)}`` as :func:`_event_figures` works
    them out, for the events that have a bill, without loading an event. Nearly every
    event is paid, and loading them all to find the few still owed on was most
    of the dashboard's time. ``cache`` is :func:`event_billed`'s.
    """
    from events.models import BaseEvent

    bills = latest_bills(event_ids)
    multibills = (MultiBilling.objects
                  .prefetch_related(Prefetch('events', BaseEvent.objects.non_polymorphic().only('pk')))
                  .in_bulk({bill.pk for bill in bills.values() if bill.model is MultiBilling}))
    event_prices({event.pk for bill in multibills.values() for event in bill.events.all()}, cache['prices'])
    owed = multibill_owed(multibills.values(), cache)
    out = {}
    for pk, bill in bills.items():
        if bill.model is MultiBilling:
            out[pk] = cache[bill.pk].get(pk, ZERO), owed[bill.pk].get(pk, ZERO), bill
        else:
            amount = money(bill.amount)
            out[pk] = amount, max(amount - _received(sums, pk), ZERO), bill
    return out


def _flagged(event_ids, sums, flag, cache):
    """ The ones of these events that :func:`_event_figures` will flag ``'loss'`` or ``'billed_not_received'``. """
    if flag == 'loss':
        costs = {pk: -money(row.get('costs')) + money(row.get('sga_costs')) for pk, row in sums.items()}
        return [pk for pk in event_ids if costs.get(pk, ZERO) > 0 and _received(sums, pk) < costs[pk]]
    return [pk for pk, (_, owed, _) in _billed_by_event(event_ids, sums, cache).items() if owed > 0]


def _sums_by_event(fiscal_year, is_projection, include_unlinked, since, between, prices):
    """
    ``({event pk: sums}, event pks)``: what is linked to each event
    :func:`event_pnl_rows` covers, and all the events it covers, billed ones
    with nothing linked included when asked. ``is_projection`` picks the
    events, by whether they are films, never their entries: a film's payment
    is Event Production's money (226-AG) and still pays for the film.
    """
    from events.models import BaseEvent, events_with_projection

    entries = ParsedTransaction.objects.filter(linked_event__isnull=False)
    shared = ParsedTransaction.objects.filter(linked_multibill__isnull=False)
    start = end = None
    if between is not None:
        start, end = between
    elif fiscal_year:
        start, end = fiscal_year_bounds(fiscal_year)
    entries = entries.filter(started_between(start, end, field='linked_event__datetime_start'),
                             started_between(since, field='linked_event__datetime_start'))

    billed = set()
    if include_unlinked:
        rows = BaseEvent.objects.filter(
            Q(billings__isnull=False) | Q(multibillings__isnull=False),
            ~Q(state__in=OFF), kind__counts_in_stats=True)
        billed.update(rows.filter(started_between(start, end), started_between(since)).values_list('pk', flat=True))
        # Every show on their multi-bills is priced in one go, not the paid ones for what follows and the rest later.
        event_prices(BaseEvent.objects.filter(multibillings__events__in=billed).values_list('pk', flat=True), prices)

    sums = {}
    for row in entries.values('linked_event').annotate(**_event_aggregates()):
        sums[row['linked_event']] = row
    # A multi-bill's payment counts in the year each of its shows ran in.
    for _, event, share in multibill_income(shared, prices):
        ran = timezone.localtime(event.datetime_start).date()
        if (start is not None and not start <= ran <= end) or (since is not None and ran < since):
            continue
        _add_multibill_income(sums.setdefault(event.pk, {}), share)

    event_ids = billed | set(sums)
    if is_projection is not None:
        films = events_with_projection(event_ids)
        event_ids = event_ids & films if is_projection else event_ids - films
    return sums, event_ids


def billing_totals(fiscal_year=None, is_projection=None, since=None, today=None, prices=None):
    """
    What :func:`event_pnl_rows` with ``include_unlinked`` adds up to, without
    loading an event: ``billed``, ``owed``, ``unpaid`` (how many events are
    owed on) and ``oldest``, the most days one of them has been owed.
    """
    from finance.activity import Prices

    cache = {'prices': Prices() if prices is None else prices}
    sums, event_ids = _sums_by_event(fiscal_year, is_projection, True, since, None, cache['prices'])
    billed = _billed_by_event(event_ids, sums, cache).values()
    unpaid = [(owed, bill) for _, owed, bill in billed if owed > 0]
    return {'billed': sum((amount for amount, _, _ in billed), ZERO),
            'owed': sum((owed for owed, _ in unpaid), ZERO), 'unpaid': len(unpaid),
            'oldest': max([days_owed(bill, owed, today) or 0 for owed, bill in unpaid] + [0])}


def event_pnl_rows(fiscal_year=None, is_projection=None, include_unlinked=False, since=None,
                   between=None, today=None, flag=None, prices=None):
    """
    Every event's figures for the year it ran in, worst margin first.

    By default only events with something linked to them: those are the ones
    with a story to tell. ``include_unlinked`` adds every event that was billed
    but has nothing filed against it yet, which is mostly a list of revenue
    still waiting in the queue: useful, but it buries the costs.

    ``since`` keeps only events that ran on or after a date, whatever the year:
    what is still owed is a question about every year the books cover.
    ``between`` is a ``(first, last)`` pair of dates the event ran between,
    for a report over any stretch of time; it replaces ``fiscal_year``.
    ``today`` is the day a bill's age is counted to.
    ``flag`` keeps only the events with that flag, ``'loss'`` or
    ``'billed_not_received'``, without loading the rest. ``prices`` is a
    :class:`finance.activity.Prices` to share with the rest of the page.

    Each row's event has its clients, hired gear, bills and multi-bills as
    plain lists: read them with :func:`finance.models.held`, and load more
    onto its bills from the bills themselves, not through the event.
    """
    from events.models import Event2019
    from finance.activity import Prices

    # One price for each event, however many of the figures below share a
    # multi-bill out by them.
    cache = {'prices': Prices() if prices is None else prices}
    sums, event_ids = _sums_by_event(fiscal_year, is_projection, include_unlinked, since, between, cache['prices'])
    if flag is not None:
        event_ids = _flagged(event_ids, sums, flag, cache)
    if not event_ids:
        return []

    events = list(_event_queryset(lists=True).filter(pk__in=event_ids))
    prefetch_related_objects([event for event in events if isinstance(event, Event2019) and held(event, 'rentals')],
                             'pricelist')
    price_multibilled(events, cache['prices'])
    bills = (latest_bill(event) for event in events)
    multibill_owed({bill.pk: bill for bill in bills if isinstance(bill, MultiBilling)}.values(), cache)
    books_start = books_start_date()
    rows = [_event_figures(event, sums.get(event.pk, {}), cache, books_start, today)
            for event in events]
    rows.sort(key=lambda r: (r['margin'], r['event'].datetime_start))
    return rows


def event_pnl_totals(rows):
    """ The figures summed across a set of rows, for the strip above the table. """
    totals = {key: sum((r[key] for r in rows), ZERO)
              for key in ('received', 'costs', 'sga_funded', 'lnl_costs', 'reserved', 'margin',
                          'passthrough_cost', 'rentals_billed')}
    totals['billed'] = sum((r['billed'] for r in rows if r['billed'] is not None), ZERO)
    totals['events'] = len(rows)
    totals['losses'] = sum(1 for r in rows if 'loss' in r['flag_keys'])
    totals['owed'] = sum((r['owed'] for r in rows), ZERO)
    return totals


# ---------------------------------------------------------------------------
# Where the money comes from
#
# Three questions the revenue charts above do not answer: which kind of income
# it was (event billing, or one of SGA's three kinds of payment, or a gift);
# how much of event billing LNL actually kept once the gear it hired in for
# the show was paid for; and whether the clients paying are new.
# ---------------------------------------------------------------------------

#: The color event billing is drawn in, wherever income is broken down.
EVENT_BILLING_COLOR = '#59A14F'


def revenue_by_source(fiscal_year=None, is_projection=None):
    """
    Income by kind, biggest first: event billing, then each non-event source.

    Money that went back to SGA (a reimbursement it paid twice, reclaimed,
    or a budget's unspent money) is netted off the source it came in as,
    because it is that income being undone rather than anything LNL spent.
    The row says how much was netted, so the figure never hides a correction.
    """
    from finance.models import source_given_back

    entries = _scoped(ParsedTransaction.objects.all(), fiscal_year, is_projection)
    income = entries.revenue()

    rows = []
    event = income.filter(_EVENT_INCOME).aggregate(
        t=Sum('amount'), n=Count('pk'))
    if event['n']:
        rows.append({'key': 'event', 'label': 'Event billing', 'amount': money(event['t']),
                     'taken_back': ZERO, 'entries': event['n'], 'source': None})

    by_source = (income.filter(linked_event__isnull=True, linked_multibill__isnull=True,
                               non_event_revenue_type__isnull=False)
                 .values('non_event_revenue_type', 'non_event_revenue_type__name',
                         'non_event_revenue_type__slug')
                 .annotate(t=Sum('amount'), n=Count('pk')))
    source_rows = {}
    for row in by_source:
        source_rows[row['non_event_revenue_type']] = {
            'key': row['non_event_revenue_type__slug'],
            'label': row['non_event_revenue_type__name'], 'amount': money(row['t']),
            'taken_back': ZERO, 'entries': row['n'],
            'source': row['non_event_revenue_type']}

    for row in entries.taken_back_by_sga().values('funding_request__kind').annotate(t=Sum('amount')):
        taken = -money(row['t'])
        undone = source_given_back(row['funding_request__kind'])
        if undone is not None:
            target = source_rows.setdefault(undone.pk, {
                'key': undone.slug, 'label': undone.name, 'amount': ZERO,
                'taken_back': ZERO, 'entries': 0, 'source': undone.pk})
        else:
            target = source_rows.setdefault(None, {
                'key': 'taken_back', 'label': 'Taken back by SGA', 'amount': ZERO,
                'taken_back': ZERO, 'entries': 0, 'source': None})
        target['amount'] -= taken
        target['taken_back'] += taken
    rows.extend(source_rows.values())

    rows.sort(key=lambda r: -r['amount'])
    grand = sum((r['amount'] for r in rows if r['amount'] > 0), ZERO)
    biggest = max([r['amount'] for r in rows] + [ZERO])
    index = 0
    for row in rows:
        if row['key'] == 'event':
            row['color'] = EVENT_BILLING_COLOR
        else:
            row['color'] = series_color(index)
            index += 1
        row['percent'] = percent(max(row['amount'], ZERO), grand)
        row['bar'] = percent(max(row['amount'], ZERO), biggest)
    return rows


def event_billing_kept(fiscal_year=None, is_projection=None):
    """
    Event billing, and how much of it LNL kept after passing hired gear through.

    A show that hires a $20,000 video wall bills its client for it, and that
    money goes straight back out to the rental house. Counted as revenue it
    makes LNL look like a much bigger business than it is, so the dashboard
    sets every cost filed to the pass-through category against the billing.
    Costs filed there with no event still count: a missing link should not
    make a cost disappear from the figure. A hire SGA paid for (filed to a
    funding request or a budget) does not: no billing went to pay for it.
    """
    entries = _scoped(ParsedTransaction.objects.all(), fiscal_year, is_projection)
    gross = money(entries.revenue().filter(_EVENT_INCOME)
                  .aggregate(t=Sum('amount'))['t'])
    sums = entries.aggregate(all=Sum('amount', filter=_EVENT_PASSTHROUGH),
                             sga=Sum('amount', filter=_EVENT_SGA_PASSTHROUGH))
    passthrough = -money(sums['all']) + money(sums['sga'])
    kept = gross - passthrough
    return {'gross': gross, 'passthrough': passthrough, 'kept': kept,
            'kept_percent': percent(kept, gross) if gross > 0 else None}


def client_retention(fiscal_year=None, is_projection=None, rows=None, limit=5):
    """
    The clients who paid for events this year, split into new and returning.

    Returning means LNL worked a show for them in an earlier fiscal year:
    asked of the events app, which goes back much further than the ledger.
    ``None`` with no year selected: "new" means nothing across all of them.
    """
    from events.models import BaseEvent

    if not fiscal_year:
        return None
    rows = revenue_rows(fiscal_year, is_projection) if rows is None else rows
    clients = {}
    for row in rows:
        event = row['event']
        org = payer_of(event) if event is not None else None
        if org is None:
            continue
        entry = clients.setdefault(org.pk, {'name': org.retname, 'amount': ZERO})
        entry['amount'] += row['amount']
    if not clients:
        return {'new': {'count': 0, 'amount': ZERO}, 'returning': {'count': 0, 'amount': ZERO},
                'new_clients': []}

    start, _ = fiscal_year_bounds(fiscal_year)
    earlier = set()
    previous = (BaseEvent.objects
                .filter(Q(billing_org__in=list(clients)) | Q(org__in=list(clients))
                        | Q(multibillings__org__in=list(clients)),
                        started_between(last=start - datetime.timedelta(days=1)), NOT_OFF,
                        kind__counts_in_stats=True)
                .values_list('billing_org', 'org', 'multibillings__org'))
    for payers in previous:
        earlier.update(pk for pk in payers if pk in clients)

    out = {'new': {'count': 0, 'amount': ZERO}, 'returning': {'count': 0, 'amount': ZERO}}
    for pk, entry in clients.items():
        bucket = out['returning'] if pk in earlier else out['new']
        bucket['count'] += 1
        bucket['amount'] += entry['amount']
    newcomers = sorted((entry for pk, entry in clients.items() if pk not in earlier),
                       key=lambda e: -e['amount'])
    out['new_clients'] = newcomers[:limit]
    return out


# ---------------------------------------------------------------------------
# What LNL is owed
#
# Two kinds of money LNL has earned and not yet been paid: SGA's reimbursement
# for funding-request spending, and clients' payment of their bills. Both are
# worked out from the ledger against lnldb's own records, never stored.
# ---------------------------------------------------------------------------

def sga_receivables(today=None, statement_=None):
    """
    Every funding request SGA still owes on, or has overpaid, oldest first.

    Returns ``{'rows', 'owed', 'overpaid', 'fund_owed', 'difference'}``. Each
    row is ``{'request', 'awaiting', 'since', 'days'}``, where ``since`` is the
    oldest charge SGA has not yet paid for.

    ``fund_owed`` is the same question asked of the balance page: how far below
    zero the funds that draw on requests are today. The two should agree, and
    ``difference`` is how far they do not: usually an opening balance entered
    on one side only, or a write-off, which moves the fund and not the request.
    """
    from finance.balances import statement
    from finance.models import current_fiscal_year

    today = today or timezone.localdate()
    books_start = books_start_date()
    rows = []
    # Budgets are deposited, not paid back, so SGA never owes on one.
    requests = [request for request in (FundingRequest.objects.requests().with_totals()
                                        .order_by('fiscal_year', 'reference')) if request.awaiting_sga]
    charges = request_charges([request for request in requests if request.awaiting_sga > 0])
    for request in requests:
        awaiting = request.awaiting_sga
        since = request.unreimbursed_since(books_start, charges[request.pk]) if awaiting > 0 else None
        rows.append({'request': request, 'awaiting': awaiting, 'since': since,
                     'days': (today - since).days if since else None})
    rows.sort(key=lambda r: (r['awaiting'] <= 0, r['since'] or datetime.date.max))

    owed = sum((r['awaiting'] for r in rows if r['awaiting'] > 0), ZERO)
    overpaid = -sum((r['awaiting'] for r in rows if r['awaiting'] < 0), ZERO)

    year = statement_ or statement(current_fiscal_year(), today=today)
    fund_balance = ZERO
    for account in year.accounts:
        for row in account.rows:
            if (row.fund is not None and row.fund.requires_funding_request
                    and row.closing is not None):
                fund_balance += row.closing
    fund_owed = -fund_balance
    return {'rows': rows, 'owed': owed, 'overpaid': overpaid, 'fund_owed': fund_owed,
            'difference': (owed - overpaid) - fund_owed}


def billing_receivables(is_projection=None, today=None, prices=None):
    """
    Events billed since the books started and not yet paid in full.

    Each row is an event P&L row (see :func:`event_pnl_rows`) with something
    still owed on it, longest-owed first. Events before the books start are
    left out: their payments, if any, were never imported. ``prices`` is as in
    :func:`event_pnl_rows`.
    """
    rows = event_pnl_rows(None, is_projection, include_unlinked=True, since=books_start_date(),
                          today=today, flag='billed_not_received', prices=prices)
    rows.sort(key=lambda r: -(r['days_owed'] or 0))
    return rows


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

def project_composition(fiscal_year=None, is_projection=None, limit=6):
    """
    Top-level projects as stacked bars, segmented by child asset.

    Answers "what did this program cost, and which asset ate the budget?"
    in one read. Spending tagged straight to the parent shows as a "direct"
    segment so the bar total always matches the project's fully-loaded cost.
    """
    from finance.models import ProjectTag, project_tag_costs

    roots = ProjectTag.objects.filter(archived=False, parent__isnull=True)
    if is_projection is not None:
        roots = roots.filter(is_projection=is_projection)
    roots = list(roots)
    children = {}
    for child in ProjectTag.objects.filter(parent__in=roots):
        children.setdefault(child.parent_id, []).append(child)
    direct_costs, costs = project_tag_costs(fiscal_year)

    projects = []
    for root in roots:
        segments = []

        direct = direct_costs.get(root.pk)
        if direct:
            segments.append({'label': 'Direct', 'amount': direct})

        for child in children.get(root.pk, ()):
            amount = costs.get(child.pk)
            if amount:
                segments.append({'label': child.name, 'amount': amount})

        total = sum((s['amount'] for s in segments), Decimal('0.00'))
        if total <= 0:
            continue

        segments.sort(key=lambda s: -s['amount'])
        for index, segment in enumerate(segments):
            segment['color'] = series_color(index)
            segment['percent'] = percent(segment['amount'], total)

        projects.append({'node': root, 'label': root.name, 'total': total,
                         'segments': segments})

    projects.sort(key=lambda p: -p['total'])
    return projects[:limit]
