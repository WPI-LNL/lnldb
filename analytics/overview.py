"""The Overview tab: how many events, one term against another, what people book and who LNL works for."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Callable

from events import terms
from events.models import EventKind
from events.states import UNDECIDED, State
from finance import activity
from finance.models import ZERO, ClientType, dollars
from finance.reports import Column, plural

from . import charts
from .charts import (BARS, COLORS, COUNT, COUNTED_NOTE, COUNTS, FEE, GRAY, LINES, MONEY, MOST, NO_CLIENT, NO_TERM, NOTHING,
                     PER, PURPLE, STACKED, VALUE_NOTES, YEAR_BEFORE, YEARS, Answer, Chart, Choice, Select, Series, Switch,
                     client_group, columns, counting_for, drop_empty_no_term, during, none_seen,
                     picked, served, started_terms, tile, with_other)

TITLE = 'Overview'
#: What the foot of the tab says.
NOTES = (
    *VALUE_NOTES,
    "An SGA-funded event counts at its full service value, though nobody is charged for it, so service value is not what "
    "was billed or paid.",
    COUNTED_NOTE,
)
#: How many clients "Who we work for" names.
TOP_CLIENTS = 10
#: The first chart's groups for the ones too small to name, and for an event with no service.
OTHER, NOTHING_BOOKED = charts.OTHER, 'Nothing booked'
#: The first chart's group for LNL's fee on sub-rentals, which belongs to no service.
RENTAL_FEE = 'Rental fee'
#: The steps either side of a term's weeks.
BEFORE_CLASSES, AFTER_CLASSES = 'Before classes', 'After classes'


@dataclass(frozen=True)
class Split:
    """How the first chart is split. ``parts`` gives a show's groups as ``(label, figure, color or None)``. A split whose
    groups overlap when events are counted (one event books several services) is drawn as lines, never stacked, because
    a stack would add up to more events than there were. A split that reads what a show ``booked`` says so, and
    the older shows are loaded with it (``load``)."""
    label: str
    parts: Callable
    overlaps: bool = False
    booked: bool = False


def _by_kind(item, counting):
    kind = item.event.kind  # every event has one
    return [(kind.name, counting.of(item), PURPLE if kind.purpose == EventKind.Purpose.FILM else None)]


def _by_client_type(item, counting):
    unknown = item.client_type == ClientType.UNKNOWN
    return [(client_group(item), counting.of(item), GRAY if unknown else None)]


def _by_service(item, counting):
    names = sorted(item.booked)
    if counting.unit == MONEY:
        # With no service an event has no value, so by value it is in no group: a series that is always zero.
        fee = [(RENTAL_FEE, item.rental_fee, None)] if counting.rental_fee and item.rental_fee else []
        return [(name, item.value_in(name), None) for name in names] + fee
    if not names:
        return [(NOTHING_BOOKED, counting.of(item), GRAY)]
    return [(name, 1, None) for name in names]


SPLITS = {
    'kind': Split('Kind of event', _by_kind),
    'client': Split('Client type', _by_client_type),
    'service': Split('Service', _by_service, overlaps=True, booked=True),
}
COUNTED = Choice('count', 'Count', tuple((key, row.label) for key, row in COUNTS.items()))
SPLIT = Choice('split', 'Split by', tuple((key, row.label) for key, row in SPLITS.items()))
#: What the first chart shows of events still to come, apart from the ones held.
COMING = Choice('coming', 'Still to come', (('booked', 'Booked'), ('all', 'Booked and not confirmed'),
                                            ('none', 'Leave out')))
#: What each is called, the statuses it holds and its color.
STAGES = {'Booked': ((State.CONFIRMED,), '--lnl-chart-booked'), 'Not confirmed yet': (UNDECIDED, '--lnl-chart-unsure')}


def _add_up(work, column, split, counting, width):
    """Each group's figure in each of ``width`` columns, its color, and its total over them all."""
    figures, colors, totals = defaultdict(lambda: [counting.zero] * width), {}, Counter()
    for item in work:
        index = column(item)
        if index is None:
            continue
        for label, figure, color in split.parts(item, counting):
            figures[label][index] += figure
            totals[label] += figure
            colors[label] = color
    return figures, colors, totals


