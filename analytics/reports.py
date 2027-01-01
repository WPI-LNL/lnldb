"""Analytics' reports: what LNL did, laid out to print and to download, beside finance's, which say what money moved.

Each is a function that returns a finance ``Report`` (``finance/reports.py``), so the page, the CSV and the printed sheet
come from the same rows. They read events, their prices, their charges and the crew's hours, never the ledger. Two read
bills as well: the Billed columns of Work by client type, and the bills below zero in Records to check.

A new one is a function and a row in ``REPORTS``. One that covers the last few fiscal years takes the ``Ask`` and goes in
``by_year``. One of a fiscal year or any dates takes the period and the ``Ask`` and goes in ``dated``.
"""
import statistics
from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, NamedTuple

from django.db.models import Exists, OuterRef, Prefetch, Q
from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.http import urlencode
from django.utils.text import get_text_list

from events import terms
from events.models import BaseEvent, CCReport, CrewAttendanceRecord, Event2019, Hours, Organization, Position
from events.states import UNDECIDED, WENT_AHEAD
from events.visibility import visible_to
from finance import activity
from finance.models import (ZERO, Billing, ClientType, dollars, fiscal_year_bounds, fiscal_year_for, started_between,
                            workday_funds)
from finance.reports import Column, Period, Report, Row, Section, Stat, parse_period, percent, plural, short_year

from . import charges, clients, crew, what_if
from .charts import (CLIENT_GROUPS, COUNTED_NOTE, FEE, FUNDING, LISTED, NO_CLIENT, ONLY_VISIBLE_NOTE, OUTSIDE, RENTAL_FEE,
                     SERVICE_VALUE_NOTE, SINCE, VALUE_WITH_FEE, VALUE_WITHOUT_FEE, WHICH, Choice, client_group, counting_for,
                     day_of, fee_kept, fee_note, find_visible, hired_for_fee, narrowing, only_visible, own_client_warning,
                     seen_by, served, span, with_fee, year_labels)
from .models import EquipmentType

EVENTS_COUNTED_NOTE = ("Every approved event that ran, up to today; canceled and test events "
                       "are left out. The Event Production / Projection switch does not apply: "
                       "films count under the Projection service.")
#: What stands for every client of an event the reader may not see, in place of a client's id, and what its line says.
HIDDEN, HIDDEN_LINE = 'hidden', "Events you can't see"


def client_type_note():
    """How an event is counted by its client's kind, naming the Workday funds marked in the admin."""
    marked = [str(number) for number, fund in workday_funds().items() if fund.is_student_org]
    funds = ("Workday fund%s %s %s and any other fund" % (
        '' if len(marked) == 1 else 's', get_text_list(marked, 'and'),
        'is a student organization' if len(marked) == 1 else 'are student organizations')
        if marked else "any Workday fund")
    return ("An event ticked LNL's own is LNL's own. Any other counts as its own category says, or else its client's. "
            "With no category that says, %s is a department or an outside client, billed at full rates. The fund is "
            "read from the event, or else from its client." % funds)


def _client_label(org):
    return org.name if org is not None else NO_CLIENT


def _client_key(item, seen=True):
    """What a show's figures are gathered under in a table of clients: its client's id, None with no client, and
    ``HIDDEN`` for every show the reader may not see (``seen`` is whether they may see this one)."""
    if not seen:
        return HIDDEN
    return item.client.pk if item.client is not None else None


def _share(part, whole):
    """ ``part`` as a percentage of ``whole``, or ``None`` when there is no whole to take it of. """
    return percent(part, whole) if whole else None


def _work_groups(work, seen=None, fee=True):
    """
    ``(by client type, by service, by client, outside clients)``: what the
    shows in ``work`` come to, added up once each way. The shows not in ``seen``
    (ids, or None for every one may be seen) are one client, ``HIDDEN``.
    Outside clients are in the departments' group too.

    ``charged`` is what the show's prices charge its client without the gear
    hired in for it, and ``hired`` that gear, which is passed on at cost.
    With ``fee``, a show's value has LNL's fee on that gear in it, and the fee
    is a line of its own among the services, since it belongs to none.
    """
    def nothing():
        return {'events': 0, 'value': ZERO, 'billed': ZERO, 'charged': ZERO, 'hired': ZERO}

    groups = OrderedDict((kind, nothing()) for kind in activity.CLIENT_GROUPS)
    outside = nothing()
    by_category = OrderedDict((name, defaultdict(lambda: ZERO))
                              for name in activity.category_names())
    clients = OrderedDict()
    for item in work:
        key = _client_key(item, seen is None or item.event.pk in seen)
        client = clients.setdefault(key, dict(nothing(), client=item.client, type=item.client_type))
        for entry in (groups[item.client_type], client, *([outside] if item.is_external else [])):
            entry['events'] += 1
            entry['value'] += item.value + (item.rental_fee if fee else ZERO)
            entry['billed'] += item.billed or ZERO
            entry['charged'] += item.charged - item.hire_charged
            entry['hired'] += item.hire_charged
        for line in item.lines:
            by_category.setdefault(line.category_name, defaultdict(lambda: ZERO))
            by_category[line.category_name][item.client_type] += line.net
        if fee and item.rental_fee:
            by_category.setdefault(RENTAL_FEE, defaultdict(lambda: ZERO))[item.client_type] += item.rental_fee
    return groups, by_category, clients, outside


def _services_section(groups, by_category, wear):
    """
    Each service's value by who used it. LNL's own shows and those with no
    client type get a column only when they come to something.
    """
    columns = [Column('category', 'Service'),
               Column('student', 'Student organizations', Column.MONEY),
               Column('external', 'Departments and outside clients', Column.MONEY)]
    if groups[ClientType.INTERNAL]['value']:
        columns.append(Column('internal', "LNL's own", Column.MONEY))
    if groups[ClientType.UNKNOWN]['value']:
        columns.append(Column('unplaced', 'Not classified', Column.MONEY))
    columns += [Column('total', 'Total', Column.MONEY),
                Column('wear', 'Department and outside share', Column.PERCENT,
                       title="Departments and outside clients, over student organizations and "
                             "departments together")]
    kinds = {'student': ClientType.STUDENT_ORG, 'external': ClientType.DEPARTMENT,
             'internal': ClientType.INTERNAL, 'unplaced': ClientType.UNKNOWN}
    rows, totals = [], defaultdict(lambda: ZERO)
    for name, values in by_category.items():
        cells = {key: values[kind] for key, kind in kinds.items()}
        cells['total'] = sum(cells.values(), ZERO)
        if not cells['total']:
            continue
        for key, amount in cells.items():
            totals[key] += amount
        rows.append(Row(dict(cells, category=name,
                             wear=_share(cells['external'], cells['student'] + cells['external']))))
    return Section('By service', rows, Row(dict(totals, category='All services', wear=wear)),
                   columns=columns, empty="No services booked")


