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
for events and what LNL is owed, :mod:`finance.activity` for the work LNL did
(read from the events app, not the ledger), :mod:`finance.frrf` for a funding
request's purchases and their receipts, which it also makes into the PDF SGA
asks for. The one report that groups
ledger entries itself, :func:`income_and_spending`, does so by the rules the
dashboard uses: income is money in that is not a refund, spending is net of
refunds, and money SGA took back undoes a reimbursement rather than being
spent.

To add a report: write a function here that returns a :class:`Report`, list
it in :data:`REPORTS`, and give it a branch in
:func:`finance.views.reports.report`.
"""
import csv
import datetime
import io
import re
from collections import OrderedDict, defaultdict

from django.db.models import Q, Sum, prefetch_related_objects
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from events import terms

from finance import activity, balances, brf, frrf
from finance.billing import STAGES, stage_of
from finance.calculators import (percent, billing_receivables, event_pnl_rows,
                                 event_pnl_totals, multibill_income, sga_receivables)
from finance.filters import plausible_year
from finance.models import (ZERO, ClientType, FiscalYearClose, FundBehaviour, ParsedTransaction,
                            RevenueSource, SpendCategory, WorkdayTransaction, books_start_date,
                            client_type_for, current_fiscal_year, dollars, fiscal_year_bounds, money,
                            source_given_back)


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
    """

    def __init__(self, cells, url=None, note='', tone='', link=None, event_id=None):
        self.cells = cells
        self.url = url
        self.note = note
        self.tone = tone
        self.link = link
        self.event_id = event_id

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
        self.tone = 'text-muted' if tone and kind == Column.MONEY and value == 0 else tone


class Report:
    """
    A finished report: everything the page and the CSV need, and nothing else.

    ``period`` is the words for what the report covers ("FY27 to date"), and
    ``dates`` the dates themselves; ``file_part`` is the same thing as it goes
    into a file name. ``warnings`` are things that make a figure incomplete;
    ``notes`` say how the figures were reached.
    """

    def __init__(self, slug, title, period, dates, file_part, columns, sections, stats=(),
                 notes=(), warnings=()):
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

    A report with more than one table gets a first column naming the table
    each line is from, so the whole thing still filters and pivots as one
    sheet. Tables with columns of their own cannot share a header, so each is
    written as a block instead: its title, its header and its rows, then a
    blank line. It starts with a byte-order mark: without one Excel reads the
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

    if any((section.columns or report.columns) is not report.columns
           for section in report.sections):
        for section in report.sections:
            writer.writerow([csv_cell(section.title)])
            writer.writerow([c.label for c in (section.columns or report.columns)])
            writer.writerows(lines(section))
            writer.writerow([])
        return out.getvalue()

    several = len(report.sections) > 1
    writer.writerow((['Section'] if several else []) + [c.label for c in report.columns])
    for section in report.sections:
        for cells in lines(section):
            writer.writerow(([csv_cell(section.title)] if several else []) + cells)
    return out.getvalue()


# ---------------------------------------------------------------------------
# The stretch of time a report covers
# ---------------------------------------------------------------------------

def short_year(fiscal_year):
    """ ``2027`` as ``FY27``. """
    return 'FY%02d' % (fiscal_year % 100)


def _day(value):
    """ A date as the app writes it everywhere else. """
    return date_format(value, 'M j, Y')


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
        return '%s – %s' % (_day(self.first), _day(self.last))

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

