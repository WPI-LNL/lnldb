"""
Edge cases of the suggesters, the checks, the filter bar and the multi-bill invoice.

Each test here is for a case nothing else reached: a request with several
lines and one approved, a budget line whose name has no letters, more open
encumbrances than the picker used to hold, a save pressed twice, a year too
long to be a number, memos nobody would write on purpose, and a multi-bill
with every kind of charge at once.
"""
import datetime
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from finance import brf, frrf, multibill_invoice
from finance.billing_forms import BillISDForm, BillPaidForm, BillSentForm, MultiBillChargeForm
from finance.checks import Check
from finance.models import (FRLineItem, FundingKind, FundingRequest, MultiBillingCharge, ParsedTransaction,
                            RuleOverride, TransactionStatus)
from finance.suggestions import (GUESS, MemoFields, encumbrance_match_options, match_budget_line, parse_memo,
                                 suggest_all, suggest_description)
from finance.tests.test_billing import charge, multibill, priced_event
from finance.tests.test_budgets import BudgetWorld, workday
from finance.tests.test_checks import edit_post
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund


class OneApprovedLineTests(FinanceViewTestCase):
    """ What the FR line's caption says when the line was the only one to choose. """

    def setUp(self):
        super().setUp()
        self.request = FundingRequest.objects.create(name='Stage lamps', reference='F.26.40', fiscal_year=2026)
        self.lamps = FRLineItem.objects.create(funding_request=self.request, name='Lamps',
                                               amount_awarded=Decimal('500.00'))

    def line_caption(self, memo):
        found = suggest_all(self.make_txn(amount='-25.00', memo=memo))
        return found['fr_line_target']

    def test_a_request_with_one_line_says_so(self):
        answer = self.line_caption('Gel sheets, gels, (F.26.40)')
        self.assertEqual((answer.value, answer.reason), (self.lamps.pk, 'F.26.40 has only the one line'))

    def test_a_request_with_other_lines_sga_has_not_approved_does_not_say_it_has_one_line(self):
        """ The memo names a line that is pending: the caption must not say there is no such line. """
        FRLineItem.objects.create(funding_request=self.request, name='Gels', amount_awarded=None)
        FRLineItem.objects.create(funding_request=self.request, name='Tape', amount_awarded=Decimal('0.00'))
        answer = self.line_caption('Gel sheets, gels, (F.26.40)')
        self.assertEqual(answer.value, self.lamps.pk)
        self.assertTrue(answer.is_lookup)
        self.assertEqual(answer.reason, 'Lamps is the only line of F.26.40 SGA has approved')

    def test_the_line_the_memo_names_is_still_said_to_be_named(self):
        FRLineItem.objects.create(funding_request=self.request, name='Gels', amount_awarded=None)
        answer = self.line_caption('Par lamps, lamps, (F.26.40)')
        self.assertEqual(answer.reason, 'Memo quotes F.26.40 and names its Lamps line')


class SeveralLinesOneCategoryTests(FinanceViewTestCase):
    """ A memo naming the category several of a request's lines were awarded for doesn't say which line. """

    def setUp(self):
        super().setUp()
        self.request = FundingRequest.objects.create(name='Fall films', reference='A.26.18', fiscal_year=2026)
        self.rights, self.shipping, self.posters = [
            FRLineItem.objects.create(funding_request=self.request, name=name, amount_awarded=Decimal('100.00'),
                                      lnl_spend_category=category('food'), sort_order=order)
            for order, name in enumerate(('Rights', 'Shipping', 'Posters'))]

    def test_the_first_line_is_not_filled_in_for_the_category_they_share(self):
        found = suggest_all(self.make_txn(amount='-25.00', memo='Popcorn, food, (A.26.18)'))
        self.assertIsNone(found['fr_line_target'])
        self.assertEqual(found['fr_request'].value, self.request.pk)
        self.assertEqual(found['spend_category'].value, category('food').pk)

    def test_the_memos_words_can_still_point_to_one_of_them(self):
        found = suggest_all(self.make_txn(amount='-25.00', memo='Poster printing, food, (A.26.18)'))
        self.assertEqual(found['fr_line_target'].value, self.posters.pk)
        self.assertIn('Check it', found['fr_line_target'].reason)

    def test_one_line_awarded_for_the_category_is_still_filled_in(self):
        self.shipping.lnl_spend_category = category('consumables')
        self.shipping.save()
        found = suggest_all(self.make_txn(amount='-25.00', memo='Bubble wrap, consumables, (A.26.18)'))
        self.assertEqual(found['fr_line_target'].value, self.shipping.pk)
        self.assertEqual(found['fr_line_target'].reason, 'Memo quotes A.26.18 and names "consumables"')


