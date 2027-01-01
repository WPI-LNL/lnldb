"""
The template filters and tags every finance page renders through.

These are small, but they run inside templates, where an exception is not a
traceback next to the mistake: it is a blank page or a swallowed error in the
middle of a report. So each one is tested for the ordinary case *and* for the
rubbish it might be handed: ``None`` from an empty aggregate, a string that is
not a number, a zero denominator. Every one of them is written to degrade to
something printable rather than raise, and that is the property under test.
"""
import datetime
import os
from decimal import Decimal

from django.contrib.staticfiles import finders
from django.core.paginator import Paginator
from django.template import Context, Template
from django.template.base import TextNode
from django.template.defaulttags import ForNode
from django.template.loader import get_template, render_to_string
from django.test import RequestFactory, TestCase, override_settings

from finance.filters import get_filter_state
from finance.models import ParsedTransaction, RevenueSource, TransactionStatus, WorkdayTransaction
from finance.reports import Column, Stat
from finance.templatetags.finance_extras import (Lean, abs_value, asset, burndown_bar, entry_badge, filter_url,
                                                 indent_px, money, money_class, or_dash, pager, percent_of,
                                                 sort_indicator, sort_url, status_badge)
from finance.tests.util import category, fund


class MoneyFilterTests(TestCase):
    """ Accounting style: negatives in parentheses, as beside a Workday export. """

    def test_a_positive_amount(self):
        self.assertEqual(money(Decimal('1234.50')), '$1,234.50')

    def test_a_negative_amount_is_parenthesized(self):
        self.assertEqual(money(Decimal('-1234.50')), '($1,234.50)')

    def test_zero_is_zero_dollars(self):
        """ Nothing, said plainly: a zero is neither negative nor a figure not known. """
        self.assertEqual(money(Decimal('0.00')), '$0')
        self.assertEqual(money(Decimal('-0.00')), '$0')
        self.assertEqual(money(Decimal('0.00'), show_sign=True), '$0')

    def test_the_sign_can_be_forced_for_a_delta(self):
        self.assertEqual(money(Decimal('12.00'), show_sign=True), '+$12.00')

    def test_it_always_shows_two_decimal_places(self):
        self.assertEqual(money(Decimal('5')), '$5.00')

    def test_float_noise_is_rounded_away(self):
        """ Belt and braces behind :func:`finance.models.money`. """
        self.assertEqual(money(Decimal('1234.56000000000')), '$1,234.56')

    def test_nothing_is_a_figure_not_known_yet(self):
        """
        A figure not known yet and a zero balance are different facts. The gray
        dash is kept for a figure that does not apply, which the template writes.
        """
        self.assertEqual(money(None), '?')
        self.assertEqual(money(''), '?')

    def test_something_unparseable_is_passed_through(self):
        """ Better to print the odd value than to blank the page around it. """
        self.assertEqual(money('not a number'), 'not a number')

    def test_a_plain_number_is_accepted(self):
        self.assertEqual(money(12), '$12.00')


class MoneyClassTests(TestCase):
    def test_the_color_follows_the_sign(self):
        self.assertEqual(money_class(Decimal('1.00')), 'text-success')
        self.assertEqual(money_class(Decimal('-1.00')), 'text-danger')
        self.assertEqual(money_class(Decimal('0.00')), 'text-body-secondary')

    def test_rubbish_gets_no_class_rather_than_an_exception(self):
        self.assertEqual(money_class('elephant'), '')
        self.assertEqual(money_class(None), '')


class AbsValueTests(TestCase):
    def test_it_drops_the_sign(self):
        self.assertEqual(abs_value(Decimal('-40.00')), Decimal('40.00'))

    def test_rubbish_is_passed_through(self):
        self.assertEqual(abs_value('elephant'), 'elephant')


class PercentOfTests(TestCase):
    def test_an_ordinary_share(self):
        self.assertEqual(percent_of(Decimal('25'), Decimal('100')), 25)

    def test_it_rounds_to_a_whole_percent(self):
        self.assertEqual(percent_of(Decimal('1'), Decimal('3')), 33)

    def test_a_zero_denominator_is_zero_not_a_crash(self):
        """ An empty period is the normal state of a fresh fiscal year. """
        self.assertEqual(percent_of(Decimal('25'), Decimal('0')), 0)

    def test_it_is_clamped_to_the_bar_it_draws(self):
        """ The result is a CSS width; over 100 would overflow its track. """
        self.assertEqual(percent_of(Decimal('250'), Decimal('100')), 100)
        self.assertEqual(percent_of(Decimal('-250'), Decimal('100')), 0)

    def test_rubbish_is_zero(self):
        self.assertEqual(percent_of('elephant', 'giraffe'), 0)


