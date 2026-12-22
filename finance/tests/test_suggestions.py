"""
What the export tells us outright, and what we only infer from it.

The distinction is the whole design of :mod:`finance.suggestions` and is worth
restating here, because every test below turns on it:

*Lookups* are facts the export states through a table somebody maintains in the
admin; a Workday spend category mapped to an LNL one, a fund code, a project
code appearing verbatim. Those fill the form in.

*Guesses* are inferences: a word noticed in a memo, an event that ran near the
accounting date for roughly the right amount. Those are offered as a chip to
click and never fill anything in, because a pre-selected dropdown gets accepted
without being read, and that is precisely the wrong thing to do with a guess.

The routing suggestions (spend category, fund, project, funding request) are
covered alongside the forms that consume them in ``test_forms``, SGA's payments
in ``test_revenue_sources``, and the event on an expense in
``test_event_costs``. This module covers the parts nothing else reaches:
reading LNL's house memo format, finding the event an ISD memo names and
matching it exactly, the refund-target search, retired vocabulary, and the
small value type every suggester returns.
"""
import datetime
from decimal import Decimal

from django.test import TestCase

from events import terms
from events.models import EventKind
from events.tests.generators import mark, Event2019Factory, OrgFactory
from finance.models import FundSource, ParsedTransaction, SpendCategory, WorkdayTransaction
from finance.suggestions import (AWARD, DEFAULT, EXPORT, GUESS, HIGH, LOW, MEDIUM, MEMO,
                                 Suggestion, event_name_from_memo,
                                 event_name_from_transaction, parse_memo,
                                 suggest_description, suggest_linked_event,
                                 suggest_refund_target, suggest_refund_targets, term_window)
from finance.tests.util import category, fund

SEP = datetime.date(2025, 9, 15)


def bank(op, amount, date=SEP, payee='B&H Photo', **worktags):
    return WorkdayTransaction.objects.create(
        operational_transaction=op, accounting_date=date,
        net_amount=Decimal(amount), supplier=payee,
        worktags_json=dict(worktags))


class SuggestionValueTests(TestCase):
    """ The little carrier every suggester returns. """

    def test_the_repr_names_where_the_answer_came_from(self):
        """ Read in tracebacks and the shell, where the distinction matters most. """
        looked_up = Suggestion(7, HIGH, 'because the export said so', source=EXPORT)
        guessed = Suggestion(7, LOW, 'because a word appeared')
        self.assertIn('export', repr(looked_up))
        self.assertIn('guess', repr(guessed))
        self.assertIn('7', repr(looked_up))

    def test_every_source_but_a_guess_may_fill_the_form_in(self):
        """
        An award, a memo, a Workday code and a stated default are all somebody
        writing something down. Only the last of the five is ours.
        """
        for source in (AWARD, MEMO, EXPORT, DEFAULT):
            self.assertTrue(Suggestion(1, HIGH, '', source=source).is_lookup, source)
        self.assertFalse(Suggestion(1, HIGH, '', source=GUESS).is_lookup)

    def test_the_css_class_follows_the_confidence(self):
        self.assertEqual(Suggestion(1, HIGH, '').css_class, 'success')
        self.assertEqual(Suggestion(1, MEDIUM, '').css_class, 'info')
        self.assertEqual(Suggestion(1, LOW, '').css_class, 'default')

    def test_an_unrecognized_confidence_still_renders(self):
        """ A chip with no class is invisible, which is worse than a plain one. """
        self.assertEqual(Suggestion(1, 'wildly-unsure', '').css_class, 'default')

    def test_a_suggestion_is_a_guess_unless_it_says_otherwise(self):
        """ The safe default: filling a box in has to be asked for explicitly. """
        self.assertFalse(Suggestion(1, HIGH, 'reason').is_lookup)
        self.assertEqual(Suggestion(1, HIGH, 'reason').source, GUESS)