#: The three kinds of event billing, in the order they are listed.
EVENT_BILLING_LINES = (
    (ClientType.DEPARTMENT, 'Event billing: departments'),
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


def _money_in(entries):
    """
    ``({line key: amount}, taken back)`` for the money that came in.

    Event billing is split by who paid, which is the events app's answer, not
    the ledger's. Money that went back to SGA is netted off the income it
    undoes (a budget's deposit, a request's reimbursement) not spending.
    """
    from events.models import BaseEvent

    out = defaultdict(lambda: ZERO)
    income = entries.filter(amount__gt=0, refund_of__isnull=True)

    by_event = defaultdict(lambda: ZERO)
    for row in (income.filter(linked_event__isnull=False)
                .values('linked_event').annotate(t=Sum('amount'))):
        by_event[row['linked_event']] += money(row['t'])
    # A multi-bill's payment, by each event's share, as if split by hand.
    for _, event, share in multibill_income(income):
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
    from finance.filters import PARTITION_EVENT, PARTITION_PROJECTION, FilterState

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


def income_and_spending(period, is_projection=None, fund=None):
    """
    What came in and what went out over the period, set beside the same dates
    a year earlier, and, while a year is still running, beside the whole of
    the last one, which is what a budget for next year would start from.
    """
    start = books_start_date()
    earlier = period.year_earlier()
    full = period.previous_full_year()
    # A comparison wholly before the books start would be a column of zeros
    # and a "change" equal to this year: worse than no comparison at all.
    skipped = [stretch for stretch in (earlier, full)
               if stretch is not None and start is not None and stretch.last < start]
    if earlier in skipped:
        earlier = None
    if full in skipped:
        full = None
    periods = [('current', period)]
    if earlier is not None:
        periods.append(('earlier', earlier))
    if full is not None:
        periods.append(('full', full))

    figures = {}
    taken_back = ZERO
    for key, stretch in periods:
        entries = _filed(stretch, is_projection, fund)
        money_in, taken = _money_in(entries)
        figures[key] = (money_in, _money_out(entries))
        if key == 'current':
            taken_back = taken

    columns = [Column('line', 'Line'), Column('current', period.label, Column.MONEY)]
    if earlier is not None:
        columns += [Column('earlier', earlier.label, Column.MONEY),
                    Column('change', 'Change', Column.MONEY, signed=True,
                           title="This period less the same dates a year earlier")]
    if full is not None:
        columns.append(Column('full', full.label, Column.MONEY))

    def section(title, lines, side, total_label):
        rows = []
        totals = defaultdict(lambda: ZERO)
        for line_key, label in lines:
            cells = {'line': label}
            for key, _ in periods:
                cells[key] = figures[key][side].get(line_key, ZERO)
                totals[key] += cells[key]
            if not any(cells[key] for key, _ in periods):
                continue
            if earlier is not None:
                cells['change'] = cells['current'] - cells['earlier']
            rows.append(Row(cells))
        total = {'line': total_label}
        total.update(totals)
        for key, _ in periods:
            total.setdefault(key, ZERO)
        if earlier is not None:
            total['change'] = total['current'] - total['earlier']
        return Section(title, rows, Row(total), empty="Nothing in this period.")

    money_in = section('Money in', _income_lines(), 0, 'Total money in')
    money_out = section('Money out', _spending_lines(), 1, 'Total money out')
    net = {'line': 'Money in less money out'}
    for key in [k for k, _ in periods] + (['change'] if earlier is not None else []):
        net[key] = money_in.total.cells[key] + money_out.total.cells[key]
    sections = [money_in, money_out, Section('Net', [], Row(net))]

    def compared(cells):
        """ The same figure a year earlier, as the line under a headline. """
        if earlier is None:
            return ''
        return '%s for %s' % (_dollars(cells['earlier']), earlier.label)

    stats = [
        Stat('Money in', money_in.total.cells['current'], compared(money_in.total.cells),
             tone='text-success'),
        Stat('Money out', money_out.total.cells['current'], compared(money_out.total.cells),
             tone='text-danger'),
        Stat('Net', net['current'], compared(net),
             tone='text-success' if net['current'] >= 0 else 'text-danger'),
    ]

    notes = ["Money in is income in the ledger: event billing, split by who was "
             "billed, and each other source. Money out is spending that has reached "
             "Workday, net of refunds, by spend category. Encumbrances that have not "
             "been charged yet are not counted.",
             "Each entry counts on its own date, so an event billed after it ran counts "
             "when the money arrived."]
    if taken_back:
        notes.append("Money in is after %s SGA took back, which undoes a reimbursement or a "
                     "budget deposit rather than being spending." % _dollars(taken_back))
    if fund is not None:
        notes.append("Only money in %s." % fund.name)
    if _partition_words(is_projection):
        notes.append(_partition_words(is_projection))

    warnings = []
    count, left = _unfiled(period, is_projection)
    if count:
        warnings.append("%s Workday line%s from these dates %s still not settled (%s "
                        "net), so %s not counted here yet."
                        % (count, '' if count == 1 else 's', 'is' if count == 1 else 'are',
                           _dollars(left), 'it is' if count == 1 else 'they are'))
    if start is not None:
        for _, stretch in periods[1:]:
            if stretch.is_bounded and stretch.first < start:
                warnings.append("The ledger starts on %s, so the %s column has nothing "
                                "from before then." % (_day(start), stretch.label))
    if skipped:
        notes.append("Nothing is compared with %s: the ledger starts on %s, after it ended."
                     % (' or '.join(stretch.label for stretch in skipped), _day(start)))

    return Report('income-and-spending', 'Income and spending', period.label, period.dates,
                  period.file_part + (('-' + fund.slug) if fund is not None else ''),
                  columns, sections, stats, notes, warnings)


def _dollars(value):
    """ A figure as words in a sentence, e.g. ``$1,250.00``, as the page writes it. """
    return dollars(money(value))


def _plural(count, one, many):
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
    for checkpoint in account.checkpoints:
        said, on = _dollars(checkpoint.checkpoint.balance), _day(checkpoint.checkpoint.as_of)
        if checkpoint.difference:
            warnings.append("%s: Workday said %s on %s, but the ledger makes it %s, %s "
                            "apart. Lines are missing or were imported twice."
                            % (account.code, said, on, _dollars(checkpoint.computed),
                               _dollars(abs(checkpoint.difference))))
        else:
            notes.append("%s: Workday said %s on %s, and the ledger agrees." % (account.code, said, on))
    if account.out_of_balance:
        warnings.append("%s's funds add up to %s less than its cash. That should never "
                        "happen; report it." % (account.code, _dollars(account.out_of_balance)))
    return notes, warnings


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
    moved, and what it means: the balance page, laid out to hand over.

    As on the page, money going out is below zero, so each row adds up across:
    opening, money in, money out and transfers come to the closing, and the
    closing and encumbrances to what is available.
    """
    today = today or timezone.localdate()
    year = balances.statement(fiscal_year, today=today)
    period = Period(year.first, year.last, fiscal_year, to_date=not year.year_over)

    columns = [
        Column('fund', 'Fund'),
        Column('kind', 'How it works'),
        Column('opening', 'Opening', Column.MONEY),
        Column('received', 'Money in', Column.MONEY),
        Column('spent', 'Money out', Column.MONEY, title="Net of refunds"),
        Column('transferred', 'Transfers', Column.MONEY, signed=True),
        Column('closing', 'Closing', Column.MONEY),
        Column('reserved', 'Encumbrances', Column.MONEY,
               title="Encumbered for purchases not yet charged"),
        Column('available', 'Available', Column.MONEY,
               title="Closing less encumbrances. A dash for a funding request, whose money "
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
                              'on %s' % _day(account.last)))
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
                     % (_day(year.books_start),
                        " The newest imported line is from %s." % _day(year.latest_line_date)
                        if year.latest_line_date else ''))
    if year.unassigned_lines:
        warnings.append("%s imported line%s carr%s no account code lnldb knows, so %s left "
                        "out." % (year.unassigned_lines,
                                  '' if year.unassigned_lines == 1 else 's',
                                  'ies' if year.unassigned_lines == 1 else 'y',
                                  'it is' if year.unassigned_lines == 1 else 'they are'))

    close = FiscalYearClose.objects.filter(fiscal_year=fiscal_year).first()
    if close is not None:
        changes = balances.drift(close, year)
        notes.append("%s was closed on %s." % (short_year(fiscal_year), _day(close.closed_on)))
        for code, what, then, now in changes:
            warnings.append("Changed since %s was closed: %s %s was %s, now %s."
                            % (short_year(fiscal_year), code, what, _dollars(then), _dollars(now)))

    return Report('fund-balances', 'Fund balances', period.label, period.dates,
                  period.file_part, columns, sections, stats, notes, warnings)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

#: Who an event was for, in the order the tables come.
EVENT_SECTIONS = (
    (ClientType.DEPARTMENT, 'Departments'),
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

    columns = [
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

    # A row carries its client type as the words for it, so the tables are
    # keyed by those words and titled from EVENT_SECTIONS.
    grouped = OrderedDict((ClientType(kind).label, []) for kind, _ in EVENT_SECTIONS)
    for row in rows:
        grouped.setdefault(row['client_type'], []).append(row)
    by_label = {ClientType(kind).label: title for kind, title in EVENT_SECTIONS}

    sections = []
    for label, members in list(grouped.items()):
        if not members:
            continue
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
        count = totals['events']
        total = {'event': 'Total, %s event%s' % (count, '' if count == 1 else 's'),
                 'billed': totals['billed'], 'received': totals['received'],
                 'costs': _outgoing(totals['costs']), 'sga': _outgoing(totals['sga_funded']),
                 'margin': totals['margin'],
                 'margin_percent': (percent(totals['margin'], totals['received'])
                                    if totals['received'] > 0 else None)}
        sections.append(Section(by_label.get(label, label), table, Row(total)))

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
        Stat('Margin', totals['margin'],
             '%s event%s lost money' % (totals['losses'], '' if totals['losses'] == 1 else 's'),
             tone='text-success' if totals['margin'] >= 0 else 'text-danger'),
    ]
    if billed_received > 0:
        stats.append(Stat('Margin on billed events', percent(billed_margin, billed_received),
                          'of what billed events brought in', kind=Column.PERCENT))
    if hired:
        under = sum(1 for r in hired if 'rental_under_billed' in r['flag_keys'])
        stats.append(Stat('Hired-in gear', _outgoing(sum((r['passthrough_cost'] for r in hired), ZERO)),
                          'cost LNL, against %s billed for it%s'
                          % (_dollars(sum((r['rentals_recovered'] for r in hired), ZERO)),
                             '; %s under-billed' % under if under else '')))

    notes = ["An event belongs to the period it ran in, and every entry linked to it counts, "
             "whenever it landed.",
             "Billed is the latest bill, since a re-issued bill replaces the one before. A "
             "multi-bill is shared between its events by what each would have cost alone.",
             "A cost charged to a funding request or the SGA budget is paid by SGA. It is shown, "
             "but not counted against the margin. From FY27 an SGA-funded show is charged "
             "only for its sub-rentals and one-off charges."]
    if start is not None:
        notes.append("Events before the books start (%s) are left out: their payments were "
                     "never imported." % _day(start))
    if is_projection is not None:
        notes.append("Only films. Every entry linked to one counts, on either side." if is_projection else
                     "Films are left out. Every entry linked to the other events counts, on either side.")

    return Report('events', 'Events', period.label, period.dates, period.file_part,
                  columns, sections, stats, notes)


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


def owed_to_lnl(is_projection=None, today=None):
    """
    Everything LNL is owed today, and how long it has been owed: SGA for each
    funding request's spending, and clients for each bill, with the stage the
    bill is at (see :mod:`finance.billing`).
    """
    today = today or timezone.localdate()
    columns = [
        Column('who', 'Owed by'),
        Column('what', 'For'),
        Column('since', 'Owed since', Column.DATE,
               title="SGA: the oldest spending it has not paid for. A client: the day the "
                     "bill went out."),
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

    # One price for each event, for the bills and for the statement SGA's debt is checked against.
    prices = activity.Prices()
    owing = billing_receivables(is_projection, today=today, prices=prices)
    receivables = sga_receivables(today, balances.statement(current_fiscal_year(), balances.Books(prices), today))
    sga_rows, overpaid = [], []
    for item in receivables['rows']:
        request = item['request']
        if is_projection is not None and request.is_projection != is_projection:
            continue
        if item['awaiting'] < 0:
            overpaid.append(item)
            continue
        label = ('%s %s' % (request.reference, request.name)).strip()
        sga_rows.append(Row({
            'who': 'SGA', 'what': label, 'since': known(item['since']),
            'charged': money(request.owed_at_books_start) + request.total_charged,
            'paid': request.total_received, 'owed': item['awaiting'],
            'days': known(item['days']), 'age': known(age_band(item['days'])),
        }, url=reverse('finance:fr-detail', args=[request.pk]), link='what',
            note=short_year(request.fiscal_year) + (' (closed)' if request.closed else '')))
    sga_rows.sort(key=lambda r: -(r.cells['days'] if r.cells['days'] is not UNKNOWN else 0))

    client_rows = []
    # Every bill's emails at once, for the stage each is at.
    prefetch_related_objects([row['event'] for row in owing],
                             'billings__billingemail_set', 'multibillings__multibillingemail_set')
    for row in owing:
        event = row['event']
        bill = row['bill']
        stage = stage_of(event, bill)
        client_rows.append(Row({
            'who': row['client'] or 'No client on file', 'what': event.event_name,
            'since': known(getattr(bill, 'date_billed', None)), 'charged': row['billed'],
            'paid': row['received'], 'owed': row['owed'], 'days': known(row['days_owed']),
            'age': known(age_band(row['days_owed'])),
            'stage': STAGES[stage] if stage else ('Closed' if event.closed else ''),
        }, url=reverse('events:detail', args=[event.pk]), link='what',
            note=row['client_type'], event_id=event.pk))

    def total(rows, label):
        return Row({'who': label, 'owed': sum((r.cells['owed'] for r in rows), ZERO)})

    sections = [
        Section('SGA: funding requests', sga_rows, total(sga_rows, 'Total owed by SGA'),
                empty="SGA owes nothing: every request's spending has been repaid."),
        Section('Clients: event bills', client_rows, total(client_rows, 'Total owed by clients'),
                empty="Nothing owed."),
    ]

    everything = sga_rows + client_rows
    grand = sum((r.cells['owed'] for r in everything), ZERO)
    stats = [Stat('Owed to LNL', grand, '%s from SGA, %s from clients'
                  % (_dollars(sections[0].total.cells['owed']),
                     _dollars(sections[1].total.cells['owed'])), tone='text-warning')]
    for limit, label in AGE_BANDS:
        amount = sum((r.cells['owed'] for r in everything if r.cells['age'] == label), ZERO)
        stats.append(Stat(label, amount, tone='text-danger' if limit is None and amount else ''))

    notes = ["As of %s. SGA is aged from the oldest spending it has not yet paid for, since "
             "it repays spending in order; a client from the day the bill went out."
             % _day(today)]
    start = books_start_date()
    if start is not None:
        notes.append("Bills for events before the books start (%s) are left out: their "
                     "payments were never imported." % _day(start))
    if _partition_words(is_projection):
        notes.append(_partition_words(is_projection))
    warnings = []
    for item in overpaid:
        request = item['request']
        warnings.append("SGA has paid %s more than was spent on %s %s. LNL may be asked to "
                        "return it." % (_dollars(-item['awaiting']), request.reference,
                                        request.name))
    if receivables['difference'] and is_projection is None:
        warnings.append("The requests say SGA owes %s net, but the funding-request fund on the "
                        "balance page says %s. That is usually an opening balance entered on "
                        "one side only, or a year-end write-off."
                        % (_dollars(receivables['owed'] - receivables['overpaid']),
                           _dollars(receivables['fund_owed'])))

    return Report('owed-to-lnl', 'Owed to LNL', 'As of %s' % _day(today), '',
                  today.isoformat(), columns, sections, stats, notes, warnings)


# ---------------------------------------------------------------------------
# Student organizations and departments
#
# Both reports below read the events app, not the ledger: what LNL did and
# what it was worth at full rates, whether or not anybody paid for it. See
# finance.activity for how a show is priced.
# ---------------------------------------------------------------------------

SERVICE_VALUE_NOTE = ("Service value is what the events app would charge for LNL's own "
                      "services and extras, after its discounts and fees: what the work is "
                      "worth at full rates, whether or not anybody was billed for it. Prices "
                      "are the ones frozen on the event when it was quoted or billed, or else "
                      "its price list's. Hired-in gear, one-off charges and LNL's own gear "
                      "rented out are left out.")
CLIENT_TYPE_NOTE = ("A client counts as its category says. With no category, one whose Workday fund is 810 "
                    "is a student organization and any other fund is a department or an outside client, "
                    "billed at full rates. The fund is read from the event, or else from its client.")
EVENTS_COUNTED_NOTE = ("Every approved event that ran, up to today; canceled and test events "
                       "are left out. The Event Production / Projection switch does not apply: "
                       "films count under the Projection service.")


def _client_label(org):
    return org.name if org is not None else 'No client on file'


def _share(part, whole):
    """ ``part`` as a percentage of ``whole``, or ``None`` when there is no whole to take it of. """
    return percent(part, whole) if whole else None


def _work_groups(work):
    """
    ``(by client type, by service, by client)``: what the shows in ``work``
    come to, added up once each way.
    """
    groups = OrderedDict((kind, {'events': 0, 'value': ZERO, 'billed': ZERO})
                         for kind in activity.CLIENT_GROUPS)
    by_category = OrderedDict((name, defaultdict(lambda: ZERO))
                              for name in activity.category_names())
    clients = OrderedDict()
    for item in work:
        key = item.client.pk if item.client is not None else None
        client = clients.setdefault(key, {'client': item.client, 'type': item.client_type,
                                          'events': 0, 'value': ZERO, 'billed': ZERO})
        for entry in (groups[item.client_type], client):
            entry['events'] += 1
            entry['value'] += item.value
            entry['billed'] += item.billed or ZERO
        for line in item.lines:
            by_category.setdefault(line.category_name, defaultdict(lambda: ZERO))
            by_category[line.category_name][item.client_type] += line.net
    return groups, by_category, clients


def _services_section(groups, by_category, wear):
    """
    Each service's value by who used it. LNL's own shows and those with no
    client type get a column only when they come to something.
    """
    columns = [Column('category', 'Service'),
               Column('student', 'Student organizations', Column.MONEY),
               Column('external', 'Departments and external', Column.MONEY)]
    if groups[ClientType.INTERNAL]['value']:
        columns.append(Column('internal', "LNL's own", Column.MONEY))
    if groups[ClientType.UNKNOWN]['value']:
        columns.append(Column('unplaced', 'Not classified', Column.MONEY))
    columns += [Column('total', 'Total', Column.MONEY),
                Column('wear', 'External wear %', Column.PERCENT,
                       title="Departments and external, over student organizations and "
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
                   columns=columns, empty="No services booked.")


def work_split(period, today=None):
    """
    How LNL's work divides between student organizations and departments (with
    outside clients), by the value of what each used rather than by what was
    billed. From FY27 an SGA-funded show is charged only for its sub-rentals and
    one-off charges, but it wears the gear like any other.

    The *external wear percentage* is the departmental and outside share of
    that value, over the work that can be placed:
    departments and external / (student organizations + departments and
    external).
    """
    today = today or timezone.localdate()
    work = activity.load_work(period.first, period.last, today)
    groups, by_category, clients = _work_groups(work)
    student, external = groups[ClientType.STUDENT_ORG], groups[ClientType.DEPARTMENT]
    unplaced = groups[ClientType.UNKNOWN]
    events = len(work)
    value = sum((group['value'] for group in groups.values()), ZERO)
    placed = student['value'] + external['value']
    wear = _share(external['value'], placed)

    who = [Column('group', 'Client type'), Column('events', 'Events', Column.NUMBER),
           Column('events_share', 'Share of events', Column.PERCENT),
           Column('value', 'Service value', Column.MONEY),
           Column('value_share', 'Share of value', Column.PERCENT),
           Column('billed', 'Billed', Column.MONEY,
                  title="The latest bill for each event, or its share of a multi-bill")]
    who_rows = [Row({'group': label, 'events': groups[kind]['events'],
                     'events_share': _share(groups[kind]['events'], events),
                     'value': groups[kind]['value'],
                     'value_share': _share(groups[kind]['value'], value),
                     'billed': groups[kind]['billed']})
                for kind, label in activity.CLIENT_GROUPS.items()
                if groups[kind]['events'] or kind not in (ClientType.INTERNAL, ClientType.UNKNOWN)]
    who_total = Row({'group': 'All events', 'events': events, 'value': value,
                     'billed': sum((group['billed'] for group in groups.values()), ZERO)})

    client_columns = [Column('client', 'Client'), Column('type', 'Type'),
                      Column('events', 'Events', Column.NUMBER),
                      Column('value', 'Service value', Column.MONEY),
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

    sections = [Section('Who the work was for', who_rows, who_total, columns=who),
                _services_section(groups, by_category, wear),
                Section('Clients', client_rows, columns=client_columns,
                        empty="No events in this period.")]

    def described(group):
        return '%s, %s billed' % (_plural(group['events'], 'event', 'events'), _dollars(group['billed']))

    stats = [
        Stat('Service value', value, _plural(events, 'event', 'events')),
        Stat('Student organizations', student['value'], described(student)),
        Stat('Departments and external', external['value'], described(external)),
        Stat('External wear percentage', wear,
             'departments and external, over all the work that can be placed',
             kind=Column.PERCENT),
    ]

    warnings = []
    if unplaced['events']:
        count, amount = unplaced['events'], unplaced['value']
        everything = placed + amount
        warning = ("%s worth %s cannot be placed: the client has no category that says, and neither "
                   "it nor the event has a Workday fund, so %s left out of the external wear "
                   "percentage." % (_plural(count, 'event', 'events'), _dollars(amount),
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

    notes = [SERVICE_VALUE_NOTE, CLIENT_TYPE_NOTE,
             "Each show's discounts and fees are shared out across the services they "
             "apply to, so the services add up to the show's value to the cent.",
             "Billed is the events app's latest bill for each event. From FY27 an "
             "SGA-funded show is charged only for its sub-rentals and one-off charges.",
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
        first, last = _year_back(latest.first), _year_back(latest.last)
        return Period(first, last, name=short_year(latest.fiscal_year - 1)
                      + (', same dates' if latest.to_date else ''))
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
    ``compared``, when that isn't ``None``.
    """

    def __init__(self, columns, latest, compared, counting):
        self.counting = counting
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
            weight = 1 if self.counting else show.value
            out[('all',)] += weight
            out[('group', show.client_type)] += weight
            client = show.client.pk if show.client is not None else None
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
        return self.row('All events', ('all',))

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
        tiers.append(self.row('Hired-in gear' + (' (items)' if self.counting else ', at cost'), ('rentals',),
                              note='' if self.counting else 'not part of service value'))
        return [
            Section('Who it was for', who, self.total(), empty="No events in these periods."),
            Section('Services', self.busy(services), self.total(), empty="No services booked."),
            Section('Service tiers and add-ons', self.busy(tiers),
                    empty="Nothing was booked in these periods."),
            Section('Clients', self._client_rows(), self.total(), empty="No events in these periods."),
        ]

    def _client_rows(self):
        """ The busiest clients across every column, and the rest of them on one line. """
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
        return shown


