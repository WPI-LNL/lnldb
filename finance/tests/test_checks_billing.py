"""
Checks the Treasurer can save past (finance.checks) on the billing, balance
and encumbrance pages: Phase 4 of making finance tolerate the unusual.

Each check stops a save the first time, offers *Save anyway* with a reason,
and is recorded. The pages and the queue must cope with what an override lets
in: one ISD on two bills, a bill dated after today, a discount bigger than the
bill, a transfer naming a fund held in another account. The fixed rules stay
refusals that say how to get where the Treasurer wants to go.
"""
import datetime
from decimal import Decimal
from unittest import mock

from django.urls import reverse

from events.models import BaseEvent
from events.states import State
from finance.checks import stored_overrides
from finance.models import (Billing, Encumbrance, FundTransfer, MultiBilling, MultiBillingCharge, ParsedTransaction,
                            PurchaseOrder, RuleOverride, TransactionStatus)
from finance.purchase_orders import twin_encumbrance
from finance.suggestions import suggest_all
from finance.tests.test_balances import LedgerFixture, account
from finance.tests.test_billing import blank_page, multibill as priced_multibill, priced_event
from finance.tests.test_billing_page import TODAY, bill, days_ago, multibill, setUpModule, show  # noqa: F401
from finance.tests.test_bill_payments import payment
from finance.tests.test_budgets import workday
from finance.tests.test_checks import EntryWorld
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund
from events.tests.generators import OrgFactory

TOMORROW = TODAY + datetime.timedelta(days=1)


class SaveAnywayMixin:

    def anyway(self, response, reason='Workday did it differently'):
        """ What to add to the same post to save past the checks ``response`` showed. """
        return {'override-tokens': response.context['override'].initial['tokens'],
                'override-confirm': 'on', 'override-reason': reason}

    def rules_on(self, record):
        return sorted(override.rule for override in stored_overrides(record))


