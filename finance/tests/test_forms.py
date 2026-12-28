"""Field-level rules, the direction split, and what each form offers (finance.forms)."""
import datetime
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.forms.renderers import DjangoTemplates, TemplatesSetting
from django.test import TestCase

from events.tests.generators import Event2019Factory
from finance.forms import (QUICK_SELECTS, AllocationForm, EncumbranceForm, EncumbranceLineForm,
                           EncumbranceLineFormSet, FRLineItemForm, ProjectTagForm, ReconcileForm, SplitFormSet,
                           SplitLineForm)
from finance.models import (DrawsOn, Encumbrance, FRLineItem, FundingRequest, FundSource, ParsedTransaction,
                            ProjectTag, SpendCategory, SuggestionRule, WorkdayTransaction,
                            fund_source_for_workday_fund, reset_finance_cache)
from finance.suggestions import suggest_spend_category, unmapped_spend_categories
from finance.tests.util import category, fund


def bank(op='OT-F1', amount='-500.00', org='226-AG Lens & Light Club',
         line_memo='Gaff tape order', worktags=None):
    tags = {'ledger_account': '71100:Supplies', 'spend_category': 'Supplies'}
    if org:
        tags['student_organization'] = org
    if line_memo:
        tags['journal_line_memo'] = line_memo
    # Passed in at creation rather than assigned afterwards: a saved
    # WorkdayTransaction is immutable, which is the point of the class.
    tags.update(worktags or {})
    worktags = tags
    return WorkdayTransaction.objects.create(
        operational_transaction=op, accounting_date=datetime.date(2025, 9, 15),
        net_amount=Decimal(amount), supplier='B&H Photo',
        memo='%s — September purchases' % line_memo if line_memo else '',
        worktags_json=worktags)


class FundSourceChoiceTests(TestCase):
    def test_only_the_active_rows_are_offered(self):
        form = ReconcileForm(parent_transaction=bank(), prefix='t')
        labels = [str(label) for value, label in form.fields['fund_source'].choices if value]
        self.assertEqual(labels, ['SGA Funding Request', 'SGA Budget', 'Legacy',
                                  'SGA Mandatory Transfer'])

    def test_seeded_rows(self):
        self.assertEqual([f.name for f in FundSource.objects.active()],
                         ['SGA Funding Request', 'SGA Budget', 'Legacy',
                          'SGA Mandatory Transfer'])

    def test_retiring_a_row_removes_it_from_the_form(self):
        """ Why it is a table: changing the list needs no deploy. """
        FundSource.objects.filter(slug='legacy').update(is_active=False)
        form = ReconcileForm(parent_transaction=bank(op='OT-RETIRE'), prefix='t')
        labels = [str(label) for value, label in form.fields['fund_source'].choices if value]
        self.assertNotIn('Legacy', labels)

    def test_a_new_row_appears_without_a_deploy(self):
        FundSource.objects.create(name='Departmental Transfer', slug='dept_transfer',
                                  sort_order=9)
        form = ReconcileForm(parent_transaction=bank(op='OT-NEW'), prefix='t')
        labels = [str(label) for value, label in form.fields['fund_source'].choices if value]
        self.assertIn('Departmental Transfer', labels)


class SpendCategoryChoiceTests(TestCase):
    def test_seed_matches_the_requested_list(self):
        """
        The thirteen categories LNL asked for, in the order asked for.

        This is LNL's chart of spending rather than WPI's, and the two do not
        line up: several rows here gather together things Workday keeps apart,
        because a club's year is not worth cutting into eighteen slices.
        """
        self.assertEqual([c.name for c in SpendCategory.objects.active()], [
            'Equipment - Capital', 'Equipment - Non Capital', 'Maintenance and Repair',
            'Consumables', 'Food', 'Software and Subscriptions',
            'Films Expenses', 'Merch', 'Club Operations',
            'Safety and Inspections', 'Adjustments', 'Event - Sub-Rental',
            'Event - Other'])

    def test_exactly_one_category_is_the_event_pass_through(self):
        """
        Two of the thirteen are event costs; only one can be the automatic one.

        Sub-Rental is it, because that is what a cost billed straight to a show
        nearly always is: gear hired in for the night. 'Event - Other' is for
        the rarer pass-through and stays a deliberate choice.
        """
        flagged = SpendCategory.objects.filter(is_event_passthrough=True)
        self.assertEqual([c.name for c in flagged], ['Event - Sub-Rental'])

    def test_every_category_carries_a_chart_color(self):
        for c in SpendCategory.objects.all():
            self.assertRegex(c.color, r'^#[0-9A-Fa-f]{6}$', c.name)

    def test_a_category_can_be_added_from_data_alone(self):
        SpendCategory.objects.create(name='Rigging Hardware', slug='rigging',
                                     color='#123456', sort_order=99)
        self.assertIn('Rigging Hardware',
                      [c.name for c in SpendCategory.objects.active()])


class RequiredFieldTests(TestCase):
    """
    What each direction has to name. The fund is asked of both: money comes
    out of one and goes into one. The spend category stays expense-only.
    """

    def test_reconcile_requires_a_fund_on_expenses(self):
        txn = bank(op='OT-R1', amount='-500.00')
        form = ReconcileForm(data={}, parent_transaction=txn, prefix='t')
        self.assertFalse(form.is_valid())
        self.assertIn('fund_source', form.errors)

    def test_reconcile_asks_revenue_which_fund_it_goes_into(self):
        txn = bank(op='OT-R2', amount='500.00')
        form = ReconcileForm(parent_transaction=txn, prefix='t')
        self.assertTrue(form.fields['fund_source'].required)
        self.assertEqual(form.fields['fund_source'].label, "Into fund")
        # The spend category is still not even rendered for revenue.
        self.assertNotIn('lnl_spend_category', form.fields)

    def test_entry_page_requires_the_routing(self):
        """
        Where the money came from and what it was for are structural: reports
        group by them, so a blank makes the line uncountable.
        """
        txn = bank(op='OT-R3')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=txn.net_amount, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), effective_date=txn.accounting_date)
        form = AllocationForm(instance=entry, parent_transaction=txn)
        for name in ('fund_source', 'lnl_spend_category'):
            self.assertTrue(form.fields[name].required, '%s should be required' % name)

    def test_entry_page_does_not_demand_paperwork(self):
        """
        The audit explanation and the receipt are asked for, not insisted on.

        Requiring them made this page unusable for its commonest job: fixing a
        spend category chosen wrong three weeks ago meant first producing a
        receipt for somebody else's purchase. A line missing its paperwork is
        one to chase, not one to lock.
        """
        txn = bank(op='OT-R4')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=txn.net_amount, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), effective_date=txn.accounting_date)
        form = AllocationForm(instance=entry, parent_transaction=txn)
        self.assertFalse(form.fields['audit_explanation'].required)
        self.assertFalse(form.fields['receipt_file'].required)

    def test_entry_page_saves_an_expense_with_neither(self):
        txn = bank(op='OT-R4b')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=txn.net_amount, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), effective_date=txn.accounting_date)
        form = AllocationForm(data={
            'amount': '-500.00', 'effective_date': '2025-09-15', 'description': 'Gaff tape',
            'fund_source': fund('legacy').pk,
            'lnl_spend_category': category('consumables').pk,
        }, instance=entry, parent_transaction=txn)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.audit_explanation, '')
        self.assertFalse(saved.receipt_file)

    def test_entry_page_accepts_a_complete_expense(self):
        txn = bank(op='OT-R5')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=txn.net_amount, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), effective_date=txn.accounting_date)
        form = AllocationForm(
            data={
                'amount': '-500.00', 'effective_date': '2025-09-15', 'description': 'Gaff tape',
                'fund_source': fund('legacy').pk,
                'lnl_spend_category': category('consumables').pk,
                'audit_explanation': 'Restocking the shop.',
            },
            files={'receipt_file': SimpleUploadedFile('receipt.pdf', b'%PDF-1.4 fake',
                                                      content_type='application/pdf')},
            instance=entry, parent_transaction=txn)
        self.assertTrue(form.is_valid(), form.errors)

    def test_an_existing_receipt_satisfies_the_requirement(self):
        """ Editing an entry that already has proof must not demand a re-upload. """
        txn = bank(op='OT-R6')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=txn.net_amount, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), effective_date=txn.accounting_date,
            audit_explanation='Restocking.',
            receipt_file=SimpleUploadedFile('old.pdf', b'%PDF-1.4 old',
                                            content_type='application/pdf'))
        form = AllocationForm(data={
            'amount': '-500.00', 'effective_date': '2025-09-15', 'description': 'Gaff tape',
            'fund_source': fund('legacy').pk,
            'lnl_spend_category': category('consumables').pk,
            'audit_explanation': 'Restocking.',
        }, instance=entry, parent_transaction=txn)
        self.assertTrue(form.is_valid(), form.errors)

    def test_encumbrance_needs_routing_but_not_a_receipt(self):
        line = EncumbranceLineForm()
        self.assertTrue(line.fields['fund_source'].required)
        self.assertTrue(line.fields['lnl_spend_category'].required)
        self.assertFalse(EncumbranceForm().fields['receipt_file'].required)

    def test_an_encumbrance_asks_for_one_description_only(self):
        """ "What is this for?" was the description typed twice; it is gone. """
        self.assertTrue(EncumbranceForm().fields['description'].required)
        line = EncumbranceLineForm()
        self.assertNotIn('audit_explanation', line.fields)
        self.assertFalse(line.fields['description'].required)


class DescriptionSeedTests(TestCase):
    def test_new_slice_is_prefilled_from_the_journal_line_memo(self):
        """ Forms that render Description pre-fill it; the queue sets it on save. """
        txn = bank(op='OT-D1', line_memo='NEL26 fixture order')
        form = AllocationForm(parent_transaction=txn)
        self.assertEqual(form.initial.get('description'), 'NEL26 fixture order')

    def test_reconcile_saves_the_journal_line_memo_as_the_description(self):
        txn = bank(op='OT-D2', line_memo='NEL26 fixture order')
        form = ReconcileForm(data={'t-fund_source': fund('legacy').pk}, prefix='t',
                             parent_transaction=txn)
        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        self.assertEqual(entry.description, 'NEL26 fixture order')

    def test_an_existing_slice_is_never_overwritten(self):
        txn = bank(op='OT-D3', line_memo='NEL26 fixture order')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=txn.net_amount, fund_source=fund('legacy'),
            description='Hand-written label', effective_date=txn.accounting_date)
        form = AllocationForm(instance=entry, parent_transaction=txn)
        self.assertNotEqual(form.initial.get('description'), 'NEL26 fixture order')


class ProjectDropdownIndentationTests(TestCase):
    def setUp(self):
        self.parent = ProjectTag.objects.create(name='New Equipment List 2026')
        self.child = ProjectTag.objects.create(name='D60 Lustr Fixtures',
                                               parent=self.parent)

    def _labels(self, field):
        return [str(label) for value, label in field.choices if value]

    def test_every_project_selector_is_indented(self):
        txn = bank(op='OT-P1')
        forms_to_check = [
            ('ReconcileForm', ReconcileForm(parent_transaction=txn, prefix='t'), 'project_tag'),
            ('EncumbranceLineForm', EncumbranceLineForm(), 'project_tag'),
            ('ProjectTagForm.parent', ProjectTagForm(), 'parent'),
        ]
        for name, form, field_name in forms_to_check:
            labels = self._labels(form.fields[field_name])
            self.assertIn('New Equipment List 2026', labels, name)
            nested = [label for label in labels if '└' in label]
            self.assertEqual(len(nested), 1, '%s should nest exactly one child' % name)
            self.assertTrue(nested[0].startswith(' '), '%s: %r' % (name, nested[0]))

    def test_children_follow_their_parent_in_tree_order(self):
        labels = self._labels(ReconcileForm(parent_transaction=bank(op='OT-P2'),
                                            prefix='t').fields['project_tag'])
        self.assertLess(labels.index('New Equipment List 2026'),
                        [i for i, l in enumerate(labels) if '└' in l][0])

    def test_bulk_action_project_picker_is_indented(self):
        from finance.forms import BulkActionForm
        labels = self._labels(BulkActionForm().fields['project_tag'])
        self.assertTrue(any('└' in label for label in labels))


