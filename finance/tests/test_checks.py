"""
Checks the Treasurer can save past (finance.checks), on the SGA Funding pages.

A check stops a save the first time, says what is unusual, and offers *Save
anyway* with a reason. Saved anyway, the override is recorded against the
record, shown on its page and on the Overrides report, kept while the value it
was about stays the same, and marked no longer needed once a later save stops
tripping it. The pages and the queue must cope with what an override lets in.
"""
import datetime
import zipfile
from decimal import Decimal
from io import BytesIO
from unittest import mock

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from finance import brf
from finance.checks import (RULES, Check, acknowledge, check_token, record_overrides,
                            stored_overrides)
from finance.models import (FRLineItem, FundingKind, FundingRequest, ParsedTransaction,
                            RuleOverride)
from finance.suggestions import suggest_all
from finance.tests.test_budgets import day, year, yy, BudgetWorld, charge, make_budget, workday
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund, revenue_source


def checks_in(caught):
    """ The checks among a ValidationError's errors. """
    found = []
    for errors in caught.exception.error_dict.values():
        found.extend(error for error in errors if isinstance(error, Check))
    return found


class CheckMechanismTests(TestCase):
    """ The check itself, on a model: acknowledged, stored, recorded, cleared. """

    def setUp(self):
        self.user = get_user_model().objects.create_user('treasurer', password='x')

    def odd_request(self, reference='FILM-FR'):
        return FundingRequest(name='A24 Films', reference=reference, fiscal_year=year())

    def test_an_odd_number_is_a_check_not_a_plain_refusal(self):
        with self.assertRaises(ValidationError) as caught:
            self.odd_request().full_clean()
        [tripped] = checks_in(caught)
        self.assertEqual(tripped.rule, 'reference-format')
        self.assertEqual(tripped.fingerprint, 'FILM-FR')
        self.assertIn("isn't how SGA numbers requests", tripped.message)

    def test_every_check_has_words_for_the_report(self):
        with self.assertRaises(ValueError):
            Check('no-such-rule', 'x', self.odd_request())
        self.assertTrue(all(RULES.values()))

    def test_acknowledging_the_check_lets_the_save_through(self):
        request = self.odd_request()
        token = check_token('reference-format', request, 'FILM-FR')
        acknowledge([request], {token})
        request.full_clean()
        request.save()
        [written] = record_overrides([request], 'SGA never numbered it', self.user)
        self.assertEqual(written.record, request)
        self.assertEqual(written.reason, 'SGA never numbered it')
        self.assertEqual(written.created_by, self.user)
        self.assertIn('FILM-FR', written.message)
        self.assertTrue(written.in_effect)

    def test_acknowledging_another_check_does_not(self):
        request = self.odd_request()
        acknowledge([request], {check_token('reference-format', request, 'SOMETHING-ELSE')})
        with self.assertRaises(ValidationError):
            request.full_clean()

    def _saved_past(self, reference='FILM-FR'):
        request = self.odd_request(reference)
        acknowledge([request], {check_token('reference-format', request, reference)})
        request.full_clean()
        request.save()
        record_overrides([request], 'Because', self.user)
        return FundingRequest.objects.get(pk=request.pk)

    def test_a_stored_override_holds_while_the_value_is_the_same(self):
        request = self._saved_past()
        request.notes = 'Edited later'
        request.full_clean()

    def test_a_different_value_asks_again(self):
        request = self._saved_past()
        request.reference = 'FILM-FR-2'
        with self.assertRaises(ValidationError):
            request.full_clean()

    def test_fixing_it_clears_the_override(self):
        request = self._saved_past()
        acknowledge([request], set())
        request.reference = '?.%s.X' % yy()
        request.full_clean()
        request.save()
        record_overrides([request], '', self.user)
        override = RuleOverride.objects.get()
        self.assertFalse(override.in_effect)
        self.assertIsNotNone(override.cleared_on)
        self.assertFalse(stored_overrides(request).exists())

    def test_nothing_acknowledged_records_nothing(self):
        request = FundingRequest(name='Truss', reference='F.%s.6' % yy(), fiscal_year=year())
        acknowledge([request], set())
        request.full_clean()
        request.save()
        self.assertEqual(record_overrides([request], 'x', self.user), [])

    def test_the_year_in_the_number_is_a_check(self):
        with self.assertRaises(ValidationError) as caught:
            FundingRequest(name='Truss', reference='F.20.6', fiscal_year=year()).full_clean()
        self.assertEqual([c.rule for c in checks_in(caught)], ['reference-year'])

    def test_the_budget_rules_are_checks(self):
        make_budget()
        second = FundingRequest(kind=FundingKind.BUDGET, fiscal_year=year(), name='SGA Budget')
        with self.assertRaises(ValidationError) as caught:
            second.full_clean()
        self.assertEqual(sorted(c.rule for c in checks_in(caught)),
                         ['budget-name-year', 'one-budget-a-year'])

    def test_the_type_once_money_depends_on_it_stays_a_plain_refusal(self):
        request = FundingRequest.objects.create(name='Truss', fiscal_year=year())
        charge(FRLineItem.objects.create(funding_request=request, name='Truss',
                                         amount_awarded=Decimal('500.00')))
        request.kind = FundingKind.BUDGET
        request.name = 'FY%s SGA Budget' % yy()
        with self.assertRaises(ValidationError) as caught:
            request.full_clean()
        self.assertEqual(checks_in(caught), [])


