"""
What the finance pages ask of the database, and that what is worked out for a
whole page at once is what the slower one-at-a-time code gives.

* **The queries.** A page asks as many with five of everything as with two.
  Each page here once asked for something again for every row: a multi-bill's
  events and their prices, the emails that sent a bill, a dropdown's choices.
* **The totals.** ``billing_totals``, ``latest_bills`` and ``event_pnl_rows``
  asked for one flag skip loading the events that don't count, so they are
  held to the figures of the code that loads every one.
* **The queue's suggestions.** A page looks up what its lines could be about
  once (``suggestions.Candidates``), and each line is suggested what it would
  be by itself.
"""
import datetime
from decimal import Decimal
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from events.models import BaseEvent, EventArbitrary, Rental, Service, ServiceInstance
from events.tests.generators import CategoryFactory, OrgFactory
from events.views.flow import _books
from finance.billing import STAGES
from finance import activity
from finance.balances import Books
from finance.calculators import billing_totals, event_pnl_rows, latest_bill, latest_bills
from finance.models import (FRLineItem, FundingRequest, ParsedTransaction, TransactionStatus, WorkdayTransaction,
                            current_fiscal_year, reset_finance_cache)
from finance.suggestions import Candidates, MemoFields, Suggestion, active_suggestion_rules, suggest_all
from finance.tests.test_bill_payments import filed, payment, recorded
from finance.tests.test_billing_page import bill, days_ago, multibill, show
from finance.tests.test_revenue_sources import CacheResetMixin
from finance.tests.test_views import FinanceViewTestCase
from finance.tests.util import category, encumbrance, fund

RAN = datetime.date(2025, 9, 10)
PAID_IN = datetime.date(2025, 10, 15)


class SeasonFixture:
    """ Shows billed every way there is, a few of each at a time. """

    def build(self):
        self.lighting = CategoryFactory.create(name='Lighting')
        self.service = Service.objects.create(longname='L1', base_cost=Decimal('100.00'), addtl_cost=0,
                                              category=self.lighting)
        self.request = FundingRequest.objects.create(name='Spring gear', fiscal_year=2026, reference='F.26.1')

    def priced(self, name, client=None):
        """ A show with a service, hired gear and a one-off charge, for a client of its own. """
        event = show(name, client or OrgFactory.create(name='Client of %s' % name), start=RAN)
        ServiceInstance.objects.create(event=event, service=self.service)
        Rental.objects.create(event=event, name='Fixture', cost=Decimal('20.00'), quantity=2)
        EventArbitrary.objects.create(event=event, key_name='Damage', key_value=Decimal('10.00'), key_quantity=1)
        return event

    def season(self, number):
        """ One more of everything. """
        ready = self.priced('Ready %s' % number)
        unpaid = self.priced('Unpaid %s' % number)
        bill(unpaid, '150.00', emailed_days_ago=5)
        paid = self.priced('Paid %s' % number)
        bill(paid, '80.00', emailed_days_ago=9, paid_days_ago=1)
        filed(paid, '80.00', PAID_IN)
        # On a multi-bill sent and partly paid, on one that is paid, and on both kinds of bill at once.
        films = [self.priced('Film %s.%s' % (number, part)) for part in range(2)]
        sent = multibill(films, OrgFactory.create(name='Films %s' % number), emailed_days_ago=4,
                         name='' if number % 2 else 'Films %s' % number)
        done = [self.priced('Done %s.%s' % (number, part)) for part in range(2)]
        multibill(done, OrgFactory.create(name='Done %s' % number), emailed_days_ago=9, paid_days_ago=2)
        ParsedTransaction.objects.create(
            parent_transaction=payment('2510000%s-ISD' % number, '100.00', PAID_IN), amount=Decimal('100.00'),
            effective_date=PAID_IN, status=TransactionStatus.SETTLED, linked_multibill=sent,
            fund_source=fund('legacy'))
        # Lost money on: hired gear charged to it and nothing received.
        self.cost(ready, 'C%s' % number, '-55.00')
        # Waiting in the queue: a cost and a payment. And something encumbered.
        self.make_txn('Q%s' % number, '-30.00', date=PAID_IN, memo='Rental for Ready %s' % number)
        payment('2520000%s-ISD' % number, '40.00', PAID_IN)
        ParsedTransaction.objects.create(
            encumbrance=encumbrance('Order %s' % number, PAID_IN), amount=Decimal('-30.00'), effective_date=PAID_IN,
            description='Order %s' % number, fund_source=fund('legacy'), lnl_spend_category=category())
        FRLineItem.objects.create(funding_request=self.request, name='Line %s' % number,
                                  amount_requested=Decimal('100.00'), amount_awarded=Decimal('100.00'))
        return ready, unpaid, paid, films, done

    def cost(self, event, op, amount):
        return ParsedTransaction.objects.create(
            parent_transaction=self.make_txn(op, amount, date=PAID_IN), amount=Decimal(amount), effective_date=PAID_IN,
            status=TransactionStatus.SETTLED, linked_event=event, fund_source=fund('legacy'),
            lnl_spend_category=category())


