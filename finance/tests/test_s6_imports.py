"""
Workday exports at their edges: amounts no column can keep, a minus sign the typesetter chose, a figure written the
European way, the last and first day of a fiscal year, the same lines as CSV and as a workbook, and who may take a
line out again.

The data is invented.
"""
import datetime
import io
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from finance.importers import MONEY_LIMIT, import_workday_export, parse_decimal
from finance.models import PurchaseOrderLine, WorkdayTransaction, fiscal_year_for
from finance.tests.test_budgets import workday
from finance.tests.test_importers import HEADER, upload
from finance.tests.test_views import FinanceViewTestCase

ROW = ('%s,0.00,0.00,%s,Supplier Invoice: 27000001-SINV,Acme Stage Supply,,Journal 1,Gaff tape,,810-FD Agency,'
       '1125-CC Student Clubs,71100:Supplies,Supplies,,,226-AG Lens & Light Club,920 Agencies')


def line(date='7/1/2026', amount='(12.34)'):
    return ROW % (date, '"%s"' % amount)


class AmountTests(TestCase):

    def test_the_limit_is_what_the_money_columns_hold(self):
        for field in (WorkdayTransaction._meta.get_field('net_amount'),
                      PurchaseOrderLine._meta.get_field('obligation')):
            self.assertEqual(MONEY_LIMIT, 10 ** (field.max_digits - field.decimal_places))

    def test_a_typeset_minus_sign_is_a_minus(self):
        self.assertEqual(parse_decimal('\u22125.00'), Decimal('-5.00'))

    def test_every_dash_put_for_a_minus_is_a_minus(self):
        """ Word and Excel put an en dash where a hyphen was typed; dropped, the charge would be income. """
        for dash in '\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63\uff0d':
            self.assertEqual(parse_decimal(dash + '1,200.00'), Decimal('-1200.00'), ascii(dash))

    def test_a_currency_sign_outside_the_brackets_leaves_a_charge_a_charge(self):
        """ Excel's accounting format saves a charge to CSV as " $ (1,200.00)". """
        for text in (' $ (1,200.00) ', '$(1,200.00)', '(1,200.00) USD', 'USD (1,200.00)', '($1,200.00)'):
            self.assertEqual(parse_decimal(text), Decimal('-1200.00'), text)
        # A note in brackets is not the figure.
        self.assertGreater(parse_decimal('1,200.00 (2)'), 0)

    def test_a_figure_written_the_other_way_round_is_not_guessed_at(self):
        """ Read as dollars, 1.234,50 would be $1.23. """
        self.assertIsNone(parse_decimal('1.234,50'))
        self.assertIsNone(parse_decimal('(1.234,50)'))
        self.assertIsNone(parse_decimal('234,50'))
        self.assertIsNone(parse_decimal('1.234.567,5'))
        self.assertEqual(parse_decimal('1,234.50'), Decimal('1234.50'))
        self.assertEqual(parse_decimal('1,234,567.5'), Decimal('1234567.50'))

    def test_brackets_and_a_minus_together_are_one_minus(self):
        self.assertEqual(parse_decimal('(-5.00)'), Decimal('-5.00'))
        self.assertEqual(parse_decimal('(\u22125.00)'), Decimal('-5.00'))

    def test_a_spreadsheets_shortened_number_is_not_cut_to_its_digits(self):
        """ A CSV saved again from Excel can hold 1.23457E+05: rounded already, and no $1.23. """
        for text in ('1.23457E+05', '-1.2E+05', '1E5'):
            self.assertIsNone(parse_decimal(text), text)
        self.assertEqual(parse_decimal('1,200.00 USD'), Decimal('1200.00'))
        self.assertEqual(parse_decimal('EUR 5.00'), Decimal('5.00'))

    def test_what_is_no_sum_of_money_reads_as_nothing(self):
        for value in ('9' * 40, 10 ** 40, 1e40, float('inf'), float('nan'), Decimal('NaN')):
            self.assertIsNone(parse_decimal(value), value)

    def test_a_line_with_an_amount_no_column_can_keep_is_an_error_and_the_rest_is_imported(self):
        result = import_workday_export(upload(line(amount='(12.34)'),
                                              line(amount='123456789012.34'),
                                              line(amount='9' * 40),
                                              line(amount='(9,999,999,999.99)')), filename='huge.csv')
        self.assertEqual((result.created_count, result.error_count), (2, 2))
        self.assertIn('larger than the ledger can keep', result.errors[0].message)
        self.assertIn("Could not read 'Credit Minus Debit'", result.errors[1].message)
        # Every line that went in can be read back.
        self.assertEqual(sorted(txn.net_amount for txn in WorkdayTransaction.objects.all()),
                         [Decimal('-9999999999.99'), Decimal('-12.34')])