class BurndownBarTests(TestCase):
    """ Spent and left, as money out and money in, and an overspend that refuses to hide. """

    def test_a_partly_spent_award(self):
        html = burndown_bar(Decimal('250'), Decimal('1000'))
        self.assertIn('is-spent" style="width:25%', html)
        self.assertIn('is-left" style="width:75%', html)
        self.assertNotIn('is-over', html)
        self.assertIn('($5.00) of $100.00 spent', burndown_bar(Decimal('-5'), Decimal('100')))

    def test_an_overspend_is_named_rather_than_clamped(self):
        """ A bar that silently stops at 100% hides the one case that matters. """
        html = burndown_bar(Decimal('1200'), Decimal('1000'))
        self.assertIn('Over by $200.00', html)
        self.assertIn('is-over', html)

    def test_an_award_of_nothing_reads_as_fully_spent(self):
        html = burndown_bar(Decimal('10'), Decimal('0'))
        self.assertIn('is-over', html)
        self.assertIn('width:100%', html)

    def test_a_fully_spent_award_is_full_but_not_over(self):
        html = burndown_bar(Decimal('1000'), Decimal('1000'))
        self.assertIn('width:100%', html)
        self.assertNotIn('is-over', html)

    def test_rubbish_renders_nothing_rather_than_raising(self):
        self.assertEqual(burndown_bar('elephant', 'giraffe'), '')

    def test_nothing_approved_and_nothing_spent_has_no_bar(self):
        self.assertEqual(burndown_bar(Decimal('0'), Decimal('0')), '')

    def test_the_amounts_are_escaped_into_the_markup(self):
        """ ``format_html`` throughout, so a value can never inject markup. """
        html = burndown_bar(Decimal('250'), Decimal('1000'))
        self.assertNotIn('<script', html)


class BadgeTests(TestCase):
    def setUp(self):
        self.txn = WorkdayTransaction.objects.create(
            operational_transaction='OT-T1', accounting_date=datetime.date(2025, 9, 15),
            net_amount=Decimal('-40.00'))

    def _entry(self, **kwargs):
        defaults = dict(parent_transaction=self.txn, amount=Decimal('-40.00'),
                        effective_date=self.txn.accounting_date,
                        fund_source=fund('sga_budget'),
                        lnl_spend_category=category('consumables'))
        defaults.update(kwargs)
        return ParsedTransaction.objects.create(**defaults)

    def test_each_entry_type_gets_its_own_word_and_color(self):
        expense = self._entry()
        self.assertIn('Expense', entry_badge(expense))
        self.assertIn('class="lnl-tag"', entry_badge(expense))

        encumbrance = self._entry(parent_transaction=None)
        self.assertIn('Encumbrance', entry_badge(encumbrance))
        self.assertIn('lnl-tag-warn', entry_badge(encumbrance))

        credit_txn = WorkdayTransaction.objects.create(
            operational_transaction='OT-T2', accounting_date=datetime.date(2025, 9, 20),
            net_amount=Decimal('40.00'))
        refund = self._entry(parent_transaction=credit_txn, amount=Decimal('40.00'),
                             refund_of=expense)
        self.assertIn('Refund', entry_badge(refund))
        self.assertIn('lnl-tag-info', entry_badge(refund))

    def test_revenue_is_green(self):
        income_txn = WorkdayTransaction.objects.create(
            operational_transaction='OT-T3', accounting_date=datetime.date(2025, 9, 20),
            net_amount=Decimal('500.00'))
        income = ParsedTransaction.objects.create(
            parent_transaction=income_txn, amount=Decimal('500.00'),
            effective_date=income_txn.accounting_date,
            non_event_revenue_type=RevenueSource.objects.active().first())
        self.assertIn('Revenue', entry_badge(income))
        self.assertIn('lnl-tag-ok', entry_badge(income))

    def test_the_status_badge_distinguishes_settled_from_pending(self):
        entry = self._entry()
        self.assertIn('Pending', status_badge(entry))
        entry.status = TransactionStatus.SETTLED
        self.assertIn('Settled', status_badge(entry))