def request_post(**overrides):
    """ What the page sends for a new funding request with one line. """
    data = {
        'kind': 'request', 'name': 'A24 Films', 'reference': 'FILM-FR', 'fiscal_year': str(year()),
        'date_submitted': '', 'date_approved': '', 'closed': '', 'notes': '',
        'owed_at_books_start': '',
        'line_items-TOTAL_FORMS': '1', 'line_items-INITIAL_FORMS': '0',
        'line_items-MIN_NUM_FORMS': '0', 'line_items-MAX_NUM_FORMS': '1000',
        'line_items-0-name': 'Film rights', 'line_items-0-amount_requested': '3000.00',
        'line_items-0-amount_awarded': '3000.00', 'line_items-0-sort_order': '0',
    }
    data.update(overrides)
    return data


def edit_post(request, lines, **overrides):
    """ What the page sends to edit ``request``: its header and ``lines`` as dicts. """
    data = {
        'kind': request.kind, 'name': request.name, 'reference': request.reference,
        'fiscal_year': str(request.fiscal_year), 'date_submitted': '', 'date_approved': '',
        'closed': '', 'notes': request.notes, 'owed_at_books_start': '',
        'line_items-TOTAL_FORMS': str(len(lines)),
        'line_items-INITIAL_FORMS': str(sum(1 for line in lines if line.get('id'))),
        'line_items-MIN_NUM_FORMS': '0', 'line_items-MAX_NUM_FORMS': '1000',
    }
    for index, line in enumerate(lines):
        row = {'sort_order': str(index), 'amount_requested': '', 'amount_awarded': '',
               'number': '', 'category_key': ''}
        row.update(line)
        for key, value in row.items():
            data['line_items-%s-%s' % (index, key)] = value
    data.update(overrides)
    return data


