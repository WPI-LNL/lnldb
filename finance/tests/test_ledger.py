"""
The spreadsheet ledger: its facets, and the guard rails on its bulk actions.

The ledger is the page people read the year off, so a filter that silently
returns the wrong rows is worse than one that errors: nothing on screen would
say so. Every facet is tested for what it includes *and* what it leaves out.

The bulk bar is tested hardest of all. It writes to many rows at once from one
click, and the rule it follows is that it must never be the thing that writes a
row the rest of the app would have rejected: anything it cannot legally apply
is reported and skipped, never forced and never silently dropped.
"""
import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from events.tests.generators import Event2019Factory, OrgFactory
from finance.models import (FRLineItem, FundingRequest, ParsedTransaction, ProjectTag,
                            RuleOverride, TransactionStatus, reset_finance_cache)
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund


class LedgerRowsTestCase(FinanceViewTestCase):
    """ A few entries of each kind, for the facet and the sort tests to read. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger')

        self.tag = ProjectTag.objects.create(name='New Equipment List 2026')
        spend_txn = self.make_txn(op='OT-F1', amount='-120.00')
        self.spend = ParsedTransaction.objects.create(
            parent_transaction=spend_txn, amount=Decimal('-120.00'),
            effective_date=spend_txn.accounting_date, description='Gaff tape',
            fund_source=fund('sga_mandatory'), lnl_spend_category=category('consumables'),
            project_tag=self.tag, status=TransactionStatus.SETTLED)

        income_txn = self.make_txn(op='OT-F2', amount='700.00')
        self.income = ParsedTransaction.objects.create(
            parent_transaction=income_txn, amount=Decimal('700.00'),
            effective_date=income_txn.accounting_date, description='Concert billing',
            non_event_revenue_type_id=None, status=TransactionStatus.PENDING)
        from finance.models import RevenueSource
        self.income.non_event_revenue_type = RevenueSource.objects.active().first()
        self.income.save()

        repair_txn = self.make_txn(op='OT-F3', amount='-90.00')
        self.repair = ParsedTransaction.objects.create(
            parent_transaction=repair_txn, amount=Decimal('-90.00'),
            effective_date=repair_txn.accounting_date, description='Chain motor service',
            fund_source=fund('legacy'), lnl_spend_category=category('repairs'))

    def _ledger(self, query=''):
        return self.client.get(reverse('finance:ledger') + '?fy=2026&' + query)

    def _refund(self):
        credit_txn = self.make_txn(op='OT-F4', amount='20.00')
        return ParsedTransaction.objects.create(
            parent_transaction=credit_txn, amount=Decimal('20.00'),
            effective_date=credit_txn.accounting_date, description='Tape returned',
            refund_of=self.spend, fund_source=fund('sga_mandatory'),
            lnl_spend_category=category('consumables'))

    def _encumbrance(self):
        return ParsedTransaction.objects.create(
            parent_transaction=None, amount=Decimal('-300.00'), status=TransactionStatus.PENDING,
            effective_date=datetime.date(2025, 9, 20), description='Moving heads on order',
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))

    def _rows(self, query):
        return [entry.description for entry in self._ledger(query).context['page_obj']]


class LedgerFacetTests(LedgerRowsTestCase):
    """ Each facet narrows the ledger to exactly what it names, and no more. """

    def test_the_status_facet_narrows_to_that_status(self):
        settled = self._ledger('status=%s' % TransactionStatus.SETTLED)
        self.assertContains(settled, 'Gaff tape')
        self.assertNotContains(settled, 'Chain motor service')

    def test_an_unknown_status_is_ignored_rather_than_erroring(self):
        """ A hand-edited URL should not be able to 500 the page. """
        response = self._ledger('status=neither')
        self.assertContains(response, 'Gaff tape')
        self.assertContains(response, 'Chain motor service')

    def test_the_category_facet_filters_by_slug(self):
        """ Slugs, so a link stays readable and survives a rename in the admin. """
        response = self._ledger('category=repairs')
        self.assertContains(response, 'Chain motor service')
        self.assertNotContains(response, 'Gaff tape')

    def test_the_fund_facet_filters_by_slug(self):
        response = self._ledger('fund=legacy')
        self.assertContains(response, 'Chain motor service')
        self.assertNotContains(response, 'Gaff tape')

    def test_the_project_facet_filters_by_id(self):
        response = self._ledger('project=%s' % self.tag.pk)
        self.assertContains(response, 'Gaff tape')
        self.assertNotContains(response, 'Chain motor service')

    def test_a_non_numeric_project_is_ignored(self):
        """ ``project`` is an id, so anything else is a malformed URL, not a filter. """
        for query in ('project=NEL26', 'project=²', 'event=²', 'multibill=²'):
            response = self._ledger(query)
            self.assertContains(response, 'Gaff tape')
            self.assertContains(response, 'Chain motor service')

    def test_the_revenue_facet_shows_only_money_coming_in(self):
        response = self._ledger('kind=revenue')
        self.assertContains(response, 'Concert billing')
        self.assertNotContains(response, 'Gaff tape')

    def test_the_expense_facet_shows_only_money_going_out(self):
        response = self._ledger('kind=expense')
        self.assertContains(response, 'Gaff tape')
        self.assertNotContains(response, 'Concert billing')

    def test_the_type_dropdown_offers_the_words_of_the_type_column(self):
        response = self._ledger()
        self.assertEqual([label for _, label in response.context['type_choices']],
                         ['Revenue', 'Expense', 'Refund', 'Encumbrance'])
        self.assertContains(response, '<option value="">Any type</option>', html=True)
        self.assertContains(response, '<option value="encumbrance">Encumbrance</option>', html=True)

    def test_each_type_shows_exactly_the_rows_the_type_column_gives_it(self):
        """
        A refund and an encumbrance each have a word of their own in the Type
        column, so choosing *Expense* must not bring them along with it.
        """
        self._refund()
        self._encumbrance()
        expected = {
            'revenue': ['Concert billing'],
            'expense': ['Chain motor service', 'Gaff tape'],
            'refund': ['Tape returned'],
            'encumbrance': ['Moving heads on order'],
        }
        for kind, descriptions in expected.items():
            entries = list(self._ledger('kind=%s' % kind).context['page_obj'])
            self.assertEqual(sorted(entry.description for entry in entries), descriptions, kind)
            self.assertEqual({entry.entry_type for entry in entries}, {kind})

    def test_an_unknown_type_is_ignored_rather_than_erroring(self):
        self.assertEqual(len(self._rows('kind=expenses')), 3)

    def test_the_expenses_total_is_everything_that_is_not_revenue(self):
        """ So Revenue and Expenses still make Net with refunds and encumbrances about. """
        self._refund()
        self._encumbrance()
        response = self._ledger()
        self.assertEqual(str(response.context['expense_total']), '490.00')
        self.assertEqual(response.context['revenue_total'] - response.context['expense_total'],
                         response.context['net_total'])
        self.assertContains(response, 'less refunds, with encumbrances')

    def test_facets_combine_rather_than_replace_one_another(self):
        response = self._ledger('kind=expense&fund=legacy')
        self.assertContains(response, 'Chain motor service')
        self.assertNotContains(response, 'Gaff tape')
        self.assertNotContains(response, 'Concert billing')

    def test_the_search_reaches_the_audit_note_and_the_bank_line(self):
        self.spend.audit_explanation = 'Restocking after the fall season'
        self.spend.save()
        self.assertContains(self._ledger('q=restocking'), 'Gaff tape')
        self.assertContains(self._ledger('q=OT-F1'), 'Gaff tape')

    def test_the_search_reaches_the_project_name(self):
        self.assertContains(self._ledger('q=equipment+list'), 'Gaff tape')

    def test_the_totals_are_reported_in_cents(self):
        """
        These are aggregates, and an aggregate is where float noise gets in.
        See :func:`finance.models.money`.
        """
        response = self._ledger()
        self.assertEqual(str(response.context['expense_total']), '210.00')
        self.assertEqual(str(response.context['revenue_total']), '700.00')
        self.assertEqual(str(response.context['net_total']), '490.00')

    def test_the_totals_follow_the_filter(self):
        """ A filtered page whose totals describe the unfiltered set is a lie. """
        response = self._ledger('fund=legacy')
        self.assertEqual(str(response.context['expense_total']), '90.00')

    def test_paging_keeps_the_filters(self):
        response = self._ledger('q=gaff&kind=expense')
        self.assertIn('q=gaff', response.context['querystring'])
        self.assertIn('kind=expense', response.context['querystring'])
        self.assertNotIn('page=', response.context['querystring'])


class LedgerSortTests(LedgerRowsTestCase):
    """
    Every column sorts by one rule: ascending is the order that column's own
    dropdown lists things in, blanks go last either way, and rows that tie stay
    newest first.
    """

    def setUp(self):
        super().setUp()
        self._refund()
        self._encumbrance()

    def test_the_type_column_sorts_in_the_order_of_its_dropdown(self):
        """ The two expenses are on the same day, so the newer is first both ways. """
        self.assertEqual(self._rows('sort=type&dir=asc'),
                         ['Concert billing', 'Chain motor service', 'Gaff tape', 'Tape returned',
                          'Moving heads on order'])
        self.assertEqual(self._rows('sort=type&dir=desc'),
                         ['Moving heads on order', 'Tape returned', 'Chain motor service',
                          'Gaff tape', 'Concert billing'])

    def test_sorting_by_type_keeps_the_type_filter(self):
        self.assertEqual(self._rows('kind=encumbrance&sort=type&dir=asc'), ['Moving heads on order'])

    def test_the_status_column_sorts_in_the_order_of_its_dropdown(self):
        self.assertEqual(self._rows('sort=status&dir=asc')[-1], 'Gaff tape')
        self.assertEqual(self._rows('sort=status&dir=desc')[0], 'Gaff tape')

    def test_a_blank_goes_last_whichever_way_the_column_sorts(self):
        """ Revenue can't have a spend category, so its row is the blank one. """
        self.assertEqual(self._rows('sort=spend_category&dir=asc')[-1], 'Concert billing')
        self.assertEqual(self._rows('sort=spend_category&dir=desc')[-1], 'Concert billing')

    def test_the_project_column_sorts_as_its_dropdown_nests_them(self):
        """
        Each project's sub-projects come straight after it, as in the Project
        dropdown: not filed alphabetically among the top-level projects.
        """
        child = ProjectTag.objects.create(name='Chain hoists', parent=self.tag)
        self.repair.project_tag = child
        self.repair.save()
        dropdown = [tag.name for tag in self._ledger().context['projects']]
        self.assertEqual(dropdown, ['New Equipment List 2026', 'Chain hoists'])
        # The refund takes its purchase's project, and is the newer of the two.
        self.assertEqual(self._rows('sort=project&dir=asc')[:3],
                         ['Tape returned', 'Gaff tape', 'Chain motor service'])

    def test_a_column_that_does_not_sort_means_the_date(self):
        """ Including in what the header shows, so the arrow is on the column that sorted. """
        response = self._ledger('sort=payee&dir=asc')
        self.assertEqual((response.context['sort'], response.context['dir']), ('date', 'asc'))
        self.assertEqual(response.context['page_obj'][0].description, 'Gaff tape')
        self.assertContains(response, 'Date<span class="fin-sort-arrow">&#9650;</span>')

    def test_a_direction_it_does_not_know_is_the_columns_first_click(self):
        response = self._ledger('sort=description&dir=sideways')
        self.assertEqual((response.context['sort'], response.context['dir']), ('description', 'asc'))
        response = self._ledger('sort=amount')
        self.assertEqual((response.context['sort'], response.context['dir']), ('amount', 'desc'))

    def test_a_first_click_sorts_date_and_amount_down_and_the_rest_from_the_top(self):
        response = self._ledger()
        self.assertContains(response, '?fy=2026&amp;sort=amount&amp;dir=desc')
        for column in ('description', 'type', 'status', 'fund_source', 'spend_category', 'project'):
            self.assertContains(response, '?fy=2026&amp;sort=%s&amp;dir=asc' % column)
        self.assertContains(response, '?fy=2026&amp;sort=date&amp;dir=asc')  # already down


