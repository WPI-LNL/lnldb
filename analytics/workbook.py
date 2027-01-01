"""The Excel workbook: every event, charge, service and client of the last few years, the crew's hours, the events
still to come, the counts of members and trainings, and summaries of them, as an Excel file for the Treasurer to keep and
try things in. It is meant to hold everything the tabs and reports are worked out from, so a figure that analytics shows
can be worked out again here: a new figure on a tab gets its column or sheet here in the same change.

The data sheets hold what the site worked out, a row for each thing. The summaries (Summary, Buy or rent) are formulas over
them, with nothing newer than ``SUMIFS`` and ``COUNTIFS`` so any spreadsheet opens them: change a client's type on Clients
or a price in a yellow cell, and they follow. Nothing goes back to the site.

An event the reader can't see keeps its row, so every total holds, without its name, its client's or what was typed on its charges.
Nobody is named on any sheet: the crew are counted.
"""
import io
from collections import Counter, defaultdict
from copy import copy

from django.db.models import Count, Prefetch
from django.utils import timezone

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties

from events import terms
from events.models import CCReport, Position
from events.states import State
from finance import activity
from finance.models import ZERO, fiscal_year_for
from finance.reports import short_year

from . import charts
from .charges import for_page
from .clients import first_years
from .crew import Crew
from .models import ChargeKind, EquipmentType, MemberCount, Milestone
from .timing import days_ahead

HIDDEN, HIDDEN_CHARGE = 'Hidden event', 'Hidden charge'
MULTI_BILL = 'Multi-bill'
#: The two sides of the partition, as a row says which an event is on.
PRODUCTION, PROJECTION = 'Event Production', 'Projection'
#: What a charge is, by where it was typed (``charges.Charge.source``).
SOURCES = {'rental': 'Sub-rental', 'oneoff': 'One-off charge', 'multibill': 'Multi-bill charge', 'fee': 'Rental fee',
           'gear': 'LNL gear rented out'}
#: Money as finance writes it: parentheses below zero, and $0 for nothing.
MONEY = '$#,##0.00;($#,##0.00);$0'
DATE = 'yyyy-mm-dd'
#: Every font names its face: a font without one is drawn in another face than the cells around it.
FACE = {'name': 'Calibri', 'size': 11}
HEAD, HEAD_FILL = Font(bold=True, color='FFFFFF', **FACE), PatternFill('solid', fgColor='1F3864')
BAND_FILL, EDIT_FILL = PatternFill('solid', fgColor='D9E1F2'), PatternFill('solid', fgColor='FFF2CC')


class Formula(str):
    """Text meant to be worked out. Any other text is written as text, whatever it starts with: people type the names."""


def _write(cell, value):
    # A name pasted from elsewhere can have a character Excel has no way to hold, and openpyxl refuses the whole file for it.
    cell.value = ILLEGAL_CHARACTERS_RE.sub('', value) if isinstance(value, str) else value
    if isinstance(value, str) and not isinstance(value, Formula):
        cell.data_type = 's'


def _quoted(words):
    return '"%s"' % str(words).replace('"', '""')


def _prints_across(sheet, head=None):
    """Print a sheet sideways and one page wide, with its heading row on every page."""
    sheet.page_setup.orientation, sheet.sheet_properties.pageSetUpPr = 'landscape', PageSetupProperties(fitToPage=True)
    sheet.page_setup.fitToHeight = 0
    sheet.print_title_rows = head