def _other(work, column, split, counting, figures, rest, overlaps):
    """The groups too small to name (``rest``), added up as one figure for each column."""
    width = len(figures[rest[0]])
    if not overlaps:
        return [sum((figures[label][index] for label in rest), counting.zero) for index in range(width)]
    # An event under two of the groups being added up is still one event.
    other = [0] * width
    for item in work:
        index = column(item)
        if index is not None and any(part[0] in rest for part in split.parts(item, counting)):
            other[index] += 1
    return other


def _to_come(ask, column, counting, width):
    """A series for each stage of events still to come: one figure a column, whatever the split, so they stand apart from
    what has happened."""
    found = []
    for stage, shows in ask.coming.items():
        data = [counting.zero] * width
        for item in shows:
            index = column(item)
            if index is not None:
                data[index] += counting.of(item)
        if any(data):
            found.append(Series(stage, data, STAGES[stage][1]))
    return found


def _notes(counting, split, per, overlaps, coming, later):
    """The line under the first chart: what it counts, and what a reader could otherwise take wrongly."""
    notes = ['%s, by %s.' % (counting.covers, split.label.lower())]
    if overlaps:
        notes.append('An event counts under each service it booked.')
    if coming:
        notes.append('Booked is confirmed and still to come.')
    if later:
        notes.append('%s after this fiscal year left out.' % plural(later, 'event', 'events'))
    if per == 'term':
        notes.append('Each term is whole, in the fiscal year its classes start in, so a few days of July count in the '
                     'E-Term before, and those of the first year shown are left out.')
    return ' '.join(notes)


def over_time(work, ask):
    """Events by term: what LNL did in each term or fiscal year, counted or priced, split one way."""
    counting, split = counting_for(ask, COUNTED.of(ask)), SPLITS[SPLIT.of(ask)]
    overlaps = split.overlaps and counting.unit == COUNT
    labels, spans, column = columns(ask)
    figures, colors, totals = _add_up(work, column, split, counting, len(labels))

    ranked = sorted(figures, key=lambda label: (-totals[label], label))
    coming = _to_come(ask, column, counting, len(labels))
    later = sum(1 for shows in ask.coming.values() for item in shows if column(item) is None)
    most = MOST - len(coming)
    kept, rest, colors = picked(ask, 'over-time', ranked, most, colors)
    series = [Series(label, figures[label], colors[label]) for label in kept]
    if rest:
        series.append(Series(OTHER, _other(work, column, split, counting, figures, rest, overlaps), colors[OTHER]))
    if overlaps:
        # A line of what was held stops at today. Running on to a term still to come, it would fall to nothing there.
        for each in series:
            each.data = [None if index < len(spans) and spans[index][0] > ask.today else figure
                         for index, figure in enumerate(each.data)]
    series += coming
    held = Counter(labels[index] for index in map(column, work) if index is not None) if overlaps else None
    booked = {each.label for each in coming}  # not held yet, so no part of the events held
    labels = drop_empty_no_term(ask, labels, series)
    return Answer(labels, series, PER.words(ask), counting.unit, LINES if overlaps else STACKED,
                  _notes(counting, split, PER.of(ask), overlaps, coming, later),
                  title='%s by %s' % (counting.label, PER.words(ask).lower()), muted=(NO_TERM,), spans=spans,
                  parts=((split.label, with_other(ranked, most)),),
                  whole=(lambda name, label: None if name in booked else held[label]) if overlaps else None,
                  whole_words='the events held then')


