"""
Fund balances, the year-end close, and the SGA reference rules behind them.

Four layers, tested from the bottom up:

* **The rules.** Money coming in names the fund it adds to; an SGA request
  number is a letter for the body that approved it, the fiscal year, and a
  sequence number, and nothing else but a ? or an X for a part SGA left out.
* **The suggestions.** Workday's Tracking worktag names the fund, an account's
  own money fills in when nothing else does, a reimbursement memo files into
  the funding-request fund, and a memo quoting A.27.16 when lnldb holds F.27.16
  offers that request as a question rather than an answer.
* **The arithmetic.** Each account's cash from a Workday balance, split between
  its funds, with the unfiled remainder as its own row so the funds always add
  back up to the cash.
* **The pages**: the balance page, the inputs behind it, closing a year and
  reopening it.
"""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.messages import get_messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from events.models import EventKind, StatusChange
from events.tests.generators import Event2019Factory
from finance import balances
from finance.forms import ReconcileForm
from finance.models import (BalanceCheckpoint, Billing, FiscalYearClose, FRLineItem,
                            FundBehaviour, FundingRequest, FundTransfer, MultiBilling,
                            NoBillNeeded, ParsedTransaction, PartitionCode, TransactionStatus,
                            WorkdayTransaction, account_own_funds, books_start_date,
                            own_fund_for_account, reference_key, reset_finance_cache, FundSource)
from finance.suggestions import (DEFAULT, EXPORT, GUESS, MEMO, funding_request_references,
                                 near_miss_funding_request, suggest_all, suggest_fund_source)
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund, revenue_source

MAIN = '226-AG Lens & Light Club'
PROJECTION = '315-AG Projection'
FY26 = 2026


def account(code):
    return PartitionCode.objects.get(code=code)


def line(date, amount, memo='', org=MAIN, **worktags):
    """ A saved bank line on an account. """
    tags = {'student_organization': org} if org else {}
    tags.update(worktags)
    return WorkdayTransaction.objects.create(
        operational_transaction='OT-%s-%s' % (date.isoformat(), amount),
        accounting_date=date, net_amount=Decimal(amount), memo=memo, worktags_json=tags)


def filed(txn, fund_slug=None, amount=None, **extra):
    """ One slice covering ``txn`` (or ``amount`` of it), written straight to the table. """
    return ParsedTransaction.objects.create(
        parent_transaction=txn, amount=Decimal(amount or txn.net_amount),
        effective_date=txn.accounting_date, status=TransactionStatus.SETTLED,
        fund_source=fund(fund_slug) if fund_slug else None, **extra)


def checkpoint(code, as_of, balance):
    return BalanceCheckpoint.objects.create(account=account(code), as_of=as_of,
                                            balance=Decimal(balance))


def row_for(statement, code, slug):
    """ One fund's row on one account's statement. """
    for row in statement.account(code).rows:
        if row.fund is not None and row.fund.slug == slug:
            return row
    raise AssertionError("%s has no %s row" % (code, slug))


class LedgerFixture:
    """
    A year of 226-AG, small enough to add up by hand.

    The account held $10,000 the night the books started. Then:

    ===========  =========  ====================  ======================
    Jul 10       +1,000     event billing         Legacy
    Aug 1        +5,000     the SGA budget lands  SGA Budget
    Sep 1        -6,000     budget spending       SGA Budget (overspent)
    Oct 1          -800     funding request       SGA Funding Request
    Feb 1          +500     SGA reimburses part   SGA Funding Request
    Mar 1          -200     still in the queue    (unfiled)
    ===========  =========  ====================  ======================

    so on June 30 it holds $9,500: Legacy $11,000, the budget $1,000 overspent,
    $300 still owed by SGA, and $200 not filed.
    """

    def build_year(self):
        self.billing = line(datetime.date(2025, 7, 10), '1000.00', 'ISD billing')
        filed(self.billing, 'legacy', non_event_revenue_type=revenue_source('donations'))
        self.deposit = line(datetime.date(2025, 8, 1), '5000.00', 'SGA budget allocation')
        filed(self.deposit, 'sga_budget', non_event_revenue_type=revenue_source('sga_baseline'))
        self.budget_spend = line(datetime.date(2025, 9, 1), '-6000.00', 'Console')
        filed(self.budget_spend, 'sga_budget', lnl_spend_category=category('consumables'))
        self.fr_spend = line(datetime.date(2025, 10, 1), '-800.00', 'Rights (F.26.6)')
        filed(self.fr_spend, 'sga_fr', lnl_spend_category=category('consumables'))
        self.reimbursement = line(datetime.date(2026, 2, 1), '500.00', 'F.26.6 Film Rights')
        filed(self.reimbursement, 'sga_fr',
              non_event_revenue_type=revenue_source('sga_fr_reimbursement'))
        self.unfiled = line(datetime.date(2026, 3, 1), '-200.00', 'Not yet')
        self.year_end = checkpoint('226-AG', datetime.date(2026, 6, 30), '9500.00')


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------

class SeededFundTests(TestCase):
    """ What the seed says about the funds every install starts with. """

    def test_each_seeded_fund_says_how_it_behaves_and_where_it_is_held(self):
        expected = {
            'legacy': (FundBehaviour.CARRIES, '226-AG', 'Student Org Legacy Funds'),
            'sga_budget': (FundBehaviour.RETURNS, '226-AG', 'SGA Budget'),
            'sga_fr': (FundBehaviour.REIMBURSED, '226-AG', 'SGA Funding Request'),
            'sga_mandatory': (FundBehaviour.CARRIES, '315-AG', ''),
        }
        for slug, (behaviour, code, tracking) in expected.items():
            row = fund(slug)
            self.assertEqual((row.behaviour, row.account.code, row.workday_tracking_values),
                             (behaviour, code, tracking), slug)

    def test_each_account_has_money_of_its_own(self):
        """ The carry-forward fund held in an account is what is left of it. """
        self.assertEqual(own_fund_for_account('226-AG'), fund('legacy'))
        self.assertEqual(own_fund_for_account('315-AG'), fund('sga_mandatory'))
        self.assertIsNone(own_fund_for_account('999-XX'))

    def test_a_fund_that_stops_carrying_forward_stops_being_an_accounts_own(self):
        reset_finance_cache('own_funds')
        self.addCleanup(reset_finance_cache, 'own_funds')
        legacy = fund('legacy')
        legacy.behaviour = FundBehaviour.RETURNS
        legacy.save()
        self.assertNotIn('226-AG', account_own_funds())


class RevenueFundRuleTests(TestCase):
    """ Money coming in names the fund it adds to; it still has no spend category. """

    def test_revenue_may_name_a_fund(self):
        txn = line(datetime.date(2025, 9, 1), '500.00', 'Fall Concert')
        entry = ParsedTransaction(parent_transaction=txn, amount=Decimal('500.00'),
                                  non_event_revenue_type=revenue_source('donations'),
                                  fund_source=fund('legacy'))
        entry.full_clean()
        entry.save()
        self.assertEqual(entry.fund_source, fund('legacy'))

    def test_the_database_still_refuses_a_spend_category_on_revenue(self):
        txn = line(datetime.date(2025, 9, 1), '500.00')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ParsedTransaction.objects.create(
                    parent_transaction=txn, amount=Decimal('500.00'),
                    fund_source=fund('legacy'), lnl_spend_category=category('consumables'))

    def test_a_reimbursement_need_not_name_a_funding_request_line(self):
        """
        Only spending burns down a line; money coming back names the request
        it repays instead.
        """
        txn = line(datetime.date(2025, 9, 1), '500.00')
        request = FundingRequest.objects.create(name='Film Rights', reference='F.26.6',
                                                fiscal_year=2026)
        entry = ParsedTransaction(parent_transaction=txn, amount=Decimal('500.00'),
                                  non_event_revenue_type=revenue_source('sga_fr_reimbursement'),
                                  fund_source=fund('sga_fr'), funding_request=request)
        entry.full_clean()