class Data:
    """A sheet of rows, which knows the range each of its columns is in."""

    def __init__(self, book, title, headers, rows, widths=None, editable=()):
        self.title, self.headers, self.last = title, headers, max(len(rows) + 1, 2)
        sheet = self.sheet = book.create_sheet(title)
        _prints_across(sheet, '1:1')
        for column, header in enumerate(headers, 1):
            cell = sheet.cell(1, column, header)
            cell.font, cell.fill = HEAD, HEAD_FILL
            sheet.column_dimensions[get_column_letter(column)].width = (widths or {}).get(header, max(
                14, len(header) + 5))  # room for the filter's arrow
        looks = {}  # A column looks the same all the way down, and working a look out for each cell takes as long as the rest.
        for number, row in enumerate(rows, 2):
            for column, value in enumerate(row, 1):
                cell = sheet.cell(number, column)
                _write(cell, value)
                if column not in looks:
                    self._dress(cell, headers[column - 1], editable)
                    looks[column] = cell._style
                else:
                    cell._style = copy(looks[column])
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = 'A1:%s%d' % (get_column_letter(len(headers)), self.last)

    @staticmethod
    def _dress(cell, header, editable):
        """How a cell under this heading looks: money or a date by the heading's own words, and yellow if it is to change."""
        if header.endswith('$'):
            cell.number_format = MONEY
        elif header in ('Date', 'Put in on'):
            cell.number_format = DATE
        if header in ('Event ID', 'Date', 'Put in on'):
            cell.alignment = Alignment(horizontal='left')  # clear of the name after it
        if header in editable:
            cell.fill = EDIT_FILL

    def column(self, header):
        """The range a column is in, as a formula names it."""
        letter = get_column_letter(self.headers.index(header) + 1)
        return "'%s'!$%s$2:$%s$%d" % (self.title, letter, letter, self.last)

    def count(self, **where):
        """A formula counting the rows with these values, each given by its header, with _ for a space."""
        return Formula('=COUNTIFS(%s)' % self._pairs(where))

    def add_up(self, header, **where):
        """A formula adding up one column of the rows with these values."""
        return Formula('=SUMIFS(%s,%s)' % (self.column(header), self._pairs(where)))

    def _pairs(self, where):
        return ','.join('%s,%s' % (self.column(header.replace('_', ' ')), _quoted(value))
                        for header, value in where.items())


class Sums:
    """A sheet of formulas, written a row at a time."""

    def __init__(self, book, title):
        self.sheet, self.at = book.create_sheet(title), 1
        self.sheet.column_dimensions['A'].width = 34
        self.sheet.freeze_panes = 'B1'
        _prints_across(self.sheet)

    def heading(self, words, labels):
        if self.at > 1:
            self.at += 1
        for column, value in enumerate([words, *labels], 1):
            cell = self.sheet.cell(self.at, column, value)
            cell.font, cell.fill = Font(bold=True, **FACE), BAND_FILL
            if column > 1:
                cell.alignment = Alignment(horizontal='right')  # over its figures
                self.sheet.column_dimensions[get_column_letter(column)].width = 16
        self.at += 1

    def row(self, label, values, money=True, editable=()):
        """Write a row and move on. ``editable`` is which of the ``values`` get a yellow cell."""
        _write(self.sheet.cell(self.at, 1), label)
        for column, value in enumerate(values, 2):
            cell = self.sheet.cell(self.at, column)
            _write(cell, value)
            if money:
                cell.number_format = MONEY
            if column - 2 in editable:
                cell.fill = EDIT_FILL
        self.at += 1


def build(ask):
    """The workbook as bytes, for the fiscal years asked for."""
    work = activity.load_work(ask.first_day, ask.today, ask.today, related=('kind', 'location__building'))
    # The events still to come that are confirmed, as Overview's Booked: bookings and not work done, so on a sheet apart.
    coming = [] if ask.past else activity.load_coming(
        [State.CONFIRMED], ask.today, ('kind', 'location__building', Prefetch('rentals', to_attr='priced_rentals')), True)
    charts.find_visible(ask, [*work, *coming])
    crew = Crew(ask)
    worked = [row for row in crew.worked if row.day >= ask.first_day]
    book = Workbook()
    book.remove(book.active)
    summary, buying, readme = Sums(book, 'Summary'), Sums(book, 'Buy or rent'), book.create_sheet('Read me')

    labels = [short_year(year) for year in ask.years]
    clients = _clients(work, ask)
    term_of = terms.finder()  # once, for every sheet with a term on it
    events = _events_sheet(book, work, clients, ask, worked, term_of)
    charged = _charges_sheet(book, for_page(ask), ask)
    services = _services_sheet(book, work)
    groups = list(dict.fromkeys([*charts.CLIENT_GROUPS.values(), charts.OUTSIDE]))
    _clients_sheet(book, clients, groups, work, ask, labels)
    _crew_sheet(book, crew, worked, term_of)
    _booked_sheet(book, coming, ask)
    _counts_sheets(book, crew, ask)

    heads = charts.year_labels(ask, ' to date')
    _summary(summary, events, charged, services, groups, labels, heads, work)
    _buy_or_rent(buying, charged, labels, heads, whole=[year in ask.whole_years for year in ask.years])
    _read_me(readme, ask)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _clients(work, ask):
    """Each client of an event the reader may see, by its id: its name, and what most of its events count it as."""
    found = {}
    for item in work:
        if item.client is not None and ask.may_see(item.event.pk):
            found.setdefault(item.client.pk, (item.client.name, Counter()))[1][charts.client_group(item)] += 1
    return {pk: (name, groups.most_common(1)[0][0]) for pk, (name, groups) in found.items()}


