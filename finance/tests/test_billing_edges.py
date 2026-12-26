"""
The billing, funding and ledger pages where they are least often asked to go.

* **One bill, every page.** An event is billed, sent, corrected, part paid,
  paid, refunded and closed, and a multi-bill whose payment does not divide
  evenly is paid, and after each step every page that shows the money says the
  same.
* **SGA's money, every page.** A funding request goes from draft to paid back,
  and a budget is loaded, changed and reported, the same way.
* **An event in a group** is offered its group's bill, not one of its own.
* **Addresses nobody would type.** An id longer than any a row could have is
  not found, or picks nothing, rather than stopping the page.
* **Figures and forms at their limits.** A charge that takes a multi-bill past
  the biggest total kept, or whose events' prices do, and a budget's form left
  open while a line on it was deleted.
"""
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from events.models import BaseEvent, EventArbitrary, EventGroup
from events.tests.generators import EventFactory, OrgFactory
from finance.models import (Billing, BudgetCategory, FRLineItem, FundingRequest, MultiBilling, MultiBillingCharge,
                            ParsedTransaction, ProjectTag, TransactionStatus)
from finance.tests.test_bill_payments import filed, payment
from finance.tests.test_billing_page import bill, days_ago, film_kind, multibill, show
from finance.tests.test_budgets import make_budget, workday, year, yy
from finance.tests.test_revenue_sources import CacheResetMixin, make_request, reimburse, spend, take_back
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, fund, revenue_source

#: Longer than any id: SQLite can't be asked for one this big, and says so by stopping.
TOO_LONG = '9' * 26


def priced(name, price, **extra):
    """ A reviewed event from last month that comes to ``price``. """
    event = show(name, start=days_ago(40), **extra)
    EventArbitrary.objects.create(event=event, key_name='Show', key_value=Decimal(price), key_quantity=1)
    return event


class EdgeTestCase(CacheResetMixin, FinanceViewTestCase):
    """ Someone who may do all of finance, and what they are told. """

    def setUp(self):
        super().setUp()
        self.grant('view_subledger', 'edit_subledger', 'settle_subledger', 'view_fundingrequest', 'manage_fundingrequest',
                   'bill_event', 'view_events', 'close_event')

    def page(self, name, *args, **query):
        response = self.client.get(reverse('finance:' + name, args=args), query)
        self.assertEqual(response.status_code, 200, (name, args, query))
        return response

    def send(self, page, /, *args, **data):
        """ Post a form that must go through. """
        response = self.client.post(reverse('finance:' + page, args=args), data)
        self.assertEqual(response.status_code, 302, response.context and response.context.get('form') and
                         response.context['form'].errors)
        return response


