"""
The admin, which is where this module is configured rather than merely browsed.

Most of what used to be constants in this app (spend categories, fund codes,
partition codes, the fiscal year's start month, the suggestion rules) are now
rows a Treasurer edits here. That makes the admin part of the product and not
just a debugging tool, so its guard rails are worth testing: a vocabulary row
still attached to real money must be retirable but not deletable, and the bank
truth must stay unwritable from every direction including this one.
"""
import datetime
from decimal import Decimal

from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from events.tests.generators import Event2019Factory, OrgFactory
from finance.admin import ColumnAliasAdmin, VocabularyAdmin
from finance.importers import COLUMN_ALIASES
from finance.models import (BalanceCheckpoint, Billing, ColumnAlias, FinanceSettings, FiscalYearClose, FRLineItem,
                            FundingRequest, FundSource, FundTransfer, MultiBilling, MultiBillingCharge,
                            ParsedTransaction, PartitionCode, RevenueSource, RuleOverride, ServiceColor, SpendCategory, SuggestionRule, WorkdayFund,
                            WorkdayTransaction, reset_finance_cache)
from finance.templatetags.finance_extras import guarded_accounts
from finance.tests.util import category, fund


class AdminSmokeTests(TestCase):
    """
    Every registered page loads.

    A changelist that 500s is invisible until somebody opens it, and these are
    opened rarely: once a year, by whoever inherited the Treasurer role.
    """

    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username='root', email='root@wpi.edu', password='x')
        self.client.force_login(self.user)

    def test_every_registered_changelist_loads(self):
        from finance import models as finance_models
        for model, model_admin in site._registry.items():
            if not model.__module__.startswith(finance_models.__name__ + '.'):
                continue
            url = reverse('admin:%s_%s_changelist'
                          % (model._meta.app_label, model._meta.model_name))
            response = self.client.get(url, follow=True)
            self.assertEqual(response.status_code, 200, model.__name__)

    def test_the_add_pages_load_where_adding_is_allowed(self):
        for model in (SpendCategory, SuggestionRule, PartitionCode, ColumnAlias, ServiceColor, WorkdayFund, Billing,
                      MultiBilling, FundTransfer, BalanceCheckpoint, ParsedTransaction, FundingRequest):
            url = reverse('admin:%s_%s_add' % (model._meta.app_label, model._meta.model_name))
            self.assertEqual(self.client.get(url).status_code, 200, model.__name__)

    def queries(self, url):
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(queries)

    def test_more_categories_take_no_more_queries(self):
        url = reverse('admin:finance_spendcategory_changelist')
        self.queries(url)  # the first look fills Django's own caches
        few = self.queries(url)
        for number in range(3):
            SpendCategory.objects.create(name='Rigging %d' % number, slug='rigging-%d' % number)
        self.assertEqual(self.queries(url), few)

    def test_the_list_counts_entries_and_rules_apart(self):
        """ Both are counted in the list's one query, and neither may multiply the other. """
        line = WorkdayTransaction.objects.create(
            operational_transaction='OT-A2', accounting_date=datetime.date(2025, 9, 15), net_amount=Decimal('-40.00'))
        for _ in range(2):
            ParsedTransaction.objects.create(
                parent_transaction=line, amount=Decimal('-20.00'), effective_date=line.accounting_date,
                fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        rules = category('consumables').suggestion_rules.count()
        for pattern in ('gaff', 'velcro', 'tieline'):
            SuggestionRule.objects.create(match_field='memo', match_mode='word', pattern=pattern,
                                          spend_category=category('consumables'))
        model_admin = site._registry[SpendCategory]
        request = self.client.get(reverse('admin:finance_spendcategory_changelist')).wsgi_request
        listed = model_admin.get_queryset(request).get(slug='consumables')
        with self.assertNumQueries(0):
            self.assertEqual(model_admin.in_use(listed), 2)
            self.assertEqual(model_admin.rule_count(listed), rules + 3)

    def test_more_lines_on_a_request_take_no_more_queries(self):
        request = FundingRequest.objects.create(name='A Term Films', reference='F.26.6', fiscal_year=2026)

        def add(count):
            for _ in range(count):
                FRLineItem.objects.create(funding_request=request, name='Film Rights', amount_awarded=Decimal('50.00'),
                                          lnl_spend_category=category('consumables'))
        url = reverse('admin:finance_fundingrequest_change', args=[request.pk])
        add(2)
        self.queries(url)
        few = self.queries(url)
        add(3)
        self.assertEqual(self.queries(url), few)

    def test_a_lines_description_is_a_small_box_in_the_row_of_lines(self):
        # Ten boxes share one row. At a text box's usual size the last six were off the right of the page.
        request = FundingRequest.objects.create(name='A Term Films', reference='F.26.6', fiscal_year=2026)
        page = self.client.get(reverse('admin:finance_fundingrequest_change', args=[request.pk]))
        self.assertContains(page, '<textarea name="line_items-0-description" cols="24" rows="2"')
        # The request's own notes keep the full-size box.
        self.assertContains(page, '<textarea name="notes" cols="40" rows="10"')

    def test_no_dropdown_lists_every_event_or_person(self):
        """ These tables only grow, so one is picked by typing its name. """
        for model, names in (('billing', ('event',)), ('multibilling', ('org', 'events')),
                             ('fundtransfer', ('created_by',)), ('balancecheckpoint', ('entered_by',)),
                             ('parsedtransaction', ('parent_transaction', 'linked_event', 'linked_multibill',
                                                    'refund_of', 'created_by'))):
            form = self.client.get(reverse('admin:finance_%s_add' % model)).context['adminform'].form
            for name in names:
                with self.subTest(model=model, name=name):
                    self.assertIn('admin-autocomplete', str(form[name]))


class RowsThatNameAnEventTests(TestCase):
    """ A bill and an entry name their event, so their pages open for the people the event's own admin pages open for. """

    def test_they_take_seeing_all_of_an_event(self):
        event = Event2019Factory.create(event_name='Invented Banquet', visibility='officers')
        rows = [Billing.objects.create(event=event, amount=10, date_billed=datetime.date(2026, 1, 5)),
                MultiBilling.objects.create(name='Lanterns', amount=10, date_billed=datetime.date(2026, 1, 5)),
                ParsedTransaction.objects.create(description='Gel', amount=10, linked_event=event,
                                                 effective_date=datetime.date(2026, 1, 5))]
        user = get_user_model().objects.create_user(username='clerk', email='clerk@example.com', password='x', is_staff=True)
        self.client.force_login(user)
        own = Permission.objects.filter(content_type__app_label='finance',
                                        content_type__model__in=['billing', 'multibilling', 'parsedtransaction'])
        site_wide = Permission.objects.filter(content_type__app_label='events', codename__in=[
            'view_hidden_event', 'event_view_sensitive', 'view_event_billing'])
        for row in rows:
            address = 'admin:finance_%s_' % row._meta.model_name
            pages = [reverse(address + 'changelist'), reverse(address + 'change', args=[row.pk])]
            for missing in site_wide:
                user.user_permissions.set([*own, *site_wide.exclude(pk=missing.pk)])
                for page in pages:
                    self.assertEqual(self.client.get(page).status_code, 403, (missing.codename, page))
            user.user_permissions.set([*own, *site_wide])
            for page in pages:
                self.assertEqual(self.client.get(page).status_code, 200, page)


class VocabularyGuardTests(TestCase):
    """
    A category still attached to money is retired, never deleted.

    The foreign key is ``PROTECT``, so a delete would fail anyway: the point
    is not to offer it, since an admin button that always errors is worse than
    an absent one.
    """

    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username='root2', email='root2@wpi.edu', password='x')
        self.request = type('R', (), {'user': self.user})()
        self.admin = site._registry[SpendCategory]
        self.txn = WorkdayTransaction.objects.create(
            operational_transaction='OT-A1', accounting_date=datetime.date(2025, 9, 15),
            net_amount=Decimal('-40.00'))

    def test_an_unused_category_may_be_deleted(self):
        spare = SpendCategory.objects.create(name='Rigging Hardware', slug='rigging')
        self.assertTrue(self.admin.has_delete_permission(self.request, spare))

    def test_a_category_in_use_may_not_be_deleted(self):
        ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-40.00'),
            effective_date=self.txn.accounting_date, fund_source=fund('sga_budget'),
            lnl_spend_category=category('consumables'))
        self.assertFalse(self.admin.has_delete_permission(self.request, category('consumables')))

    def test_the_changelist_counts_what_is_filed_under_each_row(self):
        """ The number that tells a Treasurer whether retiring a row is safe. """
        ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-40.00'),
            effective_date=self.txn.accounting_date, fund_source=fund('sga_budget'),
            lnl_spend_category=category('consumables'))
        self.assertEqual(self.admin.in_use(category('consumables')), 1)
        self.assertEqual(self.admin.in_use(category('repairs')), 0)

    def test_the_delete_guard_holds_for_funds_as_well(self):
        """ ``usage_related_name`` is what makes one base class serve them all. """
        fund_admin = site._registry[type(fund('sga_budget'))]
        self.assertIsInstance(fund_admin, VocabularyAdmin)
        ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-40.00'),
            effective_date=self.txn.accounting_date, fund_source=fund('sga_budget'),
            lnl_spend_category=category('consumables'))
        self.assertFalse(fund_admin.has_delete_permission(self.request, fund('sga_budget')))

    def test_a_fund_a_source_of_income_credits_may_not_be_deleted(self):
        credited, spare = (FundSource.objects.create(name=name, slug=name) for name in ('credited', 'spare'))
        RevenueSource.objects.create(name='Example', slug='example', credits_fund=credited)
        fund_admin = site._registry[FundSource]
        self.assertFalse(fund_admin.has_delete_permission(self.request, credited))
        self.assertTrue(fund_admin.has_delete_permission(self.request, spare))

    def test_the_color_swatch_renders_the_stored_color(self):
        html = self.admin.swatch(category('consumables'))
        self.assertIn(category('consumables').color, html)

    def test_the_rule_count_is_shown_against_each_category(self):
        SuggestionRule.objects.create(
            match_field='memo', match_mode='word', pattern='gaff',
            spend_category=category('consumables'))
        self.assertGreaterEqual(self.admin.rule_count(category('consumables')), 1)

    def test_the_pass_through_flag_is_editable_here(self):
        """
        It decides which category "Incurred for event" files into and what the
        queue's *Which event?* tag watches for. It used to be settable only by a
        data migration, out of reach of the person who decides it.
        """
        self.assertIn('is_event_passthrough', self.admin.fields)
        self.client.force_login(self.user)
        url = reverse('admin:finance_spendcategory_change', args=[category('event_other').pk])
        self.assertContains(self.client.get(url), 'name="is_event_passthrough"')