def work_split(period, today=None, user=None, fee=True):
    """
    How LNL's work divides between student organizations and departments (with
    outside clients), by the value of what each used rather than by what was
    billed. From FY27 an SGA-funded show is charged only for its sub-rentals and
    one-off charges, but it wears the gear like any other.

    The *department and outside share* is the departmental and outside share
    of that value, over the work that can be placed:
    departments and outside / (student organizations + departments and
    outside). The same share of what was charged stands beside it, because
    that is the one a count of income gives.

    The clients of events ``user`` may not see are on one line without a name.
    With no ``user`` every client is named.
    """
    today = today or timezone.localdate()
    work = activity.load_work(period.first, period.last, today)
    groups, by_category, clients, outside = _work_groups(work, seen_by(user, work), fee)
    worth = (VALUE_WITH_FEE if fee else VALUE_WITHOUT_FEE).label
    hidden = clients.pop(HIDDEN, None)
    student, external = groups[ClientType.STUDENT_ORG], groups[ClientType.DEPARTMENT]
    unplaced = groups[ClientType.UNKNOWN]
    events = len(work)
    opens = user is None or user.has_perm('analytics.view_analytics')
    value = sum((group['value'] for group in groups.values()), ZERO)
    placed = student['value'] + external['value']
    wear = _share(external['value'], placed)
    charged = sum((group['charged'] for group in groups.values()), ZERO)
    charged_share = _share(external['charged'], student['charged'] + external['charged'])
    # The same share with the hired gear left in, which is the one a count of everything on the bills gives.
    all_charged = {kind: group['charged'] + group['hired'] for kind, group in groups.items()}
    with_hired = _share(all_charged[ClientType.DEPARTMENT],
                        all_charged[ClientType.STUDENT_ORG] + all_charged[ClientType.DEPARTMENT])

    who = [Column('group', 'Client type'), Column('events', 'Events', Column.NUMBER),
           Column('events_share', 'Share of events', Column.PERCENT),
           Column('value', worth, Column.MONEY),
           Column('value_share', 'Share of value', Column.PERCENT),
           Column('charged', 'Charged, less sub-rentals', Column.MONEY,
                  title="What each event's prices charge its client, without its sub-rentals"),
           Column('charged_share', 'Share of charged', Column.PERCENT),
           Column('hired', 'Sub-rentals at cost', Column.MONEY, title="Gear rented for the event and passed on"),
           Column('billed', 'Billed', Column.MONEY,
                  title="The latest bill for each event, or its share of a multi-bill")]

    def who_row(label, group, kind):
        """A group's row, leading to its events (``events_report``, narrowed to this client type) for whoever may open them."""
        return Row({'group': label, 'events': group['events'], 'events_share': _share(group['events'], events),
                    'value': group['value'], 'value_share': _share(group['value'], value),
                    'charged': group['charged'], 'charged_share': _share(group['charged'], charged),
                    'hired': group['hired'], 'billed': group['billed']},
                   url=(events_address(period, type=kind, **({} if fee else {FEE.name: 'without'}))
                        if group['events'] and opens else None))
    who_rows = []
    for kind, label in activity.CLIENT_GROUPS.items():
        if kind == ClientType.DEPARTMENT and outside['events']:
            # Outside clients stand apart once there are any, as on the charts.
            inside = {key: external[key] - outside[key] for key in outside}
            who_rows += [who_row(CLIENT_GROUPS[kind], inside, kind.value), who_row(OUTSIDE, outside, 'outside')]
        elif groups[kind]['events'] or kind not in (ClientType.INTERNAL, ClientType.UNKNOWN):
            who_rows.append(who_row(label, groups[kind], kind.value))
    who_total = Row({'group': 'All events', 'events': events, 'value': value, 'charged': charged,
                     'hired': sum((group['hired'] for group in groups.values()), ZERO),
                     'billed': sum((group['billed'] for group in groups.values()), ZERO)})

    client_columns = [Column('client', 'Client'), Column('type', 'Type'),
                      Column('events', 'Events', Column.NUMBER),
                      Column('value', worth, Column.MONEY),
                      Column('billed', 'Billed', Column.MONEY),
                      Column('share', 'Share of value', Column.PERCENT)]
    ordered = sorted(clients.values(),
                     key=lambda c: (-c['value'], -c['events'], _client_label(c['client'])))
    client_rows = [Row({'client': _client_label(entry['client']),
                        'type': activity.CLIENT_GROUPS[entry['type']], 'events': entry['events'],
                        'value': entry['value'], 'billed': entry['billed'],
                        'share': _share(entry['value'], value)},
                       url=(reverse('orgs:detail', args=[entry['client'].pk])
                            if entry['client'] is not None else None))
                   for entry in ordered]
    if hidden is not None:
        client_rows.append(Row({'client': HIDDEN_LINE, 'events': hidden['events'], 'value': hidden['value'],
                                'billed': hidden['billed'], 'share': _share(hidden['value'], value)}))

    sections = [Section('Who the work was for', who_rows, who_total, columns=who),
                _services_section(groups, by_category, wear),
                Section('Clients', client_rows, columns=client_columns,
                        empty="No events in this period")]

    def described(group):
        return '%s, %s billed' % (plural(group['events'], 'event', 'events'), dollars(group['billed']))

    stats = [
        Stat(worth, value, plural(events, 'event', 'events')),
        Stat('Student organizations', student['value'], described(student)),
        Stat('Departments and outside clients', external['value'], described(external)),
        # The share LNL quotes in public, so it leads (the maintainer, 2026-12-28).
        Stat('Their share of what was charged', charged_share,
             'less sub-rentals, which are passed on at cost' + ('. %s%% with it' % with_hired if with_hired is not None else ''),
             kind=Column.PERCENT),
        Stat('Department and outside share', wear, 'of the work that can be placed', kind=Column.PERCENT),
    ]

    warnings = []
    if unplaced['events']:
        count, amount = unplaced['events'], unplaced['value']
        everything = placed + amount
        warning = ("%s worth %s cannot be placed: the client has no category that says, and neither "
                   "it nor the event has a Workday fund, so %s left out of the department and "
                   "outside share." % (plural(count, 'event', 'events'), dollars(amount),
                                    'it is' if count == 1 else 'they are'))
        if amount and everything:
            warning += (" Counting them all as departmental would make it %s%%; all as "
                        "student organizations, %s%%. Giving the client a category "
                        "places them."
                        % (percent(external['value'] + amount, everything),
                           percent(external['value'], everything)))
        elif not amount:
            warning += " None of them has a service booked, so the percentage is the same."
        warnings.append(warning)
    own = own_client_warning()
    if own:
        warnings.append(own)

    notes = [SERVICE_VALUE_NOTE, fee_note(fee), client_type_note(),
             "Each show's discounts and fees are shared out across the services they "
             "apply to, so the services add up to the show's value to the cent.",
             "Charged is worked out from each event's prices, like service value, so the two shares "
             "compare. An SGA-funded show is charged only its one-off charges and its "
             "sub-rentals. Those are passed on at cost, so they stand apart.",
             "Billed is the events app's latest bill for each event, sub-rentals and all.",
             EVENTS_COUNTED_NOTE]
    return Report('work-split', 'Work by client type', period.label,
                  period.dates, period.file_part, who, sections, stats, notes, warnings)


# ---------------------------------------------------------------------------
# The events behind a figure
# ---------------------------------------------------------------------------

def events_address(period, **narrowed):
    """Where the events of a period are listed, narrowed by any of the choices a tab takes. None for all time."""
    if not period.is_bounded:
        return None
    return '%s?%s' % (reverse('analytics:report', args=['events']),
                      urlencode({'from': period.first.isoformat(), 'to': period.last.isoformat(), **narrowed}))


def events_report(period, ask):
    """The events behind a figure: every one held in a period, narrowed as the tabs are (``charts.narrowing``), so the
    list is the events a chart's bar or a report's row counted. It names only the events the reader may see. The rest are
    one line, so the total is still every event's, but for one client's events (``charts.only_visible``)."""
    work = activity.load_work(period.first, period.last, ask.today, billed=False, costs=False,
                              related=('kind', *hired_for_fee(ask)), filters=narrowing(ask, period.first))
    find_visible(ask, work)
    worth = counting_for(ask, 'value')
    seen = [item for item in work if ask.may_see(item.event.pk)]
    rows = [Row({'event': item.event.event_name, 'day': item.day,
                 'client': _client_label(item.client), 'type': client_group(item),
                 'kind': item.event.kind.name, 'value': worth.of(item)},
                url=reverse('events:detail', args=[item.event.pk]), event_id=item.event.pk) for item in seen]
    hidden = len(work) - len(seen)
    if hidden:
        rows.append(Row({'event': "%s you can't see" % plural(hidden, 'event', 'events'),
                         'value': sum((worth.of(item) for item in work if not ask.may_see(item.event.pk)), ZERO)},
                        tone='muted'))
    value = sum((worth.of(item) for item in work), ZERO)
    columns = [Column('event', 'Event'), Column('day', 'Date', Column.DATE), Column('client', 'Client'),
               Column('type', 'Client type'), Column('kind', 'Kind'), Column('value', worth.label, Column.MONEY)]
    section = Section('Events held', rows, Row({'event': plural(len(work), 'event', 'events'), 'value': value}),
                      columns=columns, empty='No events')
    warning = own_client_warning()
    return Report('events', 'Event list', period.label, period.dates, period.file_part, columns, [section],
                  [Stat('Events', len(work), kind=Column.NUMBER), Stat(worth.label, value)],
                  [SERVICE_VALUE_NOTE, fee_note(with_fee(ask)), client_type_note(), COUNTED_NOTE, *([ONLY_VISIBLE_NOTE] if only_visible(ask) else [])],
                  [warning] if warning else [])


