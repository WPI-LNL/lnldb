"""
The rules each form enforces, and the ones it refuses to let a formset break.

``test_forms`` covers what the fields offer and what gets filled in. This
module covers the arbitration: the split formset's balance mandate, the
direction split that makes revenue and expense routing structurally exclusive,
and the validators that only fire on input nobody would type on purpose.

The split rules matter most. A formset is the one place several rows are
written from one submission, so a rule that lives only in ``Model.clean()`` can
be satisfied row by row and still leave the set as a whole wrong: a purchase
allocated to $900 of its $1,000, or half an expense turned into revenue.
"""
import datetime
from decimal import Decimal

from django.test import TestCase

from finance.forms import (AllocationForm, BulkReconcileForm, EncumbranceLineForm, FRLineItemForm,
                           ReconcileForm, SplitFormSet, WorkdayCSVUploadForm)
from finance.models import FRLineItem, FundingRequest, ParsedTransaction, WorkdayTransaction
from finance.tests.util import category, fund

SEP = datetime.date(2025, 9, 15)


def bank(op='OT-F1', amount='-1000.00'):
    return WorkdayTransaction.objects.create(
        operational_transaction=op, accounting_date=SEP, net_amount=Decimal(amount),
        supplier='B&H Photo',
        worktags_json={'ledger_account': '71100:Supplies', 'spend_category': 'Supplies'})


