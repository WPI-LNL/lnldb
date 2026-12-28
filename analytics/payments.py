"""The Money tab's charts of the ledger, for people who can see the books (``BOOKS``): what came in each year by source,
what was paid for events by service, client type and client, and what was spent on each category beside its target.

This is the only place analytics reads the ledger. It takes yearly totals from finance's own functions
(``finance/calculators.py``) and never shows a line or an entry (docs/plans/analytics-before-snipe.md, S3). A payment
counts in the year it reached Workday, which is often not the year of the event.
"""
from collections import Counter, defaultdict
from dataclasses import replace

from django.utils.functional import cached_property

from events.models import BaseEvent
from finance.activity import CLIENT_GROUPS, service_prices
from finance.calculators import (NO_SERVICE, client_type_breakdown, revenue_by_client, revenue_by_source, revenue_rows,
                                 service_mix, spend_by_category)
from finance.models import ZERO, ClientType, SpendingTarget, books_start_date, fiscal_year_for
from finance.reports import plural, short_year

from .charts import (BARS, COLORS, GRAY, HEAT, MONEY, OTHER, Answer, Chart, Series, day_of, is_narrowed, narrowing, picked,
                     visible, with_other, year_labels, year_spans)
from .clients import TOP_CLIENTS

#: What a reader needs to be shown these charts, besides analytics.
BOOKS = 'finance.view_subledger'
#: Which side's entries the partition switch asks the ledger for.
SIDES = {'show': None, 'hide': False, 'only': True}
#: Said where the whole ledger is counted, not only events.
ONLY_THE_SWITCH = ' Of the menus at the top, only the partition switch narrows it.'
#: What the table says of a year from before the first line imported.
NOT_STARTED = 'Before the books start'


class Payments:
    """What was paid for events, read once, when a chart first asks: ``{fiscal year: finance's revenue rows}``, narrowed as
    the page is."""

    def __init__(self, ask):
        self.ask = ask

    @cached_property
    def opened(self):
        """The fiscal year the books start in, or None with nothing in them."""
        first = books_start_date()
        return first and fiscal_year_for(first)

    def figures(self, amounts):
        """A figure for each year from ``{year: amount}``: None for one before the books start, which isn't $0."""
        return [amounts[year] if self.opened and year >= self.opened else None for year in self.ask.years]

    @property
    def starts(self):
        """What to say under a chart that goes back further than the books do."""
        return ' The books start in %s.' % short_year(self.opened) if self.opened and self.opened > self.ask.years[0] else ''

    @cached_property
    def by_year(self):
        found = {year: [] for year in self.ask.years}
        for row in revenue_rows():
            year = fiscal_year_for(row['entry'].effective_date)
            if row['event'] is not None and year in found:
                found[year].append(row)
        if is_narrowed(self.ask):
            days = [day_of(row['event'].datetime_start) for rows in found.values() for row in rows]
            kept = set(BaseEvent.objects.filter(*narrowing(self.ask, min(days, default=self.ask.today)))
                       .order_by().values_list('pk', flat=True))
            found = {year: [row for row in rows if row['event'].pk in kept] for year, rows in found.items()}
        return found


def _stacked(loaded, ask, key, what, found, covers, gray=None, empty='No payments'):
    """A stack for each fiscal year from ``found``, ``{year: rows with a label and an amount}``. ``what`` heads its Show
    menu, and the group called ``gray`` is drawn in it. One that is itself called Other says other what, to be told from
    the smallest added up."""
    amounts, figures = defaultdict(Counter), loaded.paid.figures
    for year, rows in found.items():
        for row in rows:
            amounts['Other ' + what.lower() if row['label'] == OTHER else row['label']][year] += row['amount']
    ranked = sorted(amounts, key=lambda name: (-sum(amounts[name].values()), name))
    kept, rest, colors = picked(ask, key, ranked, fixed={gray: GRAY})
    series = [Series(name, figures(amounts[name]), colors[name]) for name in kept]
    if rest:
        # Not one Counter plus another, which would drop a year that came to less than nothing.
        others = {year: sum(amounts[name][year] for name in rest) for year in ask.years}
        series.append(Series(OTHER, figures(others), colors[OTHER]))
    return Answer(year_labels(ask), series, 'Fiscal year', unit=MONEY, spans=year_spans(ask), empty=empty,
                  covers=covers + loaded.paid.starts, parts=((what, with_other(ranked)),), missing=NOT_STARTED)


def income(loaded, ask):
    """Everything that came in each year, by source, as the *Revenue by source* panel on finance's dashboard has it."""
    covers = 'What reached Workday each year and has been settled, less what SGA took back.'
    if is_narrowed(replace(ask, partition='show')):
        covers += ONLY_THE_SWITCH
    return _stacked(loaded, ask, 'income', 'Source', {year: revenue_by_source(year, SIDES[ask.partition]) for year in ask.years},
                    covers, empty='No income')