# ---------------------------------------------------------------------------
# SGA-funded events by client
# ---------------------------------------------------------------------------

#: What the foot of SGA-funded events by client says.
SGA_NOTES = (
    SERVICE_VALUE_NOTE,
    "Charged is what each event's prices charge its client. For an SGA-funded event that is its one-off "
    "charges and its sub-rentals, which are passed on at cost. Not charged is the full price less "
    "that: the service value, and with it LNL's own gear rented out and its fee on the sub-rentals, so it "
    "can be more than the service value.",
    "Crew-hours are the hours typed in for these events. An event with none in yet adds nothing.",
    "An event is SGA-funded when the box on it says so. " + COUNTED_NOTE,
)


def sga_report(period, ask):
    """What LNL did on SGA-funded events, on one page: how many, who for, what the work was worth, what the events were
    charged all the same, what was not, the gear hired in for them and the crew's hours. Whether an event is SGA-funded
    is the box on the event (``Work.is_sga_funded``). A client the reader can't see the events of is not named."""
    work = [item for item in activity.load_work(period.first, period.last, ask.today, billed=False)
            if item.is_sga_funded]
    find_visible(ask, work)
    hours, worth = crew.hours_on(work), counting_for(ask, 'value')
    groups, about = defaultdict(Counter), {}
    for item in work:
        key = _client_key(item, ask.may_see(item.event.pk))
        about.setdefault(key, item)
        groups[key].update({'events': 1, 'value': worth.of(item), 'charged': item.charged,
                            'left': item.full_price - item.charged, 'hired': item.hire_charged,
                            'hours': hours[item.event.pk]})

    def name(key):
        if key == HIDDEN:
            return HIDDEN_LINE
        return about[key].client.name if key is not None else NO_CLIENT

    def row(key):
        url = (events_address(period, client=key, funding='funded', **fee_kept(ask))
               if key not in (HIDDEN, None) else None)
        return Row({'client': name(key), **groups[key], 'hours': crew.whole_hours(groups[key]['hours'])}, url=url,
                   tone='muted' if key == HIDDEN else '')
    total = _total(groups)
    columns = [Column('client', 'Client'), Column('events', 'Events', Column.NUMBER),
               Column('value', worth.label, Column.MONEY),
               Column('charged', 'Charged', Column.MONEY, title="One-off charges and the event's sub-rentals"),
               Column('left', 'Not charged', Column.MONEY, title="The full price less what was charged"),
               Column('hired', 'Sub-rentals at cost', Column.MONEY), Column('hours', 'Crew-hours', Column.NUMBER)]
    order = sorted(groups, key=lambda key: (key == HIDDEN, -groups[key]['value'], name(key)))
    section = Section('By client', [row(key) for key in order],
                      Row({'client': 'All SGA-funded events', **total, 'hours': crew.whole_hours(total['hours'])}),
                      empty='No SGA-funded events')
    values = [worth.of(item) for item in work]
    stats = [Stat('SGA-funded events', len(work), kind=Column.NUMBER),
             Stat('Clients', len([key for key in groups if key not in (HIDDEN, None)]), kind=Column.NUMBER),
             Stat(worth.label, total['value'] or ZERO, 'at full rates'),
             Stat('Not charged', total['left'] or ZERO, 'full price less what was charged'),
             Stat('Typical event', statistics.median(values) if values else ZERO, 'the middle service value'),
             Stat('Crew-hours', crew.whole_hours(total['hours']), kind=Column.NUMBER)]
    return Report('sga', 'SGA-funded events by client', period.label, period.dates, period.file_part, columns, [section], stats,
                  [SGA_NOTES[0], fee_note(with_fee(ask)), *SGA_NOTES[1:]])


# ---------------------------------------------------------------------------
# SGA-funded and not, year by year
# ---------------------------------------------------------------------------

#: The groups of the report, under the names Overview's chart of the same name has them.
FUNDED, NOT_FUNDED, OWN = (*(dict(FUNDING.options)[key] for key in ('funded', 'other')), CLIENT_GROUPS[ClientType.INTERNAL])
#: What the foot of the report says.
FUNDING_NOTES = (
    "An event is SGA-funded when the box on it says so. A share is of the SGA-funded events and the rest together. "
    "LNL's own events are apart and in neither: nobody asked for those, so they say nothing of either side.",
    SERVICE_VALUE_NOTE,
    COUNTED_NOTE,
)


def funding_report(ask):
    """SGA-funded and not, a row for each fiscal year: how many events SGA funded and how many it didn't, what the work
    on each was worth, and each one's share of the two together. LNL's own events are a column of their own when there
    are any (``ClientType.INTERNAL``), as they are a part of their own on Overview's chart, *SGA-funded and not*. Narrowed as the tabs are, and
    a row leads to its year's events narrowed the same way."""
    work = activity.load_work(ask.first_day, ask.today, ask.today, billed=False, costs=False,
                              related=hired_for_fee(ask), filters=narrowing(ask, ask.first_day))
    events, values, counting = defaultdict(Counter), defaultdict(Counter), counting_for(ask, 'value')
    for item in work:
        group = OWN if item.client_type == ClientType.INTERNAL else FUNDED if item.is_sga_funded else NOT_FUNDED
        events[fiscal_year_for(item.day)][group] += 1
        values[fiscal_year_for(item.day)][group] += counting.of(item)
    own = any(OWN in figures for figures in events.values())
    kept = {**{name: ask.picks[name] for name in LISTED if ask.picks.get(name)}, **fee_kept(ask)}

    def cells(label, figures, nothing):
        funded, rest = figures.get(FUNDED, nothing), figures.get(NOT_FUNDED, nothing)
        return {'year': label, 'funded': funded, 'funded_share': _share(funded, funded + rest), 'rest': rest,
                'rest_share': _share(rest, funded + rest), 'own': figures.get(OWN, nothing),
                'all': sum(figures.values(), nothing)}

    def table(title, by_year, kind, nothing):
        columns = [Column('year', 'Fiscal year'), Column('funded', FUNDED, kind),
                   Column('funded_share', 'Share', Column.PERCENT, title='Of the SGA-funded and the rest together'),
                   Column('rest', NOT_FUNDED, kind),
                   Column('rest_share', 'Share', Column.PERCENT, title='Of the SGA-funded and the rest together'),
                   *([Column('own', OWN, kind)] if own else []), Column('all', 'All events', kind)]
        rows = [Row(cells(label, by_year[year], nothing),
                    url=events_address(Period.for_fiscal_year(year, ask.today), **kept))
                for year, label in zip(ask.years, year_labels(ask, ' to date'))]
        return Section(title, rows, Row(cells(span(ask.years), _total(by_year), nothing)), columns=columns)
    sections = [table('Events', events, Column.NUMBER, 0), table(counting.label, values, Column.MONEY, ZERO)]
    now, worth = cells('', events[ask.fiscal_year], 0), cells('', values[ask.fiscal_year], ZERO)
    this = ask.this_year.label

    def share(part):
        return '%s%% of the two together' % part if part is not None else ''
    stats = [Stat('%s events, %s' % (FUNDED, this), now['funded'], share(now['funded_share']), kind=Column.NUMBER),
             Stat('%s events, %s' % (NOT_FUNDED, this), now['rest'], share(now['rest_share']), kind=Column.NUMBER),
             *(Stat('%s service value, %s' % (group, this), worth[key],
                    ', '.join(filter(None, [share(worth[key + '_share']), dict(FEE.options)[FEE.of(ask)].lower()])))
               for group, key in ((FUNDED, 'funded'), (NOT_FUNDED, 'rest')))]
    warning = own_client_warning()
    return _report('funding', ask, sections[0].columns, sections, stats=stats,
                   notes=[*FUNDING_NOTES[:2], fee_note(with_fee(ask)), *FUNDING_NOTES[2:]],
                   warnings=[warning] if warning else [])


# ---------------------------------------------------------------------------
# Term and year comparison: term over term and year over year
# ---------------------------------------------------------------------------

