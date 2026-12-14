"""
Demand: when requests arrive and how far ahead, which clients are new, what became of requests, which days and hours
are busiest, which buildings use which services, films by term, and what clients said in the survey.

Like :mod:`analytics.metrics`, each function takes the facts (:mod:`analytics.facts`), the charge lines and the
:class:`~analytics.metrics.Options` a page asked for, and returns a finance ``Report`` with no HTML in it; the page, its
CSV and its charts read the same figures. The grids (the calendar, weekday by hour, building by service) are heat
tables: each figure is written in its cell and shaded by its size.
"""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Min, Q
from django.utils import timezone

from analytics.facts import BOOKED, CALLED_OFF, HELD, NOT_CONFIRMED, NOT_COUNTED_LEFT_OUT
from analytics.metrics import (_by_year, _categories, _dates, _milestone_words, _terms, _type_order, _wanted,
                               _year_columns, _year_row, chart, notes, type_name)
from data.terms import term_for
from events.models import BaseEvent, EventKind, StatusChange
from events.states import NOT_OFF, OFF, State
from finance.calculators import _percent
from finance.models import ClientType, fiscal_year_bounds, fiscal_year_for
from finance.reports import Column, Report, Row, Section, Stat, _day

#: How far ahead a request came, from the day it was recorded to the event's start: ``(label, under this many days)``.
LEAD_BANDS = (('Under a week', 7), ('One to two weeks', 14), ('Two to four weeks', 28), ('One to three months', 91),
              ('More than three months', None))
ENTERED_AFTER = 'Entered after it started'
#: Under this many days ahead is short notice.
SHORT_NOTICE_DAYS = 14
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
#: How many buildings the year by year table names before the rest are one row.
TOP_BUILDINGS = 12


# ---------------------------------------------------------------------------
# Lead time
# ---------------------------------------------------------------------------

def lead_days(event):
    """Whole days from the request being recorded to the event's start, or ``None`` when it was recorded after the
    event started: an event from the old system carries the day it was imported, and one typed in afterwards the
    day it was typed, so neither says how far ahead anybody asked."""
    days = (event.datetime_start - event.submitted_on).days
    return days if days >= 0 else None


def lead_band(event):
    days = lead_days(event)
    if days is None:
        return ENTERED_AFTER
    for label, under in LEAD_BANDS:
        if under is None or days < under:
            return label


def _short_share(shows):
    """The share of events with a lead time that came with under two weeks' notice, or ``None`` when none has one."""
    known = [lead_days(fact.event) for fact in shows]
    known = [days for days in known if days is not None]
    return _percent(sum(1 for days in known if days < SHORT_NOTICE_DAYS), len(known)) if known else None


def lead_time(facts, lines, options):
    wanted = _wanted(facts, options)
    by_year = _by_year(wanted)
    columns = [Column('line', 'Notice')] + _year_columns(options, Column.NUMBER)
    rows = []
    for label in [band for band, _ in LEAD_BANDS] + [ENTERED_AFTER]:
        rows.append(_year_row(label, {year: sum(1 for fact in by_year.get(year, []) if lead_band(fact.event) == label)
                                      for year in options.years}, options,
                              note='Recorded after the event began, so no lead time' if label == ENTERED_AFTER
                              else ''))
    share_columns = [Column('line', 'Client type')] + _year_columns(options, Column.PERCENT)
    share_rows = [_year_row(name, {year: _short_share([f for f in by_year.get(year, []) if type_name(f) == name])
                                   for year in options.years}, options)
                  for name in _type_order(wanted)]
    share_total = _year_row('All events', {year: _short_share(by_year.get(year, [])) for year in options.years},
                            options)
    return Report('lead-time', 'Lead time', options.period, _dates(options), options.file_part, columns, [
        Section('How far ahead events were asked for', rows, chart='lead-time', empty="No events."),
        Section('Short notice: the share asked for under two weeks ahead', share_rows, share_total,
                columns=share_columns, empty="No events."),
    ])