class FundingRequestLineDropdownTests(TestCase):
    """
    Every FR line picker lists each request's lines indented under it, the way
    a project picker nests a sub-project, and has the request box beside it,
    so a line is picked the same way on every page.
    """

    def setUp(self):
        # Sept 2025 is FY26.
        self.txn = bank(op='OT-LD1', amount='-250.00')
        self.films = FundingRequest.objects.create(name='A Term Films', reference='F.26.6',
                                                   fiscal_year=2026)
        self.rights = FRLineItem.objects.create(funding_request=self.films, name='Film Rights',
                                                amount_awarded=Decimal('5000.00'), sort_order=0)
        self.posters = FRLineItem.objects.create(funding_request=self.films, name='Posters',
                                                 amount_awarded=Decimal('120.00'), sort_order=1)
        self.speakers = FundingRequest.objects.create(name='Speakers', reference='A.26.16',
                                                      fiscal_year=2026)
        self.mains = FRLineItem.objects.create(funding_request=self.speakers, name='Mains',
                                               amount_awarded=Decimal('900.00'))

    def _entry(self, line):
        return ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=self.txn.net_amount,
            effective_date=self.txn.accounting_date, fund_source=fund('sga_fr'),
            lnl_spend_category=category('equipment_noncapital'), fr_line_target=line)

    def _forms(self):
        from finance.forms import BulkReconcileForm
        return [
            ('ReconcileForm', ReconcileForm(parent_transaction=self.txn, prefix='t')),
            ('AllocationForm', AllocationForm(instance=self._entry(self.mains),
                                              parent_transaction=self.txn)),
            # Logged today, which is not FY26, so the other years are asked for.
            ('EncumbranceLineForm', EncumbranceLineForm(initial={'allow_cross_year_fr': True})),
            ('SplitLineForm', SplitLineForm(parent_transaction=self.txn, prefix='s')),
            ('BulkReconcileForm', BulkReconcileForm()),
        ]

    @staticmethod
    def _groups(field):
        return [(group, [str(label) for value, label in choices])
                for group, choices in field.choices if group]

    def test_every_line_picker_nests_the_lines_under_their_request(self):
        # The entry the entry page edits has spent $250 of Mains.
        for name, form in self._forms():
            self.assertEqual(self._groups(form.fields['fr_line_target']), [
                ('FY26 · A.26.16 Speakers', ['\xa0' * 4 + '└ Mains · $650.00 left']),
                ('FY26 · F.26.6 A Term Films', ['\xa0' * 4 + '└ Film Rights · $5,000.00 left',
                                                '\xa0' * 4 + '└ Posters · $120.00 left']),
            ], name)

    def test_the_requests_render_as_headings_that_cannot_be_picked(self):
        rendered = str(ReconcileForm(parent_transaction=self.txn, prefix='t')['fr_line_target'])
        self.assertIn('<optgroup label="FY26 · F.26.6 A Term Films">', rendered)
        self.assertNotIn('>FY26 · F.26.6 A Term Films</option>', rendered)

    def test_a_line_is_indented_exactly_as_a_sub_project_is(self):
        parent = ProjectTag.objects.create(name='New Equipment List 2026')
        child = ProjectTag.objects.create(name='D60 Lustrs', parent=parent)
        child = ProjectTag.objects.get(pk=child.pk)
        indent = '\xa0' * 4 + '└ '
        self.assertTrue(child.indented_label.startswith(indent))
        self.assertTrue(self.mains.nested_label.startswith(indent))

    def test_every_line_picker_has_the_request_box_beside_it(self):
        for name, form in self._forms():
            self.assertIn('fr_request', form.fields, name)
            self.assertEqual(list(form.fields['fr_request'].queryset),
                             [self.speakers, self.films], name)

    def test_the_request_box_reads_as_the_headings_do(self):
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        labels = [str(label) for value, label in form.fields['fr_request'].choices if value]
        self.assertEqual(labels, [group for group, _ in self._groups(form.fields['fr_line_target'])])

    def test_a_saved_entry_opens_on_the_request_of_its_line(self):
        form = AllocationForm(instance=self._entry(self.posters), parent_transaction=self.txn)
        self.assertEqual(form.initial['fr_request'], self.films.pk)

    def test_the_request_box_the_line_and_the_tick_box_sit_together(self):
        """ The entry and encumbrance pages render their fields in this order. """
        for form in (AllocationForm(instance=self._entry(self.mains), parent_transaction=self.txn),
                     EncumbranceLineForm()):
            names = list(form.fields)
            at = names.index('fr_request')
            self.assertEqual(names[at:at + 3],
                             ['fr_request', 'fr_line_target', 'allow_cross_year_fr'])

    def test_money_coming_in_has_no_request_box_on_any_form(self):
        credit = bank(op='OT-LD2', amount='42.00')
        self.assertNotIn('fr_request', SplitLineForm(parent_transaction=credit, prefix='s').fields)

    def test_the_bulk_bar_refuses_a_line_from_another_request(self):
        from finance.forms import BulkReconcileForm
        form = BulkReconcileForm({'selected': str(self.txn.pk),
                                  'fund_source': str(fund('sga_fr').pk),
                                  'fr_request': str(self.speakers.pk),
                                  'fr_line_target': str(self.rights.pk)})
        self.assertFalse(form.is_valid())
        self.assertIn('F.26.6', str(form.errors['fr_line_target']))

    def test_the_bulk_bar_takes_a_line_with_its_own_request(self):
        from finance.forms import BulkReconcileForm
        form = BulkReconcileForm({'selected': str(self.txn.pk),
                                  'fund_source': str(fund('sga_fr').pk),
                                  'fr_request': str(self.films.pk),
                                  'fr_line_target': str(self.rights.pk)})
        self.assertTrue(form.is_valid(), form.errors)


class FundingRequestLineTests(TestCase):
    """ Line items carry a description and are not capped at three. """

    def _post(self, rows, fr=None):
        from finance.forms import FRLineItemFormSet
        data = {
            'line_items-TOTAL_FORMS': str(len(rows)),
            'line_items-INITIAL_FORMS': str(fr.line_items.count() if fr else 0),
            'line_items-MIN_NUM_FORMS': '0',
            'line_items-MAX_NUM_FORMS': '1000',
        }
        for index, row in enumerate(rows):
            for key, value in row.items():
                data['line_items-%s-%s' % (index, key)] = value
        return FRLineItemFormSet(data, instance=fr)

    def test_description_is_on_the_form(self):
        self.assertIn('description', FRLineItemForm().fields)

    def test_a_line_with_spending_cannot_be_deleted(self):
        """ The spending is held to it by the database, which raised a server error. """
        from finance.models import FundingRequest
        fr = FundingRequest.objects.create(name='NEL26 Grant')
        line = FRLineItem.objects.create(funding_request=fr, name='Fixtures',
                                         amount_awarded=Decimal('1000.00'))
        ParsedTransaction.objects.create(
            parent_transaction=bank(op='OT-FRD1', amount='-100.00'), amount=Decimal('-100.00'),
            effective_date=datetime.date(2025, 9, 15), fund_source=fund('sga_fr'),
            lnl_spend_category=category('consumables'), fr_line_target=line)
        formset = self._post([{'id': str(line.pk), 'name': 'Fixtures',
                               'amount_awarded': '1000.00', 'DELETE': 'on'}], fr=fr)
        self.assertFalse(formset.is_valid())
        self.assertIn('Move them to another line first', str(formset.non_form_errors()))

    def test_a_line_with_no_spending_can_be_deleted(self):
        from finance.models import FundingRequest
        fr = FundingRequest.objects.create(name='NEL26 Grant')
        line = FRLineItem.objects.create(funding_request=fr, name='Fixtures',
                                         amount_awarded=Decimal('1000.00'))
        formset = self._post([{'id': str(line.pk), 'name': 'Fixtures',
                               'amount_awarded': '1000.00', 'DELETE': 'on'}], fr=fr)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()
        self.assertFalse(FRLineItem.objects.filter(pk=line.pk).exists())

    def test_description_is_optional(self):
        from finance.models import FundingRequest
        fr = FundingRequest.objects.create(name='NEL26 Grant')
        formset = self._post([{'name': 'Fixtures', 'amount_awarded': '1000.00'}], fr=fr)
        self.assertTrue(formset.is_valid(), formset.errors)

    def test_description_is_saved(self):
        from finance.models import FundingRequest
        fr = FundingRequest.objects.create(name='NEL26 Grant')
        formset = self._post([{
            'name': 'Fixtures', 'amount_awarded': '9000.00',
            'description': 'Eight D60 Lustr fixtures to replace the 2009 Source Fours.',
        }], fr=fr)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()
        line = fr.line_items.get()
        self.assertEqual(line.description,
                         'Eight D60 Lustr fixtures to replace the 2009 Source Fours.')

    def test_more_than_three_lines_can_be_submitted(self):
        """ The old form rendered three blanks; nothing should cap the count. """
        from finance.models import FundingRequest
        fr = FundingRequest.objects.create(name='Big Grant')
        rows = [{'name': 'Line %s' % n, 'amount_awarded': '100.00',
                 'description': 'Covers item %s' % n} for n in range(7)]
        formset = self._post(rows, fr=fr)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()
        self.assertEqual(fr.line_items.count(), 7)
        self.assertEqual(fr.total_awarded, Decimal('700.00'))

    def test_blank_rows_are_ignored(self):
        from finance.models import FundingRequest
        fr = FundingRequest.objects.create(name='Sparse Grant')
        formset = self._post([
            {'name': 'Real line', 'amount_awarded': '50.00'},
            {'name': '', 'amount_awarded': ''},
            {'name': '', 'amount_awarded': ''},
        ], fr=fr)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()
        self.assertEqual(fr.line_items.count(), 1)

    def test_order_is_assigned_from_row_position(self):
        """ Nobody should have to hand-number lines to save them. """
        from finance.models import FundingRequest
        fr = FundingRequest.objects.create(name='Ordered Grant')
        formset = self._post([
            {'name': 'First', 'amount_awarded': '10.00'},
            {'name': 'Second', 'amount_awarded': '20.00'},
            {'name': 'Third', 'amount_awarded': '30.00'},
        ], fr=fr)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()
        self.assertEqual(
            [(line.name, line.sort_order) for line in fr.line_items.order_by('sort_order')],
            [('First', 0), ('Second', 1), ('Third', 2)])

    def test_an_explicit_order_is_respected(self):
        from finance.models import FundingRequest
        fr = FundingRequest.objects.create(name='Manual Order')
        formset = self._post([
            {'name': 'Last', 'amount_awarded': '10.00', 'sort_order': '9'},
            {'name': 'First', 'amount_awarded': '20.00', 'sort_order': '1'},
        ], fr=fr)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()
        self.assertEqual(
            [line.name for line in fr.line_items.order_by('sort_order')], ['First', 'Last'])


