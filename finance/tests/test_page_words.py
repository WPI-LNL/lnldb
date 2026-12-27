"""
What the pages that change the books say afterwards, word for word, and the
shape of what the queue's script is answered with.

These pin the views as they were before their long functions were taken apart
(deep review 4, sweep 3), so each passes on the code from before too, but for
those that say they don't: a restructuring that changes a word, a level or a
key fails here.
"""
import datetime
import json
import pathlib
import re
from decimal import Decimal
from types import SimpleNamespace

from django.test import RequestFactory, SimpleTestCase
from django.urls import reverse

from events.tests.generators import Event2019Factory
from finance.models import BalanceCheckpoint, ParsedTransaction, RuleOverride, WorkdayTransaction
from finance.templatetags.finance_extras import approved, figure, requested
from finance.tests.test_balances import FY26, LedgerFixture, account
from finance.tests.test_po_queue import POQueueTestCase
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, encumbrance, fund, revenue_source

XHR = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
ROOT = pathlib.Path(__file__).resolve().parents[2]


def said(response):
    """ ``[(level, words)]`` of the banners on the page a post ended at. """
    return [(message.level_tag, str(message)) for message in response.context['messages']]


class BooksCase(FinanceViewTestCase):
    """ One Workday line of $120 going out, and someone who may edit and settle. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger')
        self.txn = self.make_txn(op='OT-W1', amount='-120.00')

    def routing(self, prefix):
        return {prefix + 'fund_source': fund('legacy').pk, prefix + 'lnl_spend_category': category('consumables').pk}

    def split(self, *amounts, **more):
        """ Post the split form with a new row for each amount. """
        data = {'slices-TOTAL_FORMS': len(amounts) + int(more.pop('saved', 0)),
                'slices-INITIAL_FORMS': more.pop('initial', 0), 'slices-MIN_NUM_FORMS': 0, 'slices-MAX_NUM_FORMS': 1000}
        first = data['slices-INITIAL_FORMS']
        for index, amount in enumerate(amounts, first):
            data.update(self.routing('slices-%s-' % index))
            data.update({'slices-%s-amount' % index: amount, 'slices-%s-description' % index: 'Part %s' % index})
        data.update(more)
        return self.client.post(reverse('finance:txn-detail', args=[self.txn.pk]), data, follow=True)

    def settle(self):
        """ Settle the line from its queue row, as the page's script does, so no banner is left waiting. """
        self.client.post(reverse('finance:reconcile', args=[self.txn.pk]), self.routing('txn%s-' % self.txn.pk), **XHR)
        return self.txn.slices.get()

    def held(self, amount='-120.00', description='Tape order'):
        """ An open encumbrance line. """
        return ParsedTransaction.objects.create(
            encumbrance=encumbrance(description, datetime.date(2025, 9, 1)), amount=Decimal(amount),
            effective_date=datetime.date(2025, 9, 1), description=description, fund_source=fund('legacy'),
            lnl_spend_category=category('consumables'))

    def match(self, line, **headers):
        return self.client.post(reverse('finance:match-encumbrance', args=[self.txn.pk]), {'encumbrance': str(line.pk)},
                                follow=not headers, **headers)


class SplitWordsTests(BooksCase):
    """ Saving a split on a Workday line's page. """

    def test_saved_by_someone_who_can_settle(self):
        self.assertEqual(said(self.split('70.00', '50.00')), [('success', 'Split saved and settled.')])

    def test_saved_by_someone_who_cannot(self):
        self.revoke('settle_subledger')
        self.assertEqual(said(self.split('70.00', '50.00')), [
            ('success', 'Split saved. It stays Pending until someone who can settle it clicks Mark settled.')])

    def test_an_entry_removed_goes_back_on_its_encumbrance(self):
        self.match(self.held())
        entry = self.txn.slices.get()
        answer = self.split('120.00', initial=1, saved=1, **{
            'slices-0-id': entry.pk, 'slices-0-DELETE': 'on', 'slices-0-amount': '120.00',
            'slices-0-description': entry.description, **self.routing('slices-0-')})
        self.assertEqual(said(answer), [
            ('success', 'Split saved and settled.'),
            ('warning', '$120.00 encumbered again on “Tape order”: the entries removed came from it, so their money was '
                        'put back rather than deleted.')])
        self.assertEqual(ParsedTransaction.objects.get(pk=entry.pk).parent_transaction, None)

    def test_an_entry_removed_leaves_no_override_behind(self):
        """ The reason a removed entry gave for its side is not written down again for a row that is gone. """
        self.txn = self.make_txn(op='OT-W3', amount='-120.00', org='315-AG')
        entry = ParsedTransaction.objects.create(
            parent_transaction=self.txn, amount=Decimal('-120.00'), effective_date=self.txn.accounting_date,
            description='Lamp', fund_source=fund('legacy'), lnl_spend_category=category('consumables'),
            is_projection=False, audit_explanation='Bought for a concert.')
        answer = self.split('120.00', initial=1, saved=1, **{
            'slices-0-id': entry.pk, 'slices-0-DELETE': 'on', 'slices-0-amount': '120.00',
            'slices-0-description': entry.description, 'slices-0-audit_explanation': entry.audit_explanation,
            **self.routing('slices-0-')})
        self.assertEqual(said(answer), [('success', 'Split saved and settled.')])
        self.assertFalse(ParsedTransaction.objects.filter(pk=entry.pk).exists())
        self.assertEqual(RuleOverride.objects.count(), 0)