class BillChecksTests(SaveAnywayMixin, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.grant('bill_event', 'view_events', 'view_subledger')
        self.client_org = OrgFactory.create(name='Admissions')
        self.gala = show('Gala', self.client_org)
        self.bill = bill(self.gala, '250.00', emailed_days_ago=4)
        self.worktag_url = reverse('finance:bill-worktag', args=[self.gala.pk, self.bill.pk])
        self.isd_url = reverse('finance:bill-isd', args=[self.gala.pk, self.bill.pk])

    def isd_data(self, number, **extra):
        data = {'confirmed': 'on', 'worktag': '1234-CC', 'fund': '110', 'amount': '250.00', 'entered_on': TODAY.isoformat(),
                'isd_number': number}
        data.update(extra)
        return data

    def test_an_odd_worktag_saved_anyway(self):
        data = {'worktag': 'GRANT-2026', 'fund': '110', 'confirmed': 'on'}
        first = self.client.post(self.worktag_url, data)
        self.assertContains(first, "This isn't how it normally goes")
        response = self.client.post(self.worktag_url, dict(data, **self.anyway(first, 'Grant worktag')),
                                    follow=True)
        self.assertContains(response, 'Saved past a check.')
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.worktag_charged, 'GRANT-2026')
        override = RuleOverride.objects.get()
        self.assertEqual((override.rule, override.fingerprint, override.reason, override.created_by),
                         ('worktag-format', 'GRANT-2026', 'Grant worktag', self.user))
        # The ISD form asks about the worktag again, and doesn't stop on it.
        response = self.client.post(self.isd_url, self.isd_data('25000001-ISD', worktag='GRANT-2026'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.rules_on(self.bill), ['worktag-format'])
        # The page shows it.
        self.assertContains(self.client.get(self.isd_url), 'Saved despite a check')

    def test_a_bill_below_zero(self):
        gig = show('Barn Dance', self.client_org)
        url = reverse('finance:bill-new', args=[gig.pk])
        data = {'date_billed': TODAY.isoformat(), 'amount': '-40.00', 'save-and-return': '1'}
        first = self.client.post(url, data)
        self.assertContains(first, 'LNL would owe the client $40.00')
        self.assertFalse(gig.billings.exists())
        # Ticked with no reason saves nothing.
        self.client.post(url, dict(data, **self.anyway(first, '')))
        self.assertFalse(gig.billings.exists())
        self.client.post(url, dict(data, **self.anyway(first, 'Refund agreed')))
        made = gig.billings.get()
        self.assertEqual(self.rules_on(made), ['bill-below-zero'])
        # Another amount below zero asks again, and one above it clears the override.
        edit = reverse('finance:bill-edit', args=[gig.pk, made.pk])
        self.assertContains(self.client.post(edit, {'amount': '-50.00'}), 'LNL would owe the client $50.00')
        for same in ('-40', '-40.00'):
            self.assertEqual(self.client.post(edit, {'amount': same}).status_code, 302)
        self.assertEqual(self.rules_on(made), ['bill-below-zero'])
        self.client.post(edit, {'amount': '50.00'})
        self.assertEqual(self.rules_on(made), [])

    def test_three_checks_at_once_and_a_second_click(self):
        BaseEvent.objects.filter(pk=self.gala.pk).update(state=State.HAPPENED)
        url = reverse('finance:bill-new', args=[self.gala.pk])
        data = {'date_billed': TODAY.isoformat(), 'amount': '-40', 'save-and-return': '1'}
        past = self.anyway(self.client.post(url, data), 'Agreed with them')
        self.assertEqual(self.client.post(url, dict(data, **past)).status_code, 302)
        made = self.gala.billings.get(amount='-40')
        self.assertEqual(self.rules_on(made), ['bill-below-zero', 'bill-not-reviewed', 'second-bill'])
        # The same click again would be a third bill, which nobody has said yes to.
        self.assertContains(self.client.post(url, dict(data, **past)), 'Gala already has a bill: ($40.00)')
        self.assertEqual(self.gala.billings.count(), 2)
        # Nothing to pay is no reason to ask.
        free = show('Open Day', self.client_org)
        self.assertEqual(self.client.post(reverse('finance:bill-new', args=[free.pk]), dict(data, amount='0')).status_code,
                         302)

    def test_a_second_new_bill_says_it_replaces_the_first(self):
        url = reverse('finance:bill-new', args=[self.gala.pk])
        data = {'date_billed': TODAY.isoformat(), 'amount': '300.00', 'save-and-return': '1'}
        first = self.client.post(url, data)
        self.assertContains(first, 'Gala already has a bill: $250.00')
        self.assertContains(first, 'This one replaces it.')
        self.assertEqual(self.gala.billings.count(), 1)
        self.client.post(url, dict(data, **self.anyway(first, 'Two more hours')))
        made = self.gala.billings.get(amount='300.00')
        self.assertEqual(self.rules_on(made), ['second-bill'])
        # It was about that moment: a later change to the bill doesn't clear it.
        self.client.post(reverse('finance:bill-edit', args=[self.gala.pk, made.pk]), {'amount': '310.00'})
        self.assertEqual(self.rules_on(made), ['second-bill'])
        # A date before the bill that is there replaces nothing.
        early = self.client.post(url, dict(data, date_billed=days_ago(300).isoformat()))
        self.assertContains(early, 'That one still counts')

    def test_an_event_not_reviewed_or_canceled(self):
        data = {'date_billed': TODAY.isoformat(), 'amount': '300.00', 'save-and-return': '1'}
        for state, words in ((State.CONFIRMED, 'reviewed for billing yet'), (State.CANCELLED, 'was canceled')):
            with self.subTest(state=state):
                gig = show('Barn Dance', self.client_org)
                BaseEvent.objects.filter(pk=gig.pk).update(state=state)
                url = reverse('finance:bill-new', args=[gig.pk])
                first = self.client.post(url, data)
                self.assertContains(first, words)
                self.assertFalse(gig.billings.exists())
                self.client.post(url, dict(data, **self.anyway(first, 'Paid up front')))
                self.assertEqual(self.rules_on(gig.billings.get()), ['bill-not-reviewed'])
        # Reviewed, or canceled with its costs to bill: nothing to ask.
        gig = show('Costs', self.client_org)
        BaseEvent.objects.filter(pk=gig.pk).update(state=State.REVIEWED, costs_billed=True)
        self.client.post(reverse('finance:bill-new', args=[gig.pk]), data)
        self.assertFalse(stored_overrides(gig.billings.get()).exists())

    def test_a_worktag_put_right_clears_it(self):
        data = {'worktag': 'GRANT-2026', 'fund': '110', 'confirmed': 'on'}
        first = self.client.post(self.worktag_url, data)
        self.client.post(self.worktag_url, dict(data, **self.anyway(first)))
        self.client.post(self.worktag_url, {'worktag': '1234-CC', 'fund': '110', 'confirmed': 'on'})
        self.assertEqual(self.rules_on(self.bill), [])
        self.assertIsNotNone(RuleOverride.objects.get().cleared_on)

    def test_a_worktag_the_client_has_not_confirmed(self):
        data = {'worktag': '1234-cc', 'fund': '110'}
        first = self.client.post(self.worktag_url, data)
        self.assertContains(first, "The client hasn&#x27;t confirmed 1234-CC.")
        self.bill.refresh_from_db()
        self.assertIsNone(self.bill.worktag_charged or None)
        self.client.post(self.worktag_url, dict(data, **self.anyway(first, 'Same as every month')))
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.worktag_charged, '1234-CC')
        self.assertEqual(self.rules_on(self.bill), ['worktag-unconfirmed'])
        # Said wherever the worktag is: the Billing page's row and the event's own page.
        tab = reverse('finance:billing') + '?fy=all&stage='
        self.assertContains(self.client.get(tab + 'create-isd'), 'Not confirmed')
        self.grant('view_event_billing')
        event_page = self.client.get(reverse('events:detail', args=[self.gala.pk]))
        self.assertContains(event_page, "The client hasn't confirmed the worktag 1234-CC")
        self.assertContains(event_page, 'Same as every month')
        # The row's own Record ISD doesn't ask again, and the ISD keeps the tag.
        response = self.client.post(self.isd_url, self.isd_data('25000001-ISD', confirmed=''))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.rules_on(self.bill), ['worktag-unconfirmed'])
        self.assertContains(self.client.get(tab + 'waiting-on-approval'), 'Not confirmed')
        # Confirmed after all.
        self.client.post(self.worktag_url, dict(data, confirmed='on'))
        self.assertEqual(self.rules_on(self.bill), [])
        self.assertNotContains(self.client.get(tab + 'waiting-on-approval'), 'Not confirmed')

    def test_an_isd_on_a_worktag_nobody_confirmed_asks_too(self):
        first = self.client.post(self.isd_url, self.isd_data('25000001-ISD', confirmed=''))
        self.assertContains(first, "The client hasn&#x27;t confirmed 1234-CC.")
        self.bill.refresh_from_db()
        self.assertIsNone(self.bill.isd_number)

    def test_a_worktag_from_the_clients_form_needs_no_tick(self):
        self.gala.worktag = '1234-CC'
        self.gala.save()
        self.assertEqual(self.client.post(self.worktag_url, {'worktag': '1234-CC', 'fund': '110'}).status_code, 302)
        self.assertFalse(RuleOverride.objects.exists())

    def test_an_odd_worktag_nobody_confirmed_is_one_page(self):
        data = {'worktag': 'GRANT-2026', 'fund': '110'}
        first = self.client.post(self.worktag_url, data)
        self.assertEqual([tripped.rule for tripped in first.context['override'].checks],
                         ['worktag-format', 'worktag-unconfirmed'])
        self.client.post(self.worktag_url, dict(data, **self.anyway(first)))
        self.assertEqual(self.rules_on(self.bill), ['worktag-format', 'worktag-unconfirmed'])

    def test_the_worktag_form_leaves_the_isd_checks_alone(self):
        first = self.client.post(self.isd_url, self.isd_data('ISD-7'))
        self.client.post(self.isd_url, dict(self.isd_data('ISD-7'), **self.anyway(first)))
        self.assertEqual(self.rules_on(self.bill), ['isd-format'])
        self.client.post(self.worktag_url, {'worktag': '1234-CC', 'fund': '110', 'confirmed': 'on'})
        self.assertEqual(self.rules_on(self.bill), ['isd-format'])

    def test_an_isd_after_today_saved_anyway_then_removed(self):
        data = self.isd_data('25000001-ISD', entered_on=TOMORROW.isoformat())
        first = self.client.post(self.isd_url, data)
        self.assertContains(first, 'An ISD is normally recorded once Workday has created it.')
        self.client.post(self.isd_url, dict(data, **self.anyway(first)))
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.isd_entered_on, TOMORROW)
        self.assertEqual(self.rules_on(self.bill), ['isd-after-today'])
        self.client.post(self.isd_url, {'remove-isd': '1'})
        self.assertEqual(self.rules_on(self.bill), [])

    def test_ticked_without_a_reason_saves_nothing(self):
        data = self.isd_data('ISD-7')
        first = self.client.post(self.isd_url, data)
        response = self.client.post(self.isd_url, dict(data, **self.anyway(first, reason='')))
        self.assertContains(response, 'Say why, to save anyway.')
        self.bill.refresh_from_db()
        self.assertIsNone(self.bill.isd_number)

    def test_sent_before_the_bill_was_made(self):
        url = reverse('finance:bill-sent', args=[self.gala.pk, self.bill.pk])
        data = {'sent_on': days_ago(30).isoformat(), 'sent_note': 'Handed over at the planning meeting'}
        first = self.client.post(url, data)
        self.client.post(url, dict(data, **self.anyway(first, 'Sent the draft before it was entered')))
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.sent_on, days_ago(30))
        self.assertEqual(self.rules_on(self.bill), ['sent-before-billed'])
        # Marked not sent: nothing left to be in effect.
        self.client.post(url, {'unsend': '1'})
        self.assertEqual(self.rules_on(self.bill), [])

    def test_paid_after_today_then_marked_unpaid(self):
        url = reverse('finance:bill-paid', args=[self.gala.pk, self.bill.pk])
        data = {'date_paid': TOMORROW.isoformat(), 'paid_note': 'Check dated tomorrow'}
        first = self.client.post(url, data)
        self.client.post(url, dict(data, **self.anyway(first)))
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.date_paid, TOMORROW)
        self.assertEqual(self.rules_on(self.bill), ['paid-after-today'])
        # The pages that read a paid date cope with one after today.
        self.assertOk(self.client.get(reverse('finance:billing') + '?stage=paid'))
        self.client.post(reverse('finance:bill-unpaid', args=[self.gala.pk, self.bill.pk]))
        self.assertEqual(self.rules_on(self.bill), [])

    def test_a_paid_bill_says_to_mark_it_unpaid(self):
        self.bill.date_paid = days_ago(1)
        self.bill.save()
        response = self.client.get(self.isd_url, follow=True)
        self.assertContains(response, 'Mark it unpaid first.')