class FundAndFundingRequestPairingTests(TestCase):
    """
    A funding request line may only be named by a fund that draws on one, and
    only ever with the fund's own money. Getting that pairing wrong is silent:
    the request's burndown drifts and nothing on screen says so.
    """

    def setUp(self):
        self.txn = bank(op='OT-FR1', amount='-250.00')
        self.fr = FundingRequest.objects.create(name='NEL26 Grant', fiscal_year=2026)
        self.line = FRLineItem.objects.create(
            funding_request=self.fr, name='Fixtures', amount_awarded=Decimal('1000.00'))

    def _post(self, **overrides):
        data = {
            't-fund_source': str(fund('sga_fr').pk),
            't-lnl_spend_category': str(category('equipment_noncapital').pk),
            't-fr_line_target': str(self.line.pk),
            't-project_tag': '', 't-audit_explanation': '', 't-is_projection': '',
        }
        data.update({'t-%s' % k: v for k, v in overrides.items()})
        return ReconcileForm(data, parent_transaction=self.txn, prefix='t')

    def test_the_fr_fund_requires_a_line(self):
        form = self._post(fr_line_target='')
        self.assertFalse(form.is_valid())
        self.assertIn('normally names the funding request line',
                      str(form.errors['fr_line_target']))

    def test_another_fund_may_not_name_a_line(self):
        form = self._post(fund_source=str(fund('legacy').pk))
        self.assertFalse(form.is_valid())
        self.assertIn('only a fund that draws on funding requests can be charged to one',
                      str(form.errors['fr_line_target']))

    def test_the_pairing_is_accepted(self):
        self.assertTrue(self._post().is_valid())

    def test_the_rule_holds_at_the_model_too(self):
        """ Bulk actions and shell edits never see the form. """
        entry = ParsedTransaction(
            parent_transaction=self.txn, amount=self.txn.net_amount,
            effective_date=self.txn.accounting_date, fund_source=fund('legacy'),
            lnl_spend_category=category('equipment_noncapital'), fr_line_target=self.line)
        with self.assertRaises(ValidationError) as ctx:
            entry.full_clean()
        self.assertIn('fr_line_target', ctx.exception.error_dict)

    def test_a_projection_request_moves_the_entry_to_projection(self):
        """
        This used to be refused. It is how LNL actually funds Projection: the
        purchase leaves the main 226-AG account and SGA reimburses it, so the
        award decides the side rather than colliding with the account.
        """
        projection_fr = FundingRequest.objects.create(
            name='Film Grant', fiscal_year=2026, is_projection=True)
        line = FRLineItem.objects.create(funding_request=projection_fr, name='Prints',
                                         amount_awarded=Decimal('500.00'))
        form = self._post(fr_line_target=str(line.pk))
        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        self.assertTrue(entry.is_projection)
        self.assertTrue(entry.crosses_partition)

    def test_fund_options_are_tagged_for_the_browser(self):
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        rendered = str(form['fund_source'])
        self.assertIn('data-requires-fr="1"', rendered)
        # ...on exactly the two funds that need a line, each saying whose.
        self.assertEqual(rendered.count('data-requires-fr'), 2)
        self.assertIn('data-draws-on="request"', rendered)
        self.assertIn('data-draws-on="budget"', rendered)


class CrossFiscalYearTests(TestCase):
    """
    Charging one year's spending to another year's request is legal and
    occasionally right, but it corrupts two burndowns at once when it is not.
    """

    def setUp(self):
        # An FY26 bank line: Sept 2025 falls in FY26 (Jul 2025 - Jun 2026).
        self.txn = bank(op='OT-CY1', amount='-250.00')
        self.this_year = FRLineItem.objects.create(
            funding_request=FundingRequest.objects.create(name='FY26 Grant', fiscal_year=2026),
            name='Fixtures', amount_awarded=Decimal('1000.00'))
        self.last_year = FRLineItem.objects.create(
            funding_request=FundingRequest.objects.create(name='FY25 Grant', fiscal_year=2025),
            name='Cable', amount_awarded=Decimal('1000.00'))

    def _post(self, line, cross=False):
        data = {
            't-fund_source': str(fund('sga_fr').pk),
            't-lnl_spend_category': str(category('equipment_noncapital').pk),
            't-fr_line_target': str(line.pk),
            't-project_tag': '', 't-audit_explanation': '', 't-is_projection': '',
        }
        if cross:
            data['t-allow_cross_year_fr'] = 'on'
        return ReconcileForm(data, parent_transaction=self.txn, prefix='t')

    def test_only_this_years_requests_are_offered(self):
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        self.assertEqual(list(form.fields['fr_line_target'].queryset), [self.this_year])

    def test_the_offered_line_carries_the_year_and_the_balance(self):
        """ The year is on the request heading the line sits under. """
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        rendered = str(form['fr_line_target'])
        self.assertIn('<optgroup label="FY26 · FY26 Grant">', rendered)
        self.assertIn('$1,000.00 left', rendered)

    def test_same_year_needs_no_ceremony(self):
        self.assertTrue(self._post(self.this_year).is_valid())

    def test_another_year_is_refused_by_default(self):
        form = self._post(self.last_year)
        self.assertFalse(form.is_valid())
        self.assertIn('FY25 request', str(form.errors['fr_line_target']))

    def test_another_year_goes_through_when_asked_for(self):
        self.assertTrue(self._post(self.last_year, cross=True).is_valid())

    def test_ticking_the_box_widens_the_dropdown(self):
        form = ReconcileForm({'t-allow_cross_year_fr': 'on'},
                             parent_transaction=self.txn, prefix='t')
        self.assertIn(self.last_year, list(form.fields['fr_line_target'].queryset))

    def test_editing_a_deliberate_cross_year_entry_keeps_its_line(self):
        """ Re-opening such an entry must not quietly drop what it points at. """
        entry = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=self.txn.net_amount,
            effective_date=self.txn.accounting_date, fund_source=fund('sga_fr'),
            lnl_spend_category=category('equipment_noncapital'), fr_line_target=self.last_year)
        form = AllocationForm(instance=entry, parent_transaction=self.txn)
        self.assertIn(self.last_year, list(form.fields['fr_line_target'].queryset))
        self.assertTrue(form.initial.get('allow_cross_year_fr'))


class RefundGuardTests(TestCase):
    def setUp(self):
        self.txn = bank(op='OT-RF1', amount='-100.00')
        self.expense = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-100.00'),
            effective_date=datetime.date(2025, 9, 15), fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))

    def _credit(self, op, amount, day=1):
        return ParsedTransaction(
            parent_transaction=bank(op=op, amount=amount), amount=Decimal(amount),
            effective_date=datetime.date(2025, 10, day), refund_of=self.expense,
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))

    def test_a_refund_cannot_exceed_the_expense(self):
        with self.assertRaises(ValidationError) as ctx:
            self._credit('OT-RF2', '150.00').full_clean()
        self.assertIn('more than is left to refund', str(ctx.exception))

    def test_repeated_partial_refunds_cannot_overshoot_together(self):
        self._credit('OT-RF3', '60.00').save()
        with self.assertRaises(ValidationError):
            self._credit('OT-RF4', '60.00', day=2).full_clean()

    def test_a_refund_within_the_balance_is_fine(self):
        self._credit('OT-RF5', '40.00').full_clean()

    def _purchase(self, op, day):
        return ParsedTransaction.objects.create(
            parent_transaction=bank(op=op, amount='-80.00'), amount=Decimal('-80.00'),
            effective_date=day, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))

    def test_this_years_and_last_years_expenses_are_offered_as_targets(self):
        """ The credit for a June purchase often lands in July, in the next fiscal year. """
        june = self._purchase('OT-RF6', datetime.date(2025, 6, 20))
        older = self._purchase('OT-RF7', datetime.date(2024, 6, 20))
        credit = bank(op='OT-RF10', amount='20.00')
        offered = list(AllocationForm(parent_transaction=credit).fields['refund_of'].queryset)
        self.assertIn(self.expense, offered)
        self.assertIn(june, offered)
        self.assertNotIn(older, offered)

    def test_a_refund_of_the_whole_purchase_still_offers_it_when_edited(self):
        """ Credited in full by this refund, the purchase stays its option, so it can be saved again. """
        refund = self._credit('OT-RF8', '100.00')
        refund.save()
        form = AllocationForm(instance=refund, parent_transaction=refund.parent_transaction)
        self.assertIn(self.expense, list(form.fields['refund_of'].queryset))
        # Fully credited, it is not offered to any other credit.
        other = AllocationForm(parent_transaction=bank(op='OT-RF9', amount='20.00'))
        self.assertNotIn(self.expense, list(other.fields['refund_of'].queryset))


class EventLinkedExpenseTests(TestCase):
    """
    Sub-rentals: a cost hired for one show and passed straight through to it.
    linked_event used to be revenue-only, so there was nowhere to say that.
    """

    def setUp(self):
        self.event = Event2019Factory.create(event_name='Paper Lantern Semi Formal')
        self.txn = bank(op='Supplier Invoice: 26000006-SINV', amount='-2105.00',
                        line_memo='Equipment rental for Paper Lantern')

    def _form(self, **overrides):
        data = {
            't-fund_source': str(fund('legacy').pk),
            't-lnl_spend_category': '',
            't-fr_line_target': '', 't-project_tag': '',
            't-audit_explanation': '', 't-is_projection': '',
            't-linked_event': str(self.event.pk),
        }
        data.update({'t-%s' % k: v for k, v in overrides.items()})
        return ReconcileForm(data, parent_transaction=self.txn, prefix='t')

    def test_the_expense_form_offers_the_event(self):
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        self.assertIn('linked_event', form.fields)
        self.assertEqual(form.fields['linked_event'].label, "Incurred for event")

    def test_the_expense_form_still_refuses_non_event_revenue(self):
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        self.assertNotIn('non_event_revenue_type', form.fields)

    def test_an_expense_can_be_billed_to_an_event(self):
        form = self._form()
        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        self.assertEqual(entry.linked_event_id, self.event.pk)
        self.assertEqual(entry.amount, Decimal('-2105.00'))

    def test_the_spend_category_fills_itself_in(self):
        """
        The linked event already says what the money was for, so the category
        is not a question worth asking.
        """
        form = self._form()
        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        self.assertEqual(entry.lnl_spend_category.slug, 'event_subrental')

    def test_an_explicit_category_is_not_overwritten(self):
        form = self._form(lnl_spend_category=str(category('consumables').pk))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().lnl_spend_category, category('consumables'))

    def test_nothing_is_filled_in_without_an_event(self):
        """ The default is for pass-through costs only, not for expenses at large. """
        form = self._form(linked_event='')
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.save().lnl_spend_category)

    def test_the_entry_page_still_demands_a_category_without_an_event(self):
        """
        The Entry page is where an expense gets its auditable shape, so there
        the category is required, unless an event supplies it.
        """
        data = {
            'amount': '-2105.00', 'effective_date': '2025-09-15', 'description': 'Sub-rental',
            'fund_source': str(fund('legacy').pk), 'lnl_spend_category': '',
            'fr_line_target': '', 'project_tag': '', 'refund_of': '',
            'audit_explanation': 'Hired for the show', 'is_projection': '',
            'linked_event': '',
        }
        form = AllocationForm(data, parent_transaction=self.txn)
        self.assertFalse(form.is_valid())
        self.assertIn('lnl_spend_category', form.errors)

        form = AllocationForm(dict(data, linked_event=str(self.event.pk)),
                              parent_transaction=self.txn)
        self.assertNotIn('lnl_spend_category', form.errors)

    def test_the_category_is_found_by_flag_not_by_name(self):
        """ Renaming or retiring it in the admin must not break the fill-in. """
        from finance.models import reset_finance_cache
        SpendCategory.objects.filter(is_event_passthrough=True).update(
            name='Passed Through', is_event_passthrough=False)
        replacement = SpendCategory.objects.create(
            name='Show Costs', slug='show_costs', color='#123456', is_event_passthrough=True)
        reset_finance_cache()
        self.addCleanup(reset_finance_cache)

        form = self._form()
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().lnl_spend_category, replacement)

    def test_event_linked_expenses_stay_out_of_the_revenue_charts(self):
        """ A cost billed to an event is not income from it. """
        from finance.calculators import revenue_rows
        form = self._form()
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(revenue_rows(), [])