#: The heading of a show's service value on Events. It says the fee is in it, as every heading of service value does.
VALUE = 'Service value with rental fee $'


def _events_sheet(book, work, clients, ask, worked, term_of):
    """A row for each event. Its client's type is looked up on Clients, so changing it there changes it here. An event that
    counts as something else for a reason of its own has the answer typed on its row. ``worked`` is the crew's hours
    (``crew.Worked``), which give each event its hours and how many people worked it."""
    last = len(clients) + 1
    hours, people = Counter(), defaultdict(set)
    for row in worked:
        hours[row.event] += row.hours
        people[row.event].add(row.person)
    pks = [item.event.pk for item in work]
    chiefs = dict(Position.objects.filter(tier=Position.CHIEF, person__isnull=False, event__in=pks).order_by()
                  .values_list('event').annotate(Count('pk')))
    reports = dict(CCReport.objects.filter(draft=False, event__in=pks).order_by().values_list('event').annotate(Count('pk')))
    rows = []
    for number, item in enumerate(work, 2):
        seen, group = ask.may_see(item.event.pk), charts.client_group(item)
        name = item.client.name if item.client is not None else charts.NO_CLIENT
        if seen and item.client is not None and clients[item.client.pk][1] == group:
            # MATCH reads ~, * and ? in a name as wildcards unless each has a ~ before it
            exact = 'SUBSTITUTE(SUBSTITUTE(SUBSTITUTE($E%d,"~","~~"),"*","~*"),"?","~?")' % number
            group = Formula("=INDEX('Clients'!$B$2:$B$%d,MATCH(%s,'Clients'!$A$2:$A$%d,0))" % (last, exact, last))
        rows.append([short_year(fiscal_year_for(item.day)), item.event.pk, item.event.event_name if seen else HIDDEN,
                     item.day, name if seen else '', group, 'Yes' if item.is_sga_funded else 'No', item.value + item.rental_fee,
                     item.rental_fee, item.full_price, item.charged, *_about(item, hours, term_of(item.day)),
                     *_more(item, len(people[item.event.pk]), chiefs.get(item.event.pk, 0), reports.get(item.event.pk, 0))])
    # The formula above finds the client's name in column E, so new columns go at the end.
    return Data(book, 'Events', ['FY', 'Event ID', 'Event', 'Date', 'Client', 'Client type', 'SGA-funded',
                                 VALUE, 'Rental fee $', 'Full price $', 'Charged $', 'Term', 'Kind',
                                 'Building', 'Crew-hours', 'Days of notice', *MORE], rows,
                widths={'Event': 40, 'Client': 32, 'Client type': 22, 'Building': 24, 'Room': 24, 'Services booked': 30})


#: The rest of an event's row (``_more``), after the columns the sheet began with.
MORE = ('Service value without rental fee $', 'One-off charges $', 'Sub-rentals at cost $', 'LNL gear rented out $',
        'Not charged $', 'Billed $', 'Partition', 'Room', 'Month', 'Weekday', 'Start time', 'Hours long', 'Put in on',
        'Services booked', 'People who worked', 'Crew chiefs', 'CC reports written')