#: How the columns are cut, and what each cell counts.
TREND_GROUPINGS = OrderedDict((('term', 'Term over term'), ('year', 'Year over year')))
TREND_MEASURES = OrderedDict((('events', 'How many'), ('value', 'Service value')))

BY = Choice('by', 'Compare', tuple(TREND_GROUPINGS.items()))
MEASURE = Choice('measure', 'Count', tuple(TREND_MEASURES.items()))
#: How many clients are listed before the rest are rolled up.
TREND_CLIENTS = 15


def _trend_periods(fiscal_year, by, today):
    """
    The columns: the selected fiscal year and the four before it, or every term
    of the selected year and the one before, never past today.

    Terms are the ones typed in, each whole, in the fiscal year its classes
    start in (:func:`finance.activity.terms_in`).
    """
    if by == 'year':
        return [Period.for_fiscal_year(year, today)
                for year in range(fiscal_year - 4, fiscal_year + 1)
                if fiscal_year_bounds(year)[0] <= today]
    periods = []
    for term in activity.terms_in((fiscal_year - 1, fiscal_year)):
        if term.first > today:
            continue
        partial = term.last > today
        periods.append(Period(term.first, min(term.last, today), to_date=partial,
                              name=term.code + (' to date' if partial else '')))
    return periods


def _comparison(latest, by):
    """
    What the latest column is measured against: the same dates a year before,
    or the same term a year before, up to the same point in it while the
    latest term is still running. ``None`` when that term isn't typed in.
    """
    if by == 'year':
        return latest.year_earlier()
    term = terms.term_for(latest.first)
    before = terms.year_before(term) if term is not None else None
    if before is None:
        return None
    if not latest.to_date:
        return Period(before.first, before.last, name=before.code)
    return Period(before.first, terms.same_point(term, latest.last, before),
                  name='%s, same point' % before.code)


def _item_label(line):
    """ How a service or an extra reads as a row. """
    item = line.item
    if line.kind == activity.Line.EXTRA:
        return '%s (add-on)' % item.name
    return item.longname


class _Trends:
    """
    What LNL did in each stretch of days, counted or added up by the row it
    goes on, and the rows drawn from that.

    A row's key is ``('all',)``, ``('group', client type)``, ``('category',
    name)``, ``('item', kind, pk)`` for one service or extra, ``('rentals',)``
    or ``('client', pk)``. ``columns`` is a list of shows for each column. The
    change column sets the ``latest`` of them against the shows in
    ``compared``, when that isn't ``None``. The shows not in ``seen`` (ids, or
    ``None`` for every one may be seen) go under the client ``HIDDEN``.
    """

    def __init__(self, columns, latest, compared, counting, seen=None, fee=False):
        self.counting = counting
        #: Whether a show's value has LNL's fee on its hired gear in it, which is then a line among the services.
        self.fee = fee
        self.seen = seen
        self.zero = 0 if counting else ZERO
        self.categories = activity.category_names()
        #: What each service or extra is called, and where it sorts, by its key.
        self.labels, self.order = {}, {}
        self.clients = {}
        self.columns = [self._tally(shows) for shows in columns]
        self.latest = latest
        self.compared = self._tally(compared) if compared is not None else None

    def _tally(self, shows):
        out = defaultdict(lambda: self.zero)
        for show in shows:
            weight = 1 if self.counting else show.value + (show.rental_fee if self.fee else ZERO)
            out[('all',)] += weight
            out[('group', show.client_type)] += weight
            client = _client_key(show, self.seen is None or show.event.pk in self.seen)
            if client != HIDDEN:
                self.clients[client] = show.client
            out[('client', client)] += weight
            for line in show.lines:
                self._name(line)
                out[('item',) + line.key] += line.quantity if self.counting else line.net
                if not self.counting:
                    out[('category', line.category_name)] += line.net
            if self.counting:
                # A service counts the shows that used it, however much of it each did.
                for name in {line.category_name for line in show.lines}:
                    out[('category', name)] += 1
            out[('rentals',)] += show.rental_items if self.counting else show.rental_cost
            if self.fee and not self.counting and show.rental_fee:
                out[('category', RENTAL_FEE)] += show.rental_fee
        return out

    def _name(self, line):
        label, category = _item_label(line), line.category_name
        rank = self.categories.index(category) if category in self.categories else len(self.categories)
        self.labels[line.key] = label
        self.order[line.key] = (rank, line.kind != activity.Line.SERVICE, label)

    def row(self, label, key, url=None, note=''):
        """ One line of a table: ``key``'s figure in each column, and the change. """
        cells = {'line': label}
        for index, counts in enumerate(self.columns):
            cells['p%s' % index] = counts.get(key, self.zero)
        if self.compared is not None:
            cells['change'] = cells['p%s' % self.latest] - self.compared.get(key, self.zero)
        return Row(cells, url=url, note=note)

    def total(self):
        # In money, the line says which service value it adds up: no heading of these tables does, and its file has no other.
        worth = VALUE_WITH_FEE if self.fee else VALUE_WITHOUT_FEE
        return self.row('All events' if self.counting else '%s, all events' % worth.label, ('all',))

    @staticmethod
    def busy(rows):
        """ The rows with a figure in any column. """
        return [row for row in rows if any(value for key, value in row.cells.items() if key != 'line')]

    def sections(self):
        """ The report's tables: who it was for, services, their tiers and add-ons, and clients. """
        who = [self.row(label, ('group', kind)) for kind, label in activity.CLIENT_GROUPS.items()]
        busy = self.busy(who)
        who = [row for row in who if row in busy or row.cells['line'] != 'Not classified']

        names = self.categories + sorted({key[1] for counts in self.columns for key in counts
                                          if key[0] == 'category' and key[1] not in self.categories})
        services = [self.row(name, ('category', name)) for name in names]

        tiers = [self.row(self.labels[key], ('item',) + key)
                 for key in sorted(self.order, key=self.order.get)]
        tiers.append(self.row('Sub-rentals' + (' (items)' if self.counting else ', at cost'), ('rentals',),
                              note='' if self.counting else 'not part of service value'))
        return [
            Section('Who it was for', who, self.total(), empty="No events in these periods"),
            Section('Services', self.busy(services), self.total(), empty="No services booked"),
            Section('Service tiers and add-ons', self.busy(tiers),
                    empty="Nothing was booked in these periods"),
            Section('Clients', self._client_rows(), self.total(), empty="No events in these periods"),
        ]

    def _client_rows(self):
        """ The busiest clients across every column, the rest of them on one line, and the ones the reader can't see. """
        ranked = sorted(self.clients, key=lambda client: (
            -sum(counts.get(('client', client), 0) for counts in self.columns),
            _client_label(self.clients[client])))
        shown = self.busy(
            self.row(_client_label(self.clients[client]), ('client', client),
                     url=reverse('orgs:detail', args=[client]) if client is not None else None)
            for client in ranked[:TREND_CLIENTS])
        rest = [self.row('', ('client', client)) for client in ranked[TREND_CLIENTS:]]
        if rest:
            cells = {key: sum((row.cells[key] for row in rest), self.zero)
                     for key in rest[0].cells if key != 'line'}
            shown.append(Row(dict(cells, line='%s other clients' % len(rest))))
        return shown + self.busy([self.row(HIDDEN_LINE, ('client', HIDDEN))])


def _trend_stats(latest, compared, shows, before, fee):
    """ The headline figures for the latest column, beside the same stretch a year before. """
    worth = VALUE_WITH_FEE if fee else VALUE_WITHOUT_FEE
    def earlier(text):
        return '%s in %s' % (text, compared.label) if compared is not None else ''

    def value_of(items):
        return sum((worth.of(item) for item in items), ZERO)

    placed = [item for item in shows if item.client_type not in (ClientType.UNKNOWN, ClientType.INTERNAL)]
    external = [item for item in placed if item.client_type == ClientType.DEPARTMENT]
    return [
        Stat('Events, %s' % latest.label, len(shows), earlier(len(before)), kind=Column.NUMBER),
        Stat('%s, %s' % (worth.label, latest.label), value_of(shows), earlier(dollars(value_of(before)))),
        Stat('Department and outside share, %s' % latest.label,
             _share(value_of(external), value_of(placed)),
             'departments and outside clients, over work that can be placed', kind=Column.PERCENT),
    ]


