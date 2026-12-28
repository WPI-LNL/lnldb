"""
What each report says around its figures: its notes, its warnings, the line under each headline and each table's total
line, word for word.

``test_reports`` holds the figures to sums added up by hand. These hold the sentences, which nothing else did, so the
functions that lay a report out can be taken apart and put together again without a word changing. They were written
against the reports as they stood before that, so none of them could fail then: each is a copy of what the page said.
"""
import datetime
from decimal import Decimal

from django.test import TestCase

from events.models import EventKind, Rental
from events.states import State
from finance.models import (Encumbrance, FRLineItem, FundingRequest, FundSource, MultiBilling, ParsedTransaction,
                            TransactionStatus)
from finance.reports import (Period, budget_report_form, event_report, fr_report_form, fund_balances,
                             income_and_spending, owed_to_lnl)
from finance.tests import test_brf
from finance.tests import test_reports as fixtures
from finance.tests.test_balances import checkpoint, filed, line
from finance.tests.test_revenue_sources import make_request, reimburse, spend, take_back
from finance.tests.util import CacheResetMixin, category, fund

TODAY = datetime.date(2026, 10, 1)


def headlines(report):
    """ ``[(label, value as text, the line under it, color)]``. """
    return [(stat.label, str(stat.value), stat.sub, stat.tone) for stat in report.stats]


def totals(report):
    """ ``[(table, the words of its total line)]``. """
    return [(section.title, section.total.values(section.columns)[0] if section.total is not None else None)
            for section in report.sections]


class IncomeAndSpendingWordingTests(CacheResetMixin, TestCase):
    """ FY26 is where the books start. FY27 so far has spending, a bill paid, and money SGA took back. """

    def setUp(self):
        super().setUp()
        fixtures.cost('400.00', datetime.date(2025, 9, 10))
        self.request = make_request()
        take_back(self.request, '100.00', datetime.date(2026, 8, 1))
        fixtures.cost('700.00', datetime.date(2026, 8, 20), slug='food')
        fixtures.income(fixtures.show('Open House', fixtures.when(2026, 9, 18), fixtures.client('Admissions')),
                        '250.00', datetime.date(2026, 9, 20))

    def test_a_running_year(self):
        line(datetime.date(2026, 9, 2), '-75.00', 'Not settled yet')
        line(datetime.date(2026, 9, 3), '-25.00', 'Nor this')
        report = income_and_spending(Period.for_fiscal_year(2027, TODAY))
        self.assertEqual([(column.key, column.label, column.title) for column in report.columns], [
            ('line', 'Line', ''), ('current', 'FY27 to date', ''), ('earlier', 'FY26, same dates', ''),
            ('change', 'Change', 'This period less the same dates a year earlier'), ('full', 'FY26 in full', '')])
        self.assertEqual(totals(report), [('Money in', 'Total money in'), ('Money out', 'Total money out'),
                                          ('Net', 'Money in less money out')])
        self.assertEqual(headlines(report), [
            ('Money in', '150.00', '$0 for FY26, same dates', 'text-success'),
            ('Money out', '-700.00', '($400.00) for FY26, same dates', 'text-danger'),
            ('Net', '-550.00', '($400.00) for FY26, same dates', 'text-danger')])
        self.assertEqual(report.notes, [
            "Money in is income in the ledger: event billing, split by who was billed, and each other source. Money "
            "out is spending that has reached Workday, net of refunds, by spend category. Encumbrances that have not "
            "been charged yet are not counted.",
            "Each entry counts on its own date, so an event billed after it ran counts when the money arrived.",
            "Money in is after $100.00 SGA took back, which undoes a reimbursement or a budget deposit rather than "
            "being spending."])
        self.assertEqual(report.warnings, [
            "2 Workday lines from these dates are still not settled (($100.00) net), so they are not counted here yet."])
        self.assertEqual((report.slug, report.title, report.period, report.dates, report.file_part),
                         ('income-and-spending', 'Income and spending', 'FY27 to date', 'Jul 1, 2026 – Oct 1, 2026',
                          'fy27-to-date'))

    def test_one_line_not_settled(self):
        line(datetime.date(2026, 9, 2), '-75.00', 'Not settled yet')
        report = income_and_spending(Period.for_fiscal_year(2027, TODAY))
        self.assertEqual(report.warnings, [
            "1 Workday line from these dates is still not settled (($75.00) net), so it is not counted here yet."])

    def test_one_fund_on_one_side(self):
        report = income_and_spending(Period.for_fiscal_year(2027, TODAY), is_projection=True, fund=fund('legacy'))
        self.assertEqual(report.notes[2:], ["Only money in Legacy.", "Projection only."])
        self.assertEqual(report.file_part, 'fy27-to-date-legacy')
        report = income_and_spending(Period.for_fiscal_year(2027, TODAY), is_projection=False)
        self.assertEqual(report.notes[-1], "Event Production only.")

    def test_a_year_with_nothing_to_compare_against(self):
        report = income_and_spending(Period.for_fiscal_year(2026, TODAY))
        self.assertEqual(report.notes[2:], [
            "Nothing is compared with FY25: the ledger starts on Jul 1, 2025, after it ended."])
        self.assertEqual(headlines(report)[0], ('Money in', '0.00', '', 'text-body-secondary'))

    def test_a_comparison_that_starts_before_the_books(self):
        report = income_and_spending(Period(datetime.date(2026, 5, 1), datetime.date(2026, 7, 31)))
        self.assertEqual(report.warnings, [
            "The ledger starts on Jul 1, 2025, so the May 1, 2025 – Jul 31, 2025 column has nothing from before then."])

    def test_dates_that_start_before_the_books_themselves(self):
        """ That warning is for a column compared against. The dates asked for get none. """
        report = income_and_spending(Period(datetime.date(2025, 5, 1), datetime.date(2025, 7, 31)))
        self.assertEqual(report.warnings, [])
        self.assertEqual(report.notes[2:], [
            "Nothing is compared with May 1, 2024 – Jul 31, 2024: the ledger starts on Jul 1, 2025, after it ended."])


