"""
What the finance forms do with input nobody types on purpose, and with a
sign typed the other way round.

A hand-altered post, a date typed with the wrong year and a box that is off
the screen must each end as an error beside a box or as nothing at all, never
as a server error or a save the page then can't open.
"""
import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from events.tests.generators import Event2019Factory, OrgFactory
from finance.billing_forms import BillingEmailForm, MultiBillChargeForm, MultiBillForm
from finance.checks import take_checks
from finance.forms import (AllocationForm, BulkActionForm, BulkEncumbranceForm, BulkReconcileForm,
                           EncumbranceLineForm, FRLineItemForm, FundingRequestForm, ReconcileForm, SplitFormSet)
from finance.models import (Billing, FRLineItem, FundingRequest, MultiBilling, MultiBillingCharge, ParsedTransaction,
                            TransactionStatus, WorkdayTransaction)
from finance.tests.util import category, fund, revenue_source

SEP = datetime.date(2025, 9, 15)
#: Longer than any id, and longer than Python will read as a number at all.
TOO_LONG, FAR_TOO_LONG = '9' * 26, '9' * 5000


def bank(amount, op='OT-E1'):
    return WorkdayTransaction.objects.create(
        operational_transaction=op, accounting_date=SEP, net_amount=Decimal(amount), supplier='Tape Supply Co',
        worktags_json={'ledger_account': '71100:Supplies', 'spend_category': 'Supplies'})


def expense(txn, **values):
    return ParsedTransaction.objects.create(
        parent_transaction=txn, amount=txn.net_amount, effective_date=SEP, description='Gaff tape',
        fund_source=fund('legacy'), lnl_spend_category=category('consumables'), **values)


class TickedRowIdsTests(TestCase):
    """ The bulk bars and the multi-bill form read ticked rows from the post, where anything can be sent. """

    def test_a_bulk_bar_drops_what_is_no_rows_id(self):
        selected = ','.join(['5', 'abc', TOO_LONG, FAR_TOO_LONG, '\u00b2', ' 7 ', '-1', '1.0', ''])
        for form in (BulkActionForm({'selected': selected, 'action': 'status', 'status': 'pending'}),
                     BulkReconcileForm({'selected': selected, 'fund_source': str(fund('legacy').pk)}),
                     BulkEncumbranceForm({'selected': selected})):
            with self.subTest(form=type(form).__name__):
                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.selected_ids, [5, 7])

    def test_the_ids_a_bulk_bar_keeps_can_be_looked_up(self):
        form = BulkActionForm({'selected': TOO_LONG, 'action': 'status', 'status': 'pending'})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(list(ParsedTransaction.objects.filter(pk__in=form.selected_ids)), [])

    def test_a_multibill_refuses_an_event_id_too_long_to_be_one(self):
        gala = Event2019Factory.create(event_name='Gala', reviewed=True, billed_in_bulk=True)
        for odd in (TOO_LONG, FAR_TOO_LONG):
            with self.subTest(digits=len(odd)):
                form = MultiBillForm({'events': [str(gala.pk), odd], 'date_billed': '2026-09-01'},
                                     instance=MultiBilling())
                self.assertFalse(form.is_valid())
                self.assertIn('is not a valid value', ' '.join(form.errors['events']))

    def test_a_bill_email_refuses_a_client_id_too_long_to_be_one(self):
        gala = Event2019Factory.create(event_name='Gala', reviewed=True)
        gala.org.add(OrgFactory.create(name='Ball Committee', exec_email='ball@example.invalid'))
        bill = Billing.objects.create(event=gala, amount=Decimal('100.00'), date_billed=timezone.localdate())
        form = BillingEmailForm(bill, {'subject': 'Bill', 'message': 'Bill', 'email_to_orgs': [TOO_LONG]})
        self.assertFalse(form.is_valid())
        self.assertIn('is not a valid value', ' '.join(form.errors['email_to_orgs']))

    def test_a_request_refuses_a_year_too_long_to_read(self):
        for odd in (TOO_LONG, FAR_TOO_LONG, '\u00b2'):
            with self.subTest(digits=len(odd)):
                form = FundingRequestForm({'name': 'Fall films', 'fiscal_year': odd})
                self.assertFalse(form.is_valid())
                self.assertIn('fiscal_year', form.errors)