class SGAReferenceTests(TestCase):
    """
    A, F, S or E for the body, or SGA's mistaken ?; the fiscal year; the number
    within that body's year. A ? or an X stands for a letter or a number SGA
    never gave.
    """

    def _request(self, reference, fiscal_year=2027):
        return FundingRequest(name='Summer OpEx', reference=reference, fiscal_year=fiscal_year)

    def test_each_body_letter_is_accepted(self):
        for reference in ('A.27.16', 'F.27.16', 'S.27.2', 'E.27.3'):
            self._request(reference).full_clean()

    def test_a_question_mark_for_the_letter_is_accepted(self):
        """ SGA sometimes numbers a request ?.27.5, and its memos quote it that way. """
        request = self._request('?. 27. 5')
        request.full_clean()
        self.assertEqual(request.reference, '?.27.5')

    def test_a_question_mark_still_has_to_carry_the_requests_year(self):
        with self.assertRaises(ValidationError) as ctx:
            self._request('?.26.5', fiscal_year=2027).full_clean()
        self.assertIn('FY26', str(ctx.exception))

    def test_the_reference_is_tidied_up(self):
        request = self._request('f. 27. 16')
        request.full_clean()
        self.assertEqual(request.reference, 'F.27.16')

    def test_another_letter_is_refused(self):
        with self.assertRaises(ValidationError) as ctx:
            self._request('B.27.16').full_clean()
        self.assertIn('reference', ctx.exception.error_dict)

    def test_the_year_in_the_number_has_to_be_the_requests_year(self):
        with self.assertRaises(ValidationError) as ctx:
            self._request('A.26.4', fiscal_year=2027).full_clean()
        self.assertIn('FY26', str(ctx.exception))

    def test_no_reference_is_fine(self):
        self._request('').full_clean()

    def test_the_letter_names_who_approved_it(self):
        self.assertEqual(self._request('A.27.16').approving_body, 'Appropriations Committee')
        self.assertEqual(self._request('F.27.16').approving_body, 'Financial Board')
        self.assertEqual(self._request('S.27.2').approving_body, 'Senate')
        self.assertEqual(self._request('E.27.3').approving_body, 'Exec')
        self.assertEqual(self._request('?.27.5').approving_body, '')
        self.assertEqual(self._request('').approving_body, '')

    def test_a_memo_is_only_read_for_those_letters(self):
        self.assertEqual(funding_request_references('Velcro, consumables, (a.27.16)'),
                         ['A.27.16'])
        self.assertEqual(funding_request_references('Crew pizza, food, (e.27.3)'), ['E.27.3'])
        self.assertEqual(funding_request_references('Invoice B.25.12 for cable'), [])

    def test_a_memo_is_read_for_a_question_mark(self):
        self.assertEqual(funding_request_references('Gels, consumables, (?.27.5)'), ['?.27.5'])
        self.assertEqual(funding_request_references('?.27.5 Spring Concert'), ['?.27.5'])

    def test_a_question_mark_ending_a_word_is_not_a_reference(self):
        self.assertEqual(funding_request_references('Paid?.27.5'), [])

    # -- a request SGA never numbered (the Indie Films request) --------------

    def test_an_unknown_number_is_accepted_as_question_mark_or_x(self):
        for written, saved in (('?.25.X', '?.25.X'), ('?.25.?', '?.25.?'), ('f.25.x', 'F.25.X'),
                               ('X.25.X', 'X.25.X'), ('x.25.16', 'X.25.16')):
            request = self._request(written, fiscal_year=2025)
            request.full_clean()
            self.assertEqual(request.reference, saved)

    def test_an_unnumbered_request_still_carries_its_year(self):
        with self.assertRaises(ValidationError) as ctx:
            self._request('?.24.X', fiscal_year=2025).full_clean()
        self.assertIn('FY24', str(ctx.exception))

    def test_other_stand_ins_are_refused(self):
        for reference in ('?.25.Y', '?.?.X', '?.25.XX', '?.25.16X'):
            with self.assertRaises(ValidationError):
                self._request(reference, fiscal_year=2025).full_clean()

    def test_whether_sga_numbered_it(self):
        self.assertTrue(self._request('?.25.X').is_unnumbered)
        self.assertTrue(self._request('F.25.?').is_unnumbered)
        self.assertFalse(self._request('?.25.16').is_unnumbered)
        self.assertFalse(self._request('F.25.16').is_unnumbered)
        self.assertFalse(self._request('').is_unnumbered)

    def test_an_x_for_the_letter_names_no_body(self):
        self.assertEqual(self._request('X.25.X').approving_body, '')
        self.assertEqual(self._request('F.25.X').approving_body, 'Financial Board')

    def test_question_mark_and_x_compare_as_the_same(self):
        self.assertEqual(reference_key('?.25.X'), reference_key('x.25.?'))
        self.assertEqual(reference_key('f.27.16'), 'F.27.16')
        self.assertNotEqual(reference_key('?.25.X'), reference_key('F.25.X'))

    def test_a_memo_is_read_for_an_unknown_number(self):
        self.assertEqual(funding_request_references('Swank, films, (?.25.X)'), ['?.25.X'])
        self.assertEqual(funding_request_references('Swank, films, (?.25.x)'), ['?.25.X'])
        self.assertEqual(funding_request_references('Swank, films, (?.25.?)'), ['?.25.?'])
        self.assertEqual(funding_request_references('x.25.12 Films'), ['X.25.12'])

    def test_an_x_inside_a_word_is_not_a_reference(self):
        self.assertEqual(funding_request_references('Box.25.3'), [])
        self.assertEqual(funding_request_references('F.25.Xmas lights'), [])
        self.assertEqual(funding_request_references('F.25.12a'), [])

    def test_a_number_ending_a_question_is_still_read(self):
        self.assertEqual(funding_request_references('Was this F.26.6?'), ['F.26.6'])


# ---------------------------------------------------------------------------
# The suggestions
# ---------------------------------------------------------------------------

class NearMissReferenceTests(TestCase):
    """
    A memo quoting A.27.16 while lnldb holds F.27.16.

    Two different requests by SGA's numbering, and the queue may not treat them
    as one. But LNL's memos did exactly this for a whole summer, so the request
    with the same number is offered, as a chip, with the question spelled out.
    """

    def setUp(self):
        self.request = FundingRequest.objects.create(name='Summer OpEx', reference='F.27.16',
                                                     fiscal_year=2027)
        self.consumables = FRLineItem.objects.create(
            funding_request=self.request, name='Consumables', amount_awarded=Decimal('500.00'),
            lnl_spend_category=category('consumables'))
        FRLineItem.objects.create(funding_request=self.request, name='Maintenance and Repair',
                                  amount_awarded=Decimal('900.00'))
        self.txn = line(datetime.date(2026, 7, 22), '-15.45',
                        'Velcro restock, consumables, (A.27.16)')

    def test_the_request_with_the_same_number_is_found(self):
        self.assertEqual(near_miss_funding_request('A.27.16'), self.request)

    def test_a_different_number_or_year_is_not_a_near_miss(self):
        self.assertIsNone(near_miss_funding_request('A.27.17'))
        self.assertIsNone(near_miss_funding_request('A.26.16'))

    def test_two_candidates_is_a_question_this_cannot_answer(self):
        FundingRequest.objects.create(name='Big ask', reference='S.27.16', fiscal_year=2027)
        self.assertIsNone(near_miss_funding_request('A.27.16'))

    def test_the_line_is_offered_as_a_chip_and_never_filled_in(self):
        found = suggest_all(self.txn)
        self.assertEqual(found['near_miss'], self.request)
        self.assertEqual(found['fr_line_target'].value, self.consumables.pk)
        self.assertEqual(found['fr_line_target'].source, GUESS)
        self.assertIn('F.27.16', found['fr_line_target'].reason)

        form = ReconcileForm(parent_transaction=self.txn, prefix='t%s' % self.txn.pk)
        self.assertNotIn('fr_line_target', form.autofilled)

    def test_an_empty_choice_on_the_queue_is_blank(self):
        form = ReconcileForm(parent_transaction=self.txn, prefix='t%s' % self.txn.pk)
        self.assertNotIn('---------', form.as_p())

    def test_the_fund_is_still_filled_in(self):
        """ Every SGA number is a funding request, whichever one it turns out to be. """
        found = suggest_all(self.txn)
        self.assertEqual(found['fund_source'].value, fund('sga_fr').pk)
        self.assertEqual(found['fund_source'].source, MEMO)

    def test_the_warning_names_both_requests(self):
        warning = suggest_all(self.txn)['warning']
        self.assertIn('A.27.16', warning)
        self.assertIn('F.27.16', warning)

    def test_a_closed_request_is_named_and_not_offered_again(self):
        FundingRequest.objects.create(name='Spring OpEx', reference='A.27.16', fiscal_year=2027, closed=True)
        found = suggest_all(self.txn)
        self.assertIn('A.27.16 (Spring OpEx), which is closed', found['warning'])
        self.assertEqual((found['near_miss'], found['unknown_request'], found['warning_label']),
                         (None, None, 'Closed request'))

    def test_an_exact_match_is_not_a_near_miss(self):
        txn = line(datetime.date(2026, 7, 22), '-15.45', 'Velcro, consumables, (F.27.16)')
        found = suggest_all(txn)
        self.assertIsNone(found['near_miss'])
        self.assertEqual(found['fr_line_target'].source, MEMO)
        self.assertEqual(found['warning'], '')

    def test_a_question_mark_in_the_memo_is_a_near_miss(self):
        """ SGA's ?.27.16 may be the F.27.16 lnldb holds: a question, not a match. """
        txn = line(datetime.date(2026, 7, 22), '-15.45', 'Velcro, consumables, (?.27.16)')
        found = suggest_all(txn)
        self.assertEqual(found['near_miss'], self.request)
        self.assertEqual(found['fr_line_target'].source, GUESS)

    def test_a_question_mark_in_lnldb_is_a_near_miss(self):
        self.request.reference = '?.27.16'
        self.request.save()
        self.assertEqual(near_miss_funding_request('F.27.16'), self.request)

    def test_a_question_mark_on_both_sides_is_an_exact_match(self):
        self.request.reference = '?.27.16'
        self.request.save()
        txn = line(datetime.date(2026, 7, 22), '-15.45', 'Velcro, consumables, (?.27.16)')
        found = suggest_all(txn)
        self.assertIsNone(found['near_miss'])
        self.assertEqual(found['fr_request'].value, self.request.pk)
        self.assertEqual(found['fr_line_target'].value, self.consumables.pk)
        self.assertEqual(found['fr_line_target'].source, MEMO)