class FundBalancesWordingTests(CacheResetMixin, TestCase):
    """ FY27 of 226-AG: a Workday balance from the night before it, each fund spent from, and a cost that waits. """

    def setUp(self):
        super().setUp()
        fixtures.cost('1.00', datetime.date(2025, 7, 2))
        checkpoint('226-AG', datetime.date(2026, 6, 30), '500.00')
        fixtures.cost('20.00', datetime.date(2026, 8, 1), 'sga_budget')
        fixtures.cost('30.00', datetime.date(2026, 8, 2), 'sga_fr')
        gala = fixtures.show('Gala', fixtures.when(2026, 9, 10), fixtures.client('Admissions'))
        fixtures.cost('40.00', datetime.date(2026, 9, 12), linked_event=gala)

    def test_the_funds_are_in_the_order_the_admin_gives_them(self):
        """ The account's own money, what waits to join it, then the rest, here with the seeded order turned around. """
        FundSource.objects.filter(slug='sga_fr').update(sort_order=9)
        report = fund_balances(2027, today=TODAY)
        self.assertEqual([section.title for section in report.sections][:1], ['226-AG: Event Production account'])
        self.assertEqual([row.cells['fund'] for row in report.sections[0].rows], [
            'Legacy', 'Event costs awaiting payment', 'SGA Budget', 'SGA Funding Request'])

    def test_a_workday_balance_from_the_night_before_the_year_is_checked(self):
        report = fund_balances(2027, today=TODAY)
        self.assertIn("226-AG: Workday said $500.00 on Jun 30, 2026, and the ledger agrees.", report.notes)