# ---------------------------------------------------------------------------
# New and returning clients
# ---------------------------------------------------------------------------

def first_years(client_pks):
    """``{client pk: the fiscal year of its first counted event on file}``, as payer or as a client, over every year.
    Two queries, whatever the number of clients."""
    counted = Q(kind__counts_in_stats=True) & NOT_OFF
    first = {}
    for field in ('billing_org', 'org'):
        found = (BaseEvent.objects.filter(counted, **{'%s__in' % field: client_pks})
                 .values(field).annotate(first=Min('datetime_start')).values_list(field, 'first'))
        for pk, start in found:
            if pk is not None and (pk not in first or start < first[pk]):
                first[pk] = start
    return {pk: fiscal_year_for(timezone.localtime(start).date()) for pk, start in first.items()}


def clients(facts, lines, options):
    wanted = [fact for fact in _wanted(facts, options) if fact.payer is not None and fact.group != ClientType.INTERNAL]
    by_year = _by_year(wanted)
    payers = {fact.payer.pk for fact in wanted}
    first = first_years(list(payers))
    for fact in wanted:  # a multi-bill's Bill to may not be on any event of its own
        first[fact.payer.pk] = min(first.get(fact.payer.pk, fact.fiscal_year), fact.fiscal_year)
    columns = [Column('line', 'Clients')] + _year_columns(options, Column.NUMBER)

    def count(year, new):
        return len({fact.payer.pk for fact in by_year.get(year, []) if (first[fact.payer.pk] == year) == new})

    new = {year: count(year, True) for year in options.years}
    back = {year: count(year, False) for year in options.years}
    rows = [_year_row('New', new, options, note='Their first event on file'),
            _year_row('Returning', back, options, note='Had an event in an earlier year'),
            _year_row('Events for new clients', {year: sum(1 for fact in by_year.get(year, [])
                                                          if first[fact.payer.pk] == year)
                                                 for year in options.years}, options)]
    total = _year_row('Clients', {year: new[year] + back[year] for year in options.years}, options)
    return Report('clients', 'New and returning clients', options.period, _dates(options), options.file_part, columns,
                  [Section('New and returning clients', rows, total, chart='clients')],
                  notes=["A client is who paid. It is new in the year of its first counted event on file, as payer or "
                         "as a client, in any year. LNL's own events are left out."])


# ---------------------------------------------------------------------------
# What became of requests
# ---------------------------------------------------------------------------

def _called_off_by(pks):
    """``{event pk: 'client' or 'lnl'}`` from the latest move to Cancelled or Declined that says who called it off."""
    found = {}
    for event, who in (StatusChange.objects.filter(event__in=pks, to_state__in=OFF).exclude(called_off_by='')
                       .order_by('at', 'pk').values_list('event', 'called_off_by')):
        found[event] = who
    return found


OUTCOMES = (
    ('Held', 'Happened, or confirmed and over'),
    ('Booked', 'Confirmed, still to come'),
    ('Not confirmed yet', 'Requested, expected or accepted'),
    ('Declined', 'LNL said no'),
    ('Cancelled by the client', ''),
    ('Cancelled by LNL', ''),
    ('Cancelled, not said by whom', 'Before the status log asked'),
)


def outcome_of(fact, who):
    if fact.stage == HELD:
        return 'Held'
    if fact.stage == BOOKED:
        return 'Booked'
    if fact.stage == NOT_CONFIRMED:
        return 'Not confirmed yet'
    if fact.event.state == State.DECLINED:
        return 'Declined'
    return {StatusChange.CLIENT: 'Cancelled by the client', StatusChange.LNL: 'Cancelled by LNL'}.get(
        who, 'Cancelled, not said by whom')


