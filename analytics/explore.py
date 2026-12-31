"""The Explore tab: one thing counted, split one way over time and two ways in a table, all picked by the reader.

It answers the question nobody built a chart for. What can be counted and how it can be split are the rows of
``charts.COUNTS`` and ``charts.SPLITS``, so a new row there is a new choice here.
"""
from collections import Counter

from finance.models import dollars
from finance.reports import Column

from . import charts
from .charts import (COLORS, COUNT, COUNTED_NOTE, COUNTS, EVENTS, FEE, HEAT, MONEY, MORE_NOTES, OTHER, PER, SPLITS,
                     VALUE_NOTES, Answer, Chart, Choice, Series, biggest, counting_for, during, in_years, over_columns,
                     span, tile, whole_hours)
from .crew import hours_on

TITLE = 'Explore'
#: What the foot of the tab says.
NOTES = (*VALUE_NOTES, *MORE_NOTES, COUNTED_NOTE)
#: The table names this many groups down its side and this many across, the biggest, and adds up the rest.
MOST_ROWS, MOST_COLUMNS = 12, 8
NO_SECOND = 'none'
COUNTED = Choice('count', 'Count', tuple((key, row.label) for key, row in COUNTS.items()))
SPLIT = Choice('split', 'Split by', tuple((key, row.label) for key, row in SPLITS.items()))
AND = Choice('and', 'And by', ((NO_SECOND, 'Nothing'), *SPLIT.options))


def _second(ask):
    """The second split, or None when none is picked or it is the first again."""
    return SPLITS[AND.of(ask)] if AND.of(ask) not in (NO_SECOND, SPLIT.of(ask)) else None


def selects(ask):
    # The rental fee is part of service value, and of nothing else that can be counted.
    fee = (FEE,) if COUNTED.of(ask) == 'value' else ()
    return [choice.select(ask) for choice in (COUNTED, SPLIT, AND, PER, *fee)]


def load(ask):
    """The shows of the years asked for and the last two, with only what the count and the splits picked read: prices for
    a count of money, one-off charges and hired gear for one that says so, the crew's hours when those are counted, and what
    was booked, the building or the client categories' names when a split reads them. One chart's file loads nothing only
    the other chart's split reads."""
    count = COUNTS[COUNTED.of(ask)]
    first, second = SPLITS[SPLIT.of(ask)], _second(ask)
    splits = [first] if second is None or ask.picks.get('csv') == 'explore' else [first, second]
    priced = count.unit == MONEY
    work = charts.load(ask, priced=priced, recent_priced=priced, costs=count.costs,
                       booked=any(split.booked for split in splits),
                       related=tuple({name for split in splits for name in split.related}))
    if count.hours:
        ask.hours = hours_on(work)
    if any(split.categories for split in splits):
        ask.categories = charts.client_categories()
    return work


def over_time(work, ask):
    """What was picked, in each term, fiscal year or month, split one way."""
    return over_columns(work, ask, 'explore', counting_for(ask, COUNTED.of(ask)), SPLITS[SPLIT.of(ask)])


def _named(ask, totals, most, group):
    """The groups of one side of the table to name, biggest first, the rest, and every name for its Show menu."""
    ranked = sorted(totals, key=lambda name: (-totals[name], name))
    kept, rest = biggest([name for name in ranked if ask.shows('two-way', name)], most)
    return kept, set(rest), (group, ranked)


def two_way(work, ask):
    """The same count over every year asked for, by one split down the side and a second across. A figure that is shared
    out among an event's services (service value) is shared out here too, and any other is whole under each group."""
    counting, first, second = counting_for(ask, COUNTED.of(ask)), SPLITS[SPLIT.of(ask)], _second(ask)
    if second is None:
        return Answer([], [], first.label, counting.unit, HEAT, empty='Pick a second split under And by.',
                      covers='%s, by %s.' % (counting.covers, first.words))
    grid, down, across = Counter(), Counter(), Counter()
    for item in in_years(work, ask):
        whole = counting.of(item)
        for row, row_figure, _ in first.parts(item, counting, ask):
            for column, column_figure, _ in second.parts(item, counting, ask):
                # The part of the figure that is in both groups: the smaller, where one side shares it out.
                figure = whole if row_figure == column_figure == whole else min(row_figure, column_figure, key=abs)
                grid[row, column] += figure
                down[row] += figure
                across[column] += figure
    rows, other_rows, row_names = _named(ask, down, MOST_ROWS, first.label)
    columns, other_columns, column_names = _named(ask, across, MOST_COLUMNS, second.label)

    def cell(row, column):
        inside = [(r, c) for r in (other_rows if row == OTHER else [row]) for c in (other_columns if column == OTHER else [column])]
        figure = sum((grid[key] for key in inside), counting.zero)
        return whole_hours(figure) if counting.hours else figure
    rows, columns = rows + [OTHER] * bool(other_rows), columns + [OTHER] * bool(other_columns)
    covers = '%s, %s, by %s and %s.' % (counting.covers, span(ask.years), first.words, second.words)
    if counting.note:
        covers += ' ' + counting.note
    if (first.overlaps or second.overlaps) and not counting.in_services:
        covers += ' An event counts under each service it booked.'
    return Answer(rows, [Series(column, [cell(row, column) for row in rows], COLORS[0]) for column in columns],
                  first.label, counting.unit, HEAT, covers=covers, parts=(row_names, column_names),
                  title='%s by %s and %s' % (counting.label, first.words, second.words))


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('explore', 'Over time', over_time, wide=True, all_years=True),
    Chart('two-way', 'Two ways', two_way, wide=True, all_years=True),
)


def tiles(work, ask):
    """What was picked, this fiscal year so far beside the same days of last year, and the events behind it."""
    counting = counting_for(ask, COUNTED.of(ask))
    now, then = during(work, ask.this_year), during(work, ask.last_year)
    events = tile(ask, 'Events', len(now), len(then), leads=EVENTS)
    if counting.unit == COUNT and not counting.hours:
        return [events]

    def total(items):
        figure = sum((counting.of(item) for item in items), counting.zero)
        return whole_hours(figure) if counting.hours else figure
    money = counting.unit == MONEY
    then_words = dollars(total(then)) if money else total(then)
    return [tile(ask, counting.label, total(now), then_words, kind=Column.MONEY if money else Column.NUMBER,
                 leads=charts.value_leads(ask) if COUNTED.of(ask) == 'value' else EVENTS), events]