class OneISDOnTwoBillsTests(SaveAnywayMixin, FinanceViewTestCase):
    """ Workday sometimes pays two bills with one ISD. """

    def setUp(self):
        super().setUp()
        self.grant('bill_event', 'view_events', 'view_subledger', 'edit_subledger')
        self.gala = show('Gala')
        self.gala_bill = bill(self.gala, '250.00', emailed_days_ago=4)
        filmclub = OrgFactory.create(name='FilmClub')
        self.films = multibill([show('Film', filmclub)], filmclub, emailed_days_ago=1)
        self.client.post(reverse('finance:bill-isd', args=[self.gala.pk, self.gala_bill.pk]),
                         self.isd_data('250.00'))

    def isd_data(self, amount):
        return {'confirmed': 'on', 'worktag': '1234-CC', 'fund': '110', 'amount': amount, 'entered_on': TODAY.isoformat(),
                'isd_number': '25000001-ISD'}

    def save_on_both(self):
        url = reverse('finance:multibill-isd', args=[self.films.pk])
        first = self.client.post(url, self.isd_data('550.00'))
        self.assertContains(first, '25000001-ISD is already recorded on the bill for Gala.')
        self.client.post(url, dict(self.isd_data('550.00'), **self.anyway(first, 'One ISD for both')))
        self.films.refresh_from_db()

    def test_it_can_be_recorded_on_both(self):
        self.save_on_both()
        self.assertEqual(self.films.isd_number, '25000001-ISD')
        self.assertEqual(self.rules_on(self.films), ['isd-twice'])
        self.assertEqual(Billing.objects.get().isd_number, MultiBilling.objects.get().isd_number)

    def test_the_payment_naming_it_is_matched_to_neither(self):
        self.save_on_both()
        txn = payment('25000001-ISD', '800.00', TODAY, memo='Lens and Lights services for Gala')
        suggestions = suggest_all(txn)
        self.assertIsNone(suggestions['linked_event'])
        self.assertIsNone(suggestions['linked_multibill'])
        self.assertIsNone(suggestions['isd_bill'])
        self.assertFalse(suggestions['needs_event'])
        self.assertIn('ISD 25000001-ISD is recorded on the bill for Gala and Fall films, so nothing is '
                      'filled in. Split the payment between them.', suggestions['warning'])
        # And the queue draws the row, and the event's own page its bill.
        self.assertOk(self.client.get(reverse('finance:queue')))
        self.assertOk(self.client.get(reverse('events:detail', args=[self.gala.pk])))


