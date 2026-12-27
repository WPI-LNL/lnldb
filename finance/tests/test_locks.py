"""
Changes to the books take turns (``finance/locks.py``).

SQLite has no row locks, so nothing here runs two requests at once. What it checks instead is the half that code can get
wrong: that every page which changes money takes the lock, and that it reads the figures after the wait and not before.
:meth:`TakingTurnsTestCase.while_waiting` puts somebody else's change exactly there: it happens the moment the page asks
for the lock, as it would for whoever comes second.
"""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from finance import urls
from finance.encumbrances import draw_from_encumbrance, put_back_on_encumbrance
from finance.locks import locks_books
from finance.models import (Billing, BalanceCheckpoint, FiscalYearClose, FundingRequest, FundTransfer,
                            MultiBilling, MultiBillingCharge, NoBillNeeded, ParsedTransaction, TransactionStatus)
from finance.tests.test_billing import blank_page
from finance.tests.test_billing_page import bill, multibill, show
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, encumbrance, fund

#: Pages that don't take the lock, and why they needn't.
CHANGE_NO_FIGURES = {
    # They only show things.
    'dashboard', 'ledger', 'queue', 'suggestions', 'receipt', 'projects', 'projects-detail', 'events', 'balances',
    'fr-list', 'fr-detail', 'reports', 'report', 'billing', 'multibill-list', 'multibill-detail', 'multibill-pdf',
    'multibill-sent-pdf',
    # An import adds Workday's lines and works nothing out from the books. The database refuses the same line twice.
    'upload', 'upload-confirm',
    # Copies of what a report said, which no figure is worked out from.
    'keep', 'kept', 'delete-kept',
    # Names, and a count of students, that no figure is worked out from; and an email of a bill as it is.
    'project-new', 'project-edit', 'budget-report-save', 'bill-email',
}
#: These take it themselves, once they have checked the permission or read the file. See BillPagesTakeTurnsTests, and
#: ``test_purchase_orders`` for the last.
IN_THE_VIEW = {'bill-new', 'bill-edit', 'bill-delete', 'multibill-delete', 'multibill-email', 'po-review'}


def takes_the_lock(view):
    """ Whether ``locks_books`` is anywhere among a view's decorators. """
    ours = locks_books(lambda request: None).__code__
    while view is not None:
        if getattr(view, '__code__', None) is ours:
            return True
        view = getattr(view, '__wrapped__', None)
    return False


class EveryChangeTakesTheLockTests(SimpleTestCase):

    def test_every_finance_page_takes_the_lock_or_says_why_not(self):
        without = {pattern.name for pattern in urls.urlpatterns if not takes_the_lock(pattern.callback)}
        self.assertEqual(without, CHANGE_NO_FIGURES | IN_THE_VIEW)

    def test_looking_at_a_page_does_not_wait(self):
        with mock.patch('finance.locks.lock_books') as lock:
            locks_books(lambda request: None)(mock.Mock(method='GET'))
        lock.assert_not_called()


class AdminTakesTheLockTests(TestCase):

    def test_saving_and_deleting_in_the_admin_take_it_too(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            username='root', email='root@example.com', password='x'))
        for model in (Billing, BalanceCheckpoint, FiscalYearClose, FundingRequest, FundTransfer, MultiBilling,
                      ParsedTransaction):
            at = 'admin:%s_%s_' % (model._meta.app_label, model._meta.model_name)
            for url in (reverse(at + 'change', args=[1]), reverse(at + 'delete', args=[1]), reverse(at + 'changelist'),
                        reverse(at + 'revision', args=[1, 1]), reverse(at + 'recover', args=[1])):
                with self.subTest(url), mock.patch('finance.locks.lock_books') as lock:
                    self.client.get(url)
                    lock.assert_not_called()
                    self.client.post(url)
                    lock.assert_called()