class TwoLinesOneNameTests(FinanceViewTestCase):
    """ A request can have two lines of one name, two films' rights say: naming it doesn't say which. """

    def setUp(self):
        super().setUp()
        self.request = FundingRequest.objects.create(name='Fall films', reference='A.26.18', fiscal_year=2026)
        self.first, self.second = [
            FRLineItem.objects.create(funding_request=self.request, name='Film rights', sort_order=order,
                                      amount_awarded=Decimal('100.00')) for order in (1, 2)]

    def line_for(self, memo):
        return suggest_all(self.make_txn(amount='-25.00', memo=memo))['fr_line_target']

    def test_the_first_is_not_filled_in(self):
        self.assertIsNone(self.line_for('Harbor Lights, film rights, (A.26.18)'))

    def test_one_line_of_the_name_is(self):
        self.second.name = 'Posters'
        self.second.save()
        self.assertEqual(self.line_for('Harbor Lights, film rights, (A.26.18)').value, self.first.pk)


class OneNumberOnTwoTests(BudgetWorld, FinanceViewTestCase):
    """ The queue's red tag says what is wrong, and "Unknown request" only when the request is unknown. """

    def tag(self, txn):
        self.grant('view_subledger')
        page = self.client.get(reverse('finance:queue') + '?fy=all')
        self.assertIn(txn, [row['txn'] for row in page.context['rows']])
        self.assertNotContains(page, 'Unknown request')
        return page

    def test_a_payment_whose_isd_is_on_two_bills(self):
        for name in ('Film one', 'Film two'):
            multibill(priced_event(name, '100.00'), name=name, isd_number='26000001-ISD')
        txn = self.make_txn(op='Internal Service Delivery: 26000001-ISD', amount='200.00', memo='Films')
        self.assertIn('is recorded on', suggest_all(txn)['warning'])
        self.assertContains(self.tag(txn), 'ISD on 2 bills')

    def test_a_memo_quoting_a_number_two_requests_share(self):
        self.make_world()
        FundingRequest.objects.create(name='Another', reference=self.request.reference,
                                      fiscal_year=self.request.fiscal_year)
        memo = 'Clamps (%s)' % self.request.reference
        for txn in (workday(memo, '-40.00'), workday(memo, '-41.00', journal=True), workday(memo, '42.00', journal=True)):
            self.assertIn('requests share', suggest_all(txn)['warning'])
            self.assertContains(self.tag(txn), 'Number on 2 requests')


class MoneySGATakesBackTests(BudgetWorld, FinanceViewTestCase):
    """ SGA's journal entry taking money back is in the queue too, and no purchase the report forms would lack. """

    def test_it_is_not_counted_as_spending_missing_from_the_funding_request_form(self):
        self.make_world()
        memo = 'Paid twice (%s)' % self.request.reference
        workday(memo, '-120.00', journal=True)
        bought = workday(memo, '-25.00')
        self.assertEqual(frrf.gather(self.request).unsettled, [bought])

    def test_nor_from_the_budget_form(self):
        self.make_world()
        workday('Unspent budget', '-120.00', journal=True, tracking='SGA Budget')
        bought = workday('Misc order', '-25.00', tracking='SGA Budget')
        quoted = workday('Tape (4521)', '-30.00', journal=True, tracking='SGA Budget')
        self.assertEqual(brf.gather(self.budget).unsettled, [bought, quoted])


