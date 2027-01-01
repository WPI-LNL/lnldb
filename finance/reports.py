"""
Reports: the subledger's figures laid out to print, hand over, and open in a
spreadsheet.

Every report here is a pure function returning a :class:`Report`: a title,
the period it covers, a few headline figures, one or more tables, and the
notes a reader needs before trusting them. Nothing here renders or responds:
one template draws every report and :func:`as_csv` writes any of them out, so
a new report is a function and nothing else, and the printed page and the
download cannot disagree about a figure.

The figures come from the same places the rest of the app takes them:
:mod:`finance.balances` for what each fund holds, :mod:`finance.calculators`
for events and what LNL is owed, :mod:`finance.activity` for events' prices,
:mod:`finance.frrf` for a funding
request's purchases and their receipts, which it also makes into the PDF SGA
asks for. The one report that groups
ledger entries itself, :func:`income_and_spending`, does so by the rules the
dashboard uses: income is money in that is not a refund, spending is net of
refunds, and money SGA took back undoes a reimbursement rather than being
spent.

To add a report: write a function here that returns a :class:`Report`, list
it in :data:`REPORTS`, and give it a branch in
:func:`finance.views.reports.report`. A report of what LNL did, whoever paid,
is analytics' (``analytics/reports.py``), which builds its own from
:class:`Report` too.
"""
import csv
import datetime
import io
import re
from collections import OrderedDict, defaultdict

from django.db.models import Q, Sum, prefetch_related_objects
from django.urls import reverse
from django.utils import timezone

from events.models import BaseEvent
from finance import activity, balances, brf, frrf
from finance.billing import STAGES, stage_of
from finance.checks import RULES
from finance.calculators import (percent, billing_receivables, event_pnl_rows,
                                 event_pnl_totals, multibill_income, payer_of, sga_receivables)
from finance.filters import PARTITION_EVENT, PARTITION_PROJECTION, FilterState, plausible_year
from finance.models import (ZERO, Billing, ClientType, FiscalYearClose, FRLineItem, FundBehaviour, FundingRequest,
                            FundTransfer, MultiBilling, MultiBillingCharge, ParsedTransaction, RevenueSource,
                            RuleOverride, SpendCategory, WorkdayTransaction, books_start_date, client_type_for,
                            current_fiscal_year, date_words, dollars, fiscal_year_bounds, money, source_given_back)


# ---------------------------------------------------------------------------
# What a report is
# ---------------------------------------------------------------------------

class Column:
    """
    One column of a report's tables: the key its cells are stored under, its
    heading, and what kind of value it holds, which decides how the value is
    drawn on the page and written to the CSV.

    ``signed`` money is a change, drawn with a plus sign when it is one.
    ``colored`` money is green above zero and red below: right for a
    margin, wrong for a change in spending, where more is not better.
    ``wraps`` is for a column of sentences, which would otherwise push the
    columns after it off the page: report cells don't wrap by default.
    """

    MONEY, TEXT, DATE, PERCENT, NUMBER = 'money', 'text', 'date', 'percent', 'number'

    def __init__(self, key, label, kind=TEXT, title='', signed=False, colored=False,
                 wraps=False):
        self.key = key
        self.label = label
        self.kind = kind
        self.title = title
        self.signed = signed
        self.colored = colored
        self.wraps = wraps

    @property
    def is_numeric(self):
        """ Right-aligned on the page. """
        return self.kind in (self.MONEY, self.PERCENT, self.NUMBER)


class Unknown:
    """
    A cell whose figure is not known yet, such as an account's cash before a
    Workday balance is entered. The page writes it ``?``; the CSV leaves it
    blank, so a column of figures still sums. Use :data:`UNKNOWN`.
    """

    is_unknown = True

    def __str__(self):
        return '?'


UNKNOWN = Unknown()


def known(value):
    """ ``value``, or :data:`UNKNOWN` when it is ``None``. """
    return UNKNOWN if value is None else value


class Row:
    """
    One line of a table.

    ``cells`` maps column keys to values. A key left out, or ``None``, is a
    figure that does not apply to the row, drawn as a gray dash rather than a
    zero; a figure not known yet is :data:`UNKNOWN`. ``url`` links one cell (the first, or the column
    ``link`` names) and ``note`` is a muted line beneath it; neither reaches
    the CSV, which carries figures only. ``event_id`` names the event a row is
    about, so a film's row gets the site's purple bar (``projection_marks``).
    ``projection`` gives the bar to a row about something else of Projection's,
    such as a funding request.
    """

    def __init__(self, cells, url=None, note='', tone='', link=None, event_id=None, projection=False):
        self.cells = cells
        self.url = url
        self.note = note
        self.tone = tone
        self.link = link
        self.event_id = event_id
        self.projection = projection

    def values(self, columns):
        """ The row's cells in column order. """
        return [self.cells.get(column.key) for column in columns]


class Section:
    """
    A table under a heading, with an optional total line. ``columns`` gives it
    columns of its own; without them it has the report's.
    """

    def __init__(self, title, rows, total=None, empty='', columns=None):
        self.title = title
        self.rows = rows
        self.total = total
        self.empty = empty
        self.columns = columns


class Stat:
    """ A headline figure above the tables. $0 is nothing, so it never takes a color. """

    def __init__(self, label, value, sub='', kind=Column.MONEY, tone=''):
        self.label = label
        self.value = value
        self.sub = sub
        self.kind = kind
        self.tone = 'text-body-secondary' if tone and kind == Column.MONEY and value == 0 else tone


class Report:
    """
    A finished report: everything the page and the CSV need, and nothing else.

    ``period`` is the words for what the report covers ("FY27 to date"), and
    ``dates`` the dates themselves; ``file_part`` is the same thing as it goes
    into a file name. ``warnings`` are things that make a figure incomplete;
    ``notes`` say how the figures were reached. ``notice`` is what nobody may
    read the figures without, so it goes in the download and a kept copy too.
    """

    def __init__(self, slug, title, period, dates, file_part, columns, sections, stats=(),
                 notes=(), warnings=(), notice=''):
        self.slug = slug
        self.title = title
        self.period = period
        self.dates = dates
        self.file_part = file_part
        self.columns = columns
        self.sections = sections
        self.stats = list(stats)
        self.notes = list(notes)
        self.warnings = list(warnings)
        self.notice = notice
        # What the template walks: each row beside its cells, column by column.
        for section in sections:
            section.columns = section.columns or columns
            own = section.columns
            for row in section.rows:
                row.link = row.link or (own[0].key if own else None)
            section.lines = [(row, list(zip(own, row.values(own)))) for row in section.rows]
            section.total_cells = (list(zip(own, section.total.values(own)))
                                   if section.total is not None else None)

    @property
    def filename(self):
        """ The download's file name, e.g. ``lnl-income-and-spending-fy27.csv``. """
        return 'lnl-%s-%s.csv' % (self.slug, self.file_part)

    def sorted_by(self, params):
        """
        Sort every table that has the column ``?sort=`` names, ``?dir=`` saying
        which way, and return what ``partials/_report_tables.html`` draws its
        headings from: links made by ``sort_url`` and the arrow of
        ``sort_indicator``, as on the ledger. A page that doesn't call this
        has plain headings. With no column named, or one no table has, the
        tables keep the order they were built in and no heading has an arrow.

        A first click runs a date or a figure newest or largest first, and
        words A to Z. A row with nothing in the column goes last whichever way
        it runs, and so does a muted row, which stands for several things at
        once. Rows that tie keep the order they were built in. The total line
        is not a row, so it stays at the foot.
        """
        columns = {str(column.key): column for section in self.sections for column in section.columns}
        starts = {column.key: 'desc' if column.is_numeric or column.kind == Column.DATE else 'asc'
                  for column in columns.values()}
        heads = {'sortable': True, 'sort': '', 'dir': '', 'sort_starts': starts}
        column = columns.get(params.get('sort') or '')
        if column is None:
            return heads
        direction = params.get('dir') if params.get('dir') in ('asc', 'desc') else starts[column.key]

        def last(line):
            value = line[0].cells.get(column.key)
            return line[0].tone == 'muted' or value is None or value == '' or value is UNKNOWN

        def order(line):
            value = line[0].cells.get(column.key)
            return (1, value.casefold()) if isinstance(value, str) else (0, value)

        for section in self.sections:
            if any(own.key == column.key for own in section.columns):
                placed = sorted((line for line in section.lines if not last(line)), key=order,
                                reverse=direction == 'desc')
                section.lines = placed + [line for line in section.lines if last(line)]
                section.rows = [row for row, _ in section.lines]
        return {**heads, 'sort': column.key, 'dir': direction}


# ---------------------------------------------------------------------------
# The CSV
# ---------------------------------------------------------------------------

#: What a spreadsheet takes a text cell to be a formula from.
FORMULA_STARTS = ('=', '+', '-', '@', '\t', '\r')
_PLAIN_NUMBER = re.compile(r'[-+]?[\d,]*\.?\d+$')


def csv_cell(value):
    """
    A value for a CSV cell, unable to run as a formula.

    Event names, memos and notes are typed by clients or come from Workday, and
    a download is opened in Excel. A leading apostrophe makes Excel read a
    cell as text. Anything that isn't text, and a plain negative number written
    as text, is left alone so a column of figures still sums.
    """
    if isinstance(value, str) and value.startswith(FORMULA_STARTS) and not _PLAIN_NUMBER.match(value):
        return "'" + value
    return value


def _csv_value(column, value):
    """
    A cell as a spreadsheet wants it: plain numbers with a minus sign, ISO
    dates, and nothing at all for a blank or a figure not known yet, so a
    column of figures sums.
    """
    if value is None or value == '' or value is UNKNOWN:
        return ''
    if column.kind == Column.MONEY:
        return '%.2f' % money(value)
    if column.kind == Column.DATE:
        return value.isoformat()
    return csv_cell(str(value))


