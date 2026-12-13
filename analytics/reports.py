"""
Event analytics' reports: what LNL did, who for, and what it was worth.

Each is a pure function returning a finance :class:`~finance.reports.Report`,
so the page draws it with finance's report tables and :func:`as_csv` writes it
out, and the two can't disagree. They read the events app through
:mod:`analytics.work`, never the ledger: what LNL did and what it was worth at
full rates, whether or not anybody paid for it.

*Student organizations and departments* and *Event activity* were finance's
until the analytics app was made; their old addresses redirect here.
"""
from collections import OrderedDict, defaultdict

from django.urls import reverse
from django.utils import timezone

from analytics import work as activity
from analytics.work import CLIENT_GROUPS
from data.terms import term_for, terms_between
from finance.activity import Line
from finance.calculators import _percent
from finance.models import ZERO, ClientType, fiscal_year_bounds
from finance.reports import (Column, Period, Report, Row, Section, Stat, _dollars, _short, _year_back,
                             as_csv)

__all__ = ['work_split', 'activity_trends', 'as_csv', 'TREND_GROUPINGS', 'TREND_MEASURES']


# ---------------------------------------------------------------------------
# Student organizations and departments
# ---------------------------------------------------------------------------


SERVICE_VALUE_NOTE = ("Service value is what the events app would charge for LNL's own "
                      "services and extras at the event's price list, after its discounts "
                      "and fees: what the work is worth at full rates, whether or not "
                      "anybody was billed for it. Hired-in gear and one-off charges are left "
                      "out: neither is LNL's work or LNL's gear.")
CLIENT_TYPE_NOTE = ("A client is counted as the type set on its page, if it has one. Otherwise "
                    "a Workday fund of 810 is a student organization and any other fund a "
                    "department or an outside client, billed at full rates; the fund is read "
                    "from the event, or else from its client.")
EVENTS_COUNTED_NOTE = ("Every confirmed event that ran, up to today. Events called off, and "
                       "events of a kind that doesn't count in stats (tests and placeholders), "
                       "are left out. The Event Production / Projection switch does not apply: "
                       "films count under the Projection service.")


def _client_label(org):
    return org.name if org is not None else 'No client on file'


