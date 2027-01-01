"""The charts' answers, on invented events: what each counts, and the rules every chart keeps."""
import datetime
import json
import re
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from analytics import charts, explore, overview, reports
from analytics.charts import GRAY, PURPLE
from analytics.overview import CHARTS
from analytics.tests.util import Shows
from events import terms
from events.models import (HAS_PROJECTION, BaseEvent, ClientCategory, EventArbitrary, EventKind, Hours, Rental, Service,
                           Term)
from events.tests.generators import BuildingFactory, CategoryFactory, LocationFactory, OrgFactory, UserFactory
from finance.activity import load_work
from finance.models import reset_finance_cache
from finance.reports import Period
from finance.tests.test_activity import TODAY, show, when

class EveryChartTests(Shows, TestCase):
    """What holds for any row of ``CHARTS``, so a new chart is checked without a test of its own."""

    def test_an_empty_database_draws_nothing_and_breaks_nothing(self):
        BaseEvent.objects.all().delete()
        for term in (None, terms.term_for(TODAY)):
            ask = self.ask(term=term)
            work = overview.load(ask)
            for chart in CHARTS:
                answer = chart.answer(work, ask)
                self.assertTrue(answer.is_empty, chart.key)
                self.assertTrue(answer.empty, chart.key)
                json.dumps(answer.payload())
        self.assertEqual([stat.value for stat in overview.tiles(work, ask)], [0, 0, 0])

    def test_every_series_has_a_figure_for_every_label(self):
        ask = self.ask(term=terms.term_for(TODAY))
        work = overview.load(ask)
        for chart in CHARTS:
            answer = chart.answer(work, ask)
            self.assertFalse(answer.is_empty, chart.key)
            self.assertTrue(answer.covers and answer.first, chart.key)
            self.assertLessEqual(len(answer.series), charts.MOST, chart.key)
            for series in answer.series:
                self.assertEqual(len(series.data), len(answer.labels), chart.key)
            self.assertEqual(len(answer.rows()), len(answer.labels), chart.key)
            json.dumps(answer.payload())

    def test_every_color_a_chart_names_is_a_token_of_the_theme(self):
        static = Path(__file__).resolve().parents[2] / 'static'
        defined = set(re.findall(r'(--lnl-[\w-]+):', (static / 'css' / 'lnl-theme.css').read_text(encoding='utf-8')))
        named = set(re.findall(r"'(--lnl-[\w-]+)'", (static / 'js' / 'analytics.js').read_text(encoding='utf-8')))
        # The script names only a tooltip's color: each series and the muted gray come in the answer.
        self.assertEqual(named, {'--lnl-inverse'})
        self.assertLessEqual(named | set(charts.COLORS) | {PURPLE, GRAY}, defined)
        # The first colors are finance's first four, in its order, and none of them is the purple one.
        self.assertEqual(charts.COLORS[:4], tuple('--lnl-chart-%d' % n for n in (1, 2, 3, 4)))
        self.assertNotIn('--lnl-chart-5', charts.COLORS)

    def test_the_line_under_the_first_chart_reads_as_a_sentence(self):
        self.assertTrue(self.answer('over-time').covers.startswith('Events held, by kind of event.'))
        self.assertTrue(self.explored(count='value', split='service', fee='without').covers
                        .startswith('Service value of events held, without the rental fee, by service.'))

    def test_a_chart_of_very_many_columns_is_drawn_taller(self):
        def stack(columns):
            return charts.Answer(['%d' % index for index in range(columns)], [], 'Month', shape=charts.STACKED)
        self.assertEqual((stack(charts.MANY_COLUMNS).height, stack(charts.MANY_COLUMNS + 1).height), ('', 'is-tall'))

    def test_a_tile_writes_last_years_thousands_with_a_comma(self):
        ask = self.ask()
        self.assertTrue(charts.tile(ask, 'Crew-hours', 1, 2282).sub.startswith('2,282 in '))
        self.assertTrue(charts.tile(ask, 'Share', 1, '12%').sub.startswith('12% in '))

    def test_no_chart_asks_the_database_more_as_events_are_added(self):
        def count():
            ask = self.ask(term=terms.term_for(TODAY), partition='hide')
            with CaptureQueriesContext(connection) as queries:
                work = overview.load(ask)
                for chart in CHARTS:
                    chart.answer(work, ask)
                overview.tiles(work, ask)
            return len(queries)
        count()
        before = count()
        for day in (3, 4, 5):
            self.book(show('Another %d' % day, when(2026, 9, day), OrgFactory.create(name='Club %d' % day)),
                      self.l2, self.s2)
        self.assertEqual(count(), before)


