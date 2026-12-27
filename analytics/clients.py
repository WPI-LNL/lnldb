"""The Clients tab: who comes back, how often, and where their events are."""
from collections import Counter, defaultdict

from django.db.models import Min, Q
from django.utils import timezone

from events.models import BaseEvent
from events.states import WENT_AHEAD
from finance import activity
from finance.models import fiscal_year_for

from . import charts
from .charts import (BARS, COLORS, COUNTED_NOTE, GRAY, HEAT, STACKED, YEARS, Answer, Chart, Series, day_of, during,
                     in_years, none_seen, only_visible, served, span, tile, year_labels, year_spans)

TITLE = 'Clients'
#: How many clients and buildings a chart names.
TOP_CLIENTS, TOP_BUILDINGS = 15, 10
NO_BUILDING = 'No place given'
#: What the foot of the tab says.
NOTES = (
    "A client is who the event was billed to, or else the first client on it. LNL's own events and events with no client "
    "are left out of the charts about clients.",
    "A client is new in the fiscal year of its first event on file, in any year, whatever the menus at the top leave out.",
    "A place is where the event happened, under the name it has in the database.",
    COUNTED_NOTE,
)


def selects(ask):
    return [YEARS.select(ask)]


def load(ask):
    """The shows of the years asked for and the last two, with what each booked, and which of them this reader may see
    the client of."""
    work = charts.load(ask, recent_priced=False, booked=True, related=('location__building',))
    charts.find_visible(ask, in_years(work, ask))
    return work


def first_years(ask):
    """The fiscal year of each client's first event on file, by its id, as the one billed or as a client on it. Two
    queries, for every client there is: naming the ones wanted took the database ten times as long. A page asks once.
    Narrowed to one client, the first is among the events the reader may see, as every figure there is."""
    if ask.first_years is not None:
        return ask.first_years
    held = Q(WENT_AHEAD, kind__counts_in_stats=True, datetime_start__lte=timezone.now())
    first = {}
    for field in ('billing_org', 'org'):
        for pk, start in (BaseEvent.objects.filter(held, *only_visible(ask), **{field + '__isnull': False})
                          .order_by().values(field).annotate(first=Min('datetime_start')).values_list(field, 'first')):
            if pk not in first or start < first[pk]:
                first[pk] = start
    ask.first_years = {pk: fiscal_year_for(day_of(start)) for pk, start in first.items()}
    return ask.first_years


def new_and_returning(work, ask):
    """How many of each year's clients were new, and how many had been before."""
    years, by_year, events, first = ask.years, defaultdict(set), Counter(), first_years(ask)
    for item in served(in_years(work, ask)):
        year = fiscal_year_for(item.day)
        by_year[year].add(item.client.pk)
        events[year] += first.get(item.client.pk, year) == year
    new = [sum(1 for pk in by_year[year] if first.get(pk, year) == year) for year in years]
    returning = [len(by_year[year]) - count for year, count in zip(years, new)]
    return Answer(year_labels(ask), [Series('Returning', returning, COLORS[0]), Series('New', new, COLORS[1]),
                                     Series('Events for new clients', [events[year] for year in years], GRAY, drawn=False)],
                  'Fiscal year', shape=STACKED, empty='No clients', spans=year_spans(ask),
                  covers='Clients with an event held that year. New is their first event on file.')


def regulars(work, ask):
    """The clients with the most events, year by year. Only events whose client the reader may see."""
    held = served(in_years(work, ask))
    seen = [item for item in held if ask.may_see(item.event.pk)]
    names, counts, totals = {}, Counter(), Counter()
    for item in seen:
        names[item.client.pk] = item.client.name
        counts[item.client.pk, fiscal_year_for(item.day)] += 1
        totals[item.client.pk] += 1
    ranked = sorted(totals, key=lambda pk: (-totals[pk], names[pk]))
    top = [pk for pk in ranked if ask.shows('regulars', names[pk])][:TOP_CLIENTS]
    whole = dict(zip(year_labels(ask), (sum(counts[pk, year] for pk in ranked) for year in ask.years)))
    covers = 'Events held each year for the clients with the most.'
    hidden = len(held) - len(seen)
    if hidden:
        covers += " %d you can't see left out." % hidden
    return Answer([names[pk] for pk in top],
                  [Series(label, [counts[pk, year] for pk in top], COLORS[0])
                   for label, year in zip(year_labels(ask), ask.years)]
                  + [Series('All of them', [totals[pk] for pk in top], GRAY, drawn=False)],
                  'Client', shape=HEAT, covers=covers,
                  empty=none_seen(hidden), parts=(('Client', [names[pk] for pk in ranked]),),
                  whole=lambda year, _: whole.get(year), whole_words="that year's events for clients")


def _building(item):
    location = item.event.location
    return location.building.name if location is not None and location.building is not None else NO_BUILDING


def buildings(work, ask):
    """Where the events are: this fiscal year, beside the same days of last year."""
    this, last = ask.this_year, ask.last_year
    now, then = (Counter(_building(item) for item in during(work, period)) for period in (this, last))
    ranked = sorted({*now, *then}, key=lambda name: (-now[name], -then[name], name))
    top = [name for name in ranked if ask.shows('buildings', name)][:TOP_BUILDINGS]
    whole = {this.label: sum(now.values()), last.label: sum(then.values())}
    return Answer(top, [Series(this.label, [now[name] for name in top], COLORS[0]),
                        Series(last.label, [then[name] for name in top], GRAY)],
                  'Building', shape=BARS, muted=(NO_BUILDING,), covers='Events held in each building, the busiest first.',
                  parts=(('Building', ranked),), whole=lambda period, _: whole[period],
                  whole_words='the events held in those dates')


def building_services(work, ask):
    """What each building books: the events in it that used each service, over every year asked for."""
    shows = in_years(work, ask)
    totals, grid = Counter(), Counter()
    for item in shows:
        name = _building(item)
        totals[name] += 1
        for service in item.booked:
            grid[name, service] += 1
    ranked = sorted(totals, key=lambda name: (-totals[name], name))
    top = [name for name in ranked if ask.shows('building-services', name)][:TOP_BUILDINGS]
    services = [name for name in activity.category_names() if any(grid[building, name] for building in top)]
    return Answer(top, [Series(service, [grid[name, service] for name in top], COLORS[0]) for service in services]
                  + [Series('Events', [totals[name] for name in top], GRAY, drawn=False)],
                  'Building', shape=HEAT, empty='Nothing booked',
                  covers='Events that booked each service, %s. An event counts under each.' % span(ask.years),
                  parts=(('Building', ranked), ('Service', services)), whole=lambda _, name: totals[name],
                  whole_words='the events in each building')


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('new', 'New and returning clients', new_and_returning, all_years=True, tall=True),
    Chart('regulars', 'Who comes back', regulars, all_years=True),
    Chart('buildings', 'Where events are', buildings),
    Chart('building-services', 'What each building books', building_services, all_years=True),
)


def tiles(work, ask):
    """This fiscal year so far beside the same days of last year: clients, new ones, and buildings worked in."""
    first = first_years(ask)
    figures = []
    for period, year in ((ask.this_year, ask.fiscal_year), (ask.last_year, ask.fiscal_year - 1)):
        held = during(work, period)
        clients = {item.client.pk for item in served(held)}
        figures.append((len(clients), sum(1 for pk in clients if first.get(pk) == year),
                        len({_building(item) for item in held} - {NO_BUILDING})))
    return [tile(ask, label, now, then) for label, now, then in zip(('Clients', 'New clients', 'Buildings'), *figures)]