class EveryPageAgreesTests(EdgeTestCase):

    def owed(self, *events):
        """ What each page says these events owe between them, by page. """
        pks = {event.pk for event in events}
        tab = self.page('events', fy='all', show='all').context
        report = self.page('report', 'owed-to-lnl').context['report']
        dashboard = self.page('dashboard', fy='all').context
        said = {
            'events tab': sum(row['owed'] for row in tab['rows'] if row['event'].pk in pks),
            'its strip': tab['totals']['owed'],
            'report': sum(row.cells['owed'] for row in report.sections[1].rows if row.event_id in pks),
            'dashboard': dashboard['owed_by_clients'],
            'event pages': sum(self.client.get(reverse('events:detail', args=[event.pk])).context['finance']['owed']
                               for event in events),
        }
        self.assertEqual(len(set(said.values())), 1, said)
        return said['report']

    def stage(self, name):
        """ The one tab of Billing this row is on, and what the row says is received and owed. """
        found = [(tab, item) for tab in ('ready', 'waiting-on-client', 'create-isd', 'waiting-on-approval', 'paid')
                 for item in self.page('billing', fy='all', stage=tab).context['rows'] if item.name == name]
        self.assertEqual(len(found), 1, found)
        tab, item = found[0]
        return tab, getattr(item, 'received', None), getattr(item, 'owed', None)

    def test_one_bill_from_made_to_closed(self):
        gala = priced('Spring Gala', '500.00', client=OrgFactory.create(name='Chess Club'))
        self.send('bill-new', gala.pk, date_billed=days_ago(30), amount='500.00')
        made = Billing.objects.get(event=gala)
        self.assertEqual(self.owed(gala), Decimal('500.00'))
        self.assertEqual(self.stage('Spring Gala')[0], 'ready')

        self.send('bill-sent', gala.pk, made.pk, sent_on=days_ago(29), sent_note='Handed over')
        self.assertEqual(self.stage('Spring Gala'), ('waiting-on-client', Decimal('0.00'), Decimal('500.00')))

        # Corrected with a second bill, which stands for the event from here on.
        page = self.client.post(reverse('finance:bill-new', args=[gala.pk]),
                                {'date_billed': days_ago(20), 'amount': '450.25'})
        self.assertContains(page, 'This one replaces it.')
        self.send('bill-new', gala.pk, date_billed=days_ago(20), amount='450.25', **{
            'override-tokens': page.context['override'].initial['tokens'], 'override-confirm': 'on',
            'override-reason': 'Corrected'})
        fixed = Billing.objects.exclude(pk=made.pk).get()
        self.assertEqual(self.owed(gala), Decimal('450.25'))
        self.send('bill-sent', gala.pk, fixed.pk, sent_on=days_ago(19), sent_note='Handed over')

        filed(gala, '200.00', days_ago(10))
        self.assertEqual(self.owed(gala), Decimal('250.25'))
        self.assertEqual(self.stage('Spring Gala'), ('waiting-on-client', Decimal('200.00'), Decimal('250.25')))
        # Part of it doesn't cover the bill, so marking it paid has to say how the rest was.
        response = self.client.post(reverse('finance:bill-paid', args=[gala.pk, fixed.pk]), {'date_paid': days_ago(10)})
        self.assertContains(response, 'Say how it was paid.')

        filed(gala, '250.25', days_ago(5))
        self.assertEqual(self.owed(gala), Decimal('0.00'))
        self.send('bill-paid', gala.pk, fixed.pk, date_paid=days_ago(5))
        self.assertEqual(self.stage('Spring Gala')[0], 'paid')
        self.assertEqual([other['stage'] for other in self.page('billing', fy='all').context['tabs'] if other['count']],
                         ['paid'])

        # Part of it handed back: a cost of the event, and nothing is owed again for it.
        back = payment('26100001-ISD', '-50.00', days_ago(2), memo='Refund to Chess Club')
        ParsedTransaction.objects.create(
            parent_transaction=back, amount=Decimal('-50.00'), effective_date=days_ago(2), linked_event=gala,
            status=TransactionStatus.SETTLED, fund_source=fund('legacy'), lnl_spend_category=category('consumables'))
        self.assertEqual(self.owed(gala), Decimal('0.00'))
        [row] = self.page('events', fy='all').context['rows']
        self.assertEqual((row['billed'], row['received'], row['costs'], row['margin']),
                         (Decimal('450.25'), Decimal('450.25'), Decimal('50.00'), Decimal('400.25')))

        self.send('billing-close', only=self.page('billing', fy='all', stage='paid').context['rows'][0].key)
        self.assertTrue(type(gala).objects.get(pk=gala.pk).closed)
        self.assertEqual(self.owed(gala), Decimal('0.00'))

    def test_a_payment_that_does_not_divide_is_shared_to_the_cent(self):
        """ $100.00 paid of $300.03 over three films at the same price: 33.34, 33.33 and 33.33. """
        films = [priced('Film %s' % n, '100.01', kind=film_kind()) for n in (1, 2, 3)]
        made = multibill(films, emailed_days_ago=9)
        made.recalculate()
        self.assertEqual(made.amount, Decimal('300.03'))
        self.assertEqual(self.owed(*films), Decimal('300.03'))
        ParsedTransaction.objects.create(
            parent_transaction=payment('26100002-ISD', '100.00', days_ago(4)), amount=Decimal('100.00'),
            effective_date=days_ago(4), status=TransactionStatus.SETTLED, linked_multibill=made, fund_source=fund('legacy'))
        self.assertEqual(self.owed(*films), Decimal('200.03'))
        self.assertRegex(self.page('balances').content.decode(), r'>\s*3 events\s')  # not 3 bills: it is one
        self.assertEqual(self.stage('Fall films')[1:], (Decimal('100.00'), Decimal('200.03')))
        rows = self.page('events', fy='all').context['rows']
        self.assertEqual(sorted(row['received'] for row in rows), [Decimal('33.33'), Decimal('33.33'), Decimal('33.34')])
        self.assertEqual(self.page('multibill-detail', made.pk).context['received'], Decimal('100.00'))

    def test_the_dashboards_owed_figures_are_the_report_they_link_to(self):
        """ On either side, or both: a request's debt is on its own side, as an event's is. """
        bill(priced('Spring Gala', '500.00'), '500.00')
        made = multibill([priced('Film %s' % n, '150.00', kind=film_kind()) for n in (1, 2)])
        spend(make_request(), '40.00', days_ago(9))
        spend(make_request('F.26.87', 'Film rights', is_projection=True), '7.00', days_ago(9))
        reimburse(make_request('F.26.88', 'Paid twice'), '12.00', days_ago(9))  # what SGA overpaid is not less owed
        self.assertEqual(made.amount, Decimal('300.00'))
        for side, sga, clients, events in (('all', '47.00', '800.00', 3), ('event', '40.00', '500.00', 1),
                                           ('projection', '7.00', '300.00', 2)):
            with self.subTest(side):
                response = self.page('dashboard', partition=side)
                report = self.page('report', 'owed-to-lnl', partition=side).context['report']
                self.assertEqual([response.context['owed_by_sga'], response.context['owed_by_clients']],
                                 [section.total.cells['owed'] for section in report.sections])
                self.assertEqual([response.context['owed_by_sga'], response.context['owed_by_clients']],
                                 [Decimal(sga), Decimal(clients)])
                self.assertContains(response, 'href="%s"' % reverse('finance:report', args=['owed-to-lnl']), count=2)
                self.assertContains(response, '%s event%s not yet paid in full' % (events, '' if events == 1 else 's'))


    def test_the_dashboard_names_what_sga_took_back_and_not_what_it_returned(self):
        taken = take_back(make_request(), '40.00', days_ago(400))
        response = self.page('dashboard', fy='all')
        self.assertContains(response, 'net of $40.00 SGA took back')
        self.assertEqual((response.context['total_revenue'], response.context['total_expense']),
                         (Decimal('-40.00'), Decimal('0.00')))
        ParsedTransaction.objects.create(
            parent_transaction=payment('26100003-ISD', '15.00', days_ago(0)), amount=Decimal('15.00'),
            effective_date=days_ago(0), status=TransactionStatus.SETTLED, refund_of=taken, fund_source=fund('sga_fr'))
        response = self.page('dashboard', fy=year())
        self.assertEqual([(row['amount'], row['taken_back']) for row in response.context['revenue_sources']],
                         [(Decimal('15.00'), Decimal('-15.00'))])
        self.assertNotContains(response, 'SGA took back')


