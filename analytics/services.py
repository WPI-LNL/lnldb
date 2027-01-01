"""The Services tab: what the work was made of, which services are booked, what fees and discounts come to, and what each
service costs on the newest price lists.

Everything but the prices is read from the events, at the prices ``finance/activity.py`` works out for them. The last chart
is the price lists themselves, so no menu at the top narrows it.
"""
from collections import Counter, defaultdict
from decimal import Decimal

from django.utils.functional import cached_property

from events.models import Category, Discount, Fee, Pricelist, ServicePrice
from finance.activity import DISCOUNT, FEE as FEES, Line
from finance.models import ZERO, dollars, fiscal_year_for
from finance.reports import Column, short_year

from . import charts
from .charts import (BARS, COLORS, COUNT, COUNTED_NOTE, FEE, GRAY, HEAT, MONEY, MOST, OTHER, PER, RENTAL_FEE,
                     STACKED, VALUE_NOTES, Answer, Chart, Choice, Select, Series, columns, counting_for,
                     during, in_years, picked, tile, with_other, year_labels, year_spans)

TITLE = 'Services'
#: The parts of a year's work that are no category's services.
EXTRAS = 'Extras'
#: What the discount from before price lists had any is called. It is a rule in code and has no name on file.
ORIGINAL = 'Original 15% discount'
#: Which of a category's things Services booked counts, and how many of them it names down its side.
BOOKED = Choice('booked-of', 'Count', (('services', 'Services'), ('extras', 'Extras')))
TOP_BOOKED = 15
#: What *Fees and discounts* counts.
CHANGED = Choice('changed', 'Count', (('events', 'Events'), ('dollars', 'Dollars')))
#: What the foot of the tab says.
NOTES = (
    *VALUE_NOTES,
    "An event counts once under each service it booked, however many times it booked it.",
    "What a discount took off or a fee added is worked out for every event, SGA-funded ones too, where the client doesn't "
    "pay for LNL's work. One that came to nothing, because nothing it covers was booked, isn't counted.",
    "A service that was renamed counts under each name it had. Prices across lists is what each list says today, not what "
    "any event was charged.",
    COUNTED_NOTE,
)


class Loaded:
    """What the tab reads, each part once, when a chart first asks: the price lists' own file needs no show."""

    def __init__(self, ask):
        self.ask = ask

    @cached_property
    def work(self):
        """The shows of the years asked for and the last two, all with their prices."""
        return charts.load(self.ask, priced=True, clients=False)

    @cached_property
    def categories(self):
        """The service categories, as ``{id: name}``."""
        return _categories()


def selects(ask):
    return []


def load(ask):
    """What the tab reads (``Loaded``). Nothing is read until a chart asks."""
    return Loaded(ask)


def _categories():
    return dict(Category.objects.values_list('pk', 'name'))


def _category_select(ask, name):
    """A chart's menu of service categories, by its ``name`` in the address. It opens on the first. *Category*, not
    *Service*: that is the name of the filter under More filters, which keeps the events that booked one."""
    options = tuple((str(pk), words) for pk, words in _categories().items())
    values = [value for value, _ in options]
    asked_for = ask.picks.get(name)
    return Select(name, 'Category', options, asked_for if asked_for in values else values[0] if values else '')


def _category(loaded, ask, name):
    """The id of the category a chart's menu is on, as ``_category_select`` finds it, or None with none on file."""
    asked_for = ask.picks.get(name)
    return next((pk for pk in loaded.categories if str(pk) == asked_for), next(iter(loaded.categories), None))


def made_of(loaded, ask):
    """What each year's work was made of: its services by category, with every extra apart, and LNL's fee on sub-rentals
    when service value has it. The parts add up to the service value on *Money*."""
    parts, counting = defaultdict(lambda: dict.fromkeys(ask.years, ZERO)), counting_for(ask, 'value')
    for item in in_years(loaded.work, ask):
        year = fiscal_year_for(item.day)
        for line in item.lines:
            parts[EXTRAS if line.kind == line.EXTRA else line.category_name][year] += line.net
        if counting.rental_fee and item.rental_fee:
            parts[RENTAL_FEE][year] += item.rental_fee
    totals = {name: sum(by_year.values(), ZERO) for name, by_year in parts.items()}
    ranked = sorted((name for name in parts if totals[name]), key=lambda name: (-totals[name], name))
    kept, rest, colors = picked(ask, 'made-of', ranked)
    series = [Series(name, list(parts[name].values()), colors[name]) for name in kept]
    if rest:
        series.append(Series(OTHER, [sum((parts[name][year] for name in rest), ZERO) for year in ask.years], colors[OTHER]))
    return Answer(year_labels(ask), series, 'Fiscal year', unit=MONEY, shape=STACKED, spans=year_spans(ask),
                  parts=(('Part', with_other(ranked)),), covers='%s, by service. Extras are apart.' % counting.covers)