def this_term(work, ask):
    """One term against another, a year before unless another is picked: events adding up week by week through each. A
    whole term's line runs to its end and one still running stops at today, so it is labeled *so far* and the other is
    not cut to match. The days before the week classes start in are one step and the days after the week they end in
    another, so a break is a step and not a run of empty weeks."""
    term = ask.term
    if term is None:
        return Answer([], [], 'Week', shape=LINES, empty='No term typed in')
    before = ask.compared
    weeks = max(terms.weeks_in(period) for period in (term, before) if period is not None)
    labels = [BEFORE_CLASSES] + ['Week %d' % week for week in range(1, weeks + 1)] + [AFTER_CLASSES]

    def step(period, day):
        week = terms.week_of(period, day)
        return week if week <= terms.weeks_in(period) else weeks + 1

    def line(period):
        steps = Counter(step(period, item.day) for item in during(work, period))
        reached = step(period, ask.today) if period.last > ask.today else len(labels) - 1
        total, data = 0, []
        for index in range(len(labels)):
            total += steps[index]
            data.append(total if index <= reached else None)
        return data

    def name(period):
        return period.code + (' so far' if period.last > ask.today else '')

    series = [Series(name(term), line(term), COLORS[0])]
    if before is not None:
        series.append(Series(name(before), line(before), GRAY))
    missing = before is None and ask.against == YEAR_BEFORE
    return Answer(labels, series, 'Week', shape=LINES,
                  covers='Events held, added up through the term.' + (' No term typed in a year before.' if missing else ''),
                  title='%s against %s' % (term.code, before.code) if before is not None else term.code)


def services(work, ask):
    """What people book: the events using each service this fiscal year, beside the same days of last year."""
    series, names = [], set()
    for period, color in ((ask.this_year, COLORS[0]), (ask.last_year, GRAY)):
        used = Counter(name for item in during(work, period) for name in item.booked)
        names.update(used)
        series.append((period.label, used, color))
    order = activity.category_names()
    labels = sorted(names, key=lambda name: (-series[0][1][name], order.index(name) if name in order else len(order)))
    held = {period.label: len(during(work, period)) for period in (ask.this_year, ask.last_year)}
    return Answer(labels, [Series(label, [used[name] for name in labels], color) for label, used, color in series],
                  'Service', shape=BARS, covers='Events that booked each service. An event counts under each.',
                  whole=lambda period, _: held[period], whole_words='the events held in those dates')


def clients(work, ask):
    """Who we work for: the clients with the most events this fiscal year. LNL's own events are left out, and so is any
    event the reader may not see, because this chart names clients."""
    held = [item for item in during(work, ask.this_year) if item.client_type != ClientType.INTERNAL]
    seen = [item for item in held if ask.may_see(item.event.pk)]
    counts, names = Counter(), {}
    for item in seen:
        key = item.client.pk if item.client is not None else None
        counts[key] += 1
        names[key] = item.client.name if item.client is not None else NO_CLIENT
    ranked = sorted(counts, key=lambda key: (-counts[key], names[key]))
    top = [key for key in ranked if ask.shows('clients', names[key])][:TOP_CLIENTS]
    hidden = len(held) - len(seen)
    covers = "Events held, %s. LNL's own events are left out." % ask.this_year.label
    if hidden:
        covers += " %s left out." % plural(hidden, "event you can't see is", "events you can't see are")
    return Answer([names[key] for key in top], [Series('Events', [counts[key] for key in top], COLORS[0])], 'Client',
                  shape=BARS, covers=covers, empty=none_seen(hidden), parts=(('Client', [names[key] for key in ranked]),),
                  whole=lambda *_: len(held), whole_words='those events')


def _over_time_selects(ask):
    return [choice.select(ask) for choice in (YEARS, COUNTED, SPLIT, PER, COMING)]