class EventReportWordingTests(TestCase):
    """ Two films on one multi-bill, one of them with gear hired in that cost more than was billed for it. """

    def setUp(self):
        line(datetime.date(2025, 7, 2), '-1.00', 'Opens the books')
        films = EventKind.for_purpose(EventKind.Purpose.FILM)
        filmclub = fixtures.client('FilmClub')
        self.films = [fixtures.show('Film %s' % number, fixtures.when(2026, 9, 10 + number), filmclub)
                      for number in (1, 2)]
        for film in self.films:
            film.kind = films
            film.save()
        bill = MultiBilling.objects.create(name='Fall films', amount=Decimal('300.00'),
                                           date_billed=datetime.date(2026, 9, 20))
        bill.events.set(self.films)
        Rental.objects.create(event=self.films[0], name='Screen', cost=Decimal('50.00'))
        fixtures.cost('400.00', datetime.date(2026, 9, 14), slug='event_subrental', linked_event=self.films[0])
        self.gala = fixtures.show('Gala', fixtures.when(2026, 9, 20), fixtures.client('Admissions'))
        fixtures.bill(self.gala, '1000.00', datetime.date(2026, 9, 22))
        fixtures.income(self.gala, '1000.00', datetime.date(2026, 9, 28))

    def test_every_event(self):
        report = event_report(Period.for_fiscal_year(2027, TODAY), today=TODAY)
        self.assertEqual(totals(report), [('Departments and outside clients', 'Total, 3 events')])
        self.assertEqual([(row.cells['event'], row.note, row.cells['flags']) for row in report.sections[0].rows], [
            ('Film 1', 'share of a multi-bill',
             'Cost LNL more than it brought in; Rental cost more than was billed for it; Billed, not yet received'),
            ('Film 2', 'share of a multi-bill', 'Billed, not yet received'),
            ('Gala', '', 'Paid in full, bill not marked paid')])
        self.assertEqual(headlines(report), [
            ('Events', '3', '3 billed', ''),
            ('Received', '1000.00', 'of $1,300.00 billed', 'text-success'),
            ("LNL's costs", '-400.00', 'none paid by SGA', 'text-danger'),
            ('Margin', '600.00', '1 event lost money', 'text-success'),
            ('Margin on billed events', '60.0', 'of what billed events brought in', ''),
            ('Sub-rentals', '-400.00', 'cost LNL, against $57.50 billed for it; 1 under-billed', '')])
        self.assertEqual(report.notes, [
            "An event belongs to the period it ran in, and every entry linked to it counts, whenever it landed.",
            "Billed is the latest bill, since a re-issued bill replaces the one before. A multi-bill is shared between "
            "its events by what each would have cost alone.",
            "A cost charged to a funding request or the SGA budget is paid by SGA. It is shown, but not counted against "
            "the margin. From FY27 an SGA-funded show is charged only for its sub-rentals and one-off charges.",
            "Events before the books start (Jul 1, 2025) are left out: their payments were never imported."])
        self.assertEqual(report.warnings, [])

    def test_one_side(self):
        films = event_report(Period.for_fiscal_year(2027, TODAY), is_projection=True, today=TODAY)
        self.assertEqual(totals(films), [('Departments and outside clients', 'Total, 2 events')])
        self.assertEqual(films.notes[-1], "Only films. Every entry linked to one counts, on either side.")
        self.assertEqual(headlines(films)[3], ('Margin', '-400.00', '1 event lost money', 'text-danger'))
        others = event_report(Period.for_fiscal_year(2027, TODAY), is_projection=False, today=TODAY)
        self.assertEqual(totals(others), [('Departments and outside clients', 'Total, 1 event')])
        self.assertEqual(others.notes[-1],
                         "Films are left out. Every entry linked to the other events counts, on either side.")
        self.assertEqual(headlines(others)[2:4], [("LNL's costs", '0.00', 'none paid by SGA', 'text-body-secondary'),
                                                  ('Margin', '1000.00', '0 events lost money', 'text-success')])

    def test_events_are_in_the_order_they_ran_whatever_each_made(self):
        """ The Gala ran last and lost the most. """
        fixtures.cost('1500.00', datetime.date(2026, 9, 21), linked_event=self.gala)
        report = event_report(Period.for_fiscal_year(2027, TODAY), today=TODAY)
        self.assertEqual([(row.cells['event'], str(row.cells['margin'])) for row in report.sections[0].rows], [
            ('Film 1', '-400.00'), ('Film 2', '0.00'), ('Gala', '-500.00')])