def activity_trends(fiscal_year, by='term', measure='events', today=None, user=None, fee=True):
    """
    What LNL has been doing more or less of, term over term or year over year:
    who it worked for, which services, which service tiers and add-ons, which
    clients. ``measure`` is ``'events'`` to count (events, bookings, items)
    or ``'value'`` for the service value of each. The clients of events ``user``
    may not see are on one line without a name, and with no ``user`` every
    client is named.
    """
    today = today or timezone.localdate()
    counting = measure != 'value'
    periods = _trend_periods(fiscal_year, by, today)
    started = activity.earliest_event_date()
    if started is not None:
        kept = [p for p in periods if p.last >= started]
        periods = kept or periods[-1:]
    latest = periods[-1] if periods else None
    compared = _comparison(latest, by) if latest is not None else None
    if compared is not None and (started is None or compared.last < started):
        compared = None
    # By term, the events of the two years on days no term is typed in for get a
    # column of their own, so none goes missing.
    both_years = None
    if by == 'term':
        both_years = Period(fiscal_year_bounds(fiscal_year - 1)[0],
                            min(fiscal_year_bounds(fiscal_year)[1], today))

    stretches = periods + [p for p in (compared, both_years) if p is not None]
    # Nothing here reads a bill, and of a show's charges only the gear hired in for it.
    work = (activity.load_work(min(p.first for p in stretches), max(p.last for p in stretches), today, billed=False,
                               costs=False, related=(Prefetch('rentals', to_attr='priced_rentals'),))
            if stretches else [])

    def during(stretch):
        return [item for item in work if stretch.first <= item.day <= stretch.last]

    untermed = ([item for item in during(both_years) if terms.term_for(item.day) is None]
                if both_years is not None else [])
    before = during(compared) if compared is not None else None
    trends = _Trends([during(p) for p in periods] + ([untermed] if untermed else []),
                     latest=len(periods) - 1, compared=before, counting=counting, seen=seen_by(user, work), fee=fee)

    kind = Column.NUMBER if counting else Column.MONEY
    columns = [Column('line', 'Line')]
    columns += [Column('p%s' % index, period.label, kind) for index, period in enumerate(periods)]
    if untermed:
        columns.append(Column('p%s' % len(periods), 'No term', kind,
                              title="Days no term is typed in for"))
    if compared is not None:
        columns.append(Column('change', 'Change from %s' % compared.label, kind, signed=True,
                              title="The latest column less the same stretch a year before"))

    counted = ("Each cell counts events; under Services, the events that used it; under "
               "service tiers and add-ons, how many were booked; for sub-rentals, how many "
               "items were rented." if counting else
               "Each cell is service value, except sub-rentals, which are what they cost.")
    notes = [counted, SERVICE_VALUE_NOTE, fee_note(fee), client_type_note(), EVENTS_COUNTED_NOTE]
    if by == 'term':
        notes.append("Terms are WPI's own dates, typed in under Terms and meetings on the "
                     "Secretary tab. Each counts from its first day of classes until the next "
                     "begins, so a break goes with the term before it; A counts from the day "
                     "after E-Term 2 ends, so orientation is A, and C from January 1. Each term "
                     "is in the fiscal year its classes start in.")
        if untermed:
            notes.append("No term counts %s on days no term is typed in for."
                         % plural(len(untermed), 'event', 'events'))
    if compared is not None:
        notes.append("The change compares %s with %s." % (latest.label, compared.label))
    return Report('activity', 'Term and year comparison', TREND_GROUPINGS.get(by, ''),
                  '%s to %s' % (periods[0].label, periods[-1].label) if periods else '',
                  '%s-%s-%s' % (by, 'count' if counting else 'value', short_year(fiscal_year).lower()),
                  columns, trends.sections(),
                  _trend_stats(latest, compared, during(latest), before or [], fee) if latest is not None else [],
                  notes)


# ---------------------------------------------------------------------------
# Clients, crew and charges, a column for each fiscal year
# ---------------------------------------------------------------------------

def _year_columns(ask, kind=Column.NUMBER):
    return [Column('y%d' % year, label, kind) for year, label in zip(ask.years, year_labels(ask, ' to date'))]


def _year_row(label, figures, ask, **about):
    nothing = 0 if isinstance(figures, Counter) else None  # a count of none, where any other figure isn't known
    return Row({'line': label, **{'y%d' % year: figures.get(year, nothing) for year in ask.years}}, **about)


def same_years(ask):
    """What an address needs for its page to cover the years this one does."""
    return urlencode({SINCE: ask.years[0], **({'upto': ask.fiscal_year} if ask.past else {})})


def _report(slug, ask, columns, sections, **more):
    years = span(ask.years)
    return Report(slug, REPORTS[slug].title, years, '', years.lower().replace(' ', '-'), columns, sections, **more)


def clients_report(ask):
    """Every client LNL worked for, with its events and their service value each year, narrowed as the tabs are. Only
    events whose client the reader may see, and the rest on one line without a name. With ``WHICH`` on new, only the
    clients the Clients tab's *New clients* tile counts: other than LNL itself, with their first event on file in the
    last year shown."""
    work = activity.load_work(ask.first_day, ask.today, ask.today, billed=False, costs=False,
                              related=hired_for_fee(ask), filters=narrowing(ask, ask.first_day))
    find_visible(ask, work)
    counts, values, about, worth = defaultdict(Counter), defaultdict(Counter), {}, counting_for(ask, 'value')
    if WHICH.of(ask) == 'year':
        # The clients a tab's Clients tile counts: other than LNL itself, with an event in the last year shown. Their
        # earlier years stay beside it.
        theirs = {item.client.pk for item in served(work) if fiscal_year_for(item.day) == ask.fiscal_year}
        work = [item for item in served(work) if item.client.pk in theirs]
    if WHICH.of(ask) == 'new':
        first = clients.first_years(ask)
        work = [item for item in served(work) if first.get(item.client.pk) == ask.fiscal_year]
    for item in work:
        key = _client_key(item, ask.may_see(item.event.pk))
        counts[key][fiscal_year_for(item.day)] += 1
        values[key][fiscal_year_for(item.day)] += worth.of(item)
        about.setdefault(key, item)

    def row(key, figures):
        if key == HIDDEN:
            return _year_row(HIDDEN_LINE, figures, ask, tone='muted')
        client = about[key].client
        if client is None:
            return _year_row(NO_CLIENT, figures, ask)
        found = _year_row(client.name, figures, ask, url=reverse('orgs:detail', args=[client.pk]))
        # A column of its own, as on Event list, so a row is one line and the file has it too.
        found.cells['type'] = client_group(about[key])
        return found

    def table(title, figures, kind):
        order = sorted(figures, key=lambda key: (key == HIDDEN, -sum(figures[key].values()),
                                                 about[key].client.name if about[key].client else ''))
        return Section(title, [row(key, figures[key]) for key in order], _year_row('All clients', _total(figures), ask),
                       columns=[Column('line', 'Client'), Column('type', 'Client type')] + _year_columns(ask, kind),
                       empty='No events')
    sections = [table('Events', counts, Column.NUMBER), table(worth.label, values, Column.MONEY)]
    named = sum(1 for key in counts if key != HIDDEN and about[key].client is not None)
    warning = own_client_warning()
    return _report('clients', ask, sections[0].columns, sections,
                   stats=[Stat('Clients', named, kind=Column.NUMBER), Stat('Events', len(work), kind=Column.NUMBER),
                          Stat(worth.label, sum((worth.of(item) for item in work), ZERO))],
                   notes=[SERVICE_VALUE_NOTE, fee_note(with_fee(ask)), client_type_note(), COUNTED_NOTE], warnings=[warning] if warning else [])


def _total(groups):
    """Every group's figures for each year added up."""
    total = Counter()
    for figures in groups.values():
        total.update(figures)
    return total


