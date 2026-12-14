"""
The whole analysis as an Excel workbook, for the Treasurer to keep and try things in.

The data sheets (Events, Charges, Services, Extras, Clients) hold values, row for row the facts the pages read
(:mod:`analytics.facts`). The summary sheets (Trends, Rentals & ROI) are formulas over them, using only ``SUMIFS``,
``COUNTIFS``, ``INDEX`` and ``MATCH`` so any Excel or LibreOffice opens them: change a client's type on the Clients
sheet, or a purchase price in a yellow cell, and the summaries follow. Nothing is worked out again here: every value
comes from the facts, and every total is a formula.

Styling follows the prototype the Treasurer reviewed: Arial, money as ``$#,##0;($#,##0);"-"``, cells meant to be
edited yellow with blue text, and a Read me sheet with the definitions.
"""
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from analytics.facts import splits_by_type
from analytics.metrics import NOT_CLASSIFIED, _categories, _type_order, type_name
from analytics.models import ChargeKind, EquipmentType
from finance.activity import Line
from finance.models import (TYPE_FROM_CLIENT_FUND, TYPE_FROM_HAND, TYPE_FROM_LOADED, TYPE_FROM_NOTHING,
                            TYPE_SOURCE_WORDS, org_client_type)
from finance.reports import _short

FONT = 'Arial'
HEAD = Font(name=FONT, bold=True, color='FFFFFF')
HEAD_FILL = PatternFill('solid', fgColor='1F3864')
SUB_FILL = PatternFill('solid', fgColor='D9E1F2')
EDIT_FILL = PatternFill('solid', fgColor='FFF2CC')
BODY, BOLD, BLUE = Font(name=FONT), Font(name=FONT, bold=True), Font(name=FONT, color='0000FF')
MONEY = '$#,##0;($#,##0);"-"'
MONEY_CENTS = '$#,##0.00;($#,##0.00);"-"'
PERCENT = '0%;(0%);"-"'
DATE = 'yyyy-mm-dd'


class Book(object):
    """A workbook being built, which remembers each data sheet's columns so formulas can name their ranges."""

    def __init__(self):
        self.wb = Workbook()
        self.wb.remove(self.wb.active)
        self.columns = {}

    def data(self, title, headers, rows, money=(), dates=(), editable=(), widths=None):
        ws = self.wb.create_sheet(title)
        self.columns[title] = (headers, len(rows) + 1)
        ws.append(headers)
        for row in rows:
            ws.append(row)
        for cell in ws[1]:
            cell.font, cell.fill = HEAD, HEAD_FILL
            cell.alignment = Alignment(wrap_text=True, vertical='center')
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                header = headers[cell.column - 1]
                cell.font = BLUE if header in editable else BODY
                if header in editable:
                    cell.fill = EDIT_FILL
                if header in money:
                    cell.number_format = MONEY_CENTS
                elif header in dates:
                    cell.number_format = DATE
        for index, header in enumerate(headers, 1):
            ws.column_dimensions[get_column_letter(index)].width = (widths or {}).get(header, 14)
        ws.freeze_panes = 'B2'
        if rows:
            table = Table(displayName=title.replace(' ', '').replace('&', ''),
                          ref='A1:%s%d' % (get_column_letter(len(headers)), len(rows) + 1))
            table.tableStyleInfo = TableStyleInfo(name='TableStyleLight9', showRowStripes=True)
            ws.add_table(table)
        return ws

    def col(self, title, header):
        """The range of a data sheet's column, for a formula: ``Events!$C$2:$C$120``."""
        headers, last = self.columns[title]
        letter = get_column_letter(headers.index(header) + 1)
        sheet = "'%s'" % title if ' ' in title or '&' in title else title
        return '%s!$%s$2:$%s$%d' % (sheet, letter, letter, max(last, 2))


class Summary(object):
    """A summary sheet written a row at a time."""

    def __init__(self, ws):
        self.ws = ws
        self.r = 1
        ws.column_dimensions['A'].width = 34

    def title(self, words):
        cell = self.ws.cell(self.r, 1, words)
        cell.font = Font(name=FONT, bold=True, size=13)
        self.r += 2

    def heading(self, words, labels):
        cell = self.ws.cell(self.r, 1, words)
        cell.font, cell.fill = BOLD, SUB_FILL
        for index, label in enumerate(labels, 2):
            head = self.ws.cell(self.r, index, label)
            head.font, head.fill = BOLD, SUB_FILL
            self.ws.column_dimensions[get_column_letter(index)].width = 15
        self.r += 1

    def row(self, label, cells, number_format=None, editable=()):
        self.ws.cell(self.r, 1, label).font = BODY
        for index, value in enumerate(cells, 2):
            cell = self.ws.cell(self.r, index, value)
            cell.font = BLUE if index - 2 in editable else BODY
            if index - 2 in editable:
                cell.fill = EDIT_FILL
            if number_format:
                cell.number_format = number_format
        self.r += 1
        return self.r - 1

    def gap(self):
        self.r += 1