class OwedToLNLWordingTests(CacheResetMixin, TestCase):
    """ SGA owes on one request, a closed one, and has overpaid another; an event with no client owes on a bill. """

    def setUp(self):
        super().setUp()
        self.request = make_request(closed=True)
        spend(self.request, '1000.00', datetime.date(2026, 6, 1))
        reimburse(self.request, '400.00', datetime.date(2026, 7, 1))
        reimburse(make_request('F.26.6', 'Film rights'), '50.00', datetime.date(2026, 7, 1))
        self.gala = fixtures.show('Gala', fixtures.when(2026, 9, 10), None)
        fixtures.bill(self.gala, '500.00', datetime.date(2026, 9, 15))

    def test_what_it_says(self):
        checkpoint('226-AG', datetime.date(2026, 6, 30), '0.00')
        report = owed_to_lnl(today=TODAY)
        self.assertEqual(totals(report), [('SGA: funding requests', 'Total owed by SGA'),
                                          ('Clients: event bills', 'Total owed by clients')])
        self.assertEqual([(row.cells['who'], row.cells['what'], row.note, row.cells.get('stage'))
                          for section in report.sections for row in section.rows], [
            ('SGA', 'F.26.86 Film Posters and Popcorn', 'FY26 (closed)', None),
            ('No client on file', 'Gala', 'Not classified', '')])
        self.assertEqual(headlines(report), [
            ('Owed to LNL', '1100.00', '$600.00 from SGA, $500.00 from clients', 'text-warning'),
            ('0-30 days', '500.00', '', ''), ('31-60 days', '0.00', '', ''), ('61-90 days', '0.00', '', ''),
            ('Over 90 days', '600.00', '', 'text-danger')])
        self.assertEqual(report.notes, [
            "As of Oct 1, 2026. SGA is aged from the oldest spending it has not yet paid for, since it repays spending "
            "in order; a client from the date on the bill.",
            "Bills for events before the books start (Jul 1, 2025) are left out: their payments were never imported."])
        self.assertEqual(report.warnings, [
            "SGA has paid $50.00 more than was spent on F.26.6 Film rights. LNL may be asked to return it."])
        self.assertEqual((report.period, report.dates, report.file_part), ('As of Oct 1, 2026', '', '2026-10-01'))

    def test_the_requests_and_the_fund_disagree(self):
        """ Spending on the request's fund that names no line moves the fund and not the request. """
        fixtures.cost('30.00', datetime.date(2026, 8, 1), 'sga_fr')
        report = owed_to_lnl(today=TODAY)
        self.assertEqual(report.warnings[1:], [
            "The requests say SGA owes $550.00 net, but the funding-request fund on the balance page says $580.00. "
            "That is usually an opening balance entered on one side only, or a year-end write-off."])
        self.assertEqual(owed_to_lnl(is_projection=False, today=TODAY).notes[-1], "Event Production only.")
        self.assertEqual(len(owed_to_lnl(is_projection=False, today=TODAY).warnings), 1)

    def test_a_closed_event_still_owed_on(self):
        type(self.gala).objects.filter(pk=self.gala.pk).update(state=State.CLOSED)
        rows = owed_to_lnl(today=TODAY).sections[1].rows
        self.assertEqual([row.cells['stage'] for row in rows], ['Closed'])

    def test_sga_is_listed_longest_owed_first(self):
        spend(make_request('F.27.2', 'Lobby signs', 2027), '80.00', datetime.date(2026, 8, 15))
        rows = owed_to_lnl(today=TODAY).sections[0].rows
        self.assertEqual([(row.cells['what'], row.cells['days']) for row in rows], [
            ('F.26.86 Film Posters and Popcorn', 122), ('F.27.2 Lobby signs', 47)])