class PageQueryTests(SeasonFixture, CacheResetMixin, FinanceViewTestCase):
    def setUp(self):
        super().setUp()
        self.build()
        self.user.is_superuser = True
        self.user.save()

    def queries(self, url):
        reset_finance_cache()
        with CaptureQueriesContext(connection) as captured:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        return len(captured)

    def test_more_rows_take_no_more_queries(self):
        for number in range(2):
            self.season(number)
        report = [reverse('finance:report', args=[slug]) + '?fy=2026' for slug in (
            'events', 'owed-to-lnl', 'fund-balances', 'income-and-spending')]
        pages = report + [reverse('finance:%s' % name) + '?fy=2026' for name in (
            'dashboard', 'balances', 'events', 'ledger', 'fr-list', 'multibill-list')]
        pages += [reverse('finance:billing') + '?fy=2026&stage=%s' % stage for stage in STAGES]
        pages.append(reverse('finance:fr-edit', args=[self.request.pk]))
        # The year the bills here were made in, so these two have some unpaid to count.
        pages += [reverse('finance:report', args=[slug]) + '?fy=%s' % current_fiscal_year()
                  for slug in ('profit-and-loss', 'balance-sheet')]
        pages.append(reverse('admin:finance_multibilling_changelist'))
        few = {page: self.queries(page) for page in pages}
        for number in range(2, 5):
            self.season(number)
        for page in pages:
            with self.subTest(page=page):
                self.assertLessEqual(self.queries(page), few[page])

    def test_a_longer_queue_asks_no_more(self):
        """
        Its dropdowns are read once, and so is what its rows could be about: a
        payment once asked after its ISD number, its show and its amount (5
        queries a row), and a rental after its shows (4).
        """
        for number in range(2):
            self.season(number)
        few = self.queries(reverse('finance:queue') + '?fy=2026')
        for number in range(2, 5):
            self.season(number)
        self.assertLessEqual(self.queries(reverse('finance:queue') + '?fy=2026'), few)

    def test_a_day_asked_after_another_loads_only_what_is_new(self):
        """ Profit and loss asks for up to four days, and every one once loaded each unpaid bill again. """
        self.season(0)
        later = self.priced('Later')
        bill(later, '90.00', billed_days_ago=2)
        days = [days_ago(count) for count in (5, 0, 5, 15)]
        books, found = Books(), []
        for day in days:
            with CaptureQueriesContext(connection) as captured:
                found.append({item.event.pk: item for item in books.billed_events(day)})
            alone = {item.event.pk: item for item in Books().billed_events(day)}
            self.assertEqual({pk: item[2:] for pk, item in found[-1].items()},
                             {pk: item[2:] for pk, item in alone.items()})
        self.assertEqual(set(found[1]) - set(found[0]), {later.pk})
        self.assertTrue(found[3])
        self.assertEqual(len(captured), 0)

    def test_an_event_page_prices_its_multibill_once(self):
        """ Its figures and the list of entries under them share out the same payment. """
        films = self.season(0)[3]
        with mock.patch('finance.activity.priced_shows', wraps=activity.priced_shows) as priced:
            shown = _books(self.user, films[0])
        self.assertEqual(shown['finance']['received'], Decimal('50.00'))
        self.assertEqual([share for _, share in shown['finance_entries']], [Decimal('50.00')])
        self.assertEqual(priced.call_count, 1)

    def test_a_multibill_loads_its_events_once(self):
        shows = [self.priced('Film %s' % number) for number in range(5)]
        two, five = multibill(shows[:2]), multibill(shows)
        for name in ('multibill-detail', 'multibill-email'):
            with self.subTest(page=name):
                few, many = [self.queries(reverse('finance:%s' % name, args=[made.pk])) for made in (two, five)]
                self.assertLessEqual(many, few)

    def test_a_request_and_an_encumbrance_read_their_lines_once(self):
        held = encumbrance('A big order', PAID_IN)
        pages = [reverse('finance:fr-detail', args=[self.request.pk]), reverse('finance:encumbrance-edit', args=[held.pk])]
        counts = []
        for more in (2, 3):
            for number in range(more):
                line = FRLineItem.objects.create(
                    funding_request=self.request, name='Line %s.%s' % (more, number),
                    amount_requested=Decimal('100.00'), amount_awarded=Decimal('100.00'))
                ParsedTransaction.objects.create(
                    parent_transaction=self.make_txn('LINE-%s-%s' % (more, number), '-5.00', date=PAID_IN),
                    amount=Decimal('-5.00'), effective_date=PAID_IN, status=TransactionStatus.SETTLED,
                    fr_line_target=line, fund_source=fund('legacy'), lnl_spend_category=category())
                ParsedTransaction.objects.create(
                    encumbrance=held, amount=Decimal('-30.00'), effective_date=PAID_IN, description='Part %s' % number,
                    fund_source=fund('legacy'), lnl_spend_category=category())
            for page in pages:
                self.queries(page)
            counts.append([self.queries(page) for page in pages])
        self.assertEqual(*counts)

    def test_a_split_reads_its_dropdowns_once(self):
        lines = []
        for op, parts in (('SPLIT-2', 2), ('SPLIT-5', 5)):
            line = self.make_txn(op, '-100.00', date=PAID_IN)
            for _ in range(parts):
                ParsedTransaction.objects.create(
                    parent_transaction=line, amount=line.net_amount / parts, effective_date=PAID_IN,
                    fund_source=fund('legacy'), lnl_spend_category=category())
            lines.append(line)
        few, many = [self.queries(reverse('finance:txn-detail', args=[line.pk])) for line in lines]
        self.assertLessEqual(many, few)