class OverTimeTests(Shows, TestCase):

    def test_it_opens_as_events_by_kind_for_each_term(self):
        answer = self.answer('over-time')
        self.assertEqual(answer.labels, ['A25', 'B25', 'C26', 'D26', 'E1-26', 'E2-26', 'A26 so far'])
        self.assertEqual(answer.title, 'Events by term')
        self.assertEqual(answer.shape, charts.STACKED)
        film, usual = EventKind.for_purpose(EventKind.Purpose.FILM), EventKind.for_purpose(EventKind.Purpose.DEFAULT)
        self.assertEqual(self.figures(answer), {usual.name: [1, 0, 1, 0, 0, 0, 3], film.name: [0, 0, 0, 0, 0, 0, 1]})
        # Purple is the films' and nobody else's.
        self.assertEqual([series.color for series in answer.series if series.color == PURPLE],
                         [PURPLE] * (answer.series[1].label == film.name))
        self.assertEqual({series.label: series.color for series in answer.series}[film.name], PURPLE)

    def test_a_day_no_term_covers_is_a_gray_column_of_its_own(self):
        # July 2025 is in FY26, and no E-Term 2 of 2025 is typed in.
        self.book(show('Summer Thing', when(2025, 7, 15), self.student), self.l2)
        answer = self.answer('over-time')
        self.assertEqual(answer.labels[-1], 'No term')
        self.assertEqual(sum(series.data[-1] for series in answer.series), 1)
        self.assertEqual(answer.payload()['muted'], [len(answer.labels) - 1])
        self.assertEqual(answer.payload()['quiet'], GRAY)

    def test_by_client_type_what_cant_be_placed_is_gray(self):
        self.book(show('Mystery', when(2026, 9, 11), OrgFactory.create(name='Nobody Knows')), self.l2)
        answer = self.explored(split='client')
        figures = self.figures(answer)
        self.assertEqual(figures['Student organizations'][-1], 2)
        self.assertEqual(figures['Departments'][-1], 1)
        self.assertEqual(figures["LNL's own events"][-1], 1)
        self.assertEqual(figures['Not classified'][-1], 1)
        self.assertEqual({series.label: series.color for series in answer.series}['Not classified'], GRAY)

    def test_events_by_service_overlap_so_they_are_lines(self):
        answer = self.explored(split='service')
        self.assertEqual(answer.shape, charts.LINES)
        figures = self.figures(answer)
        # The fall show booked lighting and sound, so it is under both.
        self.assertEqual((figures['Lighting'][0], figures['Sound'][0]), (1, 1))
        self.assertEqual(figures['Nothing booked'][-1], 1)

    def test_service_value_by_service_adds_up_so_it_is_stacked(self):
        answer = self.explored(split='service', count='value', fee='without')
        self.assertEqual((answer.shape, answer.unit), (charts.STACKED, charts.MONEY))
        self.assertEqual(answer.title, 'Service value without rental fee by term')
        work = load_work(today=TODAY)
        for index in (0, len(answer.labels) - 1):
            term = terms.days_of(answer.labels[index].split()[0])
            self.assertEqual(sum(series.data[index] for series in answer.series),
                             sum(item.value for item in work if term[0] <= item.day <= term[1]))
        # Lighting and sound together take 15% off, shared between them: 340 and 255.
        self.assertEqual(self.figures(answer)['Lighting'][0], Decimal('340.00'))
        # An event with no service has no value, so it adds no series that is always zero.
        self.assertNotIn(charts.NOTHING_BOOKED, self.figures(answer))

    def test_sga_funded_events_stand_beside_the_rest_in_each_fiscal_year(self):
        self.book(show('Funded Gala', when(2026, 9, 25), self.student, is_sga_funded=True), self.l2)
        # By fiscal year whatever the first chart's Per says, and under the card's own name.
        answer = self.answer('funding', per='month')
        self.assertEqual(answer.labels, ['FY25', 'FY26', 'FY27 so far'])
        # LNL's own picnic is on neither side: it is a gray group of its own, on top of the other two.
        self.assertEqual([(series.label, series.data, series.color) for series in answer.series],
                         [('SGA-funded', [0, 0, 1], charts.COLORS[1]), ('Not SGA-funded', [0, 2, 3], charts.COLORS[0]),
                          ("LNL's own events", [0, 0, 1], GRAY)])
        self.assertEqual((answer.title, answer.shape), ('', charts.STACKED))
        self.assertIn("LNL's own events are apart, in gray.", answer.covers)
        # Count turns the same bars into service value, in every year shown, and each year adds up to its events' worth.
        worth = self.answer('funding', **{'funding-count': 'value'})
        self.assertEqual([series.label for series in worth.series], [series.label for series in answer.series])
        self.assertEqual(worth.unit, charts.MONEY)
        self.assertTrue(all(total > 0 for total in (sum(series.data[index] for series in worth.series) for index in (1, 2))))

    def test_by_fiscal_year(self):
        answer = self.answer('over-time', per='year')
        self.assertEqual(answer.labels, ['FY25', 'FY26', 'FY27 so far'])
        self.assertEqual([sum(series.data[index] for series in answer.series) for index in range(3)], [0, 2, 4])

    def test_the_smallest_groups_are_added_up_as_other(self):
        for number in range(7):
            kind = EventKind.objects.create(name='Kind %d' % number)
            for _ in range(number + 1):
                self.book(show('Thing', when(2026, 9, 2), self.student, kind=kind), self.l2)
        answer = self.answer('over-time')
        self.assertEqual(len(answer.series), charts.MOST)
        self.assertEqual(answer.series[-1].label, 'Other')
        self.assertEqual(sum(series.data[-1] for series in answer.series), 4 + sum(range(1, 8)))

    def test_an_event_under_two_services_added_up_as_other_is_one_event(self):
        extra = [Service.objects.create(longname='Thing %d' % n, base_cost=10,
                                        category=CategoryFactory.create(name='Category %d' % n)) for n in range(5)]
        self.book(show('Everything', when(2026, 2, 11), self.student), *extra)  # C26, the third column
        answer = self.explored(split='service')
        self.assertEqual(answer.series[-1].label, 'Other')
        self.assertEqual(answer.series[-1].data[2], 1)

    def test_the_partition_switch_takes_the_films_out_or_keeps_only_them(self):
        self.assertEqual(sum(self.answer('over-time', partition='only').series[0].data), 1)
        self.assertEqual(len(self.answer('over-time', partition='only').series), 1)
        self.assertEqual(sum(self.answer('over-time', partition='hide').series[0].data), 5)