def crew_report(ask):
    """The crew's hours, people and reports each year, by department and by term. Nobody is named."""
    loaded = crew.load(ask)
    warnings = []
    if loaded.impossible:
        warnings.append(format_html(
            '{} left out, with far more hours than the event lasted. <a href="{}?{}">Records to check</a> lists them.',
            plural(loaded.impossible, 'row of hours is', 'rows of hours are'),
            reverse('analytics:report', args=['checks']), same_years(ask)))
    return _report('crew', ask, [Column('line', 'Crew')] + _year_columns(ask),
                   [_crew_each_year(loaded, ask), _crew_by_department(loaded, ask), *_crew_worth(loaded, ask),
                    _crew_training(loaded, ask), _crew_each_term(loaded, ask)],
                   notes=[*crew.COUNTING_NOTES, crew.NOTES[-1]], warnings=warnings)


def people_report(ask):
    """A row for each person who worked in the years asked for: hours, events, crew chief work, meetings, and when they
    started and last worked. The one place analytics names a person, so it asks for ``analytics.view_people`` at every
    door (``Listed.permission``) and is in no chart, tab or workbook. Somebody whose account is off still has a row: this
    is a record of the past."""
    from django.contrib.auth import get_user_model
    from meetings.models import Meeting
    loaded = crew.load(ask)
    in_years = started_between(ask.first_day, ask.today, field='event__datetime_start')
    hours, events, last, by_year = Counter(), defaultdict(set), {}, defaultdict(Counter)
    for row in loaded.worked:
        if row.day >= ask.first_day:
            hours[row.person] += row.hours
            events[row.person].add(row.event)
            last[row.person] = max(row.day, last.get(row.person, row.day))
            by_year[row.person][fiscal_year_for(row.day)] += row.hours
    for person, event, start in CrewAttendanceRecord.objects.filter(
            in_years, event__kind__counts_for_activity=True).order_by().values_list('user', 'event', 'event__datetime_start'):
        day = day_of(start)
        events[person].add(event)
        last[person] = max(day, last.get(person, day))
    chief = Counter(Position.objects.filter(in_years, tier=Position.CHIEF, person__in=list(last)).order_by()
                    .values_list('person', flat=True))
    written = Counter(CCReport.objects.filter(in_years, draft=False, crew_chief__in=list(last)).order_by()
                      .values_list('crew_chief', flat=True))
    meetings = Counter(Meeting.attendance.through.objects.filter(
        started_between(ask.first_day, ask.today, field='meeting__datetime'), user__in=list(last)).order_by()
        .values_list('user', flat=True))
    # Names last and in one query, however many people there are.
    names = {pk: ' '.join(filter(None, (given.strip(), family.strip()))) or username for pk, given, family, username in
             get_user_model().objects.filter(pk__in=list(last)).values_list('pk', 'first_name', 'last_name', 'username')}
    recent = ask.years[-2:]
    # Each heading says what it counts, and its title and a note at the foot say how.
    columns = [Column('person', 'Person', Column.TEXT),
               Column('hours', 'Hours worked', Column.NUMBER, title='Hours typed in for them on events in these years'),
               Column('events', 'Events worked', Column.NUMBER, title='Events they have hours in on or checked in to'),
               Column('chief', 'Events as crew chief', Column.NUMBER, title='Events they were down as crew chief on'),
               Column('reports', 'CC reports written', Column.NUMBER,
                      title='Crew chief reports they wrote for events in these years, drafts left out'),
               Column('meetings', 'Meetings attended', Column.NUMBER, title='Meetings in these years they were marked at'),
               Column('first', 'First year worked', Column.TEXT,
                      title='The first fiscal year they have hours in, in any year on file'),
               Column('last', 'Last worked', Column.DATE, title='The day of their last event with hours in or a check-in'),
               *(Column('y%d' % year, 'Hours, %s' % short_year(year), Column.NUMBER,
                        title='Their hours on events in %s' % short_year(year)) for year in recent)]
    linked = ask.user is not None and ask.user.has_perm('accounts.view_user')
    rows = [Row({'person': names.get(person, 'Deleted account'), 'hours': _tenth(hours[person]),
                 'events': len(events[person]), 'chief': chief[person], 'reports': written[person],
                 'meetings': meetings[person],
                 'first': short_year(min(loaded.years[person])) if loaded.years.get(person) else None,
                 'last': last[person], **{'y%d' % year: _tenth(by_year[person][year]) for year in recent}},
                url=reverse('accounts:detail', args=[person]) if linked and person in names else None)
            for person in sorted(last, key=lambda pk: (-hours[pk], names.get(pk, '').lower(), pk))]
    return _report('people', ask, columns, [Section('Everyone who worked', rows, empty='Nobody worked in these years.')],
                   notes=['Most hours first.',
                          'Hours worked: the hours typed in for them on events in these years.',
                          'Events worked: events they have hours in on, or checked in to.',
                          'Events as crew chief: events in these years they were down as crew chief on.',
                          'CC reports written: crew chief reports for events in these years, drafts left out.',
                          'Meetings attended: meetings in these years they were marked at.',
                          'First year worked: the first fiscal year with hours in, in any year on file. Last worked: '
                          'the day of their last event with hours in or a check-in.', *crew.COUNTING_NOTES])


def _tenth(hours):
    return Decimal(hours).quantize(Decimal('0.1'))


def _crew_each_year(loaded, ask):
    """Hours, people, and the crew chiefs and reports that are missing, a column for each year."""
    hours, people, events = Counter(), defaultdict(set), defaultdict(Counter)
    for row in loaded.worked:
        year = fiscal_year_for(row.day)
        hours[year] += row.hours
        people[year].add(row.person)
        events[year][row.event] += row.hours
    for each in loaded.checkins:
        people[fiscal_year_for(each.day)].add(each.person)
    chiefless = Counter(fiscal_year_for(day) for day, had_one, _ in loaded.held if not had_one)
    unworked = Counter(fiscal_year_for(day) for day, _, worked in loaded.held if not worked)
    owed = Counter(fiscal_year_for(day) for day, _ in loaded.duties)
    missing = Counter(fiscal_year_for(day) for day, written in loaded.duties if not written)
    medians = {year: _tenth(statistics.median(events[year].values())) for year in ask.years if events[year]}
    return Section('Each year', [
        _year_row('Crew-hours', {year: _tenth(hours[year]) for year in ask.years}, ask),
        _year_row('People who worked', {year: len(people[year]) for year in ask.years}, ask, note='Hours or a check-in'),
        _year_row('Events with hours', {year: len(events[year]) for year in ask.years}, ask),
        _year_row('Events with no hours in', unworked, ask, note='Of the ones that needed crew'),
        _year_row('Median hours an event', medians, ask),
        _year_row('Events with no crew chief', chiefless, ask),
        _year_row('Crew chief reports owed', owed, ask),
        _year_row('Crew chief reports missing', missing, ask)])


def _crew_by_department(loaded, ask):
    hours = defaultdict(Counter)
    for row in loaded.worked:
        hours[row.department][fiscal_year_for(row.day)] += row.hours
    return Section('Hours by department', [_year_row(name, {year: _tenth(hours[name][year]) for year in ask.years}, ask)
                                           for name in sorted(hours)],
                   columns=[Column('line', 'Department')] + _year_columns(ask), empty='No hours')


def _crew_worth(loaded, ask):
    """What each department's hours are worth each year, at the hourly values typed in the admin. No table with none."""
    if not loaded.rates:
        return []
    worth = defaultdict(Counter)
    for row in loaded.worked:
        worth[row.department][fiscal_year_for(row.day)] += loaded.worth(row)
    return [Section('What the hours are worth', [_year_row(name, worth[name], ask) for name in sorted(worth)],
                    _year_row('All departments', _total(worth), ask),
                    columns=[Column('line', 'Department')] + _year_columns(ask, Column.MONEY), empty='No hours')]


def _crew_training(loaded, ask):
    """The PIT levels passed each year, a row for each level in the levels' own order."""
    passed, place = defaultdict(Counter), {}
    for day, name, order in loaded.trained:
        passed[name][fiscal_year_for(day)] += 1
        place[name] = order
    return Section('Projectionist training', [_year_row(name, passed[name], ask)
                                              for name in sorted(passed, key=lambda name: (place[name], name))],
                   _year_row('All levels', _total(passed), ask),
                   columns=[Column('line', 'Level passed')] + _year_columns(ask), empty='No training on file')