class WorkedOutAtOnceTests(SeasonFixture, CacheResetMixin, FinanceViewTestCase):
    def setUp(self):
        super().setUp()
        self.build()
        for number in range(2):
            self.season(number)
        # A bill of its own beats a multi-bill, whichever is later, and the later of two bills stands.
        both = self.priced('Both')
        bill(both, '10.00', billed_days_ago=30)
        bill(both, '12.00', billed_days_ago=25)
        multibill([both, self.priced('Other')], name='Overlap')

    def test_the_bill_that_stands_is_the_same_one(self):
        events = list(BaseEvent.objects.all())
        found = latest_bills([event.pk for event in events])
        for event in events:
            stands = latest_bill(event)
            row = found.get(event.pk)
            self.assertEqual(row and (row.model, row.pk, row.amount, row.date_paid),
                             stands and (type(stands), stands.pk, stands.amount, stands.date_paid), event)

    def test_the_totals_are_the_rows_added_up(self):
        rows = event_pnl_rows(2026, include_unlinked=True)
        owed = [row for row in rows if row['owed'] > 0]
        self.assertTrue(owed)
        self.assertEqual(billing_totals(2026), {
            'billed': sum(row['billed'] for row in rows if row['billed'] is not None),
            'owed': sum(row['owed'] for row in owed), 'unpaid': len(owed),
            'oldest': max(row['days_owed'] for row in owed)})

    def test_one_flag_gives_the_rows_with_it(self):
        rows = event_pnl_rows(2026, include_unlinked=True)
        for flag in ('loss', 'billed_not_received'):
            wanted = [(row['event'].pk, row['margin'], row['owed']) for row in rows if flag in row['flag_keys']]
            self.assertTrue(wanted, flag)
            self.assertEqual([(row['event'].pk, row['margin'], row['owed'])
                              for row in event_pnl_rows(2026, include_unlinked=True, flag=flag)], wanted)


