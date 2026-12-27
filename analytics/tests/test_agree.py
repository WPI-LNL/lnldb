"""Figures that are shown in two places agree, and an event is counted once however it is found."""
import datetime
import io
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from analytics import crew, timing, workbook
from analytics.crew import hours_on
from analytics.reports import events_report
from analytics.tests.util import PageShows, Shows, new_client
from data.tests.util import ViewTestCase
from events.models import BaseEvent, EventArbitrary, EventKind, Hours, Position
from events.tests.generators import UserFactory
from finance.reports import Period
from finance.tests.test_activity import show, when


class OneClientTests(Shows, TestCase):
    """A page narrowed to one client (``?client=``) finds its events as the one billed or as a client on them."""

    def setUp(self):
        super().setUp()
        # Billed to the department, with two more clients on it.
        self.shared = show('Shared Show', when(2026, 9, 25), self.department)
        self.shared.org.add(self.department, self.student, new_client())

    def test_an_event_with_several_clients_on_it_is_counted_once(self):
        work, _ = self.loaded(client=self.department.pk)
        self.assertEqual(sorted(item.event.event_name for item in work), ['Concert', 'Quiet Dinner', 'Shared Show'])

    def test_the_list_of_events_and_the_crew_tab_count_it_once_too(self):
        ask = self.ask(client=self.department.pk)
        report = events_report(Period.for_fiscal_year(2027, ask.today), ask)
        self.assertEqual(report.sections[0].total.cells['event'], '2 events')
        Position.objects.create(event=self.shared, person=UserFactory.create(), tier=Position.CHIEF)
        held = crew.load(self.ask(client=self.department.pk)).held
        self.assertEqual(len(held), 3)

    def test_an_event_it_is_only_a_client_on_is_someone_elses(self):
        # The client is whoever is billed, so the show billed to the department is not the student organization's.
        work, _ = self.loaded(client=self.student.pk)
        self.assertNotIn('Shared Show', [item.event.event_name for item in work])


class WorkbookAgreesTests(Shows, TestCase):
    """The workbook's Events sheet says what the Crew tab, the SGA report and Timing say of the same event."""

    def row(self, name):
        sheet = load_workbook(io.BytesIO(workbook.build(self.ask())))['Events']
        rows = list(sheet.values)
        return next(dict(zip(rows[0], row)) for row in rows[1:] if row[2] == name)

    def test_crew_hours_leave_out_what_the_crew_tab_leaves_out(self):
        person = UserFactory.create()
        Hours.objects.create(event=self.film, user=person, hours=Decimal('2.5'))
        # Far more than a three-hour event and three days of setup: a typing mistake.
        Hours.objects.create(event=self.film, user=UserFactory.create(), hours=Decimal('4000'))
        self.assertEqual(self.row('A Film')['Crew-hours'], 2.5)
        work, _ = self.loaded()
        self.assertEqual(hours_on(work)[self.film.pk], Decimal('2.5'))
        self.assertEqual(sum(row.hours for row in crew.load(self.ask()).worked), Decimal('2.5'))

    def test_crew_hours_are_only_of_kinds_that_count_toward_activation(self):
        kind = EventKind.objects.create(name='Example Kind', counts_for_activity=False)
        BaseEvent.objects.filter(pk=self.film.pk).update(kind=kind)
        Hours.objects.create(event=self.film, user=UserFactory.create(), hours=Decimal('3'))
        self.assertEqual(self.row('A Film')['Crew-hours'], 0)

    def put_in(self, event, before):
        BaseEvent.objects.filter(pk=event.pk).update(submitted_on=event.datetime_start - before)
        event.refresh_from_db()

    def test_days_of_notice_are_whole_days_as_timing_counts_them(self):
        # Put in six days and twenty hours ahead: seven days on the calendar, and six whole ones.
        self.put_in(self.film, datetime.timedelta(days=6, hours=20))
        self.assertEqual(timing.days_ahead(self.film), 6)
        self.assertEqual(self.row('A Film')['Days of notice'], 6)
        # Hours ahead is no whole day, and still ahead
        self.put_in(self.film, datetime.timedelta(hours=3))
        self.assertEqual(timing.days_ahead(self.film), 0)
        self.assertEqual(self.row('A Film')['Days of notice'], 0)

    def test_an_event_put_in_after_it_started_the_same_day_has_no_days_of_notice(self):
        self.put_in(self.film, datetime.timedelta(hours=-1))
        self.assertIsNone(timing.days_ahead(self.film))
        self.assertIsNone(self.row('A Film')['Days of notice'])

    def test_buy_or_rent_leaves_out_only_a_year_that_is_not_over(self):
        def averaged(**asked):
            """The columns of the years in the first type's average, and how many it divides by."""
            rows = list(load_workbook(io.BytesIO(workbook.build(self.ask(**asked))))['Buy or rent'].values)
            formula = rows[[row[0] for row in rows].index('Buy or rent') + 1][1]
            return ''.join(sign for sign in formula if sign in 'BCD'), formula[-1]
        self.assertEqual(averaged(), ('BC', '2'))
        self.assertEqual(averaged(past=True), ('BCD', '3'))