class CreditSplitWordsTests(POQueueTestCase):
    """ Saving a split on a supplier's credit that had put $50 back on its bill's encumbrance. """

    def setUp(self):
        super().setUp()
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        self.match(bill)
        self.credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        self.settle_as_refund(self.credit, bill.slices.get())
        self.name = bill.slices.get().encumbrance.description

    def split(self, *rows):
        """ Post the credit's split form. A row is ``(entry or None, amount, removed)``. """
        saved = [row for row in rows if row[0] is not None]
        data = {'slices-TOTAL_FORMS': len(rows), 'slices-INITIAL_FORMS': len(saved), 'slices-MIN_NUM_FORMS': 0,
                'slices-MAX_NUM_FORMS': 1000}
        for index, (entry, amount, removed) in enumerate(saved + [row for row in rows if row[0] is None]):
            prefix = 'slices-%s-' % index
            data.update({prefix + 'amount': amount, prefix + 'description': 'Part %s' % index,
                         prefix + 'fund_source': fund('legacy').pk})
            if entry is not None:
                data.update({prefix + 'id': entry.pk, prefix + 'fund_source': entry.fund_source_id})
            else:
                data[prefix + 'non_event_revenue_type'] = revenue_source('donations').pk
            if removed:
                data[prefix + 'DELETE'] = 'on'
        return self.client.post(reverse('finance:txn-detail', args=[self.credit.pk]), data, follow=True)

    def test_a_credit_made_smaller_then_larger(self):
        """ The encumbrance follows the credit down and back up, and each banner says which way the money went. """
        credit = self.credit.slices.get()
        self.assertEqual(said(self.split((credit, '30.00', False), (None, '20.00', False))), [
            ('success', 'Split saved and settled.'),
            ('warning', '$20.00 no longer encumbered on “%s”: the credit had put it back there.' % self.name)])
        self.assertEqual(self.encumbered(), Decimal('30.00'))
        other = self.credit.slices.exclude(pk=credit.pk).get()
        self.assertEqual(said(self.split((credit, '50.00', False), (other, '20.00', True))), [
            ('success', 'Split saved and settled.'),
            ('warning', '$20.00 encumbered again on “%s”: the purchase credited was drawn from it, and Workday still '
                        'holds its order open, so the supplier should bill again.' % self.name)])
        self.assertEqual(self.encumbered(), Decimal('50.00'))

    def test_a_credit_removed(self):
        """ What the credit had put back comes off the encumbrance, and the page says how much. """
        answer = self.split((self.credit.slices.get(), '50.00', True), (None, '50.00', False))
        self.assertEqual(said(answer), [
            ('success', 'Split saved and settled.'),
            ('warning', '$50.00 no longer encumbered on “%s”: the credit had put it back there.' % self.name)])
        self.assertEqual(self.encumbered(), Decimal('0.00'))


