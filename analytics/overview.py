"""The Overview tab: how many events, how many of them SGA funds, one term against another, what people book and who
LNL works for."""
from collections import Counter
from dataclasses import replace

from events import terms
from events.states import UNDECIDED, State
from finance import activity
from finance.models import ZERO, ClientType, dollars
from finance.reports import Column, plural

from . import charts
from .charts import (BARS, CLIENT_GROUPS, CLIENTS, COLORS, COUNTED_NOTE, COUNTS, EVENTS, FEE, GRAY, LINES, MONEY, MORE_NOTES, NO_CLIENT,
                     NOTHING, PER, SPLITS, VALUE_NOTES, YEAR_BEFORE, Answer, Chart, Choice, Select, Series, Switch,
                     columns, counting_for, during, none_seen, over_columns, served, started_terms, tile)
# What the first chart is split by moved to charts.py for Explore to share. Its tests still name these three here.
from .charts import NOTHING_BOOKED, Split, _by_service  # noqa: F401
from .crew import hours_on

TITLE = 'Overview'
#: What the foot of the tab says.
NOTES = (
    *VALUE_NOTES,
    "An SGA-funded event counts at its full service value, though nobody is charged for it, so service value is not what "
    "was billed or paid.",
    *MORE_NOTES,
    COUNTED_NOTE,
)
#: How many clients "Who we work for" names.
TOP_CLIENTS = 10
#: The steps either side of a term's weeks.
BEFORE_CLASSES, AFTER_CLASSES = 'Before classes', 'After classes'


#: What the tab reads that follows the reader from another tab and has no menu here: the service value tile counts the
#: rental fee or leaves it out. The bar says so when it isn't how the page opens (``views.bar``).
SETTINGS = (FEE,)
#: What the first chart counts and how it splits it. Anything else is asked on Explore, which the chart links to.
COUNT, SPLIT = 'events', 'kind'
#: What the first chart shows of events still to come, apart from the ones held.
COMING = Choice('coming', 'Still to come', (('booked', 'Booked'), ('all', 'Booked and not confirmed'),
                                            ('none', 'Leave out')))
#: What each is called, the statuses it holds and its color.
STAGES = {'Booked': ((State.CONFIRMED,), '--lnl-chart-booked'), 'Not confirmed yet': (UNDECIDED, '--lnl-chart-unsure')}


def over_time(work, ask):
    """Events by term: how many LNL held in each term, fiscal year or month, by kind of event, with the events still to
    come beside them. Explore counts and splits them any other way."""
    counting, split = counting_for(ask, COUNT), SPLITS[SPLIT]
    labels, _, column = columns(ask)
    coming = _to_come(ask, column, counting, len(labels))
    later = sum(1 for shows in ask.coming.values() for item in shows if column(item) is None)
    return over_columns(work, ask, 'over-time', counting, split, coming, later)


#: The groups of *SGA-funded and not*, from the bottom of the bar up, each in a color that stays its own.
FUNDED, REST, OWN = (*(dict(charts.FUNDING.options)[key] for key in ('funded', 'other')), CLIENT_GROUPS[ClientType.INTERNAL])
FUNDING_COLORS = {FUNDED: COLORS[1], REST: COLORS[0], OWN: GRAY}


def _funded_or_own(item, counting, ask):
    """SGA-funded or not, with LNL's own events apart: nobody asked for those, so they say nothing of either side, and
    there are enough of them to turn the answer round."""
    label = OWN if item.client_type == ClientType.INTERNAL else FUNDED if item.is_sga_funded else REST
    return [(label, counting.of(item), FUNDING_COLORS[label])]


def by_funding(work, ask):
    """SGA-funded and not: the events held in each fiscal year shown, the SGA-funded ones apart from the rest, and LNL's
    own in gray on top of both. Always by fiscal year, whatever the first chart's Per says."""
    by_year = replace(ask, picks={**dict(ask.picks.items()), PER.name: 'year'})
    answer = over_columns(work, by_year, 'funding', counting_for(ask, COUNT),
                          Split(SPLITS['funding'].label, _funded_or_own))
    answer.title = ''  # the card's own, where over_columns would say "Events by fiscal year"
    answer.series.sort(key=lambda series: list(FUNDING_COLORS).index(series.label))
    if any(series.label == OWN for series in answer.series):
        answer.covers += " LNL's own events are apart, in gray."
    return answer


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
    return [choice.select(ask) for choice in (PER, COMING)]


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
    return []


def load(ask):
    """The shows, and which of this year's this reader may see the client of. The older ones have only what the first
    chart reads (``COUNT`` and ``SPLIT``): no prices while it counts events, and nothing of what they booked while it
    splits them by kind. The same goes for one-off charges and hired gear, the crew's hours and the client categories'
    names."""
    count, split = COUNTS[COUNT], SPLITS[SPLIT]
    priced = count.unit == MONEY
    work = charts.load(ask, priced=priced, booked=split.booked, related=split.related, costs=count.costs,
                       followed=[term for term in (ask.term, ask.compared) if term is not None])
    if count.hours:
        ask.hours = hours_on(work)
    if split.categories:
        ask.categories = charts.client_categories()
    stages = {'booked': ['Booked'], 'all': list(STAGES), 'none': []}[COMING.of(ask)]
    # A year that is over has nothing still to come.
    stages = [] if ask.past else stages
    coming = (charts.load_coming(ask, [state for stage in stages for state in STAGES[stage][0]], priced, count.costs)
              if stages else [])
    ask.coming = {stage: [item for item in coming if item.event.state in STAGES[stage][0]] for stage in stages}
    charts.find_visible(ask, during(work, ask.this_year))
    return work


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('over-time', 'Events by term', over_time, _over_time_selects, wide=True, all_years=True,
          more=('Count or split it another way in Explore', 'explore')),
    Chart('term', 'One term against another', this_term, _term_selects, wide=True),
    Chart('funding', 'SGA-funded and not', by_funding, all_years=True),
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
        tile(ask, 'Events', len(now), len(then), leads=EVENTS),
        tile(ask, worth.label, value(now), dollars(value(then)), kind=Column.MONEY, leads=EVENTS),
        tile(ask, 'Clients', clients_of(now), clients_of(then), leads=CLIENTS),
    ]