def plain(value):
    """ A line's suggestions as plain values, to compare two ways of working them out. """
    if isinstance(value, Suggestion):
        return ('suggestion', plain(value.value), value.confidence, value.reason, value.label, value.source)
    if isinstance(value, MemoFields):
        return repr(value)
    if isinstance(value, dict):
        return {key: plain(each) for key, each in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(each) for each in value]
    return (type(value).__name__, value.pk) if hasattr(value, 'pk') else value


class SuggestedAtOnceTests(SeasonFixture, CacheResetMixin, FinanceViewTestCase):
    """
    A page of the queue looks up what its lines could be about once
    (``suggestions.Candidates``). Each line has to be suggested exactly what
    it would be alone, where the database itself is asked.
    """

    def setUp(self):
        super().setUp()
        self.build()

    def cost(self, memo, amount='-250.00', date=PAID_IN):
        return self.make_txn('COST-%s' % WorkdayTransaction.objects.count(), amount, date=date, memo=memo)

    def both_ways(self, lines):
        """ ``{line pk: suggestions}`` alone, after checking a page of them comes to the same with fewer queries. """
        rules = active_suggestion_rules()
        with CaptureQueriesContext(connection) as alone:
            wanted = {line.pk: plain(suggest_all(line, rules=rules)) for line in lines}
        with CaptureQueriesContext(connection) as together:
            candidates = Candidates(lines)
            found = {line.pk: plain(suggest_all(line, rules=rules, candidates=candidates)) for line in lines}
        self.assertEqual(found, wanted)
        self.assertLess(len(together), len(alone))
        self.asked = [query['sql'] for query in together]
        return wanted

    def test_events_named_in_memos(self):
        # The same show three years running, and a rental that only resembles one.
        for year in (2023, 2024, 2025):
            show('Winter Gala', start=datetime.date(year, 9, 20))
        show('Lantern Walk', start=RAN)
        named = self.cost('Truss hire (Winter Gala)')
        guessed = self.cost('Lantern rental')
        nothing = [self.cost('Gaff tape %s' % number) for number in range(3)]
        paid = payment('25300001-ISD', '75.00', PAID_IN, memo='Lens and Lights services for Winter Gala')
        found = self.both_ways([named, guessed, *nothing, paid])
        gala = BaseEvent.objects.filter(event_name='Winter Gala').latest('datetime_start')
        self.assertEqual(found[named.pk]['linked_event'][1], gala.pk)
        self.assertEqual(found[paid.pk]['linked_event'][1], gala.pk)
        self.assertEqual(found[guessed.pk]['linked_event'][-1], 'guess')
        self.assertEqual([found[line.pk]['linked_event'] for line in nothing], [None] * 3)
        # The names are asked after once for the page, and the shows near the rental once.
        self.assertEqual(len([sql for sql in self.asked if 'FROM "events_baseevent"' in sql and 'LIKE' in sql]), 1)

    def test_what_only_the_database_can_say_is_asked_of_it(self):
        """
        Two shows as near as each other, which its order settles, and a name
        in other capitals or with an accent, which it compares by its own rules.
        """
        twins = [show('Open Mic', start=datetime.date(2025, 10, day)).pk for day in (10, 20)]
        twice = self.cost('Cables (Open Mic)')
        found = self.both_ways([twice, self.cost('Gaff tape'), self.cost('Tie line')])
        self.assertIn(found[twice.pk]['linked_event'][1], twins)
        cafe = show('Caf\u00e9 Night', start=RAN)
        gala = show('Winter Gala', start=RAN)
        accent, plain_letters = self.cost('Linens (Caf\u00e9 Night)'), self.cost('Linens (Cafe Night)')
        capitals = self.cost('Truss hire (WINTER GALA)')
        rules, candidates = active_suggestion_rules(), Candidates([accent, plain_letters, capitals])
        for line in (accent, plain_letters, capitals):
            self.assertEqual(plain(suggest_all(line, rules=rules, candidates=candidates)),
                             plain(suggest_all(line, rules=rules)))
        self.assertEqual(suggest_all(accent, rules=rules, candidates=candidates)['linked_event'].value, cafe.pk)
        self.assertEqual(suggest_all(capitals, rules=rules, candidates=candidates)['linked_event'].value, gala.pk)
        # Not from its own reading of the capitals: every name was the database's to compare.
        self.assertIsNone(candidates.events_named(['WINTER GALA'], None, lambda event: 0))

    def test_bills_by_number_and_by_amount(self):
        one = recorded(bill(self.priced('Fall Concert'), '120.00'), '25400001-ISD')
        films = [self.priced('Film %s' % number) for number in range(2)]
        covered = recorded(multibill(films), '25400002-ISD')
        for name in ('Twin A', 'Twin B'):
            recorded(bill(self.priced(name), '60.00'), '25400003-ISD')
        by_number = payment('25400001-ISD', '120.00', PAID_IN)
        by_multibill = payment('25400002-ISD', '300.00', PAID_IN)
        on_two = payment('25400003-ISD', '60.00', PAID_IN)
        # No number on file: the memo names one of the bill's films, or only the amount fits.
        by_film = payment('25400004-ISD', '300.00', PAID_IN, memo='Lens and Lights services for Film 1')
        by_amount = payment('25400005-ISD', '300.00', days_ago(2))
        unknown = payment('25400006-ISD', '41.00', PAID_IN)
        found = self.both_ways([by_number, by_multibill, on_two, by_film, by_amount, unknown])
        self.assertEqual(found[by_number.pk]['isd_bill'], ('Billing', one.pk))
        self.assertEqual(found[by_multibill.pk]['isd_bill'], ('MultiBilling', covered.pk))
        self.assertIn('is recorded on', found[on_two.pk]['warning'])
        self.assertEqual(found[by_film.pk]['linked_multibill'][1], covered.pk)
        self.assertEqual(found[by_film.pk]['linked_multibill'][-1], 'memo')
        self.assertEqual(found[by_amount.pk]['linked_multibill'][-1], 'guess')
        self.assertIsNone(found[unknown.pk]['linked_multibill'])

    def test_purchases_a_credit_reverses(self):
        bought = self.cost('Lamp order', '-80.00', date=RAN)
        entry = ParsedTransaction.objects.create(
            parent_transaction=bought, amount=Decimal('-80.00'), effective_date=RAN, status=TransactionStatus.SETTLED,
            fund_source=fund('legacy'), lnl_spend_category=category())
        for _ in range(2):
            twin = self.cost('Fuse order', '-9.00', date=RAN)
            ParsedTransaction.objects.create(
                parent_transaction=twin, amount=Decimal('-9.00'), effective_date=RAN, status=TransactionStatus.SETTLED,
                fund_source=fund('legacy'), lnl_spend_category=category())
        credit = self.cost('Lamp order', '80.00')
        shouted = self.cost('LAMP ORDER', '80.00', date=PAID_IN + datetime.timedelta(days=1))
        either = self.cost('Fuse order', '9.00')
        other = self.cost('Lamp order', '79.00')
        found = self.both_ways([credit, either, other, shouted])
        self.assertEqual(found[credit.pk]['refund_of'][1], entry.pk)
        self.assertEqual(found[shouted.pk]['refund_of'][1], entry.pk)
        self.assertIsNone(found[either.pk]['refund_of'])
        self.assertIsNone(found[other.pk]['refund_of'])


