"""
The settings that moved out of code and into the admin.

Each test changes a row and asserts the behavior follows, which is the whole
point of the exercise: a value nothing reads is not configuration.
"""
import datetime
from decimal import Decimal

from django.test import TestCase

from finance.importers import import_workday_export, normalize_header
from finance.models import (ColumnAlias, FinanceSettings, ServiceColor, WorkdayFund, WorkdayTransaction,
                            current_fiscal_year, fiscal_year_bounds, fiscal_year_choices,
                            fiscal_year_for, is_student_org_fund, reset_finance_cache)


class FinanceSettingsTests(TestCase):
    def tearDown(self):
        # A rollback does not fire the signals that clear the cache.
        reset_finance_cache()

    def test_a_row_exists_out_of_the_box(self):
        self.assertEqual(FinanceSettings.load().fiscal_year_start_month, 7)

    def test_there_can_only_ever_be_one(self):
        FinanceSettings.objects.create(fiscal_year_start_month=3)
        self.assertEqual(FinanceSettings.objects.count(), 1)
        self.assertEqual(FinanceSettings.load().fiscal_year_start_month, 3)

    def test_it_cannot_be_deleted(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            FinanceSettings.load().delete()

    def test_the_fiscal_year_follows_the_setting(self):
        july = datetime.date(2025, 7, 1)
        self.assertEqual(fiscal_year_for(july), 2026)

        config = FinanceSettings.load()
        config.fiscal_year_start_month = 9
        config.save()
        # July now falls before the year starts, so it belongs to the old one.
        self.assertEqual(fiscal_year_for(july), 2025)
        self.assertEqual(fiscal_year_bounds(2026),
                         (datetime.date(2025, 9, 1), datetime.date(2026, 8, 31)))

    def test_saving_clears_the_cache_by_itself(self):
        """ Without the signal an admin edit would do nothing until the copy expires, a minute later. """
        self.assertEqual(fiscal_year_for(datetime.date(2025, 7, 1)), 2026)   # primes the cache
        config = FinanceSettings.load()
        config.fiscal_year_start_month = 8
        config.save()
        self.assertEqual(fiscal_year_for(datetime.date(2025, 7, 1)), 2025)

    def test_the_year_picker_width_follows_the_setting(self):
        config = FinanceSettings.load()
        config.fiscal_years_back = 2
        config.fiscal_years_forward = 0
        config.save()
        years = [fy for fy, _ in fiscal_year_choices()]
        self.assertEqual(years, [current_fiscal_year(), current_fiscal_year() - 1,
                                 current_fiscal_year() - 2])

    def unmark(self, number):
        fund = WorkdayFund.objects.get(number=number)
        fund.is_student_org = False
        fund.save()

    def test_the_student_org_fund_follows_the_list(self):
        self.assertTrue(is_student_org_fund(810))
        self.unmark(810)
        WorkdayFund.objects.create(number=999, name='Clubs', is_student_org=True)
        self.assertEqual((is_student_org_fund(810), is_student_org_fund(999)), (False, True))

    def test_client_type_follows_the_setting(self):
        from events.tests.generators import Event2019Factory, OrgFactory
        from finance.models import ClientType, client_type_for

        event = Event2019Factory.create(billing_org=OrgFactory.create(workday_fund=810))
        self.assertEqual(client_type_for(event), ClientType.STUDENT_ORG)

        self.unmark(810)
        self.assertEqual(client_type_for(event), ClientType.DEPARTMENT)

    def test_the_slice_and_the_dashboard_agree_on_client_type(self):
        """
        One rule, asked from both directions.

        The classification used to be implemented twice (once as a property
        on the slice, once as a private helper in the calculators) so the
        ledger and the dashboard could in principle disagree about who paid
        for a show. They now share :func:`finance.models.client_type_for`, and
        this is what says so.
        """
        import datetime
        from decimal import Decimal

        from events.tests.generators import Event2019Factory, OrgFactory
        from finance.models import ParsedTransaction, WorkdayTransaction, client_type_for

        event = Event2019Factory.create(billing_org=OrgFactory.create(workday_fund=810))
        txn = WorkdayTransaction(operational_transaction='CT-1',
                                 accounting_date=datetime.date(2025, 9, 15),
                                 net_amount=Decimal('120.00'))
        txn.save()
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal('120.00'),
            effective_date=datetime.date(2025, 9, 15), linked_event=event)

        self.assertEqual(entry.client_type, client_type_for(event))

        self.unmark(810)
        self.assertEqual(entry.client_type, client_type_for(event))