def _crew_each_term(loaded, ask):
    """A row for each term whose classes start in the years asked for, with its hours, people and events."""
    hours, people, events, find = Counter(), defaultdict(set), defaultdict(set), terms.finder()
    for row in loaded.worked:
        term = find(row.day)
        hours[term] += row.hours
        people[term].add(row.person)
        events[term].add(row.event)
    for each in loaded.checkins:
        people[find(each.day)].add(each.person)
    # A day no term is typed in for has None for its term, and no row.
    shown = sorted((term for term in people if term is not None and fiscal_year_for(term.classes_start) in ask.years),
                   key=lambda term: term.first)
    return Section('Each term', [Row({'term': term.code, 'hours': _tenth(hours[term]), 'people': len(people[term]),
                                      'events': len(events[term])}) for term in shown],
                   columns=[Column('term', 'Term'), Column('hours', 'Crew-hours', Column.NUMBER),
                            Column('people', 'People', Column.NUMBER), Column('events', 'Events', Column.NUMBER)],
                   empty='No hours')


#: What the foot of Sub-rentals and other charges says.
CHARGES_NOTES = (
    "Times rented counts charges, so gear rented twice for one event is two. A charge split into several types counts "
    "once under each.",
    "Who paid goes by the event: its client pays for its sub-rentals, from SGA's money when the event is "
    "SGA-funded. An event on the original discount had no sub-rentals in its price.",
    "LNL's fee on one event's sub-rentals is worked out with the event's price, so it is here only where somebody "
    "typed it as a charge. The fee on a multi-bill's gear is here.",
    "A multi-bill's own charges count once, in the year of its first event.",
)


def charges_report(ask):
    """What charges besides services came to each year: by what they were for, and gear hired in by its type."""
    found = charges.for_page(ask)
    kinds, types, times = defaultdict(Counter), charges.hired_by_type(found), defaultdict(Counter)
    for charge in found:
        kinds[charge.kind][charge.year] += charge.amount
        if charge.is_hired:
            for equipment in {str(equipment or 'No type') for equipment, _ in charge.parts}:
                times[equipment][charge.year] += 1
    warnings, unsure = [], charges.to_sort(found)
    if unsure:
        if ask.user.has_perm('analytics.edit_analytics'):
            unsure = format_html('{} <a href="{}?{}">What charges were for</a>', unsure, reverse('analytics:charges'),
                                 same_years(ask))
        warnings.append(unsure)
    return _report('charges', ask, [Column('line', 'Charge')] + _year_columns(ask, Column.MONEY), [
        Section('What it was for', [
            _year_row(str(kind or charges.NO_KIND), kinds[kind], ask)
            for kind in sorted(kinds, key=lambda kind: (kind is None, kind and (kind.order, kind.name)))], empty='No charges'),
        Section('Sub-rentals', [_year_row(name, types[name], ask)
                                  for name in sorted(types, key=lambda name: (-sum(types[name].values()), name))],
                _year_row('All sub-rentals', _total(types), ask), empty='No sub-rentals'),
        Section('Times rented', [_year_row(name, times[name], ask)
                                for name in sorted(times, key=lambda name: (-sum(times[name].values()), name))],
                columns=[Column('line', 'Equipment type')] + _year_columns(ask), empty='No sub-rentals'),
        _who_paid(found, ask),
    ], warnings=warnings, notes=CHARGES_NOTES)


#: Who paid for a hired charge, in the order the table has them.
SGA_PAID, CLIENT_PAID, NOT_PRICED, ON_BILL = ('Clients, on SGA-funded events', 'Clients, on other events',
                                              "Not in the event's price", 'On a multi-bill')


def _who_paid(found, ask):
    """What gear hired in came to each year, by who paid for it: the event's client either way, from SGA's money when the
    event is SGA-funded. An event on the original discount, or a 2012 one, had none in its price
    (``Work.hire_is_charged``)."""
    hired = [charge for charge in found if charge.is_hired]
    events = {pk: (funded, priced) for pk, funded, priced in Event2019.objects.filter(
        pk__in={charge.event_pk for charge in hired if charge.event_pk}).values_list(
            'pk', 'is_sga_funded', 'uses_new_discounts')}
    paid = defaultdict(Counter)
    for charge in hired:
        funded, priced = events.get(charge.event_pk, (False, False))
        who = ON_BILL if charge.event_pk is None else NOT_PRICED if not priced else SGA_PAID if funded else CLIENT_PAID
        paid[who][charge.year] += charge.amount
    return Section('Who paid for sub-rentals',
                   [_year_row(who, paid[who], ask) for who in (SGA_PAID, CLIENT_PAID, NOT_PRICED, ON_BILL) if who in paid],
                   empty='No sub-rentals')


# ---------------------------------------------------------------------------
# What to check
# ---------------------------------------------------------------------------

def checks_report(ask):
    """Records that are probably wrong and bend a figure, each with a link to where it is put right. Up to an earlier year,
    only that year's and the ones before it, like every other report."""
    about = [Column('event', 'Event'), Column('day', 'Date', Column.DATE)]
    events = visible_to(ask.user, BaseEvent.objects.all())
    recent = events.filter(started_between(ask.first_day, ask.today if ask.past else None))

    def table(title, found, address='events:detail'):
        """A row for each event of ``found``: its id, name and start, and a note if it has one."""
        return Section(title, [Row({'event': name, 'day': day_of(start)}, url=reverse(address, args=[pk]),
                                   note=note[0] if note else '', event_id=pk) for pk, name, start, *note in found],
                       columns=about, empty='None')
    # Read once, with prices, for the two checks that go by what finance works out for each event.
    work = activity.load_work(ask.first_day, ask.today, ask.today, billed=False, priced=True, costs=False)
    sections = [table('Over, and nobody confirmed them', _never_confirmed(recent)),
                table('No client type', _no_client_type(events, work)),
                table('Worth far more than a typical event', _far_more(events, work)),
                _no_category(recent),
                table('Held, and no hours in', _no_hours(recent), 'events:add-bulk-crew'),
                table('Far more hours than the event lasted', _impossible_hours(recent), 'events:add-bulk-crew'),
                _no_price(ask.user)]
    if ask.user.has_perm('events.view_event_billing'):
        below = Billing.objects.filter(amount__lt=0, event__in=recent).order_by('pk')
        sections.append(table('A bill below zero', below.values_list(
            'event', 'event__event_name', 'event__datetime_start')))
    return _report('checks', ask, about, sections, warnings=[warning for warning in [own_client_warning()] if warning])


def _no_category(events):
    """The clients of these events that are in no category, so their events go by the Workday fund or can't be placed."""
    used = Organization.objects.filter(category__isnull=True, archived=False).filter(
        Q(pk__in=events.values('billing_org')) | Q(pk__in=events.filter(org__isnull=False).values('org')))
    return Section('Clients in no category', [Row({'client': name}, url=reverse('orgs:detail', args=[pk]))
                                              for pk, name in used.order_by('name').values_list('pk', 'name')],
                   columns=[Column('client', 'Client')], empty='None')


def _no_hours(events):
    """The events held that needed crew and have nobody's hours in. Crew-hours are a floor until they do."""
    held = events.filter(WENT_AHEAD, kind__needs_crew=True, kind__counts_in_stats=True, datetime_end__lt=timezone.now())
    worked = Hours.objects.filter(event=OuterRef('pk'), hours__gt=0)
    return held.filter(~Exists(worked)).order_by('datetime_start').values_list('pk', 'event_name', 'datetime_start')


def _no_price(user):
    """The equipment types with no purchase price, which Buy or rent can't say anything about."""
    edits = user.is_staff and user.has_perm('analytics.change_equipmenttype')
    types = EquipmentType.objects.filter(purpose='', purchase_price__isnull=True)
    return Section('Equipment types with no purchase price', [
        Row({'type': name}, url=reverse('admin:analytics_equipmenttype_change', args=[pk]) if edits else None)
        for pk, name in types.values_list('pk', 'name')], columns=[Column('type', 'Equipment type')], empty='None')


def _never_confirmed(events):
    late = events.filter(state__in=UNDECIDED, datetime_end__lt=timezone.now(), kind__counts_in_stats=True)
    return late.order_by('datetime_start').values_list('pk', 'event_name', 'datetime_start')