def _term_selects(ask):
    """The term, as a button for each term of the year and a menu of years, and what it is compared with: the same term of
    another year first, since that is what most people want, then any other."""
    term, started = ask.term, started_terms(ask.today)
    if term is None:
        return []
    by_code = {period.code: period for period in started}
    before, compared = terms.year_before(term), ask.compared

    def leads(name):
        """The term a button opens: this year's, or the last one there was while this year's is still to come. A term
        compared with one some years before stays that many years from it."""
        same = [period for period in started if period.term == name]
        to = next((period for period in same if period.year == term.year), same[0])
        against = ask.against
        if against not in (YEAR_BEFORE, NOTHING):
            apart = terms.code_of(name, to.year - term.year + compared.year) if compared.term == term.term else None
            against = apart if apart in by_code and apart != to.code else None
        return to, {'term': to.code, 'against': against if against != YEAR_BEFORE else None}
    buttons = []
    for name in terms.LABELS:
        if any(period.term == name for period in started):
            to, changes = leads(name)
            buttons.append((name, '%s %d' % (to.label, to.year), changes, name == term.term))
    others = [period for period in started if period not in (term, before)]
    usual = ((YEAR_BEFORE, '%s, a year before' % before.code if before is not None else 'A year before'),
             (NOTHING, 'Nothing'))
    same = tuple((period.code, period.code) for period in others if period.term == term.term)
    rest = tuple((period.code, period.code) for period in others if period.term != term.term)
    against = YEAR_BEFORE if before is not None and ask.against == before.code else ask.against
    return [Switch('Term', tuple(buttons)),
            Select('term', 'Year', tuple((period.code, str(period.year)) for period in started if period.term == term.term),
                   term.code),
            Select('against', 'Against', usual + same + rest, against,
                   grouped=tuple(group for group in (('', usual), ('Other years', same), ('Other terms', rest)) if group[1]),
                   quiet=(term.code, before.code if before is not None else ''))]


def selects(ask):
    return [FEE.select(ask)]


def load(ask):
    """The shows, and which of this year's this reader may see the client of. The older ones have their prices only when
    the first chart counts money, and what they booked only when it is split by it."""
    priced = COUNTS[COUNTED.of(ask)].unit == MONEY
    work = charts.load(ask, priced=priced, booked=SPLITS[SPLIT.of(ask)].booked,
                       followed=[term for term in (ask.term, ask.compared) if term is not None])
    stages = {'booked': ['Booked'], 'all': list(STAGES), 'none': []}[COMING.of(ask)]
    # A year that is over has nothing still to come.
    stages = [] if ask.past else stages
    coming = charts.load_coming(ask, [state for stage in stages for state in STAGES[stage][0]], priced) if stages else []
    ask.coming = {stage: [item for item in coming if item.event.state in STAGES[stage][0]] for stage in stages}
    charts.find_visible(ask, during(work, ask.this_year))
    return work


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('over-time', 'Events by term', over_time, _over_time_selects, wide=True, all_years=True),
    Chart('term', 'One term against another', this_term, _term_selects, wide=True),
    Chart('services', 'What people book', services),
    Chart('clients', 'Who we work for', clients),
)


def tiles(work, ask):
    """The three figures across the top: events, service value and clients this fiscal year so far, each with the same
    days of last year under it. They count every event, seen or not, and name none. The clients tile counts clients
    other than LNL itself, as *Who we work for* does, so an event with no client or one of LNL's own adds to the first
    two tiles and not to the third."""
    now, then = during(work, ask.this_year), during(work, ask.last_year)
    worth = counting_for(ask, 'value')

    def value(items):
        return sum((worth.of(item) for item in items), ZERO)

    def clients_of(items):
        return len({item.client.pk for item in served(items)})
    return [
        tile(ask, 'Events', len(now), len(then)),
        tile(ask, worth.label, value(now), dollars(value(then)), kind=Column.MONEY),
        tile(ask, 'Clients', clients_of(now), clients_of(then)),
    ]