class BulkActionGuardTests(FinanceViewTestCase):
    """
    What the bulk bar refuses to do, and how it says so.

    Each of these is a rule that holds elsewhere in the app; the risk is that
    acting on many rows at once is the one path that quietly bypasses it.
    """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger')
        expense_txn = self.make_txn(op='OT-G1', amount='-120.00')
        self.expense = ParsedTransaction.objects.create(
            parent_transaction=expense_txn, amount=Decimal('-120.00'),
            effective_date=expense_txn.accounting_date, description='Gaff tape',
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))

        from finance.models import RevenueSource
        income_txn = self.make_txn(op='OT-G2', amount='700.00')
        self.income = ParsedTransaction.objects.create(
            parent_transaction=income_txn, amount=Decimal('700.00'),
            effective_date=income_txn.accounting_date, description='Concert billing',
            # Names no fund of its own, so any fund may be given to it.
            non_event_revenue_type=RevenueSource.objects.get(slug='donations'))

    def _act(self, action, value, entries, **extra):
        data = {'action': action, action: value,
                'selected': ','.join(str(e.pk) for e in entries)}
        data.update(extra)
        return self.client.post(reverse('finance:bulk-action'), data, follow=True)

    def test_a_fund_is_assigned_to_revenue_as_well(self):
        """
        Money coming in goes into a fund, so a mixed selection takes the fund
        on every row: an SGA reimbursement filed to the wrong fund is fixed
        the same way as a purchase.
        """
        response = self._act('fund_source', fund('legacy').pk, [self.expense, self.income])
        self.assertNotContains(response, 'skipped')
        self.expense.refresh_from_db()
        self.income.refresh_from_db()
        self.assertEqual(self.expense.fund_source, fund('legacy'))
        self.assertEqual(self.income.fund_source, fund('legacy'))

    def test_a_new_fund_ends_the_overrides_the_old_one_needed(self):
        ParsedTransaction.objects.filter(pk=self.expense.pk).update(fund_source=fund('sga_fr'))
        about_the_fund, other = [RuleOverride.objects.create(
            record=self.expense, rule=rule, message='', fingerprint=fund('sga_fr').pk, reason='Asked SGA')
            for rule in ('sga-spending-no-line', 'cross-year')]
        self._act('fund_source', fund('legacy').pk, [self.expense])
        about_the_fund.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((about_the_fund.in_effect, other.in_effect), (False, True))

    def test_a_category_is_refused_on_revenue_and_said_out_loud(self):
        """
        A database constraint refuses it, so without the guard a mixed
        selection takes the whole action down with a 500.
        """
        response = self._act('lnl_spend_category', category('repairs').pk,
                             [self.expense, self.income])
        self.assertContains(response, 'revenue entry was skipped')
        self.income.refresh_from_db()
        self.assertIsNone(self.income.lnl_spend_category)

    def test_more_entries_take_no_more_queries(self):
        def count():
            reset_finance_cache()
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(reverse('finance:ledger'), {'fy': 2026}).status_code, 200)
            return len(queries)
        few = count()
        for number in range(6):
            line = self.make_txn(op='OT-M%d' % number, amount='-10.00')
            ParsedTransaction.objects.create(
                parent_transaction=line, amount=Decimal('-10.00'), effective_date=line.accounting_date,
                description='Gaff tape', fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        self.assertLessEqual(count(), few)

    def test_entries_linked_to_events_take_no_more_queries(self):
        """ The Client type column reads each event's client, which has to come with the entries. """
        def add(count):
            for _ in range(count):
                line = self.make_txn(op='OT-E%d' % ParsedTransaction.objects.count(), amount='50.00')
                ParsedTransaction.objects.create(
                    parent_transaction=line, amount=Decimal('50.00'), effective_date=line.accounting_date,
                    description='Show payment', linked_event=Event2019Factory(billing_org=OrgFactory()))
        self.assertQueriesHold(reverse('finance:ledger') + '?fy=2026', add)

    def test_a_projects_entries_take_no_more_queries(self):
        """ A project's page prints the category and the fund of every entry it lists. """
        def add(count):
            for _ in range(count):
                line = self.make_txn(op='OT-P%d' % ParsedTransaction.objects.count(), amount='-10.00')
                ParsedTransaction.objects.create(
                    parent_transaction=line, amount=Decimal('-10.00'), effective_date=line.accounting_date,
                    description='Gaff tape', fund_source=fund('legacy'), lnl_spend_category=category('consumables'),
                    project_tag=tag)
        tag = ProjectTag.objects.create(name='Fog machines')
        self.assertQueriesHold(reverse('finance:projects-detail', args=[tag.pk]) + '?fy=2026', add)

    def test_a_bulk_change_reads_each_bank_line_and_fund_with_the_entries(self):
        """ Checking an entry reads its fund and its Workday line, which were fetched one entry at a time. """
        tag = ProjectTag.objects.create(name='Fog machines')
        entries = []
        for number in range(4):
            line = self.make_txn(op='OT-B%d' % number, amount='-10.00')
            entries.append(ParsedTransaction.objects.create(
                parent_transaction=line, amount=Decimal('-10.00'), effective_date=line.accounting_date,
                description='Gaff tape', fund_source=fund('legacy'), lnl_spend_category=category('consumables')))
        with CaptureQueriesContext(connection) as queries:
            self.client.post(reverse('finance:bulk-action'), {
                'action': 'project_tag', 'project_tag': tag.pk, 'selected': ','.join(str(e.pk) for e in entries)})
        self.assertEqual({e.project_tag for e in ParsedTransaction.objects.filter(pk__in=[e.pk for e in entries])}, {tag})
        alone = [q['sql'] for q in queries if q['sql'].startswith(
            ('SELECT "finance_workdaytransaction"."id"', 'SELECT "finance_fundsource"."id"'))]
        self.assertEqual(alone, [])

    def test_an_entry_charged_to_a_funding_request_keeps_its_fund(self):
        """
        The fund and the FR line are a pair. Changing one in bulk without the
        other leaves a row the model would refuse.
        """
        request = FundingRequest.objects.create(name='A Term Films', reference='F.26.6',
                                                fiscal_year=2026)
        line = FRLineItem.objects.create(funding_request=request, name='Film Rights',
                                         amount_awarded=Decimal('5000.00'))
        self.expense.fund_source = fund('sga_fr')
        self.expense.fr_line_target = line
        self.expense.save()

        response = self._act('fund_source', fund('legacy').pk, [self.expense])
        self.assertContains(response, 'charged to a funding request')
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.fund_source, fund('sga_fr'))

    def test_a_project_may_be_assigned_to_revenue_and_expense_alike(self):
        """ A project tag says what the money was *for*; both directions have one. """
        tag = ProjectTag.objects.create(name='New Equipment List 2026')
        self._act('project_tag', tag.pk, [self.expense, self.income])
        self.expense.refresh_from_db()
        self.income.refresh_from_db()
        self.assertEqual(self.expense.project_tag, tag)
        self.assertEqual(self.income.project_tag, tag)

    def test_an_encumbrance_cannot_be_settled_in_bulk(self):
        """ Nothing has cleared the bank, so there is nothing to settle against. """
        encumbrance = ParsedTransaction.objects.create(
            amount=Decimal('-400.00'), effective_date=datetime.date(2025, 9, 15),
            description='Deposit on a console', fund_source=fund('legacy'),
            lnl_spend_category=category('equipment_noncapital'))
        self.grant('settle_subledger')
        response = self._act('status', TransactionStatus.SETTLED, [encumbrance])
        self.assertContains(response, 'still have money left to settle')
        encumbrance.refresh_from_db()
        self.assertEqual(encumbrance.status, TransactionStatus.PENDING)

    def test_a_balanced_line_does_settle_in_bulk(self):
        self.grant('settle_subledger')
        response = self._act('status', TransactionStatus.SETTLED, [self.expense])
        self.assertContains(response, 'Updated 1 entry')
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.status, TransactionStatus.SETTLED)

    def test_a_fund_needing_a_line_is_never_offered(self):
        """
        Guarded at the form rather than per row: a funding request line or a
        budget line cannot be chosen in bulk, so there is no selection for
        which either fund would be valid.
        """
        from finance.forms import BulkActionForm
        offered = [f.slug for f in BulkActionForm().fields['fund_source'].queryset]
        self.assertNotIn('sga_fr', offered)
        self.assertNotIn('sga_budget', offered)
        self.assertIn('legacy', offered)

    def test_a_row_the_change_would_invalidate_is_named_not_written(self):
        """
        Every row is validated on its own rather than trusting the selection.

        ``save()`` does not validate, so a row written by a migration or from
        the shell can be legal to the database and invalid to ``clean()``:
        here, revenue naming neither an event nor a revenue type. Touching it
        in bulk must report it, not save it and not abandon the whole action.
        """
        from finance.models import WorkdayTransaction
        orphan_txn = WorkdayTransaction.objects.create(
            operational_transaction='OT-G3', accounting_date=datetime.date(2025, 9, 15),
            net_amount=Decimal('250.00'))
        orphan = ParsedTransaction.objects.create(
            parent_transaction=orphan_txn, amount=Decimal('250.00'),
            effective_date=orphan_txn.accounting_date, description='Unattributed deposit')

        tag = ProjectTag.objects.create(name='New Equipment List 2026')
        response = self._act('project_tag', tag.pk, [orphan, self.expense])

        self.assertContains(response, 'unchanged')
        orphan.refresh_from_db()
        self.assertIsNone(orphan.project_tag)
        # The valid row in the same selection still goes through.
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.project_tag, tag)

    def test_an_empty_selection_says_so(self):
        response = self._act('project_tag', ProjectTag.objects.create(
            name='Rig').pk, [])
        self.assertContains(response, 'Nothing was selected')

    def test_an_action_with_no_value_is_refused(self):
        response = self.client.post(reverse('finance:bulk-action'), {
            'action': 'project_tag', 'project_tag': '',
            'selected': str(self.expense.pk)}, follow=True)
        self.assertContains(response, 'Pick a value to apply')

    def test_changing_the_status_needs_the_settle_permission(self):
        """ The bulk bar must not settle what the Settle button would refuse to. """
        response = self._act('status', TransactionStatus.SETTLED, [self.expense])
        self.assertContains(response, "permission to change whether entries are settled")
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.status, TransactionStatus.PENDING)
        self.assertNotContains(self.client.get(reverse('finance:ledger')), '>Set status<')

    def test_with_the_settle_permission_the_status_is_offered(self):
        self.grant('settle_subledger')
        self.assertContains(self.client.get(reverse('finance:ledger')), '>Set status<')

    def test_the_bulk_bar_needs_the_edit_permission(self):
        stranger = get_user_model().objects.create_user(
            username='reader', email='reader@wpi.edu', password='x')
        self.client.force_login(stranger)
        response = self.client.post(reverse('finance:bulk-action'), {
            'action': 'lnl_spend_category', 'lnl_spend_category': category('repairs').pk,
            'selected': str(self.expense.pk)})
        self.assertEqual(response.status_code, 403)
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.lnl_spend_category, category('consumables'))

    def test_a_bulk_change_is_recorded_in_the_audit_trail(self):
        """ Many rows from one click is exactly when "who did this?" gets asked. """
        from reversion.models import Version
        tag = ProjectTag.objects.create(name='New Equipment List 2026')
        self._act('project_tag', tag.pk, [self.expense])
        versions = Version.objects.get_for_object(self.expense)
        self.assertTrue(versions)
        self.assertIn('Bulk project tag', versions[0].revision.get_comment())