class SGAPagesAgreeTests(EdgeTestCase):
    """ A request and a budget, from the form to what SGA is asked for, with the same figures on every page. """

    def request_form(self, lines, **extra):
        data = {'kind': 'request', 'name': 'Console', 'reference': 'F.%s.44' % yy(), 'fiscal_year': str(year()),
                'line_items-TOTAL_FORMS': len(lines), 'line_items-INITIAL_FORMS': sum('id' in line for line in lines)}
        for n, line in enumerate(lines):
            data.update({'line_items-%s-%s' % (n, key): value for key, value in dict(line, sort_order=n).items()})
        return dict(data, **extra)

    def settle(self, memo, amount, **boxes):
        """ A Workday line settled in the queue, as the row's form sends it. """
        line = workday(memo, amount)
        response = self.client.post(reverse('finance:reconcile', args=[line.pk]),
                                    {'txn%s-%s' % (line.pk, key): value for key, value in boxes.items()},
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200, response.content)
        return line.slices.get()

    def said(self, fr):
        """ ``(approved, spent, remaining)`` of a request or a budget, the same on each page that says it. """
        detail = self.page('fr-detail', fr.pk).context
        listed = self.page('fr-list', fy=year()).context
        row = [r for r in listed['requests'] + [box['budget'] for box in listed['budgets']] if r.pk == fr.pk][0]
        card = [r for r in self.page('dashboard', fy=year()).context['funding_requests'] if r['obj'].pk == fr.pk][0]
        said = {(f.total_awarded, f.total_spent, f.total_remaining) for f in (detail['fr'], row)}
        said.add((card['awarded'] or Decimal('0.00'), card['spent'], card['remaining']))
        self.assertEqual(len(said), 1, said)
        return said.pop()

    def test_a_request_from_draft_to_paid_back(self):
        self.send('fr-new', **self.request_form([{'name': 'Desk', 'amount_requested': '900.00'},
                                                 {'name': 'Case', 'amount_requested': '100.00'}]))
        fr = FundingRequest.objects.get()
        desk, case = fr.line_items.order_by('sort_order')
        self.assertEqual(self.said(fr), (Decimal('0.00'), Decimal('0.00'), None))

        self.send('fr-edit', fr.pk, **self.request_form([
            {'id': desk.pk, 'name': 'Desk', 'amount_requested': '900.00', 'amount_awarded': '800.00'},
            {'id': case.pk, 'name': 'Case', 'amount_requested': '100.00', 'amount_awarded': '0'}],
            date_approved=days_ago(20)))
        self.assertEqual(self.said(fr), (Decimal('800.00'), Decimal('0.00'), Decimal('800.00')))

        console = ProjectTag.objects.create(name='Console')
        self.settle('Desk', '-750.25', fund_source=fund('sga_fr').pk, fr_line_target=desk.pk,
                    lnl_spend_category=category('consumables').pk, project_tag=console.pk)
        self.assertEqual(self.said(fr), (Decimal('800.00'), Decimal('750.25'), Decimal('49.75')))
        form = self.page('report', 'fr-report-form', request=fr.pk).context['report']
        self.assertEqual({stat.label: stat.value for stat in form.stats}['Total spent'], Decimal('750.25'))
        self.assertEqual(self.page('dashboard').context['owed_by_sga'], Decimal('750.25'))
        project = self.page('projects-detail', console.pk, fy='all').context
        self.assertEqual((project['total_cost'], project['lifetime_cost']), (Decimal('750.25'), Decimal('750.25')))

        self.settle('F.%s.44 Console' % yy(), '750.25', fund_source=fund('sga_fr').pk, funding_request=fr.pk,
                    non_event_revenue_type=revenue_source('sga_fr_reimbursement').pk)
        self.assertEqual(self.said(fr), (Decimal('800.00'), Decimal('750.25'), Decimal('49.75')))
        self.assertEqual(self.page('dashboard').context['owed_by_sga'], Decimal('0.00'))
        self.assertEqual(self.page('fr-detail', fr.pk).context['fr'].awaiting_sga, Decimal('0.00'))

    def test_a_budget_loaded_changed_and_reported(self):
        budget = make_budget()
        group = BudgetCategory.objects.create(funding_request=budget, name='Consumables')
        lines = [FRLineItem.objects.create(funding_request=budget, name=name, number=number, category=group,
                                           amount_awarded=Decimal('50.00'))
                 for name, number in (('Gaff tape', '4521'), ('Batteries', '4522'))]
        self.assertEqual(self.said(budget), (Decimal('100.00'), Decimal('0.00'), Decimal('100.00')))
        self.send('fr-edit', budget.pk, **budget_form(budget, lines, [group], **{'line_items-1-amount_awarded': '60.00'}))
        self.settle('Gaff tape', '-33.34', fund_source=fund('sga_budget').pk, fr_line_target=lines[0].pk,
                    lnl_spend_category=category('consumables').pk)
        self.assertEqual(self.said(budget), (Decimal('160.00'), Decimal('33.34'), Decimal('126.66')))
        context = self.page('fr-detail', budget.pk).context
        self.assertEqual(context['groups'][0]['totals'].total_remaining, Decimal('126.66'))
        form = self.page('report', 'budget-report-form', budget=budget.pk)
        self.assertContains(form, '$33.34')