class MemoFormatTests(TestCase):
    """
    LNL writes its Workday memos as ``{description}, {FR line}, {FR code}``::

        Velcro restock, consumables, (A.27.16)

    That one sentence carries the description, the funding request line and the
    request number, which between them are most of a reconciliation. Nothing
    enforces the format, so every test here is as much about what happens to a
    memo that ignores it: the parser has to degrade to "all of it is the
    description" rather than to nonsense.
    """

    def test_the_house_format(self):
        fields = parse_memo('Velcro restock, consumables, (A.27.16)')
        self.assertEqual(fields.description, 'Velcro restock')
        self.assertEqual(fields.line_hint, 'consumables')
        self.assertEqual(fields.reference, 'A.27.16')

    def test_the_house_format_with_sgas_question_mark(self):
        fields = parse_memo('Gels, consumables, (?.27.5)')
        self.assertEqual(fields.description, 'Gels')
        self.assertEqual(fields.line_hint, 'consumables')
        self.assertEqual(fields.reference, '?.27.5')

    def test_a_reference_written_inline_still_leaves_a_description(self):
        """ The other common shape: no line named, number in the sentence. """
        fields = parse_memo('Truman Show Film Rights (F.26.6)')
        self.assertEqual(fields.description, 'Truman Show Film Rights')
        self.assertEqual(fields.line_hint, '')
        self.assertEqual(fields.reference, 'F.26.6')

    def test_a_description_may_contain_commas(self):
        """
        The *last* segment is the line, not the second, so a list of things
        bought keeps both halves instead of losing everything after the first
        comma.
        """
        fields = parse_memo('Gaff tape, spike tape, consumables, (A.27.16)')
        self.assertEqual(fields.description, 'Gaff tape, spike tape')
        self.assertEqual(fields.line_hint, 'consumables')

    def test_a_memo_ignoring_the_format_is_all_description(self):
        fields = parse_memo('401234: 11x17 posters for LNL')
        self.assertEqual(fields.description, '401234: 11x17 posters for LNL')
        self.assertEqual(fields.line_hint, '')
        self.assertEqual(fields.reference, '')

    def test_brackets_that_are_part_of_a_name_survive(self):
        """
        Several shows run repeatedly and are told apart by a date in brackets.
        Only a segment that actually carried a request number is de-bracketed.
        """
        fields = parse_memo('Lens and Lights Services for Live at the CC Window (Apr 27) D26')
        self.assertEqual(fields.description,
                         'Lens and Lights Services for Live at the CC Window (Apr 27) D26')

    def test_an_empty_memo_yields_nothing_rather_than_failing(self):
        fields = parse_memo('')
        self.assertEqual((fields.description, fields.line_hint, fields.reference),
                         ('', '', ''))

    def test_a_memo_that_is_only_a_reference_keeps_the_useful_half(self):
        fields = parse_memo('(A.27.16)')
        self.assertEqual(fields.reference, 'A.27.16')
        self.assertEqual(fields.description, '')

    def test_a_description_from_a_long_memo_fits_on_an_entry(self):
        """ A description holds 255 characters; a longer memo was refused when settled. """
        memo = 'Stage risers and skirting for the spring concert ' * 7
        txn = WorkdayTransaction.objects.create(
            operational_transaction='OT-LONG', accounting_date=datetime.date(2025, 9, 15),
            net_amount=Decimal('-50.00'), memo=memo,
            worktags_json={'journal_line_memo': memo})
        self.assertGreater(len(memo), 255)
        self.assertEqual(suggest_description(txn), memo[:255])


