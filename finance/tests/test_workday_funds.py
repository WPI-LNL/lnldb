""" Workday's funds as rows: what the forms offer, what a retired one keeps, what marks a student organization, and the
books file. """
from decimal import Decimal
import datetime

from django.contrib.admin.sites import site
from django.test import TestCase
from django.urls import reverse

from analytics.reports import client_type_note
from data.tests.util import ViewTestCase
from events.clients import fund_mismatch
from events.forms import ExternalOrgUpdateForm, IOrgForm, WorkdayForm
from events.models import ClientCategory
from events.tests.generators import Event2019Factory, OrgFactory
from finance.billing_forms import BillWorktagForm
from finance.books import format as fmt
from finance.books import load
from finance.models import (Billing, ClientType, FinanceSettings, WorkdayFund, changes_client_type, client_type_for,
                            reset_finance_cache, workday_fund_choices)
from finance.tests import test_books_import as base

#: What the forms offered while the funds were a list in the code.
BEFORE = [(810, 'Student Organization (810-FD)'), (110, 'Operating (110-FD)'), (220, 'Gift (220-FD)'),
          (250, 'Gift (250-FD)'), (500, 'Gift (500-FD)'), (210, 'Grant (210-FD)'), (900, 'Project (900-FD)'),
          (120, 'Designated (120-FD)')]


def change(number, **values):
    fund = WorkdayFund.objects.get(number=number)
    for name, value in values.items():
        setattr(fund, name, value)
    fund.save()
    return fund


class WorkdayFundTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(reset_finance_cache)
        self.user.is_superuser = True
        self.user.save()

    def numbers(self, form, name='workday_fund'):
        return [number for number, _ in form.fields[name].choices if number]

    def forms(self, org, event):
        """ Every form that offers the funds, for a client and one of its events. """
        def admin_form(record):
            page = self.client.get(reverse('admin:events_%s_change' % record._meta.model_name, args=[record.pk]))
            return page.context['adminform'].form
        return [IOrgForm(self.user, instance=org), ExternalOrgUpdateForm(instance=org), WorkdayForm(instance=event),
                admin_form(org), admin_form(event)]

    def test_the_forms_offer_what_they_did_as_a_list_in_the_code(self):
        self.assertEqual(workday_fund_choices(), BEFORE)
        self.assertEqual(list(WorkdayFund.objects.filter(is_student_org=True).values_list('number', flat=True)), [810])
        org = OrgFactory.create()
        for form in self.forms(org, Event2019Factory.create(billing_org=org)):
            self.assertEqual(list(form.fields['workday_fund'].choices), [('', '---------'), *BEFORE])

    def test_a_retired_fund_stays_on_the_record_that_has_it_and_goes_from_the_others(self):
        change(220, is_active=False)
        with_it, without = OrgFactory.create(workday_fund=220), OrgFactory.create(workday_fund=110)
        for form in self.forms(with_it, Event2019Factory.create(workday_fund=220)):
            self.assertIn(220, self.numbers(form))
        for form in self.forms(without, Event2019Factory.create()):
            self.assertNotIn(220, self.numbers(form))
        self.assertEqual(with_it.get_workday_fund_display(), 'Gift (220-FD)')

    def test_a_clients_retired_fund_is_not_carried_onto_a_new_event(self):
        change(220, is_active=False)
        org = OrgFactory.create(workday_fund=220)
        event = Event2019Factory.create(billing_org=org, state='reviewed')
        Billing.objects.create(event=event, date_billed=datetime.date(2027, 1, 1), amount=500)
        form = self.client.get(reverse('events:worktag-form', args=[event.pk])).context['form']
        self.assertNotIn(220, self.numbers(form))

    def test_a_number_that_is_no_funds_is_kept_and_named_as_workday_does(self):
        org = OrgFactory.create(workday_fund=777)
        self.assertEqual(org.get_workday_fund_display(), '777-FD')
        self.assertIn(777, self.numbers(ExternalOrgUpdateForm(instance=org)))
        self.assertEqual(OrgFactory.create(workday_fund=None).get_workday_fund_display(), '')

    def test_saving_a_client_keeps_its_fund_as_a_number(self):
        org = OrgFactory.create(workday_fund=110)
        form = ExternalOrgUpdateForm({'exec_email': 'a@example.com', 'address': '1 Road', 'phone': '5085550100',
                                      'associated_users': '|%s|' % self.user.pk, 'workday_fund': '220', 'worktag': ''},
                                     instance=org)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().workday_fund, 220)

    def test_a_bill_keeps_its_retired_fund_and_its_events(self):
        change(220, is_active=False)
        change(250, is_active=False)
        event = Event2019Factory.create(workday_fund=220)
        bill = Billing.objects.create(event=event, amount=10, date_billed=datetime.date(2027, 1, 1), fund_charged=250)
        offered = self.numbers(BillWorktagForm(bill=bill, events=[event]), 'fund')
        self.assertTrue({220, 250} <= set(offered))
        bill.fund_charged = None
        self.assertNotIn(250, self.numbers(BillWorktagForm(bill=bill, events=[event]), 'fund'))

    def test_more_than_one_fund_can_mark_a_student_organization(self):
        event = Event2019Factory.create(billing_org=OrgFactory.create(category=None, workday_fund=900))
        self.assertEqual(client_type_for(event), ClientType.DEPARTMENT)
        self.assertTrue(changes_client_type(event.billing_org, 810))
        # Retired as well: the records that have it still are what they were.
        change(900, is_student_org=True, is_active=False)
        self.assertEqual(client_type_for(event), ClientType.STUDENT_ORG)
        self.assertFalse(changes_client_type(event.billing_org, 810))
        self.assertIn('Workday funds 810 and 900 are student organizations', client_type_note())

    def test_a_reports_note_names_the_marked_fund(self):
        self.assertIn('Workday fund 810 is a student organization and any other fund is a department',
                      client_type_note())
        change(810, is_student_org=False)
        self.assertIn('any Workday fund is a department', client_type_note())

    def test_the_warning_on_a_client_goes_by_the_marked_funds(self):
        category = ClientCategory.objects.create(name='Clubs', counts_as=ClientCategory.CountsAs.STUDENT_ORG)
        org = OrgFactory.create(category=category, workday_fund=900)
        self.assertIn("isn't a student organization fund", fund_mismatch(org))
        change(900, is_student_org=True)
        self.assertIsNone(fund_mismatch(org))

    def test_the_admin_refuses_what_would_orphan_a_record(self):
        spare, admin = WorkdayFund.objects.create(number=999, name='Spare'), site._registry[WorkdayFund]
        OrgFactory.create(workday_fund=220)
        Billing.objects.create(event=Event2019Factory.create(), amount=10, date_billed=datetime.date(2027, 1, 1),
                               fund_charged=250)
        request = self.client.get(reverse('admin:finance_workdayfund_changelist')).wsgi_request
        for fund, used in ((spare, False), (WorkdayFund.objects.get(number=220), True),
                           (WorkdayFund.objects.get(number=250), True)):
            with self.subTest(fund=fund):
                self.assertEqual(admin.has_delete_permission(request, fund), not used)
                self.assertEqual('number' in admin.get_readonly_fields(request, fund), used)

    def test_the_list_counts_what_has_each_fund(self):
        OrgFactory.create(workday_fund=220)
        event = Event2019Factory.create(workday_fund=220)
        for _ in range(2):
            Billing.objects.create(event=event, amount=10, date_billed=datetime.date(2027, 1, 1), fund_charged=220)
        listed = self.client.get(reverse('admin:finance_workdayfund_changelist')).context['cl'].result_list
        self.assertEqual({fund.number: (fund.clients, fund.events, fund.bills) for fund in listed}[220], (1, 1, 2))

    def test_marking_one_says_that_past_figures_change(self):
        fund = WorkdayFund.objects.get(number=900)
        page = self.client.post(reverse('admin:finance_workdayfund_change', args=[fund.pk]), {
            'number': 900, 'name': 'Project', 'is_student_org': 'on', 'sort_order': 70, 'is_active': 'on'}, follow=True)
        self.assertContains(page, 'in past years&#x27; figures too')
        fund.refresh_from_db()
        self.assertTrue(fund.is_student_org)