def work_split(period, today=None):
    """
    How LNL's work divides between student organizations and departments (with
    outside clients), by the value of what each used rather than by what was
    billed. From FY27 a student organization's show is invoiced at nothing, but
    it wears the gear like any other.

    The *external wear percentage* is the departmental and outside share of
    that value, over the work that can be placed:
    departments and external / (student organizations + departments and
    external).
    """
    today = today or timezone.localdate()
    work = activity.load_work(period.first, period.last, today)
    student, external, internal, unplaced = (ClientType.STUDENT_ORG, ClientType.DEPARTMENT,
                                             ClientType.INTERNAL, ClientType.UNKNOWN)

    groups = OrderedDict((kind, {'events': 0, 'value': ZERO, 'billed': ZERO})
                         for kind in CLIENT_GROUPS)
    by_category = OrderedDict((name, defaultdict(lambda: ZERO))
                              for name in activity.category_names())
    clients = OrderedDict()
    for item in work:
        group = groups[item.client_type]
        group['events'] += 1
        group['value'] += item.value
        group['billed'] += item.billed or ZERO
        for line in item.lines:
            by_category.setdefault(line.category_name, defaultdict(lambda: ZERO))
            by_category[line.category_name][item.client_type] += line.net
        key = item.client.pk if item.client is not None else None
        entry = clients.setdefault(key, {'client': item.client, 'type': item.client_type,
                                         'events': 0, 'value': ZERO, 'billed': ZERO})
        entry['events'] += 1
        entry['value'] += item.value
        entry['billed'] += item.billed or ZERO

    events = len(work)
    value = sum((group['value'] for group in groups.values()), ZERO)
    placed = groups[student]['value'] + groups[external]['value']
    wear = _percent(groups[external]['value'], placed) if placed else None

    who = [Column('group', 'Client type'), Column('events', 'Events', Column.NUMBER),
           Column('events_share', 'Share of events', Column.PERCENT),
           Column('value', 'Service value', Column.MONEY),
           Column('value_share', 'Share of value', Column.PERCENT),
           Column('billed', 'Billed', Column.MONEY,
                  title="The latest bill for each event, or its share of a multi-bill")]
    rows = []
    for kind, label in CLIENT_GROUPS.items():
        group = groups[kind]
        if kind in (internal, unplaced) and not group['events']:
            continue
        rows.append(Row({'group': label, 'events': group['events'],
                         'events_share': _percent(group['events'], events) if events else None,
                         'value': group['value'],
                         'value_share': _percent(group['value'], value) if value else None,
                         'billed': group['billed']}))
    total = Row({'group': 'All events', 'events': events, 'value': value,
                 'billed': sum((group['billed'] for group in groups.values()), ZERO)})
    sections = [Section('Who the work was for', rows, total, columns=who)]

    show_internal, show_unplaced = bool(groups[internal]['value']), bool(groups[unplaced]['value'])
    service = [Column('category', 'Service'),
               Column('student', 'Student organizations', Column.MONEY),
               Column('external', 'Departments and external', Column.MONEY)]
    if show_internal:
        service.append(Column('internal', "LNL's own", Column.MONEY))
    if show_unplaced:
        service.append(Column('unplaced', 'Not classified', Column.MONEY))
    service += [Column('total', 'Total', Column.MONEY),
                Column('wear', 'External wear %', Column.PERCENT,
                       title="Departments and external, over student organizations and "
                             "departments together")]
    rows, totals = [], defaultdict(lambda: ZERO)
    for name, values in by_category.items():
        cells = {'category': name, 'student': values[student], 'external': values[external],
                 'internal': values[internal], 'unplaced': values[unplaced],
                 'total': values[student] + values[external] + values[internal] + values[unplaced]}
        if not cells['total']:
            continue
        both = values[student] + values[external]
        cells['wear'] = _percent(values[external], both) if both else None
        for key in ('student', 'external', 'internal', 'unplaced', 'total'):
            totals[key] += cells[key]
        rows.append(Row(cells))
    total = {'category': 'All services', 'wear': wear}
    total.update(totals)
    sections.append(Section('By service', rows, Row(total), columns=service,
                            empty="No service was booked on these events."))

    client_columns = [Column('client', 'Client'), Column('type', 'Type'),
                      Column('events', 'Events', Column.NUMBER),
                      Column('value', 'Service value', Column.MONEY),
                      Column('billed', 'Billed', Column.MONEY),
                      Column('share', 'Share of value', Column.PERCENT)]
    ordered = sorted(clients.values(),
                     key=lambda c: (-c['value'], -c['events'], _client_label(c['client'])))
    rows = [Row({'client': _client_label(entry['client']),
                 'type': CLIENT_GROUPS[entry['type']], 'events': entry['events'],
                 'value': entry['value'], 'billed': entry['billed'],
                 'share': _percent(entry['value'], value) if value else None},
                url=(reverse('orgs:detail', args=[entry['client'].pk])
                     if entry['client'] is not None else None))
            for entry in ordered]
    sections.append(Section('Clients', rows, columns=client_columns,
                            empty="No events in this period."))

    def described(kind):
        group = groups[kind]
        return '%s event%s, %s billed' % (group['events'], '' if group['events'] == 1 else 's',
                                          _dollars(group['billed']))

    stats = [
        Stat('Service value', value, '%s event%s' % (events, '' if events == 1 else 's')),
        Stat('Student organizations', groups[student]['value'], described(student)),
        Stat('Departments and external', groups[external]['value'], described(external)),
        Stat('External wear percentage', wear,
             'departments and external, over all the work that can be placed',
             kind=Column.PERCENT, tone='text-primary'),
    ]

    warnings = []
    if groups[unplaced]['events']:
        count, amount = groups[unplaced]['events'], groups[unplaced]['value']
        everything = placed + amount
        warning = ("%s event%s worth %s cannot be placed: the client has no type set and "
                   "neither it nor the event has a Workday fund on file, so %s left out of "
                   "the external wear percentage." % (count, '' if count == 1 else 's', _dollars(amount),
                                                      'it is' if count == 1 else 'they are'))
        if amount and everything:
            warning += (" Counting them all as departmental would make it %s%%; all as "
                        "student organizations, %s%%. Setting a type on the client's page "
                        "places them."
                        % (_percent(groups[external]['value'] + amount, everything),
                           _percent(groups[external]['value'], everything)))
        elif not amount:
            warning += " None of them has a service booked, so the percentage is the same."
        warnings.append(warning)

    notes = [SERVICE_VALUE_NOTE, CLIENT_TYPE_NOTE,
             "Each show's discounts and fees are shared out across the services they "
             "apply to, so the services add up to the show's value to the cent.",
             "Billed is the events app's latest bill for each event. From FY27 an "
             "SGA-funded show is charged only for its rentals and one-off charges.",
             EVENTS_COUNTED_NOTE]
    return Report('work-split', 'Student organizations and departments', period.label,
                  period.dates, period.file_part, who, sections, stats, notes, warnings)


