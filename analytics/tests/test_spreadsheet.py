"""The workbook: it opens, every formula points at a range that exists, and (where LibreOffice is installed) it
recalculates with no error cells. The command and the download write the same file."""
import datetime
import io
import os
import re
import shutil
import subprocess
import tempfile
from decimal import Decimal
from unittest import mock, skipUnless

from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from analytics import spreadsheet
from analytics.facts import build_facts, charge_lines
from analytics.metrics import Options
from analytics.models import ChargeClassification, ChargeSplit, EquipmentType
from data.tests.util import ViewTestCase
from events.models import EventArbitrary, Rental
from finance.tests.test_activity import Catalogue, show, when

TODAY = datetime.date(2026, 12, 8)
REFERENCE = re.compile(r"(?:'([^']+)'|([A-Za-z]+))!\$([A-Z]+)\$(\d+):\$([A-Z]+)\$(\d+)")


def soffice():
    """LibreOffice's command line, if this machine has it: ``LNL_SOFFICE``, the path, or its usual Windows place."""
    for candidate in (os.environ.get('LNL_SOFFICE'), shutil.which('soffice'), shutil.which('soffice.com'),
                      r'C:\Program Files\LibreOffice\program\soffice.com'):
        if candidate and os.path.exists(candidate):
            return candidate
    return None


class Workbook(Catalogue):
    def build(self):
        self.build_catalogue()
        event = self.book(show('Spring Gala', when(2026, 3, 1), self.student), self.l2, self.s2, haze=2)
        self.book(show('Recital', when(2025, 10, 1), self.department), self.s2)
        rental = Rental.objects.create(event=event, name='Sound and lighting package', cost=Decimal('1000.00'))
        stored = ChargeClassification.objects.get(rental=rental)
        ChargeSplit.objects.create(classification=stored, equipment_type=EquipmentType.objects.get(name='Lighting'),
                                   amount=Decimal('400.00'))
        ChargeSplit.objects.create(classification=stored,
                                   equipment_type=EquipmentType.objects.get(name='Sound and backline'),
                                   amount=Decimal('600.00'))
        EventArbitrary.objects.create(event=event, key_name='Truck transport', key_value=Decimal('150.00'))
        options = Options(first_fy=2025, last_fy=2027, today=TODAY)
        facts = build_facts(2025, 2027)
        return spreadsheet.build(facts, charge_lines(facts), options)


class SpreadsheetTests(Workbook, TestCase):
    def setUp(self):
        self.data = self.build()
        self.book = load_workbook(io.BytesIO(self.data))

    def test_the_sheets(self):
        self.assertEqual(self.book.sheetnames, ['Trends', 'Rentals & ROI', 'Read me', 'Clients', 'Events', 'Charges',
                                                'Services', 'Extras'])

    def test_a_split_is_a_row_for_each_type(self):
        rows = list(self.book['Charges'].iter_rows(min_row=2, values_only=True))
        split = [row for row in rows if row[4] == 'Sound and lighting package']
        self.assertEqual(sorted(row[9] for row in split), [400, 600])

    def test_every_formula_points_at_a_range_that_exists(self):
        formulas = 0
        for sheet in self.book.worksheets:
            for row in sheet.iter_rows():
                for cell in row:
                    if not (isinstance(cell.value, str) and cell.value.startswith('=')):
                        continue
                    formulas += 1
                    for quoted, plain, first_col, first_row, last_col, last_row in REFERENCE.findall(cell.value):
                        target = quoted or plain
                        self.assertIn(target, self.book.sheetnames, cell.value)
                        found = self.book[target]
                        self.assertEqual(first_col, last_col, cell.value)
                        self.assertLessEqual(int(last_row), max(found.max_row, 2), cell.value)
                        self.assertIsNotNone(found['%s1' % first_col].value, cell.value)
                    for name in ('XLOOKUP', 'FILTER(', 'UNIQUE('):
                        self.assertNotIn(name, cell.value)
        self.assertGreater(formulas, 50)

    def test_editable_cells_are_yellow(self):
        sheet = self.book['Rentals & ROI']
        yellow = [cell for row in sheet.iter_rows() for cell in row
                  if cell.fill is not None and cell.fill.fgColor.rgb == '00FFF2CC']
        self.assertTrue(yellow)

    @skipUnless(soffice(), 'LibreOffice is not installed here')
    def test_it_recalculates_with_no_errors(self):
        folder = tempfile.mkdtemp()
        try:
            source = os.path.join(folder, 'in.xlsx')
            with open(source, 'wb') as handle:
                handle.write(self.data)
            out = os.path.join(folder, 'out')
            subprocess.run([soffice(), '--headless', '--calc', '--convert-to', 'xlsx', '--outdir', out, source],
                           check=True, capture_output=True, timeout=180)
            calculated = load_workbook(os.path.join(out, 'in.xlsx'), data_only=True)
            errors = [(sheet.title, cell.coordinate, cell.value) for sheet in calculated.worksheets
                      for row in sheet.iter_rows() for cell in row
                      if isinstance(cell.value, str) and cell.value.startswith('#')]
            self.assertEqual(errors, [])
            trends = calculated['Trends']
            events = [row for row in trends.iter_rows(values_only=True) if row[0] == 'Events'][0]
            self.assertEqual(list(events[1:4]), [0, 2, 0])
        finally:
            shutil.rmtree(folder, ignore_errors=True)


@mock.patch('django.utils.timezone.localdate', lambda *args: TODAY)
class ExportTests(Workbook, ViewTestCase):
    def test_the_command_writes_it(self):
        self.build()
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, 'analytics.xlsx')
        out = io.StringIO()
        call_command('export_event_analytics', '--from', '25', '--to', '27', '--out', path, stdout=out)
        self.assertIn('Wrote', out.getvalue())
        self.assertIn('Trends', load_workbook(path).sheetnames)
        shutil.rmtree(folder, ignore_errors=True)

    def test_a_hidden_event_keeps_its_row_but_not_its_name(self):
        self.build_catalogue()
        self.book(show('Secret Gala', when(2026, 3, 1), self.student, sensitive=True), self.l2)
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        response = self.client.get(reverse('analytics:workbook'), {'from': 2026, 'to': 2026})
        names = [row[2] for row in load_workbook(io.BytesIO(response.content))['Events'].iter_rows(
            min_row=2, values_only=True)]
        self.assertEqual(names, ['A hidden event'])

    def test_the_download(self):
        self.build()
        self.assertEqual(self.client.get(reverse('analytics:workbook')).status_code, 403)
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        response = self.client.get(reverse('analytics:workbook'), {'from': 2025, 'to': 2027})
        self.assertIn('lnl-event-analytics-fy25-fy27.xlsx', response['Content-Disposition'])
        self.assertIn('Events', load_workbook(io.BytesIO(response.content)).sheetnames)