def _trend_stats(latest, compared, shows, before):
    """ The headline figures for the latest column, beside the same stretch a year before. """
    def earlier(text):
        return '%s in %s' % (text, compared.label) if compared is not None else ''

    def value_of(items):
        return sum((item.value for item in items), ZERO)

    placed = [item for item in shows if item.client_type not in (ClientType.UNKNOWN, ClientType.INTERNAL)]
    external = [item for item in placed if item.client_type == ClientType.DEPARTMENT]
    return [
        Stat('Events, %s' % latest.label, len(shows), earlier(len(before)), kind=Column.NUMBER),
        Stat('Service value, %s' % latest.label, value_of(shows), earlier(_dollars(value_of(before)))),
        Stat('External wear percentage, %s' % latest.label,
             _share(value_of(external), value_of(placed)),
             'departments and external, over work that can be placed', kind=Column.PERCENT),
    ]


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
    # By term, the events of the two years on days no term is typed in for get a
    # column of their own, so none goes missing.
    span = None
    if by == 'term':
        span = Period(fiscal_year_bounds(fiscal_year - 1)[0],
                      min(fiscal_year_bounds(fiscal_year)[1], today))

    stretches = periods + [p for p in (compared, span) if p is not None]
    work = (activity.load_work(min(p.first for p in stretches), max(p.last for p in stretches),
                               today) if stretches else [])

    def during(stretch):
        return [item for item in work if stretch.first <= item.day <= stretch.last]

    untermed = ([item for item in during(span) if terms.term_for(item.day) is None]
                if span is not None else [])
    before = during(compared) if compared is not None else None
    trends = _Trends([during(p) for p in periods] + ([untermed] if untermed else []),
                     latest=len(periods) - 1, compared=before, counting=counting)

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
               "service tiers and add-ons, how many were booked; for hired-in gear, how many "
               "items were hired." if counting else
               "Each cell is service value, except hired-in gear, which is what it cost.")
    notes = [counted, SERVICE_VALUE_NOTE, CLIENT_TYPE_NOTE, EVENTS_COUNTED_NOTE]
    if by == 'term':
        notes.append("Terms are WPI's own dates, typed in under Terms and meetings on the "
                     "Secretary tab. Each counts from its first day of classes until the next "
                     "begins, so a break goes with the term before it; A counts from the day "
                     "after E-Term 2 ends, so orientation is A, and C from January 1. Each term "
                     "is in the fiscal year its classes start in.")
        if untermed:
            notes.append("No term counts %s on days no term is typed in for."
                         % _plural(len(untermed), 'event', 'events'))
    if compared is not None:
        notes.append("The change compares %s with %s." % (latest.label, compared.label))
    return Report('activity', 'Event activity', TREND_GROUPINGS.get(by, ''),
                  '%s to %s' % (periods[0].label, periods[-1].label) if periods else '',
                  '%s-%s-%s' % (by, 'count' if counting else 'value', short_year(fiscal_year).lower()),
                  columns, trends.sections(),
                  _trend_stats(latest, compared, during(latest), before or []) if latest is not None else [],
                  notes)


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
            % (_plural(len(lines), 'Workday line', 'Workday lines'), what, 'is' if one else 'are',
               _dollars(-sum((money(txn.net_amount) for txn in lines), ZERO)),
               'it' if one else 'them', 'it' if one else 'they'))