class FarOffDateTests(TestCase):
    """ An entry dated in a year with no year before or after it still opens, so the date can be put right. """

    def test_the_entry_page_and_the_split_page_build_their_forms(self):
        txn = bank('-120.00')
        entry = expense(txn)
        for day in (datetime.date(1, 1, 1), datetime.date(2, 6, 30), datetime.date(9999, 12, 31)):
            with self.subTest(day=day):
                ParsedTransaction.objects.filter(pk=entry.pk).update(effective_date=day)
                entry.refresh_from_db()
                form = AllocationForm(instance=entry, parent_transaction=txn)
                self.assertEqual(list(form.fields['refund_of'].queryset), [])
                self.assertEqual(len(SplitFormSet(instance=txn, parent_transaction=txn).forms), 1)

    def test_the_date_can_then_be_put_right(self):
        txn = bank('-120.00')
        entry = expense(txn, status=TransactionStatus.SETTLED)
        ParsedTransaction.objects.filter(pk=entry.pk).update(effective_date=datetime.date(1, 1, 1))
        entry.refresh_from_db()
        form = AllocationForm({'amount': '-120.00', 'effective_date': '2025-09-15', 'description': 'Gaff tape',
                               'fund_source': str(fund('legacy').pk),
                               'lnl_spend_category': str(category('consumables').pk)},
                              instance=entry, parent_transaction=txn)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().effective_date, SEP)