class StatTileTests(TestCase):
    def test_only_a_count_gets_commas(self):
        """A Request ID is a name, even when it is all digits."""

        tiles = render_to_string('partials/_stats.html', {'stats': [
            Stat('Request ID', '4521', kind=Column.TEXT), Stat('Events', 1234, kind=Column.NUMBER)]})
        self.assertIn('4521', tiles)
        self.assertIn('1,234', tiles)


class OrDashTests(TestCase):
    def test_a_value_is_left_alone(self):
        self.assertEqual(or_dash('Legacy'), 'Legacy')

    def test_a_blank_is_the_gray_dash(self):
        for blank in ('', None):
            self.assertIn('lnl-na', or_dash(blank))


class SmallHelperTests(TestCase):
    def test_indent_px_scales_the_tree_depth(self):
        self.assertEqual(indent_px(0), 0)
        self.assertEqual(indent_px(2), 36)

    def test_indent_px_on_rubbish_is_flat(self):
        self.assertEqual(indent_px(None), 0)
        self.assertEqual(indent_px('deep'), 0)


class AssetStampTests(TestCase):
    """
    The cache buster. A stamp that does not change when the file does is worse
    than none: a stale script looks exactly like a button that does nothing.
    """

    def test_in_development_it_follows_the_file(self):
        with override_settings(DEBUG=True):
            url = asset('js/queue.js')
        mtime = int(os.path.getmtime(finders.find('js/queue.js')))
        self.assertEqual(url, '/static/js/queue.js?v=%s' % mtime)

    def test_editing_a_file_changes_the_stamp(self):
        path = finders.find('js/queue.js')
        original = os.path.getmtime(path)
        with override_settings(DEBUG=True):
            before = asset('js/queue.js')
            os.utime(path, (original + 60, original + 60))
            try:
                self.assertNotEqual(asset('js/queue.js'), before)
            finally:
                os.utime(path, (original, original))

    def test_in_production_it_is_the_release(self):
        """ Files only change when a deploy does, so no file is stat'd. """
        with override_settings(DEBUG=False, GIT_RELEASE='abc123'):
            self.assertEqual(asset('js/queue.js'), '/static/js/queue.js?v=abc123')

    def test_a_production_build_with_no_release_still_produces_a_url(self):
        with override_settings(DEBUG=False, GIT_RELEASE=''):
            self.assertEqual(asset('js/queue.js'), '/static/js/queue.js')

    def test_a_missing_file_still_produces_a_url(self):
        """ A broken <script> tag beats a 500 on the page that includes it. """
        with override_settings(DEBUG=True):
            self.assertEqual(asset('js/not-here.js'), '/static/js/not-here.js')