class BankTruthAdminTests(TestCase):
    """
    The imported Workday rows are immutable, and the admin is the likeliest
    place for someone to try to "just fix one".
    """

    def setUp(self):
        self.admin = site._registry[WorkdayTransaction]
        self.user = get_user_model().objects.create_superuser(
            username='root3', email='root3@wpi.edu', password='x')
        self.request = type('R', (), {'user': self.user})()
        self.txn = WorkdayTransaction.objects.create(
            operational_transaction='OT-A2', accounting_date=datetime.date(2025, 9, 15),
            net_amount=Decimal('-40.00'),
            worktags_json={'student_organization': '315-AG'})

    def test_rows_cannot_be_added_by_hand(self):
        """ They arrive only through the importer, which assigns their identity. """
        self.assertFalse(self.admin.has_add_permission(self.request))

    def test_rows_cannot_be_changed(self):
        self.assertFalse(self.admin.has_change_permission(self.request, self.txn))

    def test_rows_cannot_be_deleted(self):
        self.assertFalse(self.admin.has_delete_permission(self.request, self.txn))

    def test_every_field_is_read_only(self):
        names = {f.name for f in WorkdayTransaction._meta.fields}
        self.assertEqual(set(self.admin.readonly_fields), names)

    def test_the_default_partition_is_shown(self):
        self.assertTrue(self.admin.defaults_to_projection(self.txn))