def as_csv(report):
    """
    The report's tables as CSV text, one header row and one line per row.

    A report with more than one table, or one with a title, gets a first column
    naming the table each line is from, so the whole thing still filters and pivots as one
    sheet. Tables with columns of their own cannot share a header, so each is
    written as a block instead: its title, its header and its rows, then a
    blank line. So is each table of a report with a notice, which goes first, on
    a line of its own. It starts with a byte-order mark: without one Excel reads the
    file as Windows-1252 and an en dash in a name arrives as three characters.
    """
    out = io.StringIO()
    out.write('\ufeff')
    writer = csv.writer(out)

    def lines(section):
        rows = list(section.rows) + ([section.total] if section.total is not None else [])
        columns = section.columns or report.columns
        return [[_csv_value(c, v) for c, v in zip(columns, row.values(columns))]
                for row in rows]

    if report.notice or any((section.columns or report.columns) is not report.columns
                            for section in report.sections):
        if report.notice:
            writer.writerows([[csv_cell(report.notice)], []])
        for section in report.sections:
            writer.writerow([csv_cell(section.title)])
            writer.writerow([c.label for c in (section.columns or report.columns)])
            writer.writerows(lines(section))
            writer.writerow([])
        return out.getvalue()

    named = len(report.sections) > 1 or any(section.title for section in report.sections)
    writer.writerow((['Section'] if named else []) + [c.label for c in report.columns])
    for section in report.sections:
        for cells in lines(section):
            writer.writerow(([csv_cell(section.title)] if named else []) + cells)
    return out.getvalue()


# ---------------------------------------------------------------------------
# The stretch of time a report covers
# ---------------------------------------------------------------------------

def short_year(fiscal_year):
    """ ``2027`` as ``FY27``. """
    return 'FY%02d' % (fiscal_year % 100)


def _year_back(value):
    """ The same day a year earlier; February 29 becomes the 28th. """
    try:
        return value.replace(year=value.year - 1)
    except ValueError:
        return value.replace(year=value.year - 1, day=28)


class Period:
    """
    The days a report covers: a fiscal year, the part of one so far, a range of
    dates, or every year (``first`` and ``last`` both ``None``).

    ``name`` overrides the words for it: "FY26, same dates" reads better
    than the bare dates in a comparison column.
    """

    def __init__(self, first=None, last=None, fiscal_year=None, to_date=False, name=None):
        self.first = first
        self.last = last
        self.fiscal_year = fiscal_year
        self.to_date = to_date
        self.name = name

    @classmethod
    def for_fiscal_year(cls, fiscal_year, today=None):
        """ A fiscal year, cut off at today while it is still running. """
        first, last = fiscal_year_bounds(fiscal_year)
        today = today or timezone.localdate()
        if first <= today < last:
            return cls(first, today, fiscal_year, to_date=True)
        return cls(first, last, fiscal_year)

    @property
    def is_bounded(self):
        """ Whether the period has dates at all. """
        return self.first is not None

    @property
    def label(self):
        """ What the period is called on the page. """
        if self.name:
            return self.name
        if self.fiscal_year:
            return '%s to date' % short_year(self.fiscal_year) if self.to_date \
                else short_year(self.fiscal_year)
        if not self.is_bounded:
            return 'All years'
        return self.dates

    @property
    def dates(self):
        """ The first and last day, or nothing for every year. """
        if not self.is_bounded:
            return ''
        return '%s – %s' % (date_words(self.first), date_words(self.last))

    @property
    def file_part(self):
        """ The period as it goes into a file name. """
        if self.fiscal_year and not self.name:
            return short_year(self.fiscal_year).lower() + ('-to-date' if self.to_date else '')
        if not self.is_bounded:
            return 'all-years'
        return '%s-to-%s' % (self.first.isoformat(), self.last.isoformat())

    def year_earlier(self):
        """
        The same dates a year before, to compare against, or ``None`` when the
        period has no dates or is too long for a year back to mean anything.
        """
        if not self.is_bounded or (self.last - self.first).days > 366:
            return None
        first, last = _year_back(self.first), _year_back(self.last)
        if self.fiscal_year and not self.to_date:
            return Period(first, last, self.fiscal_year - 1)
        if self.fiscal_year:
            return Period(first, last, self.fiscal_year - 1,
                          name='%s, same dates' % short_year(self.fiscal_year - 1))
        return Period(first, last)

    def previous_full_year(self):
        """ For a fiscal year still running, the whole of the one before. """
        if not (self.fiscal_year and self.to_date):
            return None
        first, last = fiscal_year_bounds(self.fiscal_year - 1)
        return Period(first, last, self.fiscal_year - 1,
                      name='%s in full' % short_year(self.fiscal_year - 1))


def parse_period(fiscal_year, raw_from='', raw_to='', today=None):
    """
    The period a request asks for, and an error to show if it asked badly.

    ``from`` and ``to`` (``YYYY-MM-DD``) give any range and win over the
    fiscal year; with neither, it is the fiscal year, and with no fiscal year
    it is every year. A range given wrongly falls back to the fiscal year and
    says why, rather than quietly reporting something nobody asked for.
    """
    raw_from, raw_to = (raw_from or '').strip(), (raw_to or '').strip()
    error = ''
    if raw_from or raw_to:
        try:
            first = datetime.date.fromisoformat(raw_from)
            last = datetime.date.fromisoformat(raw_to)
        except ValueError:
            error = "Give both dates, as YYYY-MM-DD, to report on a range of dates."
        else:
            if not (plausible_year(first.year) and plausible_year(last.year)):
                error = "Those dates are outside any year the books could cover."
            elif first <= last:
                return Period(first, last), ''
            else:
                error = "The first date comes after the last, so the range is empty."
    if fiscal_year:
        return Period.for_fiscal_year(fiscal_year, today), error
    return Period(), error


def _partition_words(is_projection):
    """ How the partition filter reads in a report's notes. """
    if is_projection is None:
        return ''
    return 'Projection only.' if is_projection else 'Event Production only.'


# ---------------------------------------------------------------------------
# Income and spending, year over year
# ---------------------------------------------------------------------------

#: The kinds of event billing, by who was billed, in the order they are listed.
EVENT_BILLING_LINES = (
    (ClientType.DEPARTMENT, 'Event billing: departments and outside clients'),
    (ClientType.STUDENT_ORG, 'Event billing: student organizations'),
    (ClientType.INTERNAL, "Event billing: LNL's own events"),
    (ClientType.UNKNOWN, 'Event billing: client not on file'),
)


def _filed(period, is_projection=None, fund=None):
    """
    Slices of bank lines in the period: money that has actually moved.
    Encumbrances are left out, because nothing has been spent yet.
    """
    entries = ParsedTransaction.objects.filter(parent_transaction__isnull=False)
    if period.is_bounded:
        entries = entries.filter(effective_date__range=(period.first, period.last))
    if is_projection is not None:
        entries = entries.filter(is_projection=is_projection)
    if fund is not None:
        entries = entries.filter(fund_source=fund)
    return entries


def _money_in(entries, prices=None):
    """
    ``({line key: amount}, taken back)`` for the money that came in.

    Event billing is split by who paid, which is the events app's answer, not
    the ledger's. Money that went back to SGA is netted off the income it
    undoes (a budget's deposit, a request's reimbursement) not spending.
    ``prices`` is a :class:`finance.activity.Prices` to share between the
    periods of one report.
    """
    out = defaultdict(lambda: ZERO)
    income = entries.filter(amount__gt=0, refund_of__isnull=True)

    by_event = defaultdict(lambda: ZERO)
    for row in (income.filter(linked_event__isnull=False)
                .values('linked_event').annotate(t=Sum('amount'))):
        by_event[row['linked_event']] += money(row['t'])
    # A multi-bill's payment, by each event's share, as if split by hand.
    for _, event, share in multibill_income(income, prices):
        by_event[event.pk] += share
    found = set()
    for event in (BaseEvent.objects.filter(pk__in=list(by_event))
                  .select_related('billing_org').prefetch_related('org')):
        out[('event', client_type_for(event))] += by_event[event.pk]
        found.add(event.pk)
    for pk, amount in by_event.items():
        if pk not in found:
            out[('event', ClientType.UNKNOWN)] += amount

    for row in (income.filter(linked_event__isnull=True, linked_multibill__isnull=True)
                .values('non_event_revenue_type').annotate(t=Sum('amount'))):
        out[('source', row['non_event_revenue_type'])] += money(row['t'])

    taken = ZERO
    for row in (entries.filter(Q(amount__lt=0) | Q(refund_of__isnull=False),
                               funding_request__isnull=False)
                .values('funding_request__kind').annotate(t=Sum('amount'))):
        amount = -money(row['t'])
        if amount:
            taken += amount
            undone = source_given_back(row['funding_request__kind'])
            out[('source', undone.pk if undone is not None else 'taken_back')] -= amount
    return out, taken


def _outgoing(amount):
    """ Money going out as a report shows it: below zero, so it reads in parentheses. """
    return -amount if amount else amount


def _money_out(entries):
    """
    ``{line key: amount}`` spent, by spend category, net of refunds. SGA's
    reclaiming money is not here; see :func:`_money_in`.
    """
    out = defaultdict(lambda: ZERO)
    for row in (entries.filter(Q(amount__lt=0) | Q(refund_of__isnull=False),
                               funding_request__isnull=True)
                .values('lnl_spend_category').annotate(t=Sum('amount'))):
        out[('category', row['lnl_spend_category'])] += money(row['t'])
    return out


def _income_lines():
    """ ``[(key, label)]`` for every line money in can have, in order. """
    lines = [(('event', kind), label) for kind, label in EVENT_BILLING_LINES]
    lines += [(('source', source.pk), source.name)
              for source in RevenueSource.objects.order_by('sort_order', 'name')]
    lines += [(('source', 'taken_back'), 'Taken back by SGA'),
              (('source', None), 'Other income, no source named')]
    return lines


def _spending_lines():
    """ ``[(key, label)]`` for every line money out can have, in order. """
    lines = [(('category', category.pk), category.name)
             for category in SpendCategory.objects.order_by('sort_order', 'name')]
    return lines + [(('category', None), 'No spend category')]