class ThisTermTests(Shows, TestCase):

    def test_this_years_line_stops_at_today_and_last_years_runs_on(self):
        answer = self.answer('term', term=terms.term_for(TODAY))
        self.assertEqual(answer.labels, ['Before classes'] + ['Week %d' % n for n in range(1, 9)] + ['After classes'])
        self.assertEqual(answer.title, 'A26 against A25')
        figures = self.figures(answer)
        # Today is in week 7. Sep 10 is in week 4 of either year, though A25 began a day later than A26. This year's
        # film is in week 4 too, and the two after it in week 5.
        self.assertEqual(figures['A26 so far'], [0, 0, 0, 0, 2, 4, 4, 4, None, None])
        self.assertEqual(figures['A25'], [0, 0, 0, 0, 1, 1, 1, 1, 1, 1])

    def test_a_term_older_than_the_years_shown_is_still_loaded(self):
        self.book(show('Long Ago', when(2025, 9, 3), self.student), self.l2)
        ask = self.ask(years=(2027,), term=[period for period in terms.periods() if period.code == 'A25'][0])
        self.assertEqual(overview.this_term(overview.load(ask), ask).series[0].data[-1], 2)

    def test_a_term_can_be_compared_with_any_other_or_with_nothing(self):
        self.book(show('Long Ago', when(2025, 9, 3), self.student), self.l2)
        a25, c26 = [[period for period in terms.periods() if period.code == code][0] for code in ('A25', 'C26')]
        answer = self.answer('term', term=c26, against='A25')
        self.assertEqual((answer.title, [series.label for series in answer.series]), ('C26 against A25', ['C26', 'A25']))
        self.assertEqual([series.data[-1] for series in answer.series], [1, 2])
        # The one still running stops at today, whichever side of the comparison it is on.
        answer = self.answer('term', term=a25, against='A26')
        self.assertEqual(answer.series[1].label, 'A26 so far')
        self.assertIsNone(answer.series[1].data[-1])
        answer = self.answer('term', term=c26, against=charts.NOTHING)
        self.assertEqual((answer.title, len(answer.series)), ('C26', 1))
        self.assertNotIn('No term typed in', answer.covers)

    def test_an_old_term_picked_to_compare_with_is_loaded(self):
        ask = self.ask(years=(2027,), term=terms.term_for(TODAY), against='A25')
        self.assertEqual(overview.this_term(overview.load(ask), ask).series[1].data[-1], 1)

    def test_a_break_is_one_step(self):
        # B25's classes ended on December 12, and it counts until C starts on January 1.
        self.book(show('Holiday Social', when(2025, 12, 16), self.student), self.l2)
        self.book(show('New Year', when(2025, 12, 30), self.student), self.l2)
        b25 = [period for period in terms.periods() if period.code == 'B25'][0]
        answer = self.answer('term', term=b25)
        self.assertEqual(answer.series[0].label, 'B25')
        self.assertEqual(answer.series[0].data[-2:], [0, 2])
        self.assertEqual(len(answer.series), 1)
        self.assertIn('No term typed in a year before', answer.covers)


