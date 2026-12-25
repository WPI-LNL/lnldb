"""Five reports whole, on the invented shows: every table, headline, link, note and warning as it reads, so a change to
how a report is put together can't move a figure or a word without a test saying which. And which cells of the workbook
are yellow."""
import io
import os
import re
from decimal import Decimal
from pathlib import Path

from django.test import TestCase
from openpyxl import load_workbook

from analytics import workbook
from analytics.reports import activity_trends, charges_report, events_report, sga_report, work_split
from analytics.tests.util import Shows
from events.models import ClientCategory, Event2019, Hours, Rental
from events.tests.generators import OrgFactory, UserFactory
from finance.reports import Period
from finance.tests.test_activity import TODAY, show, when

#: What each report reads as, in ``whole_reports/<name>.txt``. After a change that is meant, run these tests once with
#: LNL_WRITE_WHOLE_REPORTS=1 to write them again, and read the diff before committing it.
EXPECTED = Path(__file__).parent / 'whole_reports'


def whole(report):
    """A report as text: its heading, its headlines, each table row by row with where a row leads, and what it says
    under them. Ids are left out of addresses, since they differ from run to run."""
    lines = ['%s | %s | %s | %s' % (report.title, report.period, report.dates, report.file_part)]
    lines += ['STAT %s = %s (%s) %s' % (stat.label, stat.value, stat.kind, stat.sub) for stat in report.stats]
    for section in report.sections:
        columns = section.columns or report.columns
        lines.append('TABLE %s | empty: %s' % (section.title, section.empty))
        lines.append('    ' + ' | '.join('%s (%s%s)' % (column.label, column.kind, ', ' + column.title if column.title else '')
                                         for column in columns))
        for row in [*section.rows, *([section.total] if section.total is not None else [])]:
            about = [word for word in (_address(row.url), row.note, row.tone) if word]
            lines.append('    ' + ' | '.join(str(value) for value in row.values(columns))
                         + (' -> ' + ' ; '.join(about) if about else ''))
    lines += ['WARNING ' + str(warning) for warning in report.warnings]
    lines += ['NOTE ' + str(note) for note in report.notes]
    return '\n'.join(lines) + '\n'


def _address(url):
    """An address with the ids in it hidden."""
    if not url:
        return ''
    return re.sub(r'(client=|/)\d+', r'\1N', url)


class WholeReportTests(Shows, TestCase):
    """The shows of ``Shows``, with what the reports here need besides: an outside client, an SGA-funded show with gear
    hired in and hours, a show nothing places, and a reader who can't see the hidden dinner."""

    def setUp(self):
        super().setUp()
        theater = OrgFactory.create(name='Example Theater', category=ClientCategory.objects.get(counts_as='external'))
        self.book(show('Gala', when(2026, 9, 5), theater), self.s2, self.pd)
        self.book(show('Nobody Knows', when(2026, 9, 25)), self.dp)
        Event2019.objects.filter(event_name__in=('Fall Show 2', 'Quiet Dinner')).update(
            is_sga_funded=True, uses_new_discounts=True)
        fall = Event2019.objects.get(event_name='Fall Show 2')
        Rental.objects.create(event=fall, name='Truss', cost=Decimal('200.00'), quantity=2)
        worker = UserFactory.create(first_name='Ada', last_name='Example')
        Hours.objects.create(event=fall, user=worker, hours=Decimal('3.5'))
        self.reader = UserFactory.create(first_name='Rae', last_name='Reader')
        self.year = Period.for_fiscal_year(2027, TODAY)

    def assertReads(self, name, report):
        path = EXPECTED / (name + '.txt')
        if os.environ.get('LNL_WRITE_WHOLE_REPORTS'):
            path.parent.mkdir(exist_ok=True)
            path.write_text(whole(report), encoding='utf8', newline='\n')
        self.maxDiff = None
        self.assertEqual(whole(report), path.read_text(encoding='utf8'))

    def test_the_split_for_a_reader_who_sees_every_event(self):
        self.assertReads('work_split', work_split(self.year, TODAY))

    def test_the_split_for_a_reader_who_cant_see_one(self):
        self.assertReads('work_split_hidden', work_split(self.year, TODAY, self.reader))

    def test_event_activity_by_term_counted(self):
        self.assertReads('activity_term_events', activity_trends(2027, 'term', 'events', TODAY, self.reader))

    def test_event_activity_by_year_in_service_value(self):
        self.assertReads('activity_year_value', activity_trends(2027, 'year', 'value', TODAY))

    def test_sga_funded_work(self):
        self.assertReads('sga', sga_report(self.year, self.ask(years=(2027,))))

    def test_sga_funded_work_for_a_reader_who_cant_see_one(self):
        self.assertReads('sga_hidden', sga_report(self.year, self.ask(years=(2027,), user=self.reader)))

    def test_the_events_behind_a_figure_one_with_no_client(self):
        self.assertReads('events', events_report(self.year, self.ask(years=(2027,))))

    def test_charges_with_every_note_under_them(self):
        self.assertReads('charges', charges_report(self.ask(years=(2027,))))


class WorkbookFillTests(Shows, TestCase):
    """Yellow says "type here", so it is only on the cells a person is meant to change."""

    def test_on_the_data_sheets_only_a_clients_type_is_yellow(self):
        book = load_workbook(io.BytesIO(workbook.build(self.ask())))
        yellow = {(sheet.title, cell.column_letter)
                  for sheet in (book[name] for name in ('Events', 'Charges', 'Services', 'Clients'))
                  for row in sheet.iter_rows(min_row=2) for cell in row
                  if cell.fill.fill_type == 'solid' and cell.fill.fgColor.rgb.endswith('FFF2CC')}
        self.assertEqual(yellow, {('Clients', 'B')})
        self.assertEqual(book['Clients']['B1'].value, 'Client type')