def _unfiled(period, is_projection=None):
    """
    ``(lines, amount)`` of bank lines in the period that are not fully filed:
    how many, and the net of what is left to file on them.
    """
    lines = WorkdayTransaction.objects.all()
    if period.is_bounded:
        lines = lines.filter(accounting_date__range=(period.first, period.last))
    if is_projection is not None:
        partition = PARTITION_PROJECTION if is_projection else PARTITION_EVENT
        lines = FilterState(None, partition).apply_to_workday(lines)
    count, amount = 0, ZERO
    filed_lines = lines.annotate(filed=Sum('slices__amount'))
    for net, filed in filed_lines.values_list('net_amount', 'filed'):
        left = money(net) - money(filed)
        if left:
            count += 1
            amount += left
    return count, amount


def _compared_with(period, start):
    """
    ``(earlier, full, skipped)``: the same dates a year earlier, and for a year still running the whole of the last
    one, each ``None`` when the period has none; then the ones left out because they ended before the books start.
    """
    earlier, full = period.year_earlier(), period.previous_full_year()
    # A comparison wholly before the books start would be a column of zeros
    # and a "change" equal to this year: worse than no comparison at all.
    skipped = [stretch for stretch in (earlier, full)
               if stretch is not None and start is not None and stretch.last < start]
    return (None if earlier in skipped else earlier), (None if full in skipped else full), skipped


def _figures_section(title, lines, figures, total_label):
    """
    One table of Income and spending: a row for each of ``lines`` (``[(key, label)]``) that has a figure in any
    period, and their total. ``figures`` is ``{period key: {line key: amount}}``; with an ``'earlier'`` period each
    row also says how far it changed.
    """
    compared = 'earlier' in figures
    rows = []
    total = {'line': total_label, **{key: ZERO for key in figures}}
    for line_key, label in lines:
        cells = {'line': label}
        for key, amounts in figures.items():
            cells[key] = amounts.get(line_key, ZERO)
            total[key] += cells[key]
        if not any(cells[key] for key in figures):
            continue
        if compared:
            cells['change'] = cells['current'] - cells['earlier']
        rows.append(Row(cells))
    if compared:
        total['change'] = total['current'] - total['earlier']
    return Section(title, rows, Row(total), empty="Nothing in this period.")


def _compared_columns(period, earlier, full):
    """ The columns of a report set beside the year before, as :func:`_compared_with` gives the stretches. """
    columns = [Column('line', 'Line'), Column('current', period.label, Column.MONEY)]
    if earlier is not None:
        columns += [Column('earlier', earlier.label, Column.MONEY),
                    Column('change', 'Change', Column.MONEY, signed=True,
                           title="This period less the same dates a year earlier")]
    if full is not None:
        columns.append(Column('full', full.label, Column.MONEY))
    return columns


def _compared_words(cells, earlier):
    """ The same figure a year earlier, as the line under a headline. """
    return '%s for %s' % (_dollars(cells['earlier']), earlier.label) if earlier is not None else ''


def _not_compared(skipped, start):
    """ The note that a year is left out because it ended before the books start, as a list of one, or none. """
    if not skipped:
        return []
    return ["Nothing is compared with %s: the ledger starts on %s, after it ended."
            % (' or '.join(stretch.label for stretch in skipped), date_words(start))]


def _part_before_the_books(stretches, start):
    """ A warning for each of ``stretches`` that begins before the books do. """
    if start is None:
        return []
    return ["The ledger starts on %s, so the %s column has nothing from before then."
            % (date_words(start), stretch.label)
            for stretch in stretches if stretch.is_bounded and stretch.first < start]


def _unsettled_in_period(period, is_projection):
    """ The warning that lines from the period are still in the queue, as a list of one, or none. """
    count, left = _unfiled(period, is_projection)
    if not count:
        return []
    one = count == 1
    return ["%s from these dates %s still not settled (%s net), so %s not counted here yet."
            % (plural(count, 'Workday line', 'Workday lines'), 'is' if one else 'are', _dollars(left),
               'it is' if one else 'they are')]


def income_and_spending(period, is_projection=None, fund=None):
    """
    What came in and what went out over the period, set beside the same dates
    a year earlier, and, while a year is still running, beside the whole of
    the last one, which is what a budget for next year would start from.
    """
    start = books_start_date()
    earlier, full, skipped = _compared_with(period, start)
    periods = [(key, stretch) for key, stretch in (('current', period), ('earlier', earlier), ('full', full))
               if stretch is not None]

    money_in, money_out, taken_back = {}, {}, ZERO
    # One price list and one price for each event, however many periods share a multi-bill's payment out by them.
    prices = activity.Prices()
    for key, stretch in periods:
        entries = _filed(stretch, is_projection, fund)
        money_in[key], taken = _money_in(entries, prices)
        money_out[key] = _money_out(entries)
        if key == 'current':
            taken_back = taken

    columns = _compared_columns(period, earlier, full)
    came_in = _figures_section('Money in', _income_lines(), money_in, 'Total money in')
    went_out = _figures_section('Money out', _spending_lines(), money_out, 'Total money out')
    net = {'line': 'Money in less money out'}
    for key in [key for key, _ in periods] + (['change'] if earlier is not None else []):
        net[key] = came_in.total.cells[key] + went_out.total.cells[key]
    sections = [came_in, went_out, Section('Net', [], Row(net))]

    stats = [
        Stat('Money in', came_in.total.cells['current'], _compared_words(came_in.total.cells, earlier),
             tone='text-success'),
        Stat('Money out', went_out.total.cells['current'], _compared_words(went_out.total.cells, earlier),
             tone='text-danger'),
        Stat('Net', net['current'], _compared_words(net, earlier),
             tone='text-success' if net['current'] >= 0 else 'text-danger'),
    ]

    notes = ["Money in is income in the ledger: event billing, split by who was "
             "billed, and each other source. Money out is spending that has reached "
             "Workday, net of refunds, by spend category. Encumbrances that have not "
             "been charged yet are not counted.",
             "Each entry counts on its own date, so an event billed after it ran counts "
             "when the money arrived."]
    if taken_back > 0:
        notes.append("Money in is after %s SGA took back, which undoes a reimbursement or a "
                     "budget deposit rather than being spending." % _dollars(taken_back))
    elif taken_back:
        notes.append("Money in includes %s SGA returned of money it had taken back." % _dollars(-taken_back))
    if fund is not None:
        notes.append("Only money in %s." % fund.name)
    if _partition_words(is_projection):
        notes.append(_partition_words(is_projection))
    notes += _not_compared(skipped, start)
    warnings = _unsettled_in_period(period, is_projection)
    warnings += _part_before_the_books([stretch for _, stretch in periods[1:]], start)

    return Report('income-and-spending', 'Income and spending', period.label, period.dates,
                  period.file_part + (('-' + fund.slug) if fund is not None else ''),
                  columns, sections, stats, notes, warnings)


def _dollars(value):
    """ A figure as words in a sentence, e.g. ``$1,250.00``, as the page writes it. """
    return dollars(money(value))


def plural(count, one, many):
    """ ``"1 event"``, ``"3 events"``. """
    return '%s %s' % (count, one if count == 1 else many)


# ---------------------------------------------------------------------------
# Fund balances
# ---------------------------------------------------------------------------

def _fund_note(row):
    """ The muted line under a fund's name: what its balance is made of, or waiting for. """
    if row.is_own and row.free_once_paid is not None:
        return "the account's own money; %s free once its %s bill%s paid" % (
            _dollars(row.free_once_paid), len(row.unpaid_bills),
            ' is' if len(row.unpaid_bills) == 1 else 's are')
    if row.is_own:
        return "the account's own money"
    if row.encumbered and row.to_reimburse is not None:
        return "%s to reimburse once the encumbrances are charged" % _dollars(row.to_reimburse)
    return "; ".join("%s %s" % (event, _dollars(amount)) for event, amount in row.events or ())


def _account_section(account):
    """ One account's table: a row for each fund, the lines not settled yet, and what Workday holds. """
    # A dash where the figure does not apply: the opening of a fund that
    # starts every year empty, money coming into the waiting row, what
    # is available in a fund SGA reimburses, and bills, which only ever
    # land in the account's own money.
    rows = [Row({
        'fund': row.name,
        'kind': row.behaviour_label,
        'opening': known(row.opening) if row.has_opening else None,
        'received': row.received if row.takes_income else None,
        'spent': ZERO - row.spent,
        'transferred': row.transferred,
        'closing': known(row.closing),
        'reserved': ZERO - row.encumbered,
        'available': (None if row.is_waiting or row.behaviour == FundBehaviour.REIMBURSED
                      else known(row.available)),
        'billed': row.billed if row.is_own else None,
        'status': row.status,
    }, note=_fund_note(row)) for row in account.rows]
    if account.unfiled_opening or account.unfiled_closing:
        rows.append(Row({'fund': 'Not settled yet', 'opening': account.unfiled_opening,
                         'closing': account.unfiled_closing,
                         'status': 'Lines still in the queue'}, tone='muted'))
    total = Row({
        'fund': 'Account total',
        'opening': known(account.opening_cash),
        'received': account.received,
        'spent': ZERO - account.spent,
        'transferred': account.transferred,
        'closing': known(account.closing_cash),
        'reserved': ZERO - account.encumbered,
        'available': known(account.after_encumbrances),
        'billed': account.billed,
        'status': 'What Workday holds' if account.cash_known
                  else 'Enter a Workday balance to see this',
    })
    side = 'Projection' if account.account.is_projection else 'Event Production'
    return Section('%s: %s account' % (account.code, side), rows, total)


def _account_checks(account):
    """ ``(notes, warnings)``: whether an account's figures are complete, and agree with Workday's. """
    notes, warnings = [], []
    if account.unfiled_closing:
        warnings.append("%s of %s's lines (net) are still in the queue. Until they are "
                        "settled, the funds they belong to are short or over by that much; "
                        "the account total is right." % (_dollars(account.unfiled_closing),
                                                         account.code))
    if not account.cash_known:
        warnings.append("No Workday balance has been entered for %s, so its own fund's "
                        "opening and closing, and the account total, are unknown. Its "
                        "movements are still right." % account.code)
    agree, differ = _workday_checks(account)
    notes, warnings = notes + agree, warnings + differ
    if account.out_of_balance:
        warnings.append("%s's funds add up to %s less than its cash. That should never "
                        "happen; report it." % (account.code, _dollars(account.out_of_balance)))
    return notes, warnings