def fr_report_form(fr):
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
        Stat('Date approved', _day(fr.date_approved) if fr.date_approved else None,
             kind=Column.TEXT),
        Stat('Amount approved', fr.total_awarded),
        Stat('Total spent', form.total_spent, sub='what SGA is asked to pay back'),
        Stat('Receipts', len(form.receipts), kind=Column.NUMBER,
             sub='%s of %s with one' % (len(purchases) - len(form.missing),
                                        _plural(len(purchases), 'purchase', 'purchases')),
             tone='text-danger' if form.missing else ''),
    ]

    warnings = []
    if form.missing:
        warnings.append(
            "%s no receipt, %s in all, marked in red below. SGA doesn't fund an item without "
            "proof of purchase: attach one on each entry's page."
            % (_plural(len(form.missing), 'purchase has', 'purchases have'),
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
            warnings.append(
                "Receipt %s (%s) can't go into the PDF, which takes %s. Attach it again as a "
                "PDF or a JPEG, or send it to SGA as a separate file."
                % (receipt.number, receipt.name, RECEIPT_TYPES))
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
                  form.file_part, columns, sections, stats, notes, warnings)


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
            _day(item.last_date) if item.last_date else '—',
            line.undergraduates if line.undergraduates is not None else '?',
            ' · approved %s' % _dollars(line.amount_awarded)
            if line.amount_awarded is not None else ''),
        'sga': item.sga,
        'group': item.group}))