class ServicesAndClientsTests(Shows, TestCase):

    def test_what_people_book_covers_the_same_days_of_both_years(self):
        answer = self.answer('services')
        figures = self.figures(answer)
        self.assertEqual(list(figures), ['FY27 to date', 'FY26, same dates'])
        this = dict(zip(answer.labels, figures['FY27 to date']))
        last = dict(zip(answer.labels, figures['FY26, same dates']))
        self.assertEqual(this, {'Lighting': 1, 'Sound': 1, 'Projection': 1})
        # February's concert is later in FY26 than today is in FY27, so it isn't counted.
        self.assertEqual(last, {'Lighting': 1, 'Sound': 1, 'Projection': 0})

    def test_who_we_work_for_leaves_out_lnls_own_events_and_what_the_reader_cant_see(self):
        everything = self.answer('clients')
        self.assertEqual(dict(zip(everything.labels, everything.series[0].data)), {'Masque': 2, 'Music Department': 1})
        self.assertNotIn("can't see", everything.covers)
        # The line under it never says LNL's own are left out while LNL's client would still be in it.
        self.assertIn("LNL's client has no category yet, so its events are in it.", everything.covers)
        OrgFactory.create(name='The Club', category=ClientCategory.objects.get(counts_as='internal'))
        self.assertIn("LNL's own events are left out.", self.answer('clients').covers)

        ask = self.ask(visible={self.film.pk})
        answer = overview.clients(overview.load(ask), ask)
        self.assertEqual(dict(zip(answer.labels, answer.series[0].data)), {'Masque': 1})
        self.assertIn("2 events you can't see are left out", answer.covers)
        # The totals still count every event, and name none.
        events, value, served = overview.tiles(overview.load(ask), ask)
        self.assertEqual((events.value, events.sub), (4, '1 in FY26, same dates'))
        self.assertEqual((value.value, value.sub), (Decimal('800.00'), '$595.00 in FY26, same dates'))
        self.assertEqual((served.value, served.sub), (2, '1 in FY26, same dates'))

    def test_with_nothing_the_reader_can_see_it_still_says_how_many_were_left_out(self):
        ask = self.ask(visible=set())
        answer = overview.clients(overview.load(ask), ask)
        self.assertTrue(answer.is_empty)
        self.assertEqual(answer.empty, 'No events you can see. 3 left out.')

    def test_only_the_ten_busiest_clients_are_named(self):
        for number in range(12):
            self.book(show('Thing', when(2026, 9, 3), OrgFactory.create(name='Club %02d' % number)), self.l2)
        answer = self.answer('clients')
        self.assertEqual(len(answer.labels), overview.TOP_CLIENTS)
        self.assertEqual(answer.labels[0], 'Masque')