class BooksTests(base.ImportFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(reset_finance_cache)

    def test_the_funds_go_with_the_books(self):
        change(220, name='Gifts', is_active=False)
        WorkdayFund.objects.create(number=999, name='Clubs', is_student_org=True)
        config = FinanceSettings.load()
        config.encumbrance_stretch_percent = 5
        config.save()
        books = base.exported()
        base.emptied()
        self.new_store()
        change(220, name='Gift', is_active=True)
        WorkdayFund.objects.filter(number=999).delete()
        FinanceSettings.objects.update(encumbrance_stretch_percent=10)
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        gift = WorkdayFund.objects.get(number=220)
        self.assertEqual((gift.name, gift.is_active), ('Gifts', False))
        self.assertTrue(WorkdayFund.objects.get(number=999).is_student_org)
        self.assertEqual(FinanceSettings.load().encumbrance_stretch_percent, 5)

    def test_an_older_file_marks_the_fund_its_settings_name(self):
        def older(rows):
            return [dict({k: v for k, v in row.items() if not k.startswith('encumbrance_')},
                         student_org_workday_fund='999') for row in rows]
        books = base.edited(base.exported(), {'settings.csv': older,
                                              'workday_funds.csv': lambda rows: []})
        base.emptied()
        self.new_store()
        report, _ = load.load(books, load.Options())
        self.assertTrue(report.ok, report.as_json())
        self.assertFalse([warning for warning in report.warnings if 'does not know' in warning])
        self.assertEqual(list(WorkdayFund.objects.filter(is_student_org=True).values_list('number', flat=True)), [999])
        self.assertEqual(fmt.VERSION, 1)
        self.assertEqual(FinanceSettings.load().encumbrance_stretch_percent, 10)


class HowCloseTests(TestCase):
    """ How near an encumbrance must be, from Finance Configuration. """

    def setUp(self):
        self.addCleanup(reset_finance_cache)

    def test_both_figures_follow_the_settings(self):
        from finance.models import WorkdayTransaction
        from finance.suggestions import _close_enough, encumbrance_close_enough, encumbrance_stretch
        from finance.encumbrances import encumbrance_draw
        self.assertEqual((encumbrance_close_enough(), encumbrance_stretch()), (Decimal('0.25'), Decimal('0.1')))
        line = WorkdayTransaction(net_amount=Decimal('-100.00'))
        before = encumbrance_draw(Decimal('-85.00'), Decimal('-100.00'))
        self.assertTrue(_close_enough(Decimal('-80.00'), line))
        config = FinanceSettings.load()
        config.encumbrance_close_percent, config.encumbrance_stretch_percent = 10, 20
        config.save()
        self.assertFalse(_close_enough(Decimal('-80.00'), line))
        self.assertNotEqual(encumbrance_draw(Decimal('-85.00'), Decimal('-100.00')), before)