def _more(item, people, chiefs, reports):
    """The rest of what the site knows of an event, under ``MORE``: the parts of its full price, what was not charged and
    what was billed, its side of the partition, its room, when it was and how long, the day it was put in, the services
    it booked, and how many people worked it, were its crew chiefs and wrote a report. Nobody is named."""
    event = item.event
    start, end = timezone.localtime(event.datetime_start), timezone.localtime(event.datetime_end)
    made = getattr(event, 'submitted_on', None)
    return [item.value, item.oneoff_cost, item.rental_cost, item.gear_cost, item.full_price - item.charged,
            item.billed if item.billed is not None else '', PROJECTION if event.is_film else PRODUCTION,
            event.location.name if event.location is not None else '', item.day.strftime('%Y-%m'), item.day.strftime('%A'),
            '' if getattr(event, 'time_unknown', False) else start.strftime('%H:%M'),
            round((end - start).total_seconds() / 3600, 1) if end > start else '',
            timezone.localtime(made).date() if made else '',
            ', '.join(dict.fromkeys(line.category_name for line in item.lines)), people, chiefs, reports]


def _about(item, hours, term):
    """What else an event's row says: its ``term``, kind, building, its crew-hours as the Crew tab counts them
    (``crew.hours_on``) and how many whole days before it started it was put in, as Timing counts them
    (``timing.days_ahead``, empty when it was put in afterward)."""
    event = item.event
    place = event.location.building.name if event.location is not None and event.location.building is not None else ''
    notice = days_ahead(event)
    return [term.code if term is not None else '', event.kind.name, place, float(hours.get(event.pk, 0)),
            notice if notice is not None else '']


def _charges_sheet(book, charges, ask):
    """A row for each part of each charge."""
    rows = []
    for charge in charges:
        # A multi-bill's charge is on no one event, so it names none.
        seen = charge.event_pk is None or ask.may_see(charge.event_pk)
        event = MULTI_BILL if charge.event_pk is None else charge.event if seen else HIDDEN
        for equipment, amount in charge.parts:
            rows.append([short_year(charge.year), charge.event_pk or '', event, charge.item if seen else HIDDEN_CHARGE,
                         charge.kind.name if charge.kind else '', str(equipment or ''), amount, charge.day,
                         SOURCES.get(charge.source, charge.source)])
    return Data(book, 'Charges', ['FY', 'Event ID', 'Event', 'Charge', 'What it was for', 'Equipment type', 'Amount $',
                                  'Date', 'Kind of charge'],
                rows, widths={'Event': 36, 'Charge': 40, 'What it was for': 24, 'Equipment type': 24, 'Kind of charge': 22})


def _services_sheet(book, work):
    """A row for each service and extra an event booked: what it came to after its share of the event's discounts and
    fees (Value), and its price before them."""
    return Data(book, 'Services', ['FY', 'Event ID', 'Service', 'Booked', 'How many', 'Value $', 'Date', 'Service or extra',
                                   'Price before discounts and fees $', 'SGA-funded'], [
        [short_year(fiscal_year_for(item.day)), item.event.pk, line.category_name,
         line.item.name if line.kind == line.EXTRA else line.item.longname, line.quantity, line.net, item.day,
         'Extra' if line.kind == line.EXTRA else 'Service', line.amount, 'Yes' if item.is_sga_funded else 'No']
        for item in work for line in item.lines], widths={'Service': 20, 'Booked': 36})


