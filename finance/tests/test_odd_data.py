"""
Every finance page copes with what an override lets in.

A check the Treasurer can save past (finance.checks) means data that breaks
the rule can exist: a request SGA never numbered, two budgets in a year, one
ISD on two bills, a bill paid "tomorrow", a discount bigger than the bill. A
page written only for the normal case crashes on it, and the Treasurer is
stuck until a developer ships a fix: exactly what overrides exist to avoid.

So this builds one example of every kind of odd data, written straight to the
tables as an override would leave it, and opens every finance page, form,
report, CSV and PDF over it. Nothing may fail. When a new check is added, add
its odd data to :class:`OddWorld`: this test then covers every page at once.
"""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from django.utils import timezone

from events.tests.generators import OrgFactory
from finance.models import (Billing, BudgetCategory, Encumbrance, FRLineItem, FundingRequest, FundTransfer,
                            MultiBillingCharge, ParsedTransaction, RuleOverride, TransactionStatus,
                            WorkdayTransaction)
from finance.reports import REPORTS
from finance.tests.test_balances import account
from finance.tests.test_billing import multibill as priced_multibill, priced_event
from finance.tests.test_billing_page import bill, days_ago, multibill, show
from finance.tests.test_bill_payments import payment
from finance.tests.test_budgets import day, year, yy, make_budget, workday
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import blank_page, category, fund, revenue_source

TOMORROW = timezone.localdate() + datetime.timedelta(days=1)


def entry(memo, amount, **values):
    """ An entry on a fresh Workday line, written as an override leaves it: no clean(). """
    values.setdefault('effective_date', day())
    values.setdefault('fund_source', fund('legacy'))
    if Decimal(amount) < 0:
        values.setdefault('lnl_spend_category', category('consumables'))
    return ParsedTransaction.objects.create(parent_transaction=workday(memo, amount), amount=Decimal(amount),
                                            **values)


def overridden(record, rule, message='Odd', reason='Really', cleared=False):
    return RuleOverride.objects.create(
        content_type=ContentType.objects.get_for_model(record, for_concrete_model=False), object_id=record.pk,
        rule=rule, message=message, reason=reason, cleared_on=timezone.now() if cleared else None)