class MultiBillChecksTests(SaveAnywayMixin, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.grant('bill_event', 'view_events', 'view_subledger')
        self.lnl = OrgFactory.create(name='LNL')
        self.bill = priced_multibill(priced_event('A', '100.00', org=self.lnl), org=self.lnl,
                                     name='Fall films')
        self.url = reverse('finance:multibill-charge-new', args=[self.bill.pk])

    def test_a_discount_bigger_than_the_bill(self):
        data = {'kind': 'percent', 'description': 'Make good', 'quantity': '1', 'percent': '-150'}
        first = self.client.post(self.url, data)
        self.assertContains(first, 'A discount of 150% is more than the events cost.')
        self.client.post(self.url, dict(data, **self.anyway(first, 'Refunding a past overcharge')))
        made = MultiBillingCharge.objects.get()
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.amount, Decimal('-50.00'))
        self.assertEqual(self.rules_on(made), ['percent-range'])
        # Everything that reads a bill copes with one below zero.
        response = self.client.get(reverse('finance:multibill-detail', args=[self.bill.pk]))
        self.assertContains(response, 'Saved despite a check')
        self.assertOk(self.client.get(reverse('finance:multibill-list')))
        self.assertOk(self.client.get(reverse('finance:billing')))
        self.assertOk(self.client.get(reverse('finance:report', args=['owed-to-lnl'])))
        self.grant('view_event_billing')
        self.assertContains(self.client.get(reverse('finance:multibill-pdf', args=[self.bill.pk]) + '?raw=true'),
                            'Make good')
        with mock.patch('finance.multibill_invoice.write_weasyprint_pdf', blank_page):
            pdf = self.client.get(reverse('finance:multibill-pdf', args=[self.bill.pk]))
        self.assertEqual(pdf.status_code, 200)

    def test_a_multibill_below_zero(self):
        data = {'kind': 'oneoff', 'description': 'Make good', 'quantity': '1', 'unit_price': '-140'}
        first = self.client.post(self.url, data)
        self.assertContains(first, 'LNL would owe the client $40.00')
        self.assertFalse(MultiBillingCharge.objects.exists())
        self.client.post(self.url, dict(data, **self.anyway(first, 'Refund agreed')))
        self.assertEqual(self.rules_on(self.bill), ['bill-below-zero'])
        self.assertContains(self.client.get(reverse('finance:report', args=['overrides'])), 'Refund agreed')
        # The bill's own form asks only about another total, and forgets it once there is something to pay.
        edit = reverse('finance:multibill-edit', args=[self.bill.pk])
        event = self.bill.events.get()
        form = {'events': [event.pk], 'name': 'Fall films', 'date_billed': TODAY.isoformat()}
        self.assertEqual(self.client.post(edit, form).status_code, 302)
        more = priced_event('B', '10.00', org=self.lnl)
        asked = self.client.post(edit, dict(form, events=[event.pk, more.pk]))
        self.assertContains(asked, 'LNL would owe the client $30.00')
        self.assertContains(asked, 'name="override-confirm"')
        self.assertEqual(self.bill.events.count(), 1)
        form['events'] = [event.pk, more.pk, priced_event('C', '90.00', org=self.lnl).pk]
        self.assertEqual(self.client.post(edit, form).status_code, 302)
        self.assertEqual(self.rules_on(self.bill), [])

    def test_a_zero_percent_charge_is_still_refused(self):
        response = self.client.post(self.url, {'kind': 'percent', 'description': 'Nothing', 'quantity': '1',
                                               'percent': '0'})
        self.assertContains(response, 'A 0% charge changes nothing.')
        self.assertNotIn('Save anyway', response.content.decode())

    def test_a_rental_credit_saved_anyway_and_its_charge_deleted(self):
        data = {'kind': 'rental', 'description': 'Haze returned', 'quantity': '1', 'unit_price': '-20.00'}
        first = self.client.post(self.url, data)
        self.assertContains(first, 'A sub-rental is normally a charge, not a credit.')
        self.client.post(self.url, dict(data, **self.anyway(first)))
        made = MultiBillingCharge.objects.get()
        self.assertEqual(made.unit_price, Decimal('-20.00'))
        self.client.post(reverse('finance:multibill-charge-delete', args=[self.bill.pk, made.pk]))
        override = RuleOverride.objects.get()
        self.assertIsNotNone(override.cleared_on)
        self.grant('view_subledger')
        self.assertOk(self.client.get(reverse('finance:report', args=['overrides'])))

    def test_billing_different_clients_together_is_recorded(self):
        filmclub = OrgFactory.create(name='FilmClub')
        films = [priced_event('Film 1', '10.00', org=filmclub), priced_event('Film 2', '10.00', org=self.lnl)]
        data = {'events': [film.pk for film in films], 'name': 'Mixed films', 'date_billed': TODAY.isoformat(),
                'confirm_mixed_clients': 'on'}
        response = self.client.post(reverse('finance:multibill-new'), data)
        self.assertEqual(response.status_code, 302)
        made = MultiBilling.objects.get(name='Mixed films')
        override = RuleOverride.objects.get()
        self.assertEqual((override.rule, override.reason), ('mixed-clients', 'Ticked “Bill these together”'))
        # Saved again unchanged: still one, not asked about again.
        data['events'] = [film.pk for film in films]
        self.client.post(reverse('finance:multibill-edit', args=[made.pk]), data)
        self.assertEqual(RuleOverride.objects.count(), 1)
        # Down to one client: no longer needed.
        data['events'] = [films[0].pk]
        del data['confirm_mixed_clients']
        self.client.post(reverse('finance:multibill-edit', args=[made.pk]), data)
        self.assertEqual(self.rules_on(made), [])