def by_type(loaded, ask):
    """What each type of client paid. Finance's groups, so outside clients are with the departments."""
    found = {year: [{**row, 'label': CLIENT_GROUPS[row['key']]} for row in client_type_breakdown(rows=rows)]
             for year, rows in loaded.paid.by_year.items()}
    return _stacked(loaded, ask, 'paid-type', 'Client type', found,
                    'What clients paid for events, sub-rentals included, by the year it reached Workday.',
                    gray=CLIENT_GROUPS[ClientType.UNKNOWN])


def by_service(loaded, ask):
    """The same payments, shared out to the services each event booked."""
    prices = service_prices({row['event'].pk for rows in loaded.paid.by_year.values() for row in rows})
    return _stacked(loaded, ask, 'paid-service', 'Service',
                    {year: service_mix(rows=rows, prices=prices) for year, rows in loaded.paid.by_year.items()},
                    "What clients paid for events, each payment shared across its event's services by what each cost.",
                    gray=NO_SERVICE)


def by_client(loaded, ask):
    """The clients who paid the most, year by year. Only events the reader may see."""
    by_year = loaded.paid.by_year
    paid = {row['event'].pk for rows in by_year.values() for row in rows}
    seen = visible(ask.user, paid) if ask.user is not None else paid
    amounts = defaultdict(Counter)
    for year, rows in by_year.items():
        for row in revenue_by_client(rows=[row for row in rows if row['event'].pk in seen]):
            amounts[row['label']][year] = row['amount']
    totals = {name: sum(paid_in.values()) for name, paid_in in amounts.items()}
    ranked = sorted(totals, key=lambda name: (-totals[name], name))
    top = [name for name in ranked if ask.shows('paid-client', name)][:TOP_CLIENTS]
    whole = {label: sum(amounts[name][year] for name in ranked) for label, year in zip(year_labels(ask), ask.years)}
    hidden = len(paid - seen)
    covers = 'What each client paid for events, the most first.'
    if hidden:
        covers += " %s you can't see left out." % plural(hidden, 'event', 'events')
    columns = zip(*(loaded.paid.figures(amounts[name]) for name in top)) if top else [[] for _ in ask.years]
    return Answer(top, [Series(label, list(column), COLORS[0]) for label, column in zip(year_labels(ask), columns)]
                  + [Series('All of them', [totals[name] for name in top], GRAY, drawn=False)],
                  'Client', unit=MONEY, shape=HEAT, covers=covers + loaded.paid.starts, empty='No payments',
                  parts=(('Client', ranked),), missing=NOT_STARTED,
                  whole=lambda year, _: whole.get(year), whole_words="that year's payments for events")


def against_target(loaded, ask):
    """What was spent on each category in the fiscal year that is on, beside the target typed in for it, if any."""
    year, opened = ask.fiscal_year, loaded.paid.opened
    covers = 'Spending settled to a category, net of refunds, beside what exec meant to spend in the whole year.'
    spent, targets = {}, {}
    if opened and year >= opened:
        spent = {row['label']: row['amount'] for row in spend_by_category(year, SIDES[ask.partition])}
        targets = {target.spend_category.name: target.amount
                   for target in SpendingTarget.objects.filter(fiscal_year=year).select_related('spend_category')}
        if not targets:
            covers = 'Spending settled to a category, net of refunds. No target is typed in for %s.' % short_year(year)
        elif ask.partition != 'show':
            # A target is the whole club's, so beside one side's spending it would only mislead.
            targets, covers = {}, 'Spending settled to a category, net of refunds. Targets are for both sides together.'
    if is_narrowed(replace(ask, partition='show')):
        covers += ONLY_THE_SWITCH
    names = sorted({*spent, *targets}, key=lambda name: (-max(spent.get(name, ZERO), targets.get(name, ZERO)), name))
    series = [Series('Spent', [spent.get(name, ZERO) for name in names], COLORS[0])]
    if targets:
        series.append(Series('Target', [targets.get(name) for name in names], GRAY))
    return Answer(names, series, 'Spend category', unit=MONEY, shape=BARS, covers=covers, missing='No target',
                  title='Spending against target, %s' % ask.this_year.label, empty='No spending')


#: The charts, for the end of the Money tab. The years here are when money came in, so they don't link to events held then.
CHARTS = tuple(Chart(key, title, answer, all_years=True, tall=tall, events=False, permission=BOOKS)
               for key, title, answer, tall in (
                   ('income', 'Income by source', income, False), ('paid-type', 'Payments by client type', by_type, False),
                   ('paid-service', 'Payments by service', by_service, True),
                   ('paid-client', 'Payments by client', by_client, False))) + (
    Chart('target', 'Spending against target', against_target, wide=True, events=False, permission=BOOKS),)