class FundingRequestFromMemoTests(TestCase):
    """
    Workday memos carry the SGA request they were approved under. That is the
    Treasurer's own reference, written at the time, so matching it is a lookup.
    """

    def setUp(self):
        self.fr = FundingRequest.objects.create(
            name='A Term Films', reference='F.26.6', fiscal_year=2026)
        self.line = FRLineItem.objects.create(
            funding_request=self.fr, name='Film Rights', amount_awarded=Decimal('5000.00'))

    def _txn(self, memo, op='OT-FRM'):
        return bank(op=op, amount='-1100.00', line_memo=memo)

    def test_the_reference_is_found_in_the_memo(self):
        from finance.suggestions import funding_request_references
        self.assertEqual(funding_request_references('Lantern Show Film Rights (F.26.6)'),
                         ['F.26.6'])
        self.assertEqual(funding_request_references('A.26.115 Club Jackets'), ['A.26.115'])
        self.assertEqual(funding_request_references('SGA FR F.25.33 was double paid'),
                         ['F.25.33'])

    def test_a_version_number_is_not_a_reference(self):
        from finance.suggestions import funding_request_references
        self.assertEqual(funding_request_references('Invoice 4.5.6'), [])
        self.assertEqual(funding_request_references('no reference here'), [])

    def test_the_request_is_matched(self):
        from finance.suggestions import suggest_funding_request
        found, line = suggest_funding_request(self._txn('Lantern Show Film Rights (F.26.6)'))
        self.assertEqual(found, self.fr)
        self.assertEqual(line, self.line)

    def test_the_line_is_only_offered_when_unambiguous(self):
        from finance.suggestions import suggest_funding_request
        FRLineItem.objects.create(funding_request=self.fr, name='Publicity',
                                  amount_awarded=Decimal('500.00'))
        found, line = suggest_funding_request(self._txn('Lantern Show (F.26.6)'))
        self.assertEqual(found, self.fr)
        self.assertIsNone(line, "nothing in the memo says which of two lines it is")

    def test_an_unknown_reference_matches_nothing(self):
        from finance.suggestions import suggest_funding_request
        found, line = suggest_funding_request(self._txn('Rights (F.26.999)'))
        self.assertIsNone(found)

    def test_a_closed_request_is_not_offered(self):
        from finance.suggestions import suggest_funding_request
        FundingRequest.objects.filter(pk=self.fr.pk).update(closed=True)
        found, _ = suggest_funding_request(self._txn('Rights (F.26.6)'))
        self.assertIsNone(found)

    def test_the_match_drives_the_fund_source(self):
        from finance.suggestions import suggest_all
        payload = suggest_all(self._txn('Lantern Show Film Rights (F.26.6)'))
        self.assertEqual(payload['fund_source'].value, fund('sga_fr').pk)
        self.assertEqual(payload['fund_source'].confidence, 'high')
        self.assertIn('F.26.6', payload['fund_source'].reason)

    def test_the_match_drives_the_fr_line(self):
        from finance.suggestions import suggest_all
        payload = suggest_all(self._txn('Lantern Show Film Rights (F.26.6)'))
        self.assertEqual(payload['fr_line_target'].value, self.line.pk)
        self.assertEqual(payload['fr_line_target'].confidence, 'high')

    def test_award_money_never_falls_through_to_the_default_fund(self):
        """
        The memo has just said this is a specific award. If no fund is set up
        to draw on one, the honest answer is nothing: answering with the
        account's own money would charge the club for money SGA granted.
        """
        from finance.suggestions import suggest_all
        FundSource.objects.filter(draws_on=DrawsOn.REQUEST).update(is_active=False)
        payload = suggest_all(self._txn('Lantern Show Film Rights (F.26.6)'))
        self.assertIsNone(payload['fund_source'])

    def test_without_a_reference_810_falls_back_to_the_accounts_own_money(self):
        """
        810-FD still says nothing (it is the fund every LNL line is spent out
        of) so the answer does not come from reading it. It comes from the
        fund the admin says 226-AG holds as its own, and the suggestion says
        so: ``source`` is 'default', not 'export', and the reason never quotes
        the worktag.
        """
        from finance.suggestions import DEFAULT, suggest_all
        txn = bank(op='OT-NOFR', amount='-50.00', line_memo='Gaff tape')
        txn.worktags_json['fund'] = '810-FD Agency'
        payload = suggest_all(txn)
        self.assertEqual(payload['fund_source'].value, fund('legacy').pk)
        self.assertEqual(payload['fund_source'].source, DEFAULT)
        self.assertIn("own money", payload['fund_source'].reason)
        self.assertNotIn('810', payload['fund_source'].reason)

    def test_nothing_is_offered_when_no_default_is_configured(self):
        """
        Both fallbacks are LNL's convention, not this module's. Hold no fund in
        the account and untick the default, and the box goes back to blank.
        """
        from finance.models import reset_finance_cache
        from finance.suggestions import suggest_all
        FundSource.objects.update(is_default=False, account=None)
        reset_finance_cache('default_fund', 'own_funds')
        self.addCleanup(reset_finance_cache, 'default_fund', 'own_funds')

        txn = bank(op='OT-NODEF', amount='-50.00', line_memo='Gaff tape')
        txn.worktags_json['fund'] = '810-FD Agency'
        self.assertIsNone(suggest_all(txn)['fund_source'])

    def test_a_reference_lnldb_does_not_know_is_still_flagged(self):
        """
        A quoted request number we cannot find is a question worth raising:
        either the award has not been entered yet or the memo is wrong, and
        both matter. The fund is still known (every SGA number is a funding
        request) so it is filled in, and the request line is what is asked.
        """
        from finance.suggestions import MEMO, suggest_all
        txn = bank(op='OT-GHOST', amount='-50.00', line_memo='Lamps (F.26.999)',
                   worktags={'fund': '810-FD Agency'})
        payload = suggest_all(txn)
        self.assertEqual(payload['fund_source'].value, fund('sga_fr').pk)
        self.assertEqual(payload['fund_source'].source, MEMO)
        self.assertIsNone(payload['fr_line_target'])
        self.assertIn('F.26.999', payload['warning'])


class HouseFormatMemoTests(TestCase):
    """
    The memo LNL actually writes, read back into the form.

    ``{line description}, {FR line}, {FR code}``: "Velcro restock,
    consumables, (A.27.16)" is one sentence carrying the description, the
    funding request line and the request number. Between them that is the fund,
    the request, its line and the spend category, the four boxes of an expense's
    queue row, and the description, from a sentence somebody had already written.
    """

    def setUp(self):
        self.fr = FundingRequest.objects.create(
            name='Shop Restock', reference='A.27.16', fiscal_year=2026)
        self.consumables = FRLineItem.objects.create(
            funding_request=self.fr, name='Consumables',
            amount_awarded=Decimal('600.00'),
            lnl_spend_category=category('consumables'))
        self.tools = FRLineItem.objects.create(
            funding_request=self.fr, name='Hand tools', amount_awarded=Decimal('400.00'),
            lnl_spend_category=category('equipment_noncapital'))

    def _txn(self, memo, op='OT-HF1'):
        return bank(op=op, amount='-42.00', line_memo=memo,
                    worktags={'fund': '810-FD Agency'})

    def _payload(self, memo, op='OT-HF1'):
        from finance.suggestions import suggest_all
        return suggest_all(self._txn(memo, op=op))

    def test_the_named_line_is_picked_out_of_several(self):
        """
        Two lines on the request, and the memo says which. Before the format
        was read, a request with more than one line offered nothing at all.
        """
        payload = self._payload('Velcro restock, consumables, (A.27.16)')
        self.assertEqual(payload['fr_line_target'].value, self.consumables.pk)

    def test_a_different_line_on_the_same_request(self):
        payload = self._payload('Socket set, hand tools, (A.27.16)', op='OT-HF2')
        self.assertEqual(payload['fr_line_target'].value, self.tools.pk)

    def test_the_line_carries_its_awarded_spend_category(self):
        """
        The user-facing point of the whole exercise: choosing the FR line
        answers the spend category, because somebody answered it when the award
        was entered. Asking again is double entry.
        """
        from finance.suggestions import AWARD
        payload = self._payload('Velcro restock, consumables, (A.27.16)')
        self.assertEqual(payload['spend_category'].value, category('consumables').pk)
        self.assertEqual(payload['spend_category'].source, AWARD)

    def test_the_award_beats_what_workday_called_it(self):
        """
        Workday files everything LNL buys as "Supplies" whatever it was really
        for, and the bank line here says exactly that. The award is the finer
        answer and wins.
        """
        payload = self._payload('Socket set, hand tools, (A.27.16)', op='OT-HF3')
        self.assertEqual(payload['spend_category'].value,
                         category('equipment_noncapital').pk)

    def test_the_line_hint_may_name_the_category_rather_than_the_line(self):
        """
        People write the category as often as the line name, and on a
        well-formed request those are the same thing anyway.
        """
        line = FRLineItem.objects.create(
            funding_request=self.fr, name='Sundries', amount_awarded=Decimal('50.00'),
            lnl_spend_category=category('food'))
        payload = self._payload('Crew pizza, food, (A.27.16)', op='OT-HF4')
        self.assertEqual(payload['fr_line_target'].value, line.pk)

    def test_a_line_named_for_the_hint_beats_one_only_awarded_for_it(self):
        """
        Two lines could answer "consumables": the one called that, and one
        called something else that was awarded the Consumables category. The
        name is the more direct answer whichever order the request lists them.
        """
        FRLineItem.objects.create(funding_request=self.fr, name='Sundries',
                                  amount_awarded=Decimal('50.00'),
                                  lnl_spend_category=category('consumables'))
        # Sundries now sorts first, so a single pass that tested name and
        # category together on each line in turn would answer with it.
        FRLineItem.objects.filter(pk=self.consumables.pk).update(sort_order=9)
        payload = self._payload('Velcro restock, consumables, (A.27.16)', op='OT-HF11')
        self.assertEqual(payload['fr_line_target'].value, self.consumables.pk)

    def test_a_partial_name_matches_when_only_one_line_could_be_meant(self):
        payload = self._payload('Wrench, tools, (A.27.16)', op='OT-HF5')
        self.assertEqual(payload['fr_line_target'].value, self.tools.pk)

    def test_an_ambiguous_hint_names_no_line(self):
        """
        Two candidates is a question, not a near miss. Answering it silently
        charges the wrong award line, which nothing afterwards shows.
        """
        FRLineItem.objects.create(funding_request=self.fr, name='Power tools',
                                  amount_awarded=Decimal('100.00'))
        payload = self._payload('Wrench, tools, (A.27.16)', op='OT-HF6')
        self.assertIsNone(payload['fr_line_target'])

    def test_the_memo_names_an_lnl_category_with_no_request_at_all(self):
        """
        Half the format is still worth reading: no request number, but the
        middle field names one of LNL's own categories.
        """
        from finance.suggestions import MEMO
        payload = self._payload('Crew pizza, food', op='OT-HF7')
        self.assertEqual(payload['spend_category'].value, category('food').pk)
        self.assertEqual(payload['spend_category'].source, MEMO)

    def test_the_memo_beats_the_workday_category(self):
        """
        WPI's list is not LNL's. The bank line says "Supplies"; the Treasurer
        wrote "merch", and they were there.
        """
        payload = self._payload('Crew shirts, merch', op='OT-HF8')
        self.assertEqual(payload['spend_category'].value, category('merch').pk)

    def test_a_category_written_loosely_still_lands(self):
        """ Nobody types the punctuation in "Equipment - Non Capital". """
        payload = self._payload('Two DMX splitters, equipment non capital', op='OT-HF9')
        self.assertEqual(payload['spend_category'].value,
                         category('equipment_noncapital').pk)

    def test_the_middle_field_is_left_out_of_the_description(self):
        """
        The routing is about to be recorded in columns of its own; repeating it
        in prose is how a description column stops being read.
        """
        payload = self._payload('Velcro restock, consumables, (A.27.16)')
        self.assertEqual(payload['description'], 'Velcro restock')

    def test_reading_a_line_does_not_cost_a_query_per_award_line(self):
        """
        The queue renders twenty-five of these. The request's lines are
        prefetched with their awarded category attached, so working out the
        line and then its category is the same one query however many lines
        the award has.
        """
        from finance.suggestions import suggest_funding_request, suggest_spend_category
        txn = self._txn('Velcro restock, consumables, (A.27.16)', op='OT-HF12')
        with self.assertNumQueries(2):          # the requests, then their lines
            found, line = suggest_funding_request(txn)
            suggest_spend_category(txn, rules=[], fr_line=line)

    def test_the_whole_row_fills_itself_in(self):
        """
        End to end: the fund, the request, its line and the category, from
        one sentence. The Treasurer reads four boxes instead of filling them.
        """
        form = ReconcileForm(
            parent_transaction=self._txn('Velcro restock, consumables, (A.27.16)'),
            prefix='t')
        self.assertEqual(form.initial['fund_source'], fund('sga_fr').pk)
        self.assertEqual(form.initial['fr_line_target'], self.consumables.pk)
        self.assertEqual(form.initial['lnl_spend_category'], category('consumables').pk)
        self.assertEqual(form.initial['fr_request'], self.fr.pk)
        self.assertEqual(sorted(form.autofilled),
                         ['fr_line_target', 'fr_request', 'fund_source', 'lnl_spend_category'])

    def test_a_filled_row_submits_as_it_stands(self):
        """ Open the queue, read the row, press Settle. """
        txn = self._txn('Velcro restock, consumables, (A.27.16)')
        form = ReconcileForm(parent_transaction=txn, prefix='t')
        data = {'t-%s' % name: str(value) for name, value in form.initial.items()
                if value not in (None, '')}
        bound = ReconcileForm(data, parent_transaction=txn, prefix='t')
        self.assertTrue(bound.is_valid(), bound.errors)
        entry = bound.save()
        self.assertEqual(entry.fr_line_target, self.consumables)
        self.assertEqual(entry.lnl_spend_category, category('consumables'))
        self.assertEqual(entry.description, 'Velcro restock')

    def test_the_inherited_category_is_marked_for_the_browser(self):
        """
        routing.js re-fills the category whenever the FR line changes, but only
        over a box it filled itself: a hand-picked value survives. A category
        that came off the award belongs in the first group, and the data
        attribute is how the page is told.
        """
        form = ReconcileForm(
            parent_transaction=self._txn('Velcro restock, consumables, (A.27.16)'),
            prefix='t')
        attrs = form.fields['lnl_spend_category'].widget.attrs
        self.assertEqual(attrs.get('data-fin-inherited'), str(category('consumables').pk))

    def test_a_category_read_off_the_export_gives_way_to_a_line(self):
        """
        Workday's category is weaker than the award of whichever line the
        Treasurer picks, so it is marked as lent too. Left unmarked, a wrong
        guess from the export outlived the line that should have corrected it.
        """
        form = ReconcileForm(parent_transaction=bank(op='OT-HF10', amount='-42.00',
                                                     line_memo='Gaff tape'),
                             prefix='t')
        self.assertEqual(form.fields['lnl_spend_category'].widget.attrs.get('data-fin-inherited'),
                         str(category('consumables').pk))

    def test_a_hand_picked_category_is_not_marked(self):
        """ A value nobody filled in automatically is the Treasurer's, and stays. """
        form = ReconcileForm(parent_transaction=bank(op='OT-HF13', amount='-42.00',
                                                     line_memo='Gaff tape'),
                             prefix='t', initial={'lnl_spend_category': category('food').pk})
        self.assertNotIn('data-fin-inherited',
                         form.fields['lnl_spend_category'].widget.attrs)