class FilterUrlTests(TestCase):
    """ The tags that rebuild the current URL for the filter bar and sorting. """

    def test_filter_url_without_a_filter_state_is_inert(self):
        """ Rendered on pages that have no filter bar; must not raise there. """
        self.assertEqual(filter_url({}), '?')

    def _state(self, query='?fy=2026&partition=projection'):
        request = RequestFactory().get('/' + query)
        request.session = {}
        return get_filter_state(request)

    def test_filter_url_swaps_one_value_and_keeps_the_rest(self):
        url = filter_url({'filter_state': self._state()}, fiscal_year=2025)
        self.assertIn('fy=2025', url)
        self.assertIn('partition=projection', url)

    def test_filter_url_can_clear_the_year(self):
        """ "All years" is a value, not an absent one; see ``FilterState``. """
        url = filter_url({'filter_state': self._state()}, fiscal_year='')
        self.assertIn('fy=all', url)

    def test_an_unknown_filter_name_is_refused_rather_than_ignored(self):
        """
        ``fy=`` is the querystring name and ``fiscal_year=`` is the keyword. A
        template reaching for the wrong one would render a link that looks
        right, goes somewhere real, and changes nothing.
        """
        with self.assertRaises(TypeError) as caught:
            filter_url({'filter_state': self._state()}, fy=2025)
        self.assertIn('fiscal_year', str(caught.exception))

    def test_sort_url_toggles_direction_on_the_current_column(self):
        request = RequestFactory().get('/?sort=date&dir=desc')
        self.assertIn('dir=asc', sort_url({'request': request}, 'date'))

    def test_sort_url_starts_a_new_column_descending(self):
        """ Newest and largest first is what a ledger is read for. """
        request = RequestFactory().get('/?sort=date&dir=asc')
        self.assertIn('dir=desc', sort_url({'request': request}, 'amount'))

    def test_sort_url_drops_the_page_number(self):
        """ Page 4 of the old order is not page 4 of the new one. """
        request = RequestFactory().get('/?sort=date&dir=desc&page=4')
        self.assertNotIn('page=', sort_url({'request': request}, 'amount'))

    def test_the_arrow_appears_only_on_the_sorted_column(self):
        request = RequestFactory().get('/?sort=amount&dir=asc')
        self.assertIn('fin-sort-arrow', sort_indicator({'request': request}, 'amount'))
        self.assertEqual(sort_indicator({'request': request}, 'date'), '')

    def test_sort_url_starts_a_column_the_way_the_page_says(self):
        """ A to Z and dropdown order first, for a column that isn't a date or an amount. """
        request = RequestFactory().get('/?sort=date&dir=desc')
        context = {'request': request, 'sort': 'date', 'dir': 'desc',
                   'sort_starts': {'date': 'desc', 'type': 'asc'}}
        self.assertIn('dir=asc', sort_url(context, 'type'))

    def test_the_header_follows_what_the_page_sorted_on_not_the_address(self):
        """
        The ledger can't sort by payee, so it sorted by date: the arrow goes on
        Date, and clicking Date turns that order round.
        """
        request = RequestFactory().get('/?sort=payee&dir=asc')
        context = {'request': request, 'sort': 'date', 'dir': 'asc'}
        self.assertIn('9650', sort_indicator(context, 'date'))
        self.assertEqual(sort_indicator(context, 'payee'), '')
        self.assertIn('dir=desc', sort_url(context, 'date'))

    def test_a_page_sorted_on_nothing_has_no_arrow_whatever_the_address_asks(self):
        """ A report keeps the order it was built in until a heading it has is clicked. """
        for address in ('/', '/?sort=date&dir=asc'):
            context = {'request': RequestFactory().get(address), 'sort': '', 'dir': '',
                       'sort_starts': {'date': 'desc', 'name': 'asc'}}
            self.assertEqual(sort_indicator(context, 'date'), '')
            self.assertIn('sort=date&dir=desc', sort_url(context, 'date'))
            self.assertIn('sort=name&dir=asc', sort_url(context, 'name'))

    def test_the_arrow_points_the_way_the_column_is_sorted(self):
        ascending = RequestFactory().get('/?sort=amount&dir=asc')
        descending = RequestFactory().get('/?sort=amount&dir=desc')
        self.assertIn('9650', sort_indicator({'request': ascending}, 'amount'))
        self.assertIn('9660', sort_indicator({'request': descending}, 'amount'))