class UnnumberedRequestQueueTests(TestCase):
    """
    A request SGA never numbered, saved as ?.25.X: the Indie Films request.
    The queue finds it from a memo that writes the number either way, offers
    it as nobody's near miss, and fills in nothing when two share the number.
    """

    def setUp(self):
        self.request = FundingRequest.objects.create(name='Indie Films', reference='?.25.X',
                                                     fiscal_year=2025)
        self.rights = FRLineItem.objects.create(
            funding_request=self.request, name='Film Rights', amount_awarded=Decimal('3000.00'))

    def spend(self, memo):
        return line(datetime.date(2024, 9, 7), '-1000.00', memo)

    def test_a_memo_quoting_it_either_way_fills_it_in(self):
        for memo in ('Ghostbusters, Film Rights, (?.25.X)', 'Ghostbusters, Film Rights, (?.25.?)'):
            found = suggest_all(self.spend(memo))
            self.assertEqual(found['fr_request'].value, self.request.pk)
            self.assertEqual(found['fr_line_target'].value, self.rights.pk)
            self.assertEqual(found['fund_source'].value, fund('sga_fr').pk)
            self.assertEqual(found['warning'], '')

    def test_it_is_nobodys_near_miss(self):
        """ No number means nothing to share one with, and nothing to crash on. """
        FundingRequest.objects.create(name='Posters', reference='F.25.12', fiscal_year=2025)
        self.assertIsNone(near_miss_funding_request('?.25.X'))
        self.assertIsNone(near_miss_funding_request('F.25.X'))
        found = suggest_all(self.spend('Posters, Film Rights, (F.25.X)'))
        self.assertIsNone(found['near_miss'])

    def test_numbered_requests_still_near_miss_beside_it(self):
        numbered = FundingRequest.objects.create(name='Posters', reference='F.25.12',
                                                 fiscal_year=2025)
        self.assertEqual(near_miss_funding_request('A.25.12'), numbered)

    def test_two_requests_sharing_the_number_fill_in_neither(self):
        other = FundingRequest.objects.create(name='C25 Films', reference='?.25.?',
                                              fiscal_year=2025)
        FRLineItem.objects.create(funding_request=other, name='Film Rights',
                                  amount_awarded=Decimal('900.00'))
        found = suggest_all(self.spend('Ghostbusters, Film Rights, (?.25.X)'))
        self.assertIsNone(found['fr_request'])
        self.assertIsNone(found['fr_line_target'])
        self.assertIsNone(found['unknown_request'])
        self.assertIn('2 requests share', found['warning'])
        self.assertIn('Indie Films', found['warning'])
        self.assertIn('C25 Films', found['warning'])

    def test_sgas_payment_for_it_names_it(self):
        from finance.tests.test_revenue_sources import sga_line
        txn = sga_line('?.25.X Indie Films', '3000.00', date=datetime.date(2025, 1, 10))
        found = suggest_all(txn)
        self.assertEqual(found['funding_request'].value, self.request.pk)
        self.assertEqual(found['warning'], '')


class FundSuggestionTests(TestCase):
    """ Which fund a line names, most specific evidence first. """

    def test_the_tracking_worktag_names_the_fund(self):
        reset_finance_cache('fund_tracking')
        txn = line(datetime.date(2026, 8, 19), '-311.04', 'CTX#71443', tracking='SGA Budget')
        suggestion = suggest_fund_source(txn)
        self.assertEqual(suggestion.value, fund('sga_budget').pk)
        self.assertEqual(suggestion.source, EXPORT)
        self.assertIn('Tracking', suggestion.reason)

    def test_a_memo_reference_beats_the_tracking_worktag(self):
        txn = line(datetime.date(2026, 8, 19), '-20.00', 'Rights (A.27.18)',
                   tracking='Student Org Legacy Funds')
        suggestion = suggest_fund_source(txn, reference='A.27.18')
        self.assertEqual(suggestion.value, fund('sga_fr').pk)

    def test_a_projection_line_is_projection_money(self):
        txn = line(datetime.date(2026, 8, 19), '-40.00', 'Popcorn', org=PROJECTION)
        suggestion = suggest_fund_source(txn)
        self.assertEqual(suggestion.value, fund('sga_mandatory').pk)
        self.assertEqual(suggestion.source, DEFAULT)
        self.assertIn("315-AG's own money", suggestion.reason)

    def test_a_reimbursement_lands_in_the_funding_request_fund(self):
        # SGA pays with a journal entry naming nobody; see is_sga_transfer.
        txn = WorkdayTransaction.objects.create(
            accounting_date=datetime.date(2026, 6, 12), net_amount=Decimal('10500.25'),
            memo='F.26.86 Film Posters and Popcorn',
            worktags_json={'student_organization': MAIN,
                           'journal': '26060012-JE - Worcester Polytechnic Institute'})
        suggestion = suggest_all(txn)['fund_source']
        self.assertEqual(suggestion.value, fund('sga_fr').pk)
        self.assertEqual(suggestion.source, MEMO)

    def test_event_billing_is_the_accounts_own_money(self):
        txn = line(datetime.date(2025, 9, 2), '400.00', 'Fall Concert')
        suggestion = suggest_all(txn)['fund_source']
        self.assertEqual(suggestion.value, fund('legacy').pk)
        self.assertEqual(suggestion.source, DEFAULT)


class RevenueFundFormTests(TestCase):
    """ The queue asks money coming in which fund it goes into. """

    def setUp(self):
        self.txn = line(datetime.date(2025, 9, 2), '400.00', 'Fall Concert')

    def _form(self, data=None):
        return ReconcileForm(data, parent_transaction=self.txn, prefix='t')

    def test_the_fund_is_on_a_revenue_row_and_filled_in(self):
        form = self._form()
        self.assertEqual(form.fields['fund_source'].label, "Into fund")
        self.assertEqual(form.initial['fund_source'], fund('legacy').pk)
        self.assertNotIn('lnl_spend_category', form.fields)

    def test_the_fund_is_required(self):
        form = self._form({'t-non_event_revenue_type': revenue_source('donations').pk})
        self.assertFalse(form.is_valid())
        self.assertIn('fund_source', form.errors)

    def test_a_revenue_row_saves_with_its_fund(self):
        form = self._form({'t-non_event_revenue_type': revenue_source('donations').pk,
                           't-fund_source': fund('legacy').pk})
        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        self.assertEqual(entry.fund_source, fund('legacy'))

    def test_a_refund_takes_its_fund_from_the_purchase(self):
        purchase_line = line(datetime.date(2025, 9, 1), '-90.00', 'Cable')
        # SGA Budget spending is on a budget line, and its refund goes back to it.
        budget = FundingRequest.objects.create(kind='budget', fiscal_year=2026,
                                               name='FY26 SGA Budget')
        cables = FRLineItem.objects.create(funding_request=budget, name='Cables', number='4530',
                                           amount_awarded=Decimal('500.00'))
        purchase = filed(purchase_line, 'sga_budget', lnl_spend_category=category('consumables'),
                         fr_line_target=cables)
        credit = line(datetime.date(2025, 9, 5), '90.00', 'Cable return')
        form = ReconcileForm({'t-refund_of': purchase.pk}, parent_transaction=credit, prefix='t')
        self.assertNotIn('fund_source', form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().fund_source, fund('sga_budget'))


# ---------------------------------------------------------------------------
# The arithmetic
# ---------------------------------------------------------------------------

class BooksStartTests(TestCase):

    def test_the_books_start_with_the_fiscal_year_of_the_first_line(self):
        self.assertIsNone(books_start_date())
        line(datetime.date(2025, 9, 12), '-10.00')
        self.assertEqual(books_start_date(), datetime.date(2025, 7, 1))

    def test_an_older_line_moves_the_books_back(self):
        line(datetime.date(2025, 9, 12), '-10.00')
        line(datetime.date(2018, 9, 4), '-10.00')
        self.assertEqual(books_start_date(), datetime.date(2018, 7, 1))