class SplitFormSetTests(TestCase):
    """
    The split mandate: the slices sum to the bank line, to the cent.

    This is the server-side half of the disabled Save button on the split page, and
    the only half that holds when the script does not run.
    """

    def setUp(self):
        self.txn = bank(amount='-1000.00')

    def _formset(self, *amounts, **kwargs):
        data = {
            'slices-TOTAL_FORMS': str(len(amounts)),
            'slices-INITIAL_FORMS': '0',
            'slices-MIN_NUM_FORMS': '0',
            'slices-MAX_NUM_FORMS': '1000',
        }
        for index, amount in enumerate(amounts):
            data.update({
                'slices-%s-amount' % index: amount,
                'slices-%s-description' % index: 'Slice %s' % index,
                'slices-%s-fund_source' % index: str(fund('legacy').pk),
                'slices-%s-lnl_spend_category' % index: str(category('consumables').pk),
            })
        data.update(kwargs)
        return SplitFormSet(data, instance=self.txn, parent_transaction=self.txn)

    def test_a_balancing_split_is_valid(self):
        self.assertTrue(self._formset('-600.00', '-400.00').is_valid())

    def test_an_under_allocated_split_names_the_remainder(self):
        formset = self._formset('-600.00', '-300.00')
        self.assertFalse(formset.is_valid())
        self.assertIn('100.00', ' '.join(formset.non_form_errors()))

    def test_an_over_allocated_split_is_refused_too(self):
        formset = self._formset('-600.00', '-600.00')
        self.assertFalse(formset.is_valid())
        self.assertIn('$200.00 too much is entered', ' '.join(formset.non_form_errors()))

    def test_amounts_are_typed_as_they_read_on_the_receipt(self):
        """ The line says which way the money went; the boxes take plain amounts. """
        formset = self._formset('600.00', '400.00')
        self.assertTrue(formset.is_valid(), formset.non_form_errors())
        self.assertEqual(sorted(f.cleaned_data['amount'] for f in formset.forms),
                         [Decimal('-600.00'), Decimal('-400.00')])

    def test_a_saved_slice_is_shown_unsigned(self):
        from finance.models import ParsedTransaction
        ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-1000.00'), fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), effective_date=SEP)
        formset = SplitFormSet(instance=self.txn, parent_transaction=self.txn)
        self.assertEqual(formset.forms[0]['amount'].value(), Decimal('1000.00'))

    def test_a_split_with_no_live_rows_is_refused(self):
        """ Deleting every slice is not a way to reconcile a line to nothing. """
        formset = self._formset()
        self.assertFalse(formset.is_valid())
        self.assertIn('at least one entry', ' '.join(formset.non_form_errors()))

    def test_deleted_rows_do_not_count_toward_the_total(self):
        formset = self._formset('-1000.00', '-999.00',
                                **{'slices-1-DELETE': 'on'})
        self.assertTrue(formset.is_valid(), formset.non_form_errors())

    def test_a_slice_cannot_flip_the_direction_of_the_line(self):
        """
        Splitting an expense into an expense and a credit would let money be
        invented: the halves would still sum to the whole. A slice typed the
        other way, revenue routing and all, is just more of the expense.
        """
        from finance.models import RevenueSource
        formset = self._formset(
            '-1400.00', '400.00',
            **{'slices-1-fund_source': str(fund('legacy').pk),
               'slices-1-lnl_spend_category': '',
               # A source that names no fund of its own, so Legacy is allowed.
               'slices-1-non_event_revenue_type': str(
                   RevenueSource.objects.get(slug='donations').pk)})
        self.assertFalse(formset.is_valid())
        flipped = formset.forms[1]
        self.assertEqual(flipped.cleaned_data['amount'], Decimal('-400.00'))
        self.assertNotIn('non_event_revenue_type', flipped.fields)
        self.assertIn('$800.00 too much is entered', ' '.join(formset.non_form_errors()))

    def test_a_revenue_line_splits_into_revenue(self):
        self.txn = bank(op='OT-F2', amount='700.00')
        data = {
            'slices-TOTAL_FORMS': '2',
            'slices-INITIAL_FORMS': '0',
            'slices-MIN_NUM_FORMS': '0',
            'slices-MAX_NUM_FORMS': '1000',
        }
        from finance.models import RevenueSource
        # Names no fund of its own, so the slices may go into Legacy.
        source = RevenueSource.objects.get(slug='donations')
        for index, amount in enumerate(('400.00', '300.00')):
            data.update({
                'slices-%s-amount' % index: amount,
                'slices-%s-description' % index: 'Slice %s' % index,
                'slices-%s-non_event_revenue_type' % index: str(source.pk),
                'slices-%s-fund_source' % index: str(fund('legacy').pk),
            })
        formset = SplitFormSet(data, instance=self.txn, parent_transaction=self.txn)
        self.assertTrue(formset.is_valid(), formset.errors or formset.non_form_errors())

    def test_an_untouched_blank_row_is_ignored(self):
        """ The split page ships two spare rows; leaving one alone is the normal case. """
        formset = self._formset('-1000.00', '',
                                **{'slices-1-description': '',
                                   'slices-1-fund_source': '',
                                   'slices-1-lnl_spend_category': ''})
        self.assertTrue(formset.is_valid(),
                        formset.errors or formset.non_form_errors())

    def test_field_errors_stop_the_balance_check_from_also_firing(self):
        """ One problem, one message: the balance is meaningless until it parses. """
        formset = self._formset('not a number')
        self.assertFalse(formset.is_valid())
        self.assertEqual(formset.non_form_errors(), [])