def outcomes(facts, lines, options):
    """Every event of a kind that counts, whatever became of it, by the fiscal year it was for."""
    years = set(options.years)
    shows = [fact for fact in facts if fact.fiscal_year in years and fact.event.kind.counts_in_stats
             and fact.why_not != NOT_COUNTED_LEFT_OUT
             and (options.include_lnl_own or fact.group != ClientType.INTERNAL)]
    who = _called_off_by([fact.pk for fact in shows if fact.stage == CALLED_OFF])
    by_year = _by_year(shows)
    columns = [Column('line', 'What became of it')] + _year_columns(options, Column.NUMBER)
    rows = [_year_row(label, {year: sum(1 for fact in by_year.get(year, [])
                                        if outcome_of(fact, who.get(fact.pk)) == label) for year in options.years},
                      options, note=note) for label, note in OUTCOMES]
    total = _year_row('Every request', {year: len(by_year.get(year, [])) for year in options.years}, options)
    went = Row({'line': 'Share held or booked', **{
        'y%s' % year: _percent(sum(1 for f in by_year.get(year, []) if f.stage in (HELD, BOOKED)),
                               len(by_year.get(year, []))) if by_year.get(year) else None
        for year in options.years}}, kind=Column.PERCENT, note='Requests that went ahead')
    return Report('outcomes', 'What became of requests', options.period, _dates(options), options.file_part, columns, [
        Section('What became of requests', rows + [went], total, chart='outcomes'),
    ], notes=["Every event of a kind that counts in stats, by the year it was for. Who called an event off is asked "
              "when it is cancelled, so older ones don't say."])


# ---------------------------------------------------------------------------
# When: the calendar, weekday by hour, and the busiest moments
# ---------------------------------------------------------------------------

def _local(moment):
    return timezone.localtime(moment)


def calendar(facts, lines, options):
    """The last year asked for, a row a week and a column a weekday, counting the events that start each day."""
    year = options.years[-1]
    first, last = fiscal_year_bounds(year)
    days = defaultdict(int)
    for fact in _wanted(facts, options):
        if fact.fiscal_year == year:
            days[fact.day] += 1
    columns = ([Column('week', 'Week of'), Column('term', 'Term')]
               + [Column('d%s' % index, name[:3], Column.NUMBER, title=name) for index, name in enumerate(WEEKDAYS)]
               + [Column('total', 'Week', Column.NUMBER, shaded=False)])
    # A year still running stops at the later of today and its last booked event, not at a column of empty weeks.
    shown_to = last if options.complete(year) else min(last, max([options.today, *days]))
    rows = []
    monday = first - datetime.timedelta(days=first.weekday())
    while monday <= shown_to:
        cells = {'week': _day(monday), 'term': term_for(max(monday, first)).code}
        total = 0
        for index in range(7):
            day = monday + datetime.timedelta(days=index)
            if first <= day <= last:
                cells['d%s' % index] = days.get(day, 0)
                total += days.get(day, 0)
        cells['total'] = total
        rows.append(Row(cells, tone='' if total else 'muted'))
        monday += datetime.timedelta(days=7)
    return Report('calendar', 'Calendar', options.label(year), _dates(options), options.file_part, columns,
                  [Section('Events each day, %s' % options.label(year), rows, heat=True, find=True,
                           note='Each event counts on the day it starts. A week of nothing is greyed.')])


def day_and_hour(facts, lines, options):
    """Weekday by the hour events start, over every year asked for. An event whose times aren't known is left out."""
    grid = defaultdict(int)
    for fact in _wanted(facts, options):
        if not fact.event.time_unknown:
            start = _local(fact.event.datetime_start)
            grid[(start.hour, start.weekday())] += 1
    hours = sorted({hour for hour, _ in grid})
    columns = ([Column('hour', 'Starts')]
               + [Column('d%s' % index, name[:3], Column.NUMBER, title=name) for index, name in enumerate(WEEKDAYS)]
               + [Column('total', 'Every day', Column.NUMBER, shaded=False)])
    rows = []
    for hour in hours:
        cells = {'hour': datetime.time(hour).strftime('%I %p').lstrip('0').lower().replace(' ', ' ')}
        for index in range(7):
            cells['d%s' % index] = grid.get((hour, index), 0)
        cells['total'] = sum(grid.get((hour, index), 0) for index in range(7))
        rows.append(Row(cells))
    total = Row({'hour': 'Every hour', 'total': sum(grid.values()),
                 **{'d%s' % index: sum(grid.get((hour, index), 0) for hour in hours) for index in range(7)}})
    return Report('day-and-hour', 'Day and hour', options.period, _dates(options), options.file_part, columns,
                  [Section('When events start: weekday by hour', rows, total, heat=True, empty="No events.",
                           note='Every year asked for together, by the hour each event starts.')])