def budget_form(budget, lines, categories, **changes):
    """ What the budget's form sends, for the lines and categories it was opened with, each line approved for $100. """
    data = {'kind': 'budget', 'name': budget.name, 'fiscal_year': str(budget.fiscal_year),
            'line_items-TOTAL_FORMS': len(lines), 'line_items-INITIAL_FORMS': len(lines),
            'budget_categories-TOTAL_FORMS': len(categories), 'budget_categories-INITIAL_FORMS': len(categories)}
    for n, group in enumerate(categories):
        data.update({'budget_categories-%s-id' % n: group.pk, 'budget_categories-%s-key' % n: group.pk,
                     'budget_categories-%s-name' % n: group.name, 'budget_categories-%s-sort_order' % n: n})
    for n, line in enumerate(lines):
        data.update({'line_items-%s-id' % n: line.pk, 'line_items-%s-name' % n: line.name,
                     'line_items-%s-number' % n: line.number, 'line_items-%s-amount_awarded' % n: '100.00',
                     'line_items-%s-category_key' % n: line.category_id or '', 'line_items-%s-sort_order' % n: n})
    return dict(data, **changes)


class AddressTests(EdgeTestCase):

    def test_a_bill_under_an_id_no_event_could_have_is_not_found(self):
        made = bill(priced('Spring Gala', '500.00'), '500.00')
        for name in ('bill-paid', 'bill-sent', 'bill-worktag', 'bill-isd', 'bill-edit', 'bill-delete', 'bill-email'):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse('finance:' + name, args=[TOO_LONG, made.pk])).status_code, 404)
        for name, args in (('bill-unpaid', [TOO_LONG, made.pk]), ('no-bill-needed-undo', [TOO_LONG])):
            with self.subTest(name):
                self.assertEqual(self.client.post(reverse('finance:' + name, args=args)).status_code, 404)

    def test_a_charge_is_changed_only_through_its_own_bill(self):
        paid, unpaid = multibill([priced('Film 1', '150.00')], paid_days_ago=1), multibill([priced('Film 2', '150.00')])
        extra = MultiBillingCharge.objects.create(multibilling=paid, kind=MultiBillingCharge.ONE_OFF, description='Extra crew',
                                                  unit_price=Decimal('25.00'))
        for name in ('multibill-charge-edit', 'multibill-charge-delete'):
            with self.subTest(name):
                response = self.client.post(reverse('finance:' + name, args=[unpaid.pk, extra.pk]), {
                    'kind': 'oneoff', 'description': 'Changed', 'unit_price': '1.00', 'quantity': '1'})
                self.assertEqual(response.status_code, 404)
        self.assertEqual(MultiBillingCharge.objects.get().description, 'Extra crew')

    def test_a_new_multibill_ticks_only_ids_an_event_could_have(self):
        film = priced('Film 1', '150.00')
        response = self.client.get(reverse('finance:multibill-new'), {'events': [TOO_LONG, '\u00b2', film.pk]})
        self.assertEqual((response.status_code, response.context['chosen']), (200, [film.pk]))

    def test_the_ledger_leaves_out_a_filter_that_names_nothing(self):
        filed(priced('Spring Gala', '500.00'), '500.00', days_ago(4))
        tag = ProjectTag.objects.create(name='Console')
        for query in ({'project': TOO_LONG}, {'event': TOO_LONG}, {'multibill': TOO_LONG}, {'project': '\u00b2'},
                      {'event': '9' * 5000}):
            with self.subTest(query):
                self.assertEqual(len(self.page('ledger', fy='all', **query).context['page_obj']), 1)
        self.assertEqual(len(self.page('ledger', fy='all', project=tag.pk).context['page_obj']), 0)

    def test_a_report_form_for_a_request_budget_or_line_that_cannot_be_is_not_found(self):
        self.grant('view_subledger_receipts')
        make_budget()
        for slug, query in (('fr-report-form', {'request': '9' * 5000}), ('budget-report-form', {'budget': '9' * 5000}),
                            ('budget-report-form', {'format': 'pdf', 'line': '9' * 5000})):
            with self.subTest(sorted(query)):
                self.assertEqual(self.client.get(reverse('finance:report', args=[slug]), query).status_code, 404)

    def test_the_forms_that_make_send_and_delete_a_bill_open_over_a_correction(self):
        gala = priced('Spring Gala', '500.00')
        first, second = bill(gala, '500.00'), bill(gala, '450.00', billed_days_ago=2)
        self.page('bill-new', gala.pk)
        for made in (first, second):
            self.page('bill-delete', gala.pk, made.pk)
            self.page('bill-email', gala.pk, made.pk)
        self.page('no-bill-needed', priced('Open House', '0.00').pk)
        self.page('multibill-new')
        made = multibill([priced('Film 1', '150.00'), priced('Film 2', '150.00')])
        self.page('multibill-delete', made.pk)
        self.page('multibill-email', made.pk)