class LoadWithoutBillsTests(Shows, TestCase):

    def test_skipping_the_bills_changes_no_price(self):
        with_bills, without = load_work(today=TODAY), load_work(today=TODAY, billed=False, related=('kind',))
        self.assertEqual([(item.event.pk, item.value, item.full_price, item.charged, item.client_type)
                          for item in with_bills],
                         [(item.event.pk, item.value, item.full_price, item.charged, item.client_type)
                          for item in without])
        self.assertTrue(all(item.billed is None for item in without))

    def test_it_asks_less_and_no_more_as_events_are_added(self):
        def count(**how):
            with CaptureQueriesContext(connection) as queries:
                for item in load_work(today=TODAY, **how):
                    item.event.kind.name
            return len(queries)
        count(billed=False, related=('kind',))
        few = count(billed=False, related=('kind',))
        self.assertLess(few, count())
        for day in (3, 4, 5):
            self.book(show('Another %d' % day, when(2026, 9, day), self.department), self.s2)
        self.assertEqual(count(billed=False, related=('kind',)), few)

    def test_leaving_out_the_other_charges_or_the_prices_asks_less_and_changes_no_figure_that_is_left(self):
        def count(**how):
            with CaptureQueriesContext(connection) as queries:
                work = load_work(today=TODAY, billed=False, **how)
            return len(queries), work
        everything, whole = count()
        lines_only, valued = count(costs=False)
        counted_only, counted = count(costs=False, priced=False)
        self.assertLess(lines_only, everything)
        self.assertLess(counted_only, lines_only)
        self.assertEqual([(item.event.pk, item.value, item.client_type) for item in whole],
                         [(item.event.pk, item.value, item.client_type) for item in valued])
        self.assertEqual([(item.event.pk, item.day, item.client, item.client_type) for item in whole],
                         [(item.event.pk, item.day, item.client, item.client_type) for item in counted])
        # A show loaded without its prices has no value to read, and says so instead of reading as $0.
        self.assertTrue(all(item.lines is None for item in counted))
        with self.assertRaises(TypeError):
            counted[0].value
        with self.assertRaises(AttributeError):
            valued[0].full_price

    def test_more_filters_narrow_the_shows(self):
        self.assertEqual([item.event.pk for item in load_work(today=TODAY, filters=(HAS_PROJECTION,))], [self.film.pk])