def _clients_sheet(book, clients, groups, work, ask, labels):
    """A row for each client, with a type to change. The summaries match a type word for word, so it is picked and not
    typed. After it, the fiscal year of the client's first event on file, and its events and their service value each
    year, as the Clients by year report has them: only the events the reader may see."""
    first, counts, values = first_years(ask), defaultdict(Counter), defaultdict(Counter)
    for item in work:
        if item.client is not None and item.client.pk in clients and ask.may_see(item.event.pk):
            year = short_year(fiscal_year_for(item.day))
            counts[item.client.pk][year] += 1
            values[item.client.pk][year] += item.value + item.rental_fee
    rows = [[name, group, short_year(first[pk]) if pk in first else '', *(counts[pk][label] for label in labels),
             *(values[pk].get(label, ZERO) for label in labels)]
            for pk, (name, group) in sorted(clients.items(), key=lambda found: found[1])]
    sheet = Data(book, 'Clients', ['Client', 'Client type', 'First fiscal year on file',
                                   *('Events %s' % label for label in labels),
                                   *('Service value with rental fee %s $' % label for label in labels)], rows,
                 widths={'Client': 36, 'Client type': 24}, editable=('Client type',))
    pick = DataValidation(type='list', formula1=_quoted(','.join(groups)), allow_blank=False, showErrorMessage=True,
                          errorTitle='Client type', error='Pick one of the types in the list.')
    pick.add('B2:B%d' % sheet.last)
    sheet.sheet.add_data_validation(pick)


def _crew_sheet(book, crew, worked, term_of):
    """A row for each department's hours on each event: how many people, their hours, and what the hours are worth at
    the value of a volunteer's hour on that day (nothing while none is typed in). Somebody who worked in two departments
    is one of the people in each, so People doesn't add up across them: Events has how many worked an event."""
    people, hours, worth, days = defaultdict(set), Counter(), Counter(), {}
    for row in worked:
        key = (row.event, row.department)
        people[key].add(row.person)
        hours[key] += row.hours
        worth[key] += crew.worth(row) if crew.rates else ZERO
        days[row.event] = row.day
    rows = []
    for event, department in sorted(hours, key=lambda key: (days[key[0]], key)):
        day, term = days[event], term_of(days[event])
        rows.append([short_year(fiscal_year_for(day)), event, day, term.code if term is not None else '', department,
                     len(people[event, department]), float(hours[event, department]), worth[event, department]])
    return Data(book, 'Crew hours', ['FY', 'Event ID', 'Date', 'Term', 'Department', 'People', 'Hours', 'Worth $'], rows,
                widths={'Department': 22})


def _booked_sheet(book, coming, ask):
    """A row for each confirmed event still to come, as Overview's *Booked*. They are bookings and not work done, so no
    summary counts them."""
    rows = []
    for item in sorted(coming, key=lambda item: item.day):
        seen, event = ask.may_see(item.event.pk), item.event
        place = event.location.building.name if event.location is not None and event.location.building is not None else ''
        rows.append([short_year(fiscal_year_for(item.day)), event.pk, event.event_name if seen else HIDDEN, item.day,
                     (item.client.name if item.client is not None else charts.NO_CLIENT) if seen else '',
                     charts.client_group(item), 'Yes' if item.is_sga_funded else 'No', item.value + item.rental_fee,
                     event.kind.name, place, PROJECTION if event.is_film else PRODUCTION])
    return Data(book, 'Booked', ['FY', 'Event ID', 'Event', 'Date', 'Client', 'Client type', 'SGA-funded', VALUE, 'Kind',
                                 'Building', 'Partition'], rows,
                widths={'Event': 40, 'Client': 32, 'Client type': 22, 'Building': 24})


def _counts_sheets(book, crew, ask):
    """What the Crew tab counts that isn't an event's: members in each group on each day they were counted, people in
    each training session and projectionist levels passed, and the milestones marked on the charts."""
    def in_years(day):
        return ask.first_day <= day <= ask.today
    groups = dict(MemberCount.ROLES)
    Data(book, 'Members', ['FY', 'Date', 'Group', 'People'], [
        [short_year(fiscal_year_for(count.day)), count.day, groups.get(getattr(count.role, 'value', count.role), str(count.role)),
         count.people] for count in crew.members if in_years(count.day)], widths={'Group': 22})
    sessions = {}
    for session, day, name, revoked in crew.trainees:
        if day is not None and in_years(day):
            found = sessions.setdefault(session, [day, name or '', 0, 0])
            found[2] += 1
            found[3] += revoked is not None
    passed = Counter((day, name) for day, name, _ in crew.trained if in_years(day))
    rows = ([[day, 'Training session', name, people, revoked] for day, name, people, revoked in sessions.values()]
            + [[day, 'Projectionist level passed', name, people, 0] for (day, name), people in passed.items()])
    Data(book, 'Training', ['FY', 'Date', 'What', 'Name', 'People', 'Revoked since'], [
        [short_year(fiscal_year_for(row[0])), *row] for row in sorted(rows, key=lambda row: (row[0], row[1], row[2]))],
        widths={'What': 28, 'Name': 32})
    Data(book, 'Milestones', ['Date', 'Milestone'], [[milestone.day, milestone.label] for milestone in Milestone.objects.all()
                                                     if in_years(milestone.day)], widths={'Milestone': 40})