class EventNameFromMemoTests(TestCase):
    """
    Pulling the event name out of an ISD memo.

    Every memo here has the shape of a real ISD memo, because the point of
    this parser is that it survives how people actually write rather than
    how the format is described. The event names are public ones, as the
    site's public API lists them; anything else is invented.
    """

    def test_the_house_format(self):
        self.assertEqual(
            event_name_from_memo('Lens and Lights Services for Pan Asian Festival D26'),
            'Pan Asian Festival')

    def test_the_verb_is_matched_case_insensitively(self):
        """ "services" and "Services" both turn up, sometimes in the same export. """
        self.assertEqual(
            event_name_from_memo('Lens and Lights services for ACFest D26'), 'ACFest')

    def test_the_abbreviated_prefix(self):
        self.assertEqual(
            event_name_from_memo('LNL Services for C26 CS Social Movies'),
            'CS Social Movies')

    def test_a_term_code_before_the_name_is_removed(self):
        """ The code moves around; it is stripped wherever it sits. """
        self.assertEqual(
            event_name_from_memo('LNL Services for C26 CS Social Movies'),
            'CS Social Movies')

    def test_a_term_code_inside_the_name_is_removed(self):
        self.assertEqual(
            event_name_from_memo('Lens and Lights services for RRC E26 Rental'),
            'RRC Rental')

    def test_the_commencement_code_is_removed(self):
        """ CM is a term code too, and does not follow the single-letter shape. """
        self.assertEqual(
            event_name_from_memo('Lens and Lights services for Commencement Activities CM26'),
            'Commencement Activities')

    def test_a_parenthetical_is_part_of_the_name(self):
        """
        Several shows run repeatedly and are told apart by a date in brackets.

        Dropping it would collapse four distinct events into one name.
        """
        self.assertEqual(
            event_name_from_memo(
                'Lens and Lights Services for Live at the CC Window (Apr 27) D26'),
            'Live at the CC Window (Apr 27)')

    def test_a_name_with_no_term_code_survives_intact(self):
        self.assertEqual(
            event_name_from_memo('Lens and Lights services for SMA Senior Night'),
            'SMA Senior Night')

    def test_a_journal_entry_memo_yields_nothing(self):
        """ SGA money quotes a request number; it is not event billing. """
        self.assertEqual(event_name_from_memo('F.26.86 Film Posters and Concessions'), '')

    def test_arbitrary_prose_yields_nothing(self):
        self.assertEqual(event_name_from_memo('Q225 lighting console software'), '')

    def test_an_empty_memo_yields_nothing(self):
        self.assertEqual(event_name_from_memo(''), '')
        self.assertEqual(event_name_from_memo(None), '')


class EventNameFromTransactionTests(TestCase):
    """
    The second memo shape: the event name alone, with no preamble.

    Safe only because of where it is read from and what is done with it: an
    Internal Service Delivery is LNL invoicing somebody, and the name still has
    to match an event exactly before anything is filled in.
    """

    def _isd(self, memo):
        return WorkdayTransaction(
            operational_transaction='Internal Service Delivery: 25000001-ISD',
            accounting_date=SEP, net_amount=Decimal('500.00'), memo=memo)

    def test_a_bare_name_on_an_isd_is_read(self):
        self.assertEqual(event_name_from_transaction(self._isd('BRASA Carnival C26')),
                         'BRASA Carnival')

    def test_the_prefixed_form_still_wins_on_an_isd(self):
        txn = self._isd('Lens and Lights services for Drag Show D26')
        self.assertEqual(event_name_from_transaction(txn), 'Drag Show')

    def test_a_bare_name_on_a_journal_entry_is_not_read(self):
        """
        The document type is the whole of the safety margin here.

        Without the preamble there is nothing in the text saying this is an
        event, so it is only trusted on the one document type that means LNL
        invoiced somebody for work.
        """
        txn = WorkdayTransaction(operational_transaction='', accounting_date=SEP,
                                 net_amount=Decimal('500.00'), memo='Campus Movies')
        self.assertEqual(event_name_from_transaction(txn), '')

    def test_a_bare_name_on_a_supplier_invoice_is_not_read(self):
        txn = WorkdayTransaction(
            operational_transaction='Supplier Invoice: 25061299-SI',
            accounting_date=SEP, net_amount=Decimal('500.00'), memo='Drag Show C26')
        self.assertEqual(event_name_from_transaction(txn), '')