class LoadTests(Shows, TestCase):
    """What ``overview.load`` reads from the database: no more shows, and no more about each, than the charts use."""

    def names(self, ask):
        return [item.event.event_name for item in overview.load(ask)]

    def test_shows_older_than_last_fiscal_year_are_priced_only_when_a_chart_reads_their_prices(self):
        # SGA-funded, with hours in and a one-off charge, so the year has something of everything the first chart can count.
        old = self.book(show('Long Ago', when(2020, 9, 10), self.student, is_sga_funded=True), self.l2, self.s2)
        Hours.objects.create(event=old, user=UserFactory.create(), hours=Decimal('3'))
        EventArbitrary.objects.create(event=old, key_name='Tape', key_value=Decimal('30.00'))
        years = tuple(range(2018, 2028))
        work = overview.load(self.ask(years=years))
        self.assertEqual([item.event.event_name for item in work][:2], ['Long Ago', 'Fall Show'])
        self.assertIsNone(work[0].lines)
        self.assertTrue(all(item.lines is not None for item in work[1:]))
        # Explore prices them when it counts money, whatever the split.
        for split in ('kind', 'service'):
            priced = explore.load(self.ask(years=years, count='value', split=split))
            self.assertEqual(priced[0].value, Decimal('340.00') + Decimal('255.00'))
        # Counting events by service reads what was booked, and no price.
        booked = explore.load(self.ask(years=years, split='service'))
        self.assertEqual((booked[0].lines, booked[0].booked), (None, {'Lighting', 'Sound'}))
        # Every choice Overview offers draws on the shows loaded for it, and so does every one of Explore's.
        for per, _ in charts.PER.options:
            ask = self.ask(years=years, per=per, term=terms.term_for(TODAY))
            work = overview.load(ask)
            for chart in CHARTS:
                self.assertFalse(chart.answer(work, ask).is_empty, (chart.key, per))
            for count in charts.COUNTS:
                for split in charts.SPLITS:
                    answer = self.explored(years=years, count=count, split=split, per=per)
                    column = answer.labels.index({'year': 'FY21', 'month': 'Sep 2020'}.get(per, 'No term'))
                    self.assertTrue(sum(series.data[column] for series in answer.series), (count, split, per))

    def test_the_rental_fee_is_in_service_value_where_it_was_charged_unless_left_out(self):
        gear = self.book(show('Big Show', when(2026, 9, 18), self.student, uses_new_discounts=True), self.l2)
        Rental.objects.create(event=gear, name='Truss', cost=Decimal('300.00'), quantity=2)
        Rental.objects.create(event=gear, name='Van', cost=Decimal('150.00'), quantity=1, rental_fee_applied=False)
        hired_only = show('Gear Only', when(2026, 9, 19), self.student, uses_new_discounts=True)
        Rental.objects.create(event=hired_only, name='Truss', cost=Decimal('100.00'), quantity=1)

        # The original discount system never charged the fee, so an event on it adds nothing.
        old = show('Old Prices', when(2026, 9, 21), self.student, uses_new_discounts=False)
        Rental.objects.create(event=old, name='Truss', cost=Decimal('1000.00'), quantity=1)

        def value(**choices):
            ask = self.ask(count='value', term=terms.term_for(TODAY), **choices)
            answer = self.explored(count='value', **choices)
            total = sum(sum(series.data) for series in answer.series)
            return overview.tiles(overview.load(ask), ask)[1], total, self.figures(answer)
        fee = Decimal('105.00')  # 15% of the $600 and $100 of truss, and none on the van
        for split in charts.SPLITS:
            plain, plain_total, _ = value(split=split, fee='without')
            tile, total, _ = value(split=split)
            self.assertEqual((tile.value - plain.value, total - plain_total), (fee, fee), split)
        figures = value(split='service')[2]
        self.assertEqual(plain.label, 'Service value without rental fee, FY27 to date')
        self.assertEqual(tile.label, 'Service value with rental fee, FY27 to date')
        # Split by service it is a group of its own, since it belongs to none of the services.
        self.assertEqual(sum(figures['Rental fee']), fee)

    def test_a_row_says_whether_it_reads_prices_or_what_was_booked_and_no_choice_is_named_for_it(self):
        self.book(show('Long Ago', when(2020, 9, 10), self.student), self.l2, self.s2)
        years = tuple(range(2018, 2028))
        added = {'gear': charts.Split('Gear', charts.SPLITS['service'].parts, booked=True)}
        menu = charts.Choice('split', 'Split by', (('gear', 'Gear'),))
        with mock.patch.dict(charts.SPLITS, added), mock.patch.object(explore, 'SPLIT', menu):
            ask = self.ask(years=years, split='gear')
            work = explore.load(ask)
            self.assertEqual(work[0].booked, {'Lighting', 'Sound'})
            self.assertIsNone(work[0].lines)
            self.assertFalse(explore.over_time(work, ask).is_empty)
        counted = {'dollars': charts.Counting('Dollars', 'Dollars', charts.MONEY, lambda item: item.value)}
        menu = charts.Choice('count', 'Count', (('dollars', 'Dollars'),))
        with mock.patch.dict(charts.COUNTS, counted), mock.patch.object(explore, 'COUNTED', menu):
            self.assertIsNotNone(explore.load(self.ask(years=years, count='dollars'))[0].lines)

    def test_an_old_term_loads_its_own_days_and_the_year_befores_and_nothing_between_those_and_the_years(self):
        for year in (2022, 2023):
            Term.objects.create(term='A', year=year, classes_start=datetime.date(year, 8, 24),
                                classes_end=datetime.date(year, 10, 12))
        terms.forget()
        self.book(show('Two Falls Back', when(2022, 9, 10), self.student), self.l2)
        self.book(show('That Fall', when(2023, 9, 10), self.student), self.l2)
        self.book(show('Between', when(2024, 1, 15), self.student), self.l2)
        a23 = [period for period in terms.periods() if period.code == 'A23'][0]
        ask = self.ask(term=a23)
        usual = self.names(self.ask())
        self.assertEqual(self.names(ask), ['Two Falls Back', 'That Fall'] + usual)
        self.assertEqual([series.data[-1] for series in overview.this_term(overview.load(ask), ask).series], [1, 1])

    def test_the_partition_switch_is_a_filter_on_the_load_and_no_query_of_its_own(self):
        def count(partition):
            with CaptureQueriesContext(connection) as queries:
                overview.load(self.ask(partition=partition))
            return len(queries)
        count('show')
        self.assertLessEqual(count('only'), count('show'))
        self.assertLessEqual(count('hide'), count('show'))
        self.assertEqual(self.names(self.ask(partition='only')), ['A Film'])
        self.assertNotIn('A Film', self.names(self.ask(partition='hide')))
        self.assertEqual(len(self.names(self.ask(partition='hide'))) + 1, len(self.names(self.ask())))