def _summary(sheet, events, charges, services, groups, labels, heads, work):
    """The Summary sheet: formulas over the rest, a column for each year."""
    funded, not_funded = {'SGA-funded': 'Yes'}, {'SGA-funded': 'No'}
    sheet.heading('Events', heads)
    sheet.row('Events held', [events.count(FY=label) for label in labels], money=False)
    sheet.row('SGA-funded', [events.count(FY=label, **funded) for label in labels], money=False)
    sheet.row('Not SGA-funded', [events.count(FY=label, **not_funded) for label in labels], money=False)
    for side in (PRODUCTION, PROJECTION):
        sheet.row(side, [events.count(FY=label, Partition=side) for label in labels], money=False)
    sheet.row('Crew-hours', [events.add_up('Crew-hours', FY=label) for label in labels], money=False)
    sheet.heading('Money', heads)
    for words, header in (('Service value with rental fee', VALUE), ("LNL's rental fee, which is in it", 'Rental fee $'),
                          ('Service value without rental fee', MORE[0]), ('One-off charges', 'One-off charges $'),
                          ('Sub-rentals at cost', 'Sub-rentals at cost $'), ('LNL gear rented out', 'LNL gear rented out $'),
                          ('Full price', 'Full price $'), ('Charged', 'Charged $'), ('Not charged', 'Not charged $'),
                          ('Billed', 'Billed $')):
        sheet.row(words, [events.add_up(header, FY=label) for label in labels])
    sheet.heading('Service value with rental fee, SGA-funded and not', heads)
    sheet.row('SGA-funded', [events.add_up(VALUE, FY=label, **funded) for label in labels])
    sheet.row('Not SGA-funded', [events.add_up(VALUE, FY=label, **not_funded) for label in labels])
    sheet.heading('Events by client type', heads)
    for group in groups:
        sheet.row(group, [events.count(FY=label, Client_type=group) for label in labels], money=False)
    sheet.heading('Service value with rental fee, by client type', heads)
    for group in groups:
        sheet.row(group, [events.add_up(VALUE, FY=label, Client_type=group) for label in labels])
    sheet.heading('Service value with rental fee, by service', heads)
    for name in activity.category_names():
        sheet.row(name, [services.add_up('Value $', FY=label, Service=name) for label in labels])
    # The fee belongs to no service, so it is a line of its own and the services add up to the figure above.
    sheet.row(charts.RENTAL_FEE, [events.add_up('Rental fee $', FY=label) for label in labels])
    for words, header, names in (('Events by kind', 'Kind', sorted({item.event.kind.name for item in work})),
                                 ('Events by building', 'Building', sorted({
                                     item.event.location.building.name for item in work
                                     if item.event.location is not None and item.event.location.building is not None}))):
        sheet.heading(words, heads)
        for name in names:
            sheet.row(name, [events.count(FY=label, **{header: name}) for label in labels], money=False)
    sheet.heading('Charges by what they were for', heads)
    for kind in ChargeKind.objects.all():
        sheet.row(kind.name, [charges.add_up('Amount $', FY=label, What_it_was_for=kind.name) for label in labels])