class EntryPageSignTests(TestCase):
    """
    The entry page takes an amount with either sign for an entry on a Workday
    line, as the split page does: the line says which way the money went.
    """

    def _post(self, entry, txn, amount, **boxes):
        data = {'amount': amount, 'effective_date': '2025-09-15', 'description': 'Gaff tape',
                'fund_source': str(fund('legacy').pk)}
        data.update(boxes)
        return AllocationForm(data, instance=entry, parent_transaction=txn)

    def test_an_expense_typed_without_its_minus_stays_an_expense(self):
        txn = bank('-120.00')
        form = self._post(expense(txn, status=TransactionStatus.SETTLED), txn, '120.00',
                          lnl_spend_category=str(category('consumables').pk))
        # The boxes an expense has are still on the form, so what was picked in them comes back.
        self.assertIn('lnl_spend_category', form.fields)
        self.assertIn('fr_line_target', form.fields)
        self.assertNotIn('non_event_revenue_type', form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.amount, Decimal('-120.00'))
        self.assertEqual(saved.lnl_spend_category, category('consumables'))

    def test_money_in_typed_with_a_minus_stays_money_in(self):
        txn = bank('50.00', op='OT-E2')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal('50.00'), effective_date=SEP, description='Donation',
            fund_source=fund('legacy'), non_event_revenue_type=revenue_source('donations'),
            status=TransactionStatus.SETTLED)
        form = self._post(entry, txn, '-50.00', non_event_revenue_type=str(revenue_source('donations').pk))
        self.assertIn('non_event_revenue_type', form.fields)
        self.assertNotIn('lnl_spend_category', form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().amount, Decimal('50.00'))

    def test_a_refund_on_money_in_is_still_a_refund(self):
        """ Read as revenue, it lost the purchase it gives back to and that purchase's spend category. """
        purchase = expense(bank('-80.00', op='OT-E6'), status=TransactionStatus.SETTLED)
        txn = bank('30.00', op='OT-E7')
        entry = ParsedTransaction.objects.create(
            parent_transaction=txn, amount=Decimal('30.00'), effective_date=SEP, description='Tape sent back',
            fund_source=fund('legacy'), refund_of=purchase, status=TransactionStatus.SETTLED)
        form = self._post(entry, txn, '30.00', refund_of=str(purchase.pk))
        self.assertNotIn('non_event_revenue_type', form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual((saved.amount, saved.refund_of, saved.lnl_spend_category),
                         (Decimal('30.00'), purchase, purchase.lnl_spend_category))

    def test_an_entry_saved_against_its_line_keeps_its_own_sign(self):
        """ A credit netted off a bill, and a fee kept out of a deposit: the page can still correct their words. """
        purchase = expense(bank('-80.00', op='OT-E3'), status=TransactionStatus.SETTLED)
        bill, deposit = bank('-120.00', op='OT-E4'), bank('120.00', op='OT-E5')
        routing = {'fund_source': fund('legacy'), 'effective_date': SEP, 'description': 'Gaff'}
        credit = ParsedTransaction.objects.create(
            parent_transaction=bill, amount=Decimal('30.00'), refund_of=purchase, **routing)
        fee = ParsedTransaction.objects.create(
            parent_transaction=deposit, amount=Decimal('-30.00'), lnl_spend_category=category('consumables'), **routing)
        for entry, amount, boxes in ((credit, '30.00', {'refund_of': str(purchase.pk)}),
                                     (fee, '-30.00', {'lnl_spend_category': str(category('consumables').pk)})):
            with self.subTest(amount=amount):
                form = self._post(entry, entry.parent_transaction, amount, **boxes)
                self.assertTrue(form.is_valid(), form.errors)
                saved = form.save()
                self.assertEqual((saved.amount, saved.description), (Decimal(amount), 'Gaff tape'))

    def test_a_wrong_amount_is_still_refused(self):
        txn = bank('-120.00')
        form = self._post(expense(txn, status=TransactionStatus.SETTLED), txn, '100.00',
                          lnl_spend_category=str(category('consumables').pk))
        self.assertFalse(form.is_valid())
        self.assertIn('add up', ' '.join(form.non_field_errors()))


class MoneyTakenBackHintTests(TestCase):
    """
    SGA money spent without a line: the check names the box for money SGA took
    back as the pages label it, and only where there is one.
    """

    def said(self, form):
        self.assertFalse(form.is_valid())
        return str(form.errors['fr_line_target'].as_data()[0].message)

    def test_the_box_is_called_what_the_pages_call_it(self):
        txn = bank('-120.00')
        for slug, attribute in (('sga_fr', None), ('sga_budget', 'data-budget-label')):
            with self.subTest(fund=slug):
                form = ReconcileForm({'fund_source': str(fund(slug).pk)}, parent_transaction=txn)
                box = form.fields['funding_request']
                name = box.widget.attrs[attribute] if attribute else box.label
                self.assertIn('under “%s” instead' % name, self.said(form))
                with self.assertRaises(ValidationError) as caught:  # the model's copy, which the bulk bars show
                    ParsedTransaction(parent_transaction=txn, amount=Decimal('-120.00'), effective_date=SEP,
                                      fund_source=fund(slug)).full_clean()
                self.assertIn('under “%s” instead' % name, str(caught.exception.message_dict['fr_line_target']))

    def test_an_encumbrance_has_no_such_box(self):
        form = EncumbranceLineForm({'amount': '50.00', 'description': 'Lamps', 'fund_source': str(fund('sga_fr').pk),
                                    'lnl_spend_category': str(category('consumables').pk)})
        self.assertNotIn('taking money back', self.said(form))


class NegativeApprovalTests(TestCase):

    def test_below_zero_is_refused_at_once_on_a_line_with_money_on_it(self):
        """ It came back as "saves it overspent, save anyway?", and only then as an amount that can't be. """
        request = FundingRequest.objects.create(name='Fall films', fiscal_year=2026)
        line = FRLineItem.objects.create(funding_request=request, name='Tape', amount_awarded=Decimal('500.00'))
        ParsedTransaction.objects.create(
            parent_transaction=bank('-120.00'), amount=Decimal('-120.00'), effective_date=SEP, fr_line_target=line,
            fund_source=fund('sga_fr'), lnl_spend_category=category('consumables'))
        form = FRLineItemForm({'name': 'Tape', 'amount_awarded': '-5.00', 'sort_order': '0'}, instance=line)
        self.assertFalse(form.is_valid())
        self.assertEqual(take_checks(form), [])
        self.assertEqual(form.errors['amount_awarded'], ['Ensure this value is greater than or equal to 0.00.'])
        # Denied after the money was spent is still the Treasurer's to say.
        denied = FRLineItemForm({'name': 'Tape', 'amount_awarded': '0', 'sort_order': '0'}, instance=line)
        self.assertFalse(denied.is_valid())
        self.assertEqual([tripped.rule for tripped in take_checks(denied)], ['approved-below-spent'])


class ChargeBoxesOffScreenTests(TestCase):
    """
    The multi-bill charge form shows only the boxes of the kind chosen, and
    still posts the rest. What a box off the screen holds can't stop the save:
    its error would be off the screen too.
    """

    def setUp(self):
        self.bill = MultiBilling.objects.create(name='Fall films', amount=Decimal('0.00'),
                                                date_billed=timezone.localdate())

    def _form(self, **boxes):
        return MultiBillChargeForm(dict({'description': 'Late fee'}, **boxes),
                                   instance=MultiBillingCharge(multibilling=self.bill))

    def test_a_percentage_saves_with_the_quantity_and_price_boxes_left_wrong(self):
        form = self._form(kind='percent', percent='10', quantity='', unit_price='12.345')
        self.assertTrue(form.is_valid(), form.errors)
        charge = form.save()
        self.assertEqual((charge.percent, charge.quantity, charge.unit_price), (Decimal('10'), 1, None))

    def test_a_priced_charge_saves_with_the_percent_box_left_wrong(self):
        form = self._form(kind='oneoff', quantity='2', unit_price='5.00', percent='1000')
        self.assertTrue(form.is_valid(), form.errors)
        charge = form.save()
        self.assertEqual((charge.percent, charge.quantity, charge.unit_price), (None, 2, Decimal('5.00')))

    def test_the_boxes_on_screen_are_still_checked(self):
        self.assertIn('percent', self._form(kind='percent', percent='12.345', quantity='1').errors)
        self.assertIn('quantity', self._form(kind='oneoff', quantity='', unit_price='5.00').errors)
        self.assertIn('unit_price', self._form(kind='rental', quantity='1', unit_price='1,5').errors)