def _workday_checks(account):
    """ ``(notes, warnings)``: each Workday balance entered in the period, beside what the ledger makes it that day. """
    notes, warnings = [], []
    for checkpoint in account.checkpoints:
        said, on = _dollars(checkpoint.checkpoint.balance), date_words(checkpoint.checkpoint.as_of)
        if checkpoint.difference:
            warnings.append("%s: Workday said %s on %s, but the ledger makes it %s, %s "
                            "apart. Lines are missing or were imported twice."
                            % (account.code, said, on, _dollars(checkpoint.computed),
                               _dollars(abs(checkpoint.difference))))
        else:
            notes.append("%s: Workday said %s on %s, and the ledger agrees." % (account.code, said, on))
    return notes, warnings


def _unassigned_warning(count):
    """ The warning that imported lines are on no account, as a list of one, or none. """
    if not count:
        return []
    one = count == 1
    return ["%s imported line%s carr%s no account code LNLDB knows, so %s left out."
            % (count, '' if one else 's', 'ies' if one else 'y', 'it is' if one else 'they are')]


def _fund_stats(year):
    """ The headline figures across every account, each fund's closing counted by how it works. """
    rows = [row for account in year.accounts for row in account.rows]
    closings = [(row.behaviour, row.closing) for row in rows if row.closing is not None]
    carries = sum((closing for behaviour, closing in closings if behaviour == FundBehaviour.CARRIES), ZERO)
    unspent = sum((closing for behaviour, closing in closings
                   if behaviour == FundBehaviour.RETURNS and closing > 0), ZERO)
    awaiting = -sum((closing for behaviour, closing in closings
                     if behaviour == FundBehaviour.REIMBURSED and closing < 0), ZERO)
    event_costs = -sum((row.closing for row in rows if row.is_waiting), ZERO)
    billed = sum((row.billed for row in rows), ZERO)
    free_once_paid = [row.free_once_paid for row in rows if row.is_own and row.free_once_paid is not None]

    stats = [Stat('Carries forward', carries, "in the funds that roll into next year")]
    if unspent:
        stats.append(Stat('Goes back to SGA' if year.year_over else 'SGA budget unspent',
                          unspent, "unspent at year end returns to SGA"))
    if awaiting:
        stats.append(Stat('Awaiting SGA', awaiting, "spent on funding requests, not yet repaid",
                          tone='text-warning'))
    if event_costs:
        stats.append(Stat('Event costs awaiting payment', event_costs,
                          "spent on events not yet paid for, not yet taken from Legacy",
                          tone='text-warning'))
    if billed:
        stats.append(Stat('Billed, not paid', billed,
                          "%s free once paid" % _dollars(free_once_paid[-1])
                          if free_once_paid else "owed on bills not yet paid"))
    return stats


def fund_balances(fiscal_year, today=None):
    """
    What each fund in each account held at the start and end of the year, what
    moved, and what it means: the Balances page, laid out to hand over and in its words.

    As on the page, money going out is below zero, so each row adds up across:
    opening, came in, spent and transfers come to the closing (now, while the
    year is open), and that and encumbered to what is available.
    """
    today = today or timezone.localdate()
    year = balances.statement(fiscal_year, today=today)
    period = Period(year.first, year.last, fiscal_year, to_date=not year.year_over)

    columns = [
        Column('fund', 'Fund'),
        Column('kind', 'How it works'),
        Column('opening', 'Opening', Column.MONEY),
        Column('received', 'Came in', Column.MONEY),
        Column('spent', 'Spent', Column.MONEY, title="Net of refunds"),
        Column('transferred', 'Transfers', Column.MONEY),
        Column('closing', 'Closing' if year.year_over else 'Now', Column.MONEY),
        Column('reserved', 'Encumbered', Column.MONEY,
               title="Encumbered for purchases not yet charged"),
        Column('available', 'Available', Column.MONEY,
               title="What is left once the encumbered purchases are charged. A dash for a funding request, whose money "
                     "comes after the spending"),
        Column('billed', 'Billed, not paid', Column.MONEY,
               title="What events billed and not yet paid for still owe. Not cash yet: it "
                     "lands in this fund when each is paid"),
        Column('status', 'What it means', wraps=True),
    ]

    sections, stats, notes, warnings = [], [], [], []
    for account in year.accounts:
        sections.append(_account_section(account))
        if account.cash_known:
            stats.append(Stat('%s cash' % account.code, account.closing_cash,
                              'on %s' % date_words(account.last)))
        account_notes, account_warnings = _account_checks(account)
        notes += account_notes
        warnings += account_warnings
    stats += _fund_stats(year)

    if year.before_books:
        warnings.append("%s is before the books start, so there is nothing to report."
                        % period.label)
    if year.books_start is not None:
        notes.insert(0, "The books start on %s.%s Balances count every settled line, whichever "
                        "side of the partition it was for. An expense linked to an event is not "
                        "taken from Legacy (or any fund that carries forward) until the event is "
                        "paid for, marked No bill needed, or closed. Billed, not paid is what "
                        "bills not yet paid still owe; free once paid adds it to what is free "
                        "and takes off the costs waiting for those same events."
                     % (date_words(year.books_start),
                        " The newest imported line is from %s." % date_words(year.latest_line_date)
                        if year.latest_line_date else ''))
    warnings += _unassigned_warning(year.unassigned_lines)

    close = FiscalYearClose.objects.filter(fiscal_year=fiscal_year).first()
    if close is not None:
        changes = balances.drift(close, year)
        notes.append("%s was closed on %s." % (short_year(fiscal_year), date_words(close.closed_on)))
        for code, what, then, now in changes:
            warnings.append("Changed since %s was closed: %s %s was %s, now %s."
                            % (short_year(fiscal_year), code, what, _dollars(then), _dollars(now)))

    return Report('fund-balances', 'Fund balances', period.label, period.dates,
                  period.file_part, columns, sections, stats, notes, warnings)


# ---------------------------------------------------------------------------
# Profit and loss, and the balance sheet
# ---------------------------------------------------------------------------

#: What both open with. It stays until what LNL's gear is worth is on file (``docs/plans/pricing.md``).
NO_DEPRECIATION = ("Without depreciation. Gear counts as a cost in the year it was bought, and what LNL's gear is "
                   "worth isn't included.")

#: What LNL is owed and what it owes, apart from cash: ``(key, on the balance sheet, on profit and loss)``. The last two
#: are owed to SGA, so their figures are below zero. Profit and loss has one line for funding requests, whoever owes whom.
OWED_LINES = (
    ('clients', "Clients owe on bills", "Plus the change in what clients owe on bills"),
    ('sga', "SGA owes on funding requests", "Plus the change in what SGA owes on funding requests"),
    ('budget', "SGA budget not spent, which goes back", "Less the change in SGA budget not spent"),
    ('overpaid', "Paid back by SGA beyond what was spent", ''),
)


def _added(amounts):
    """ The sum, or ``None`` when one of them isn't known. """
    amounts = list(amounts)
    return None if None in amounts else sum(amounts, ZERO)


def _less(amount, other):
    """ ``amount`` less ``other``, or ``None`` when either isn't known. """
    return None if amount is None or other is None else amount - other


class _WholeClub:
    """
    What the two statements are both worked out from, for one fiscal year: the
    books, read once, what moved over a stretch of days, and what LNL has at
    the end of a day. Both sides of the partition together: an account's cash
    can't be told apart by side.
    """

    def __init__(self, fiscal_year, today):
        self.prices = activity.Prices()
        self.books = balances.Books(self.prices)
        self.year = balances.statement(fiscal_year, self.books, today)
        self._on = {}

    def has(self, day):
        """
        What LNL has at the end of ``day``, its gear apart: ``{account code:
        cash}``, ``None`` where no Workday balance was entered, and an amount
        for each key of :data:`OWED_LINES`, below zero for what LNL owes.

        A fund counts once, whichever accounts its money moved through.
        """
        if day not in self._on:
            codes = [account.code for account in self.year.accounts]
            has = {code: self.books.cash_on(code, day) for code in codes}
            has.update((key, ZERO) for key, _, _ in OWED_LINES)
            has['clients'] = sum((bill.owed for bill in self.books.billed_unpaid(self.books.billing_account, day)), ZERO)
            held = defaultdict(lambda: ZERO)
            for code in codes:
                for fund, amount in self.books.positions(code, day)[0].items():
                    held[fund] += amount
            for fund, amount in held.items():
                behaviour = self.books.funds[fund].behaviour if fund in self.books.funds else None
                if behaviour == FundBehaviour.REIMBURSED:
                    has['sga' if amount < 0 else 'overpaid'] -= amount
                elif behaviour == FundBehaviour.RETURNS and amount > 0:
                    has['budget'] -= amount
            self._on[day] = has
        return self._on[day]

    def ends(self, stretch):
        """ What LNL has the night before ``stretch`` and at its end. The books start with what it had the night before. """
        return self.has(max(stretch.first, self.books.start) - balances.ONE_DAY), self.has(stretch.last)

    def moved(self, stretch):
        """
        ``(income, costs, not settled)`` over ``stretch``, each ``{line key:
        amount}``. Money in and out is Income and spending's. The change in what
        is owed makes a bill count in the year of the bill and SGA's money in
        the year it was spent.
        """
        entries = _filed(stretch)
        income, _ = _money_in(entries, self.prices)
        before, after = self.ends(stretch)
        income.update((key, after[key] - before[key]) for key, _, _ in OWED_LINES)
        income['sga'] += income.pop('overpaid')
        return income, _money_out(entries), {'queue': _unfiled(stretch)[1]}

    def check(self, stretch, profit):
        """ ``(notes, warnings)``: whether ``profit`` is how much what LNL has changed over ``stretch``. """
        before, after = self.ends(stretch)
        change = _less(_added(after.values()), _added(before.values()))
        if change is None:
            return ["Profit and loss can't be checked against the Balance sheet until every account has a Workday "
                    "balance."], []
        if profit != change:
            return [], ["Profit and loss and the Balance sheet don't agree: the profit is %s, and what is left changed by "
                        "%s. Look for lines on no account LNLDB knows." % (_dollars(profit), _dollars(change))]
        return ["Profit and loss and the Balance sheet agree: the profit is the change in what is left."], []

    def not_known(self):
        """ The accounts whose cash isn't known, as a warning, or none. """
        return ["No Workday balance has been entered for %s, so its cash isn't known, and neither is any total with it."
                % account.code for account in self.year.accounts if not account.cash_known]