class OddWorld:
    """ One of every kind of data a check lets through. """

    def make_odd_world(self):
        # -- SGA Funding --------------------------------------------------
        self.unnumbered = FundingRequest.objects.create(name='Indie Films', reference='?.%s.X' % yy(),
                                                        fiscal_year=year())
        self.another = FundingRequest.objects.create(name='Also unnumbered', reference='F.%s.X' % yy(),
                                                     fiscal_year=year(), is_projection=True)
        self.odd_number = FundingRequest.objects.create(name='Film fest', reference='FILM-FR', fiscal_year=year())
        self.wrong_year = FundingRequest.objects.create(name='Old number', reference='F.%02d.3' % ((year() - 3) % 100),
                                                        fiscal_year=year())
        self.last_year = FundingRequest.objects.create(name='Last year', reference='F.%02d.9' % ((year() - 1) % 100),
                                                       fiscal_year=year() - 1)
        self.over = FRLineItem.objects.create(funding_request=self.unnumbered, name='License',
                                              amount_awarded=Decimal('10.00'))
        self.pending = FRLineItem.objects.create(funding_request=self.unnumbered, name='Pending with money')
        self.denied = FRLineItem.objects.create(funding_request=self.another, name='Denied',
                                                amount_awarded=Decimal('0.00'))
        self.old_line = FRLineItem.objects.create(funding_request=self.last_year, name='Old line',
                                                  amount_awarded=Decimal('100.00'))
        self.budget = make_budget()
        self.second_budget = make_budget(name='Supplementary budget')
        group = BudgetCategory.objects.create(funding_request=self.budget, name='Consumables')
        self.twin_a = FRLineItem.objects.create(funding_request=self.budget, name='Tape', number='4521',
                                                category=group, amount_awarded=Decimal('100.00'))
        self.twin_b = FRLineItem.objects.create(funding_request=self.budget, name='More tape', number='4521',
                                                category=group, amount_awarded=Decimal('50.00'), is_projection=True)

        # -- Entries --------------------------------------------------------
        self.entries = [
            entry('License', '-50.00', fund_source=fund('sga_fr'), fr_line_target=self.over),
            entry('Clamps', '-30.00', fund_source=fund('sga_fr'), fr_line_target=self.pending),
            entry('Denied thing', '-20.00', fund_source=fund('sga_fr'), fr_line_target=self.denied),
            entry('No line', '-15.00', fund_source=fund('sga_fr')),
            entry('Wrong fund line', '-12.00', fund_source=fund('legacy'), fr_line_target=self.old_line),
            entry('Tape', '-40.00', fund_source=fund('sga_budget'), fr_line_target=self.twin_a),
            entry('Reimbursed to legacy', '75.00', fund_source=fund('legacy'),
                  non_event_revenue_type=revenue_source('sga_fr_reimbursement')),
            entry('SGA money unnamed', '60.00', fund_source=fund('sga_fr'),
                  non_event_revenue_type=revenue_source('sga_fr_reimbursement')),
            entry('SGA paid into legacy', '45.00', fund_source=fund('legacy'), funding_request=self.unnumbered,
                  non_event_revenue_type=revenue_source('sga_fr_reimbursement')),
        ]
        header = Encumbrance.objects.create(description='Odd encumbrance')
        self.open_line = ParsedTransaction.objects.create(
            encumbrance=header, amount=Decimal('-25.00'), status=TransactionStatus.PENDING, effective_date=day(),
            fund_source=fund('sga_fr'), lnl_spend_category=category('consumables'), fr_line_target=self.pending)
        self.header = header
        self.unsettled = workday('Still in the queue', '-9.99')

        # -- Billing ----------------------------------------------------------
        self.gala = show('Gala')
        self.gala_bill = bill(self.gala, '250.00', emailed_days_ago=4)
        Billing.objects.filter(pk=self.gala_bill.pk).update(
            isd_number='26110001-ISD', isd_amount=Decimal('250.00'), isd_entered_on=TOMORROW,
            worktag_charged='GRANT-2026', fund_charged=110, sent_on=days_ago(30))
        self.odd_isd = show('Odd ISD')
        self.odd_isd_bill = bill(self.odd_isd, '80.00', paid_days_ago=-1)
        Billing.objects.filter(pk=self.odd_isd_bill.pk).update(isd_number='ISD-7', isd_amount=Decimal('80.00'),
                                                               isd_entered_on=days_ago(2))
        lnl, filmclub = OrgFactory.create(name='LNL'), OrgFactory.create(name='FilmClub')
        # Closed from the Billing page with nothing received for it, on a worktag nobody confirmed.
        self.unpaid = show('Closed unpaid')
        self.unpaid_bill = bill(self.unpaid, '90.00', paid_days_ago=2)
        Billing.objects.filter(pk=self.unpaid_bill.pk).update(worktag_charged='1234-CC')
        overridden(self.unpaid_bill, 'worktag-unconfirmed')
        overridden(self.unpaid_bill, 'closed-money-owed')
        type(self.unpaid).objects.filter(pk=self.unpaid.pk).update(state='closed')
        self.films = multibill([show('Film 1', filmclub), show('Film 2', lnl)], filmclub, emailed_days_ago=1)
        self.films.isd_number, self.films.isd_amount = '26110001-ISD', Decimal('300.00')
        self.films.save()
        self.below_zero = priced_multibill(priced_event('Make good', '100.00', org=lnl), org=lnl,
                                           name='Below zero')
        MultiBillingCharge.objects.create(multibilling=self.below_zero, kind=MultiBillingCharge.PERCENT,
                                          description='Refund overcharge', percent=Decimal('-150'))
        MultiBillingCharge.objects.create(multibilling=self.below_zero, kind=MultiBillingCharge.RENTAL,
                                          description='Haze returned', quantity=1, unit_price=Decimal('-20.00'))
        self.below_zero.recalculate()
        self.isd_payment = payment('26110001-ISD', '550.00', day(), memo='Lens and Lights services for Gala')

        # -- Balances ---------------------------------------------------------
        self.transfer = FundTransfer.objects.create(
            account=account('226-AG'), date=day(), amount=Decimal('5.00'), from_fund=fund('sga_mandatory'),
            to_fund=fund('legacy'), description='Odd transfer')

        # -- Overrides on the records, and ones whose record has gone ------------
        for record, rule in ((self.unnumbered, 'reference-format'), (self.second_budget, 'one-budget-a-year'),
                             (self.twin_b, 'request-id-twice'), (self.over, 'approved-below-spent'),
                             (self.entries[1], 'line-not-approved'), (self.gala_bill, 'isd-after-today'),
                             (self.films, 'isd-twice'), (self.below_zero, 'mixed-clients'),
                             (self.transfer, 'transfer-fund-elsewhere'), (self.open_line, 'line-not-approved'),
                             (self.another, 'side-moved')):
            overridden(record, rule)
        overridden(self.over, 'approved-below-spent', cleared=True)
        gone = workday('Imported by mistake', '-1.00')
        RuleOverride.objects.create(content_type=ContentType.objects.get_for_model(WorkdayTransaction),
                                    object_id=gone.pk, rule='line-removed', message='Sep 1 · $1.00 · Gone',
                                    reason='Wrong file')
        WorkdayTransaction.objects.filter(pk=gone.pk).hard_delete()