class TransferCheckTests(SaveAnywayMixin, LedgerFixture, FinanceViewTestCase):

    def setUp(self):
        super().setUp()
        self.build_year()
        self.grant('view_subledger', 'edit_subledger')

    def test_a_fund_held_in_another_account_saved_anyway(self):
        data = {'account': account('226-AG').pk, 'date': '2026-06-01', 'amount': '100.00',
                'from_fund': fund('sga_mandatory').pk, 'to_fund': fund('legacy').pk,
                'description': 'SGA moved it for us'}
        first = self.client.post(reverse('finance:transfer-new'), data)
        self.assertContains(first, 'normally has nothing here to move')
        response = self.client.post(reverse('finance:transfer-new'),
                                    dict(data, **self.anyway(first, 'SGA moved it for us')), follow=True)
        self.assertContains(response, 'Saved past a check.')
        transfer = FundTransfer.objects.get()
        self.assertEqual(self.rules_on(transfer), ['transfer-fund-elsewhere'])
        # The balance pages and the report cope with the row it makes.
        self.assertOk(self.client.get(reverse('finance:balances') + '?fy=%s' % transfer.fiscal_year))
        report = self.client.get(reverse('finance:report', args=['overrides']))
        self.assertContains(report, 'Transfer on Jun 1, 2026')

    def test_the_same_fund_twice_stays_refused(self):
        response = self.client.post(reverse('finance:transfer-new'), {
            'account': account('226-AG').pk, 'date': '2026-06-01', 'amount': '10.00',
            'from_fund': fund('legacy').pk, 'to_fund': fund('legacy').pk, 'description': 'Nothing'})
        self.assertContains(response, 'Pick two different funds.')
        self.assertNotContains(response, 'name="override-confirm"')