class TermWindowTests(TestCase):
    """ A memo's term code, read from the terms typed in where they are, and by month where not. """

    def setUp(self):
        terms.forget()  # another test's rows, rolled back, may still be cached

    def test_a_typed_in_term_gives_its_own_days(self):
        """ Migration 0079 seeds A26: classes from Aug 20, and B26 from Oct 19. """
        self.assertEqual(term_window('Fall Concert A26', datetime.date(2026, 10, 1)),
                         (datetime.date(2026, 7, 30), datetime.date(2026, 11, 8)))

    def test_e_is_both_e_terms(self):
        """ E1-27 from May 20; E2-27 to its last day of classes, Aug 9, with no A27 after it. """
        self.assertEqual(term_window('RRC E27 Rental', datetime.date(2027, 7, 1)),
                         (datetime.date(2027, 4, 29), datetime.date(2027, 8, 30)))

    def test_a_term_not_typed_in_goes_by_month(self):
        self.assertEqual(term_window('Fall Concert A25', datetime.date(2025, 10, 1)),
                         (datetime.date(2025, 7, 11), datetime.date(2025, 11, 21)))
        self.assertEqual(term_window('Convocation CM27', datetime.date(2027, 6, 1)),
                         (datetime.date(2027, 4, 10), datetime.date(2027, 7, 21)))

    def test_no_code_no_window(self):
        self.assertIsNone(term_window('Fall Concert', datetime.date(2026, 10, 1)))

    def test_a_product_that_looks_like_a_code_is_not_a_term(self):
        """ Only a term within a year of the line's own date is meant: A24 makes films, and E26 is a lamp base. """
        day = datetime.date(2027, 10, 1)
        self.assertIsNone(term_window('A24 rights', day))
        self.assertIsNone(term_window('E26 lamps', datetime.date(2028, 2, 1)))
        self.assertEqual(term_window('A24 rights, Fall Concert A26', day), term_window('Fall Concert A26', day))
        # Billed long after the show, but within the year
        self.assertIsNotNone(term_window('Drag Show A26', datetime.date(2027, 9, 1)))


