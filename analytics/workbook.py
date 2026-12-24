"""The yearly workbook: every event, charge, service and client of the last few years, and summaries of them, as an Excel
file for the Treasurer to keep and try things in.

The data sheets hold what the site worked out, a row for each thing. The summaries (Summary, Buy or rent) are formulas over
them, with nothing but ``SUMIFS``, ``COUNTIFS``, ``INDEX`` and ``MATCH`` so any spreadsheet opens them: change a client's type
on Clients or a price in a yellow cell, and they follow. Nothing goes back to the site.

An event the reader can't see keeps its row, so every total holds, without its name or its client's.
"""
import io
from collections import Counter
from copy import copy

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties

from finance import activity
from finance.models import ZERO, fiscal_year_bounds, fiscal_year_for
from finance.reports import short_year

from . import charts, gear
from .models import ChargeKind, EquipmentType

HIDDEN = 'Hidden event'
NO_CLIENT = 'No client on file'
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
    cell.value = value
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
                if column in looks:
                    cell._style = copy(looks[column])
                    continue
                header = headers[column - 1]
                if header.endswith('$'):
                    cell.number_format = MONEY
                elif header == 'Date':
                    cell.number_format = DATE
                if header in ('Event ID', 'Date'):
                    cell.alignment = Alignment(horizontal='left')  # clear of the name after it
                if header in editable:
                    cell.fill = EDIT_FILL
                looks[column] = cell._style
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = 'A1:%s%d' % (get_column_letter(len(headers)), self.last)

    def column(self, header):
        letter = get_column_letter(self.headers.index(header) + 1)
        return "'%s'!$%s$2:$%s$%d" % (self.title, letter, letter, self.last)

    def count(self, **where):
        return Formula('=COUNTIFS(%s)' % self._pairs(where))

    def add_up(self, header, **where):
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
        _write(self.sheet.cell(self.at, 1), label)
        for column, value in enumerate(values, 2):
            cell = self.sheet.cell(self.at, column)
            _write(cell, value)
            if money:
                cell.number_format = MONEY
            if column - 2 in editable:
                cell.fill = EDIT_FILL
        self.at += 1
        return self.at - 1