def _overlaps(shows):
    """``(most at once, when, {day: most at once that day})`` for some events, from start to end. An event whose
    times aren't known is left out, since it would span its whole day."""
    moments = []
    for fact in shows:
        event = fact.event
        if event.time_unknown or event.datetime_end <= event.datetime_start:
            continue
        moments.append((event.datetime_start, 1))
        moments.append((event.datetime_end, -1))
    moments.sort(key=lambda moment: (moment[0], moment[1]))  # an end before a start at the same minute
    running, most, when, by_day = 0, 0, None, defaultdict(int)
    for moment, step in moments:
        running += step
        if step > 0:
            day = _local(moment).date()
            by_day[day] = max(by_day[day], running)
            if running > most:
                most, when = running, moment
    return most, when, by_day


def busiest(facts, lines, options):
    """The most events running at once, and how many days had two or more at once, for every event and for each
    service."""
    wanted = _wanted(facts, options)
    by_year = _by_year(wanted)
    categories = _categories()
    columns = [Column('line', 'Events')] + _year_columns(options, Column.NUMBER)
    most_rows, two_rows = [], []
    for label, test in [('Every event', lambda fact: True)] + [
            (name, lambda fact, name=name: name in fact.categories) for name in categories]:
        most, two = {}, {}
        for year in options.years:
            peak, _, by_day = _overlaps([fact for fact in by_year.get(year, []) if test(fact)])
            most[year] = peak
            two[year] = sum(1 for count in by_day.values() if count >= 2)
        if label != 'Every event' and not any(most.values()):
            continue
        most_rows.append(_year_row(label, most, options))
        two_rows.append(_year_row(label, two, options))
    _, _, by_day = _overlaps(wanted)
    top = sorted(by_day.items(), key=lambda item: (-item[1], item[0]))[:10]
    day_columns = [Column('day', 'Day', Column.DATE), Column('weekday', 'Weekday'), Column('term', 'Term'),
                   Column('most', 'Most at once', Column.NUMBER), Column('starting', 'Events that day', Column.NUMBER)]
    starting = defaultdict(int)
    for fact in wanted:
        starting[fact.day] += 1
    day_rows = [Row({'day': day, 'weekday': WEEKDAYS[day.weekday()], 'term': term_for(day).code, 'most': count,
                     'starting': starting.get(day, 0)}) for day, count in top if count > 1]
    return Report('busiest', 'Busiest moments', options.period, _dates(options), options.file_part, columns, [
        Section('Most events running at once', most_rows, empty="No events.",
                note='From each event\'s start to its end, for every event and for the events booking each service.'),
        Section('Days with two or more events running at once', two_rows, empty="No events."),
        Section('The busiest days', day_rows, columns=day_columns, empty="No day had two events at once."),
    ])


# ---------------------------------------------------------------------------
# Where: buildings
# ---------------------------------------------------------------------------

def _building(fact):
    location = fact.event.location
    return location.building.name if location is not None and location.building_id else 'No building'