class FRReportFormWordingTests(CacheResetMixin, TestCase):
    """ A request with a line over what was approved, one pending, a receipt from an encumbrance and no number. """

    def setUp(self):
        super().setUp()
        self.fr = FundingRequest.objects.create(name='Film Posters', fiscal_year=2027)
        self.posters = FRLineItem.objects.create(funding_request=self.fr, name='Posters',
                                                 amount_awarded=Decimal('300.00'), sort_order=1)
        self.food = FRLineItem.objects.create(funding_request=self.fr, name='Concessions', sort_order=2)

    def buy(self, item, amount, **extra):
        txn = line(datetime.date(2026, 9, 5), '-%s' % amount, '%s order' % item.name)
        return filed(txn, 'sga_fr', fr_line_target=item, lnl_spend_category=category('consumables'), **extra)

    def test_what_it_says(self):
        encumbrance = Encumbrance.objects.create(description='Poster order')
        encumbrance.receipt_file.name = 'finance/receipts/quote.docx'
        encumbrance.save()
        self.buy(self.posters, '350.00', encumbrance=encumbrance)
        self.buy(self.food, '20.00')
        ParsedTransaction.objects.create(amount=Decimal('-40.00'), fund_source=fund('sga_fr'),
                                         fr_line_target=self.posters, lnl_spend_category=category('consumables'),
                                         status=TransactionStatus.PENDING)
        report = fr_report_form(self.fr)
        self.assertEqual(totals(report), [('Posters', None), ('Concessions', None)])
        self.assertEqual([section.total.cells['description'] for section in report.sections],
                         ['Spent, of $300.00 approved', 'Spent; this line is pending SGA approval'])
        self.assertEqual([(row.note, row.tone) for section in report.sections for row in section.rows], [
            ("Receipt from the encumbrance: check it isn't a quote", ''), ('No receipt', 'danger')])
        self.assertEqual(headlines(report), [
            ('Request ID', 'None', '', ''), ('Date approved', 'None', '', ''), ('Amount approved', '300.00', '', ''),
            ('Total spent', '370.00', 'what SGA is asked to pay back', ''),
            ('Receipts', '1', '1 of 2 purchases with one', 'text-danger')])
        self.assertEqual(report.warnings, [
            "1 purchase has no receipt, $20.00 in all, marked in red below. SGA doesn't fund an item without proof of "
            "purchase: attach one on each entry's page.",
            "The request has no SGA reference number, which SGA's form asks for. Add it on the request's Edit page.",
            "The request has no approval date, which SGA's form asks for. Add it on the request's Edit page.",
            "Receipt 1 (quote.docx) can't go into the PDF, which takes PDFs, and JPEG, PNG, GIF, BMP, TIFF and WebP "
            "images. Attach it again as a PDF or a JPEG, or send it to SGA as a separate file.",
            "Receipt 1 was attached to the encumbrance the purchase was logged as, which takes a receipt or a quote. "
            "Check it is a receipt: a quote isn't proof of purchase.",
            "$40.00 is still encumbered on this request and isn't on the form: SGA pays back only what has been spent.",
            "Spending on Posters is $50.00 over what SGA approved for it.",
            "Concessions is pending SGA approval: it has no approved amount yet."])
        self.assertEqual(len(report.notes), 4)
        self.assertEqual((report.period, report.file_part), ('FY27 · Film Posters', 'film-posters'))

    def test_a_request_sga_never_numbered_with_spending_still_in_the_queue(self):
        self.fr.reference = '?.27.X'
        self.fr.date_approved = datetime.date(2026, 9, 3)
        self.fr.save()
        line(datetime.date(2026, 9, 8), '-12.00', 'Tape, posters, (?.27.X)')
        report = fr_report_form(self.fr)
        self.assertEqual(headlines(report)[:2], [('Request ID', '?.27.X', 'Not numbered by SGA', ''),
                                                 ('Date approved', 'Sep 3, 2026', '', '')])
        self.assertEqual(report.warnings, [
            "SGA never gave this request a number, so the form says ?.27.X where SGA's form asks for it. If SGA's form "
            "won't take that, ask SGA what to write.",
            "1 Workday line quoting ?.27.X is still in the queue, $12.00 in all. Settle it, or it won't be on the form.",
            "Concessions is pending SGA approval: it has no approved amount yet."])


class BudgetReportFormWordingTests(test_brf.BudgetFormMixin, TestCase):

    def test_a_receipt_the_pdf_cannot_take_is_named_with_its_line(self):
        entry = self.spend(self.gaff, '40.00', test_brf.workday('Supplier Invoice: 26100010-SIN', '-40.00', 2))
        entry.receipt_file.name = 'finance/receipts/tape.docx'
        entry.save()
        self.assertIn(
            "4521 Gaff tape: receipt 1 (tape.docx) can't go into the PDF, which takes PDFs, and JPEG, PNG, GIF, BMP, "
            "TIFF and WebP images. Attach it again as a PDF or a JPEG, or send it to SGA as a separate file.",
            budget_report_form(self.budget).warnings)