def build(ask, user):
    """The workbook as bytes, for the fiscal years asked for."""
    years = sorted(ask.years)
    work = activity.load_work(fiscal_year_bounds(years[0])[0], ask.today, ask.today, billed=False)
    ask.user = user
    seen = charts.visible(ask, work)
    charges = gear.for_page(ask)
    book = Workbook()
    book.remove(book.active)
    summary, buying = Sums(book, 'Summary'), Sums(book, 'Buy or rent')
    readme = book.create_sheet('Read me')

    def shown(pk):
        return seen is None or pk in seen

    # What a client counts as on its own. An event that counts as something else for a reason of its own has the answer
    # typed on its row, and every other event looks its client up.
    clients = {}
    for item in work:
        if item.client is not None and shown(item.event.pk):
            clients.setdefault(item.client.pk, (item.client, Counter()))[1][charts.client_group(item)] += 1
    names = {pk: (client.name, found.most_common(1)[0][0]) for pk, (client, found) in clients.items()}
    client_sheet_rows = sorted(names.values())
    rows = []
    for number, item in enumerate(work, 2):
        visible = shown(item.event.pk)
        name = item.client.name if item.client is not None else NO_CLIENT
        group = charts.client_group(item)
        looked_up = visible and item.client is not None and names[item.client.pk][1] == group
        rows.append([short_year(fiscal_year_for(item.day)), item.event.pk, item.event.event_name if visible else HIDDEN,
                     item.day, name if visible else '',
                     Formula("=INDEX('Clients'!$B$2:$B$%d,MATCH($E%d,'Clients'!$A$2:$A$%d,0))" % (
                         len(client_sheet_rows) + 1, number, len(client_sheet_rows) + 1)) if looked_up else group,
                     'Yes' if item.is_sga_funded else 'No', item.value, charts.rental_fee_of(item), item.full_price,
                     item.charged])
    events = Data(book, 'Events', ['FY', 'Event ID', 'Event', 'Date', 'Client', 'Client type', 'SGA-funded',
                                   'Service value $', 'Rental fee $', 'Full price $', 'Charged $'], rows,
                  widths={'Event': 40, 'Client': 32, 'Client type': 22})
    charge_rows = [[short_year(charge.year), charge.event_pk or '', charge.event if charge.event_pk is None
                    or shown(charge.event_pk) else HIDDEN, charge.item, charge.kind.name if charge.kind else '',
                    str(equipment or ''), amount] for charge in charges for equipment, amount in charge.parts]
    lines = Data(book, 'Charges', ['FY', 'Event ID', 'Event', 'Charge', 'What it was for', 'Equipment type', 'Amount $'],
                 charge_rows, widths={'Event': 36, 'Charge': 40, 'What it was for': 24, 'Equipment type': 24})
    booked = Data(book, 'Services', ['FY', 'Event ID', 'Service', 'Booked', 'How many', 'Value $'], [
        [short_year(fiscal_year_for(item.day)), item.event.pk, line.category_name,
         line.item.name if line.kind == line.EXTRA else line.item.longname, line.quantity, line.net]
        for item in work for line in item.lines], widths={'Service': 20, 'Booked': 36})
    client_sheet = Data(book, 'Clients', ['Client', 'Client type'], client_sheet_rows,
                        widths={'Client': 36, 'Client type': 24}, editable=('Client type',))

    labels = [short_year(year) for year in years]
    heads = [label + (' to date' if year == ask.fiscal_year else '') for label, year in zip(labels, years)]
    groups = [*dict.fromkeys([charts.CLIENT_GROUPS[key] for key in charts.CLIENT_GROUPS] + [charts.OUTSIDE])]
    # The summaries match a type word for word, so it is picked and not typed.
    pick = DataValidation(type='list', formula1=_quoted(','.join(groups)), allow_blank=False, showErrorMessage=True,
                          errorTitle='Client type', error='Pick one of the types in the list.')
    pick.add('B2:B%d' % client_sheet.last)
    client_sheet.sheet.add_data_validation(pick)
    summary.heading('Events', heads)
    summary.row('Events held', [events.count(FY=label) for label in labels], money=False)
    summary.row('SGA-funded', [events.count(FY=label, **{'SGA-funded': 'Yes'}) for label in labels], money=False)
    summary.heading('Money', heads)
    for words, header in (('Service value', 'Service value $'), ("LNL's rental fee", 'Rental fee $'),
                          ('Full price', 'Full price $'), ('Charged', 'Charged $')):
        summary.row(words, [events.add_up(header, FY=label) for label in labels])
    summary.heading('Events by client type', heads)
    for group in groups:
        summary.row(group, [events.count(FY=label, Client_type=group) for label in labels], money=False)
    summary.heading('Service value by client type', heads)
    for group in groups:
        summary.row(group, [events.add_up('Service value $', FY=label, Client_type=group) for label in labels])
    summary.heading('Service value by service', heads)
    for name in activity.category_names():
        summary.row(name, [booked.add_up('Value $', FY=label, Service=name) for label in labels])
    summary.heading('Charges by what they were for', heads)
    for kind in ChargeKind.objects.all():
        summary.row(kind.name, [lines.add_up('Amount $', FY=label, What_it_was_for=kind.name) for label in labels])
    _buy_or_rent(buying, lines, labels, heads, whole=[year < ask.fiscal_year for year in years])
    _read_me(readme, labels)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _buy_or_rent(sheet, lines, labels, heads, whole):
    """What each type costs to hire, by year, and when buying it would pay off, by the prices in the yellow cells."""
    hired = ChargeKind.objects.filter(purpose=ChargeKind.Purpose.HIRED).first()
    types = list(EquipmentType.objects.all())
    sheet.heading('Gear hired in', heads)
    first = sheet.at
    for equipment in types:
        sheet.row(equipment.name, [lines.add_up('Amount $', FY=label, What_it_was_for=hired.name if hired else '',
                                                Equipment_type=equipment.name) for label in labels])
    sheet.heading('Buy or rent', ['Hired a year', 'Price to buy', 'Upkeep a year', 'Percent replaced', 'Saved a year',
                                  'Years to pay off'])
    cells = [get_column_letter(column) for column, is_whole in enumerate(whole, 2) if is_whole]
    for offset, equipment in enumerate(types):
        if equipment.purpose:
            continue
        at = sheet.at
        yearly = Formula('=(%s)/%d' % ('+'.join('%s%d' % (cell, first + offset) for cell in cells), len(cells))) \
            if cells else ZERO
        sheet.row(equipment.name, [yearly, equipment.purchase_price, equipment.yearly_upkeep, equipment.replace_percent,
                                   Formula('=B%d*E%d/100-D%d' % (at, at, at)),
                                   Formula('=IF(AND(C%d>0,F%d>0),C%d/F%d,"")' % (at, at, at, at))], editable=(1, 2, 3))
        sheet.sheet.cell(at, 5).number_format, sheet.sheet.cell(at, 7).number_format = '0', '0.0'


def _read_me(sheet, labels):
    sheet.column_dimensions['A'].width = 110
    for number, words in enumerate((
            'Lens and Lights: %s to %s' % (labels[0], labels[-1]),
            'Events, Charges, Services and Clients are what the site worked out, a row for each. Summary and Buy or rent are '
            'formulas over them.',
            "Change a client's type on Clients, or a price, upkeep or percent in a yellow cell on Buy or rent, and the rest "
            'follows. Nothing goes back to the site.',
            charts.COUNTED_NOTE,
            charts.SERVICE_VALUE_NOTE,
            'Full price is service value, with one-off charges, gear hired in, the fee on it and gear rented out. Charged is '
            'what the client is charged: for an SGA-funded event, only one-off charges and gear hired in.',
            'Buy or rent averages the whole fiscal years. Saved a year is the hiring a purchase would replace, less the '
            'upkeep of owning it.',
            "An event you can't see on the site is here without its name, so the totals hold."), 1):
        cell = sheet.cell(number, 1, words)
        cell.font, cell.alignment = Font(bold=number == 1, **FACE), Alignment(wrap_text=True, vertical='top')