class OddDataPagesTests(OddWorld, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.client.force_login(self.user)
        self.make_odd_world()

    def opens(self, url, status=(200, 302)):
        response = self.client.get(url)
        self.assertIn(response.status_code, status, '%s gave %s' % (url, response.status_code))
        return response

    def test_the_ledger_queue_and_balance_pages(self):
        fy = '?fy=%s' % year()
        for name in ('dashboard', 'ledger', 'queue', 'balances', 'events', 'projects',
                     'encumbrance-new', 'transfer-new', 'checkpoint-new', 'opening-balances'):
            self.opens(reverse('finance:' + name))
            self.opens(reverse('finance:' + name) + fy)
        self.opens(reverse('finance:balances') + '?fy=%s' % (year() - 1))
        self.opens(reverse('finance:close-year', args=[year() - 1]))
        for txn in WorkdayTransaction.objects.all():
            self.opens(reverse('finance:txn-detail', args=[txn.pk]))
            self.opens(reverse('finance:txn-remove', args=[txn.pk]))
            self.opens(reverse('finance:suggestions', args=[txn.pk]))
        for item in ParsedTransaction.objects.all():
            if item.parent_transaction_id:
                self.opens(reverse('finance:entry-detail', args=[item.pk]))
            self.opens(reverse('finance:entry-delete', args=[item.pk]))
        self.opens(reverse('finance:encumbrance-edit', args=[self.header.pk]))

    def test_the_sga_funding_pages(self):
        self.opens(reverse('finance:fr-list'))
        self.opens(reverse('finance:fr-list') + '?fy=%s' % year())
        for request in FundingRequest.objects.all():
            for name in ('fr-detail', 'fr-edit', 'fr-move-side'):
                self.opens(reverse('finance:' + name, args=[request.pk]))
        for line in (self.twin_a, self.twin_b):
            self.opens(reverse('finance:fr-line-move-side', args=[self.budget.pk, line.pk]))

    def test_the_billing_pages(self):
        for stage in ('', '?stage=ready', '?stage=waiting-on-client', '?stage=create-isd',
                      '?stage=waiting-on-approval', '?stage=paid', '?stage=no-bill-needed'):
            self.opens(reverse('finance:billing') + stage)
        self.opens(reverse('finance:multibill-list'))
        for made in (self.films, self.below_zero):
            for name in ('multibill-detail', 'multibill-edit', 'multibill-paid', 'multibill-sent',
                         'multibill-worktag', 'multibill-isd', 'multibill-charge-new'):
                self.opens(reverse('finance:' + name, args=[made.pk]))
            for charge in made.charges.all():
                self.opens(reverse('finance:multibill-charge-edit', args=[made.pk, charge.pk]))
            with mock.patch('finance.multibill_invoice.write_weasyprint_pdf', blank_page):
                self.opens(reverse('finance:multibill-pdf', args=[made.pk]), status=(200,))
            self.opens(reverse('finance:multibill-pdf', args=[made.pk]) + '?raw=true', status=(200,))
        for made in (self.gala_bill, self.odd_isd_bill):
            event = made.event_id
            for name in ('bill-paid', 'bill-sent', 'bill-worktag', 'bill-isd', 'bill-edit'):
                self.opens(reverse('finance:' + name, args=[event, made.pk]))
            self.opens(reverse('events:detail', args=[event]))

    @mock.patch('finance.frrf.write_weasyprint_pdf', blank_page)  # SGA's forms; WeasyPrint needs pango
    def test_every_report_and_its_downloads(self):
        self.opens(reverse('finance:reports'))
        for slug in REPORTS:
            url = reverse('finance:report', args=[slug])
            for query in ('', '?fy=%s' % year(), '?format=csv', '?fy=%s&format=csv' % year()):
                self.opens(url + query, status=(200,))
        frrf = reverse('finance:report', args=['fr-report-form'])
        for request in FundingRequest.objects.exclude(kind='budget'):
            self.opens('%s?request=%s' % (frrf, request.pk), status=(200,))
            pdf = self.opens('%s?request=%s&format=pdf' % (frrf, request.pk), status=(200,))
            self.assertEqual(pdf['Content-Type'], 'application/pdf')
        brf = reverse('finance:report', args=['budget-report-form'])
        for budget in (self.budget, self.second_budget):
            self.opens('%s?budget=%s' % (brf, budget.pk), status=(200,))
            self.opens('%s?budget=%s&format=zip' % (brf, budget.pk), status=(200,))
            for line in budget.line_items.all():
                self.opens('%s?budget=%s&format=pdf&line=%s' % (brf, budget.pk, line.pk), status=(200,))
        response = self.opens(reverse('finance:report', args=['overrides']))
        self.assertContains(response, 'Workday lines removed')
        self.assertContains(response, 'Wrong file')

    def test_the_admin(self):
        for model in ('fundingrequest', 'parsedtransaction', 'ruleoverride', 'fundtransfer', 'billing',
                      'workdaytransaction'):
            self.opens(reverse('admin:finance_%s_changelist' % model), status=(200,))
        for record in (self.unnumbered, self.entries[0], self.transfer, self.gala_bill):
            self.opens(reverse('admin:finance_%s_change' % record._meta.model_name, args=[record.pk]), status=(200,))