class PagerTests(TestCase):
    """ The page links under the queue, the ledger and the multi-bills. """

    def _pager(self, number, pages=100, query=''):
        request = RequestFactory().get('/' + query)
        page = Paginator(range(pages), 1).get_page(number)
        return pager({'request': request}, page)

    def _numbers(self, result):
        return [link['number'] for link in result['links']]

    def test_the_first_and_last_pages_are_always_offered(self):
        """ The end of a hundred-page queue is one click away. """
        self.assertEqual(self._numbers(self._pager(50)), [1, None, 48, 49, 50, 51, 52, None, 100])

    def test_a_gap_of_one_page_is_that_page_not_a_dash(self):
        self.assertEqual(self._numbers(self._pager(4)), [1, 2, 3, 4, 5, 6, None, 100])

    def test_a_short_list_shows_every_page(self):
        self.assertEqual(self._numbers(self._pager(2, pages=4)), [1, 2, 3, 4])

    def test_only_this_page_is_current(self):
        current = [link['number'] for link in self._pager(7)['links'] if link.get('current')]
        self.assertEqual(current, [7])

    def test_the_ends_have_no_previous_or_next(self):
        self.assertIsNone(self._pager(1)['previous_url'])
        self.assertIsNone(self._pager(100)['next_url'])
        self.assertEqual(self._pager(1)['next_url'], '?page=2')

    def test_links_keep_the_search_and_swap_only_the_page(self):
        result = self._pager(3, query='?q=sound&sort=amount&page=3')
        self.assertEqual(result['next_url'], '?page=4&q=sound&sort=amount')

    def test_the_jump_box_carries_the_search_but_not_the_page(self):
        """ It is a GET form: whatever it does not carry, the page loses. """
        result = self._pager(3, query='?q=sound&status=pending&status=settled&page=3')
        self.assertEqual(sorted(result['hidden']),
                         [('q', 'sound'), ('status', 'pending'), ('status', 'settled')])

    def test_one_page_draws_nothing(self):
        request = RequestFactory().get('/')
        page = Paginator(range(3), 10).get_page(1)
        html = Template('{% load finance_extras %}{% pager page %}').render(
            Context({'request': request, 'page': page}))
        self.assertNotIn('lnl-pager', html)

    def test_it_renders_the_jump_box(self):
        request = RequestFactory().get('/?q=a%22b')
        page = Paginator(range(100), 1).get_page(5)
        html = Template('{% load finance_extras %}{% pager page %}').render(
            Context({'request': request, 'page': page}))
        self.assertIn('name="page"', html)
        self.assertIn('max="100"', html)
        # The search goes back out escaped, not as markup.
        self.assertIn('value="a&quot;b"', html)


class LeanTests(TestCase):
    """ ``{% lean %}`` sends a long table's rows without the template's indentation, and changes nothing a person sees. """
    ROWS = ("{% load finance_extras %}<table>\n    <tbody>\n    {% lean %}\n"
            "        {% for row in rows %}\n"
            "            <tr>\n"
            "                <td>\n"
            "                    <a href=\"/x/\"\n"
            "                       title=\"Open\">{{ row }}</a>   <b>kept   apart</b>\n"
            "                    {% if forloop.first %}\n                        <span>first</span>\n                    {% endif %}\n"
            "                </td>\n"
            "            </tr>\n"
            "        {% endfor %}\n"
            "    {% endlean %}\n    </tbody>\n</table>")

    def draw(self, **context):
        return Template(self.ROWS).render(Context(context))

    def test_no_line_of_a_row_starts_or_ends_with_a_space(self):
        rows = self.draw(rows=['One', 'Two']).split('<tbody>')[1].split('</tbody>')[0]
        self.assertIn('<td>\n<a href="/x/"\ntitle="Open">One</a>   <b>kept   apart</b>\n\n<span>first</span>\n\n</td>', rows)
        # Outside the tag the template is sent as it was written.
        self.assertTrue(self.draw(rows=[]).startswith('<table>\n    <tbody>\n    '))

    def test_it_reads_the_same_once_spaces_are_counted_as_a_browser_counts_them(self):
        plain = Template(self.ROWS.replace('{% lean %}', '').replace('{% endlean %}', ''))
        for rows in ([], ['One'], ['One', 'Two <b>', 'Three']):
            with self.subTest(rows=rows):
                self.assertEqual(' '.join(self.draw(rows=rows).split()), ' '.join(plain.render(Context({'rows': rows})).split()))

    def test_what_a_variable_prints_is_left_alone(self):
        self.assertIn('Line one\n      and two</a>', self.draw(rows=['Line one\n      and two']))

    def test_the_long_lists_are_sent_lean(self):
        """
        The ledger, the Events tab and the Billing page: three fifths of each
        was indentation. And the rows of every report, finance's and
        analytics': three quarters of the Events report.
        """

        for name in ('finance/ledger', 'finance/event_pnl', 'finance/billing', 'partials/_report_tables'):
            with self.subTest(page=name):
                template = get_template('%s.html' % name).template
                wrapped = template.nodelist.get_nodes_by_type(Lean)
                self.assertTrue(wrapped)
                for block in wrapped:
                    self.assertTrue(block.nodelist.get_nodes_by_type(ForNode))
                    for text in block.nodelist.get_nodes_by_type(TextNode):
                        self.assertNotRegex(text.s, r'\n[ \t]|[ \t]\n')
                        # Where spaces and line breaks count, so it can't be sent lean.
                        self.assertNotRegex(text.s, r'<(pre|textarea|script)\b')