def _buy_or_rent(sheet, charges, labels, heads, whole):
    """What each type costs to hire, by year, and when buying it would pay off, by the prices in the yellow cells."""
    hired = ChargeKind.objects.filter(purpose=ChargeKind.Purpose.HIRED).first()
    types = list(EquipmentType.objects.all())
    sheet.heading('Sub-rentals', heads)
    first = sheet.at
    for equipment in types:
        sheet.row(equipment.name, [charges.add_up('Amount $', FY=label, What_it_was_for=hired.name if hired else '',
                                                  Equipment_type=equipment.name) for label in labels])
    sheet.heading('Buy or rent', ['Sub-rentals a year', 'Price to buy', 'Upkeep a year', 'Percent replaced', 'Saved a year',
                                  'Years to pay off'])
    cells = [get_column_letter(column) for column, is_whole in enumerate(whole, 2) if is_whole]
    for offset, equipment in enumerate(types):
        if equipment.purpose:
            continue
        at, hired_at = sheet.at, first + offset
        yearly = (Formula('=(%s)/%d' % ('+'.join('%s%d' % (cell, hired_at) for cell in cells), len(cells)))
                  if cells else ZERO)
        # B to G: hired a year, price, upkeep, percent replaced, saved a year, years to pay off.
        sheet.row(equipment.name, [yearly, equipment.purchase_price, equipment.yearly_upkeep, equipment.replace_percent,
                                   Formula('=B%d*E%d/100-D%d' % (at, at, at)),
                                   Formula('=IF(AND(C%d>0,F%d>0),C%d/F%d,"")' % (at, at, at, at))], editable=(1, 2, 3))
        sheet.sheet.cell(at, 5).number_format, sheet.sheet.cell(at, 7).number_format = '0', '0.0'


def _read_me(sheet, ask):
    sheet.column_dimensions['A'].width = 110
    for number, words in enumerate((
            'Lens and Lights: %s' % charts.span(ask.years),
            'Events, Charges, Services, Clients, Crew hours, Booked, Members, Training and Milestones are what the site worked '
            'out, a row for each. Summary and Buy or rent are formulas over them.',
            'On Events, crew-hours are the hours typed in for the event, counted as the Crew tab counts them, and days of '
            'notice how many whole days before it started it was put in the database. Billed is the latest bill for the '
            'event, or its share of a multi-bill, and empty with none. People who worked, Crew chiefs and CC reports written '
            'are counts: nobody is named in this file.',
            'Crew hours has a row for each department on each event. Somebody who worked in two departments is one of the '
            'people in each. Worth is the hours at the value of a volunteer hour typed in the admin, and $0 with none typed.',
            'Crew hours also has the hours on an event called off after people worked, as the Crew tab counts them. Events '
            'lists only events held, so the two can differ by those hours.',
            'Booked has the confirmed events still to come. They are not work done, so no summary counts them.',
            'Members has how many people each group had on each day they were counted, Training the people in each training '
            'session and each projectionist level passed, and Milestones the days marked on the charts.',
            "On Clients, the events and service value each year are a client's events that you can see, as the Clients by "
            'year report has them. They are figures and not formulas.',
            "Change a client's type on Clients, or a price, upkeep or percent in a yellow cell on Buy or rent, and the rest "
            'follows. An event with a client type of its own keeps it. Nothing goes back to the site.',
            charts.COUNTED_NOTE,
            charts.SERVICE_VALUE_NOTE,
            "Service value has LNL's rental fee in it here, as every page of the site opens: a percentage of what an "
            "event's sub-rentals cost. The fee is also in a column of its own on Events, so take it away for service value "
            'without it.',
            'Full price is service value with the rental fee, one-off charges, sub-rentals at cost and LNL gear rented out. '
            'Charged is what the client is charged: for an SGA-funded event, only one-off charges and sub-rentals. Not '
            'charged is the full price less that.',
            "Charges has everything that is not a service or an extra. LNL's fee on one event's sub-rentals is not on it: it "
            "is on Events. The fee on a multi-bill's sub-rentals is.",
            'Buy or rent averages the whole fiscal years. Saved a year is the renting a purchase would replace, less the '
            'upkeep of owning it.',
            "An event you can't see on the site is here without its name or its charges' names, so the totals hold."), 1):
        cell = sheet.cell(number, 1, words)
        cell.font, cell.alignment = Font(bold=number == 1, **FACE), Alignment(wrap_text=True, vertical='top')