def _q(text):
    return '"%s"' % str(text).replace('"', '""')


HIDDEN = 'A hidden event'


def build(facts, lines, options):
    """The workbook for these facts and options, as bytes. An event not in ``options.visible`` keeps its row, so every
    total holds, but not its name."""
    book = Book()
    years = options.years
    labels = [_short(year) for year in years]
    trends = Summary(book.wb.create_sheet('Trends'))
    rentals = Summary(book.wb.create_sheet('Rentals & ROI'))
    readme = book.wb.create_sheet('Read me')

    wanted_years = set(years)
    shown = [fact for fact in facts if fact.fiscal_year in wanted_years]
    names = _type_order(shown)
    counts_word = {True: 'Yes', False: 'No'}

    def named(fact):
        return fact.name if options.visible is None or fact.pk in options.visible else HIDDEN

    def counts(fact):
        return fact.counts and (options.include_not_confirmed or fact.stage != 'not-confirmed') and \
            (options.include_lnl_own or fact.group != 'internal')

    book.data('Clients', ['Client', 'Workday fund on file', 'Type', 'Where it came from'], _client_rows(shown),
              editable={'Type'}, widths={'Client': 36, 'Type': 22, 'Where it came from': 26})
    clients_type, clients_name = book.col('Clients', 'Type'), book.col('Clients', 'Client')
    type_of = '=IFERROR(INDEX(%s,MATCH(%%s,%s,0)),%s)' % (clients_type, clients_name, _q(NOT_CLASSIFIED))

    event_headers = ['FY', 'Event ID', 'Event', 'Start', 'Half', 'Days into FY', 'Stage', 'Counts', 'Why not', 'Client',
                     'Client type', 'SGA-funded', 'Full price $', 'Charged $', 'Pass-through $', 'Service value $',
                     'Billing status']
    event_rows = []
    for index, fact in enumerate(shown, 2):
        client = fact.client.name if fact.client is not None else ''
        # A type that comes from the client follows the Clients sheet; one from the event itself (a type set on it, its
        # own fund, or LNL's own) is a value.
        from_client = fact.client_type.source in (TYPE_FROM_HAND, TYPE_FROM_LOADED, TYPE_FROM_CLIENT_FUND,
                                                  TYPE_FROM_NOTHING)
        typed = (type_of % ('J%d' % index)) if client and from_client else type_name(fact)
        event_rows.append([_short(fact.fiscal_year), fact.pk, named(fact), fact.day, fact.half, fact.day_of_year,
                           fact.stage.replace('-', ' '), counts_word[counts(fact)], fact.why_not, client, typed,
                           counts_word[fact.sga_funded], fact.full_price, fact.charged, fact.pass_through, fact.value,
                           fact.billing_status])
    book.data('Events', event_headers, event_rows, money={h for h in event_headers if h.endswith('$')},
              dates={'Start'}, widths={'Event': 40, 'Client': 30, 'Client type': 20, 'Why not': 24})

    charge_headers = ['FY', 'Event ID', 'Event', 'Counts', 'Line', 'Kind', 'Equipment type', 'Vendor', 'Line $',
                      'Amount $', 'Split']
    charge_rows = []
    for line in lines:
        if line.fiscal_year not in wanted_years:
            continue
        fact = line.fact
        parts = splits_by_type(line)
        for kind_type, amount in parts:
            charge_rows.append([_short(line.fiscal_year), fact.pk if fact else '', named(fact) if fact else line.event_name,
                                counts_word[bool(fact) and counts(fact)], line.item,
                                line.kind.name if line.kind else '', kind_type.name if kind_type else '',
                                line.vendor.name if line.vendor else '', line.amount, amount,
                                'Yes' if len(parts) > 1 else ''])
    book.data('Charges', charge_headers, charge_rows, money={'Line $', 'Amount $'},
              widths={'Event': 36, 'Line': 40, 'Kind': 26, 'Equipment type': 24, 'Vendor': 20})

    service_rows, extra_rows = [], []
    for fact in shown:
        for line in fact.lines:
            if line.kind == Line.EXTRA:
                extra_rows.append([_short(fact.fiscal_year), fact.pk, counts_word[counts(fact)], line.item.name,
                                   line.category_name, line.quantity, line.amount])
            service_rows.append([_short(fact.fiscal_year), fact.pk, counts_word[counts(fact)], line.category_name,
                                 str(line.item.longname if line.kind == Line.SERVICE else line.item.name), line.net])
    book.data('Services', ['FY', 'Event ID', 'Counts', 'Category', 'Service or extra', 'Value $'], service_rows,
              money={'Value $'}, widths={'Service or extra': 36})
    book.data('Extras', ['FY', 'Event ID', 'Counts', 'Extra', 'Category', 'How many', 'At list price $'], extra_rows,
              money={'At list price $'}, widths={'Extra': 36})

    _write_trends(trends, book, labels, names)
    _write_rentals(rentals, book, labels, options)
    _write_readme(readme, options)
    out = io.BytesIO()
    book.wb.save(out)
    return out.getvalue()