class MemoRequestBeatsWorkdayTests(TestCase):
    """
    A memo quoting a request lnldb holds, but naming no line of it.

    In the shapes of real rows (invented here): ``Acoustic foam, foam, (F.26.82)``,
    ``LED batten 48" RGBA, Fixtures, (F.26.82)``, ``10 foot square truss sticks,
    Truss, F.26.105``. Workday called them "Supplies" or "Audio Visual Equipment", and
    the queue used to believe it over the memo: filling Consumables in on a
    request awarded only for capital equipment, and leaving the request itself
    blank because the line could not be told.
    """

    def setUp(self):
        capital = category('equipment_capital')
        self.speakers = FundingRequest.objects.create(
            name='Portable Speakers', reference='F.26.82', fiscal_year=2026)
        for name in ('Speakers', 'Road Case', 'Shipping'):
            FRLineItem.objects.create(funding_request=self.speakers, name=name,
                                      amount_awarded=Decimal('1000.00'),
                                      lnl_spend_category=capital)
        self.truss = FundingRequest.objects.create(
            name='Truss', reference='F.26.105', fiscal_year=2026)
        self.ten_foot = FRLineItem.objects.create(
            funding_request=self.truss, name='10ft Truss', amount_awarded=Decimal('2000.00'),
            lnl_spend_category=capital)
        self.five_foot = FRLineItem.objects.create(
            funding_request=self.truss, name='5ft Truss', amount_awarded=Decimal('1000.00'),
            lnl_spend_category=capital)
        FRLineItem.objects.create(funding_request=self.truss, name='Shipping',
                                  amount_awarded=Decimal('200.00'), lnl_spend_category=capital)
        self.opex = FundingRequest.objects.create(
            name='Shop Restock', reference='A.26.16', fiscal_year=2026)
        FRLineItem.objects.create(funding_request=self.opex, name='Consumables',
                                  amount_awarded=Decimal('600.00'),
                                  lnl_spend_category=category('consumables'))
        FRLineItem.objects.create(funding_request=self.opex, name='Hand tools',
                                  amount_awarded=Decimal('400.00'),
                                  lnl_spend_category=category('equipment_noncapital'))

    def _txn(self, memo, op, workday='Supplies'):
        return bank(op=op, amount='-42.00', line_memo=memo,
                    worktags={'fund': '810-FD Agency', 'spend_category': workday})

    def _payload(self, memo, op, workday='Supplies'):
        from finance.suggestions import suggest_all
        return suggest_all(self._txn(memo, op, workday))

    def test_the_request_is_filled_when_the_line_cannot_be(self):
        """ The number is the Treasurer's answer, whatever the middle field says. """
        from finance.suggestions import MEMO
        payload = self._payload('Acoustic foam, foam, (F.26.82)', 'OT-MR1')
        self.assertEqual(payload['fr_request'].value, self.speakers.pk)
        self.assertEqual(payload['fr_request'].source, MEMO)
        self.assertIn('pick one', payload['fr_request'].reason)
        self.assertIsNone(payload['fr_line_target'])

    def test_the_requests_award_beats_workdays_category(self):
        """ Every line is capital equipment, so the foam is, whatever Workday says. """
        from finance.suggestions import AWARD
        payload = self._payload('Acoustic foam, foam, (F.26.82)', 'OT-MR2')
        self.assertEqual(payload['spend_category'].value, category('equipment_capital').pk)
        self.assertEqual(payload['spend_category'].source, AWARD)

    def test_the_row_fills_the_request_and_category_in(self):
        form = ReconcileForm(parent_transaction=self._txn(
            'LED batten 48" RGBA, Fixtures, (F.26.82)', 'OT-MR3',
            workday='Audio Visual Equipment'), prefix='t')
        self.assertEqual(form.initial['fr_request'], self.speakers.pk)
        self.assertEqual(form.initial['lnl_spend_category'], category('equipment_capital').pk)
        self.assertNotIn('fr_line_target', form.autofilled)

    def test_the_memos_wording_picks_the_line(self):
        """ "10 foot" and "10ft Truss" share the 10; the 5ft line does not. """
        from finance.suggestions import MEDIUM, MEMO
        payload = self._payload('10 foot square truss sticks, Truss, F.26.105', 'OT-MR4')
        self.assertEqual(payload['fr_line_target'].value, self.ten_foot.pk)
        self.assertEqual(payload['fr_line_target'].source, MEMO)
        self.assertEqual(payload['fr_line_target'].confidence, MEDIUM)
        self.assertIn('Check it', payload['fr_line_target'].reason)
        payload = self._payload('5 foot square truss sticks, Truss, F.26.105', 'OT-MR5')
        self.assertEqual(payload['fr_line_target'].value, self.five_foot.pk)

    def test_a_tie_on_wording_names_no_line(self):
        """ "Truss" fits both truss lines equally, which is a question. """
        payload = self._payload('Truss clamps, Truss, F.26.105', 'OT-MR6')
        self.assertIsNone(payload['fr_line_target'])
        self.assertEqual(payload['fr_request'].value, self.truss.pk)

    def test_a_workday_category_the_request_was_not_awarded_for_is_only_offered(self):
        """
        The request's lines are Consumables and Non Capital; Workday's "Supplies
        - Office" maps to Club Operations, which contradicts the memo. Picking
        the line fills the category in instead.
        """
        from finance.suggestions import GUESS, suggest_all
        txn = self._txn('Foam, foam, (A.26.16)', 'OT-MR7', workday='Supplies - Office')
        payload = suggest_all(txn)
        self.assertEqual(payload['spend_category'].source, GUESS)
        self.assertIn('A.26.16', payload['spend_category'].reason)
        form = ReconcileForm(parent_transaction=txn, prefix='t')
        self.assertNotIn('lnl_spend_category', form.autofilled)

    def test_a_workday_category_the_request_was_awarded_for_still_fills(self):
        from finance.suggestions import EXPORT
        payload = self._payload('Foam, foam, (A.26.16)', 'OT-MR8')
        self.assertEqual(payload['spend_category'].value, category('consumables').pk)
        self.assertEqual(payload['spend_category'].source, EXPORT)

    def test_the_line_options_say_which_request_they_are_on(self):
        form = ReconcileForm(parent_transaction=self._txn('Foam, foam, (F.26.82)', 'OT-MR9'),
                             prefix='t')
        self.assertIn('data-request="%s"' % self.truss.pk, str(form['fr_line_target']))

    def test_the_request_box_offers_what_the_line_picker_does(self):
        """ Last year's request has no line on offer, so it is not offered either. """
        old = FundingRequest.objects.create(name='Old', reference='F.25.1', fiscal_year=2025)
        FRLineItem.objects.create(funding_request=old, name='Cable',
                                  amount_awarded=Decimal('10.00'))
        form = ReconcileForm(parent_transaction=self._txn('Foam, foam, (F.26.82)', 'OT-MR10'),
                             prefix='t')
        offered = set(form.fields['fr_request'].queryset)
        self.assertEqual(offered, {self.speakers, self.truss, self.opex})

    def test_a_line_from_another_request_is_refused(self):
        txn = self._txn('Foam, foam, (F.26.82)', 'OT-MR11')
        form = ReconcileForm({
            't-fund_source': str(fund('sga_fr').pk),
            't-lnl_spend_category': str(category('equipment_capital').pk),
            't-fr_request': str(self.speakers.pk),
            't-fr_line_target': str(self.ten_foot.pk),
        }, parent_transaction=txn, prefix='t')
        self.assertFalse(form.is_valid())
        self.assertIn('F.26.105', str(form.errors['fr_line_target']))

    def test_a_line_and_its_own_request_file(self):
        txn = self._txn('10 foot sticks, Truss, F.26.105', 'OT-MR12')
        form = ReconcileForm({
            't-fund_source': str(fund('sga_fr').pk),
            't-lnl_spend_category': str(category('equipment_capital').pk),
            't-fr_request': str(self.truss.pk),
            't-fr_line_target': str(self.ten_foot.pk),
        }, parent_transaction=txn, prefix='t')
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().fr_line_target, self.ten_foot)

    def test_money_coming_in_has_no_request_box(self):
        form = ReconcileForm(parent_transaction=bank(op='OT-MR13', amount='42.00'), prefix='t')
        self.assertNotIn('fr_request', form.fields)