class ServiceColorTests(TestCase):
    def tearDown(self):
        reset_finance_cache()

    def test_a_color_can_be_assigned_to_any_category(self):
        from events.tests.generators import CategoryFactory
        from finance.models import service_colors

        category = CategoryFactory.create(name='Video')
        self.assertNotIn('Video', service_colors())

        ServiceColor.objects.create(category=category, color='#123456')
        self.assertEqual(service_colors()['Video'], '#123456')

    def test_a_category_with_no_row_has_no_color_of_its_own(self):
        from events.tests.generators import CategoryFactory
        from finance.models import service_colors

        CategoryFactory.create(name='Sound')
        self.assertNotIn('Sound', service_colors())

    def test_a_new_install_gets_the_familiar_three(self):
        from django.core.management import call_command
        from finance.models import service_colors

        call_command('loaddata', 'fixtures/services.json', verbosity=0)
        self.assertEqual(service_colors(), {'Lighting': '#EDC948', 'Sound': '#4E79A7', 'Projection': '#B07AA1'})

    def test_a_row_is_the_color(self):
        from events.tests.generators import CategoryFactory
        from finance.models import service_colors

        ServiceColor.objects.create(category=CategoryFactory.create(name='Sound'),
                                    color='#000000')
        self.assertEqual(service_colors()['Sound'], '#000000')

    def test_renaming_a_category_keeps_its_color(self):
        """ The old dict was keyed by name, so a rename silently lost the color. """
        from events.tests.generators import CategoryFactory
        from finance.models import service_colors

        category = CategoryFactory.create(name='Sound')
        ServiceColor.objects.create(category=category, color='#4E79A7')
        category.name = 'Audio'
        category.save()
        reset_finance_cache()
        self.assertEqual(service_colors()['Audio'], '#4E79A7')


HEADER = ("Accounting Date,Debit Amount,Credit Amount,Credit Minus Debit,Operational Transaction,"
          "Supplier,Employee,Journal,Journal Line Memo,Header Memo,Fund,Cost Center,"
          "Ledger Account,Spend Category,Revenue Category,Activity,Student Org Code,Program")
ROW = ('09/15/2025,1200.00,0.00,"(1,200.00)",OT-2001,B&H Photo,,JRN-88,Lighting order,,'
       '110-FD,CC-1,71100:Supplies,Supplies,,,315-AG Projection,Ops')


class ColumnAliasTests(TestCase):
    """ Workday relabeling a column should be a row, not a release. """

    def tearDown(self):
        reset_finance_cache()

    def _upload(self):
        import io
        return io.BytesIO((HEADER + "\n" + ROW + "\n").encode('utf-8'))

    def test_an_unknown_heading_is_not_recognized(self):
        self.assertEqual(normalize_header('Student Org Code'), 'student_org_code')

    def test_an_alias_teaches_the_importer(self):
        ColumnAlias.objects.create(canonical='student_organization', alias='Student Org Code')
        self.assertEqual(normalize_header('Student Org Code'), 'student_organization')

    def test_matching_ignores_case_and_punctuation(self):
        ColumnAlias.objects.create(canonical='student_organization', alias='Student Org Code')
        self.assertEqual(normalize_header('  STUDENT-ORG_CODE '), 'student_organization')

    def test_the_partition_default_works_through_an_alias(self):
        """ End to end: the renamed column still places the line. """
        import_workday_export(self._upload())
        txn = WorkdayTransaction.objects.get(operational_transaction='OT-2001')
        self.assertIsNone(txn.default_partition)   # column not understood yet

        WorkdayTransaction.objects.all().hard_delete()
        ColumnAlias.objects.create(canonical='student_organization', alias='Student Org Code')
        import_workday_export(self._upload())
        txn = WorkdayTransaction.objects.get(operational_transaction='OT-2001')
        self.assertEqual(txn.default_partition, 'projection')
        self.assertEqual(txn.net_amount, Decimal('-1200.00'))

    def test_the_built_in_spellings_still_work(self):
        self.assertEqual(normalize_header('Student Organization'), 'student_organization')