class TakingTurnsTestCase(FinanceViewTestCase):

    def while_waiting(self, change, where='finance.locks'):
        """ ``change`` is what somebody else saves while the next page posted waits its turn. """
        return mock.patch('%s.lock_books' % where, side_effect=change)


class SettlingTakesTurnsTests(TakingTurnsTestCase):

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger')
        self.header = encumbrance('Gear order', datetime.date(2025, 8, 1))
        self.encumbered = ParsedTransaction.objects.create(
            encumbrance=self.header, amount=Decimal('-500.00'), status=TransactionStatus.PENDING,
            effective_date=self.header.logged_on, description='Gear order', fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))
        self.first, self.second = self.make_txn('OT-1', '-300.00'), self.make_txn('OT-2', '-300.00')

    def line(self):
        """ The encumbrance's open line, as it is now. """
        return self.header.open_lines().first()

    def match(self, txn):
        draw_from_encumbrance(self.line(), txn, self.user)

    def settle(self, txn):
        ParsedTransaction.objects.create(
            parent_transaction=txn, amount=txn.net_amount, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'), description='Settled first')

    def total(self):
        """ What the encumbrance's lines, open and matched, come to: always what was encumbered. """
        return sum(self.header.lines.values_list('amount', flat=True))

    def test_a_match_draws_on_what_the_one_before_left(self):
        with self.while_waiting(lambda: self.match(self.first)):
            self.client.post(reverse('finance:match-encumbrance', args=[self.second.pk]),
                             {'encumbrance': self.encumbered.pk})
        self.assertEqual((self.first.allocated_amount, self.second.allocated_amount),
                         (Decimal('-300.00'), Decimal('-200.00')))
        self.assertIsNone(self.line())

    def test_a_bulk_match_draws_on_what_the_one_before_left(self):
        with self.while_waiting(lambda: self.match(self.first)):
            self.client.post(reverse('finance:bulk-match-encumbrance'),
                             {'selected': str(self.second.pk), 'encumbrance': self.encumbered.pk})
        self.assertEqual((self.second.allocated_amount, self.total()), (Decimal('-200.00'), Decimal('-500.00')))

    def test_a_line_settled_meanwhile_is_not_settled_again(self):
        row = 'txn%s-' % self.first.pk
        with self.while_waiting(lambda: self.settle(self.first)):
            answer = self.client.post(reverse('finance:reconcile', args=[self.first.pk]), {
                row + 'fund_source': fund('legacy').pk, row + 'lnl_spend_category': category('consumables').pk,
            }, headers={'x-requested-with': 'XMLHttpRequest'})
        self.assertEqual(answer.status_code, 409)
        self.assertEqual(self.first.allocated_amount, Decimal('-300.00'))

    def test_a_split_leaves_out_nothing_already_on_the_line(self):
        """ The page adds up only the entries on it, so one written since has to stop the save. """
        rows = {'slices-TOTAL_FORMS': '2', 'slices-INITIAL_FORMS': '0'}
        for index, amount in enumerate(('100.00', '200.00')):
            rows.update({'slices-%s-amount' % index: amount, 'slices-%s-description' % index: 'Part',
                         'slices-%s-fund_source' % index: fund('legacy').pk,
                         'slices-%s-lnl_spend_category' % index: category('consumables').pk})
        url = reverse('finance:txn-detail', args=[self.first.pk])
        self.client.post(url, rows)
        self.assertEqual(self.first.slices.count(), 2)
        answer = self.client.post(url, rows)  # the same page posted twice
        self.assertContains(answer, 'has entries that weren&#x27;t here when you opened the page')
        self.assertEqual((self.first.slices.count(), self.first.allocated_amount), (2, Decimal('-300.00')))

    def test_two_matches_undone_both_go_back(self):
        small = self.make_txn('OT-3', '-100.00'), self.make_txn('OT-4', '-100.00')
        for undo in (lambda txn: self.client.post(reverse('finance:unreconcile', args=[txn.pk])),
                     lambda txn: self.client.post(reverse('finance:entry-delete', args=[txn.slices.get().pk]))):
            for txn in small:
                self.match(txn)
            with self.while_waiting(lambda: put_back_on_encumbrance(small[0].slices.get())):
                undo(small[1])
            self.assertEqual(self.line().amount, Decimal('-500.00'))

    def test_a_page_left_open_does_not_write_an_old_amount_back(self):
        """ The encumbrance's page and the entry's own page both send the amount they were drawn with. """
        page = {'description': 'Gear order', 'lines-TOTAL_FORMS': '1', 'lines-INITIAL_FORMS': '1',
                'lines-0-id': self.encumbered.pk, 'lines-0-amount': '500.00', 'lines-0-description': 'Cables',
                'lines-0-fund_source': fund('legacy').pk, 'lines-0-lnl_spend_category': category('consumables').pk}
        own = {'amount': '-500.00', 'effective_date': '2025-08-01', 'description': 'Cables',
               'fund_source': fund('legacy').pk, 'lnl_spend_category': category('consumables').pk}
        edits = ((reverse('finance:encumbrance-edit', args=[self.header.pk]), page, 'lines-0-amount_seen'),
                 (reverse('finance:entry-detail', args=[self.encumbered.pk]), own, 'amount_seen'))
        for url, data, seen in edits:
            self.assertContains(self.client.get(url), 'name="%s" value="-500.00"' % seen)
            self.assertEqual(self.client.post(url, dict(data, **{seen: '-500.00'})).status_code, 302)
            # Save clicked twice: the second finds the amount as typed.
            self.assertEqual(self.client.post(url, dict(data, **{seen: '-450.00'})).status_code, 302)
        self.match(self.first)
        for url, data, seen in edits:
            answer = self.client.post(url, dict(data, **{seen: '-500.00'}))
            self.assertContains(answer, 'This was $500.00 when you opened the page and is $200.00 now')
            self.assertEqual(self.client.post(url, dict(data, **{seen: '1e999'})).status_code, 200)
        self.assertEqual(self.line().amount, Decimal('-200.00'))

    def test_a_page_left_open_says_when_its_line_was_used_up(self):
        page = {'description': 'Gear order', 'lines-TOTAL_FORMS': '1', 'lines-INITIAL_FORMS': '1',
                'lines-0-id': self.encumbered.pk, 'lines-0-amount': '450.00', 'lines-0-amount_seen': '-500.00',
                'lines-0-description': 'Cables', 'lines-0-fund_source': fund('legacy').pk,
                'lines-0-lnl_spend_category': category('consumables').pk}
        self.match(self.make_txn('OT-5', '-500.00'))
        url = reverse('finance:encumbrance-edit', args=[self.header.pk])
        self.assertContains(self.client.post(url, page), 'was matched to its Workday charge or removed since')
        # Taking the line off is done already, so a second click on that is fine.
        self.assertEqual(self.client.post(url, dict(page, **{'lines-0-DELETE': 'on'})).status_code, 302)
        self.assertEqual(self.total(), Decimal('-500.00'))
        # A line someone deleted is marked itself.
        answer = self.client.post(url, dict(page, **{'lines-0-id': '0'}))
        self.assertContains(answer, 'This line: Someone else removed it. Take the line out with its red ×.')
        self.assertNotContains(answer, 'Select a valid choice')


class BillPagesTakeTurnsTests(TakingTurnsTestCase):
    """ A bill marked paid, or an event decided against, while a bill page waited. """

    def setUp(self):
        super().setUp()
        self.grant('bill_event', 'view_events')
        self.gala = show('Gala')
        self.bill = bill(self.gala, '500.00')
        self.films = [show('Film %s' % n) for n in (1, 2)]
        self.multi = multibill(self.films)

    def pay(self, made):
        type(made).objects.filter(pk=made.pk).update(date_paid=timezone.localdate())

    def test_a_bill_paid_meanwhile_is_not_changed_or_deleted(self):
        for name in ('bill-edit', 'bill-delete'):
            with self.while_waiting(lambda: self.pay(self.bill), 'finance.views.billing'):
                self.client.post(reverse('finance:' + name, args=[self.gala.pk, self.bill.pk]), {'amount': '1.00'})
            self.bill.refresh_from_db()
            self.assertEqual(self.bill.amount, Decimal('500.00'))
            type(self.bill).objects.filter(pk=self.bill.pk).update(date_paid=None)

    def test_a_paid_bill_is_deleted_by_no_other_request_either(self):
        self.pay(self.bill), self.pay(self.multi)
        for url in (reverse('finance:bill-delete', args=[self.gala.pk, self.bill.pk]),
                    reverse('finance:multibill-delete', args=[self.multi.pk])):
            self.assertEqual(self.client.delete(url).status_code, 405)

    def test_a_multibill_paid_meanwhile_is_not_changed_or_deleted(self):
        with self.while_waiting(lambda: self.pay(self.multi), 'finance.views.billing'):
            self.client.post(reverse('finance:multibill-delete', args=[self.multi.pk]))
        self.assertTrue(type(self.multi).objects.filter(pk=self.multi.pk).exists())
        type(self.multi).objects.filter(pk=self.multi.pk).update(date_paid=None)
        with self.while_waiting(lambda: self.pay(self.multi)):
            self.client.post(reverse('finance:multibill-charge-new', args=[self.multi.pk]),
                             {'kind': 'oneoff', 'description': 'Crew call', 'quantity': '1', 'unit_price': '50.00'})
        self.assertFalse(self.multi.charges.exists())

    def test_an_event_decided_against_meanwhile_is_not_billed(self):
        ball = show('Ball')
        with self.while_waiting(lambda: NoBillNeeded.objects.create(event=ball, reason=NoBillNeeded.LNL_EVENT),
                                'finance.views.billing'):
            self.client.post(reverse('finance:bill-new', args=[ball.pk]),
                             {'date_billed': '2026-01-05', 'amount': '10.00'})
        self.assertFalse(ball.billings.exists())

    def test_a_bill_is_emailed_once_the_books_are_let_go_of(self):
        words = {'subject': 'Your bill', 'message': 'Here it is.', 'email_to_users': str(self.user.pk)}
        for url in (reverse('finance:multibill-email', args=[self.multi.pk]),
                    reverse('finance:bill-email', args=[self.gala.pk, self.bill.pk])):
            with self.subTest(url), mock.patch('finance.multibill_invoice.write_weasyprint_pdf', blank_page), \
                    mock.patch('finance.views.billing.generate_event_bill_pdf_standalone', return_value=b'%PDF'):
                mail.outbox.clear()
                with self.captureOnCommitCallbacks(execute=True):
                    self.client.post(url, words)
                    self.assertEqual(mail.outbox, [])  # still holding them: a slow mail server would keep others waiting
                self.assertEqual(len(mail.outbox), 1)

    def test_a_multibill_first_emailed_comes_to_what_is_on_it_now(self):
        self.multi.recalculate()
        before = self.multi.amount

        def add_a_charge():
            MultiBillingCharge.objects.create(multibilling=self.multi, kind=MultiBillingCharge.ONE_OFF,
                                              description='Crew call', quantity=1, unit_price=Decimal('50.00'))

        with self.while_waiting(add_a_charge, 'finance.views.billing'), \
                mock.patch('finance.multibill_invoice.write_weasyprint_pdf', blank_page):
            self.client.post(reverse('finance:multibill-email', args=[self.multi.pk]),
                             {'subject': 'Your bill', 'message': 'Here it is.', 'email_to_users': str(self.user.pk)})
        self.multi.refresh_from_db()
        self.assertEqual(self.multi.amount, before + 50)