class SuggestLinkedEventTests(TestCase):
    """
    Matching the memo's event name against lnldb.

    Unlike everything else offered on a revenue line, this is a **lookup**: the
    memo is somebody writing down which event they were invoicing for, so
    reading it is reading their answer rather than guessing at it. That is what
    entitles it to fill the box in.
    """

    def setUp(self):
        self.org = OrgFactory(name='Alpha Club', shortname='ALPHA')
        self.event = Event2019Factory(event_name='Fall Concert', billing_org=self.org)
        self.event.datetime_start = datetime.datetime(2025, 9, 10, 19, 0,
                                                      tzinfo=datetime.timezone.utc)
        self.event.save()

    def _suggest(self, memo, amount='500.00', date=SEP):
        txn = WorkdayTransaction(
            operational_transaction='Internal Service Delivery: 25000001-ISD',
            accounting_date=date, net_amount=Decimal(amount), memo=memo)
        return suggest_linked_event(txn)

    def test_it_finds_the_event_the_memo_names(self):
        suggestion = self._suggest('Lens and Lights services for Fall Concert A25')
        self.assertIsNotNone(suggestion)
        self.assertEqual(suggestion.value, self.event.pk)

    def test_a_memo_on_the_journals_header_does_not_hide_it(self):
        memo = 'Lens and Lights services for Fall Concert A25'
        txn = bank('Internal Service Delivery: 25000001-ISD', '500.00', journal_line_memo=memo)
        txn.memo = memo + ' — September ISDs'
        self.assertEqual(suggest_linked_event(txn).value, self.event.pk)

    def test_the_right_run_is_found_however_many_came_after_it(self):
        for number in range(11):
            Event2019Factory(event_name='Fall Concert', billing_org=self.org, datetime_start=(
                self.event.datetime_start + datetime.timedelta(days=60 + number)))
        self.assertEqual(self._suggest('Lens and Lights services for Fall Concert').value, self.event.pk)

    def test_it_is_a_lookup_so_the_form_fills_the_box_in(self):
        """ The distinction this whole module turns on; see its docstring. """
        self.assertTrue(
            self._suggest('Lens and Lights services for Fall Concert A25').is_lookup)

    def test_it_is_offered_at_high_confidence(self):
        self.assertEqual(
            self._suggest('Lens and Lights services for Fall Concert A25').confidence, HIGH)

    def test_the_reason_names_the_date_so_the_year_can_be_checked(self):
        """
        A pre-filled box is the one nobody re-reads, so it has to say enough to
        be checked at a glance: annual events differ only by year.
        """
        self.assertIn('2025',
                      self._suggest('Lens and Lights services for Fall Concert A25').reason)

    def test_the_name_matches_regardless_of_case(self):
        """ The same show is spelled both ways across one year of exports. """
        self.assertIsNotNone(self._suggest('Lens and Lights services for fall concert A25'))

    def test_an_expense_is_never_linked_this_way(self):
        """ The ISD memo format is about money coming in. """
        self.assertIsNone(self._suggest('Lens and Lights services for Fall Concert', '-500.00'))

    def test_a_memo_naming_no_event_yields_nothing(self):
        self.assertIsNone(self._suggest('Lens and Lights services for A Show We Never Did'))

    def test_a_journal_entry_memo_yields_nothing(self):
        txn = WorkdayTransaction(operational_transaction='', accounting_date=SEP,
                                 net_amount=Decimal('500.00'),
                                 memo='F.26.86 Film Posters')
        self.assertIsNone(suggest_linked_event(txn))

    def test_nothing_is_matched_partially(self):
        """
        Exact or nothing.

        A near-miss would silently attribute thousands of dollars of revenue to
        the wrong show, and it would do it in a box already showing an answer.
        """
        self.assertIsNone(self._suggest('Lens and Lights services for Fall'))
        self.assertIsNone(self._suggest('Lens and Lights services for Fall Concert Series'))

    def test_a_cancelled_event_is_never_offered(self):
        mark(self.event, cancelled=True)
        self.event.save()
        self.assertIsNone(self._suggest('Lens and Lights services for Fall Concert A25'))

    def test_a_test_event_is_never_offered(self):
        self.event.kind = EventKind.for_purpose(EventKind.Purpose.TEST)
        self.event.save()
        self.assertIsNone(self._suggest('Lens and Lights services for Fall Concert A25'))

    def test_an_annual_event_resolves_to_the_year_being_billed(self):
        """
        The same show runs every year, so the name alone is ambiguous.

        With no term code in the memo, the accounting date settles it: an ISD
        is raised within weeks of the show, so the nearest one is the one
        being invoiced.
        """
        last_year = Event2019Factory(event_name='Fall Concert', billing_org=self.org)
        last_year.datetime_start = datetime.datetime(2024, 9, 10, 19, 0,
                                                     tzinfo=datetime.timezone.utc)
        last_year.save()
        suggestion = self._suggest('Lens and Lights services for Fall Concert')
        self.assertEqual(suggestion.value, self.event.pk)

    def test_the_older_event_wins_when_that_is_the_one_being_billed(self):
        """ The same tie-break, pointing the other way. """
        last_year = Event2019Factory(event_name='Fall Concert', billing_org=self.org)
        last_year.datetime_start = datetime.datetime(2024, 9, 10, 19, 0,
                                                     tzinfo=datetime.timezone.utc)
        last_year.save()
        suggestion = self._suggest('Lens and Lights services for Fall Concert',
                                   date=datetime.date(2024, 9, 20))
        self.assertEqual(suggestion.value, last_year.pk)

    def test_the_term_code_picks_the_year_over_the_accounting_date(self):
        """ A batch invoiced a year late still lands on the show the memo names. """
        last_year = Event2019Factory(event_name='Fall Concert', billing_org=self.org)
        last_year.datetime_start = datetime.datetime(2024, 9, 10, 19, 0,
                                                     tzinfo=datetime.timezone.utc)
        last_year.save()
        suggestion = self._suggest('Lens and Lights services for Fall Concert A24')
        self.assertEqual(suggestion.value, last_year.pk)

    def _event(self, name, year, month, day):
        event = Event2019Factory(event_name=name, billing_org=self.org)
        event.datetime_start = datetime.datetime(year, month, day, 19, 0,
                                                 tzinfo=datetime.timezone.utc)
        event.save()
        return event

    def test_an_event_named_with_its_term_code_is_found(self):
        """ lnldb names many shows the way the memo does: "Big Show D26". """
        show = self._event('Big Show D26', 2026, 4, 10)
        suggestion = self._suggest('Lens and Lights services for Big Show D26',
                                   date=datetime.date(2026, 4, 20))
        self.assertEqual(suggestion.value, show.pk)

    def test_the_bare_isd_memo_finds_an_event_named_with_its_term_code(self):
        show = self._event('Big Show D26', 2026, 4, 10)
        txn = WorkdayTransaction(
            operational_transaction='Internal Service Delivery: 26040001-ISD',
            accounting_date=datetime.date(2026, 4, 20),
            net_amount=Decimal('500.00'), memo='Big Show D26')
        self.assertEqual(suggest_linked_event(txn).value, show.pk)

    def test_the_term_code_picks_out_one_year_of_an_annual_event(self):
        """ Every year's show is named with its own code; only one matches. """
        self._event('Convocation CM26', 2026, 5, 12)
        this_year = self._event('Convocation CM27', 2027, 5, 11)
        suggestion = self._suggest('Lens and Lights services for Convocation CM27',
                                   date=datetime.date(2026, 5, 20))
        self.assertEqual(suggestion.value, this_year.pk)

    def test_a_show_outside_the_memos_term_is_never_offered(self):
        """
        Without its code, "Convocation CM27" is "Convocation": the name of a
        show from 2021. The box stays empty rather than claim it.
        """
        self._event('Convocation', 2021, 8, 23)
        self.assertIsNone(self._suggest('Lens and Lights services for Convocation CM27',
                                        date=datetime.date(2027, 5, 20)))

    def test_the_name_as_written_beats_the_name_without_its_code(self):
        """ Both in the term, both exact one way or the other: the closer one wins. """
        self._event('Spring Gala', 2026, 4, 18)
        coded = self._event('Spring Gala D26', 2026, 4, 2)
        suggestion = self._suggest('Lens and Lights services for Spring Gala D26',
                                   date=datetime.date(2026, 4, 20))
        self.assertEqual(suggestion.value, coded.pk)