class DirectionRuleTests(TestCase):
    """
    Revenue routing and expense routing are mutually exclusive, and the forms
    make that structural by removing the fields rather than validating them.
    """

    def test_an_expense_form_has_no_revenue_type(self):
        form = ReconcileForm(parent_transaction=bank(amount='-500.00'), prefix='t')
        self.assertNotIn('non_event_revenue_type', form.fields)
        self.assertIn('fund_source', form.fields)

    def test_a_revenue_form_has_a_fund_but_no_category(self):
        """ Money goes into a fund as surely as it comes out of one. """
        form = ReconcileForm(parent_transaction=bank(op='OT-F3', amount='500.00'), prefix='t')
        self.assertIn('fund_source', form.fields)
        self.assertNotIn('lnl_spend_category', form.fields)
        self.assertIn('non_event_revenue_type', form.fields)

    def test_an_event_may_be_named_on_either_side(self):
        """
        On revenue it means "this is what the show earned"; on an expense, "this
        cost was incurred for it": a sub-rental billed straight through.
        """
        expense = ReconcileForm(parent_transaction=bank(op='OT-F4', amount='-500.00'),
                                prefix='t')
        revenue = ReconcileForm(parent_transaction=bank(op='OT-F5', amount='500.00'),
                                prefix='t')
        self.assertIn('linked_event', expense.fields)
        self.assertIn('linked_event', revenue.fields)
        self.assertEqual(expense.fields['linked_event'].label, 'Incurred for event')

    def test_the_cross_year_tick_box_goes_with_the_picker_it_widens(self):
        revenue = ReconcileForm(parent_transaction=bank(op='OT-F6', amount='500.00'),
                                prefix='t')
        self.assertNotIn('allow_cross_year_fr', revenue.fields)

    def test_an_encumbrance_is_always_an_expense(self):
        """ It sets money aside for a purchase; there is no revenue reading. """
        form = EncumbranceLineForm()
        self.assertNotIn('non_event_revenue_type', form.fields)
        self.assertIn('fund_source', form.fields)

    def test_an_encumbrance_normalizes_the_sign(self):
        form = EncumbranceLineForm(data={
            'amount': '75.00', 'description': 'Gaff tape run',
            'fund_source': str(fund('legacy').pk),
            'lnl_spend_category': str(category('consumables').pk)})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['amount'], Decimal('-75.00'))

    def test_a_negative_encumbrance_stays_negative(self):
        form = EncumbranceLineForm(data={
            'amount': '-75.00', 'description': 'Gaff tape run',
            'fund_source': str(fund('legacy').pk),
            'lnl_spend_category': str(category('consumables').pk)})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['amount'], Decimal('-75.00'))


class FundAndFundingRequestTests(TestCase):
    """
    A fund drawing on a specific award has to name the line it burns down, and
    no other fund may name one. Said field by field rather than as a model error.
    """

    def setUp(self):
        self.txn = bank(op='OT-F7', amount='-500.00')
        self.request = FundingRequest.objects.create(
            name='A Term Films', reference='F.26.6', fiscal_year=2026)
        self.line = FRLineItem.objects.create(
            funding_request=self.request, name='Film Rights',
            amount_awarded=Decimal('5000.00'))

    def _form(self, **data):
        payload = {'fund_source': str(fund('legacy').pk),
                   'lnl_spend_category': str(category('consumables').pk)}
        payload.update(data)
        return ReconcileForm(payload, parent_transaction=self.txn, prefix='t')

    def test_award_money_must_name_its_line(self):
        form = self._form(**{'t-fund_source': str(fund('sga_fr').pk)})
        form = ReconcileForm({'t-fund_source': str(fund('sga_fr').pk),
                              't-lnl_spend_category': str(category('consumables').pk)},
                             parent_transaction=self.txn, prefix='t')
        self.assertFalse(form.is_valid())
        self.assertIn('fr_line_target', form.errors)

    def test_another_fund_may_not_name_a_line(self):
        form = ReconcileForm({'t-fund_source': str(fund('legacy').pk),
                              't-lnl_spend_category': str(category('consumables').pk),
                              't-fr_line_target': str(self.line.pk)},
                             parent_transaction=self.txn, prefix='t')
        self.assertFalse(form.is_valid())
        self.assertIn('fr_line_target', form.errors)

    def test_crossing_fiscal_years_needs_the_tick_box(self):
        """ Legal now and then, far more often a mistake, and it corrupts two years. """
        old = FundingRequest.objects.create(name='Last Year', reference='F.25.1',
                                            fiscal_year=2025)
        old_line = FRLineItem.objects.create(funding_request=old, name='Rights',
                                             amount_awarded=Decimal('100.00'))
        form = ReconcileForm({'t-fund_source': str(fund('sga_fr').pk),
                              't-lnl_spend_category': str(category('consumables').pk),
                              't-fr_line_target': str(old_line.pk)},
                             parent_transaction=self.txn, prefix='t')
        self.assertFalse(form.is_valid())
        self.assertIn('FY25', ' '.join(form.errors['fr_line_target']))

    def test_an_entrys_year_is_the_date_being_saved(self):
        entry = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-500.00'), effective_date=datetime.date(2026, 6, 20),
            fund_source=fund('sga_fr'), lnl_spend_category=category('consumables'), fr_line_target=self.line)

        def errors(day):
            form = AllocationForm({'amount': '-500.00', 'effective_date': day, 'description': 'Rights',
                                   'fund_source': str(fund('sga_fr').pk), 'fr_line_target': str(self.line.pk),
                                   'lnl_spend_category': str(category('consumables').pk)}, instance=entry)
            form.is_valid()
            entry.refresh_from_db()
            return ' '.join(form.errors.get('fr_line_target', []))
        self.assertIn('FY27 spending', errors('2026-07-02'))
        ParsedTransaction.objects.filter(pk=entry.pk).update(effective_date=datetime.date(2026, 7, 2))
        entry.refresh_from_db()
        self.assertEqual(errors('2026-06-28'), '')

    def test_ticking_the_box_allows_it(self):
        old = FundingRequest.objects.create(name='Last Year', reference='F.25.1',
                                            fiscal_year=2025)
        old_line = FRLineItem.objects.create(funding_request=old, name='Rights',
                                             amount_awarded=Decimal('900.00'))
        form = ReconcileForm({'t-fund_source': str(fund('sga_fr').pk),
                              't-lnl_spend_category': str(category('consumables').pk),
                              't-fr_line_target': str(old_line.pk),
                              't-allow_cross_year_fr': 'on'},
                             parent_transaction=self.txn, prefix='t')
        self.assertTrue(form.is_valid(), form.errors)