def _client_rows(facts):
    seen, rows = set(), []
    for fact in facts:
        org = fact.client
        if org is None or org.pk in seen:
            continue
        seen.add(org.pk)
        answer = org_client_type(org)
        rows.append([org.name, org.workday_fund or '', answer.type.name if answer.type is not None else NOT_CLASSIFIED,
                     TYPE_SOURCE_WORDS[answer.source]])
    return sorted(rows)


def countifs(*pairs):
    """``=COUNTIFS(range, value, ...)`` from ``(range, value)`` pairs; a value is quoted unless it is a cell."""
    return '=COUNTIFS(%s)' % ','.join('%s,%s' % (where, what) for where, what in pairs)


def sumifs(total, *pairs):
    return '=SUMIFS(%s,%s)' % (total, ','.join('%s,%s' % (where, what) for where, what in pairs))


def _write_trends(sheet, book, labels, names):
    events = lambda header: book.col('Events', header)  # noqa: E731
    counted = (events('Counts'), '"Yes"')

    def year(label):
        return (events('FY'), _q(label))

    sheet.title('Trends: every figure is a formula over the Events sheet')
    sheet.heading('Counted events', labels)
    sheet.row('Events', [countifs(year(label), counted) for label in labels])
    for word in ('held', 'booked'):
        sheet.row(word.capitalize(), [countifs(year(label), counted, (events('Stage'), _q(word))) for label in labels])
    sheet.row('SGA-funded', [countifs(year(label), counted, (events('SGA-funded'), '"Yes"')) for label in labels])
    sheet.gap()
    sheet.heading('Money', labels)
    rows = {}
    for words, header in (('Full price', 'Full price $'), ('Charged to clients', 'Charged $'),
                          ('Pass-through', 'Pass-through $'), ('Service value', 'Service value $')):
        rows[header] = sheet.row(words, [sumifs(events(header), year(label), counted) for label in labels], MONEY)
    sheet.row('Covered by SGA', ['=%s%d-%s%d' % (get_column_letter(i), rows['Full price $'], get_column_letter(i),
                                                 rows['Charged $']) for i in range(2, len(labels) + 2)], MONEY)
    sheet.gap()
    sheet.heading('Events by client type', labels)
    for name in names:
        sheet.row(name, [countifs(year(label), counted, (events('Client type'), _q(name))) for label in labels])
    sheet.gap()
    sheet.heading('Full price by client type', labels)
    for name in names:
        sheet.row(name, [sumifs(events('Full price $'), year(label), counted, (events('Client type'), _q(name)))
                         for label in labels], MONEY)
    sheet.gap()
    sheet.heading('Service value by category', labels)
    services = lambda header: book.col('Services', header)  # noqa: E731
    for category in _categories():
        sheet.row(category, [sumifs(services('Value $'), (services('FY'), _q(label)), (services('Counts'), '"Yes"'),
                                    (services('Category'), _q(category))) for label in labels], MONEY)
    sheet.gap()
    sheet.heading('Fall and spring events', labels)
    for half in ('Fall', 'Spring'):
        sheet.row(half, [countifs(year(label), counted, (events('Half'), _q(half))) for label in labels])