class DescriptionFromMemoTests(TestCase):
    """
    What lands in the ledger's Description column.

    Only ever what LNL wrote, and only the part of it that is prose. An empty
    memo yields an empty description rather than the payee: the row already
    says who was paid, and a spare split row that looks filled in is worse than
    one that looks empty.
    """

    def test_the_first_field_of_the_memo(self):
        from finance.suggestions import suggest_description
        txn = bank(op='OT-D1', line_memo='Velcro restock, consumables, (A.27.16)')
        self.assertEqual(suggest_description(txn), 'Velcro restock')

    def test_a_memo_with_no_format_comes_through_whole(self):
        from finance.suggestions import suggest_description
        txn = bank(op='OT-D2', line_memo='11x17 posters for LNL')
        self.assertEqual(suggest_description(txn), '11x17 posters for LNL')

    def test_no_memo_means_no_description(self):
        from finance.suggestions import suggest_description
        txn = bank(op='OT-D3', line_memo='')
        self.assertEqual(suggest_description(txn), '')

    def test_the_queue_falls_back_to_the_payee_for_its_own_label(self):
        """
        ReconcileForm does not render Description, so it cannot be left blank:
        it falls back itself rather than making the suggester reach for a
        column the ledger already shows.
        """
        txn = bank(op='OT-D4', amount='-42.00', line_memo='')
        form = ReconcileForm({'t-fund_source': str(fund('legacy').pk),
                              't-lnl_spend_category': str(category('consumables').pk)},
                             parent_transaction=txn, prefix='t')
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().description, 'B&H Photo')


class VendorGuessworkRemovedTests(TestCase):
    """
    "Supplier contains stagecraft -> Consumables" was a guess about what a vendor
    usually sells. The rules that map Workday's own accounting codes remain.
    """

    def test_no_supplier_or_memo_rules_are_seeded(self):
        from finance.models import SuggestionRule
        self.assertEqual(
            list(SuggestionRule.objects.filter(match_field__in=('supplier', 'memo'))), [])

    def test_the_accounting_code_rules_remain(self):
        from finance.models import SuggestionRule
        self.assertTrue(SuggestionRule.objects.filter(match_field='ledger_account').exists())
        self.assertTrue(SuggestionRule.objects.filter(match_field='spend_category').exists())

    def test_a_known_supplier_no_longer_decides_the_category(self):
        from finance.suggestions import suggest_spend_category
        txn = bank(op='OT-BARB', amount='-100.00', line_memo='')
        txn.supplier = 'Stagecraft Lighting'
        txn.worktags_json = {}
        self.assertIsNone(suggest_spend_category(txn))

    def test_the_ledger_account_still_does(self):
        from finance.suggestions import suggest_spend_category
        txn = bank(op='OT-GL', amount='-100.00', line_memo='')
        txn.supplier = 'Anyone At All'
        txn.worktags_json = {'ledger_account': '74100:Repairs & Maintenance'}
        self.assertEqual(suggest_spend_category(txn).value, category('repairs').pk)

    def test_a_treasurer_may_still_add_one_deliberately(self):
        """ The capability stays; only the shipped guesses are gone. """
        from finance.models import SuggestionRule
        from finance.suggestions import suggest_spend_category
        SuggestionRule.objects.create(
            match_field='supplier', match_mode='contains', pattern='stagecraft',
            spend_category=category('consumables'), confidence='high', priority=1)
        txn = bank(op='OT-BARB2', amount='-100.00', line_memo='')
        txn.supplier = 'Stagecraft Lighting'
        txn.worktags_json = {}
        self.assertEqual(suggest_spend_category(txn).value, category('consumables').pk)


class InternalServiceDeliveryPayeeTests(TestCase):
    """
    An ISD is WPI billing WPI, so it carries neither Supplier nor Employee.
    "(no payee)" told the Treasurer nothing about what the line was.
    """

    def _isd(self, memo='Lens and Lights services for Outdoor Film: The Kite FW25'):
        return WorkdayTransaction.objects.create(
            operational_transaction='Internal Service Delivery: 25000001-ISD',
            accounting_date=datetime.date(2025, 9, 15), net_amount=Decimal('640.25'),
            memo=memo, worktags_json={'journal_line_memo': memo})

    def test_the_document_type_names_the_movement(self):
        self.assertEqual(self._isd().document_type, 'Internal Service Delivery')

    def test_the_payee_is_no_longer_blank(self):
        self.assertEqual(self._isd().payee, 'Internal Service Delivery')

    def test_a_supplier_still_wins(self):
        txn = bank(op='Supplier Invoice: 1-SINV', amount='-50.00')
        self.assertEqual(txn.payee, 'B&H Photo')

    def test_an_employee_reimbursement_names_the_employee(self):
        txn = WorkdayTransaction.objects.create(
            operational_transaction='Expense Report: 25085678-EXP',
            accounting_date=datetime.date(2025, 9, 15), net_amount=Decimal('-36.71'),
            employee='Sam Okafor', memo='Mic stand parts')
        self.assertEqual(txn.payee, 'Sam Okafor')

    def test_a_journal_entry_says_so(self):
        txn = WorkdayTransaction.objects.create(
            operational_transaction='', accounting_date=datetime.date(2025, 9, 15),
            net_amount=Decimal('-162.48'), memo='401234: 11x17 posters for LNL',
            worktags_json={'journal': '25099012-JE - Worcester Polytechnic Institute - WPI'})
        self.assertEqual(txn.payee, 'Journal Entry')
        self.assertEqual(txn.reference, '25099012-JE')

    def test_the_description_falls_back_to_the_memo_when_nothing_is_named(self):
        txn = WorkdayTransaction.objects.create(
            operational_transaction='', accounting_date=datetime.date(2025, 9, 15),
            net_amount=Decimal('-10.00'), memo='Something with no document type')
        self.assertEqual(txn.description, 'Something with no document type')


class MatchModeTests(TestCase):
    """
    A rule now states how it compares, which is what separates "the export says
    so" from "a word turned up in some prose".
    """

    def _rule(self, mode, pattern, field='spend_category'):
        return SuggestionRule(match_field=field, match_mode=mode, pattern=pattern,
                              spend_category=category('club_operations'))

    def test_exact_matches_the_whole_value(self):
        txn = bank(op='OT-EX')
        txn.worktags_json['spend_category'] = 'Printing'
        self.assertTrue(self._rule('exact', 'Printing').matches(txn))
        self.assertTrue(self._rule('exact', '  printing ').matches(txn),
                        "case and surrounding space are noise")

    def test_exact_refuses_a_near_miss(self):
        txn = bank(op='OT-EX2')
        txn.worktags_json['spend_category'] = 'Printing IDT'
        self.assertFalse(self._rule('exact', 'Printing').matches(txn))

    def test_starts_with_matches_an_account_number(self):
        txn = bank(op='OT-GL')
        txn.worktags_json['ledger_account'] = '71100:Supplies'
        self.assertTrue(self._rule('starts', '71100', field='ledger_account').matches(txn))
        self.assertFalse(self._rule('starts', '711000', field='ledger_account').matches(txn))

    def test_contains_matches_anywhere(self):
        txn = bank(op='OT-C')
        txn.worktags_json['spend_category'] = 'Supplies - Office'
        self.assertTrue(self._rule('contains', 'office').matches(txn))

    def test_word_matches_whole_words_only(self):
        txn = bank(op='OT-W', line_memo='Angela signed for the delivery')
        self.assertFalse(self._rule('word', 'gel', field='memo').matches(txn))

    def test_only_code_matches_count_as_lookups(self):
        self.assertTrue(self._rule('exact', 'Printing').is_lookup)
        self.assertTrue(self._rule('starts', '71100', field='ledger_account').is_lookup)
        self.assertFalse(self._rule('contains', 'print').is_lookup)
        self.assertFalse(self._rule('word', 'print', field='memo').is_lookup)

    def test_a_blank_column_never_matches(self):
        """ An empty Spend Category is not "exactly nothing"; it is unknown. """
        txn = bank(op='OT-BLANK')
        txn.worktags_json['spend_category'] = ''
        self.assertFalse(self._rule('exact', '').matches(txn))
        self.assertFalse(self._rule('contains', 'supplies').matches(txn))


class SeededChartOfAccountsTests(TestCase):
    """
    The seeded rules cover the codes 226-AG exports use. What
    matters is the precedence: Workday's own Spend Category is the finest code
    in the file and has to outrank the ledger account it sits under.
    """

    def _category_for(self, ledger_account, spend_category):
        txn = bank(op='OT-%s-%s' % (ledger_account, spend_category))
        txn.worktags_json['ledger_account'] = ledger_account
        txn.worktags_json['spend_category'] = spend_category
        return suggest_spend_category(txn)

    def test_the_workday_category_outranks_the_ledger_account(self):
        """
        Printing and Supplies - Medical both sit under 71100:Supplies and are
        not remotely the same thing.
        """
        self.assertEqual(self._category_for('71100:Supplies', 'Printing').value,
                         category('club_operations').pk)
        self.assertEqual(self._category_for('71100:Supplies', 'Supplies - Medical').value,
                         category('safety').pk)
        self.assertEqual(self._category_for('71100:Supplies', 'Supplies').value,
                         category('consumables').pk)

    def test_an_unmapped_workday_category_falls_back_to_the_account(self):
        """ Still a lookup: a coarser code, but a code. """
        found = self._category_for('74900:Miscellaneous Fees', 'Some New Fee Type')
        self.assertEqual(found.value, category('club_operations').pk)
        self.assertTrue(found.is_lookup)
        self.assertIn('74900', found.reason)

    def test_every_expense_account_in_the_export_is_covered(self):
        """
        Sixteen accounts appear on expense lines across FY18-FY26. A line whose
        account nobody has mapped leaves the Treasurer typing.
        """
        accounts = ['70000', '71050', '71100', '71200', '71500', '72000', '73100', '73200',
                    '73400', '74100', '74600', '74800', '74900', '75000', '79600', '79700']
        for account in accounts:
            found = self._category_for('%s:Whatever' % account, '')
            self.assertIsNotNone(found, "no rule covers ledger account %s" % account)

    def test_no_seeded_rule_guesses_from_wording(self):
        """
        Every rule that fills a box in has to be an exact or starts-with match
        on a code. Anything softer may only be offered.
        """
        for rule in SuggestionRule.objects.filter(is_active=True):
            if rule.match_field in ('supplier', 'memo'):
                self.assertFalse(rule.is_lookup,
                                 "%s would fill the form in from a name or a memo" % rule)


class WholeWordRuleTests(TestCase):
    """ A rule that "Contains the whole word" matches the word and its plural, and no longer word that starts with it. """

    def test_the_word_and_its_plural(self):
        for pattern, memo, found in (('cab', 'Cab to the venue', True), ('cab', 'Two cabs', True), ('cab', 'XLR cable', False),
                                     ('gel', 'Angela', False), ('lens', 'New lenses', True), ('box', 'Boxes', True),
                                     ('1/4"', 'Stereo 1/4" cable', True), ('gaff tape', 'black gaff tape, 2 rolls', True)):
            rule = SuggestionRule(match_field='memo', match_mode=SuggestionRule.WORD, pattern=pattern)
            self.assertEqual(rule.matches(WorkdayTransaction(memo=memo)), found, (pattern, memo))