class EncumbranceCheckTests(SaveAnywayMixin, EntryWorld, FinanceViewTestCase):
    """ An encumbrance's lines run the entry checks, and carry them to what is drawn. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger', 'view_fundingrequest')
        self.make_world()

    def post(self, **extra):
        data = {'description': 'Clamps order', 'lines-TOTAL_FORMS': '1', 'lines-INITIAL_FORMS': '0',
                'lines-MIN_NUM_FORMS': '0', 'lines-MAX_NUM_FORMS': '1000',
                'lines-0-amount': '80.00', 'lines-0-fund_source': str(fund('sga_fr').pk),
                'lines-0-lnl_spend_category': str(category('consumables').pk),
                'lines-0-fr_line_target': str(self.pending.pk)}
        data.update(extra)
        return self.client.post(reverse('finance:encumbrance-new'), data)

    def encumber_anyway(self):
        first = self.post()
        self.assertContains(first, "This isn't how it normally goes")
        response = self.post(**self.anyway(first, 'SGA approved it by email'))
        self.assertEqual(response.status_code, 302)
        return ParsedTransaction.objects.get(parent_transaction__isnull=True)

    def test_a_pending_line_stops_then_saves_anyway(self):
        line = self.encumber_anyway()
        self.assertEqual(line.fr_line_target, self.pending)
        self.assertEqual(self.rules_on(line), ['line-not-approved'])
        page = self.client.get(reverse('finance:encumbrance-edit', args=[line.encumbrance_id]))
        self.assertContains(page, 'Saved despite a check')

    def test_a_new_encumbrance_like_one_already_there(self):
        plain = {'lines-0-fund_source': str(fund('legacy').pk), 'lines-0-fr_line_target': ''}
        self.assertEqual(self.post(**plain).status_code, 302)
        there = Encumbrance.objects.get()
        # Another amount, or nothing alike in the words: nothing to ask.
        self.assertEqual(self.post(**plain, **{'lines-0-amount': '81.00'}).status_code, 302)
        self.assertEqual(self.post(**plain, description='Printer paper').status_code, 302)
        # An edit isn't asked about itself.
        line = there.open_lines().get()
        saved = self.client.post(reverse('finance:encumbrance-edit', args=[there.pk]), {
            'description': 'Clamps order, rush', 'lines-TOTAL_FORMS': '1', 'lines-INITIAL_FORMS': '1',
            'lines-0-id': line.pk, 'lines-0-encumbrance': there.pk, 'lines-0-amount': '80.00', **{
                key: value for key, value in plain.items()},
            'lines-0-lnl_spend_category': str(category('consumables').pk)})
        self.assertEqual(saved.status_code, 302)
        # Split over two lines it still comes to the same. Which one it is like is said, with a link.
        two = dict(plain, description='More clamps', **{
            'lines-TOTAL_FORMS': '2', 'lines-0-amount': '50.00', 'lines-1-amount': '30.00',
            'lines-1-fund_source': str(fund('legacy').pk),
            'lines-1-lnl_spend_category': str(category('consumables').pk)})
        first = self.post(**two)
        self.assertContains(first, '$80.00 is already encumbered for “Clamps order, rush”')
        self.assertContains(first, 'href="%s"' % there.get_absolute_url())
        self.assertEqual(Encumbrance.objects.count(), 3)
        # A line taken off the page isn't counted.
        self.assertContains(self.post(**plain, description='More clamps', **{
            'lines-TOTAL_FORMS': '2', 'lines-1-amount': '30.00', 'lines-1-DELETE': 'on'}), 'is already encumbered')
        self.assertEqual(self.post(**two, **self.anyway(first, 'A second order')).status_code, 302)
        made = Encumbrance.objects.get(description='More clamps')
        self.assertEqual(self.rules_on(made), ['encumbered-twice'])
        self.assertContains(self.client.get(made.get_absolute_url()), 'A second order')
        self.assertContains(self.client.get(reverse('finance:report', args=['overrides'])), 'More clamps')

    def test_the_purchase_order_number_is_alike_enough(self):
        order = PurchaseOrder.objects.create(number='26100578-PO', supplier='Acme Staging')
        held = Encumbrance.objects.create(description='Truss', purchase_order=order)
        ParsedTransaction.objects.create(encumbrance=held, amount=Decimal('-80.00'), description='Truss',
                                         effective_date=TODAY, fund_source=fund('legacy'),
                                         lnl_spend_category=category('consumables'), status=TransactionStatus.PENDING)
        for words, found in (('For 26100578', held), ('Acme invoice', held), ('Lamps', None)):
            self.assertEqual(twin_encumbrance(words, Decimal('-80.00')), found, words)
        # A year or a size both mention is nothing alike, and one cent is another amount.
        held.lines.update(description='Truss, fall 2026, 2 sticks')
        self.assertIsNone(twin_encumbrance('2 lamps for 2026', Decimal('-80.00')))
        self.assertIsNone(twin_encumbrance('Truss', Decimal('-80.01')))
        # Added up as floats these come to a hair over 30 cents.
        small = Encumbrance.objects.create(description='Rope')
        for amount in ('-0.10', '-0.20'):
            ParsedTransaction.objects.create(encumbrance=small, amount=Decimal(amount), description='Rope',
                                             effective_date=TODAY, status=TransactionStatus.PENDING)
        self.assertEqual(twin_encumbrance('Rope', Decimal('-0.30')), small)
        # The same name is enough, even one with no distinctive word in it.
        Encumbrance.objects.filter(pk=small.pk).update(description='2 x 4')
        self.assertEqual(twin_encumbrance('2 x 4', Decimal('-0.30')), small)
        # Once its charge came in, it is waiting for nothing.
        held.lines.update(parent_transaction=workday('Acme', '-80.00'))
        self.assertIsNone(twin_encumbrance('Acme invoice', Decimal('-80.00')))

    def test_drawing_part_of_it_carries_the_override(self):
        line = self.encumber_anyway()
        txn = workday('Clamps', '-30.00')
        response = self.client.post(reverse('finance:match-encumbrance', args=[txn.pk]),
                                    {'encumbrance': str(line.pk)}, follow=True)
        self.assertEqual(response.status_code, 200)
        drawn = ParsedTransaction.objects.get(parent_transaction=txn)
        self.assertEqual(drawn.amount, Decimal('-30.00'))
        override = stored_overrides(drawn).get()
        self.assertEqual((override.rule, override.reason, override.created_by),
                         ('line-not-approved', 'SGA approved it by email', self.user))
        line.refresh_from_db()
        self.assertEqual(line.amount, Decimal('-50.00'))
        self.assertEqual(line.status, TransactionStatus.PENDING)