class StatementTests(LedgerFixture, TestCase):
    """ One year of 226-AG, split between its funds and added back up. """

    def setUp(self):
        self.build_year()
        self.year = balances.statement(FY26)
        self.main = self.year.account('226-AG')

    def test_the_cash_is_counted_from_the_workday_balance(self):
        """ Entered on June 30, and worked backwards to the night the books opened. """
        self.assertEqual(self.main.closing_cash, Decimal('9500.00'))
        self.assertEqual(self.main.opening_cash, Decimal('10000.00'))

    def test_the_accounts_own_money_holds_the_opening_and_what_it_earned(self):
        legacy = row_for(self.year, '226-AG', 'legacy')
        self.assertTrue(legacy.is_own)
        self.assertEqual((legacy.opening, legacy.received, legacy.spent, legacy.closing),
                         (Decimal('10000.00'), Decimal('1000.00'), Decimal('0.00'),
                          Decimal('11000.00')))
        self.assertEqual(legacy.status, "Carries forward")

    def test_an_overspent_budget_says_so(self):
        budget = row_for(self.year, '226-AG', 'sga_budget')
        self.assertEqual((budget.received, budget.spent, budget.closing),
                         (Decimal('5000.00'), Decimal('6000.00'), Decimal('-1000.00')))
        self.assertIn("Overspent", budget.status)

    def test_a_funding_request_balance_is_what_sga_still_owes(self):
        requests = row_for(self.year, '226-AG', 'sga_fr')
        self.assertEqual(requests.closing, Decimal('-300.00'))
        self.assertEqual(requests.status, "Awaiting reimbursement from SGA")

    def test_unfiled_lines_are_a_row_of_their_own_and_everything_adds_up(self):
        self.assertEqual(self.main.unfiled_closing, Decimal('-200.00'))
        self.assertEqual(self.main.funds_total, self.main.closing_cash)
        self.assertEqual(self.main.out_of_balance, Decimal('0.00'))

    def test_a_pending_entry_counts_and_only_the_rest_of_its_line_is_not_settled(self):
        """ As the Balances page's notes say: every entry on a Workday line counts, Pending ones too. """
        filed(self.unfiled, 'legacy', amount='-150.00', lnl_spend_category=category('consumables'))
        ParsedTransaction.objects.filter(parent_transaction=self.unfiled).update(status=TransactionStatus.PENDING)
        year = balances.statement(FY26)
        main = year.account('226-AG')
        self.assertEqual(row_for(year, '226-AG', 'legacy').spent, Decimal('150.00'))
        self.assertEqual(main.unfiled_closing, Decimal('-50.00'))
        self.assertEqual(main.out_of_balance, Decimal('0.00'))

    def test_a_later_workday_balance_checks_the_arithmetic(self):
        checkpoint('226-AG', datetime.date(2026, 3, 31), '9400.00')
        year = balances.statement(FY26)
        rows = {row.checkpoint.as_of: row for row in year.account('226-AG').checkpoints}
        # The earliest balance anchors now, so March 31 is taken as given...
        self.assertTrue(rows[datetime.date(2026, 3, 31)].is_anchor)
        self.assertEqual(rows[datetime.date(2026, 3, 31)].computed, Decimal('9400.00'))
        # ...and June 30, with no lines in between, is $100 more than it can be.
        self.assertEqual(rows[datetime.date(2026, 6, 30)].computed, Decimal('9400.00'))
        self.assertEqual(rows[datetime.date(2026, 6, 30)].difference, Decimal('100.00'))

    def test_a_slice_naming_no_fund_is_the_accounts_own_money(self):
        gift = line(datetime.date(2025, 11, 1), '50.00', 'Alumni gift')
        filed(gift, None, non_event_revenue_type=revenue_source('donations'))
        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'legacy').received, Decimal('1050.00'))

    def test_a_refund_counts_against_spending_not_as_income(self):
        credit = line(datetime.date(2025, 9, 20), '100.00', 'Console part returned')
        purchase = ParsedTransaction.objects.get(parent_transaction=self.budget_spend)
        filed(credit, 'sga_budget', refund_of=purchase,
              lnl_spend_category=category('consumables'))
        budget = row_for(balances.statement(FY26), '226-AG', 'sga_budget')
        self.assertEqual((budget.received, budget.spent),
                         (Decimal('5000.00'), Decimal('5900.00')))

    def test_an_encumbrance_is_reserved_not_spent(self):
        ParsedTransaction.objects.create(
            amount=Decimal('-250.00'), effective_date=datetime.date(2026, 5, 1),
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'),
            description='Hazer fluid')
        legacy = row_for(balances.statement(FY26), '226-AG', 'legacy')
        self.assertEqual(legacy.closing, Decimal('11000.00'))
        self.assertEqual(legacy.encumbered, Decimal('250.00'))
        self.assertEqual(legacy.available, Decimal('10750.00'))
        self.assertIsNone(legacy.to_reimburse)

    def test_an_encumbered_funding_request_has_more_to_reimburse_not_less_free(self):
        """ SGA pays after the spending, so nothing on it is ever free to spend. """
        ParsedTransaction.objects.create(
            amount=Decimal('-150.00'), effective_date=datetime.date(2026, 5, 1),
            fund_source=fund('sga_fr'), lnl_spend_category=category('consumables'),
            description='Film posters')
        requests = row_for(balances.statement(FY26), '226-AG', 'sga_fr')
        self.assertEqual((requests.closing, requests.encumbered),
                         (Decimal('-300.00'), Decimal('150.00')))
        self.assertIsNone(requests.available)
        self.assertEqual(requests.to_reimburse, Decimal('450.00'))
        self.assertEqual(requests.after_encumbrances, Decimal('-450.00'))
        account = balances.statement(FY26).account('226-AG')
        self.assertEqual(account.owed_by_sga, Decimal('450.00'))
        self.assertEqual(account.after_encumbrances, Decimal('9350.00'))

    def test_only_a_balance_to_act_on_needs_attention(self):
        """ A funding request below zero is SGA owing LNL, as usual; an overspent budget is not. """
        year = balances.statement(FY26)
        self.assertTrue(row_for(year, '226-AG', 'sga_budget').needs_attention)
        self.assertFalse(row_for(year, '226-AG', 'sga_fr').needs_attention)
        self.assertFalse(row_for(year, '226-AG', 'legacy').needs_attention)

    def test_each_column_adds_up_across_the_funds(self):
        ParsedTransaction.objects.create(
            amount=Decimal('-250.00'), effective_date=datetime.date(2026, 5, 1),
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'),
            description='Hazer fluid')
        main = balances.statement(FY26).account('226-AG')
        self.assertEqual((main.received, main.spent, main.transferred, main.encumbered),
                         (Decimal('6500.00'), Decimal('6800.00'), Decimal('0.00'),
                          Decimal('250.00')))

    def test_each_column_adds_up_across_the_funds_with_an_event_cost_waiting(self):
        """ The waiting row's spending and its move into Legacy count once each. """
        show = Event2019Factory.create(event_name='Spring Concert')
        filed(line(datetime.date(2025, 11, 1), '-1500.00', 'Truss hire'), 'legacy',
              linked_event=show, lnl_spend_category=category('event_subrental'))
        Billing.objects.create(event=show, date_billed=datetime.date(2026, 1, 5),
                               amount=Decimal('2000.00'), date_paid=datetime.date(2026, 3, 1))
        main = balances.statement(FY26).account('226-AG')
        self.assertEqual((main.spent, main.transferred), (Decimal('8300.00'), Decimal('0.00')))

    def test_a_transfer_moves_money_without_changing_the_total(self):
        FundTransfer.objects.create(
            account=account('226-AG'), date=datetime.date(2026, 6, 1),
            amount=Decimal('1000.00'), from_fund=fund('legacy'), to_fund=fund('sga_budget'),
            description='Cover the console')
        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'sga_budget').closing, Decimal('0.00'))
        self.assertEqual(row_for(year, '226-AG', 'legacy').closing, Decimal('10000.00'))
        self.assertEqual(row_for(year, '226-AG', 'legacy').transferred, Decimal('-1000.00'))
        self.assertEqual(year.account('226-AG').out_of_balance, Decimal('0.00'))

    def test_an_opening_split_is_the_opening_not_a_movement(self):
        """ SGA owed $300 for spending before the books started. """
        FundTransfer.objects.create(
            account=account('226-AG'), date=datetime.date(2025, 7, 1),
            amount=Decimal('300.00'), from_fund=fund('sga_fr'), to_fund=fund('legacy'),
            kind=FundTransfer.OPENING, description='Opening')
        year = balances.statement(FY26)
        requests = row_for(year, '226-AG', 'sga_fr')
        self.assertEqual((requests.opening, requests.transferred, requests.closing),
                         (Decimal('-300.00'), Decimal('0.00'), Decimal('-600.00')))
        self.assertEqual(row_for(year, '226-AG', 'legacy').opening, Decimal('10300.00'))

    def test_the_next_year_opens_where_this_one_closed(self):
        year = balances.statement(2027)
        self.assertEqual(row_for(year, '226-AG', 'legacy').opening, Decimal('11000.00'))
        self.assertEqual(row_for(year, '226-AG', 'sga_fr').opening, Decimal('-300.00'))
        self.assertEqual(year.account('226-AG').unfiled_opening, Decimal('-200.00'))

    def test_a_late_import_corrects_both_years_at_once(self):
        """
        Nothing is copied from one year to the next, so nothing goes stale.

        Anchored at the opening here. Anchored on June 30 instead, the same
        line would move the opening: Workday's June 30 figure already counted
        it, so the ledger had been short of it at the start, not the end.
        """
        BalanceCheckpoint.objects.all().delete()
        checkpoint('226-AG', datetime.date(2025, 6, 30), '10000.00')
        late = line(datetime.date(2026, 6, 20), '-75.00', 'June invoice, imported in August')
        filed(late, 'legacy', lnl_spend_category=category('consumables'))
        self.assertEqual(row_for(balances.statement(FY26), '226-AG', 'legacy').closing,
                         Decimal('10925.00'))
        self.assertEqual(row_for(balances.statement(2027), '226-AG', 'legacy').opening,
                         Decimal('10925.00'))

    def test_a_year_before_the_books_has_nothing_to_show(self):
        year = balances.statement(2025)
        self.assertTrue(year.before_books)
        self.assertEqual(year.accounts, [])

    def test_the_projection_account_is_its_own_statement(self):
        deposit = line(datetime.date(2025, 7, 15), '20000.00', 'SGA mandatory transfer',
                       org=PROJECTION)
        filed(deposit, None, non_event_revenue_type=revenue_source('sga_baseline'))
        checkpoint('315-AG', datetime.date(2025, 7, 31), '20000.00')
        year = balances.statement(FY26)
        projection = row_for(year, '315-AG', 'sga_mandatory')
        self.assertEqual((projection.opening, projection.received, projection.closing),
                         (Decimal('0.00'), Decimal('20000.00'), Decimal('20000.00')))
        self.assertEqual(year.account('226-AG').closing_cash, Decimal('9500.00'))


class UnknownCashTests(TestCase):
    """ No Workday balance yet: the account's own money cannot be worked out. """

    def setUp(self):
        spend = line(datetime.date(2025, 9, 1), '-100.00', 'Gaff')
        filed(spend, 'sga_budget', lnl_spend_category=category('consumables'))
        own = line(datetime.date(2025, 9, 2), '40.00', 'Gift')
        filed(own, 'legacy', non_event_revenue_type=revenue_source('donations'))
        self.year = balances.statement(FY26)

    def test_the_own_fund_shows_only_what_moved(self):
        legacy = row_for(self.year, '226-AG', 'legacy')
        self.assertIsNone(legacy.closing)
        self.assertEqual(legacy.received, Decimal('40.00'))
        self.assertIn("Workday balance", legacy.status)

    def test_every_other_fund_is_still_known(self):
        self.assertEqual(row_for(self.year, '226-AG', 'sga_budget').closing,
                         Decimal('-100.00'))
        self.assertFalse(self.year.account('226-AG').cash_known)

    def test_the_close_checklist_asks_for_the_balance_on_the_years_last_day(self):
        asked = [text for _, text, _ in balances.year_checklist(self.year) if '226-AG' in text]
        self.assertIn("Enter its June 30 balance below.", asked[0])

    def test_the_last_day_follows_the_month_the_year_starts(self):
        from finance.models import FinanceSettings, reset_finance_cache
        # A rollback does not fire the signals that clear the cache.
        self.addCleanup(reset_finance_cache)
        config = FinanceSettings.load()
        config.fiscal_year_start_month = 10
        config.save()
        asked = [text for _, text, _ in balances.year_checklist(balances.statement(FY26)) if '226-AG' in text]
        self.assertIn("Enter its September 30 balance below.", asked[0])