class BudgetLineByCategoryTests(FinanceViewTestCase):
    """ A budget line found by the spend category the memo names. """

    def test_a_line_whose_name_has_no_letters_is_still_found_by_its_spend_category(self):
        budget = FundingRequest.objects.create(name='FY26 SGA Budget', kind=FundingKind.BUDGET, fiscal_year=2026)
        odd = FRLineItem.objects.create(funding_request=budget, name='—', number='4521',
                                        amount_awarded=Decimal('100.00'),
                                        lnl_spend_category=category('consumables'))
        FRLineItem.objects.create(funding_request=budget, name='Truss', number='4522',
                                  amount_awarded=Decimal('100.00'))
        budget = FundingRequest.objects.prefetch_related('line_items__lnl_spend_category',
                                                         'line_items__category').get(pk=budget.pk)
        self.assertEqual(match_budget_line(budget, MemoFields('Velcro restock', 'consumables')), odd)

    def test_a_named_line_is_found_by_its_spend_category_as_before(self):
        budget = FundingRequest.objects.create(name='FY26 SGA Budget', kind=FundingKind.BUDGET, fiscal_year=2026)
        tape = FRLineItem.objects.create(funding_request=budget, name='Gaff tape', number='4521',
                                         amount_awarded=Decimal('100.00'),
                                         lnl_spend_category=category('consumables'))
        FRLineItem.objects.create(funding_request=budget, name='Consumables', number='4522',
                                  amount_awarded=Decimal('100.00'))
        budget = FundingRequest.objects.prefetch_related('line_items__lnl_spend_category',
                                                         'line_items__category').get(pk=budget.pk)
        # The line named for the hint comes before the one only awarded for it.
        self.assertNotEqual(match_budget_line(budget, MemoFields('Velcro restock', 'consumables')), tape)


class GroupMoneyOnTheBudgetFormTests(BudgetWorld, FinanceViewTestCase):

    def test_another_sga_fund_on_the_same_workday_line_is_not_the_groups_money(self):
        self.make_world()
        txn = workday('Gaff tape', '-100.00')
        for line, slug in ((self.gaff, 'sga_budget'), (None, 'sga_fr'), (None, 'legacy')):
            ParsedTransaction.objects.create(
                parent_transaction=txn, amount=Decimal('-30.00'), effective_date=txn.accounting_date,
                fund_source=fund(slug), fr_line_target=line, lnl_spend_category=category('consumables'))
        self.assertEqual(brf.gather(self.budget).group, Decimal('30.00'))


class TrackedToTheBudgetTests(BudgetWorld, FinanceViewTestCase):
    """ A line only Workday's Tracking ties to the budget: its captions don't say the memo quoted anything. """

    def test_the_spend_category_caption_does_not_say_the_memo_quoted_the_budget(self):
        self.make_world()
        found = suggest_all(workday('Misc order', '-40.00', tracking='SGA Budget'))
        self.assertEqual(found['spend_category'].value, category('consumables').pk)
        self.assertEqual(found['spend_category'].reason, "%s's lines are awarded for nothing else" % self.budget.name)

    def test_a_request_the_memo_quotes_still_says_so(self):
        self.make_world()
        self.truss.lnl_spend_category = category('consumables')
        self.truss.save()
        FRLineItem.objects.create(funding_request=self.request, name='Clamps', amount_awarded=Decimal('50.00'),
                                  lnl_spend_category=category('consumables'))
        found = suggest_all(workday('Hardware (%s)' % self.request.reference, '-40.00'))
        self.assertEqual(found['spend_category'].reason,
                         'Memo quotes %s, and its lines are awarded for nothing else' % self.request.reference)