#: An event is worth far more than normal at this many times the typical priced event of its kind. A kind with fewer
#: priced events than the second has no typical one.
FAR_MORE, FEWEST_OF_A_KIND = 20, 5


def _far_more(events, work):
    """The events held whose service value is more than ``FAR_MORE`` times the median of their kind, among the ones with
    anything priced. One mistyped quantity is enough to bend every chart of a long run of years, and a show that really
    was that big is worth a second look too. ``events`` is those the reader may see."""
    by_kind = defaultdict(list)
    for item in work:
        if item.value > 0:
            by_kind[item.event.kind_id].append(item.value)
    typical = {kind: statistics.median(values) for kind, values in by_kind.items() if len(values) >= FEWEST_OF_A_KIND}
    far = [item for item in work if item.value > FAR_MORE * typical.get(item.event.kind_id, item.value)]
    seen = set(events.filter(pk__in=[item.event.pk for item in far]).values_list('pk', flat=True))
    return [(item.event.pk, item.event.event_name, item.event.datetime_start,
             '%s, %d times a typical one' % (dollars(item.value), item.value // typical[item.event.kind_id]))
            for item in far if item.event.pk in seen]


def _no_client_type(events, work):
    """The events held whose client nothing places, with its name. ``events`` is those the reader may see."""
    unplaced = [item for item in work if item.client_type == ClientType.UNKNOWN]
    seen = set(events.filter(pk__in=[item.event.pk for item in unplaced]).values_list('pk', flat=True))
    return [(item.event.pk, item.event.event_name, item.event.datetime_start, _client_label(item.client))
            for item in unplaced if item.event.pk in seen]


def _impossible_hours(events):
    """The rows of hours the Crew tab leaves out (``crew.is_impossible``)."""
    rows = Hours.objects.filter(event__in=events, event__kind__counts_for_activity=True, hours__gt=0)
    return [(pk, name, start, '%s hours on one row' % floatformat(hours, '-2g'))
            for pk, name, start, end, hours in rows.order_by('event__datetime_start').values_list(
                'event', 'event__event_name', 'event__datetime_start', 'event__datetime_end', 'hours')
            if crew.is_impossible(hours, start, end)]


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------

class Opened(NamedTuple):
    """A report as its page shows it: the figures, the menus that change them, what was wrong with the dates asked for, if
    anything, and any menus that have to stay as they are when the year or the dates change."""
    report: Report
    selects: list
    error: str = ''
    menus: tuple = ()


def _fiscal_year(ask):
    """The menu of every fiscal year since the first event on file, the latest first. It opens on the one that is on."""
    first = BaseEvent.objects.order_by('datetime_start').values_list('datetime_start', flat=True).first()
    oldest = min(fiscal_year_for(day_of(first)), ask.fiscal_year) if first is not None else ask.fiscal_year
    years = tuple((str(year), short_year(year)) for year in range(ask.fiscal_year, oldest - 1, -1))
    return Choice('fy', 'Fiscal year', years).select(ask)


def _activity(ask):
    year = _fiscal_year(ask)
    return Opened(activity_trends(int(year.chosen), BY.of(ask), MEASURE.of(ask), ask.today, ask.user, with_fee(ask)),
                 [year, BY.select(ask), MEASURE.select(ask), FEE.select(ask)])


def by_year(build, valued=False):
    """A report of some fiscal years in a row. Its page has the filter that says which (``charts.period_selects``) in the
    bar under the tabs, as a tab has, since it has no menu of its own for one fiscal year. One that shows service value
    (``valued``) has the menu that adds the rental fee to it or leaves it out."""
    return lambda ask: Opened(build(ask), [FEE.select(ask)] if valued else [])


def dated(build, menus=lambda ask: (), valued=False):
    """A report of one fiscal year, or of any dates asked for in its place (``?from=&to=``), with the menu of years.
    ``build`` takes the period and the ``Ask``. Dates that can't be read fall back to the year, and ``Opened`` says so.
    ``menus`` gives any more the report has, and ``valued`` the rental fee's menu, as for ``by_year``."""
    def opened(ask):
        year = _fiscal_year(ask)
        period, error = parse_period(int(year.chosen), ask.picks.get('from'), ask.picks.get('to'), ask.today)
        return Opened(build(period, ask), [year, *([FEE.select(ask)] if valued else [])], error, menus(ask))
    return opened


@dataclass(frozen=True)
class Listed:
    """A report on the Reports tab: its title, what it answers, what it covers, and the function that takes the ``Ask``
    and returns it ``Opened``. ``books`` lets in whoever may read finance's reports, for the two that were among them,
    ``takes_dates`` offers any dates (``?from=&to=``) in place of the year, and ``narrowed`` the menus that narrow a tab.
    ``permission`` is one more its reader has to hold, whatever else they hold: Crew by person's."""
    title: str
    summary: str
    covers: str
    build: Callable = None
    books: bool = False
    takes_dates: bool = False
    narrowed: bool = False
    permission: str = ''


LAST_FEW = 'Any fiscal years in a row'
#: Every report, in the order the tab lists them.
REPORTS = OrderedDict((
    # A title says what the report is of, and a summary what its tables hold, for somebody who has never opened it.
    ('activity', Listed('Term and year comparison',
                        'One term against the same term a year before, or year against year: events or service value by '
                        'client type, service, tier and add-on, and client.',
                        'Terms or years, up to a fiscal year', _activity, books=True)),
    ('work-split', Listed('Work by client type',
                          'Events, service value and what was charged for student organizations, departments and outside '
                          "clients, each one's share, and the services and clients behind it.",
                          'Fiscal year or any dates', dated(lambda period, ask: work_split(period, ask.today, ask.user, with_fee(ask)), valued=True),
                          books=True, takes_dates=True)),
    ('sga', Listed('SGA-funded events by client',
                   "Each client's SGA-funded events: how many, their service value, what was charged and not charged, "
                   'sub-rentals and crew-hours.', 'Fiscal year or any dates', dated(sga_report, valued=True), takes_dates=True)),
    ('funding', Listed('SGA-funded vs. not, by year',
                       "Events and service value in each fiscal year, split into SGA-funded and not, with each one's share.",
                       LAST_FEW, by_year(funding_report, valued=True), narrowed=True)),
    ('events', Listed('Event list',
                      'Every event held in a fiscal year or any dates, with its client, client type, kind and service value. '
                      'Takes the same filters as the tabs.',
                      'Fiscal year or any dates', dated(events_report, valued=True), takes_dates=True, narrowed=True)),
    ('what-if', Listed('Price list what-if',
                       'What the events of a year would have come to on another price list, with a percent on top if you '
                       'like, beside what they came to.',
                       'Fiscal year or any dates', dated(what_if.report, what_if.menus), takes_dates=True)),
    ('clients', Listed('Clients by year',
                       "Every client's events and service value in each fiscal year. It can list only the clients with an "
                       'event this year, or only the new ones.',
                       LAST_FEW, lambda ask: Opened(clients_report(ask), [WHICH.select(ask), FEE.select(ask)]),
                       narrowed=True)),
    ('charges', Listed('Sub-rentals and other charges',
                       'What sub-rentals cost each fiscal year by equipment type, how often each was rented and who paid, '
                       'and every charge that is not a service by what it was for.',
                       LAST_FEW, by_year(charges_report))),
    ('crew', Listed('Crew hours and reports',
                    'Crew-hours, people who worked, events with no crew chief and missing crew chief reports each fiscal '
                    'year, with hours by department and by term. Names nobody.',
                    LAST_FEW, by_year(crew_report))),
    ('people', Listed('Crew by person',
                      'Each person who worked: their hours, events, times as crew chief, crew chief reports written, '
                      'meetings attended, and when they first and last worked.',
                      LAST_FEW, by_year(people_report), permission='analytics.view_people')),
    ('checks', Listed('Records to check',
                      'Events and records that are probably wrong and bend the figures, such as an event nobody confirmed '
                      'or hours typed wrong, each with a link to where it is fixed.',
                      LAST_FEW, by_year(checks_report))),
))
#: The workbook is a file and not a page, so it is listed after the reports and has an address of its own.
WORKBOOK = Listed('Excel workbook', 'One Excel file with a sheet each of events, charges, services and clients, and summary '
                  'sheets that follow what you change in it.', '3, 5 or 10 fiscal years')
