"""The yearly workbook: every event, charge, service and client of the last few years, and summaries of them, as an Excel
file for the Treasurer to keep and try things in.

The data sheets hold what the site worked out, a row for each thing. The summaries (Summary, Buy or rent) are formulas over
them, with nothing newer than ``SUMIFS`` and ``COUNTIFS`` so any spreadsheet opens them: change a client's type on Clients
or a price in a yellow cell, and they follow. Nothing goes back to the site.

An event the reader can't see keeps its row, so every total holds, without its name, its client's or what was typed on its charges.
"""
import io
from collections import Counter
from copy import copy

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties

from events import terms
from finance import activity
from finance.models import ZERO, fiscal_year_for
from finance.reports import short_year

from . import charts
from .charges import for_page
from .crew import hours_on
from .models import ChargeKind, EquipmentType
from .timing import days_ahead

HIDDEN, HIDDEN_CHARGE = 'Hidden event', 'Hidden charge'
MULTI_BILL = 'Multi-bill'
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
        elif header == 'Date':
            cell.number_format = DATE
        if header in ('Event ID', 'Date'):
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
    work = activity.load_work(ask.first_day, ask.today, ask.today, billed=False, related=('kind', 'location__building'))
    charts.find_visible(ask, work)
    book = Workbook()
    book.remove(book.active)
    summary, buying, readme = Sums(book, 'Summary'), Sums(book, 'Buy or rent'), book.create_sheet('Read me')

    clients = _clients(work, ask)
    events = _events_sheet(book, work, clients, ask)
    charged = _charges_sheet(book, for_page(ask), ask)
    services = _services_sheet(book, work)
    groups = list(dict.fromkeys([*charts.CLIENT_GROUPS.values(), charts.OUTSIDE]))
    _clients_sheet(book, clients, groups)

    labels = [short_year(year) for year in ask.years]
    heads = charts.year_labels(ask, ' to date')
    _summary(summary, events, charged, services, groups, labels, heads)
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


def _events_sheet(book, work, clients, ask):
    """A row for each event. Its client's type is looked up on Clients, so changing it there changes it here. An event that
    counts as something else for a reason of its own has the answer typed on its row."""
    last = len(clients) + 1
    hours = hours_on(work)
    rows, term_of = [], terms.finder()
    for number, item in enumerate(work, 2):
        seen, group = ask.may_see(item.event.pk), charts.client_group(item)
        name = item.client.name if item.client is not None else charts.NO_CLIENT
        if seen and item.client is not None and clients[item.client.pk][1] == group:
            # MATCH reads ~, * and ? in a name as wildcards unless each has a ~ before it
            exact = 'SUBSTITUTE(SUBSTITUTE(SUBSTITUTE($E%d,"~","~~"),"*","~*"),"?","~?")' % number
            group = Formula("=INDEX('Clients'!$B$2:$B$%d,MATCH(%s,'Clients'!$A$2:$A$%d,0))" % (last, exact, last))
        rows.append([short_year(fiscal_year_for(item.day)), item.event.pk, item.event.event_name if seen else HIDDEN,
                     item.day, name if seen else '', group, 'Yes' if item.is_sga_funded else 'No', item.value,
                     item.rental_fee, item.full_price, item.charged, *_about(item, hours, term_of(item.day))])
    # The formula above finds the client's name in column E, so new columns go at the end.
    return Data(book, 'Events', ['FY', 'Event ID', 'Event', 'Date', 'Client', 'Client type', 'SGA-funded',
                                 'Service value $', 'Rental fee $', 'Full price $', 'Charged $', 'Term', 'Kind',
                                 'Building', 'Crew-hours', 'Days of notice'], rows,
                widths={'Event': 40, 'Client': 32, 'Client type': 22, 'Building': 24})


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
                         charge.kind.name if charge.kind else '', str(equipment or ''), amount])
    return Data(book, 'Charges', ['FY', 'Event ID', 'Event', 'Charge', 'What it was for', 'Equipment type', 'Amount $'],
                rows, widths={'Event': 36, 'Charge': 40, 'What it was for': 24, 'Equipment type': 24})


def _services_sheet(book, work):
    """A row for each service and extra an event booked."""
    return Data(book, 'Services', ['FY', 'Event ID', 'Service', 'Booked', 'How many', 'Value $'], [
        [short_year(fiscal_year_for(item.day)), item.event.pk, line.category_name,
         line.item.name if line.kind == line.EXTRA else line.item.longname, line.quantity, line.net]
        for item in work for line in item.lines], widths={'Service': 20, 'Booked': 36})


def _clients_sheet(book, clients, groups):
    """A row for each client, with a type to change. The summaries match a type word for word, so it is picked and not
    typed."""
    sheet = Data(book, 'Clients', ['Client', 'Client type'], sorted(clients.values()),
                 widths={'Client': 36, 'Client type': 24}, editable=('Client type',))
    pick = DataValidation(type='list', formula1=_quoted(','.join(groups)), allow_blank=False, showErrorMessage=True,
                          errorTitle='Client type', error='Pick one of the types in the list.')
    pick.add('B2:B%d' % sheet.last)
    sheet.sheet.add_data_validation(pick)


def _summary(sheet, events, charges, services, groups, labels, heads):
    """The Summary sheet: formulas over the rest, a column for each year."""
    sheet.heading('Events', heads)
    sheet.row('Events held', [events.count(FY=label) for label in labels], money=False)
    sheet.row('SGA-funded', [events.count(FY=label, **{'SGA-funded': 'Yes'}) for label in labels], money=False)
    sheet.heading('Money', heads)
    for words, header in (('Service value', 'Service value $'), ("LNL's rental fee", 'Rental fee $'),
                          ('Full price', 'Full price $'), ('Charged', 'Charged $')):
        sheet.row(words, [events.add_up(header, FY=label) for label in labels])
    sheet.heading('Events by client type', heads)
    for group in groups:
        sheet.row(group, [events.count(FY=label, Client_type=group) for label in labels], money=False)
    sheet.heading('Service value by client type', heads)
    for group in groups:
        sheet.row(group, [events.add_up('Service value $', FY=label, Client_type=group) for label in labels])
    sheet.heading('Service value by service', heads)
    for name in activity.category_names():
        sheet.row(name, [services.add_up('Value $', FY=label, Service=name) for label in labels])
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
            'Events, Charges, Services and Clients are what the site worked out, a row for each. Summary and Buy or rent are '
            'formulas over them.',
            'On Events, crew-hours are the hours typed in for the event, counted as the Crew tab counts them, and days of '
            'notice how many whole days before it started it was put in the database.',
            "Change a client's type on Clients, or a price, upkeep or percent in a yellow cell on Buy or rent, and the rest "
            'follows. An event with a client type of its own keeps it. Nothing goes back to the site.',
            charts.COUNTED_NOTE,
            charts.SERVICE_VALUE_NOTE,
            'Full price is service value, with one-off charges, sub-rentals, the fee on them and gear rented out. Charged is '
            'what the client is charged: for an SGA-funded event, only one-off charges and sub-rentals.',
            "Charges has everything that is not a service or an extra. LNL's fee on one event's sub-rentals is not on it: it "
            "is on Events. The fee on a multi-bill's sub-rentals is.",
            'Buy or rent averages the whole fiscal years. Saved a year is the renting a purchase would replace, less the '
            'upkeep of owning it.',
            "An event you can't see on the site is here without its name or its charges' names, so the totals hold."), 1):
        cell = sheet.cell(number, 1, words)
        cell.font, cell.alignment = Font(bold=number == 1, **FACE), Alignment(wrap_text=True, vertical='top')