class SaveAnywayPageTests(FinanceViewTestCase):
    """ The amber box on a funding request's form, from first try to the report. """

    def setUp(self):
        super(SaveAnywayPageTests, self).setUp()
        self.grant('view_subledger', 'view_fundingrequest', 'manage_fundingrequest')

    def tokens(self, response):
        return response.context['override'].initial['tokens']

    def anyway(self, response, reason='SGA never gave it a number', **extra):
        """ The same post again, with Save anyway ticked. """
        return {'override-tokens': self.tokens(response), 'override-confirm': 'on',
                'override-reason': reason}

    def test_the_first_try_stops_and_offers_save_anyway(self):
        response = self.client.post(reverse('finance:fr-new'), request_post())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FundingRequest.objects.exists())
        self.assertContains(response, "This isn't how it normally goes")
        self.assertContains(response, "FILM-FR isn")
        self.assertContains(response, 'name="override-confirm"')
        self.assertContains(response, 'name="override-reason"')
        # In the amber box, not again in red beside the box.
        above_the_box = response.content.decode().split('fin-override')[0]
        self.assertNotIn('lnl-has-error', above_the_box)
        self.assertNotIn('is-invalid', above_the_box)

    def test_save_anyway_with_a_reason_saves_and_records_it(self):
        first = self.client.post(reverse('finance:fr-new'), request_post())
        response = self.client.post(reverse('finance:fr-new'),
                                    dict(request_post(), **self.anyway(first)))
        self.assertEqual(response.status_code, 302)
        request = FundingRequest.objects.get()
        self.assertEqual(request.reference, 'FILM-FR')
        override = RuleOverride.objects.get()
        self.assertEqual((override.record, override.rule, override.reason, override.created_by),
                         (request, 'reference-format', 'SGA never gave it a number', self.user))

        page = self.client.get(reverse('finance:fr-detail', args=[request.pk]))
        self.assertContains(page, 'Saved despite a check')
        self.assertContains(page, 'SGA never gave it a number')

    def test_ticked_without_a_reason_saves_nothing(self):
        first = self.client.post(reverse('finance:fr-new'), request_post())
        response = self.client.post(reverse('finance:fr-new'),
                                    dict(request_post(), **self.anyway(first, reason='  ')))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FundingRequest.objects.exists())
        self.assertContains(response, 'Say why, to save anyway.')

    def test_a_check_that_was_not_on_the_page_asks_again(self):
        first = self.client.post(reverse('finance:fr-new'), request_post())
        response = self.client.post(reverse('finance:fr-new'),
                                    dict(request_post(reference='OTHER-FR'), **self.anyway(first)))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FundingRequest.objects.exists())
        self.assertContains(response, 'OTHER-FR isn')

    def test_something_to_fix_comes_first(self):
        data = request_post(name='')
        first = self.client.post(reverse('finance:fr-new'), data)
        self.assertContains(first, 'Fix the problems marked in red first')
        self.assertNotContains(first, 'name="override-confirm"')
        response = self.client.post(reverse('finance:fr-new'), dict(data, **self.anyway(first)))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FundingRequest.objects.exists())

    def _saved(self):
        first = self.client.post(reverse('finance:fr-new'), request_post())
        self.client.post(reverse('finance:fr-new'), dict(request_post(), **self.anyway(first)))
        request = FundingRequest.objects.get()
        return request, request.line_items.get()

    def test_editing_something_else_later_does_not_ask_again(self):
        request, line = self._saved()
        response = self.client.post(
            reverse('finance:fr-edit', args=[request.pk]),
            edit_post(request, [{'id': str(line.pk), 'name': line.name,
                                 'amount_awarded': '3000.00'}], notes='Swank, A term'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(RuleOverride.objects.get().in_effect, True)

    def test_fixing_it_later_clears_it(self):
        request, line = self._saved()
        response = self.client.post(
            reverse('finance:fr-edit', args=[request.pk]),
            edit_post(request, [{'id': str(line.pk), 'name': line.name,
                                 'amount_awarded': '3000.00'}], reference='?.%s.X' % yy()))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(RuleOverride.objects.get().in_effect)
        page = self.client.get(reverse('finance:fr-detail', args=[request.pk]))
        self.assertNotContains(page, 'Saved despite')

    def test_a_second_budget_for_the_year(self):
        existing = make_budget()
        data = edit_post(FundingRequest(kind=FundingKind.BUDGET, name='FY%s SGA Budget 2' % yy(),
                                        fiscal_year=year()),
                         [{'name': 'Gaff', 'number': '4521', 'amount_awarded': '10'}])
        first = self.client.post(reverse('finance:fr-new'), data)
        self.assertContains(first, 'already a budget for FY%s' % yy())
        self.assertContains(first, reverse('finance:fr-edit', args=[existing.pk]))
        response = self.client.post(reverse('finance:fr-new'),
                                    dict(data, **self.anyway(first, reason='SGA split it')))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FundingRequest.objects.budgets().count(), 2)

    def test_approved_below_spent(self):
        request = FundingRequest.objects.create(name='Truss', reference='F.%s.6' % yy(),
                                                fiscal_year=year())
        line = FRLineItem.objects.create(funding_request=request, name='Truss',
                                         amount_awarded=Decimal('500.00'))
        charge(line, amount='-300.00')
        data = edit_post(request, [{'id': str(line.pk), 'name': 'Truss',
                                    'amount_awarded': '200.00'}])
        first = self.client.post(reverse('finance:fr-edit', args=[request.pk]), data)
        self.assertContains(first, 'overspent by $100.00')
        response = self.client.post(reverse('finance:fr-edit', args=[request.pk]),
                                    dict(data, **self.anyway(first, reason='SGA cut it')))
        self.assertEqual(response.status_code, 302)
        line.refresh_from_db()
        self.assertEqual(line.amount_awarded, Decimal('200.00'))
        self.assertEqual(RuleOverride.objects.get().record, line)
        page = self.client.get(reverse('finance:fr-detail', args=[request.pk]))
        self.assertContains(page, 'SGA cut it')
        self.assertContains(page, 'over by $100.00')

    def test_a_charged_line_put_back_to_pending(self):
        request = FundingRequest.objects.create(name='Truss', reference='F.%s.6' % yy(),
                                                fiscal_year=year())
        line = FRLineItem.objects.create(funding_request=request, name='Truss',
                                         amount_awarded=Decimal('500.00'))
        entry = charge(line, amount='-300.00')
        data = edit_post(request, [{'id': str(line.pk), 'name': 'Truss', 'amount_awarded': ''}])
        first = self.client.post(reverse('finance:fr-edit', args=[request.pk]), data)
        response = self.client.post(reverse('finance:fr-edit', args=[request.pk]),
                                    dict(data, **self.anyway(first, reason='SGA reopened it')))
        self.assertEqual(response.status_code, 302)
        line.refresh_from_db()
        self.assertIsNone(line.amount_awarded)
        # Every page showing the line copes with money on a pending line.
        for url in (reverse('finance:fr-detail', args=[request.pk]), reverse('finance:fr-list'),
                    reverse('finance:report', args=['fr-report-form']) + '?request=%s' % request.pk,
                    reverse('finance:txn-detail', args=[entry.parent_transaction_id]),
                    reverse('finance:dashboard'), reverse('finance:ledger')):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_two_lines_with_one_request_id(self):
        budget = make_budget()
        data = edit_post(budget, [{'name': 'Gaff', 'number': '4521', 'amount_awarded': '10'},
                                  {'name': 'Spike', 'number': '4521', 'amount_awarded': '10'}])
        first = self.client.post(reverse('finance:fr-edit', args=[budget.pk]), data)
        self.assertContains(first, 'both have the Request ID 4521')
        response = self.client.post(reverse('finance:fr-edit', args=[budget.pk]),
                                    dict(data, **self.anyway(first, reason='SGA did this')))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(budget.line_items.filter(number='4521').count(), 2)
        self.assertEqual(RuleOverride.objects.get().record, budget)


class OverridesReportTests(FinanceViewTestCase):

    def setUp(self):
        super(OverridesReportTests, self).setUp()
        self.grant('view_subledger', 'view_fundingrequest', 'manage_fundingrequest')
        request = FundingRequest.objects.create(name='A24 Films', reference='?.%s.X' % yy(),
                                                fiscal_year=year())
        self.live = RuleOverride.objects.create(record=request, rule='reference-format',
                                                message='Odd number', fingerprint='X',
                                                reason='SGA never numbered it', created_by=self.user)
        line = FRLineItem.objects.create(funding_request=request, name='Film rights')
        self.old = RuleOverride.objects.create(record=line, rule='approved-below-spent',
                                               message='Overspent', fingerprint='1', reason='Cut',
                                               cleared_on=datetime.datetime(2026, 11, 1, 12, 0,
                                                                            tzinfo=datetime.timezone.utc))

    def test_it_is_listed_with_the_other_reports(self):
        self.assertContains(self.client.get(reverse('finance:reports')), 'Overrides')

    def test_in_effect_and_no_longer_needed(self):
        response = self.client.get(reverse('finance:report', args=['overrides']))
        content = response.content.decode()
        self.assertIn('SGA never numbered it', content)
        self.assertIn("Request number not in SGA&#x27;s format", content)
        self.assertIn('Film rights, a line of FY%s' % yy(), content)
        # In effect first, then the one a later save made unnecessary.
        self.assertLess(content.index('SGA never numbered it'), content.index('Overspent'))

    def test_a_removed_record_still_reads(self):
        FRLineItem.objects.all().delete()
        response = self.client.get(reverse('finance:report', args=['overrides']))
        self.assertContains(response, 'since removed')

    def test_csv(self):
        response = self.client.get(reverse('finance:report', args=['overrides']) + '?format=csv')
        self.assertEqual(response.status_code, 200)
        self.assertIn('SGA never numbered it', response.content.decode('utf-8-sig'))

    def test_needs_view_subledger(self):
        self.revoke('view_subledger')
        self.assertEqual(self.client.get(reverse('finance:report', args=['overrides'])).status_code,
                         403)


class OddBudgetsInTheQueueTests(BudgetWorld, TestCase):
    """
    What a saved-past check lets in, as the queue meets it: a Request ID on two
    lines, or a year with two budgets, is a question, so nothing is filled in.
    """

    def setUp(self):
        self.make_world()

    def test_a_request_id_on_two_lines_fills_in_neither(self):
        twin = FRLineItem.objects.create(funding_request=self.budget, name='Spike tape',
                                         number='4521', amount_awarded=Decimal('50.00'))
        found = suggest_all(workday('Velcro restock, consumables, (4521)', '-40.00'))
        self.assertIsNone(found['fr_line_target'])
        self.assertEqual(found['fr_request'].value, self.budget.pk)
        self.assertEqual(found['warning_label'], 'Request ID 4521 twice')
        self.assertIn('Gaff tape', found['warning'])
        self.assertIn(twin.name, found['warning'])

    def test_a_request_id_on_two_budgets_lines_fills_in_neither(self):
        second = make_budget(name='FY%s SGA Budget (spring)' % yy())
        FRLineItem.objects.create(funding_request=second, name='Spike tape', number='4521',
                                  amount_awarded=Decimal('50.00'))
        found = suggest_all(workday('Velcro restock, consumables, (4521)', '-40.00'))
        self.assertIsNone(found['fr_line_target'])
        self.assertIsNone(found['fr_request'])

    def test_a_request_id_only_one_of_two_budgets_has_still_fills_in(self):
        make_budget(name='FY%s SGA Budget (spring)' % yy())
        found = suggest_all(workday('Velcro restock, consumables, (4521)', '-40.00'))
        self.assertEqual(found['fr_line_target'].value, self.gaff.pk)
        self.assertEqual(found['fr_request'].value, self.budget.pk)

    def test_tracked_spending_in_a_year_with_two_budgets(self):
        make_budget(name='FY%s SGA Budget (spring)' % yy())
        found = suggest_all(workday('Gaff tape', '-40.00', tracking='SGA Budget'))
        self.assertIsNone(found['fr_request'])
        self.assertIn('2 budgets', found['warning'])
        self.assertIsNone(found['unknown_budget'])

    def test_a_deposit_in_a_year_with_two_budgets(self):
        make_budget(name='FY%s SGA Budget (spring)' % yy())
        found = suggest_all(workday('FY%s budget' % yy(), '2300.00', journal=True,
                                    tracking='SGA Budget'))
        self.assertIsNone(found['funding_request'])
        self.assertIn("which one SGA's money is for", found['warning'])

    def test_the_zip_keeps_both_lines_sharing_a_request_id(self):
        twin = FRLineItem.objects.create(funding_request=self.budget, name='Spike tape',
                                         number='4521', amount_awarded=Decimal('50.00'))
        for line in (self.gaff, twin):
            entry = self.entry(line)
            entry.save()
        with mock.patch('finance.brf.line_pdf', return_value=b'%PDF'):
            data = brf.all_pdfs(brf.gather(self.budget))
        names = zipfile.ZipFile(BytesIO(data)).namelist()
        self.assertEqual(len(names), 2)
        self.assertEqual(len(set(names)), 2)


# ---------------------------------------------------------------------------
# Entries (Phase 3)
# ---------------------------------------------------------------------------

def form_post(form, **changes):
    """ What a page posts for ``form`` as drawn, with ``changes`` (by field name) typed over it. """
    data = {}
    for name, field in form.fields.items():
        if isinstance(field.widget, forms.FileInput):
            continue
        value = form[name].value()
        if isinstance(field.widget, forms.CheckboxInput):
            if value:
                data[form.add_prefix(name)] = 'on'
            continue
        data[form.add_prefix(name)] = '' if value is None else value
    for name, value in changes.items():
        data[form.add_prefix(name)] = value
    return data


class EntryWorld(object):
    """ This year's Truss request: one approved line, one still pending SGA approval. """

    def make_world(self):
        self.request = FundingRequest.objects.create(name='Truss', reference='F.%s.6' % yy(),
                                                     fiscal_year=year())
        self.truss = FRLineItem.objects.create(funding_request=self.request, name='Truss',
                                               amount_awarded=Decimal('500.00'))
        self.pending = FRLineItem.objects.create(funding_request=self.request, name='Clamps')

    def entry(self, amount='-50.00', **kwargs):
        values = dict(parent_transaction=workday('Truss bolts', amount), amount=Decimal(amount),
                      effective_date=day(), fund_source=fund('sga_fr'),
                      lnl_spend_category=category('consumables'))
        values.update(kwargs)
        return ParsedTransaction(**values)

    def rules(self, entry):
        with self.assertRaises(ValidationError) as caught:
            entry.full_clean()
        return sorted(tripped.rule for tripped in checks_in(caught))


class EntryRulesAreChecksTests(EntryWorld, TestCase):

    def setUp(self):
        self.make_world()
        self.user = get_user_model().objects.create_user('treasurer', password='x')

    def test_sga_money_spent_without_a_line(self):
        self.assertEqual(self.rules(self.entry()), ['sga-spending-no-line'])

    def test_a_line_its_fund_does_not_draw_on(self):
        self.assertEqual(self.rules(self.entry(fund_source=fund('legacy'), fr_line_target=self.truss)),
                         ['line-wrong-fund'])

    def test_a_line_sga_has_not_approved(self):
        self.assertEqual(self.rules(self.entry(fr_line_target=self.pending)), ['line-not-approved'])

    def test_income_in_a_fund_its_source_does_not_pay_into(self):
        entry = self.entry(amount='120.00', fund_source=fund('legacy'), lnl_spend_category=None,
                           non_event_revenue_type=revenue_source('sga_fr_reimbursement'))
        self.assertEqual(self.rules(entry), ['source-fund'])

    def test_sgas_money_in_without_its_request(self):
        entry = self.entry(amount='120.00', lnl_spend_category=None,
                           non_event_revenue_type=revenue_source('sga_fr_reimbursement'))
        self.assertEqual(self.rules(entry), ['sga-money-unnamed'])

    def test_sgas_payment_in_a_fund_that_does_not_draw_on_it(self):
        entry = self.entry(amount='120.00', fund_source=fund('legacy'), lnl_spend_category=None,
                           non_event_revenue_type=revenue_source('donations'),
                           funding_request=self.request)
        self.assertEqual(self.rules(entry), ['payment-wrong-fund'])

    def test_a_line_and_a_request_together_stays_a_plain_refusal(self):
        entry = self.entry(fr_line_target=self.truss, funding_request=self.request)
        with self.assertRaises(ValidationError) as caught:
            entry.full_clean()
        self.assertIn('funding_request', caught.exception.error_dict)
        self.assertEqual(checks_in(caught), [])

    def test_saved_past_and_recorded(self):
        entry = self.entry(fr_line_target=self.pending)
        acknowledge([entry], {check_token('line-not-approved', entry, self.pending.pk)})
        entry.full_clean()
        entry.save()
        [written] = record_overrides([entry], 'SGA said yes by email', self.user)
        self.assertEqual((written.record, written.rule), (entry, 'line-not-approved'))

    def test_a_one_off_check_is_not_cleared_by_a_later_save(self):
        """ The entry stays on the unapproved line; the next edit doesn't re-ask. """
        entry = self.entry(fr_line_target=self.pending)
        acknowledge([entry], {check_token('line-not-approved', entry, self.pending.pk)})
        entry.full_clean()
        entry.save()
        record_overrides([entry], 'SGA said yes by email', self.user)
        entry = ParsedTransaction.objects.get(pk=entry.pk)
        entry.description = 'Truss bolts, the long ones'
        acknowledge([entry], set())
        entry.full_clean()
        entry.save()
        record_overrides([entry], '', self.user)
        self.assertTrue(RuleOverride.objects.get().in_effect)

    def test_the_partition_reason_is_recorded_as_an_override(self):
        parent = workday('Lamp', '-80.00', student_organization='315-AG')
        entry = ParsedTransaction(parent_transaction=parent, amount=Decimal('-80.00'),
                                  effective_date=day(), fund_source=fund('legacy'),
                                  lnl_spend_category=category('consumables'), is_projection=False,
                                  audit_explanation='Recharged to Event Production per SGA.')
        entry.full_clean()
        entry.save()
        [written] = record_overrides([entry], '', self.user)
        self.assertEqual((written.rule, written.reason),
                         ('partition-crossed', 'Recharged to Event Production per SGA.'))


class EntryPagesTests(EntryWorld, FinanceViewTestCase):
    """ Save anyway on a queue row, the split page and the entry page. """

    def setUp(self):
        super(EntryPagesTests, self).setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger', 'view_fundingrequest')
        self.make_world()
        self.txn = workday('Truss bolts', '-50.00')

    def reconcile(self, json=True, **fields):
        data = {}
        for name, value in fields.items():
            data[name if name.startswith('txn%s-override' % self.txn.pk)
                 else 'txn%s-%s' % (self.txn.pk, name)] = value
        extra = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'} if json else {}
        return self.client.post(reverse('finance:reconcile', args=[self.txn.pk]), data,
                                follow=not json, **extra)

    def anyway(self, checks, reason='SGA said yes by email'):
        prefix = checks['prefix']
        return {prefix + '-tokens': checks['tokens'], prefix + '-confirm': 'on',
                prefix + '-reason': reason}

    def test_a_queue_row_stops_with_its_checks(self):
        response = self.reconcile(fund_source=fund('sga_fr').pk)
        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertEqual(data['errors'], {})
        self.assertIn('normally names the funding request line', data['checks']['messages'][0])
        self.assertFalse(data['checks']['fixes_needed'])
        self.assertEqual(data['checks']['prefix'], 'txn%s-override' % self.txn.pk)
        self.assertFalse(self.txn.slices.exists())

    def test_a_queue_row_saved_anyway(self):
        first = self.reconcile(fund_source=fund('sga_fr').pk).json()
        response = self.reconcile(fund_source=fund('sga_fr').pk, **self.anyway(first['checks']))
        data = response.json()
        self.assertTrue(data['ok'], data)
        self.assertTrue(data['warning'])
        self.assertIn('Saved past a check', data['message'])
        entry = self.txn.slices.get()
        override = RuleOverride.objects.get()
        self.assertEqual((override.record, override.rule, override.reason, override.created_by),
                         (entry, 'sga-spending-no-line', 'SGA said yes by email', self.user))
        page = self.client.get(reverse('finance:entry-detail', args=[entry.pk]))
        self.assertContains(page, 'Saved despite a check')

    def test_a_queue_row_ticked_without_a_reason(self):
        first = self.reconcile(fund_source=fund('sga_fr').pk).json()
        response = self.reconcile(fund_source=fund('sga_fr').pk,
                                  **self.anyway(first['checks'], reason=''))
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()['checks']['missing_reason'])
        self.assertFalse(self.txn.slices.exists())

    def test_a_queue_row_with_something_to_fix_as_well(self):
        response = self.reconcile(fund_source=fund('sga_fr').pk, fr_line_target='999999')
        self.assertIn('fr_line_target', response.json()['errors'])
        self.assertFalse(self.txn.slices.exists())

    def test_without_javascript_the_row_says_where_to_save_past_it(self):
        response = self.reconcile(json=False, fund_source=fund('sga_fr').pk)
        self.assertContains(response, 'Open the line to save past this.')

    def test_the_cross_year_tick_is_recorded_without_asking_again(self):
        last_year = FundingRequest.objects.create(
            name='Old truss', reference='F.%s.6' % str(year() - 1)[-2:], fiscal_year=year() - 1)
        old_line = FRLineItem.objects.create(funding_request=last_year, name='Truss',
                                             amount_awarded=Decimal('500.00'))
        response = self.reconcile(fund_source=fund('sga_fr').pk, fr_request=last_year.pk,
                                  fr_line_target=old_line.pk, allow_cross_year_fr='on')
        data = response.json()
        self.assertTrue(data['ok'], data)
        self.assertNotIn('Saved past', data['message'])
        override = RuleOverride.objects.get()
        self.assertEqual(override.rule, 'cross-year')
        self.assertIn('Charge a different fiscal year', override.reason)

    def _split(self, rows, **extra):
        data = {'slices-TOTAL_FORMS': str(len(rows)), 'slices-INITIAL_FORMS': '0',
                'slices-MIN_NUM_FORMS': '0', 'slices-MAX_NUM_FORMS': '1000'}
        for index, row in enumerate(rows):
            for name, value in row.items():
                data['slices-%s-%s' % (index, name)] = value
        data.update(extra)
        return self.client.post(reverse('finance:txn-detail', args=[self.txn.pk]), data,
                                follow=True)

    def test_the_split_page(self):
        rows = [{'amount': '30.00', 'description': 'Bolts', 'fund_source': fund('sga_fr').pk,
                 'lnl_spend_category': category('consumables').pk, 'fr_request': self.request.pk,
                 'fr_line_target': self.truss.pk},
                {'amount': '20.00', 'description': 'Clamps', 'fund_source': fund('sga_fr').pk,
                 'lnl_spend_category': category('consumables').pk, 'fr_request': self.request.pk,
                 'fr_line_target': self.pending.pk}]
        first = self._split(rows)
        self.assertContains(first, "This isn't how it normally goes")
        self.assertContains(first, 'Clamps is pending SGA approval')
        self.assertFalse(self.txn.slices.exists())
        tokens = first.context['override'].initial['tokens']
        response = self._split(rows, **{'override-tokens': tokens, 'override-confirm': 'on',
                                        'override-reason': 'SGA said yes by email'})
        self.assertEqual(self.txn.slices.count(), 2)
        self.assertContains(response, 'Saved past a check')
        clamps = self.txn.slices.get(fr_line_target=self.pending)
        self.assertEqual(RuleOverride.objects.get().record, clamps)
        self.assertContains(response, 'Entry #%s' % clamps.pk)

    def test_the_entry_page(self):
        entry = self.entry(fr_line_target=self.truss)
        entry.save()
        page = self.client.get(reverse('finance:entry-detail', args=[entry.pk]))
        data = form_post(page.context['form'], fund_source=fund('legacy').pk)
        first = self.client.post(reverse('finance:entry-detail', args=[entry.pk]), data)
        self.assertContains(first, "This isn't how it normally goes")
        tokens = first.context['override'].initial['tokens']
        data.update({'override-tokens': tokens, 'override-confirm': 'on',
                     'override-reason': 'Legacy paid; SGA reimburses into 226-AG'})
        response = self.client.post(reverse('finance:entry-detail', args=[entry.pk]), data,
                                    follow=True)
        self.assertContains(response, 'Saved past a check')
        entry.refresh_from_db()
        self.assertEqual(entry.fund_source, fund('legacy'))
        self.assertEqual(RuleOverride.objects.get().rule, 'line-wrong-fund')

    def test_the_queue_bulk_bar_says_how_to_save_past_it(self):
        other = workday('Truss pins', '-20.00')
        response = self.client.post(reverse('finance:bulk-reconcile'), {
            'selected': '%s,%s' % (self.txn.pk, other.pk), 'fund_source': fund('sga_fr').pk},
            follow=True)
        self.assertContains(response, 'Save anyway')
        self.assertFalse(self.txn.slices.exists())

    def test_the_ledger_bulk_bar_names_a_row_that_trips_a_check(self):
        # SGA's mandatory transfer pays into its own fund; moving it is a check.
        entry = self.entry(amount='900.00', fund_source=fund('sga_mandatory'),
                           lnl_spend_category=None,
                           non_event_revenue_type=revenue_source('sga_mandatory'))
        entry.save()
        response = self.client.post(reverse('finance:bulk-action'), {
            'action': 'fund_source', 'fund_source': fund('legacy').pk, 'selected': str(entry.pk)},
            follow=True)
        self.assertContains(response, 'Entry #%s unchanged' % entry.pk)
        self.assertContains(response, 'Save anyway')
        entry.refresh_from_db()
        self.assertEqual(entry.fund_source, fund('sga_mandatory'))

    def test_the_report_names_the_entry(self):
        entry = self.entry(fr_line_target=self.pending, description='Clamps')
        acknowledge([entry], {check_token('line-not-approved', entry, self.pending.pk)})
        entry.full_clean()
        entry.save()
        record_overrides([entry], 'SGA said yes', self.user)
        response = self.client.get(reverse('finance:report', args=['overrides']))
        self.assertContains(response, 'Entry #%s: Clamps' % entry.pk)
        self.assertContains(response, entry.get_absolute_url())