class WorkdayFundCodeTests(TestCase):
    """
    Which Workday Fund code means which LNL bucket used to be an ``if '810' in
    fund``. It is WPI's numbering and LNL's convention, so it is admin data.
    """

    def tearDown(self):
        reset_finance_cache('fund_codes')

    def test_a_seeded_code_finds_its_bucket(self):
        self.assertEqual(fund_source_for_workday_fund('220-FD Gift'), fund('legacy'))

    def test_810_does_not_mean_sga(self):
        """
        All of LNL's spending comes out of 810-FD, so the code is a fact about
        the account, not about who paid. SGA budget, funding request and
        Legacy money all look like this, and picking one would be a coin flip
        dressed up as a lookup.
        """
        self.assertIsNone(fund_source_for_workday_fund('810-FD Agency'))
        self.assertEqual(fund('sga_budget').workday_fund_codes, '')

    def test_an_unconfigured_code_finds_nothing(self):
        self.assertIsNone(fund_source_for_workday_fund('999-FD Something'))
        self.assertIsNone(fund_source_for_workday_fund(''))

    def test_a_code_inside_a_longer_number_is_another_fund(self):
        self.assertIsNone(fund_source_for_workday_fund('9220 Other'))
        self.assertIsNone(fund_source_for_workday_fund('2201-FD Gift'))
        self.assertEqual(fund_source_for_workday_fund('220'), fund('legacy'))

    def test_a_treasurer_can_repoint_a_code_without_a_deploy(self):
        FundSource.objects.filter(slug='legacy').update(workday_fund_codes='')
        FundSource.objects.filter(slug='sga_budget').update(workday_fund_codes='220')
        reset_finance_cache('fund_codes')
        self.assertEqual(fund_source_for_workday_fund('220-FD Gift'), fund('sga_budget'))

    def test_a_fund_with_no_codes_is_never_chosen(self):
        self.assertEqual(fund('sga_fr').workday_fund_codes, '',
                         "an award is identified by its number, not by a fund code")


class AutofillFromExportTests(TestCase):
    """
    Reconciling should be confirming, not typing. Everything the export already
    states is selected when the form is built; everything we only inferred is
    left as a chip.
    """

    def setUp(self):
        self.txn = bank(op='Supplier Invoice: 1-SINV', amount='-129.00',
                        worktags={'fund': '810-FD Agency',
                                  'ledger_account': '71100:Supplies',
                                  'spend_category': 'Printing'})

    def form(self, **kwargs):
        return ReconcileForm(parent_transaction=self.txn, prefix='t', **kwargs)

    def legacy_txn(self):
        """ A line on a fund code that does name one bucket and nothing else. """
        return bank(op='Supplier Invoice: 2-SINV', amount='-129.00',
                    worktags={'fund': '220-FD Gift',
                              'ledger_account': '71100:Supplies',
                              'spend_category': 'Printing'})

    def test_the_spend_category_is_selected(self):
        form = self.form()
        self.assertEqual(form.initial['lnl_spend_category'], category('club_operations').pk)
        self.assertIn('lnl_spend_category', form.autofilled)

    def test_810_is_filled_from_the_default_and_admits_it(self):
        """
        810-FD is the fund all of LNL's spending comes out of, so it says
        nothing about whose money this was, and the box is not filled in from
        it. It is filled in from 226-AG's own money, Legacy; a stated
        default, which is a different claim, and the caption makes it: the
        source is 'default', so the row never pretends the export answered.
        """
        from finance.suggestions import DEFAULT
        form = self.form()
        self.assertEqual(form.initial['fund_source'], fund('legacy').pk)
        self.assertEqual(form.autofilled['fund_source'].source, DEFAULT)
        self.assertNotIn('810', form.autofilled['fund_source'].reason)

    def test_a_real_fund_code_beats_the_default(self):
        """
        A stated fallback is the last resort, never the first answer.

        The default is nominated away from Legacy for the length of this test,
        because Legacy is both the seeded fallback *and* the fund that owns the
        220-FD code, so with the shipped configuration the two passes agree
        and the assertion would hold whichever one ran.
        """
        from finance.models import reset_finance_cache
        from finance.suggestions import EXPORT
        FundSource.objects.update(is_default=False)
        FundSource.objects.filter(slug='sga_budget').update(is_default=True)
        reset_finance_cache('default_fund')
        self.addCleanup(reset_finance_cache, 'default_fund')

        self.txn = self.legacy_txn()
        form = self.form()
        self.assertEqual(form.initial['fund_source'], fund('legacy').pk)
        self.assertEqual(form.autofilled['fund_source'].source, EXPORT)

    def test_a_fund_code_naming_one_bucket_is_selected(self):
        self.txn = self.legacy_txn()
        self.assertEqual(self.form().initial['fund_source'], fund('legacy').pk)

    def test_the_badge_says_which_column_answered(self):
        form = self.form()
        self.assertIn('Printing', form.autofilled['lnl_spend_category'].reason)
        self.txn = self.legacy_txn()
        self.assertIn('220-FD', self.form().autofilled['fund_source'].reason)

    def test_a_filled_form_submits_as_it_stands(self):
        """ The point of the exercise: open the queue, press Settle. """
        self.txn = self.legacy_txn()
        form = self.form()
        data = {'t-%s' % name: str(value) for name, value in form.initial.items()
                if value not in (None, '')}
        bound = ReconcileForm(data, parent_transaction=self.txn, prefix='t')
        self.assertTrue(bound.is_valid(), bound.errors)
        entry = bound.save()
        self.assertEqual(entry.lnl_spend_category, category('club_operations'))
        self.assertEqual(entry.fund_source, fund('legacy'))

    def test_a_guess_is_never_filled_in(self):
        """
        A supplier rule is a guess about what a vendor usually sells. It may be
        offered; it may not answer the question on the Treasurer's behalf.
        """
        SuggestionRule.objects.filter(match_field='spend_category').delete()
        SuggestionRule.objects.filter(match_field='ledger_account').delete()
        SuggestionRule.objects.create(
            match_field='supplier', match_mode='contains', pattern='b&h',
            spend_category=category('consumables'), confidence='high', priority=1)

        form = self.form()
        self.assertNotIn('lnl_spend_category', form.autofilled)
        self.assertIsNone(form.initial.get('lnl_spend_category'))
        # ...but the suggestion is still there for the chip to offer.
        self.assertEqual(form.suggestions()['spend_category'].value, category('consumables').pk)

    def test_a_bound_form_is_left_alone(self):
        """ Whatever the Treasurer submitted wins, including a deliberate blank. """
        form = ReconcileForm({'t-fund_source': str(fund('legacy').pk),
                              't-lnl_spend_category': str(category('food').pk)},
                             parent_transaction=self.txn, prefix='t')
        self.assertEqual(form.autofilled, {})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().lnl_spend_category, category('food'))

    def test_a_saved_entry_is_left_alone(self):
        entry = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-129.00'),
            effective_date=self.txn.accounting_date, description='Posters',
            fund_source=fund('legacy'), lnl_spend_category=category('food'))
        form = ReconcileForm(instance=entry, prefix='t')
        self.assertEqual(form.autofilled, {})

    def test_an_explicit_initial_is_not_overwritten(self):
        form = self.form(initial={'lnl_spend_category': category('food').pk})
        self.assertEqual(form.initial['lnl_spend_category'], category('food').pk)
        self.assertNotIn('lnl_spend_category', form.autofilled)

    def test_only_the_fund_is_filled_in_for_revenue(self):
        """
        A deposit whose memo names no event gets no event: only an Internal
        Service Delivery naming one exactly fills that in (see
        ``test_suggestions``). Which fund it goes into is the account's own
        money unless the memo says otherwise.
        """
        deposit = bank(op='OT-REV', amount='640.25')
        form = ReconcileForm(parent_transaction=deposit, prefix='t')
        self.assertEqual(list(form.autofilled), ['fund_source'])
        self.assertEqual(form.initial['fund_source'], fund('legacy').pk)

    def test_the_project_is_never_filled_in(self):
        """ Even when the memo names the project, the Treasurer picks it. """
        ProjectTag.objects.create(name='New Equipment List 2026')
        self.txn = bank(op='OT-NEL', amount='-129.00', line_memo='New Equipment List 2026',
                        worktags={'fund': '810-FD Agency'})
        form = self.form()
        self.assertNotIn('project_tag', form.initial)
        self.assertNotIn('project_tag', form.autofilled)


class AutofillFundingRequestTests(TestCase):
    """ A request number written into the memo is the Treasurer's own record. """

    def setUp(self):
        self.fr = FundingRequest.objects.create(
            name='A Term Films', reference='F.26.6', fiscal_year=2026)
        self.line = FRLineItem.objects.create(
            funding_request=self.fr, name='Film Rights', amount_awarded=Decimal('5000.00'))
        self.txn = bank(op='OT-FR', amount='-1100.00', line_memo='Lantern Show rights (F.26.6)',
                        worktags={'fund': '810-FD Agency'})

    def test_the_fund_and_the_line_are_both_selected(self):
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        self.assertEqual(form.initial['fund_source'], fund('sga_fr').pk)
        self.assertEqual(form.initial['fr_line_target'], self.line.pk)

    def test_the_award_beats_the_fund_worktag(self):
        """
        Every LNL line carries the same Fund code, so it cannot tell an award
        from the SGA budget; the request number in the memo can.
        """
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        self.assertNotEqual(form.initial['fund_source'], fund('legacy').pk)

    def test_an_ambiguous_request_fills_the_fund_and_request_but_not_the_line(self):
        FRLineItem.objects.create(funding_request=self.fr, name='Publicity',
                                  amount_awarded=Decimal('500.00'))
        txn = bank(op='OT-FR2', amount='-1100.00', line_memo='Lantern Show (F.26.6)',
                   worktags={'fund': '810-FD Agency'})
        form = ReconcileForm(parent_transaction=txn, prefix='t')
        self.assertEqual(form.initial['fund_source'], fund('sga_fr').pk)
        self.assertEqual(form.initial['fr_request'], self.fr.pk)
        self.assertIsNone(form.initial.get('fr_line_target'),
                          "nothing in the memo says which of two lines it is")

    def test_a_line_from_another_year_is_not_filled_in(self):
        """
        Cross-year charging is deliberate, behind a tick box. Selecting a value
        the picker does not offer would show an empty box contradicting the
        badge beside it.
        """
        FundingRequest.objects.filter(pk=self.fr.pk).update(fiscal_year=2025)
        form = ReconcileForm(parent_transaction=self.txn, prefix='t')
        self.assertIsNone(form.initial.get('fr_line_target'))
        self.assertNotIn('fr_line_target', form.autofilled)

    def test_a_request_lnldb_has_never_heard_of_fills_in_nothing(self):
        txn = bank(op='OT-GHOST', amount='-40.00', line_memo='Lamps (F.26.999)',
                   worktags={'fund': '810-FD Agency'})
        form = ReconcileForm(parent_transaction=txn, prefix='t')
        # Every SGA number is a funding request, so the fund is known; which
        # request, and so which line, is what the warning asks.
        self.assertEqual(form.autofilled['fund_source'].value, fund('sga_fr').pk)
        self.assertNotIn('fr_line_target', form.autofilled)
        self.assertIn('F.26.999', form.suggestions()['warning'])


class UnmappedCategoryReportTests(TestCase):
    """
    A Workday category nothing covers is a question the Treasurer answers by
    hand on every line carrying it, forever. Worth naming at import time.
    """

    def _txn(self, op, workday_category, ledger='71100:Supplies'):
        return bank(op=op, amount='-10.00',
                    worktags={'spend_category': workday_category, 'ledger_account': ledger})

    def test_a_covered_category_is_not_reported(self):
        txn = self._txn('OT-OK', 'Printing')
        self.assertEqual(unmapped_spend_categories([txn]), [])

    def test_the_ledger_account_counts_as_coverage(self):
        """ Not ideal, but not unanswered either. """
        txn = self._txn('OT-FALLBACK', 'Newly Invented Category')
        self.assertEqual(unmapped_spend_categories([txn]), [])

    def test_an_unknown_line_is_reported_with_a_count(self):
        rows = [self._txn('OT-N%s' % i, 'Drone Insurance', ledger='88888:New Account')
                for i in range(3)]
        self.assertEqual(unmapped_spend_categories(rows), [('Drone Insurance', 3)])

    def test_a_line_with_no_workday_category_is_not_a_gap(self):
        txn = self._txn('OT-BLANK2', '', ledger='88888:New Account')
        self.assertEqual(unmapped_spend_categories([txn]), [])

    def test_a_category_only_a_wording_rule_reaches_is_still_reported(self):
        """
        "Kazoo Rental" trips the seeded ``contains 'rental'`` rule, which
        offers a chip and fills nothing in, so the box is still one somebody
        types into on every line, which is the whole thing being counted. A
        chip is a convenience; a mapping is an answer.
        """
        txn = self._txn('OT-CHIP', 'Kazoo Rental', ledger='88888:New Account')
        self.assertEqual(unmapped_spend_categories([txn]), [('Kazoo Rental', 1)])