class LedgerReceiptTests(FinanceViewTestCase):
    """ A receipt is a scan of somebody's purchase: only for those allowed to see receipts. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger')
        txn = self.make_txn(op='OT-R1', amount='-120.00')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal('-120.00'), effective_date=txn.accounting_date,
            description='Gaff tape', fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))
        ParsedTransaction.objects.filter(pk=entry.pk).update(receipt_file='finance/receipts/gaff.pdf')
        self.receipt_url = reverse('finance:receipt', args=['entry', entry.pk])

    def _ledger(self):
        return self.client.get(reverse('finance:ledger'), {'fy': 'all'})

    def test_the_columns_menu_is_told_which_columns_start_hidden(self):
        self.assertContains(self._ledger(), 'data-lnl-columns-hidden="partition,client_type,services,fr_line,'
                                            'workday_ref,ledger_account,receipt"')

    def test_the_receipt_is_not_in_the_page_without_the_permission(self):
        response = self._ledger()
        self.assertNotContains(response, self.receipt_url)
        self.assertNotContains(response, 'data-col="receipt"')

    def test_the_receipt_is_linked_with_it(self):
        self.grant('view_subledger_receipts')
        response = self._ledger()
        # The receipt page, which checks the permission, never the file in the media folder.
        self.assertContains(response, 'href="%s"' % self.receipt_url)
        self.assertNotContains(response, '/media/finance/receipts/')
        self.assertContains(response, 'data-col="receipt"')