def buildings(facts, lines, options):
    wanted = _wanted(facts, options)
    totals = defaultdict(int)
    for fact in wanted:
        totals[_building(fact)] += 1
    ranked = sorted(totals, key=lambda name: (-totals[name], name))
    named, rest = ranked[:TOP_BUILDINGS], ranked[TOP_BUILDINGS:]
    by_year = _by_year(wanted)
    columns = [Column('line', 'Building')] + _year_columns(options, Column.NUMBER)
    rows = [_year_row(name, {year: sum(1 for fact in by_year.get(year, []) if _building(fact) == name)
                             for year in options.years}, options) for name in named]
    if rest:
        rows.append(_year_row('Everywhere else', {year: sum(1 for fact in by_year.get(year, [])
                                                           if _building(fact) in rest) for year in options.years},
                              options, note='%s more buildings' % len(rest)))
    categories = [name for name in _categories() if any(name in fact.categories for fact in wanted)]
    grid_columns = ([Column('building', 'Building'), Column('events', 'Events', Column.NUMBER, shaded=False)]
                    + [Column('c%s' % index, name, Column.NUMBER) for index, name in enumerate(categories)])
    grid = []
    for name in named:
        here = [fact for fact in wanted if _building(fact) == name]
        cells = {'building': name, 'events': len(here)}
        for index, category in enumerate(categories):
            cells['c%s' % index] = sum(1 for fact in here if category in fact.categories)
        grid.append(Row(cells))
    return Report('buildings', 'Buildings', options.period, _dates(options), options.file_part, columns, [
        Section('Events in each building', rows, empty="No events."),
        Section('What each building books', grid, columns=grid_columns, heat=True, empty="No events.",
                note='Every year asked for together: the events in each building that booked each service.'),
    ], notes=["The building is the event's own place, or where it moved when its rain plan was called."])


# ---------------------------------------------------------------------------
# Films
# ---------------------------------------------------------------------------

def _movie(fact):
    """A movie shown: an event of the kind that counts as movies shown (``EventKind.Purpose.MOVIE``)."""
    return fact.event.kind.purpose == EventKind.Purpose.MOVIE


def films(facts, lines, options):
    """Events with projection in each term: movies shown, and projection at every other sort of event."""
    wanted = [fact for fact in _wanted(facts, options) if fact.pk in options.projection]
    by_term = _by_year(wanted, key=lambda fact: term_for(fact.day).code)
    columns = [Column('term', 'Term'), Column('own', 'Movies shown', Column.NUMBER),
               Column('clients', 'Projection at other events', Column.NUMBER),
               Column('events', 'Events', Column.NUMBER)]
    rows = []
    for term, cut in _terms(options):
        mine = by_term.get(term.code, [])
        if term.first > options.today and not mine:
            continue
        own = sum(1 for fact in mine if _movie(fact))
        rows.append(Row({'term': term.code, 'own': own, 'clients': len(mine) - own, 'events': len(mine)},
                        note='Part of the term' if cut else ''))
    return Report('films', 'Films', options.period, _dates(options), options.file_part, columns,
                  [Section('Events with projection, by term', rows, chart='films', empty="No events with projection.")],
                  notes=["An event with projection is one with a projection service booked, or a movie, which "
                         "books none. A movie shown is an event of the kind the movie form makes."])


# ---------------------------------------------------------------------------
# What clients said
# ---------------------------------------------------------------------------

def survey(facts, lines, options):
    """The survey's average rating each year: every rating question's answers on the events of that year, on the
    survey's own scale (Poor 0 to Excellent 4)."""
    from events.surveys import ratings
    wanted = _wanted(facts, options)
    found = ratings([fact.event for fact in wanted])
    by_year = _by_year(wanted)
    columns = [Column('line', 'Survey')] + _year_columns(options, Column.NUMBER, change=False)
    answered, average = {}, {}
    for year in options.years:
        scores = [score for fact in by_year.get(year, []) for answers in found.get(fact.pk, {}).values()
                  for score in answers]
        answered[year] = sum(1 for fact in by_year.get(year, []) if found.get(fact.pk))
        average[year] = (Decimal(sum(scores)) / len(scores)).quantize(Decimal('0.01')) if scores else None
    rows = [_year_row('Events with answers', answered, options, change=False),
            _year_row('Average rating', average, options, change=False, note='0 is Poor, 4 is Excellent')]
    return Report('survey', 'What clients said', options.period, _dates(options), options.file_part, columns,
                  [Section('What clients said in the survey', rows)])


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------