def _before_the_books(slug, title, period):
    """ Either statement for a year the books have nothing on. """
    return Report(slug, title, period.label, period.dates, period.file_part, [], [], notice=NO_DEPRECIATION,
                  warnings=["%s is before the books start, so there is nothing to report." % period.label])


def profit_and_loss(fiscal_year, today=None):
    """
    What the whole club made or lost over a year, beside the year before:
    income as it was earned, less every cost as it was spent. A year still
    running is set beside the same dates, and the whole of the last one.
    """
    period = Period.for_fiscal_year(fiscal_year, today)
    club = _WholeClub(fiscal_year, today or timezone.localdate())
    start = club.books.start
    if start is None or period.last < start:
        return _before_the_books('profit-and-loss', 'Profit and loss', period)

    earlier, full, skipped = _compared_with(period, start)
    periods = {key: stretch for key, stretch in (('current', period), ('earlier', earlier), ('full', full))
               if stretch is not None}
    moved = {key: club.moved(stretch) for key, stretch in periods.items()}
    income, costs, queue = ({key: parts[place] for key, parts in moved.items()} for place in range(3))

    came_in = _figures_section('Income', _income_lines() + [(key, words) for key, _, words in OWED_LINES if words], income,
                               'Total income')
    went_out = _figures_section('Costs', _spending_lines(), costs, 'Total costs')
    profit = _figures_section(
        'Profit or loss', (('income', 'Income'), ('costs', 'Costs'), ('queue', 'Workday lines not settled yet')),
        {key: {'income': came_in.total.cells[key], 'costs': went_out.total.cells[key], **queue[key]} for key in periods},
        'Profit or loss')
    made = profit.total.cells

    stats = [Stat(label, cells['current'], _compared_words(cells, earlier), tone=tone) for label, cells, tone in (
        ('Income', came_in.total.cells, 'text-success'), ('Costs', went_out.total.cells, 'text-danger'),
        ('Profit' if made['current'] >= 0 else 'Loss', made, 'text-success' if made['current'] >= 0 else 'text-danger'))]

    notes = ["The whole club, Event Production and Projection together.",
             "Income is what came in, plus the change in what clients and SGA owe, less the change in budget money that "
             "goes back to SGA. So a bill counts in the year of the bill, whenever it is paid, and SGA's money in the "
             "year it was spent.",
             "Costs are spending that has reached Workday, net of refunds. Encumbrances that have not been charged yet "
             "are not counted."]
    warnings = []
    count, left = _unfiled(period)
    if count:
        warnings.append("%s from these dates %s not settled yet, %s net. The profit counts %s, on a row of %s own."
                        % (plural(count, 'Workday line', 'Workday lines'), 'is' if count == 1 else 'are', _dollars(left),
                           'it' if count == 1 else 'them', 'its' if count == 1 else 'their'))
    for account in club.year.accounts:
        warnings += _workday_checks(account)[1]
    warnings += _unassigned_warning(club.books.unassigned_lines)
    warnings += _part_before_the_books(list(periods.values())[1:], start)
    agrees, differs = club.check(period, made['current'])
    return Report('profit-and-loss', 'Profit and loss', period.label, period.dates, period.file_part,
                  _compared_columns(period, earlier, full), [came_in, went_out, profit], stats,
                  notes + agrees + _not_compared(skipped, start), warnings + differs, notice=NO_DEPRECIATION)


def balance_sheet(fiscal_year, today=None):
    """
    What the whole club has on the last day of a year, or today while it runs,
    beside the night before the year began: cash and what is owed to LNL, less
    what goes back to SGA. The change is the year's profit.
    """
    club = _WholeClub(fiscal_year, today or timezone.localdate())
    year = club.year
    period = Period(year.first, year.last, fiscal_year, to_date=not year.year_over)
    if club.books.start is None or year.before_books:
        return _before_the_books('balance-sheet', 'Balance sheet', period)
    before, after = club.ends(period)

    def cells(words, keys):
        """ A row's figures: these keys added up at each end, and the change. """
        now, then = _added(after[key] for key in keys), _added(before[key] for key in keys)
        return {'line': words, 'closing': known(now), 'opening': known(then), 'change': known(_less(now, then))}

    cash = [account.code for account in year.accounts]
    words = {**{code: '%s cash' % code for code in cash}, **{key: label for key, label, _ in OWED_LINES}}
    has, owes = cash + ['clients', 'sga'], ['budget'] + ['overpaid'] * bool(before['overpaid'] or after['overpaid'])
    left = cells('What LNL has, less what it owes', has + owes)
    sections = [Section(title, [Row(cells(words[key], [key])) for key in keys], Row(cells(total, keys)))
                for title, keys, total in (('What LNL has', has, 'Total LNL has'), ('What LNL owes', owes, 'Total LNL owes'))]
    sections.append(Section('What is left', [], Row(left)))

    on = date_words(year.last)
    stats = [Stat('What is left', left['closing'], 'without its gear'),
             Stat('Cash', known(_added(after[code] for code in cash)), 'on %s' % on),
             Stat('Owed to LNL', after['clients'] + after['sga'], '%s from clients, %s from SGA'
                  % (_dollars(after['clients']), _dollars(after['sga']))),
             Stat('Owed to SGA', after['budget'] + after['overpaid'], '%s of its budget, %s paid back too much'
                  % (_dollars(-after['budget']), _dollars(-after['overpaid'])))]

    notes = ["The whole club, Event Production and Projection together.",
             "Cash is an account's Workday balance and every line imported since, settled or not. Clients owe on each bill "
             "from its date until it is paid. SGA owes what was charged to funding requests and not paid back, and "
             "gets back whatever of its budget isn't spent.",
             "Bills for events before the books start (%s) are left out." % date_words(club.books.start)]
    warnings = club.not_known()
    count, unsettled = _unfiled(Period(club.books.start, year.last))
    if count:
        warnings.append("%s not settled yet, %s net. The cash counts %s, but what SGA owes or gets back may change."
                        % (plural(count, 'Workday line is', 'Workday lines are'), _dollars(unsettled),
                           'it' if count == 1 else 'them'))
    for account in year.accounts:
        agree, differ = _workday_checks(account)
        notes, warnings = notes + agree, warnings + differ
    warnings += _unassigned_warning(club.books.unassigned_lines)
    agrees, differs = club.check(period, sum((sum(part.values(), ZERO) for part in club.moved(period)), ZERO))
    return Report('balance-sheet', 'Balance sheet', 'As of %s' % on, '', period.file_part,
                  [Column('line', 'Line'), Column('closing', on, Column.MONEY),
                   Column('opening', date_words(max(year.first, club.books.start) - balances.ONE_DAY), Column.MONEY),
                   Column('change', 'Change', Column.MONEY, signed=True)],
                  sections, stats, notes + agrees, warnings + differs, notice=NO_DEPRECIATION)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

#: Who an event was for, in the order the tables come.
EVENT_SECTIONS = (
    (ClientType.DEPARTMENT, 'Departments and outside clients'),
    (ClientType.STUDENT_ORG, 'Student organizations'),
    (ClientType.INTERNAL, "LNL's own events"),
    (ClientType.UNKNOWN, 'Client not on file'),
)


def _event_cells(row):
    """ One event's figures as report cells. """
    return {
        'billed': row['billed'],
        'received': row['received'],
        'costs': _outgoing(row['costs']),
        'sga': _outgoing(row['sga_funded']),
        'margin': row['margin'],
        'margin_percent': row['margin_percent'],
    }


def _event_columns():
    """ What the Events report says about each event. """
    return [
        Column('event', 'Event'),
        Column('date', 'Date', Column.DATE),
        Column('client', 'Client'),
        Column('billed', 'Billed', Column.MONEY, title="The latest bill, or the event's share "
                                                       "of a multi-bill"),
        Column('received', 'Received', Column.MONEY),
        Column('costs', 'Costs', Column.MONEY, title="Linked costs that reached Workday, net "
                                                     "of refunds"),
        Column('sga', 'Paid by SGA', Column.MONEY,
               title="The part of the costs charged to a funding request or the SGA budget"),
        Column('margin', 'Margin', Column.MONEY, colored=True,
               title="Received less the costs LNL paid itself"),
        Column('margin_percent', 'Margin %', Column.PERCENT),
        Column('flags', 'Flags'),
    ]


def _event_section(title, members):
    """ One client type's table: its events (P&L rows), earliest first, and what they add up to. """
    members.sort(key=lambda r: (r['event'].datetime_start, r['event'].pk))
    table = []
    for row in members:
        event = row['event']
        cells = _event_cells(row)
        cells.update({
            'event': event.event_name,
            'date': timezone.localtime(event.datetime_start).date(),
            'client': row['client'],
            'flags': '; '.join(text for _, text in row['flags']),
        })
        table.append(Row(cells, url=reverse('events:detail', args=[event.pk]),
                         note='share of a multi-bill' if row['billed_source'] == 'multibill'
                         else '', event_id=event.pk))
    totals = event_pnl_totals(members)
    total = {'event': 'Total, %s' % plural(totals['events'], 'event', 'events'),
             'billed': totals['billed'], 'received': totals['received'],
             'costs': _outgoing(totals['costs']), 'sga': _outgoing(totals['sga_funded']),
             'margin': totals['margin'],
             'margin_percent': (percent(totals['margin'], totals['received'])
                                if totals['received'] > 0 else None)}
    return Section(title, table, Row(total))