class SuggestRefundTargetsTests(TestCase):
    """
    A positive line from a supplier we have paid before is probably a credit
    note. Which purchase it reverses is a guess, so it is offered as a list.
    """

    def setUp(self):
        self.purchase_txn = bank('OT-P1', '-129.00', payee='B&H Photo')
        self.purchase = ParsedTransaction.objects.create(
            parent_transaction=self.purchase_txn, amount=Decimal('-129.00'),
            effective_date=SEP, description='Gaff tape',
            fund_source=fund('sga_budget'), lnl_spend_category=category('consumables'))

    def test_a_credit_finds_the_earlier_purchase_from_the_same_supplier(self):
        credit = bank('OT-C1', '129.00', date=SEP + datetime.timedelta(days=5))
        self.assertEqual([e.pk for e in suggest_refund_targets(credit)], [self.purchase.pk])

    def test_the_supplier_match_ignores_case(self):
        credit = bank('OT-C2', '129.00', payee='b&h photo',
                      date=SEP + datetime.timedelta(days=5))
        self.assertEqual([e.pk for e in suggest_refund_targets(credit)], [self.purchase.pk])

    def test_a_reversal_is_found_whatever_the_spaces_in_its_memo(self):
        for memo in ('Spike tape', 'Gaff  tape', 'Gaff\ntape'):
            bought, credit = [WorkdayTransaction.objects.create(
                operational_transaction='OT-C1', accounting_date=SEP, net_amount=Decimal(amount), supplier='B&H Photo',
                memo=memo) for amount in ('-12.00', '12.00')]
            purchase = ParsedTransaction.objects.create(
                parent_transaction=bought, amount=Decimal('-12.00'), effective_date=SEP,
                fund_source=fund('sga_budget'), lnl_spend_category=category('consumables'))
            self.assertEqual(suggest_refund_target(credit).value, purchase.pk, repr(memo))

    def test_an_expense_line_has_nothing_to_refund(self):
        self.assertEqual(suggest_refund_targets(bank('OT-C3', '-50.00')), [])

    def test_a_credit_with_no_payee_finds_nothing(self):
        """ Without a supplier there is no signal at all, so nothing is offered. """
        credit = bank('OT-C4', '129.00', payee='')
        self.assertEqual(suggest_refund_targets(credit), [])

    def test_a_purchase_from_another_supplier_is_not_offered(self):
        other = bank('OT-P2', '-80.00', payee='Sweetwater')
        ParsedTransaction.objects.create(
            parent_transaction=other, amount=Decimal('-80.00'), effective_date=SEP,
            fund_source=fund('sga_budget'), lnl_spend_category=category('consumables'))
        credit = bank('OT-C5', '129.00', date=SEP + datetime.timedelta(days=5))
        self.assertEqual([e.pk for e in suggest_refund_targets(credit)], [self.purchase.pk])

    def test_a_purchase_after_the_credit_is_not_offered(self):
        """ A credit reverses something that already happened. """
        later_txn = bank('OT-P3', '-40.00', date=SEP + datetime.timedelta(days=30))
        ParsedTransaction.objects.create(
            parent_transaction=later_txn, amount=Decimal('-40.00'),
            effective_date=SEP + datetime.timedelta(days=30),
            fund_source=fund('sga_budget'), lnl_spend_category=category('consumables'))
        credit = bank('OT-C6', '129.00', date=SEP + datetime.timedelta(days=5))
        self.assertEqual([e.pk for e in suggest_refund_targets(credit)], [self.purchase.pk])

    def test_it_matches_an_employee_reimbursement_too(self):
        """ A P-card line names an employee where an invoice names a supplier. """
        expense = WorkdayTransaction.objects.create(
            operational_transaction='OT-P4', accounting_date=SEP,
            net_amount=Decimal('-60.00'), supplier='', employee='Jordan Rivera')
        entry = ParsedTransaction.objects.create(
            parent_transaction=expense, amount=Decimal('-60.00'), effective_date=SEP,
            fund_source=fund('sga_budget'), lnl_spend_category=category('consumables'))
        credit = WorkdayTransaction.objects.create(
            operational_transaction='OT-C7', accounting_date=SEP + datetime.timedelta(days=3),
            net_amount=Decimal('60.00'), supplier='', employee='Jordan Rivera')
        self.assertIn(entry.pk, [e.pk for e in suggest_refund_targets(credit)])

    def test_the_newest_purchases_come_first(self):
        recent_txn = bank('OT-P5', '-20.00', date=SEP + datetime.timedelta(days=2))
        recent = ParsedTransaction.objects.create(
            parent_transaction=recent_txn, amount=Decimal('-20.00'),
            effective_date=SEP + datetime.timedelta(days=2),
            fund_source=fund('sga_budget'), lnl_spend_category=category('consumables'))
        credit = bank('OT-C8', '10.00', date=SEP + datetime.timedelta(days=5))
        self.assertEqual([e.pk for e in suggest_refund_targets(credit)],
                         [recent.pk, self.purchase.pk])

    def test_the_list_is_capped(self):
        for index in range(12):
            txn = bank('OT-PB%s' % index, '-5.00')
            ParsedTransaction.objects.create(
                parent_transaction=txn, amount=Decimal('-5.00'), effective_date=SEP,
                fund_source=fund('sga_budget'), lnl_spend_category=category('consumables'))
        credit = bank('OT-C9', '5.00', date=SEP + datetime.timedelta(days=5))
        self.assertEqual(len(suggest_refund_targets(credit, limit=4)), 4)


class SuggestionVocabularyTests(TestCase):
    """
    Every suggester reads rows somebody maintains in the admin, so retiring one
    has to stop it being suggested without disturbing what is already filed.
    """

    def test_a_retired_category_stops_being_suggested(self):
        from finance.suggestions import suggest_spend_category
        txn = bank('OT-V1', '-40.00', spend_category='Supplies')
        self.assertIsNotNone(suggest_spend_category(txn))
        SpendCategory.objects.filter(slug='consumables').update(is_active=False)
        from finance.models import reset_finance_cache
        reset_finance_cache()
        self.assertIsNone(suggest_spend_category(txn))

    def test_a_retired_fund_stops_being_matched(self):
        from finance.models import fund_source_for_workday_fund, reset_finance_cache
        self.assertIsNotNone(fund_source_for_workday_fund('220-FD Gift'))
        FundSource.objects.filter(slug='legacy').update(is_active=False)
        reset_finance_cache('fund_codes')
        self.addCleanup(reset_finance_cache, 'fund_codes')
        self.assertIsNone(fund_source_for_workday_fund('220-FD Gift'))