class OldEventTests(EdgeTestCase):
    def test_a_2012_events_bill_email_gives_no_address_to_pay_at(self):
        old = EventFactory.create(event_name='Old gala')
        draft = self.page('bill-email', old.pk, bill(old, '50.00').pk).context['form'].initial['message']
        self.assertIn("Attached is the invoice for Old gala. We can't take cash", draft)
        self.assertNotIn('enter-worktag', draft)
        new = show('Gala')
        self.assertIn('?verification=%s. We' % new.workday_form_hash,
                      self.page('bill-email', new.pk, bill(new, '50.00').pk).context['form'].initial['message'])


class GroupTests(EdgeTestCase):
    def test_an_event_in_a_group_is_offered_its_groups_bill_and_never_one_of_its_own(self):
        self.grant('view_event_billing')
        term = EventGroup.objects.create(name='Fall films', reviewed_on=timezone.now())
        for bulk in (False, True):
            film = show('Film %s' % bulk)
            BaseEvent.objects.filter(pk=film.pk).update(group=term, billed_in_bulk=bulk)
            alone = reverse('finance:bill-new', args=[film.pk])
            self.assertRedirects(self.client.get(alone), reverse('events:group', args=[term.pk]))
            for page in (self.page('billing', fy='all'), self.client.get(reverse('events:detail', args=[film.pk]))):
                with self.subTest(bulk=bulk, page=page.request['PATH_INFO']):
                    self.assertContains(page, 'Bill with its group')
                    self.assertNotContains(page, alone)