def _event_stats(rows):
    """ The headline figures of the Events report, across every event on it. """
    totals = event_pnl_totals(rows)
    billed_rows = [r for r in rows if r['billed'] is not None]
    billed_received = sum((r['received'] for r in billed_rows), ZERO)
    billed_margin = sum((r['margin'] for r in billed_rows), ZERO)
    hired = [r for r in rows if r['rentals_billed'] or r['passthrough_cost']]
    stats = [
        Stat('Events', totals['events'], '%s billed' % len(billed_rows), kind=Column.NUMBER),
        Stat('Received', totals['received'], 'of %s billed' % _dollars(totals['billed']),
             tone='text-success'),
        Stat("LNL's costs", _outgoing(totals['lnl_costs']),
             '%s more paid by SGA' % _dollars(totals['sga_funded']) if totals['sga_funded']
             else 'none paid by SGA', tone='text-danger'),
        Stat('Margin', totals['margin'], '%s lost money' % plural(totals['losses'], 'event', 'events'),
             tone='text-success' if totals['margin'] >= 0 else 'text-danger'),
    ]
    if billed_received > 0:
        stats.append(Stat('Margin on billed events', percent(billed_margin, billed_received),
                          'of what billed events brought in', kind=Column.PERCENT))
    if hired:
        under = sum(1 for r in hired if 'rental_under_billed' in r['flag_keys'])
        stats.append(Stat('Sub-rentals', _outgoing(sum((r['passthrough_cost'] for r in hired), ZERO)),
                          'cost LNL, against %s billed for it%s'
                          % (_dollars(sum((r['rentals_recovered'] for r in hired), ZERO)),
                             '; %s under-billed' % under if under else '')))
    return stats


def event_report(period, is_projection=None, today=None):
    """
    Every event that ran in the period: billed, received, what it cost, and
    who paid for that, grouped by who the client was.

    Events that ran before the books start are left out, because their
    payments were never imported and every one of them would look unpaid.
    """
    today = today or timezone.localdate()
    start = books_start_date()
    rows = event_pnl_rows(None, is_projection, include_unlinked=True, since=start,
                          between=(period.first, period.last) if period.is_bounded else None,
                          today=today)

    # A row carries its client type as the words for it, so the tables are
    # keyed by those words and titled from EVENT_SECTIONS.
    grouped = OrderedDict((activity.CLIENT_GROUPS[kind], []) for kind, _ in EVENT_SECTIONS)
    for row in rows:
        grouped.setdefault(row['client_type'], []).append(row)
    by_label = {activity.CLIENT_GROUPS[kind]: title for kind, title in EVENT_SECTIONS}
    sections = [_event_section(by_label.get(label, label), members)
                for label, members in grouped.items() if members]

    notes = ["An event belongs to the period it ran in, and every entry linked to it counts, "
             "whenever it landed.",
             "Billed is the latest bill, since a re-issued bill replaces the one before. A "
             "multi-bill is shared between its events by what each would have cost alone.",
             "A cost charged to a funding request or the SGA budget is paid by SGA. It is shown, "
             "but not counted against the margin. From FY27 an SGA-funded show is charged "
             "only for its sub-rentals and one-off charges."]
    if start is not None:
        notes.append("Events before the books start (%s) are left out: their payments were "
                     "never imported." % date_words(start))
    if is_projection is not None:
        notes.append("Only films. Every entry linked to one counts, on either side." if is_projection else
                     "Films are left out. Every entry linked to the other events counts, on either side.")

    return Report('events', 'Events', period.label, period.dates, period.file_part,
                  _event_columns(), sections, _event_stats(rows), notes)


# ---------------------------------------------------------------------------
# What LNL is owed
# ---------------------------------------------------------------------------

#: Age bands, by days owed: up to 30, up to 60, up to 90, and older.
AGE_BANDS = ((30, '0-30 days'), (60, '31-60 days'), (90, '61-90 days'), (None, 'Over 90 days'))


def age_band(days):
    """ The band a debt ``days`` old falls in, or ``None`` when its age is unknown. """
    if days is None:
        return None
    for limit, label in AGE_BANDS:
        if limit is None or days <= limit:
            return label
    return None


def _owed_columns():
    """ What Owed to LNL says about each debt. """
    return [
        Column('who', 'Owed by'),
        Column('what', 'For'),
        Column('since', 'Owed since', Column.DATE,
               title="SGA: the oldest spending it has not paid for. A client: the date on "
                     "the bill."),
        Column('charged', 'Charged', Column.MONEY,
               title="SGA: spending that reached Workday, plus anything owed when the books "
                     "started. A client: the bill."),
        Column('paid', 'Paid', Column.MONEY),
        Column('owed', 'Owed', Column.MONEY),
        Column('days', 'Days', Column.NUMBER),
        Column('age', 'Age'),
        Column('stage', 'Stage',
               title="A client: where the bill stands, as the Billing page shows it. Closed means the "
                     "event was closed with money still owed on it."),
    ]


def _owed_by_sga(receivables, is_projection):
    """
    ``(rows, overpaid)``: a row for each funding request SGA still owes on, longest owed first, and the
    :func:`~finance.calculators.sga_receivables` items for the ones it has paid too much for.
    """
    rows, overpaid = [], []
    for item in receivables['rows']:
        request = item['request']
        if is_projection is not None and request.is_projection != is_projection:
            continue
        if item['awaiting'] < 0:
            overpaid.append(item)
            continue
        label = ('%s %s' % (request.reference, request.name)).strip()
        rows.append(Row({
            'who': 'SGA', 'what': label, 'since': known(item['since']),
            'charged': money(request.owed_at_books_start) + request.total_charged,
            'paid': request.total_received, 'owed': item['awaiting'],
            'days': known(item['days']), 'age': known(age_band(item['days'])),
        }, url=reverse('finance:fr-detail', args=[request.pk]), link='what',
            note=short_year(request.fiscal_year) + (' (closed)' if request.closed else ''),
            projection=request.is_projection))
    rows.sort(key=lambda r: -(r.cells['days'] if r.cells['days'] is not UNKNOWN else 0))
    return rows, overpaid


def _owed_by_clients(owing):
    """
    A row for each bill still owed on (:func:`~finance.calculators.billing_receivables`), with the stage it
    is at.
    """
    # Every bill's emails at once, for the stage each is at. On the bills themselves: the rows' events have
    # theirs as plain lists (calculators.event_pnl_rows), which a prefetch through the event would pass by.
    bills = [row['bill'] for row in owing]
    prefetch_related_objects([bill for bill in bills if isinstance(bill, Billing)], 'billingemail_set')
    prefetch_related_objects([bill for bill in bills if isinstance(bill, MultiBilling)], 'multibillingemail_set', 'org')
    rows = []
    for row in owing:
        event = row['event']
        bill = row['bill']
        stage = stage_of(event, bill)
        payer = payer_of(event)  # who the bill is to, which on a multi-bill need not be the event's client
        rows.append(Row({
            'who': payer.retname if payer else 'No client on file', 'what': event.event_name,
            'since': known(getattr(bill, 'date_billed', None)), 'charged': row['billed'],
            'paid': row['received'], 'owed': row['owed'], 'days': known(row['days_owed']),
            'age': known(age_band(row['days_owed'])),
            'stage': STAGES[stage] if stage else ('Closed' if event.closed else ''),
        }, url=reverse('events:detail', args=[event.pk]), link='what',
            note=row['client_type'], event_id=event.pk))
    return rows


def _owed(rows):
    """ What the rows of Owed to LNL add up to. """
    return sum((row.cells['owed'] for row in rows), ZERO)


def owed_to_lnl(is_projection=None, today=None):
    """
    Everything LNL is owed today, and how long it has been owed: SGA for each
    funding request's spending, and clients for each bill, with the stage the
    bill is at (see :mod:`finance.billing`).
    """
    today = today or timezone.localdate()
    # One price for each event, for the bills and for the statement SGA's debt is checked against.
    prices = activity.Prices()
    owing = billing_receivables(is_projection, today=today, prices=prices)
    receivables = sga_receivables(today, balances.statement(current_fiscal_year(), balances.Books(prices), today))
    sga_rows, overpaid = _owed_by_sga(receivables, is_projection)
    client_rows = _owed_by_clients(owing)

    sections = [
        Section('SGA: funding requests', sga_rows, Row({'who': 'Total owed by SGA', 'owed': _owed(sga_rows)}),
                empty="SGA owes nothing: every request's spending has been repaid."),
        Section('Clients: event bills', client_rows,
                Row({'who': 'Total owed by clients', 'owed': _owed(client_rows)}), empty="Nothing owed."),
    ]

    everything = sga_rows + client_rows
    stats = [Stat('Owed to LNL', _owed(everything), '%s from SGA, %s from clients'
                  % (_dollars(_owed(sga_rows)), _dollars(_owed(client_rows))), tone='text-warning')]
    for limit, label in AGE_BANDS:
        amount = _owed([row for row in everything if row.cells['age'] == label])
        stats.append(Stat(label, amount, tone='text-danger' if limit is None and amount else ''))

    notes = ["As of %s. SGA is aged from the oldest spending it has not yet paid for, since "
             "it repays spending in order; a client from the date on the bill."
             % date_words(today)]
    start = books_start_date()
    if start is not None:
        notes.append("Bills for events before the books start (%s) are left out: their "
                     "payments were never imported." % date_words(start))
    if _partition_words(is_projection):
        notes.append(_partition_words(is_projection))
    warnings = ["SGA has paid %s more than was spent on %s %s. LNL may be asked to return it."
                % (_dollars(-item['awaiting']), item['request'].reference, item['request'].name)
                for item in overpaid]
    if receivables['difference'] and is_projection is None:
        warnings.append("The requests say SGA owes %s net, but the funding-request fund on the "
                        "balance page says %s. That is usually an opening balance entered on "
                        "one side only, or a year-end write-off."
                        % (_dollars(receivables['owed'] - receivables['overpaid']),
                           _dollars(receivables['fund_owed'])))

    return Report('owed-to-lnl', 'Owed to LNL', 'As of %s' % date_words(today), '',
                  today.isoformat(), _owed_columns(), sections, stats, notes, warnings)