def _write_rentals(sheet, book, labels, options):
    fy, counts, kind = book.col('Charges', 'FY'), book.col('Charges', 'Counts'), book.col('Charges', 'Kind')
    kind_type, amount = book.col('Charges', 'Equipment type'), book.col('Charges', 'Amount $')
    rented = ChargeKind.objects.filter(purpose=ChargeKind.RENTED_IN).first()
    rented_name = rented.name if rented else ''
    sheet.title('Rentals and buy or rent: every figure is a formula over the Charges sheet')
    sheet.heading('Hired in, by equipment type', labels)
    types = list(EquipmentType.objects.filter(active=True))
    first_row = sheet.r
    for row_type in types:
        sheet.row(row_type.name, ['=SUMIFS(%s,%s,%s,%s,"Yes",%s,%s,%s,%s)' % (
            amount, fy, _q(label), counts, kind, _q(rented_name), kind_type, _q(row_type.name)) for label in labels],
            MONEY)
    sheet.gap()
    sheet.heading('Charge lines, by kind', labels)
    for row_kind in ChargeKind.objects.all():
        sheet.row(row_kind.name, ['=SUMIFS(%s,%s,%s,%s,"Yes",%s,%s)' % (amount, fy, _q(label), counts, kind,
                                                                        _q(row_kind.name)) for label in labels],
                  MONEY)
    sheet.gap()
    complete = [index for index, year in enumerate(options.years) if options.complete(year)]
    sheet.heading('Buy or rent (yellow cells are yours to change)',
                  ['Hired a year', 'Purchase price', 'Upkeep a year', 'Share replaced', 'Gain a year',
                   'Payback (years)', 'Five-year return'])
    for offset, row_type in enumerate(types):
        source_row = first_row + offset
        if complete:
            cells = ','.join('%s%d' % (get_column_letter(2 + index), source_row) for index in complete)
            average = '=SUM(%s)/%d' % (cells, len(complete))
        else:
            average = 0
        r = sheet.r
        sheet.row(row_type.name, [average, row_type.purchase_price or 0, row_type.yearly_upkeep or 0,
                                  float(row_type.replace_share),
                                  '=B%d*E%d-D%d' % (r, r, r), '=IF(F%d>0,C%d/F%d,"-")' % (r, r, r),
                                  '=F%d*5-C%d' % (r, r)], MONEY, editable=(1, 2, 3))
        sheet.ws.cell(r, 5).number_format = PERCENT
        sheet.ws.cell(r, 7).number_format = '0.0'


def _write_readme(ws, options):
    ws.column_dimensions['A'].width = 110
    lines = [
        'Lens and Lights: event analytics, %s%s' % (options.period, ', only %s' % options.scope if options.scope
                                                     else ''),
        '',
        'Events, Charges, Services, Extras and Clients are data: one row per event, charge line (one per split of a '
        'mixed package), service or extra line, and client. Trends and Rentals & ROI are formulas over them.',
        'Change a client\'s type on the Clients sheet, or a purchase price, upkeep or share in a yellow cell, and the '
        'summaries follow. Changes here don\'t go back to lnldb.',
        '',
        'An event counts when its kind counts in stats, it wasn\'t called off, and nobody left it out. '
        + ('Events not confirmed yet are counted.' if options.include_not_confirmed else
           'Held and booked events count; events not confirmed yet don\'t.'),
        'Full price is what the events app prices an event at before the SGA-funded rule, at its frozen prices once it '
        'was quoted or billed. Charged is what the client is charged. Covered by SGA is the difference.',
        'Pass-through is money passed on at cost: hired gear, its transport and film rights. Service value is each '
        'service and extra after its share of discounts and fees.',
        'A client\'s type is the one set on it in lnldb, or else its Workday fund decides (810 is a student '
        'organization, any other fund a department). An event with a type set on it counts as that instead, and its '
        'Client type cell is a value rather than a lookup on the Clients sheet.',
        'A multi-bill\'s own charges count once, in the year of the bill\'s earliest event.'
        + (' Only %s events are in this workbook, and a multi-bill\'s own charges only when its earliest event is one '
           'of them.' % options.scope if options.scope else ''),
        'Buy or rent uses the complete fiscal years in range: average yearly hire, times the share a purchase would '
        'replace, less upkeep, is the yearly gain. Payback is the price over that gain.',
    ]
    for index, text in enumerate(lines, 1):
        cell = ws.cell(index, 1, text)
        cell.font = Font(name=FONT, bold=index == 1, size=13 if index == 1 else 10)
        cell.alignment = Alignment(wrap_text=True)