class PartitionDefaultOnFormsTests(TestCase):
    """
    Dropping the lock left one trap: a form that never shows the tick box would
    file everything as Event Production. Whether anyone was actually asked is
    what decides between "they said no" and "nobody said".
    """

    def _projection_line(self):
        return WorkdayTransaction.objects.create(
            operational_transaction='OT-315', accounting_date=datetime.date(2025, 9, 15),
            net_amount=Decimal('-400.00'), supplier='Christie Digital',
            memo='Projector lamp',
            worktags_json={'student_organization': '315-AG Projection'})

    def test_the_queue_form_starts_on_the_accounts_side(self):
        form = ReconcileForm(parent_transaction=self._projection_line(), prefix='t')
        self.assertTrue(form.fields['is_projection'].initial)
        self.assertFalse(form.fields['is_projection'].disabled,
                         "it is a starting position, not a lock")

    def test_a_split_slice_inherits_the_side_it_was_never_asked_about(self):
        from finance.forms import SplitFormSet
        parent = self._projection_line()
        data = {
            'slices-TOTAL_FORMS': '1', 'slices-INITIAL_FORMS': '0',
            'slices-MIN_NUM_FORMS': '0', 'slices-MAX_NUM_FORMS': '1000',
            'slices-0-amount': '-400.00',
            'slices-0-description': 'Lamp',
            'slices-0-fund_source': str(fund('legacy').pk),
            'slices-0-lnl_spend_category': str(category('repairs').pk),
        }
        formset = SplitFormSet(data, instance=parent, parent_transaction=parent,
                               prefix='slices')
        self.assertNotIn('is_projection', formset.forms[0].fields,
                         "the split page has no room for a column nobody changes")
        self.assertTrue(formset.is_valid(), formset.errors)
        entry = formset.save()[0]
        self.assertTrue(entry.is_projection)

    def test_a_deliberate_no_survives(self):
        parent = self._projection_line()
        form = ReconcileForm({'t-fund_source': str(fund('legacy').pk),
                              't-lnl_spend_category': str(category('repairs').pk),
                              't-audit_explanation': 'Recharged to Event Production.'},
                             parent_transaction=parent, prefix='t')
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.save().is_projection)

    def test_the_reason_is_demanded_by_name(self):
        parent = self._projection_line()
        form = ReconcileForm({'t-fund_source': str(fund('legacy').pk),
                              't-lnl_spend_category': str(category('repairs').pk)},
                             parent_transaction=parent, prefix='t')
        self.assertFalse(form.is_valid())
        self.assertIn('audit_explanation', form.errors)
        self.assertIn('315-AG', str(form.errors['audit_explanation']))


class RefundPickerTests(TestCase):
    """
    What the Refund-of dropdown actually offers, and how each option reads.

    An option that can only ever fail validation is worse than no option: it
    reads as a bug in the ledger rather than as a rule.
    """

    def setUp(self):
        self.txn = bank(op='OT-RF1', amount='-129.00', line_memo='Gaff tape')
        self.expense = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-129.00'),
            effective_date=datetime.date(2025, 9, 15), description='Gaff tape',
            fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        self.credit = bank(op='OT-RF2', amount='129.00')

    def _form(self, **kwargs):
        kwargs.setdefault('parent_transaction', self.credit)
        return AllocationForm(prefix='t', **kwargs)

    def _labels(self):
        return [label for value, label in self._form().fields['refund_of'].choices if value]

    def test_each_option_says_which_purchase_it_was(self):
        labels = self._labels()
        self.assertEqual(len(labels), 1)
        self.assertIn('Gaff tape', labels[0])
        self.assertIn('129.00', labels[0])
        self.assertNotEqual(str(labels[0]), 'Expense -129.00')

    def test_the_empty_option_explains_itself(self):
        field = self._form().fields['refund_of']
        self.assertIn('Not a refund', str(field.empty_label))

    def test_an_encumbrance_is_not_offered(self):
        """ No money has left the account, so there is none to come back. """
        ParsedTransaction.objects.create(
            amount=Decimal('-400.00'), effective_date=datetime.date(2025, 9, 15),
            description='Deposit on a console', fund_source=fund('legacy'),
            lnl_spend_category=category('equipment_noncapital'))
        self.assertEqual(len(self._labels()), 1)

    def test_a_fully_refunded_purchase_is_not_offered(self):
        ParsedTransaction.objects.create(
            parent_transaction=bank(op='OT-RF3', amount='129.00'),
            amount=Decimal('129.00'), effective_date=datetime.date(2025, 9, 20),
            refund_of=self.expense, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))
        self.assertEqual(self._labels(), [])

    def test_a_part_refunded_purchase_is_offered_and_says_what_is_left(self):
        ParsedTransaction.objects.create(
            parent_transaction=bank(op='OT-RF4', amount='29.00'),
            amount=Decimal('29.00'), effective_date=datetime.date(2025, 9, 20),
            refund_of=self.expense, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))
        labels = self._labels()
        self.assertEqual(len(labels), 1)
        self.assertIn('$100.00 left to refund', labels[0])

    def test_only_the_entry_page_offers_the_field_at_all(self):
        """
        On money coming in. A declared form field lands on every
        subclass whatever its ``Meta.fields`` says, which is why ``refund_of``
        comes in through ``field_classes``: the encumbrance and split forms
        leave it out on purpose. The queue's form does carry it, but drops it
        from a debit row (money going out is not a credit against anything)
        and offers it only on money coming in.
        """
        for cls in (ReconcileForm, EncumbranceLineForm, SplitLineForm):
            form = cls(parent_transaction=self.txn)
            self.assertNotIn('refund_of', form.fields, cls.__name__)
        self.assertIn('refund_of', self._form().fields)

    def test_an_entry_is_not_offered_as_its_own_refund(self):
        form = AllocationForm(instance=self.expense,
                              parent_transaction=self.txn, prefix='t')
        self.assertNotIn(self.expense, list(form._refundable_queryset()))
        # Money going out is no refund at all, so its page doesn't ask.
        self.assertNotIn('refund_of', form.fields)

    def test_the_picker_costs_no_query_per_option(self):
        """ Every label reads the payee off the bank line; that is one join. """
        for index in range(6):
            other = bank(op='OT-RFN%s' % index, amount='-50.00')
            ParsedTransaction.objects.create(
                parent_transaction=other, amount=Decimal('-50.00'),
                effective_date=datetime.date(2025, 9, 15), description='Thing %s' % index,
                fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        form = self._form()
        with self.assertNumQueries(1):
            [label for value, label in form.fields['refund_of'].choices if value]


class EncumbranceEventTests(TestCase):
    """
    The event an encumbrance is for.

    A sub-rental is booked before the invoice exists, so encumbering the money is
    the moment somebody knows which show it is for. The picker is declared on
    the base form, so the field has to be in ``Meta.fields`` too, or a ModelForm
    throws the choice away on save and shows an event set elsewhere as blank.
    """

    def setUp(self):
        self.event = Event2019Factory(event_name='Paper Lantern Festival')

    def _data(self, **overrides):
        data = {
            'amount': '400.00', 'description': 'Video wall',
            'fund_source': fund('legacy').pk, 'lnl_spend_category': category('event_subrental').pk,
            'linked_event': str(self.event.pk),
        }
        data.update(overrides)
        return data

    def test_the_form_offers_the_event_as_a_cost(self):
        field = EncumbranceLineForm().fields['linked_event']
        self.assertEqual(field.label, 'Incurred for event')

    def test_editing_an_encumbrance_keeps_its_event(self):
        entry = EncumbranceLineForm(data=self._data()).save()
        self.assertEqual(entry.linked_event, self.event)

        form = EncumbranceLineForm(instance=entry)
        self.assertEqual(form['linked_event'].value(), self.event.pk)
        edited = EncumbranceLineForm(data=self._data(description='Video wall hire'), instance=entry)
        self.assertTrue(edited.is_valid(), edited.errors)
        edited.save()
        entry.refresh_from_db()
        self.assertEqual(entry.description, 'Video wall hire')
        self.assertEqual(entry.linked_event, self.event)

    def test_a_reservation_for_an_event_takes_the_pass_through_category(self):
        """ The event already says what the money is for. """
        form = EncumbranceLineForm(data=self._data(lnl_spend_category=''))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().lnl_spend_category, category('event_subrental'))


class Tagged(forms.Select):
    """ A select whose options carry attributes of their own, as the fund and line pickers do. """

    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        option['attrs'].update({'data-note': 'a "quoted" & <odd> one', 'hidden': True, 'disabled': False})
        return option


class QuickSelectsTests(TestCase):
    """ ``finance.forms.QuickSelects`` draws a dropdown without the templates, and draws the same thing. """
    choices = [('', '---------'), ('Lights & sound', [(1, 'One'), (2, '<Two>')]), (3, 2026), (None, "It's none")]

    def test_it_draws_what_the_sites_template_does_to_the_character(self):
        for widget in (forms.Select, Tagged, forms.SelectMultiple):
            for chosen in (None, 2, '3', [1, 3]):
                with self.subTest(widget=widget.__name__, chosen=chosen):
                    select = widget(attrs={'class': 'form-select', 'required': True, 'disabled': False,
                                           'title': 'A "quoted" <title>'}, choices=self.choices)
                    quick = select.render('pick<', chosen, renderer=QUICK_SELECTS)
                    self.assertEqual(quick, select.render('pick<', chosen, renderer=TemplatesSetting()))
                    self.assertHTMLEqual(quick, select.render('pick<', chosen, renderer=DjangoTemplates()))

    def test_anything_else_is_drawn_as_the_site_draws_it(self):
        for widget in (forms.TextInput(), forms.CheckboxInput(), forms.Textarea(), forms.RadioSelect(choices=self.choices)):
            with self.subTest(widget=type(widget).__name__):
                self.assertEqual(widget.render('box', 1, renderer=QUICK_SELECTS),
                                 widget.render('box', 1, renderer=TemplatesSetting()))

    def test_the_forms_drawn_many_times_a_page_use_it(self):
        txn = bank(op='OT-QS1', amount='-250.00')
        request = FundingRequest.objects.create(name='A Term Films', reference='F.26.6', fiscal_year=2026)
        FRLineItem.objects.create(funding_request=request, name='Film <Rights>', amount_awarded=Decimal('5000.00'))
        split = SplitFormSet(instance=txn, parent_transaction=txn)
        lines = EncumbranceLineFormSet(instance=Encumbrance(), prefix='lines', encumbrance_date=txn.accounting_date)
        rows = [ReconcileForm(parent_transaction=txn, prefix='t'), AllocationForm(parent_transaction=txn),
                split.forms[0], split.empty_form, lines.forms[0], lines.empty_form]
        for row in rows:
            with self.subTest(form=type(row).__name__):
                self.assertIs(row.renderer, QUICK_SELECTS)
                quick = [str(row[name]) for name in row.fields]
                self.assertIn('<optgroup label="FY26 · F.26.6 A Term Films">', ''.join(quick))
                self.assertIn('Film &lt;Rights&gt;', ''.join(quick))
                row.renderer = TemplatesSetting()
                self.assertEqual(quick, [str(row[name]) for name in row.fields])