# ---------------------------------------------------------------------------
# The Funding Request Report Form
# ---------------------------------------------------------------------------

#: The file types the PDF takes, as a sentence says them.
RECEIPT_TYPES = "PDFs, and JPEG, PNG, GIF, BMP, TIFF and WebP images"


def _purchase_columns(*amounts):
    """ What both forms list about each purchase, then their own ``amounts``. """
    return [Column('receipt', 'Receipt', Column.NUMBER),
            Column('date', 'Date', Column.DATE),
            Column('payee', 'Paid to'),
            Column('description', 'Description'),
            Column('workday', 'Workday')] + list(amounts)


def _purchase_row(purchase, also='', **amounts):
    """ One purchase on either form, red when SGA would refuse it for want of a receipt. """
    missing = purchase.receipt is None and not purchase.is_refund
    notes = []
    if purchase.is_refund:
        notes.append('Refund')
    elif missing:
        notes.append('No receipt')
    elif purchase.receipt.from_encumbrance:
        notes.append("Receipt from the encumbrance: check it isn't a quote")
    if also:
        notes.append(also)
    return Row(dict(amounts,
                    receipt=purchase.receipt.number if purchase.receipt is not None else None,
                    date=purchase.date,
                    payee=purchase.payee,
                    description=purchase.description or '(no description)',
                    workday=purchase.workday),
               url=purchase.entry.get_absolute_url(), note='; '.join(notes),
               tone='danger' if missing else '', link='description')


def _unsettled_warning(lines, what):
    """ The spending still in the queue, which won't be on the form until it is settled. """
    one = len(lines) == 1
    return ("%s %s %s still in the queue, %s in all. Settle %s, or %s won't be on the form."
            % (plural(len(lines), 'Workday line', 'Workday lines'), what, 'is' if one else 'are',
               _dollars(-sum((money(txn.net_amount) for txn in lines), ZERO)),
               'it' if one else 'them', 'it' if one else 'they'))


def _unusable_receipt(receipt, line=None, name_files=True):
    """
    The warning that a receipt is a kind of file the PDF can't take, led by its budget ``line`` when it has one. The
    file's name is for whoever may view uploaded receipts (``name_files``); anyone else is told its number.
    """
    named = '%s (%s)' % (receipt.number, receipt.name) if name_files else receipt.number
    words = ("receipt %s can't go into the PDF, which takes %s. Attach it again as a PDF or a JPEG, or send it "
             "to SGA as a separate file." % (named, RECEIPT_TYPES))
    return '%s: %s' % (line.label, words) if line is not None else words[:1].upper() + words[1:]


def _fr_warnings(fr, form, name_files=True):
    """ Everything that would get an item of the request refused, or leave one off the form. """
    warnings = []
    if form.missing:
        warnings.append(
            "%s no receipt, %s in all, marked in red below. SGA doesn't fund an item without "
            "proof of purchase: attach one on each entry's page."
            % (plural(len(form.missing), 'purchase has', 'purchases have'),
               _dollars(sum((purchase.amount for purchase in form.missing), ZERO))))
    if not fr.reference:
        warnings.append("The request has no SGA reference number, which SGA's form asks for. "
                        "Add it on the request's Edit page.")
    elif fr.is_unnumbered:
        warnings.append("SGA never gave this request a number, so the form says %s where SGA's "
                        "form asks for it. If SGA's form won't take that, ask SGA what to write."
                        % fr.reference)
    if not fr.date_approved:
        warnings.append("The request has no approval date, which SGA's form asks for. Add it "
                        "on the request's Edit page.")
    for receipt in form.receipts:
        if not receipt.kind:
            warnings.append(_unusable_receipt(receipt, name_files=name_files))
        if receipt.from_encumbrance:
            warnings.append(
                "Receipt %s was attached to the encumbrance the purchase was logged as, which "
                "takes a receipt or a quote. Check it is a receipt: a quote isn't proof of "
                "purchase." % receipt.number)
    if form.unsettled:
        warnings.append(_unsettled_warning(form.unsettled, 'quoting %s' % fr.reference))
    if form.encumbered:
        warnings.append("%s is still encumbered on this request and isn't on the form: SGA "
                        "pays back only what has been spent." % _dollars(form.encumbered))
    for line, _, spent in form.lines:
        if line.amount_awarded is None:
            warnings.append("%s is pending SGA approval: it has no approved amount yet." % line.name)
        elif spent > line.amount_awarded:
            warnings.append("Spending on %s is %s over what SGA approved for it."
                            % (line.name, _dollars(spent - line.amount_awarded)))
    return warnings


def fr_report_form(fr, name_files=True):
    """
    The breakdown SGA asks for before it pays a request back: every purchase
    charged to the request, line by line, with the number of the receipt
    behind it; to check on screen before the PDF goes to SGA.

    :func:`finance.frrf.gather` decides what is on it. This lays it out, and
    warns about everything that would get an item refused or leave one off
    the form: a purchase with no receipt, a receipt the PDF cannot take or
    that may be a quote, spending still in the queue, and a request missing
    the number or the approval date SGA's form asks for. It warns and never
    leaves anything out: what to send is the Treasurer's decision.

    ``name_files`` is whether the reader may view uploaded receipts. Without it
    a warning names a receipt by its number and not by its file.
    """
    form = frrf.gather(fr)
    columns = _purchase_columns(Column('amount', 'Amount', Column.MONEY))
    sections = [Section(
        line.name, [_purchase_row(purchase, amount=purchase.amount) for purchase in purchases],
        Row({'description': ('Spent, of %s approved' % _dollars(line.amount_awarded)
                             if line.amount_awarded is not None
                             else 'Spent; this line is pending SGA approval'),
             'amount': spent}),
        empty='Nothing has been spent on this line.') for line, purchases, spent in form.lines]

    purchases = [purchase for purchase in form.purchases if not purchase.is_refund]
    stats = [
        Stat('Request ID', fr.reference or None,
             sub='Not numbered by SGA' if fr.is_unnumbered else fr.approving_body,
             kind=Column.TEXT),
        Stat('Date approved', date_words(fr.date_approved) if fr.date_approved else None,
             kind=Column.TEXT),
        Stat('Amount approved', fr.total_awarded),
        Stat('Total spent', form.total_spent, sub='what SGA is asked to pay back'),
        Stat('Receipts', len(form.receipts), kind=Column.NUMBER,
             sub='%s of %s with one' % (len(purchases) - len(form.missing),
                                        plural(len(purchases), 'purchase', 'purchases')),
             tone='text-danger' if form.missing else ''),
    ]

    notes = [
        "Every purchase charged to one of the request's lines that has reached Workday, "
        "settled or not, with refunds taken off. What is only encumbered is left out: SGA "
        "pays back only what has been spent.",
        "Receipts are numbered in the order the breakdown first reaches them. A purchase's "
        "receipt is the one attached to its entry, or else to another entry on the same "
        "Workday line, or else to the encumbrance it was logged as.",
        "The PDF for SGA has this breakdown first, then every receipt in number order, each "
        "page labeled with its number. It takes %s." % RECEIPT_TYPES,
        "Submit it on myWPI: the Student Government Association's page, Surveys, then "
        "Funding Request Report Form.",
    ]
    return Report('fr-report-form', 'Funding Request Report Form', fr.short_label, '',
                  form.file_part, columns, sections, stats, notes, _fr_warnings(fr, form, name_files))


def _budget_line_section(item):
    """ One budget line's payment request: its purchases, and what SGA's form asks for in the total. """
    rows = []
    for purchase in item.purchases:
        elsewhere = ''
        if purchase.charged_elsewhere and purchase.receipt is not None:
            elsewhere = ('The receipt is for %s: %s of it is charged elsewhere'
                         % (_dollars(purchase.receipt_total), _dollars(purchase.charged_elsewhere)))
        rows.append(_purchase_row(purchase, also=elsewhere, sga=purchase.sga, group=purchase.group))
    line = item.line
    title = '%s%s' % ('%s · ' % line.number if line.number else '', line.name)
    if line.category_id:
        title += ' (%s)' % line.category.name
    return Section(title, rows, Row({
        'description': 'Last spent %s · %s undergraduates%s' % (
            date_words(item.last_date) if item.last_date else '—',
            line.undergraduates if line.undergraduates is not None else '?',
            ' · approved %s' % _dollars(line.amount_awarded)
            if line.amount_awarded is not None else ''),
        'sga': item.sga,
        'group': item.group}))


def _budget_warnings(form, name_files=True):
    """ Everything that would get one of the budget's payment requests refused, or leave one unmade. """
    warnings = []
    if form.unspent:
        pronoun = 'it' if len(form.unspent) == 1 else 'them'
        warnings.append(
            "%s nothing spent on %s, so no payment request can be made for %s, and SGA cuts a "
            "line with none from next year's budget: %s."
            % (plural(len(form.unspent), 'approved line has', 'approved lines have'), pronoun, pronoun,
               ', '.join(item.line.label for item in form.unspent)))
    missing = [p for item in form.lines for p in item.missing]
    if missing:
        warnings.append(
            "%s no receipt, %s in all, marked in red below. SGA needs receipts matching the money "
            "spent: attach one on each entry's page."
            % (plural(len(missing), 'purchase has', 'purchases have'),
               _dollars(sum((p.amount for p in missing), ZERO))))
    no_count = [item for item in form.spent_lines if item.line.undergraduates is None]
    if no_count:
        warnings.append("%s say how many undergraduates benefited, which SGA asks for: %s."
                        % (plural(len(no_count), "line doesn't", "lines don't"),
                           ', '.join(item.line.label for item in no_count)))
    unnumbered = [item for item in form.spent_lines if not item.line.number]
    if unnumbered:
        warnings.append("%s no Request ID, which SGA's form names the line by: %s. Add it on "
                        "the budget's Edit page."
                        % (plural(len(unnumbered), 'line with spending has',
                                   'lines with spending have'),
                           ', '.join(item.line.name for item in unnumbered)))
    elsewhere = [p for item in form.lines for p in item.mismatched]
    if elsewhere:
        warnings.append("%s a receipt that also covers money charged to something else, so it "
                        "won't match the SGA money and group funds on the form. Say so to SGA, "
                        "or attach a receipt for this part only."
                        % plural(len(elsewhere), 'purchase has', 'purchases have'))
    for item in form.lines:
        for receipt in item.receipts:
            if not receipt.kind:
                warnings.append(_unusable_receipt(receipt, item.line, name_files))
        if item.line.amount_awarded is not None and item.sga > item.line.amount_awarded:
            warnings.append("Spending on %s is %s over what SGA approved for it."
                            % (item.line.label, _dollars(item.sga - item.line.amount_awarded)))
    if form.unsettled:
        warnings.append(_unsettled_warning(form.unsettled, 'of this budget'))
    if form.encumbered:
        warnings.append("%s is still encumbered on this budget and isn't on the form: only what "
                        "has been spent is." % _dollars(form.encumbered))
    return warnings


