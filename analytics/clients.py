"""The Clients tab: who comes back, how often, and where their events are."""
from collections import Counter, defaultdict

from django.db.models import Min, Q
from django.utils import timezone

from events.models import BaseEvent
from events.states import WENT_AHEAD
from finance import activity
from finance.models import ClientType, fiscal_year_for
from finance.reports import Column, Stat

from . import charts
from .charts import (BARS, COLORS, COUNTED_NOTE, GRAY, HEAT, STACKED, Answer, Chart, Series, during, in_years, span,
                     year_labels, year_spans, years_select)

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


def load(ask):
    """The shows of the years asked for and the last two, with what each booked, and which of them this reader may see
    the client of."""
    ask.term = None
    work = charts.load(ask, recent_priced=False, booked=True, related=('location__building',))
    if ask.user is not None:
        ask.visible = charts.visible(ask, in_years(work, ask))
    return work


def selects(ask):
    return [years_select(ask)]


def _served(work):
    """The shows done for a client other than LNL itself."""
    return [item for item in work if item.client is not None and item.client_type != ClientType.INTERNAL]


def first_years(ask):
    """The fiscal year of each client's first event on file, by its id, as the one billed or as a client on it. Two
    queries, for every client there is: naming the ones wanted took the database ten times as long. A page asks once."""
    if ask.first_years is not None:
        return ask.first_years
    held = Q(WENT_AHEAD, kind__counts_in_stats=True, datetime_start__lte=timezone.now())
    first = {}
    for field in ('billing_org', 'org'):
        for pk, start in (BaseEvent.objects.filter(held, **{field + '__isnull': False}).order_by().values(field)
                          .annotate(first=Min('datetime_start')).values_list(field, 'first')):
            if pk not in first or start < first[pk]:
                first[pk] = start
    ask.first_years = {pk: fiscal_year_for(timezone.localtime(start).date()) for pk, start in first.items()}
    return ask.first_years


def new_and_returning(work, ask):
    """How many of each year's clients were new, and how many had been before."""
    years, by_year = sorted(ask.years), defaultdict(set)
    events = Counter()
    served = _served(in_years(work, ask))
    first = first_years(ask)
    for item in served:
        year = fiscal_year_for(item.day)
        by_year[year].add(item.client.pk)
        events[year] += first.get(item.client.pk, year) == year
    new = [sum(1 for pk in by_year[year] if first.get(pk, year) == year) for year in years]
    return Answer(year_labels(ask), [Series('Returning', [len(by_year[year]) - count for year, count in zip(years, new)],
                                            COLORS[0]), Series('New', new, COLORS[1]),
                                     Series('Events for new clients', [events[year] for year in years], GRAY, drawn=False)],
                  'Fiscal year', shape=STACKED, empty='No clients', spans=year_spans(ask),
                  covers='Clients with an event held that year. New is their first event on file.')


def regulars(work, ask):
    """The clients with the most events, year by year. Only events whose client the reader may see."""
    served = _served(in_years(work, ask))
    seen = [item for item in served if ask.visible is None or item.event.pk in ask.visible]
    names, counts, totals = {}, Counter(), Counter()
    for item in seen:
        names[item.client.pk] = item.client.name
        counts[item.client.pk, fiscal_year_for(item.day)] += 1
        totals[item.client.pk] += 1
    top = sorted(totals, key=lambda pk: (-totals[pk], names[pk]))[:TOP_CLIENTS]
    covers = 'Events held each year for the clients with the most.'
    hidden = len(served) - len(seen)
    if hidden:
        covers += " %d you can't see left out." % hidden
    return Answer([names[pk] for pk in top],
                  [Series(label, [counts[pk, year] for pk in top], COLORS[0])
                   for label, year in zip(year_labels(ask), sorted(ask.years))]
                  + [Series('All of them', [totals[pk] for pk in top], GRAY, drawn=False)],
                  'Client', shape=HEAT, covers=covers,
                  empty='No events you can see. %d left out.' % hidden if hidden else 'No events')


def _building(item):
    location = item.event.location
    return location.building.name if location is not None and location.building is not None else NO_BUILDING


def buildings(work, ask):
    """Where the events are: this fiscal year, beside the same days of last year."""
    this = ask.this_year
    last = this.year_earlier()
    now, then = (Counter(_building(item) for item in during(work, period)) for period in (this, last))
    top = sorted({*now, *then}, key=lambda name: (-now[name], -then[name], name))[:TOP_BUILDINGS]
    return Answer(top, [Series(this.label, [now[name] for name in top], COLORS[0]),
                        Series(last.label, [then[name] for name in top], GRAY)],
                  'Building', shape=BARS, muted=(NO_BUILDING,), covers='Events held in each building, the busiest first.')


def building_services(work, ask):
    """What each building books: the events in it that used each service, over every year asked for."""
    shows = in_years(work, ask)
    totals, grid = Counter(), Counter()
    for item in shows:
        name = _building(item)
        totals[name] += 1
        for service in item.booked:
            grid[name, service] += 1
    top = sorted(totals, key=lambda name: (-totals[name], name))[:TOP_BUILDINGS]
    services = [name for name in activity.category_names() if any(grid[building, name] for building in top)]
    return Answer(top, [Series(service, [grid[name, service] for name in top], COLORS[0]) for service in services]
                  + [Series('Events', [totals[name] for name in top], GRAY, drawn=False)],
                  'Building', shape=HEAT, empty='Nothing booked',
                  covers='Events that booked each service, %s. An event counts under each.' % span(ask))


#: Every chart on the tab, in the order the page shows them.
CHARTS = (
    Chart('new', 'New and returning clients', new_and_returning, all_years=True, tall=True),
    Chart('regulars', 'Who comes back', regulars, all_years=True),
    Chart('buildings', 'Where events are', buildings),
    Chart('building-services', 'What each building books', building_services, all_years=True),
)


def tiles(work, ask):
    """This fiscal year so far beside the same days of last year: clients, new ones, and buildings worked in."""
    this = ask.this_year
    last = this.year_earlier()
    now, then = during(work, this), during(work, last)
    clients = [{item.client.pk for item in _served(items)} for items in (now, then)]
    first = first_years(ask)
    new = [sum(1 for pk in found if first.get(pk) == year)
           for found, year in zip(clients, (ask.fiscal_year, ask.fiscal_year - 1))]
    places = [len({_building(item) for item in items} - {NO_BUILDING}) for items in (now, then)]

    def stat(label, pair):
        return Stat('%s, %s' % (label, this.label), pair[0], '%s in %s' % (pair[1], last.label), kind=Column.NUMBER)
    return [stat('Clients', [len(found) for found in clients]), stat('New clients', new), stat('Buildings', places)]