class ComingTests(Shows, TestCase):
    """Events still to come on the first chart: apart from what was held, and only the ones it was asked for."""

    def setUp(self):
        super().setUp()
        self.booked = self.book(show('Next Week', when(2026, 10, 9), self.student), self.l2)
        self.asked = self.book(show('Maybe', when(2026, 10, 10), self.student, approved=False), self.s2)

    def test_booked_events_are_a_series_of_their_own_and_nothing_held_moves(self):
        figures = self.figures(self.answer('over-time'))
        self.assertEqual(figures.pop('Booked')[-1], 1)
        self.assertNotIn('Not confirmed yet', figures)
        self.assertEqual(figures, self.figures(self.answer('over-time', picks={'coming': 'none'})))

    def test_events_not_confirmed_yet_show_only_when_asked_for(self):
        answer = self.answer('over-time', picks={'coming': 'all'})
        self.assertEqual(self.figures(answer)['Not confirmed yet'][-1], 1)
        self.assertEqual(self.figures(answer)['Booked'][-1], 1)
        self.assertLessEqual(len(answer.series), charts.MOST)

    def test_a_booking_after_this_fiscal_year_is_counted_under_the_chart_and_in_no_column(self):
        self.book(show('Next Fall', when(2027, 9, 9), self.student), self.l2)
        for per in ('term', 'year'):
            answer = self.answer('over-time', per=per)
            self.assertNotIn('No term', answer.labels)
            self.assertEqual(sum(self.figures(answer)['Booked']), 1)
            self.assertIn('1 event after this fiscal year left out.', answer.covers)

    def test_a_term_with_only_bookings_has_a_column_and_the_tiles_leave_them_out(self):
        self.book(show('In B-Term', when(2026, 11, 5), self.student), self.l2)
        ask = self.ask()
        work = overview.load(ask)
        self.assertEqual(overview.over_time(work, ask).labels[-2:], ['A26 so far', 'B26 to come'])
        self.assertEqual(overview.tiles(work, ask)[0].value, 4)