class YearEndProposalTests(LedgerFixture, TestCase):

    def setUp(self):
        self.build_year()

    def test_an_overspend_is_covered_and_an_unpaid_reimbursement_may_be_written_off(self):
        proposals = balances.year_end_proposals(balances.statement(FY26))
        found = {(p['row'].fund.slug, p['kind']): p['amount'] for p in proposals}
        self.assertEqual(found, {('sga_budget', 'cover'): Decimal('1000.00'),
                                 ('sga_fr', 'write_off'): Decimal('300.00')})

    def test_an_unspent_budget_needs_no_transfer(self):
        """ SGA takes it back with a Workday line of its own. """
        refund = line(datetime.date(2026, 6, 15), '1500.00', 'Supplemental budget')
        filed(refund, 'sga_budget', non_event_revenue_type=revenue_source('sga_baseline'))
        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'sga_budget').status, "Goes back to SGA")
        kinds = {p['row'].fund.slug for p in balances.year_end_proposals(year)}
        self.assertNotIn('sga_budget', kinds)


def waiting_events(row):
    """ ``[(event pk, amount)]`` of what a waiting row waits for. """
    return [(event.pk, amount) for event, amount in row.events]


def aware(year, month, day):
    """ Noon on a day, as the datetime a record stores. """
    return timezone.make_aware(datetime.datetime(year, month, day, 12))


class EventCostTests(LedgerFixture, TestCase):
    """
    A $1,500 sub-rental for a show, charged to Legacy on Nov 1 2025, waits for
    the show to be paid for. See LedgerFixture for the rest of the year.
    """

    def setUp(self):
        self.build_year()
        # Counted forwards from the night the books started, so the hire moves
        # the closing cash and not the opening.
        self.year_end.delete()
        checkpoint('226-AG', datetime.date(2025, 6, 30), '10000.00')
        self.show = Event2019Factory.create(event_name='Spring Concert')
        self.hire = line(datetime.date(2025, 11, 1), '-1500.00', 'Truss hire')
        filed(self.hire, 'legacy', linked_event=self.show,
              lnl_spend_category=category('event_subrental'))

    def waiting_row(self, year):
        rows = [row for row in year.account('226-AG').rows if row.is_waiting]
        return rows[0] if rows else None

    def paid(self, day):
        Billing.objects.create(event=self.show, date_billed=datetime.date(2025, 12, 1),
                               amount=Decimal('2000.00'), date_paid=day)

    def test_an_unpaid_events_cost_waits_outside_legacy(self):
        year = balances.statement(FY26)
        legacy = row_for(year, '226-AG', 'legacy')
        self.assertEqual((legacy.spent, legacy.closing), (Decimal('0.00'), Decimal('11000.00')))
        waiting = self.waiting_row(year)
        self.assertEqual((waiting.spent, waiting.closing),
                         (Decimal('1500.00'), Decimal('-1500.00')))
        self.assertEqual(waiting_events(waiting), [(self.show.pk, Decimal('1500.00'))])
        main = year.account('226-AG')
        self.assertEqual(main.closing_cash, Decimal('8000.00'))
        self.assertEqual(main.out_of_balance, Decimal('0.00'))

    def test_it_is_taken_from_legacy_the_day_the_bill_is_paid(self):
        self.paid(datetime.date(2026, 3, 1))
        year = balances.statement(FY26)
        legacy = row_for(year, '226-AG', 'legacy')
        self.assertEqual((legacy.spent, legacy.transferred, legacy.closing),
                         (Decimal('0.00'), Decimal('-1500.00'), Decimal('9500.00')))
        waiting = self.waiting_row(year)
        self.assertEqual((waiting.spent, waiting.transferred, waiting.closing),
                         (Decimal('1500.00'), Decimal('1500.00'), Decimal('0.00')))
        self.assertEqual(waiting_events(waiting), [])
        self.assertEqual(waiting.status, "Every event paid for")

    def test_paid_next_year_it_waits_into_the_next_year(self):
        self.paid(datetime.date(2026, 8, 1))
        self.assertEqual(self.waiting_row(balances.statement(FY26)).closing, Decimal('-1500.00'))
        next_year = balances.statement(FY26 + 1)
        waiting = self.waiting_row(next_year)
        self.assertEqual((waiting.opening, waiting.transferred, waiting.closing),
                         (Decimal('-1500.00'), Decimal('1500.00'), Decimal('0.00')))
        self.assertEqual(row_for(next_year, '226-AG', 'legacy').transferred, Decimal('-1500.00'))

    def test_a_cost_charged_after_the_payment_never_waits(self):
        self.paid(datetime.date(2025, 10, 15))
        year = balances.statement(FY26)
        self.assertIsNone(self.waiting_row(year))
        self.assertEqual(row_for(year, '226-AG', 'legacy').spent, Decimal('1500.00'))

    def test_a_multibill_paid_pays_for_every_show_on_it(self):
        bill = MultiBilling.objects.create(date_billed=datetime.date(2025, 12, 1),
                                           amount=Decimal('2000.00'),
                                           date_paid=datetime.date(2026, 3, 1))
        bill.events.add(self.show)
        self.assertEqual(self.waiting_row(balances.statement(FY26)).closing, Decimal('0.00'))

    def test_no_bill_needed_takes_it_from_legacy_that_day(self):
        NoBillNeeded.objects.create(event=self.show, reason=NoBillNeeded.LNL_EVENT,
                                    decided_on=aware(2026, 2, 1))
        self.assertEqual(row_for(balances.statement(FY26), '226-AG', 'legacy').closing,
                         Decimal('9500.00'))

    def test_closing_an_unpaid_event_takes_it_from_legacy_that_day(self):
        self.show.state = 'closed'
        StatusChange.objects.create(event=self.show, at=aware(2026, 2, 1), from_state='reviewed', to_state='closed')
        self.show.save()
        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'legacy').closing, Decimal('9500.00'))
        self.assertEqual(self.waiting_row(year).closing, Decimal('0.00'))

    def test_a_cost_sga_pays_for_does_not_wait(self):
        """ The funding request's own balance already says SGA owes it. """
        filed(line(datetime.date(2025, 11, 2), '-400.00', 'Hazer hire'), 'sga_fr',
              linked_event=self.show, lnl_spend_category=category('event_subrental'))
        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'sga_fr').closing, Decimal('-700.00'))
        self.assertEqual(self.waiting_row(year).closing, Decimal('-1500.00'))

    def test_any_cost_linked_to_an_event_waits_whatever_its_category(self):
        filed(line(datetime.date(2025, 11, 2), '-60.00', 'Gaff tape'), 'legacy',
              linked_event=self.show, lnl_spend_category=category('consumables'))
        self.assertEqual(self.waiting_row(balances.statement(FY26)).closing,
                         Decimal('-1560.00'))

    def test_a_refund_on_the_hire_waits_with_it(self):
        refund = filed(line(datetime.date(2025, 12, 1), '200.00', 'Truss hire credit'), 'legacy',
                       linked_event=self.show, lnl_spend_category=category('event_subrental'),
                       refund_of=ParsedTransaction.objects.get(parent_transaction=self.hire))
        self.assertIsNotNone(refund)
        self.assertEqual(self.waiting_row(balances.statement(FY26)).closing,
                         Decimal('-1300.00'))

    def test_the_events_payment_goes_to_legacy_at_once(self):
        filed(line(datetime.date(2026, 3, 1), '2000.00', 'ISD Spring Concert'), 'legacy',
              linked_event=self.show)
        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'legacy').received, Decimal('3000.00'))

    def test_an_encumbrance_for_an_unpaid_event_waits_too(self):
        ParsedTransaction.objects.create(
            amount=Decimal('-900.00'), effective_date=datetime.date(2026, 5, 1),
            fund_source=fund('legacy'), linked_event=self.show,
            lnl_spend_category=category('event_subrental'), description='Lifts')
        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'legacy').encumbered, Decimal('0.00'))
        waiting = self.waiting_row(year)
        self.assertEqual(waiting.encumbered, Decimal('900.00'))
        self.assertEqual(waiting_events(waiting), [(self.show.pk, Decimal('2400.00'))])
        self.paid(datetime.date(2026, 3, 1))
        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'legacy').encumbered, Decimal('900.00'))

    def test_the_report_counts_what_waits(self):
        from finance.reports import fund_balances
        report = fund_balances(FY26)
        stats = {stat.label: stat.value for stat in report.stats}
        self.assertEqual(stats['Event costs awaiting payment'], Decimal('1500.00'))
        self.assertEqual(stats['Carries forward'], Decimal('11000.00'))