class FRLineItemFormTests(TestCase):
    """ The award lines entered when a funding request is recorded. """

    def setUp(self):
        self.request = FundingRequest.objects.create(name='A Term Films', fiscal_year=2026)

    def test_a_line_is_accepted(self):
        form = FRLineItemForm({'name': 'Film Rights', 'amount_awarded': '500.00',
                               'sort_order': '0'})
        self.assertTrue(form.is_valid(), form.errors)

    def test_a_negative_award_is_refused(self):
        """ An award is money granted; a negative one is a typed minus sign. """
        form = FRLineItemForm({'name': 'Film Rights', 'amount_awarded': '-500.00',
                               'sort_order': '0'})
        self.assertFalse(form.is_valid())
        self.assertIn('amount_awarded', form.errors)


class UploadFormTests(TestCase):
    """ What is refused before the importer is asked to read anything. """

    def _file(self, name, size=10):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return SimpleUploadedFile(name, b'x' * size, content_type='text/csv')

    def test_the_formats_workday_exports_are_accepted(self):
        for name in ('journal.csv', 'journal.tsv', 'journal.txt', 'journal.xlsx',
                     'journal.xlsm'):
            form = WorkdayCSVUploadForm({}, {'csv_file': self._file(name)})
            self.assertTrue(form.is_valid(), name)

    def test_another_kind_of_file_is_named_rather_than_parsed(self):
        form = WorkdayCSVUploadForm({}, {'csv_file': self._file('report.docx')})
        self.assertFalse(form.is_valid())
        self.assertIn('neither a CSV nor an .xlsx', ' '.join(form.errors['csv_file']))

    def test_an_implausibly_large_file_is_refused(self):
        """ A journal export is tens of kilobytes; 15 MB is a different file. """
        form = WorkdayCSVUploadForm({}, {'csv_file': self._file('journal.csv',
                                                                size=16 * 1024 * 1024)})
        self.assertFalse(form.is_valid())
        self.assertIn('larger than 15 MB', ' '.join(form.errors['csv_file']))