PARTS = (lead_time, clients, outcomes, calendar, day_and_hour, busiest, buildings, films, survey)


def demand(facts, lines, options):
    """The Demand page as one report, so the page and its CSV hold the same tables."""
    parts = [build(facts, lines, options) for build in PARTS]
    marked = _milestone_words(options)
    sections = []
    for report in parts:
        for section in report.sections:
            if marked and section.chart in MARKED_CHARTS:
                section.note = ' '.join(part for part in (section.note, marked) if part)
            sections.append(section)
    seen = []
    for report in parts:
        for note in report.notes:
            if note not in seen:
                seen.append(note)
    wanted = _wanted(facts, options)
    last = [fact for fact in wanted if fact.fiscal_year == options.years[-1]]
    label = options.label(options.years[-1])
    short = _short_share(last)
    most, when, _ = _overlaps(last)
    new = parts[PARTS.index(clients)].sections[0].rows[0].cells.get('y%s' % options.years[-1])
    stats = [
        Stat('Short notice, %s' % label, short, kind=Column.PERCENT, sub='Asked for under two weeks ahead'),
        Stat('New clients, %s' % label, new, kind=Column.NUMBER, sub='Their first event on file'),
        Stat('Most at once, %s' % label, most, kind=Column.NUMBER,
             sub=_day(_local(when).date()) if when is not None else ''),
    ]
    return Report('demand', 'Demand', options.period, _dates(options), options.file_part, parts[0].columns, sections,
                  stats, notes=seen + notes(options)[:1])


#: The Demand charts whose columns are years or terms, which draw the milestones.
MARKED_CHARTS = ('lead-time', 'clients', 'outcomes', 'films')


def chart_data(facts, lines, options):
    """What the Demand charts draw, by the name of the section each sits in."""
    wanted = _wanted(facts, options)
    years = options.years
    labels = [options.label(year) for year in years]
    spans = [fiscal_year_bounds(year) for year in years]
    by_year = _by_year(wanted)
    bands = [band for band, _ in LEAD_BANDS] + [ENTERED_AFTER]
    lead = [{'label': band, 'data': [sum(1 for fact in by_year.get(year, []) if lead_band(fact.event) == band)
                                     for year in years], **({'tone': 'none'} if band == ENTERED_AFTER else {})}
            for band in bands]
    client_report = clients(facts, lines, options).sections[0]
    client_series = [{'label': row.cells['line'], 'data': [row.cells.get('y%s' % year) or 0 for year in years]}
                     for row in client_report.rows[:2]]
    client_series[1:2] = [dict(series, tone='soft') for series in client_series[1:2]]
    outcome_report = outcomes(facts, lines, options).sections[0]
    tones = {'Booked': 'soft', 'Not confirmed yet': 'none'}
    outcome_series = [{'label': row.cells['line'], 'data': [row.cells.get('y%s' % year) or 0 for year in years],
                       'tone': tones.get(row.cells['line'], '')}
                      for row in outcome_report.rows
                      if not row.kind and any(row.cells.get('y%s' % year) for year in years)]
    film_rows = films(facts, lines, options).sections[0].rows
    shown = {term.code: term for term, cut in _terms(options)}
    film_series = [{'label': 'Movies shown', 'data': [row.cells['own'] for row in film_rows], 'tone': 'projection'},
                   {'label': 'Projection at other events', 'data': [row.cells['clients'] for row in film_rows],
                    'tone': 'soft'}]
    film_spans = [(shown[row.cells['term']].first, shown[row.cells['term']].last) for row in film_rows]
    return {
        'lead-time': chart('bar', labels, lead, stacked=True, spans=spans, options=options, ordered=True),
        'clients': chart('bar', labels, client_series, stacked=True, spans=spans, options=options),
        'outcomes': chart('bar', labels, outcome_series, stacked=True, spans=spans, options=options),
        'films': chart('bar', [row.cells['term'] for row in film_rows], film_series, stacked=True, spans=film_spans,
                       options=options),
    }