def booked(loaded, ask):
    """How many events booked each service of one category, or each extra of it, in each term, year or month: a row for
    each, the most booked first, and a stronger cell for more events. A grid, because an event can book several, so they
    can't be stacked, and a line for each crossed the others."""
    category = _category(loaded, ask, 'booked')
    extras = BOOKED.of(ask) == 'extras'
    kind, things = (Line.EXTRA, 'extra') if extras else (Line.SERVICE, 'service')
    labels, spans, column = columns(ask)
    width, using, whole = len(labels), {}, Counter()
    for item in loaded.work:
        index = column(item)
        names = {line.item.name if extras else line.item.longname for line in item.lines
                 if line.kind == kind and line.item.category_id == category}
        if index is None or not names:
            continue
        whole[index] += 1
        for name in names:
            using.setdefault(name, [set() for _ in range(width)])[index].add(item.event.pk)
    ranked = sorted(using, key=lambda name: (-sum(map(len, using[name])), name))
    top = [name for name in ranked if ask.shows('booked', name)][:TOP_BOOKED]
    held = {label: whole[index] for index, label in enumerate(labels)}
    if PER.of(ask) == 'term' and not whole[width - 1]:
        labels = labels[:-1]  # the No term column, when every event has a term
    series = [Series(label, [len(using[name][index]) for name in top], COLORS[0]) for index, label in enumerate(labels)]
    # Only in the table: the events that booked each over all the columns.
    series.append(Series('All of them', [sum(map(len, using[name])) for name in top], GRAY, drawn=False))
    name = loaded.categories.get(category, '')
    return Answer(top, series, 'Service or extra', shape=HEAT, empty='Nothing booked',
                  parts=((things.capitalize(), ranked),), title='Extras booked' if extras else '',
                  covers='Events that booked each %s %s, by %s. One that booked several counts under each.'
                         % (name, things, PER.words(ask).lower()),
                  whole=lambda label, _: held.get(label), whole_words='the events that booked any of them then')


def adjusted(loaded, ask):
    """How many events each discount and fee was on in each year, or what they came to."""
    names = {**{(DISCOUNT, pk): words for pk, words in Discount.objects.values_list('pk', 'name')},
             **{(FEES, pk): words for pk, words in Fee.objects.values_list('pk', 'name')}, (DISCOUNT, None): ORIGINAL}
    in_dollars, first = CHANGED.of(ask) == 'dollars', None
    figures, held = Counter(), Counter()
    for item in in_years(loaded.work, ask):
        year = fiscal_year_for(item.day)
        held[year] += 1
        for each in item.adjustments:
            if each.amount:
                figures[each.key, year] += each.amount if in_dollars else 1
                if each.pk is not None:
                    first = min(first or year, year)
    totals = Counter()
    for (key, _), figure in figures.items():
        totals[key] += figure
    # Discounts and then fees, the most first: one takes off and the other adds, so they are never added together.
    ranked = sorted(totals, key=lambda key: (key[0] != DISCOUNT, -totals[key], names[key]))
    covers = 'What each discount took off and each fee added.' if in_dollars else 'Events held with each one on them.'
    if first is not None and first > ask.years[0]:
        covers += ' The first with one off a price list is in %s.' % short_year(first)
    whole = dict(zip(year_labels(ask), (held[year] for year in ask.years)))
    return Answer([names[key] for key in ranked],
                  [Series(label, [figures[key, year] for key in ranked], COLORS[0])
                   for label, year in zip(year_labels(ask), ask.years)],
                  'Discount or fee', unit=MONEY if in_dollars else COUNT, shape=HEAT, covers=covers,
                  empty='No discounts or fees', whole=None if in_dollars else lambda year, _: whole[year],
                  whole_words="that year's events", parts=(('Discount or fee', [names[key] for key in ranked]),))


def across_lists(loaded, ask):
    """What each service of one category costs on the newest price lists (``MOST``), the newest first. No event
    is read."""
    category = _category(loaded, ask, 'prices')
    lists = list(Pricelist.objects.order_by('-pk').values_list('pk', 'name')[:MOST])
    listed = ServicePrice.objects.filter(service__category=category, pricelist__in=[pk for pk, _ in lists])
    prices = {(service, pricelist): cost for service, pricelist, cost in
              listed.values_list('service__longname', 'pricelist', 'cost')}
    names = sorted({name for name, _ in prices})
    lists = [(pk, words) for pk, words in lists if any((name, pk) in prices for name in names)]
    return Answer(names, [Series(words, [prices.get((name, pk)) for name in names], color)
                          for (pk, words), color in zip(lists, COLORS)],
                  'Service', unit=MONEY, shape=BARS, missing='Not on that list', empty='No price list has one',
                  covers="Each %s service's price on the newest price lists. Only the menu above it changes this chart."
                         % loaded.categories.get(category, ''))


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('made-of', 'What the value is made of', made_of, lambda ask: [FEE.select(ask)], all_years=True),
    Chart('adjusted', 'Fees and discounts', adjusted, lambda ask: [CHANGED.select(ask)], all_years=True),
    Chart('booked', 'Services booked', booked, lambda ask: [_category_select(ask, 'booked'), BOOKED.select(ask), PER.select(ask)], wide=True,
          all_years=True),
    Chart('prices', 'Prices across lists', across_lists, lambda ask: [_category_select(ask, 'prices')], wide=True,
          events=False),
)


def tiles(loaded, ask):
    """This fiscal year so far beside the same days of last year: services and extras booked, what discounts took off and
    what fees added."""
    def figures(period):
        held = during(loaded.work, period)
        lines = [line for item in held for line in item.lines]
        changes = [each for item in held for each in item.adjustments]
        return (sum(1 for line in lines if line.kind == line.SERVICE),
                sum(line.quantity for line in lines if line.kind == line.EXTRA),
                sum((each.amount for each in changes if each.kind == DISCOUNT), Decimal(0)),
                sum((each.amount for each in changes if each.kind == FEES), Decimal(0)))
    now, then = figures(ask.this_year), figures(ask.last_year)
    return [tile(ask, 'Services booked', now[0], then[0], leads='#booked'),
            tile(ask, 'Extras booked', now[1], then[1], leads='#booked'),
            tile(ask, 'Taken off by discounts', now[2], dollars(then[2]), kind=Column.MONEY, leads='#adjusted'),
            tile(ask, 'Added by fees', now[3], dollars(then[3]), kind=Column.MONEY, leads='#adjusted')]