class NotAskedTwiceTests(SeasonFixture, CacheResetMixin, FinanceViewTestCase):
    """ What a page already has is not asked for, or saved, again. """

    def setUp(self):
        super().setUp()
        self.build()
        self.user.is_superuser = True
        self.user.save()
        for number in range(2):
            self.season(number)

    def test_a_choice_already_remembered_is_not_saved_again(self):
        """ Every finance link carries the year and the side, and the session was saved on each page for them. """
        url = reverse('finance:ledger') + '?fy=2026&partition=event'
        self.client.get(url)
        with CaptureQueriesContext(connection) as asked:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual([q['sql'] for q in asked if 'django_session' in q['sql'] and not q['sql'].startswith('SELECT')],
                         [])
        # A new choice is still kept, for the next page opened without one.
        self.client.get(reverse('finance:ledger') + '?fy=2025&partition=projection')
        session = self.client.session
        self.assertEqual((session['finance_fy'], session['finance_partition']), (2025, 'projection'))

    def test_the_other_shows_on_a_multibill_are_loaded_plain(self):
        """ A share and what is owed read which shows a multi-bill covers, so they are not fetched as their own kind. """
        rows = [row for row in event_pnl_rows(2026, include_unlinked=True) if row['billed_source'] == 'multibill']
        self.assertTrue(rows)
        with self.assertNumQueries(0):
            kinds = {type(event) for row in rows for event in row['bill'].events.all()}
        self.assertEqual(kinds, {BaseEvent})

    def test_a_longer_list_of_events_builds_no_more_querysets(self):
        """
        Django's prefetch builds a queryset for each event and each of its
        relations, which was most of the time the Events tab took for every
        year. The events come with their clients, hired gear and bills as
        plain lists, so only the ones on a multi-bill build any.
        """
        from django.db.models.sql import Query

        def built():
            with mock.patch.object(Query, 'clone', autospec=True, side_effect=Query.clone) as clone:
                rows = event_pnl_rows(2026, include_unlinked=True)
            return clone.call_count, len(rows)

        built()  # the first look fills Django's own caches
        few, listed = built()
        for number in range(6):
            bill(self.priced('Late %s' % number), '90.00')
        many, longer = built()
        self.assertEqual(longer, listed + 6)
        self.assertEqual(many, few)

    def test_the_clients_of_a_longer_list_of_shows_build_no_more_querysets(self):
        """ Analytics and the reports ask who each show was for: its clients come as a plain list too. """
        from django.db.models.sql import Query

        from finance import activity
        from finance.models import client_of

        def built():
            with mock.patch.object(Query, 'clone', autospec=True, side_effect=Query.clone) as clone:
                work = activity.load_work(billed=False, priced=False, costs=False)
            return clone.call_count, work

        built()
        few, work = built()
        for number in range(6):
            self.priced('Late %s' % number)
        many, longer = built()
        self.assertEqual(len(longer), len(work) + 6)
        self.assertEqual(many, few)
        with self.assertNumQueries(0):
            clients = {item.event.pk: item.client for item in longer}
        self.assertEqual(clients, {event.pk: client_of(event) for event in BaseEvent.objects.filter(pk__in=clients)})
        self.assertNotIn(None, clients.values())

    def test_a_report_of_three_periods_prices_its_multibills_once(self):
        """ This year, the same dates last year and all of last year share one set of prices. """
        from finance.reports import Period, income_and_spending
        with CaptureQueriesContext(connection) as asked:
            income_and_spending(Period.for_fiscal_year(2027, datetime.date(2026, 12, 1)))
        self.assertEqual(len([q for q in asked if 'events_serviceinstance' in q['sql']]), 1)