# ---------------------------------------------------------------------------
# Event activity, term over term and year over year
# ---------------------------------------------------------------------------

#: How the columns are cut, and what each cell counts.
TREND_GROUPINGS = OrderedDict((('term', 'Term over term'), ('year', 'Year over year')))
TREND_MEASURES = OrderedDict((('events', 'How many'), ('value', 'Service value')))

#: How many clients are listed before the rest are rolled up.
TREND_CLIENTS = 15


def _trend_periods(fiscal_year, by, today):
    """
    The columns: the selected fiscal year and the four before it, or every term
    of the selected year and the one before, never past today.
    """
    if by == 'year':
        return [Period.for_fiscal_year(year, today)
                for year in range(fiscal_year - 4, fiscal_year + 1)
                if fiscal_year_bounds(year)[0] <= today]
    first = fiscal_year_bounds(fiscal_year - 1)[0]
    last = min(fiscal_year_bounds(fiscal_year)[1], today)
    periods = []
    for term in terms_between(first, last):
        if term.first < first:
            continue
        partial = term.last > today
        periods.append(Period(term.first, min(term.last, today), to_date=partial,
                              name=term.code + (' to date' if partial else '')))
    return periods


def _comparison(latest, by):
    """ The same stretch a year before the latest column, to measure the change from. """
    first, last = _year_back(latest.first), _year_back(latest.last)
    if by == 'year':
        base = _short(latest.fiscal_year - 1)
    else:
        term = term_for(first).code
        base = term
    return Period(first, last, name=base + (', same dates' if latest.to_date else ''))


def _item_label(line):
    """ How a service or an extra reads as a row. """
    item = line.item
    if line.kind == Line.EXTRA:
        return '%s (add-on)' % item.name
    return item.longname