class SuggestionRuleAdminTests(TestCase):
    """ The column that tells a rule that fills a box from one that offers a chip. """

    def setUp(self):
        self.admin = site._registry[SuggestionRule]

    def test_an_exact_code_match_fills_the_form_in(self):
        rule = SuggestionRule.objects.create(
            match_field='spend_category', match_mode='exact', pattern='Supplies',
            spend_category=category('consumables'))
        self.assertTrue(self.admin.fills_in(rule))

    def test_a_word_spotted_in_prose_only_offers_itself(self):
        rule = SuggestionRule.objects.create(
            match_field='memo', match_mode='word', pattern='gaff',
            spend_category=category('consumables'))
        self.assertFalse(self.admin.fills_in(rule))


class PartitionCodeAdminTests(TestCase):
    def test_the_side_is_spelled_out_rather_than_shown_as_a_boolean(self):
        """ "Projection" reads; ``True`` does not say which side it means. """
        admin = site._registry[PartitionCode]
        projection = PartitionCode.objects.get(code='315-AG')
        events = PartitionCode.objects.get(code='226-AG')
        self.assertEqual(admin.partition(projection), 'Projection')
        self.assertEqual(admin.partition(events), 'Event Production')


class FinanceSettingsAdminTests(TestCase):
    """ One row, so the admin neither adds a second nor deletes the only one. """

    def setUp(self):
        self.admin = site._registry[FinanceSettings]
        self.user = get_user_model().objects.create_superuser(
            username='root4', email='root4@wpi.edu', password='x')
        self.request = type('R', (), {'user': self.user})()
        self.client.force_login(self.user)

    def test_a_second_row_cannot_be_added(self):
        FinanceSettings.load()
        self.assertFalse(self.admin.has_add_permission(self.request))

    def test_the_only_row_cannot_be_deleted(self):
        self.assertFalse(self.admin.has_delete_permission(self.request, FinanceSettings.load()))

    def test_the_changelist_goes_straight_to_the_settings(self):
        """ A one-row changelist is a list with one link on it; skip the step. """
        response = self.client.get(reverse('admin:finance_financesettings_changelist'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('financesettings', response['Location'])


class RuleOverrideAdminTests(TestCase):

    def test_overrides_are_read_only(self):
        request = type('R', (), {'user': get_user_model().objects.create_superuser(
            username='root9', email='root9@example.com', password='x')})()
        admin = site._registry[RuleOverride]
        self.assertFalse(admin.has_add_permission(request) or admin.has_change_permission(request)
                         or admin.has_delete_permission(request))


class ColumnAliasAdminTests(TestCase):
    """
    The canonical side is chosen from the importer's own names, so a Treasurer
    teaching it a renamed Workday column cannot point it at nothing.
    """

    def setUp(self):
        self.admin = ColumnAliasAdmin(ColumnAlias, site)
        self.user = get_user_model().objects.create_superuser(
            username='root5', email='root5@wpi.edu', password='x')
        self.request = type('R', (), {'user': self.user})()

    def test_the_canonical_field_offers_only_columns_the_importer_reads(self):
        field = self.admin.formfield_for_dbfield(
            ColumnAlias._meta.get_field('canonical'), self.request)
        offered = {value for value, label in field.choices if value}
        self.assertEqual(offered, set(COLUMN_ALIASES))

    def test_the_choices_are_shown_with_readable_labels(self):
        field = self.admin.formfield_for_dbfield(
            ColumnAlias._meta.get_field('canonical'), self.request)
        labels = dict(field.choices)
        self.assertEqual(labels['credit_minus_debit'], 'Credit Minus Debit')

    def test_other_fields_are_left_alone(self):
        field = self.admin.formfield_for_dbfield(
            ColumnAlias._meta.get_field('alias'), self.request)
        self.assertFalse(hasattr(field, 'choices') and field.choices)


class ServiceColorAdminTests(TestCase):
    def test_the_swatch_shows_the_configured_color(self):
        from events.tests.generators import CategoryFactory
        color = ServiceColor.objects.create(category=CategoryFactory(), color='#4E79A7')
        self.assertIn('#4E79A7', site._registry[ServiceColor].swatch(color))


class AdminTestCase(TestCase):
    """ A superuser and an officer who may use the admin for everything of finance's. """

    def setUp(self):
        self.root = get_user_model().objects.create_superuser(username='root8', email='root8@example.com', password='x')
        self.officer = get_user_model().objects.create_user(username='officer', email='o@example.com', password='x',
                                                            is_staff=True)
        self.officer.user_permissions.set(Permission.objects.filter(
            content_type__app_label='finance', codename__regex='^(add|change|delete|view)_'))
        self.client.force_login(self.root)
        self.addCleanup(reset_finance_cache)

    def post(self, row, **values):
        """ Save a row's page with ``values`` changed, as the browser sends it. Gives what the next page says. """
        url = reverse('admin:%s_%s_change' % (row._meta.app_label, row._meta.model_name), args=[row.pk])
        page = self.client.get(url)
        data = {}
        for form in [page.context['adminform'].form] + [
                inline.formset.management_form for inline in page.context['inline_admin_formsets']]:
            for box in form:
                value = box.field.prepare_value(box.value())
                if isinstance(value, bool):
                    value = 'on' if value else None
                if value not in (None, ''):
                    data[box.html_name] = value
                    if box.field.show_hidden_initial:
                        data[box.html_initial_name] = value
        answer = self.client.post(url, {**data, **values}, follow=True)
        self.assertEqual(answer.redirect_chain[0][1], 302, answer.context.get('errors'))
        return ' '.join(map(str, answer.context['messages']))


class BillsAreReadHereTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.event = Event2019Factory.create(event_name='Paper Lantern Night')
        self.bill = Billing.objects.create(event=self.event, amount=100, date_billed=datetime.date(2027, 1, 1))
        self.multi = MultiBilling.objects.create(name='Lanterns', amount=200, date_billed=datetime.date(2027, 1, 1),
                                                 org=OrgFactory.create())
        self.multi.events.add(self.event)
        self.charge = MultiBillingCharge.objects.create(multibilling=self.multi, kind=MultiBillingCharge.ONE_OFF,
                                                        description='String', quantity=1, unit_price=20)
        self.transfer = FundTransfer.objects.create(
            account=PartitionCode.objects.get(code='226-AG'), date=datetime.date(2025, 9, 1), amount=10,
            from_fund=fund('legacy'), to_fund=fund('sga_budget'), description='Kites')

    def test_only_a_superuser_changes_one(self):
        self.officer.user_permissions.add(*Permission.objects.filter(
            content_type__app_label='events', codename__in=['view_hidden_event', 'event_view_sensitive', 'view_event_billing']))
        self.client.force_login(self.officer)
        for row, link in ((self.bill, reverse('events:detail', args=[self.event.pk]) + '#billing'),
                          (self.multi, reverse('finance:multibill-detail', args=[self.multi.pk])),
                          (self.transfer, reverse('finance:balances') + '?fy=2026')):
            at = 'admin:finance_%s_' % row._meta.model_name
            with self.subTest(row=row):
                page = self.client.get(reverse(at + 'change', args=[row.pk]))
                self.assertContains(page, 'href="%s"' % link)
                self.assertNotContains(page, 'name="_save"')
                for url in (reverse(at + 'change', args=[row.pk]), reverse(at + 'delete', args=[row.pk]),
                            reverse(at + 'add')):
                    self.assertEqual(self.client.post(url, {'post': 'yes'}).status_code, 403)
                self.assertTrue(type(row).objects.filter(pk=row.pk).exists())
                self.client.force_login(self.root)
                self.assertContains(self.client.get(reverse(at + 'change', args=[row.pk])), 'name="_save"')
                self.client.force_login(self.officer)

    def test_changing_a_sent_bill_says_the_client_has_the_old_one(self):
        self.assertNotIn('already', self.post(self.bill, amount='110'))
        for name, word, amount in (('sent_on', 'sent', '120'), ('date_paid', 'paid', '130')):
            Billing.objects.filter(pk=self.bill.pk).update(**{name: datetime.date(2027, 1, 2)})
            self.assertIn('had been %s already' % word, self.post(self.bill, amount=amount))

    def test_a_multi_bills_charges_are_only_shown(self):
        self.post(self.multi, **{'charges-0-id': self.charge.pk, 'charges-0-unit_price': '900'})
        self.charge.refresh_from_db()
        self.assertEqual(self.charge.unit_price, 20)

    def test_an_events_bill_links_to_where_it_is_changed(self):
        page = self.client.get(reverse('admin:events_event2019_change', args=[self.event.pk]))
        self.assertContains(page, 'href="%s#billing"' % reverse('events:detail', args=[self.event.pk]))


class NothingChangesQuietlyTests(AdminTestCase):
    """ The admin can move a closed year's figures or a balance, and says so when it does. """

    def setUp(self):
        super().setUp()
        FiscalYearClose.objects.create(fiscal_year=2026)
        self.account = PartitionCode.objects.get(code='226-AG')

    def entry(self, day):
        return ParsedTransaction.objects.create(amount=-10, effective_date=day, fund_source=fund('legacy'),
                                                lnl_spend_category=category('consumables'), description='Kites')

    def test_a_closed_years_records(self):
        closed, still_open = datetime.date(2025, 9, 1), datetime.date(2026, 9, 1)
        balance = BalanceCheckpoint.objects.create(account=self.account, as_of=closed, balance=10)
        self.assertIn('FY26 is closed', self.post(balance, balance='20'))
        self.assertIn('FY26 is closed', self.post(self.entry(closed), amount='-12'))
        self.assertNotIn('is closed', self.post(self.entry(still_open), amount='-12'))
        # Moved out of the closed year counts as well.
        self.assertIn('FY26 is closed', self.post(self.entry(closed), effective_date='2026-09-01'))
        self.assertNotIn('is closed', self.post(self.entry(closed)))  # nothing changed

    def test_deleting_in_a_closed_year(self):
        for ticked in (False, True):
            entry = self.entry(datetime.date(2025, 9, 1))
            url = reverse('admin:finance_parsedtransaction_' + ('changelist' if ticked else 'delete'),
                          args=[] if ticked else [entry.pk])
            page = self.client.post(url, {'post': 'yes', 'action': 'delete_selected', '_selected_action': [entry.pk]},
                                    follow=True)
            self.assertContains(page, 'FY26 is closed')
            self.assertFalse(ParsedTransaction.objects.filter(pk=entry.pk).exists())

    def test_the_delete_page_of_an_entry_says_what_its_own_page_does_too(self):
        url = reverse('admin:finance_parsedtransaction_delete', args=[self.entry(datetime.date(2026, 9, 1)).pk])
        self.assertContains(self.client.get(url), 'puts its money back on its encumbrance')

    def test_settings_that_move_every_year(self):
        self.assertIn('Check Balances', self.post(fund('legacy'), behaviour='returns'))
        self.assertIn('Check Balances', self.post(self.account, worktag='cost_center'))
        self.assertIn('Check Balances', self.post(FinanceSettings.load(), fiscal_year_start_month='8'))
        self.assertNotIn('Check Balances', self.post(fund('sga_budget'), description='Ours for the year'))

    def test_an_officer_sets_all_but_the_month_the_year_starts(self):
        self.client.force_login(self.officer)
        self.post(FinanceSettings.load(), fiscal_year_start_month='3', encumbrance_close_percent='30')
        settings = FinanceSettings.objects.get()
        self.assertEqual((settings.fiscal_year_start_month, settings.encumbrance_close_percent), (7, 30))

    def test_an_account_a_fund_is_held_in_is_not_deleted(self):
        admin = site._registry[PartitionCode]
        request = self.client.get(reverse('admin:finance_partitioncode_changelist')).wsgi_request
        self.assertFalse(admin.has_delete_permission(request, self.account))
        self.assertTrue(admin.has_delete_permission(request, PartitionCode.objects.create(code='999-AG')))

    def test_a_closed_year_is_only_read_and_a_superuser_reopens_it(self):
        close = FiscalYearClose.objects.get()
        url = reverse('admin:finance_fiscalyearclose_change', args=[close.pk])
        self.assertNotContains(self.client.get(url), 'name="_save"')
        self.assertContains(self.client.get(reverse('admin:finance_fiscalyearclose_delete', args=[close.pk])),
                            'This reopens the year')
        self.client.force_login(self.officer)
        self.assertEqual(self.client.post(reverse('admin:finance_fiscalyearclose_delete', args=[close.pk]),
                                          {'post': 'yes'}).status_code, 403)

    def test_the_projection_notice_names_the_accounts_that_are_guarded(self):
        self.assertEqual(guarded_accounts(), '315-AG')
        PartitionCode.objects.create(code='999-AG', is_projection=True, crossing_requires_reason=True)
        self.assertEqual(guarded_accounts(), '315-AG or 999-AG')