class EveryOpenEncumbranceIsOfferedTests(FinanceViewTestCase):
    """ The queue's picker is the only place a line is matched to its encumbrance, so it leaves none out. """

    def test_more_than_eight_open_encumbrances_are_all_in_the_picker(self):
        lines = [ParsedTransaction.objects.create(
            parent_transaction=None, amount=Decimal('-%s.00' % (100 + 50 * number)),
            status=TransactionStatus.PENDING, effective_date=datetime.date(2025, 9, 1),
            description='Order %s' % number, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables')) for number in range(11)]
        txn = self.make_txn(amount='-100.00', memo='Cables')
        offered = [option['value'] for option in encumbrance_match_options(txn)]
        self.assertEqual(sorted(offered), sorted(str(line.pk) for line in lines))
        # Still the best first.
        self.assertEqual(offered[0], str(lines[0].pk))


class SaveAnywayTwiceTests(FinanceViewTestCase):
    """ A save past a check that is sent twice records one override, not two. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'view_fundingrequest', 'manage_fundingrequest')

    def test_the_same_post_twice_records_one_override(self):
        request = FundingRequest.objects.create(name='Film rights', reference='F.26.41', fiscal_year=2026)
        line = FRLineItem.objects.create(funding_request=request, name='Rights', amount_awarded=Decimal('10.00'))
        request.reference = 'FILM-FR'
        url = reverse('finance:fr-edit', args=[request.pk])
        data = edit_post(request, [{'id': str(line.pk), 'name': 'Rights', 'amount_awarded': '10.00'}])
        first = self.client.post(url, data)
        self.assertEqual(first.status_code, 200)
        anyway = dict(data, **{'override-tokens': first.context['override'].initial['tokens'],
                               'override-confirm': 'on', 'override-reason': 'SGA never numbered it'})
        self.assertEqual(self.client.post(url, anyway).status_code, 302)
        self.assertEqual(RuleOverride.objects.count(), 1)
        # The button pressed twice, or the page sent again from the browser's history.
        self.assertEqual(self.client.post(url, anyway).status_code, 302)
        self.assertEqual(RuleOverride.objects.filter(cleared_on__isnull=True).count(), 1)
        self.assertEqual(RuleOverride.objects.count(), 1)


class ChecksAtTheirLimitTests(FinanceViewTestCase):
    """ Each check passes what is exactly at its limit and asks about the first step past it. """

    def setUp(self):
        super().setUp()
        self.bill = multibill(priced_event('Film', '100.00'), name='Films')

    def checks(self, form):
        form.is_valid()
        return sorted(error.rule for errors in form.errors.as_data().values() for error in errors
                      if isinstance(error, Check))

    def test_a_percentage_of_exactly_a_hundred_is_not_asked_about(self):
        for percent, expected in (('100', []), ('-100', []), ('100.01', ['percent-range']),
                                  ('-100.01', ['percent-range'])):
            form = MultiBillChargeForm({'kind': 'percent', 'description': 'Fee', 'quantity': '1', 'percent': percent},
                                       instance=MultiBillingCharge(multibilling=self.bill))
            self.assertEqual(self.checks(form), expected, percent)

    def test_a_rental_of_nothing_is_not_a_credit(self):
        for price, expected in (('0.00', []), ('-0.01', ['rental-credit'])):
            form = MultiBillChargeForm({'kind': 'rental', 'description': 'Screen', 'quantity': '1',
                                        'unit_price': price}, instance=MultiBillingCharge(multibilling=self.bill))
            self.assertEqual(self.checks(form), expected, price)

    def test_today_is_not_after_today(self):
        today = timezone.localdate()
        tomorrow = today + datetime.timedelta(days=1)
        self.bill.date_billed = today
        self.assertEqual(self.checks(BillSentForm({'sent_on': str(today)}, bill=self.bill)), [])
        self.assertEqual(self.checks(BillSentForm({'sent_on': str(tomorrow)}, bill=self.bill)), ['sent-after-today'])
        self.assertEqual(self.checks(BillSentForm({'sent_on': str(today - datetime.timedelta(days=1))},
                                                  bill=self.bill)), ['sent-before-billed'])
        self.assertEqual(self.checks(BillPaidForm({'date_paid': str(today), 'paid_note': 'Cash'}, bill=self.bill)), [])
        self.assertEqual(self.checks(BillPaidForm({'date_paid': str(tomorrow), 'paid_note': 'Cash'}, bill=self.bill)),
                         ['paid-after-today'])
        # The worktag isn't the client's own, so it is asked about whatever the day.
        isd = {'worktag': '1234-CC', 'fund': '', 'amount': '100.00', 'isd_number': '26000001-ISD'}
        self.assertEqual(self.checks(BillISDForm(dict(isd, entered_on=str(today)), bill=self.bill)), ['worktag-unconfirmed'])
        self.assertEqual(self.checks(BillISDForm(dict(isd, entered_on=str(tomorrow)), bill=self.bill)),
                         ['isd-after-today', 'worktag-unconfirmed'])

    def test_approving_exactly_what_is_spent_is_not_asked_about(self):
        self.grant('view_subledger', 'view_fundingrequest', 'manage_fundingrequest')
        request = FundingRequest.objects.create(name='Film rights', reference='F.26.42', fiscal_year=2026)
        line = FRLineItem.objects.create(funding_request=request, name='Rights', amount_awarded=Decimal('100.00'))
        ParsedTransaction.objects.create(
            parent_transaction=self.make_txn(amount='-80.05'), amount=Decimal('-80.05'),
            effective_date=datetime.date(2025, 9, 15), fund_source=fund('sga_fr'),
            lnl_spend_category=category('consumables'), fr_line_target=line)
        url = reverse('finance:fr-edit', args=[request.pk])
        row = {'id': str(line.pk), 'name': 'Rights'}
        self.assertEqual(self.client.post(url, edit_post(request, [dict(row, amount_awarded='80.05')])).status_code, 302)
        stopped = self.client.post(url, edit_post(request, [dict(row, amount_awarded='80.04')]))
        self.assertEqual(stopped.status_code, 200)
        self.assertEqual([tripped.rule for tripped in stopped.context['override'].checks], ['approved-below-spent'])
        self.assertEqual(FRLineItem.objects.get(pk=line.pk).amount_awarded, Decimal('80.05'))


class FilterBarYearTests(FinanceViewTestCase):
    """ A year in the address that could never be one is a slip, not a server error. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger')

    def test_a_year_too_long_to_be_a_number_falls_back(self):
        # Python refuses to read a number of more than 4,300 digits.
        response = self.client.get(reverse('finance:dashboard') + '?fy=' + '9' * 5000)
        self.assertEqual(response.status_code, 200)

    def test_a_year_in_other_digits_or_out_of_range_falls_back(self):
        for year in ('٢٠٢٦', '99999', '0', '-2026', '2026.0', '²'):
            self.assertEqual(self.client.get(reverse('finance:dashboard') + '?fy=' + year).status_code, 200, year)


class OddMemoTests(FinanceViewTestCase):
    """ A memo nobody would write on purpose fills in nothing it shouldn't and never stops the queue. """

    def setUp(self):
        super().setUp()
        self.request = FundingRequest.objects.create(name='Stage lamps', reference='F.26.40', fiscal_year=2026)
        self.lamps = FRLineItem.objects.create(funding_request=self.request, name='Lamps',
                                               amount_awarded=Decimal('500.00'))
        FRLineItem.objects.create(funding_request=self.request, name='Gels', amount_awarded=Decimal('50.00'))

    def test_no_memo_stops_the_suggesters(self):
        memos = ('', ' ', ',,, ((())) ...', '\U0001F4A1\U0001F4A1, \U0001F389, (F.26.40)', 'lamp ' * 1000,
                 ', ' * 2500, '(' * 5000, 'A.26.' * 1000, 'a\tb\nc\r\nd, e', 'F.26.40', '(F.26.40)',
                 'xF.26.40 F.26.40x Box.26.3 F.26.Xmas', '?.26.?', 'X.26.X', 'F.26.99999999999999999999')
        for number, memo in enumerate(memos):
            for amount in ('-25.00', '25.00'):
                txn = self.make_txn(op='OT-%s%s' % (number, amount), amount=amount, memo=memo)
                found = suggest_all(txn)
                self.assertLessEqual(len(suggest_description(txn)), 255)
                self.assertIn(found['kind'], ('expense', 'revenue'))

    def test_a_number_glued_to_other_words_is_not_a_request_number(self):
        self.assertEqual(parse_memo('xF.26.40 F.26.40x Box.26.3 F.26.Xmas').reference, '')

    def test_the_first_of_two_numbers_is_the_one_read(self):
        found = suggest_all(self.make_txn(amount='-25.00', memo='Par lamps, lamps, (F.26.40) and (F.26.99)'))
        self.assertEqual(found['matched_request'], self.request)
        found = suggest_all(self.make_txn(op='OT-2', amount='-25.00',
                                          memo='Par lamps, lamps, (F.26.99) and (F.26.40)'))
        self.assertIsNone(found['matched_request'])
        self.assertIsNone(found['fr_line_target'])
        self.assertIn('F.26.99', found['warning'])

    def test_another_letter_is_only_ever_offered(self):
        """ A.26.40 in the memo against F.26.40 on file: a chip to check, never a filled box. """
        for memo in ('Par lamps, lamps, (A.26.40)', 'Par lamps, lamps, (?.26.40)', 'Par lamps, lamps, (X.26.40)'):
            found = suggest_all(self.make_txn(op=memo, amount='-25.00', memo=memo))
            self.assertIsNone(found['matched_request'], memo)
            self.assertIsNone(found.get('fr_request'), memo)
            self.assertEqual(found['fr_line_target'].source, GUESS, memo)
            self.assertFalse(found['fr_line_target'].is_lookup, memo)
            self.assertEqual(found['near_miss'], self.request, memo)

    def test_a_request_of_another_year_or_side_is_named_and_left_to_the_checks(self):
        """ The memo's number is the Treasurer's own answer, whatever the line's date; the form's checks ask. """
        self.request.is_projection = True
        self.request.save()
        found = suggest_all(self.make_txn(amount='-25.00', date=datetime.date(2023, 9, 15),
                                          memo='Par lamps, lamps, (F.26.40)'))
        self.assertEqual((found['fr_request'].value, found['fr_line_target'].value),
                         (self.request.pk, self.lamps.pk))

    def test_a_request_id_that_is_no_budget_lines_fills_nothing(self):
        found = suggest_all(self.make_txn(amount='-25.00', memo='Velcro restock, consumables, (4521)'))
        self.assertIsNone(found.get('fr_request'))
        self.assertIsNone(found['fr_line_target'])


class MultiBillInvoiceAddsUpTests(FinanceViewTestCase):
    """ The invoice's sections come to its grand total, whatever the bill's own charges are. """

    def test_every_kind_of_charge_at_once(self):
        bill = multibill(priced_event('Film one', '100.05'), priced_event('Film two', '33.33'), name='Films')
        charge(bill, MultiBillingCharge.PERCENT, 'Discount', percent=Decimal('-12.50'))
        charge(bill, MultiBillingCharge.PERCENT, 'Late fee', percent=Decimal('3.33'))
        charge(bill, MultiBillingCharge.RENTAL, 'Projector', unit_price=Decimal('99.99'), quantity=3,
               rental_fee_percent=Decimal('15.00'))
        charge(bill, MultiBillingCharge.RENTAL, 'Screen', unit_price=Decimal('10.01'), quantity=1,
               rental_fee_percent=Decimal('15.00'))
        charge(bill, MultiBillingCharge.RENTAL, 'Cable', unit_price=Decimal('5.00'), quantity=2)
        charge(bill, MultiBillingCharge.ONE_OFF, 'Credit', unit_price=Decimal('-20.00'), quantity=1)
        charge(bill, MultiBillingCharge.ONE_OFF, 'Nothing', unit_price=Decimal('0.00'), quantity=1)
        bill.recalculate()
        data = multibill_invoice.get_multibill_data(bill)
        # Worked out by hand: a percentage and a rental fee are cut to the cent, toward zero.
        self.assertEqual(data['breakdown']['events_total'], Decimal('133.38'))
        self.assertEqual([row['total'] for row in data['adjustments']], [Decimal('-16.67'), Decimal('4.44')])
        self.assertEqual(data['events_subtotal'], Decimal('121.15'))
        self.assertEqual(dict(data['rental_fees']), {Decimal('15.00'): Decimal('44.99') + Decimal('1.50')})
        self.assertEqual(data['breakdown']['rentals_total'], Decimal('366.47'))
        self.assertEqual(data['oneoffs_total'], Decimal('-20.00'))
        self.assertEqual(data['total_cost'], Decimal('467.62'))
        self.assertEqual(data['events_subtotal'] + data['breakdown']['rentals_total'] + data['oneoffs_total']
                         + data['adjustment'], data['total_cost'])
        self.assertEqual(bill.amount, data['total_cost'])

    def test_one_event_and_no_charges(self):
        bill = multibill(priced_event('Film', '0.01'), name='One film')
        data = multibill_invoice.get_multibill_data(bill)
        self.assertEqual((data['total_cost'], data['events_subtotal'], data['adjustment']),
                         (Decimal('0.01'), Decimal('0.01'), 0))
        self.assertEqual(data['first_start'], data['events'][0].datetime_start)