class MoreToCountTests(Shows, TestCase):
    """What Explore's first chart can count and split by besides events, service value, kinds, client types and
    services, and the columns by month it shares with Overview's."""

    def funded(self):
        """An SGA-funded show with a service, a sub-rental and a one-off charge, so its full price isn't what it is charged."""
        event = self.book(show('Funded Gala', when(2026, 9, 25), self.student, is_sga_funded=True, uses_new_discounts=True),
                          self.l2)
        Rental.objects.create(event=event, name='Truss', cost=Decimal('200.00'), quantity=1)
        EventArbitrary.objects.create(event=event, key_name='Tape', key_value=Decimal('30.00'))
        return event

    def total(self, **choices):
        return sum(sum(series.data) for series in self.explored(per='year', **choices).series)

    def test_full_price_charged_and_not_charged_are_the_shows_own_figures(self):
        self.funded()
        work = load_work(today=TODAY, billed=False)
        full, charged = sum(item.full_price for item in work), sum(item.charged for item in work)
        self.assertEqual((self.total(count='full'), self.total(count='charged')), (full, charged))
        # Only the SGA-funded show is charged less than its full price: its service and LNL's fee on the truss.
        self.assertEqual(self.total(count='uncharged'), full - charged)
        self.assertEqual(full - charged, Decimal('400.00') + Decimal('30.00'))

    def test_charged_agrees_with_the_sga_funded_work_report(self):
        self.funded()
        ask = self.ask(funding='funded')
        total = reports.sga_report(Period.for_fiscal_year(2027, TODAY), ask).sections[0].total.cells
        self.assertEqual((self.total(count='charged', funding='funded'), self.total(count='uncharged', funding='funded')),
                         (total['charged'], total['left']))
        self.assertEqual(total['charged'], Decimal('230.00'))

    def test_a_count_that_reads_charges_has_them_loaded_and_no_other_does(self):
        self.funded()
        for count in ('full', 'charged', 'uncharged'):
            work = explore.load(self.ask(count=count, years=tuple(range(2018, 2028))))
            self.assertEqual(sum(item.oneoff_cost for item in work), Decimal('30.00'))
        # Without them a show has no full price to read, and says so instead of reading as $0.
        work = explore.load(self.ask(count='value'))
        with self.assertRaises(AttributeError):
            charts.COUNTS['full'].of(work[-1])

    def test_crew_hours_are_the_hours_typed_in_and_whole(self):
        again, concert = (BaseEvent.objects.get(event_name=name) for name in ('Fall Show 2', 'Concert'))
        for event, hours in ((again, '2.5'), (again, '3.25'), (concert, '4'), (again, '4000')):
            Hours.objects.create(event=event, user=UserFactory.create(), hours=Decimal(hours))
        answer = self.explored(count='hours', per='year')
        # A row far longer than its event is a typing mistake, as on the Crew tab.
        self.assertEqual([sum(column) for column in zip(*(series.data for series in answer.series))], [0, 4, 6])
        self.assertIn(charts.HOURS_NOTE, answer.covers)
        self.assertEqual(answer.unit, charts.COUNT)
        # Nothing reads the hours unless they are counted.
        ask = self.ask()
        explore.load(ask)
        self.assertIsNone(ask.hours)

    def test_by_building_and_by_funding(self):
        hall = LocationFactory.create(building=BuildingFactory.create(name='Example Hall'))
        BaseEvent.objects.filter(event_name__in=('Fall Show 2', 'A Film')).update(location=hall)
        figures = self.figures(self.explored(split='building', per='year'))
        self.assertEqual(figures['Example Hall'], [0, 0, 2])
        # Every event is in one building, so the buildings add up to the events held.
        self.assertEqual([sum(column) for column in zip(*figures.values())], [0, 2, 4])

        self.funded()
        self.assertEqual(self.figures(self.explored(split='funding', per='year')),
                         {'Not SGA-funded': [0, 2, 4], 'SGA-funded': [0, 0, 1]})

    def test_by_client_category_goes_by_the_category_that_answered(self):
        reset_finance_cache('client_categories')
        self.addCleanup(reset_finance_cache, 'client_categories')
        category = ClientCategory.objects.filter(counts_as='department').first()
        self.department.category = category
        self.department.save()
        answer = self.explored(split='category', per='year')
        # The student organization is placed by its fund and LNL's own event by its box, so no category answers for them.
        self.assertEqual(self.figures(answer), {'No category': [0, 1, 3], category.name: [0, 1, 1]})
        self.assertEqual({series.label: series.color for series in answer.series}['No category'], GRAY)
        ask = self.ask()
        explore.load(ask)
        self.assertIsNone(ask.categories)

    def test_a_figure_that_isnt_made_of_services_counts_whole_under_each_service(self):
        self.funded()
        answer = self.explored(count='full', split='service', per='year')
        self.assertEqual(answer.shape, charts.LINES)
        # Fall Show booked lighting and sound, so its whole price is under both.
        figures = self.figures(answer)
        self.assertEqual(figures['Lighting'][0], figures['Sound'][0])
        self.assertIn('An event counts under each service it booked.', answer.covers)
        # Service value is shared out among the services, so it still stacks.
        self.assertEqual(self.explored(count='value', split='service').shape, charts.STACKED)

    def test_by_month_has_a_column_for_each_month_up_to_this_one(self):
        answer = self.answer('over-time', per='month')
        self.assertEqual((answer.labels[0], answer.labels[-1], len(answer.labels)), ('Jul 2024', 'Oct 2026 so far', 28))
        self.assertEqual(answer.spans[0], (datetime.date(2024, 7, 1), datetime.date(2024, 7, 31)))
        by_month = dict(zip(answer.labels, (sum(column) for column in zip(*(series.data for series in answer.series)))))
        self.assertEqual({label: count for label, count in by_month.items() if count},
                         {'Sep 2025': 1, 'Feb 2026': 1, 'Sep 2026': 4})
        self.assertNotIn('No term', answer.labels)
        self.assertEqual(answer.title, 'Events by month')

    def test_a_month_still_to_come_has_a_column_only_with_something_booked_in_it(self):
        coming = show('Spring Show', when(2026, 12, 5), self.student)
        BaseEvent.objects.filter(pk=coming.pk).update(state='confirmed')
        answer = self.answer('over-time', per='month')
        self.assertEqual(answer.labels[-2:], ['Oct 2026 so far', 'Dec 2026 to come'])
        self.assertEqual(self.figures(answer)['Booked'][-1], 1)