class SettleAnywayOnASplitTests(POQueueTestCase):
    """ A split saved past the double-count guard, on a bill that already has an entry. """

    def test_only_the_new_entry_is_noted_as_settled_anyway(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        first = ParsedTransaction.objects.create(
            parent_transaction=bill, amount=Decimal('-20.00'), effective_date=bill.accounting_date,
            description='Border lens', fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        routing = {'fund_source': fund('legacy').pk, 'lnl_spend_category': category('consumables').pk}
        data = {'slices-TOTAL_FORMS': 2, 'slices-INITIAL_FORMS': 1, 'slices-MIN_NUM_FORMS': 0,
                'slices-MAX_NUM_FORMS': 1000, 'settle_anyway': '1',
                'slices-0-id': first.pk, 'slices-0-amount': '20.00', 'slices-0-description': 'Border lens, the first',
                'slices-1-amount': '30.00', 'slices-1-description': 'Border lens, the rest'}
        for index in (0, 1):
            data.update({'slices-%s-%s' % (index, name): value for name, value in routing.items()})
        answer = self.client.post(reverse('finance:txn-detail', args=[bill.pk]), data, follow=True)
        self.assertEqual(said(answer), [('success', 'Split saved and settled.')])
        self.assertEqual(bill.slices.get(pk=first.pk).description, 'Border lens, the first')
        new = bill.slices.exclude(pk=first.pk).get()
        self.assertEqual([(override.record, override.rule) for override in RuleOverride.objects.all()],
                         [(new, 'po-double-count')])


class EntryRemovedWordsTests(BooksCase):
    """ Removing one entry from its own page. """

    def remove(self, entry):
        return self.client.post(reverse('finance:entry-delete', args=[entry.pk]), follow=True)

    def test_an_ordinary_entry(self):
        self.assertEqual(said(self.remove(self.settle())),
                         [('success', 'Entry removed. The Workday line itself is untouched.')])
        self.assertFalse(self.txn.slices.exists())

    def test_one_matched_from_an_encumbrance(self):
        self.match(self.held())
        self.assertEqual(said(self.remove(self.txn.slices.get())), [
            ('warning', 'Entry removed, and its money put back on the encumbrance “Tape order”: $120.00 is encumbered '
                        'again. The Workday line itself is untouched.')])

    def test_the_last_open_line_of_an_encumbrance(self):
        answer = self.remove(self.held())
        self.assertEqual(said(answer), [
            ('success', 'Deleted the encumbrance “Tape order”: $120.00 is no longer encumbered.')])
        self.assertEqual(answer.redirect_chain[-1][0], reverse('finance:ledger'))

    def test_one_open_line_of_several(self):
        line = self.held()
        ParsedTransaction.objects.create(
            encumbrance=line.encumbrance, amount=Decimal('-30.00'), effective_date=line.effective_date,
            description='Gaff', fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        self.assertEqual(said(self.remove(line)), [
            ('success', 'Removed a line of $120.00 from the encumbrance “Tape order”: it is no longer encumbered. The '
                        'rest of the encumbrance stays.')])

    def test_one_that_cannot_be_removed(self):
        entry = self.settle()
        self.revoke('settle_subledger')
        answer = self.remove(entry)
        self.assertEqual(said(answer), [
            ('error', "This entry is settled, and you don't have permission to unsettle it.")])
        self.assertEqual(answer.redirect_chain[-1][0], reverse('finance:entry-delete', args=[entry.pk]))


class CreditRemovedWordsTests(POQueueTestCase):
    """ Removing a supplier's credit that had put money back on its bill's encumbrance. """

    def test_the_money_comes_off_the_encumbrance_again(self):
        bill = self.journal_line('Supplier Invoice: 2-SINV', '-50.00')
        self.match(bill)
        credit = self.journal_line('Supplier Invoice Adjustment: 3-SINV', '50.00')
        self.settle_as_refund(credit, bill.slices.get())
        held = bill.slices.get().encumbrance
        answer = self.client.post(reverse('finance:entry-delete', args=[credit.slices.get().pk]), follow=True)
        self.assertEqual(said(answer), [
            ('warning', 'Entry removed. The Workday line itself is untouched, and $50.00 is no longer encumbered on '
                        '“%s”: this credit had put it back there.' % held.description)])
        self.assertEqual(self.encumbered(), Decimal('0.00'))


class QueueAnswerTests(BooksCase):
    """ What settling, matching and undoing one row answer the queue's script with, and say without it. """

    def test_settling_a_row(self):
        url = reverse('finance:reconcile', args=[self.txn.pk])
        answer = self.client.post(url, self.routing('txn%s-' % self.txn.pk), **XHR)
        self.assertEqual(answer.json(), {'ok': True, 'reference': 'OT-W1', 'message': 'OT-W1 settled.', 'warning': False,
                                         'settled': True, 'done': True, 'unallocated': '0.00'})

    def test_settling_a_row_without_the_script(self):
        url = reverse('finance:reconcile', args=[self.txn.pk])
        answer = self.client.post(url, self.routing('txn%s-' % self.txn.pk), follow=True)
        self.assertEqual(said(answer), [('success', 'OT-W1 settled.')])
        self.assertEqual(answer.redirect_chain[-1][0], reverse('finance:queue'))

    def test_settling_a_row_by_someone_who_cannot_settle(self):
        """ The row is finished, so it leaves the queue's page, though its entry stays Pending. """
        self.revoke('settle_subledger')
        url = reverse('finance:reconcile', args=[self.txn.pk])
        answer = self.client.post(url, self.routing('txn%s-' % self.txn.pk), **XHR)
        self.assertEqual(answer.json(), {'ok': True, 'reference': 'OT-W1', 'message': 'OT-W1: entry saved.',
                                         'warning': False, 'settled': False, 'done': True, 'unallocated': '0.00'})

    def test_the_answer_is_about_the_line_as_it_is_stored(self):
        """
        The script is told what the database holds for the line, not what the
        view was holding. Asked of the helper itself, which the code from
        before did not have: the two pages that use it fetch the line in the
        same request, so they cannot show a difference.
        """
        from finance.views.ingest import _line_answer

        held = WorkdayTransaction.objects.get(pk=self.txn.pk)
        self.txn.net_amount = Decimal('-150.00')
        self.txn.save(_allow_update=True)
        answer = _line_answer(RequestFactory().post('/', **XHR), held, 'Saved.', False, False)
        self.assertEqual(json.loads(answer.content), {
            'ok': True, 'reference': 'OT-W1', 'message': 'Saved.', 'warning': False, 'settled': False, 'done': False,
            'unallocated': '-150.00'})

    def test_matching_a_row(self):
        answer = self.match(self.held(), **XHR).json()
        self.assertEqual(set(answer), {'ok', 'reference', 'message', 'warning', 'settled', 'done', 'unallocated'})
        self.assertEqual([answer[key] for key in ('ok', 'reference', 'warning', 'settled', 'done', 'unallocated')],
                         [True, 'OT-W1', False, True, True, '0.00'])

    def test_matching_a_row_without_the_script(self):
        answer = self.match(self.held())
        (level, _), = said(answer)
        self.assertEqual(level, 'success')
        self.assertEqual(answer.redirect_chain[-1][0], reverse('finance:queue'))

    def test_undoing_a_row(self):
        self.match(self.held())
        answer = self.client.post(reverse('finance:unreconcile', args=[self.txn.pk]), **XHR).json()
        self.assertEqual(set(answer), {'ok', 'reference', 'message', 'removed', 'warning'})
        self.assertEqual([answer[key] for key in ('ok', 'reference', 'removed', 'warning')], [True, 'OT-W1', 1, True])
        self.assertEqual(answer['message'], 'Undone. OT-W1 is unsettled and back in the queue with $120.00 to settle, and '
                                            'its encumbrance was restored: $120.00 is encumbered again on “Tape order”.')

    def test_undoing_a_row_without_the_script(self):
        self.settle()
        answer = self.client.post(reverse('finance:unreconcile', args=[self.txn.pk]), follow=True)
        self.assertEqual(said(answer), [('success', 'Undone. OT-W1 is back in the queue with $120.00 to settle.')])

    def test_undoing_a_row_with_nothing_on_it(self):
        answer = self.client.post(reverse('finance:unreconcile', args=[self.txn.pk]), **XHR)
        self.assertEqual(answer.json(), {'ok': True, 'reference': 'OT-W1', 'message': 'OT-W1 had no entries.'})
        self.assertEqual(said(self.client.post(reverse('finance:unreconcile', args=[self.txn.pk]), follow=True)),
                         [('info', 'OT-W1 had no entries.')])


class CloseYearWordsTests(LedgerFixture, FinanceViewTestCase):
    """ Closing a year names it the same way in every banner, in the title and in the note it leaves. """

    def setUp(self):
        super().setUp()
        self.build_year()
        self.grant('view_subledger', 'edit_subledger', 'close_fiscalyear')
        self.url = reverse('finance:close-year', args=[FY26])

    def close(self, url=None):
        return self.client.post(url or self.url, {'workday_%s' % account('226-AG').pk: '9500.00'}, follow=True)

    def test_a_year_closed_and_closed_again(self):
        self.assertContains(self.client.get(self.url), 'Close FY26')
        self.assertEqual(said(self.close()), [('success', 'FY26 closed.')])
        entered = BalanceCheckpoint.objects.get(as_of=datetime.date(2026, 6, 30))
        self.assertEqual(entered.note, 'Entered when closing FY26')
        self.assertEqual(said(self.close()), [('info', 'FY26 is already closed.')])

    def test_a_year_that_is_not_over_or_holds_nothing(self):
        self.assertEqual(said(self.close(reverse('finance:close-year', args=[2099]))),
                         [('error', 'FY99 has not ended yet.')])
        self.assertEqual(said(self.close(reverse('finance:close-year', args=[2001]))),
                         [('error', 'There is nothing to close in FY01.')])


class SourceBarsTests(FinanceViewTestCase):
    """ The dashboard's bars of revenue by source are drawn against the largest, so the leader fills its track. """

    def test_each_bar_is_its_share_of_the_largest(self):
        self.grant('view_subledger')
        for index, (more, amount) in enumerate((({'linked_event': Event2019Factory.create()}, '800.00'),
                                                ({'non_event_revenue_type': revenue_source('donations')}, '200.00'))):
            line = self.make_txn(op='OT-C%s' % index, amount=amount)
            ParsedTransaction.objects.create(parent_transaction=line, amount=Decimal(amount),
                                             effective_date=line.accounting_date, **more)
        page = self.client.get(reverse('finance:dashboard'), {'fy': 2026, 'partition': 'all'})
        self.assertEqual([row['key'] for row in page.context['revenue_sources']], ['event', 'donations'])
        self.assertEqual([float(width) for width in re.findall(r'fin-rank-fill"\s+style="width:([\d.]+)%', page.content.decode())],
                         [100, 25])


class NotKnownYetTests(SimpleTestCase):
    """ The ``?`` of a figure not known yet says why on hover, in the words of the figure it stands for. """
    MARK = '<span class="fin-unknown" title="%s">?</span>'
    PENDING = '<span class="lnl-tag lnl-tag-warn">Pending SGA Approval</span>'

    def test_each_says_its_own_reason(self):
        self.assertEqual(figure(None), self.MARK % 'Not known yet')
        self.assertEqual(requested(SimpleNamespace(amount_requested=None)),
                         self.MARK % 'What was requested isn&#x27;t entered')
        self.assertEqual(requested(SimpleNamespace(line_count=2, requested_known=False)),
                         self.MARK % 'No line says what was requested')

    def test_what_sga_has_not_approved_stands_apart_from_its_tag(self):
        """ A space keeps the ``?`` and *Pending SGA Approval* two words, for a line and for a total. """
        self.assertEqual(approved(SimpleNamespace(amount_awarded=None)), '%s %s' % (
            self.MARK % 'SGA hasn&#x27;t approved an amount for this line yet', self.PENDING))
        self.assertEqual(approved(SimpleNamespace(line_count=2, approved_known=False)), '%s %s' % (
            self.MARK % 'Every line is pending SGA approval', self.PENDING))


class OnePieceTests(SimpleTestCase):
    """ What two pages share is written once. These fail on the code from before, which had a copy for each. """

    def test_a_suggestion_chip_is_applied_by_one_script(self):
        """ The queue and the purchase order review draw the same chip, so one script fills the box it names. """
        binds = [path.name for path in sorted((ROOT / 'static' / 'js').glob('*.js'))
                 if re.search(r"\.on\('click', '\.fin-suggest'", path.read_text(encoding='utf8'))]
        self.assertEqual(binds, ['routing.js'])

    def test_the_two_report_forms_are_styled_by_one_file(self):
        """ SGA's two forms look alike on purpose: a rule changed for one is changed for both. """
        for name in ('frrf_pdf.html', 'brf_pdf.html'):
            page = (ROOT / 'site_tmpl' / 'finance' / name).read_text(encoding='utf8')
            self.assertTrue("{% include 'finance/partials/_report_form_style_pdf.html' %}" in page, name)
            self.assertFalse('<style>' in page, name)