def activity_trends(fiscal_year, by='term', measure='events', today=None):
    """
    What LNL has been doing more or less of, term over term or year over year:
    who it worked for, which services, which service tiers and add-ons, which
    clients. ``measure`` is ``'events'`` to count (events, bookings, items)
    or ``'value'`` for the service value of each.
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

    stretches = periods + ([compared] if compared is not None else [])
    work = (activity.load_work(min(p.first for p in stretches), max(p.last for p in stretches),
                               today) if stretches else [])
    categories = activity.category_names()
    labels, order, clients = {}, {}, {}

    def tally(stretch):
        out = defaultdict(lambda: 0 if counting else ZERO)
        for item in work:
            if not (stretch.first <= item.day <= stretch.last):
                continue
            weight = 1 if counting else item.value
            out[('all',)] += weight
            out[('group', item.client_type)] += weight
            key = item.client.pk if item.client is not None else None
            clients[key] = item.client
            out[('client', key)] += weight
            used = set()
            for line in item.lines:
                name = line.category_name
                if counting:
                    if name not in used:
                        out[('category', name)] += 1
                        used.add(name)
                    out[('item',) + line.key] += line.quantity
                else:
                    out[('category', name)] += line.net
                    out[('item',) + line.key] += line.net
                labels[line.key] = _item_label(line)
                rank = categories.index(name) if name in categories else len(categories)
                order[line.key] = (rank, line.kind != Line.SERVICE, labels[line.key])
            out[('rentals',)] += item.rental_items if counting else item.rental_cost
        return out

    columns_tallies = [tally(p) for p in periods]
    change_tally = tally(compared) if compared is not None else None
    kind = Column.NUMBER if counting else Column.MONEY

    columns = [Column('line', 'Line')]
    columns += [Column('p%s' % index, period.label, kind) for index, period in enumerate(periods)]
    if change_tally is not None:
        columns.append(Column('change', 'Change from %s' % compared.label, kind, signed=True,
                              title="The latest column less the same dates a year before"))

    def row(label, key, url=None, note=''):
        cells = {'line': label}
        for index, counts in enumerate(columns_tallies):
            cells['p%s' % index] = counts.get(key, 0 if counting else ZERO)
        if change_tally is not None:
            cells['change'] = cells['p%s' % (len(periods) - 1)] - change_tally.get(
                key, 0 if counting else ZERO)
        return Row(cells, url=url, note=note)

    def busy(item):
        return any(item.cells['p%s' % index] for index in range(len(periods))) or \
            item.cells.get('change')

    everything = row('All events', ('all',))
    who = [row(label, ('group', kind)) for kind, label in CLIENT_GROUPS.items()]
    who = [item for item in who if busy(item) or item.cells['line'] != 'Not classified']
    sections = [Section('Who it was for', who, everything,
                        empty="No events in these periods.")]

    names = categories + sorted({key[1] for counts in columns_tallies for key in counts
                                 if key[0] == 'category' and key[1] not in categories})
    services = [row(name, ('category', name)) for name in names]
    sections.append(Section('Services', [item for item in services if busy(item)],
                            row('All events', ('all',)),
                            empty="No service was booked in these periods."))

    tiers = [row(labels[key], ('item',) + key) for key in sorted(order, key=order.get)]
    rentals = row('Hired-in gear' + (' (items)' if counting else ', at cost'), ('rentals',),
                  note='' if counting else 'not part of service value')
    tiers = [item for item in tiers + [rentals] if busy(item)]
    sections.append(Section('Service tiers and add-ons', tiers,
                            empty="Nothing was booked in these periods."))

    ranked = sorted(clients, key=lambda key: (
        -sum(counts.get(('client', key), 0) for counts in columns_tallies),
        _client_label(clients[key])))
    shown = [row(_client_label(clients[key]), ('client', key),
                 url=reverse('orgs:detail', args=[key]) if key is not None else None)
             for key in ranked[:TREND_CLIENTS]]
    shown = [item for item in shown if busy(item)]
    rest = [row('', ('client', key)) for key in ranked[TREND_CLIENTS:]]
    if rest:
        other = {'line': '%s other clients' % len(rest)}
        for column in columns[1:]:
            other[column.key] = sum((item.cells[column.key] for item in rest),
                                    0 if counting else ZERO)
        shown.append(Row(other))
    sections.append(Section('Clients', shown, row('All events', ('all',)),
                            empty="No events in these periods."))

    stats = []
    if latest is not None:
        def during(stretch):
            return [item for item in work if stretch.first <= item.day <= stretch.last]

        def earlier(text):
            return '%s in %s' % (text, compared.label) if compared is not None else ''

        shows, before = during(latest), during(compared) if compared is not None else []
        value_now = sum((item.value for item in shows), ZERO)
        value_before = sum((item.value for item in before), ZERO)
        placed = [item for item in shows if item.client_type not in (ClientType.UNKNOWN, ClientType.INTERNAL)]
        placed_value = sum((item.value for item in placed), ZERO)
        external = sum((item.value for item in placed
                        if item.client_type == ClientType.DEPARTMENT), ZERO)
        stats = [
            Stat('Events, %s' % latest.label, len(shows), earlier(len(before)),
                 kind=Column.NUMBER),
            Stat('Service value, %s' % latest.label, value_now,
                 earlier(_dollars(value_before))),
            Stat('External wear percentage, %s' % latest.label,
                 _percent(external, placed_value) if placed_value else None,
                 'departments and external, over work that can be placed',
                 kind=Column.PERCENT, tone='text-primary'),
        ]

    counted = ("Each cell counts events; under Services, the events that used it; under "
               "service tiers and add-ons, how many were booked; for hired-in gear, how many "
               "items were hired." if counting else
               "Each cell is service value, except hired-in gear, which is what it cost.")
    notes = [counted, SERVICE_VALUE_NOTE, CLIENT_TYPE_NOTE, EVENTS_COUNTED_NOTE]
    if by == 'term':
        notes.append("WPI's terms move by a few days each year, so each one is taken to start "
                     "on a fixed day in the break before it: C on January 1, D on March 10, E "
                     "(summer) on May 20, A on August 15 (so new student orientation counts "
                     "as A term) and B on October 15.")
    if compared is not None:
        notes.append("The change compares %s with %s." % (latest.label, compared.label))
    file_part = '%s-%s-%s' % (by, 'value' if not counting else 'count',
                              _short(fiscal_year).lower())
    return Report('activity', 'Event activity', TREND_GROUPINGS.get(by, ''),
                  '%s to %s' % (periods[0].label, periods[-1].label) if periods else '',
                  file_part, columns, sections, stats, notes)