def budget_report_form(budget, form=None, name_files=True):
    """
    SGA's proof of spending for a budget: one payment request for each line
    item, with what SGA's form asks for (what it was used for, SGA money
    and group funds spent, the last day of spending and the
    undergraduates who benefited) and every purchase under it with its own
    amounts, date and receipt, as it is not known whether SGA wants a request
    per line or per purchase.

    :func:`finance.brf.gather` decides what is on it. Lines nothing was bought
    on come first, as a warning: SGA cuts a line with no payment request from
    next year's budget. Like the FR Report Form it warns and leaves nothing
    out, and ``name_files`` is whether the reader may view uploaded receipts.
    """
    form = form or brf.gather(budget)
    columns = _purchase_columns(
        Column('sga', 'SGA money', Column.MONEY),
        Column('group', 'Group funds', Column.MONEY,
               title="The rest of the same Workday line, charged to money that carries "
                     "forward (Legacy, the mandatory transfer)"))

    sections = []
    if form.unspent:
        unspent_columns = [Column('number', 'Request ID'), Column('line', 'Line'),
                           Column('approved', 'Approved', Column.MONEY)]
        sections.append(Section(
            'Nothing spent yet: SGA cuts these lines from next year\'s budget',
            [Row({'number': item.line.number or None, 'line': item.line.name,
                  'approved': item.line.amount_awarded}, tone='danger', link='line')
             for item in form.unspent],
            columns=unspent_columns))

    sections += [_budget_line_section(item) for item in form.lines if item.purchases]

    purchases = [p for item in form.lines for p in item.purchases if not p.is_refund]
    missing = [p for item in form.lines for p in item.missing]
    approved_lines = [item for item in form.lines if item.line.amount_awarded]
    stats = [
        Stat('Approved', budget.total_awarded if budget.approved_known else UNKNOWN),
        Stat('SGA money spent', form.sga),
        Stat('Group funds spent', form.group),
        Stat('Line items', len(form.spent_lines), kind=Column.NUMBER,
             sub='%s of %s approved with spending' % (
                 len([item for item in approved_lines if item.spent_on]), len(approved_lines)),
             tone='text-danger' if form.unspent else ''),
        Stat('Receipts', form.receipt_count, kind=Column.NUMBER,
             sub='%s of %s with one' % (len(purchases) - len(missing),
                                        plural(len(purchases), 'purchase', 'purchases')),
             tone='text-danger' if missing else ''),
    ]

    notes = [
        "One payment request a line item, as SGA asks, with every purchase under it: whether "
        "SGA wants a request per line or per purchase isn't known, so both are here.",
        "Every purchase charged to one of the budget's lines that has reached Workday, settled "
        "or not, with refunds taken off. What is only encumbered is left out.",
        "Group funds are the rest of the same Workday line charged to money that carries "
        "forward, such as Legacy: the club's own money spent on the same purchase.",
        "The date spent is the last day of spending on the line, as SGA's form asks.",
        "Receipts are numbered line by line, as each line's PDF stands on its own. A "
        "purchase's receipt is the one attached to its entry, or else to another entry on the "
        "same Workday line, or else to the encumbrance it was logged as. The PDFs take %s."
        % RECEIPT_TYPES,
    ]
    return Report('budget-report-form', 'Budget Report Form', budget.name, '',
                  form.file_part, columns, sections, stats, notes, _budget_warnings(form, name_files))


# ---------------------------------------------------------------------------
# Overrides
# ---------------------------------------------------------------------------

def _override_record(override):
    """ ``(words, url)`` for the record an override is on. """
    record = override.record
    if record is None:
        return "%s (since removed)" % override.content_type.name, None
    if isinstance(record, ParsedTransaction):
        what = record.description or (record.parent_transaction.payee
                                      if record.parent_transaction_id else '')
        return ("Entry #%s: %s%s" % (record.pk, what + ', ' if what else '',
                                     _dollars(record.amount)), record.get_absolute_url())
    if isinstance(record, FRLineItem):
        return ("%s, a line of %s" % (record.label, record.funding_request.short_label),
                record.funding_request.get_absolute_url())
    if isinstance(record, FundingRequest):
        return record.short_label, record.get_absolute_url()
    if isinstance(record, Billing):
        return ("The bill for %s" % record.event.event_name,
                reverse('events:detail', args=(record.event_id,)) + '#billing')
    if isinstance(record, MultiBilling):
        return record.display_name, reverse('finance:multibill-detail', args=(record.pk,))
    if isinstance(record, MultiBillingCharge):
        bill = record.multibilling
        return ("%s, a charge on %s" % (record.description, bill.display_name),
                reverse('finance:multibill-detail', args=(bill.pk,)))
    if isinstance(record, FundTransfer):
        return ("Transfer on %s, %s" % (date_words(record.date), record),
                '%s?fy=%s' % (reverse('finance:balances'), record.fiscal_year))
    url = record.get_absolute_url() if hasattr(record, 'get_absolute_url') else None
    return str(record), url


def overrides_report():
    """
    Every check a save went past, and why (:mod:`finance.checks`): first those
    still in effect, then those a later save made unnecessary or whose record
    is gone, and last the Workday lines that were removed, if any.
    """
    columns = [
        Column('saved', 'Saved on', Column.DATE),
        Column('record', 'On'),
        Column('rule', 'Check', wraps=True),
        Column('said', 'What the page said', wraps=True),
        Column('reason', 'Why', wraps=True),
        Column('by', 'By'),
        Column('cleared', 'No longer needed', Column.DATE,
               title="When a later save stopped tripping the check."),
    ]
    current, cleared, removed = [], [], []
    for override in (RuleOverride.objects.select_related('content_type', 'created_by')
                     .prefetch_related('record')):
        if override.rule == 'line-removed':
            # The line is gone; what it was is the message.
            words, url = override.message, None
        else:
            words, url = _override_record(override)
        by = override.created_by
        row = Row({'saved': timezone.localtime(override.created_on).date(),
                   'record': words,
                   'rule': RULES.get(override.rule, override.rule),
                   'said': override.message,
                   'reason': override.reason,
                   'by': (by.get_full_name() or by.get_username()) if by is not None else None,
                   'cleared': (timezone.localtime(override.cleared_on).date()
                               if override.cleared_on else None)},
                  url=url, link='record')
        if override.rule == 'line-removed':
            removed.append(row)
            continue
        # One on a record since deleted (a charge taken off its bill) has
        # nothing left to be in effect on.
        (current if override.in_effect and override.record is not None else cleared).append(row)
    sections = [
        Section('In effect', current, empty="None in effect."),
        Section('No longer needed', cleared,
                empty="None yet."),
    ]
    if removed:
        sections.append(Section('Workday lines removed', removed))
    return Report('overrides', 'Overrides', 'Every one so far', '', 'all', columns, sections,
                  stats=[Stat('In effect', len(current), kind=Column.NUMBER),
                         Stat('No longer needed', len(cleared), kind=Column.NUMBER)],
                  notes=["Finance lets whoever is making a change save past a check (a rule "
                         "about how things normally go) when they say why. Each time is "
                         "listed here."])


# ---------------------------------------------------------------------------
# The list the Reports page shows
# ---------------------------------------------------------------------------

#: ``slug: (title, what it answers, what period it takes)``. The period is
#: ``'range'`` for a fiscal year or any dates, ``'year'`` for a fiscal year
#: only, ``'today'`` for a report that is always as of today, ``'request'``
#: for one funding request, whenever its spending was, and ``'budget'`` for
#: one budget, the same way.
#: The order here is the order the Reports tab lists them in. What LNL did, whoever paid, is in analytics' reports
#: (``analytics/reports.py``), and the two that were here send people there (``views.reports.MOVED``).
REPORTS = OrderedDict((
    ('income-and-spending', ("Income and spending",
                             "What came in and what went out, beside the same dates a year "
                             "earlier.", 'range')),
    ('profit-and-loss', ("Profit and loss",
                         "What the club made or lost in a year, with bills and SGA's money in the year they belong to. "
                         "Without depreciation.", 'year')),
    ('balance-sheet', ("Balance sheet",
                       "What the club has and owes at the end of a year or today. Without its gear.", 'year')),
    ('fund-balances', ("Fund balances",
                       "What each fund held, what moved, and what carries forward or goes back "
                       "to SGA.", 'year')),
    ('events', ("Events",
                "Each event's billing, payments, costs and margin, by client type.", 'range')),
    ('owed-to-lnl', ("Owed to LNL",
                     "What SGA and each client owe, and for how long.", 'today')),
    ('fr-report-form', ("Funding Request Report Form",
                        "Every purchase charged to a request, with its receipt, as the PDF SGA "
                        "asks for.", 'request')),
    ('budget-report-form', ("Budget Report Form",
                            "A payment request for each budget line, with its purchases and "
                            "receipts, as a PDF a line or a zip of them all.", 'budget')),
    ('overrides', ("Overrides",
                   "Every time someone saved past a check, and why.", 'today')),
))