class BilledUnpaidTests(LedgerFixture, TestCase):
    """
    The Spring Concert was billed $2,000 on Dec 1 2025 and has not paid. Its
    $1,500 truss hire waits for that payment (see EventCostTests), and Legacy
    holds $11,000 with nothing encumbered, so once the bill is paid Legacy will
    have $11,000 + $2,000 - $1,500 = $11,500 free.
    """

    def setUp(self):
        self.build_year()
        self.year_end.delete()
        checkpoint('226-AG', datetime.date(2025, 6, 30), '10000.00')
        self.show = Event2019Factory.create(event_name='Spring Concert')
        filed(line(datetime.date(2025, 11, 1), '-1500.00', 'Truss hire'), 'legacy',
              linked_event=self.show, lnl_spend_category=category('event_subrental'))
        self.bill = Billing.objects.create(event=self.show, date_billed=datetime.date(2025, 12, 1),
                                           amount=Decimal('2000.00'))

    def legacy(self, fiscal_year=FY26):
        return row_for(balances.statement(fiscal_year), '226-AG', 'legacy')

    def test_an_unpaid_bill_is_listed_beside_legacy(self):
        year = balances.statement(FY26)
        legacy = row_for(year, '226-AG', 'legacy')
        self.assertEqual(legacy.billed, Decimal('2000.00'))
        self.assertEqual([(b.event.pk, b.owed) for b in legacy.unpaid_bills],
                         [(self.show.pk, Decimal('2000.00'))])
        self.assertEqual(year.account('226-AG').billed, Decimal('2000.00'))
        # Not cash: Legacy and the account's total are as they were.
        self.assertEqual(legacy.closing, Decimal('11000.00'))
        self.assertEqual(year.account('226-AG').out_of_balance, Decimal('0.00'))

    def test_the_bills_are_looked_for_only_when_they_are_read(self):
        """ The dashboard, the SGA funding list and Owed to LNL read a statement for its balances alone. """
        legacy = self.legacy()
        with CaptureQueriesContext(connection) as asked:
            unpaid = legacy.unpaid_bills
        self.assertTrue(asked.captured_queries)
        with self.assertNumQueries(0):
            self.assertEqual((legacy.unpaid_bills, legacy.billed, legacy.free_once_paid),
                             (unpaid, Decimal('2000.00'), Decimal('11500.00')))

    def test_bills_that_cannot_be_worked_out_are_an_error_on_the_page(self):
        """ A template reads an AttributeError as a figure that is not there, and would show no bills at all. """
        from django.template import Context, Template
        legacy = self.legacy()
        legacy.load_bills = lambda: legacy.no_such_figure
        with self.assertRaises(RuntimeError):
            Template('{{ row.unpaid_bills|length }}').render(Context({'row': legacy}))

    def test_free_once_paid_takes_off_the_costs_waiting_for_the_same_event(self):
        self.assertEqual(self.legacy().free_once_paid, Decimal('11500.00'))

    def test_an_encumbrance_waiting_for_the_event_comes_off_too(self):
        ParsedTransaction.objects.create(
            amount=Decimal('-300.00'), effective_date=datetime.date(2026, 5, 1),
            fund_source=fund('legacy'), linked_event=self.show,
            lnl_spend_category=category('event_subrental'), description='Lifts')
        self.assertEqual(self.legacy().free_once_paid, Decimal('11200.00'))

    def test_costs_waiting_for_an_event_with_no_bill_are_left_out(self):
        """ What that event will bring in is not known, so neither side is counted. """
        other = Event2019Factory.create(event_name='Winter Gala')
        filed(line(datetime.date(2025, 11, 5), '-400.00', 'Hazer hire'), 'legacy',
              linked_event=other, lnl_spend_category=category('event_subrental'))
        self.assertEqual(self.legacy().free_once_paid, Decimal('11500.00'))

    def test_a_part_payment_leaves_the_rest(self):
        filed(line(datetime.date(2026, 1, 15), '500.00', 'ISD Spring Concert'), 'legacy',
              linked_event=self.show)
        legacy = self.legacy()
        self.assertEqual(legacy.billed, Decimal('1500.00'))
        # The $500 is in Legacy already, so the figure once paid is the same.
        self.assertEqual(legacy.free_once_paid, Decimal('11500.00'))

    def test_marked_paid_it_drops_off(self):
        self.bill.date_paid = datetime.date(2026, 3, 1)
        self.bill.save()
        legacy = self.legacy()
        self.assertEqual(legacy.billed, Decimal('0.00'))
        self.assertIsNone(legacy.free_once_paid)

    def test_closed_it_drops_off(self):
        """ The balances already treat a closed event as never going to be paid. """
        self.show.state = 'closed'
        StatusChange.objects.create(event=self.show, at=aware(2026, 2, 1), from_state='reviewed', to_state='closed')
        self.show.save()
        self.assertEqual(self.legacy().unpaid_bills, ())

    def test_each_show_on_a_multibill_owes_its_share(self):
        self.bill.delete()
        other = Event2019Factory.create(event_name='Winter Gala')
        multibill = MultiBilling.objects.create(date_billed=datetime.date(2025, 12, 1),
                                                amount=Decimal('2000.00'))
        multibill.events.add(self.show, other)
        legacy = self.legacy()
        self.assertEqual(legacy.billed, Decimal('2000.00'))
        self.assertEqual({b.event.pk for b in legacy.unpaid_bills}, {self.show.pk, other.pk})

    def test_a_past_year_shows_what_was_unpaid_on_june_30(self):
        self.bill.date_paid = datetime.date(2026, 8, 1)
        self.bill.save()
        self.assertEqual(self.legacy(FY26).billed, Decimal('2000.00'))
        self.assertEqual(self.legacy(FY26 + 1).billed, Decimal('0.00'))

    def test_a_bill_dated_after_the_day_shown_is_not_counted(self):
        self.bill.date_billed = datetime.date(2026, 7, 15)
        self.bill.save()
        self.assertEqual(self.legacy(FY26).billed, Decimal('0.00'))
        self.assertEqual(self.legacy(FY26 + 1).billed, Decimal('2000.00'))

    def test_an_event_before_the_books_start_is_left_out(self):
        """ Its payment, if any, was never imported. """
        self.show.datetime_start = timezone.make_aware(datetime.datetime(2025, 1, 10, 19))
        self.show.save()
        self.assertEqual(self.legacy().billed, Decimal('0.00'))

    def test_every_bill_lands_in_226_ag_never_315_ag(self):
        """ A Projection showing is paid into 226-AG too. """
        year = balances.statement(FY26)
        projection = year.account('315-AG')
        if projection is not None:
            self.assertEqual(projection.billed, Decimal('0.00'))
        self.assertEqual(year.account('226-AG').billed, Decimal('2000.00'))

    def test_the_report_shows_it(self):
        from finance.reports import fund_balances
        report = fund_balances(FY26)
        stats = {stat.label: stat for stat in report.stats}
        self.assertEqual(stats['Billed, not paid'].value, Decimal('2000.00'))
        self.assertIn('$11,500.00 free once paid', stats["Billed, not paid"].sub)
        self.assertIn('billed', [column.key for column in report.columns])


# ---------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------

#: How Workday's revenue export marks a check or cash sale form.
CHECK = {'ledger_account': '59500:Other Income', 'revenue_category': 'Other Income - General'}


def check_line(date=datetime.date(2025, 10, 20), amount='210.05', memo='Boat House Rental',
               **worktags):
    """ A line off the export of Workday's YTD Revenue column. """
    return line(date, amount, memo, **dict(CHECK, **worktags))


class RevenueExportLineTests(LedgerFixture, TestCase):
    """
    Workday's report puts checks and cash sale forms under YTD Revenue, and its
    export of YTD Expenses leaves them out, so a line from that column can
    arrive after the books were worked out without it. It is an ordinary line.
    """

    def setUp(self):
        self.build_year()

    def account_statement(self):
        return balances.statement(FY26).account('226-AG')

    def test_counted_back_from_a_later_balance_a_check_lowers_the_opening(self):
        """
        Workday's balance already holds the check, so the cash stays put and
        the opening, which had been carrying the check, comes down by it.
        """
        check_line()
        statement = self.account_statement()
        self.assertEqual(statement.opening_cash, Decimal('9789.95'))
        self.assertEqual(statement.closing_cash, Decimal('9500.00'))

    def test_counted_on_from_the_opening_a_check_raises_the_cash(self):
        self.year_end.delete()
        checkpoint('226-AG', datetime.date(2025, 6, 30), '10000.00')
        check_line()
        statement = self.account_statement()
        self.assertEqual(statement.opening_cash, Decimal('10000.00'))
        self.assertEqual(statement.closing_cash, Decimal('9710.05'))

    def test_an_unsettled_check_is_in_no_fund_and_a_settled_one_is(self):
        check = check_line()
        statement = self.account_statement()
        self.assertEqual(statement.unfiled_closing, Decimal('10.05'))
        self.assertEqual(statement.out_of_balance, Decimal('0.00'))

        filed(check, 'legacy', non_event_revenue_type=revenue_source('cash_deposits'))
        statement = self.account_statement()
        self.assertEqual(statement.unfiled_closing, Decimal('-200.00'))
        self.assertEqual(row_for(balances.statement(FY26), '226-AG', 'legacy').received,
                         Decimal('1210.05'))
        self.assertEqual(statement.out_of_balance, Decimal('0.00'))

    def test_a_check_linked_to_an_event_pays_its_bill(self):
        """ Why it comes in as a line: a typed total could not pay a bill. """
        show = Event2019Factory.create(event_name='Boat House Wedding Rental')
        Billing.objects.create(event=show, date_billed=datetime.date(2025, 10, 1),
                               amount=Decimal('210.05'))
        self.assertEqual(self.account_statement().billed, Decimal('210.05'))
        filed(check_line(), 'legacy', linked_event=show)
        self.assertEqual(self.account_statement().billed, Decimal('0.00'))


class EncumberedWithNoFundTests(LedgerFixture, FinanceViewTestCase):

    def test_the_page_says_how_much_and_links_to_it(self):
        self.grant('view_subledger')
        url = reverse('finance:balances')
        self.assertNotContains(self.client.get(url), 'encumbered with no fund')
        spec = {'effective_date': datetime.date(2025, 9, 1), 'status': TransactionStatus.PENDING}
        lost = ParsedTransaction.objects.create(amount=Decimal('-12.50'), description='Lost', **spec)
        ParsedTransaction.objects.create(amount=Decimal('-99.00'), description='Known', fund_source=fund('legacy'), **spec)
        page = self.client.get(url + '?fy=2027&partition=projection')
        self.assertContains(page, '$12.50\n                    is encumbered with no fund')
        link = '%s?fy=all&partition=all&kind=encumbrance&fund=none' % reverse('finance:ledger')
        self.assertContains(page, link.replace('&', '&amp;'))
        self.assertEqual([entry.pk for entry in self.client.get(link).context['page'].object_list], [lost.pk])
        # It narrows with the other filters, and the download is the same rows.
        ParsedTransaction.objects.create(amount=Decimal('-7.00'), description='Also lost', **spec)
        rows = self.client.get(link + '&q=Also&format=csv').content.decode()
        self.assertIn('Also lost', rows)
        self.assertEqual(rows.count('2025-09-01'), 1)