class LimitTests(EdgeTestCase):

    def test_a_charge_that_takes_the_bill_past_the_biggest_total_is_refused(self):
        made = multibill([priced('Film 1', '150.00'), priced('Film 2', '150.00')])
        typed = {'kind': 'oneoff', 'description': 'Extra crew', 'unit_price': '250.00'}
        response = self.client.post(reverse('finance:multibill-charge-new', args=[made.pk]), dict(typed, quantity='5000'))
        self.assertContains(response, 'That would bring the bill to $1,250,300.00.')
        self.assertFalse(MultiBillingCharge.objects.exists())

        self.send('multibill-charge-new', made.pk, **dict(typed, quantity='5'))
        extra = MultiBillingCharge.objects.get()
        # Changing one replaces what it came to, so it can go right up to the most there is room for.
        self.send('multibill-charge-edit', made.pk, extra.pk, **dict(typed, unit_price='999699.99', quantity='1'))
        self.assertEqual(MultiBilling.objects.get(pk=made.pk).amount, Decimal('999999.99'))
        self.page('multibill-detail', made.pk)
        # A percentage is of the events' $300.00, not of what the bill comes to.
        response = self.client.post(reverse('finance:multibill-charge-new', args=[made.pk]),
                                    {'kind': 'percent', 'description': 'Late fee', 'percent': '10'})
        self.assertContains(response, 'That would bring the bill to $1,000,029.99.')

    def test_events_whose_prices_pass_the_biggest_total_leave_the_bill_as_it_was(self):
        org = OrgFactory.create(name='Chess Club', exec_email='chess@example.com')
        films = [priced('Film 1', '500000.00', client=org), priced('Film 2', '499000.00', client=org)]
        made = multibill(films, org=org)
        credit = MultiBillingCharge.objects.create(multibilling=made, kind=MultiBillingCharge.ONE_OFF, description='Credit',
                                                   unit_price=Decimal('-10.00'))
        made.recalculate()
        EventArbitrary.objects.create(event=films[0], key_name='More', key_value=Decimal('2000.00'), key_quantity=1)

        over, over_without_credit = ('That would bring the bill to $1,000,990.00.', 'That would bring the bill to $1,001,000.00.')
        typed = {'events': [film.pk for film in films], 'org': org.pk, 'date_billed': days_ago(1)}
        email = {'subject': 'Your bill', 'message': 'Attached.', 'email_to_orgs': [org.pk]}
        for name, args, data, said in (
                ('multibill-update-total', [made.pk], {}, over),
                ('multibill-charge-delete', [made.pk, credit.pk], {}, over_without_credit),
                ('multibill-edit', [made.pk], dict(typed, name='Renamed'), over),
                ('multibill-email', [made.pk], email, over)):
            with self.subTest(name):
                self.assertContains(self.client.post(reverse('finance:' + name, args=args), data, follow=True), said)
        kept = MultiBilling.objects.get(pk=made.pk)
        self.assertEqual((kept.amount, kept.name, kept.charges.count(), kept.multibillingemail_set.count()),
                         (Decimal('998990.00'), made.name, 1, 0))
        self.page('multibill-detail', made.pk)

        # A credit that brings it back under is the way out.
        self.send('multibill-charge-new', made.pk, kind='oneoff', description='Agreed', unit_price='-5000.00', quantity='1')
        self.assertEqual(MultiBilling.objects.get(pk=made.pk).amount, Decimal('995990.00'))

    def test_a_new_multibill_past_the_biggest_total_is_refused(self):
        org = OrgFactory.create(name='Chess Club')
        films = [priced(name, '600000.00', client=org) for name in ('Film 1', 'Film 2')]
        response = self.client.post(reverse('finance:multibill-new') + '?show_nonbulk_events=true', {
            'events': [film.pk for film in films], 'org': org.pk, 'date_billed': days_ago(1), 'name': 'Films'})
        self.assertContains(response, 'That would bring the bill to $1,200,000.00.')
        self.assertFalse(MultiBilling.objects.exists())

    def test_a_budgets_form_left_open_while_a_line_and_a_category_were_deleted_says_so(self):
        budget = make_budget()
        group = BudgetCategory.objects.create(funding_request=budget, name='Consumables')
        lines = [FRLineItem.objects.create(funding_request=budget, name=name, number=number, category=group,
                                           amount_awarded=Decimal('50.00'))
                 for name, number in (('Gaff tape', '4521'), ('Batteries', '4522'))]
        sent = budget_form(budget, lines, [group])
        lines[0].delete()
        group.delete()
        response = self.client.post(reverse('finance:fr-edit', args=[budget.pk]), sent)
        self.assertContains(response, 'Someone deleted this line while the form was open.', count=1)
        self.assertContains(response, 'Someone deleted this category while the form was open.', count=1)
        self.assertEqual(FRLineItem.objects.get().amount_awarded, Decimal('50.00'))
        # Taking both off, as it says to, saves the rest.
        self.send('fr-edit', budget.pk, **dict(sent, **{'line_items-0-DELETE': 'on', 'budget_categories-0-DELETE': 'on'}))
        self.assertEqual((FRLineItem.objects.get().amount_awarded, FRLineItem.objects.get().category), (Decimal('100.00'), None))