def _budget_warnings(form):
    """ Everything that would get one of the budget's payment requests refused, or leave one unmade. """
    warnings = []
    if form.unspent:
        pronoun = 'it' if len(form.unspent) == 1 else 'them'
        warnings.append(
            "%s nothing spent on %s, so no payment request can be made for %s, and SGA cuts a "
            "line with none from next year's budget: %s."
            % (_plural(len(form.unspent), 'approved line has', 'approved lines have'), pronoun, pronoun,
               ', '.join(item.line.label for item in form.unspent)))
    missing = [p for item in form.lines for p in item.missing]
    if missing:
        warnings.append(
            "%s no receipt, %s in all, marked in red below. SGA needs receipts matching the money "
            "spent: attach one on each entry's page."
            % (_plural(len(missing), 'purchase has', 'purchases have'),
               _dollars(sum((p.amount for p in missing), ZERO))))
    no_count = [item for item in form.spent_lines if item.line.undergraduates is None]
    if no_count:
        warnings.append("%s say how many undergraduates benefited, which SGA asks for: %s."
                        % (_plural(len(no_count), "line doesn't", "lines don't"),
                           ', '.join(item.line.label for item in no_count)))
    unnumbered = [item for item in form.spent_lines if not item.line.number]
    if unnumbered:
        warnings.append("%s no Request ID, which SGA's form names the line by: %s. Add it on "
                        "the budget's Edit page."
                        % (_plural(len(unnumbered), 'line with spending has',
                                   'lines with spending have'),
                           ', '.join(item.line.name for item in unnumbered)))
    elsewhere = [p for item in form.lines for p in item.mismatched]
    if elsewhere:
        warnings.append("%s a receipt that also covers money charged to something else, so it "
                        "won't match the SGA money and group funds on the form. Say so to SGA, "
                        "or attach a receipt for this part only."
                        % _plural(len(elsewhere), 'purchase has', 'purchases have'))
    for item in form.lines:
        for receipt in item.receipts:
            if not receipt.kind:
                warnings.append(
                    "%s: receipt %s (%s) can't go into the PDF, which takes %s. Attach it again "
                    "as a PDF or a JPEG, or send it to SGA as a separate file."
                    % (item.line.label, receipt.number, receipt.name, RECEIPT_TYPES))
        if item.line.amount_awarded is not None and item.sga > item.line.amount_awarded:
            warnings.append("Spending on %s is %s over what SGA approved for it."
                            % (item.line.label, _dollars(item.sga - item.line.amount_awarded)))
    if form.unsettled:
        warnings.append(_unsettled_warning(form.unsettled, 'of this budget'))
    if form.encumbered:
        warnings.append("%s is still encumbered on this budget and isn't on the form: only what "
                        "has been spent is." % _dollars(form.encumbered))
    return warnings