class BulkReconcileFormTests(TestCase):
    """ The queue's bulk bar. Expense routing only; see the view for why. """

    def test_a_fund_is_required(self):
        form = BulkReconcileForm({'selected': '1'})
        self.assertFalse(form.is_valid())
        self.assertIn('fund_source', form.errors)

    def test_the_category_and_project_are_optional(self):
        form = BulkReconcileForm({'selected': '1',
                                  'fund_source': str(fund('legacy').pk)})
        self.assertTrue(form.is_valid(), form.errors)

    def test_the_selection_is_parsed_into_ids(self):
        form = BulkReconcileForm({'selected': '3,1,notanid,,2',
                                  'fund_source': str(fund('legacy').pk)})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.selected_ids, [3, 1, 2])

    def test_an_empty_selection_parses_to_nothing(self):
        form = BulkReconcileForm({'selected': '',
                                  'fund_source': str(fund('legacy').pk)})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.selected_ids, [])

    def test_every_control_carries_the_bootstrap_class(self):
        """
        The bar is dark and sets a color; a control that inherits it keeps its
        own light background and comes out white on white.

        The tick box is the exception, and the one widget the class would
        actively damage: ``form-control`` is a full-width block.
        """
        form = BulkReconcileForm()
        for name, field in form.fields.items():
            if name in ('selected', 'allow_cross_year_fr'):
                continue
            classes = field.widget.attrs.get('class', '').split()
            self.assertTrue({'form-control', 'form-select'} & set(classes), name)

    def test_the_tick_box_is_left_unstyled(self):
        form = BulkReconcileForm()
        classes = form.fields['allow_cross_year_fr'].widget.attrs.get('class', '')
        self.assertNotIn('form-control', classes)
        self.assertNotIn('form-select', classes)


class BulkReconcileFundingRequestTests(TestCase):
    """
    Charging a whole selection to one award.

    A funding request is spent the same way Legacy is (as a dozen invoice
    lines on one export) so the bar offers FR money and a line
    to charge it to. The pairing rule between them is the one thing the other
    bulk fields have no equivalent of, and it is enforced twice: here, against
    the box the Treasurer has to change, and again per row in the view.
    """

    def setUp(self):
        self.request = FundingRequest.objects.create(
            name='A Term Films', reference='F.26.6', fiscal_year=2026)
        self.line = FRLineItem.objects.create(
            funding_request=self.request, name='Film Rights',
            amount_awarded=Decimal('5000.00'))

    def _form(self, **data):
        payload = {'selected': '1'}
        payload.update(data)
        return BulkReconcileForm(payload)

    def test_the_funding_request_fund_is_offered(self):
        """ It used to be left out, for want of anywhere to name the line. """
        form = BulkReconcileForm()
        offered = [f.slug for f in form.fields['fund_source'].queryset]
        self.assertIn('sga_fr', offered)
        self.assertIn('sga_budget', offered)

    def test_fr_money_has_to_name_a_line(self):
        form = self._form(fund_source=str(fund('sga_fr').pk))
        self.assertFalse(form.is_valid())
        self.assertIn('fr_line_target', form.errors)

    def test_fr_money_with_a_line_is_accepted(self):
        form = self._form(fund_source=str(fund('sga_fr').pk),
                          fr_line_target=str(self.line.pk))
        self.assertTrue(form.is_valid(), form.errors)

    def test_a_line_without_fr_money_is_refused(self):
        """ An FR balance must not move without an award behind it. """
        form = self._form(fund_source=str(fund('legacy').pk),
                          fr_line_target=str(self.line.pk))
        self.assertFalse(form.is_valid())
        self.assertIn('fr_line_target', form.errors)

    def test_a_closed_request_is_not_offered(self):
        self.request.closed = True
        self.request.save()
        form = BulkReconcileForm()
        self.assertNotIn(self.line, form.fields['fr_line_target'].queryset)

    def test_every_open_year_is_offered(self):
        """
        A selection has no one fiscal year to narrow to, so the picker offers
        them all and each request's heading leads with its year. The view checks the year
        row by row.
        """
        old = FundingRequest.objects.create(name='Last Year', reference='F.25.1',
                                            fiscal_year=2025)
        old_line = FRLineItem.objects.create(funding_request=old, name='Rights',
                                             amount_awarded=Decimal('100.00'))
        offered = list(BulkReconcileForm().fields['fr_line_target'].queryset)
        self.assertIn(old_line, offered)
        self.assertIn(self.line, offered)