class BalancePageTests(LedgerFixture, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.build_year()

    def test_the_figures_come_first_and_the_key_is_folded_away(self):
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        page = response.content.decode()
        key = page.split('<details class="fin-howto">')[1].split('</details>')[0]
        for words in ('Counted up to', 'The books start on', '(parentheses)', 'is not known yet'):
            self.assertIn(words, key)
            self.assertEqual(page.count(words), key.count(words), words)

    def test_revenue_lines_get_no_section_of_their_own(self):
        check_line()
        self.grant('view_subledger', 'import_workdaytransaction')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        self.assertNotContains(response, 'Boat House Rental')
        self.assertNotContains(response, 'YTD Revenue')
        self.assertNotContains(response, reverse('finance:upload'))

    def test_it_needs_the_ledger_permission(self):
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        self.assertEqual(response.status_code, 403)

    def test_it_shows_every_fund_and_the_unfiled_row(self):
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        self.assertContains(response, 'Legacy')
        self.assertContains(response, '$11,000.00')
        self.assertContains(response, 'Awaiting reimbursement from SGA')
        self.assertContains(response, 'Not settled yet')
        self.assertNotContains(response, 'miss the cash')

    def test_the_last_row_adds_up_every_column(self):
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        footer = response.content.decode().split('<tfoot>')[1].split('</tfoot>')[0]
        for figure in ('$10,000.00', '$6,500.00', '$6,800.00', '$9,500.00'):
            self.assertIn(figure, footer)

    def test_an_event_cost_waiting_for_payment_is_one_row_with_no_tile_or_list(self):
        show = Event2019Factory.create(event_name='Spring Concert')
        filed(line(datetime.date(2025, 11, 1), '-1500.00', 'Truss hire'), 'legacy',
              linked_event=show, lnl_spend_category=category('event_subrental'))
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        page = response.content.decode()
        self.assertContains(response, 'title="Spring Concert"')
        self.assertNotIn('fin-waiting', page)
        self.assertNotIn(reverse('events:detail', args=[show.pk]), page)
        self.assertNotIn('Event costs awaiting payment</div>', page)
        self.assertNotContains(response, 'miss the cash')

    def test_a_bill_not_yet_paid_is_listed_with_free_once_paid(self):
        show = Event2019Factory.create(event_name='Spring Concert')
        Billing.objects.create(event=show, date_billed=datetime.date(2025, 12, 1),
                               amount=Decimal('2000.00'))
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        self.assertContains(response, 'Billed, not paid')
        self.assertContains(response, 'Bills not yet paid')
        self.assertContains(response, reverse('events:detail', args=[show.pk]))
        # Legacy's $11,000 free, plus the $2,000 the bill still owes.
        self.assertContains(response, '$13,000.00 free once paid')
        bills = response.content.decode().split('id="fin-unpaid-')[1]
        footer = bills.split('<tfoot>')[1].split('</tfoot>')[0]
        self.assertIn('$2,000.00', footer)

    def test_a_films_unpaid_bill_carries_the_projection_bar(self):
        film = Event2019Factory.create(event_name='Invented Film',
                                       kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        for event in (film, Event2019Factory.create(event_name='Spring Concert')):
            Billing.objects.create(event=event, date_billed=datetime.date(2025, 12, 1), amount=Decimal('50.00'))
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        self.assertContains(response, '<tr class="lnl-row-projection">', count=1)
        self.assertContains(response, 'Invented Film</a><span class="visually-hidden"> (Projection)</span>')

    def test_money_going_out_is_in_parentheses(self):
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        footer = response.content.decode().split('<tfoot>')[1].split('</tfoot>')[0]
        self.assertIn('($6,800.00)', footer)
        self.assertNotIn('($6,500.00)', footer)

    def test_zero_is_a_figure_and_a_figure_that_does_not_apply_is_a_dash(self):
        """ $0 is nothing, a question mark is not known, a dash is does not apply. """
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        table = response.content.decode().split('<tbody>')[1].split('</tbody>')[0]
        cells = table.split('SGA Funding Request')[1].split('</tr>')[0].split('</td>')
        # A funding request starts the year with nothing owed on it, and no transfer.
        self.assertIn('lnl-na', cells[1])
        self.assertIn('—', cells[1])
        self.assertTrue(cells[4].strip().endswith('>$0'), cells[4])
        self.assertNotIn('fin-unknown', table)

    def test_a_figure_not_known_is_a_question_mark(self):
        self.year_end.delete()
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        footer = response.content.decode().split('<tfoot>')[1].split('</tfoot>')[0]
        self.assertIn('<span class="fin-unknown" title="Not known yet">?</span>', footer)

    def test_a_funding_request_still_owed_from_last_year_has_an_opening(self):
        year = balances.statement(FY26 + 1)
        requests = row_for(year, '226-AG', 'sga_fr')
        self.assertEqual(requests.opening, Decimal('-300.00'))
        self.assertTrue(requests.has_opening)
        self.assertFalse(row_for(balances.statement(FY26), '226-AG', 'sga_fr').has_opening)

    def test_the_waiting_row_has_its_costs_in_parentheses_and_takes_no_income(self):
        show = Event2019Factory.create(event_name='Spring Concert')
        filed(line(datetime.date(2025, 11, 1), '-1500.00', 'Truss hire'), 'legacy',
              linked_event=show, lnl_spend_category=category('event_subrental'))
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        row = response.content.decode().split('Waits for each event')[1].split('</tr>')[0]
        self.assertIn('($1,500.00)', row)
        self.assertIn('lnl-na', row.split('</td>')[2], 'only costs wait, so Came in does not apply')

    def test_an_account_with_no_workday_balance_still_adds_up_what_moved(self):
        self.year_end.delete()
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        footer = response.content.decode().split('<tfoot>')[1].split('</tfoot>')[0]
        self.assertIn('$6,500.00', footer)

    def test_a_finished_year_offers_to_close_only_with_the_permission(self):
        self.grant('view_subledger')
        url = reverse('finance:close-year', args=[FY26])
        self.assertNotContains(self.client.get(reverse('finance:balances'), {'fy': FY26}), url)
        self.grant('close_fiscalyear')
        self.assertContains(self.client.get(reverse('finance:balances'), {'fy': FY26}), url)

    def test_the_dashboard_shows_todays_balances(self):
        self.grant('view_subledger')
        response = self.client.get(reverse('finance:dashboard'), {'fy': FY26})
        self.assertContains(response, 'What each fund holds today')


class BalanceInputTests(LedgerFixture, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.build_year()
        self.grant('view_subledger', 'edit_subledger')

    def test_a_workday_balance_is_recorded(self):
        response = self.client.post(reverse('finance:checkpoint-new'), {
            'account': account('226-AG').pk, 'as_of': '2026-09-30', 'balance': '9100.00'}, follow=True)
        self.assertContains(response, 'Recorded 226-AG on Sep 30, 2026: $9,100.00.')
        point = BalanceCheckpoint.objects.get(as_of=datetime.date(2026, 9, 30))
        self.assertEqual(point.entered_by, self.user)

    def test_one_balance_per_account_per_day(self):
        response = self.client.post(reverse('finance:checkpoint-new'), {
            'account': account('226-AG').pk, 'as_of': '2026-06-30', 'balance': '1.00'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(BalanceCheckpoint.objects.count(), 1)

    def test_a_transfer_is_recorded(self):
        response = self.client.post(reverse('finance:transfer-new'), {
            'account': account('226-AG').pk, 'date': '2026-06-01', 'amount': '1000.00',
            'from_fund': fund('legacy').pk, 'to_fund': fund('sga_budget').pk,
            'description': 'Cover the console'})
        self.assertEqual(response.status_code, 302)
        transfer = FundTransfer.objects.get()
        self.assertEqual((transfer.kind, transfer.created_by),
                         (FundTransfer.TRANSFER, self.user))

    def test_a_transfer_to_the_same_fund_is_refused(self):
        response = self.client.post(reverse('finance:transfer-new'), {
            'account': account('226-AG').pk, 'date': '2026-06-01', 'amount': '10.00',
            'from_fund': fund('legacy').pk, 'to_fund': fund('legacy').pk,
            'description': 'Nothing'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FundTransfer.objects.exists())

    def test_a_transfer_naming_a_fund_held_in_another_account_is_refused(self):
        """
        Legacy would gain money that never left the Projection fund: the
        transfer counts on the account it names, and the mandatory transfer
        has nothing in 226-AG to move.
        """
        response = self.client.post(reverse('finance:transfer-new'), {
            'account': account('226-AG').pk, 'date': '2026-06-01', 'amount': '100.00',
            'from_fund': fund('sga_mandatory').pk, 'to_fund': fund('legacy').pk,
            'description': 'Not ours to move'})
        self.assertContains(response, 'SGA Mandatory Transfer is held in 315-AG, and nothing in 226-AG is '
                                      'charged to it')
        self.assertFalse(FundTransfer.objects.exists())

    def test_one_held_elsewhere_with_money_in_this_account_is_allowed(self):
        """ A funding request charged out of 315-AG has a row there, which the close squares too. """
        spend = line(datetime.date(2026, 3, 1), '-50.00', 'Projector lamp', org=PROJECTION)
        filed(spend, 'sga_fr', lnl_spend_category=category('consumables'))
        response = self.client.post(reverse('finance:transfer-new'), {
            'account': account('315-AG').pk, 'date': '2026-06-01', 'amount': '50.00',
            'from_fund': fund('sga_mandatory').pk, 'to_fund': fund('sga_fr').pk,
            'description': 'SGA will not reimburse the lamp'})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(FundTransfer.objects.filter(account=account('315-AG')).exists())

    def test_a_transfer_before_the_books_start_is_refused(self):
        response = self.client.post(reverse('finance:transfer-new'), {
            'account': account('226-AG').pk, 'date': '2025-06-01', 'amount': '10.00',
            'from_fund': fund('legacy').pk, 'to_fund': fund('sga_fr').pk,
            'description': 'Too early'})
        self.assertContains(response, 'Opening balances')
        self.assertFalse(FundTransfer.objects.exists())

    def test_taking_a_transfer_back_asks_as_a_removal(self):
        """The same red confirmation as removing a Workday balance on the same page."""
        FundTransfer.objects.create(
            account=account('226-AG'), date=datetime.date(2025, 9, 1), amount=Decimal('5.00'),
            from_fund=fund('legacy'), to_fund=fund('sga_fr'), description='Cover the lamp')
        page = self.client.get(reverse('finance:balances'), {'fy': FY26})
        self.assertContains(page, 'data-confirm="Take this transfer back?" data-confirm-danger')

    def test_an_opening_or_year_end_transfer_is_not_deleted_from_the_list(self):
        transfer = FundTransfer.objects.create(
            account=account('226-AG'), date=datetime.date(2025, 7, 1), amount=Decimal('5.00'),
            from_fund=fund('sga_fr'), to_fund=fund('legacy'), kind=FundTransfer.OPENING,
            description='Opening')
        self.client.post(reverse('finance:transfer-delete', args=[transfer.pk]))
        self.assertTrue(FundTransfer.objects.filter(pk=transfer.pk).exists())

    def test_the_opening_split_replaces_itself(self):
        url = reverse('finance:opening-balances')
        main = account('226-AG')
        field = 'fund_%s_%s' % (main.pk, fund('sga_fr').pk)
        self.client.post(url, {field: '-300.00'})
        self.client.post(url, {field: '-250.00'})
        opening = FundTransfer.objects.get(kind=FundTransfer.OPENING)
        self.assertEqual((opening.from_fund, opening.to_fund, opening.amount),
                         (fund('sga_fr'), fund('legacy'), Decimal('250.00')))
        self.assertEqual(row_for(balances.statement(FY26), '226-AG', 'sga_fr').opening,
                         Decimal('-250.00'))

    def test_the_opening_cash_can_be_entered_there_too(self):
        main = account('226-AG')
        self.client.post(reverse('finance:opening-balances'),
                         {'cash_%s' % main.pk: '10000.00'})
        self.assertTrue(BalanceCheckpoint.objects.filter(
            account=main, as_of=datetime.date(2025, 6, 30), balance=Decimal('10000.00')).exists())

    def test_clearing_the_opening_cash_takes_it_off_file(self):
        url, field = reverse('finance:opening-balances'), 'cash_%s' % account('226-AG').pk
        self.client.post(url, {field: '9999.00'})
        self.client.post(url, {field: ''})
        self.assertFalse(BalanceCheckpoint.objects.filter(as_of=datetime.date(2025, 6, 30)).exists())
        self.assertTrue(BalanceCheckpoint.objects.filter(as_of=datetime.date(2026, 6, 30)).exists())

    def test_a_retired_funds_opening_survives_a_save(self):
        url, field = reverse('finance:opening-balances'), 'fund_%s_%s' % (account('226-AG').pk, fund('sga_fr').pk)
        self.client.post(url, {field: '-300.00'})
        FundSource.objects.filter(slug='sga_fr').update(is_active=False)
        reset_finance_cache()
        self.addCleanup(reset_finance_cache)
        form = self.client.get(url).context['form']
        self.assertIn(field, form.fields)
        self.client.post(url, {field: '-300.00'})
        self.assertEqual(FundTransfer.objects.get(kind=FundTransfer.OPENING).from_fund, fund('sga_fr'))


class CloseYearTests(LedgerFixture, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.build_year()
        self.grant('view_subledger', 'edit_subledger', 'close_fiscalyear')
        self.main = account('226-AG')
        self.url = reverse('finance:close-year', args=[FY26])

    def _close(self, **extra):
        data = {'workday_%s' % self.main.pk: '9500.00',
                'cover_%s_%s' % (self.main.pk, fund('sga_budget').pk): 'on',
                'write_off_%s_%s' % (self.main.pk, fund('sga_fr').pk): '100.00',
                'notes': 'First year on the books'}
        data.update(extra)
        return self.client.post(self.url, data)

    def test_it_needs_the_close_permission(self):
        self.user.user_permissions.clear()
        self.grant('view_subledger')
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_the_page_lists_what_is_open_and_what_needs_squaring(self):
        response = self.client.get(self.url)
        self.assertContains(response, '1 line still in the queue')
        self.assertContains(response, 'overspent by')
        self.assertContains(response, 'still awaiting')
        self.assertContains(response, 'No encumbrances left open')

    def test_an_encumbrance_from_an_earlier_year_is_still_open(self):
        ParsedTransaction.objects.create(
            amount=Decimal('-70.00'), effective_date=datetime.date(2025, 6, 1), description='Old order',
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        response = self.client.get(self.url)
        self.assertContains(response, '1 encumbrance still open')
        self.assertContains(response, 'fy=all&amp;kind=encumbrance')

    def test_a_year_that_is_no_year_is_not_found(self):
        for year in ('0000', '0001'):
            self.assertEqual(self.client.get('/db/finance/balances/close/%s/' % year).status_code, 404)

    def test_closing_squares_the_balances_and_records_them(self):
        self._close()
        close = FiscalYearClose.objects.get(fiscal_year=FY26)
        self.assertEqual(close.closed_by, self.user)
        self.assertEqual(close.transfers.count(), 2)

        year = balances.statement(FY26)
        self.assertEqual(row_for(year, '226-AG', 'sga_budget').closing, Decimal('0.00'))
        self.assertEqual(row_for(year, '226-AG', 'sga_fr').closing, Decimal('-200.00'))
        self.assertEqual(row_for(year, '226-AG', 'legacy').closing, Decimal('9900.00'))
        self.assertEqual(close.snapshot['accounts']['226-AG']['funds']['Legacy'], '9900.00')
        self.assertEqual(balances.drift(close, year), [])

    def test_renaming_a_fund_is_not_a_change(self):
        self._close()
        FundSource.objects.filter(slug='legacy').update(name='Club money')
        reset_finance_cache()
        year = balances.statement(FY26)
        self.assertIn('Club money', balances.snapshot(year)['accounts']['226-AG']['funds'])
        self.assertEqual(balances.drift(FiscalYearClose.objects.get(fiscal_year=FY26), year), [])

    def test_a_line_filed_after_the_close_is_reported(self):
        self._close()
        late = line(datetime.date(2026, 6, 25), '-60.00', 'Late invoice')
        filed(late, 'legacy', lnl_spend_category=category('consumables'))
        response = self.client.get(reverse('finance:balances'), {'fy': FY26})
        self.assertContains(response, 'It has changed since')
        # Workday's June 30 balance already counted the line, so it is the
        # opening the ledger had wrong, and that is what is reported.
        self.assertContains(response, '226-AG Legacy at the start')
        self.assertContains(response, '226-AG Opening cash')

    def test_reopening_takes_the_year_end_transfers_back(self):
        self._close()
        self.client.post(reverse('finance:reopen-year', args=[FY26]))
        self.assertFalse(FiscalYearClose.objects.exists())
        self.assertFalse(FundTransfer.objects.exists())
        # The close, snapshot and all, stays in the history.
        from reversion.models import Version
        closed, = Version.objects.get_deleted(FiscalYearClose)
        self.assertEqual(closed.field_dict['fiscal_year'], FY26)
        self.assertEqual(closed.field_dict['snapshot']['accounts']['226-AG']['funds']['Legacy'], '9900.00')
        self.assertEqual(closed.revision.user, self.user)
        # What Workday said stays true.
        self.assertTrue(BalanceCheckpoint.objects.filter(as_of=datetime.date(2026, 6, 30))
                        .exists())

    def test_closing_twice_at_once_says_the_year_is_closed(self):
        """
        Two submits that both got past the check: the second failed on the
        year's one close with an error page. It is told the year is closed,
        and keeps nothing of its own.
        """
        # The other submit's close, saved just after this one checked.
        FiscalYearClose.objects.create(fiscal_year=FY26, notes='The other submit')
        real_filter = FiscalYearClose.objects.filter
        calls = []

        def missed_by_the_check(*args, **kwargs):
            calls.append(kwargs)
            return FiscalYearClose.objects.none() if len(calls) == 1 else real_filter(*args, **kwargs)

        with mock.patch.object(FiscalYearClose.objects, 'filter', side_effect=missed_by_the_check):
            response = self._close()
        self.assertEqual(response.status_code, 302)
        self.assertEqual([str(message) for message in get_messages(response.wsgi_request)],
                         ['FY26 is already closed.'])
        close = FiscalYearClose.objects.get()
        self.assertEqual(close.notes, 'The other submit')
        self.assertFalse(FundTransfer.objects.exists())

    def test_a_write_off_cannot_exceed_what_is_owed(self):
        response = self._close(**{'write_off_%s_%s' % (self.main.pk, fund('sga_fr').pk):
                                  '301.00'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FiscalYearClose.objects.exists())

    def test_a_year_that_has_not_ended_cannot_be_closed(self):
        response = self.client.get(reverse('finance:close-year', args=[2099]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(FiscalYearClose.objects.exists())


class QueueNearMissTagTests(FinanceViewTestCase):
    """ The queue row names both numbers when the memo's letter disagrees with lnldb's. """

    def test_the_tag_asks_which_letter_is_right(self):
        self.grant('view_subledger', 'edit_subledger')
        FundingRequest.objects.create(name='Summer OpEx', reference='F.27.16', fiscal_year=2027)
        line(datetime.date(2026, 7, 22), '-15.45', 'Velcro restock, consumables, (A.27.16)')
        response = self.client.get(reverse('finance:queue'), {'fy': 2027})
        self.assertContains(response, 'A.27.16 or F.27.16?')