class ImpossibleDateTests(FinanceViewTestCase):

    def test_a_line_dated_in_no_real_year_is_an_error_and_the_rest_is_imported(self):
        """ Kept, a line of the year 1 or 9999 would make the confirmation or the whole queue a server error. """
        self.grant('view_subledger', 'import_workdaytransaction')
        result = import_workday_export(upload(line('01/01/0001'), line('12/31/9999'), line('0001-01-01'),
                                              line('7/1/2026')), filename='dates.csv')
        self.assertEqual((result.created_count, result.error_count), (1, 3))
        for error in result.errors:
            self.assertIn("Could not read 'Accounting Date'", error.message)
        self.assertEqual(self.client.get(reverse('finance:queue') + '?fy=all').status_code, 200)


class YearEndAndFormatTests(TestCase):

    def test_june_30_and_july_1_are_in_two_fiscal_years(self):
        import_workday_export(upload(line('6/30/2026'), line('7/1/2026')), filename='edge.csv')
        years = {txn.accounting_date: fiscal_year_for(txn.accounting_date)
                 for txn in WorkdayTransaction.objects.all()}
        self.assertEqual(years, {datetime.date(2026, 6, 30): 2026, datetime.date(2026, 7, 1): 2027})

    def test_a_workbook_of_lines_already_imported_from_a_csv_adds_nothing(self):
        """ Dates and amounts arrive typed from a workbook and as text from a CSV: the same lines all the same. """
        rows = [line('6/30/2026', '(100.00)'), line('7/1/2026', '25.00'), line('7/2/2026', '(1,234.50)'),
                line('7/2/2026', '(1,234.50)')]
        first = import_workday_export(upload(*rows), filename='year.csv')
        self.assertEqual(first.created_count, 4)

        book = Workbook()
        sheet = book.active
        sheet.append(['Find Journal Lines'])
        sheet.append(HEADER.split(','))
        cells = ROW.split(',')[4:]
        for day, amount in ((datetime.datetime(2026, 6, 30), -100.0), (datetime.datetime(2026, 7, 1), 25),
                            (datetime.date(2026, 7, 2), -1234.5), (datetime.datetime(2026, 7, 2), -1234.5)):
            sheet.append([day, 0, 0, amount] + [cell or None for cell in cells])
        out = io.BytesIO()
        book.save(out)
        second = import_workday_export(io.BytesIO(out.getvalue()), filename='year.xlsx')
        self.assertEqual((second.created_count, second.duplicate_count, second.error_count), (0, 4, 0))
        self.assertEqual(sum(txn.net_amount for txn in WorkdayTransaction.objects.all()), Decimal('-2544.00'))


class RemovingALineTests(FinanceViewTestCase):

    def test_the_refusal_names_both_permissions_it_needs(self):
        """ Someone who may import but not edit the ledger is told what is missing. """
        self.grant('view_subledger', 'import_workdaytransaction')
        txn = workday('Imported twice', '-42.00')
        response = self.client.post(reverse('finance:txn-remove', args=[txn.pk]), {'reason': 'Twice'}, follow=True)
        self.assertContains(response, 'and to edit the ledger')
        self.assertTrue(WorkdayTransaction.objects.filter(pk=txn.pk).exists())