def budget_report_form(budget, form=None):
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
    out.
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
                                        _plural(len(purchases), 'purchase', 'purchases')),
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
                  form.file_part, columns, sections, stats, notes, _budget_warnings(form))


# ---------------------------------------------------------------------------
# Overrides
# ---------------------------------------------------------------------------

def _override_record(override):
    """ ``(words, url)`` for the record an override is on. """
    from finance.models import (Billing, FRLineItem, FundingRequest, FundTransfer, MultiBilling,
                                MultiBillingCharge, ParsedTransaction)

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
        return ("Transfer on %s, %s" % (date_format(record.date, 'M j, Y'), record),
                '%s?fy=%s' % (reverse('finance:balances'), record.fiscal_year))
    url = record.get_absolute_url() if hasattr(record, 'get_absolute_url') else None
    return str(record), url


def overrides_report():
    """
    Every check a save went past, and why (:mod:`finance.checks`): first those
    still in effect, then those a later save made unnecessary.
    """
    from finance.checks import RULES
    from finance.models import RuleOverride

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
#: only, ``'today'`` for a report that is always as of today, ``'trend'``
#: for the terms or years up to a fiscal year, and ``'request'`` for one
#: funding request, whenever its spending was, and ``'budget'`` for one
#: budget, the same way.
#: The order here is the order the Reports tab lists them in.
REPORTS = OrderedDict((
    ('income-and-spending', ("Income and spending",
                             "What came in and what went out, beside the same dates a year "
                             "earlier.", 'range')),
    ('fund-balances', ("Fund balances",
                       "What each fund held, what moved, and what carries forward or goes back "
                       "to SGA.", 'year')),
    ('events', ("Events",
                "Each event's billing, payments, costs and margin, by client type.", 'range')),
    ('owed-to-lnl', ("Owed to LNL",
                     "What SGA and each client owe, and for how long.", 'today')),
    ('work-split', ("Student organizations and departments",
                    "LNL's work for each side at full rates, billed or not: the external wear "
                    "percentage.", 'range')),
    ('activity', ("Event activity",
                  "What LNL did more or less of: who for, which services and which clients.",
                  'trend')),
    ('fr-report-form', ("Funding Request Report Form",
                        "Every purchase charged to a request, with its receipt, as the PDF SGA "
                        "asks for.", 'request')),
    ('budget-report-form', ("Budget Report Form",
                            "A payment request for each budget line, with its purchases and "
                            "receipts, as a PDF a line or a zip of them all.", 'budget')),
    ('overrides', ("Overrides",
                   "Every time someone saved past a check, and why.", 'today')),
))