class EarlierYearTests(PageShows, ViewTestCase):
    """With *Up to* an earlier year, a report and the page it sends its reader to cover the same years."""

    def setUp(self):
        super().setUp()
        self.allow('view_analytics', 'edit_analytics', 'view_events')

    def test_to_check_lists_nothing_after_the_year_it_is_up_to(self):
        concert = BaseEvent.objects.get(event_name='Concert')
        old = show('Old Show', when(2022, 9, 25), self.department)
        for event in (old, concert, self.film):
            Hours.objects.create(event=event, user=UserFactory.create(), hours=Decimal('4000'))

        def listed(**asked):
            report = self.client.get(reverse('analytics:report', args=['checks']), asked).context['report']
            section = next(each for each in report.sections if each.title.startswith('Far more hours'))
            return [row.cells['event'] for row in section.rows]
        self.assertEqual(listed(), ['Concert', 'A Film'])
        self.assertEqual(listed(upto='2026'), ['Concert'])
        self.assertEqual(listed(years='5'), ['Old Show', 'Concert', 'A Film'])

    def test_a_warning_leads_to_the_same_years(self):
        Hours.objects.create(event=BaseEvent.objects.get(event_name='Concert'), user=UserFactory.create(),
                             hours=Decimal('4000'))
        EventArbitrary.objects.create(event=self.film, key_name='Example Thing', key_value=Decimal('25'))
        EventArbitrary.objects.create(event_id=BaseEvent.objects.get(event_name='Concert').pk, key_name='Another Thing',
                                      key_value=Decimal('35'))
        for slug, page in (('crew', reverse('analytics:report', args=['checks'])),
                           ('charges', reverse('analytics:charges'))):
            address = reverse('analytics:report', args=[slug])
            self.assertContains(self.client.get(address), '%s?years=3"' % page)
            self.assertContains(self.client.get(address, {'upto': '2026'}), '%s?years=3&amp;upto=2026"' % page)

    def test_buy_or_rent_counts_the_year_it_is_up_to_as_a_whole_one(self):
        def years(**asked):
            card = next(each for each in self.client.get(reverse('analytics:money'), asked).context['cards']
                        if each['chart'].key == 'buy-or-rent')
            return card['answer'].covers
        self.assertIn('FY25 to FY26.', years())
        self.assertIn('FY24 to FY26.', years(upto='2026'))

    def test_the_list_of_charges_ends_at_the_year_it_says(self):
        EventArbitrary.objects.create(event=self.film, key_name='Example Thing', key_value=Decimal('25'))
        response = self.client.get(reverse('analytics:charges'), {'upto': '2026', 'show': 'all'})
        self.assertEqual(response.context['count'], 0)
        self.assertEqual(next(each for each in response.context['selects'] if each.name == 'upto').chosen, '2026')
