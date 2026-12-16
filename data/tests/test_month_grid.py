"""
The month grid (``{% month_grid %}``) and the times-of-a-day filter (``timerange``), both in ``lnldb_tags``, and the
event page's Schedule tab that uses them (``events.views.flow.schedule_by_day``).
"""
import datetime

from django.template import Context, Template
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from data.templatetags.lnldb_tags import month_grid, timerange
from data.tests.util import ViewTestCase
from events.tests.generators import Event2019Factory
from events.views.flow import schedule_by_day


def at(day, hour, minute=0):
    return timezone.make_aware(datetime.datetime(2026, 8, day, hour, minute))


class MonthGridTests(SimpleTestCase):

    def test_each_month_starts_on_sunday_with_its_days_marked(self):
        grid = month_grid([datetime.date(2026, 8, 12), datetime.date(2026, 8, 13)], {datetime.date(2026, 8, 12): 'Load in'})
        month, = grid['months']
        self.assertEqual(month['title'], 'August 2026')
        self.assertEqual(grid['weekdays'][0], ('Sunday', 'Su'))
        first_week = month['weeks'][0]
        self.assertEqual([cell and cell['date'].day for cell in first_week], [None] * 6 + [1])  # Aug 1 2026 is a Saturday
        marked = [cell for week in month['weeks'] for cell in week if cell and cell['on']]
        self.assertEqual([(cell['date'].day, cell['note']) for cell in marked], [(12, 'Load in'), (13, '')])

    def test_a_span_across_months_draws_each_and_a_long_one_draws_none(self):
        self.assertEqual(len(month_grid([datetime.date(2026, 11, 30), datetime.date(2026, 12, 2)])['months']), 2)
        self.assertEqual(month_grid([datetime.date(2026, 1, 1), datetime.date(2026, 6, 1)])['months'], [])
        self.assertEqual(month_grid([])['months'], [])

    def test_a_marked_day_says_so_in_words(self):
        html = Template('{% load lnldb_tags %}{% month_grid days notes %}').render(Context({
            'days': [datetime.date(2026, 8, 12)], 'notes': {datetime.date(2026, 8, 12): 'Load in'}}))
        self.assertInHTML('<td class="lnl-month-on" title="Load in">12<span class="visually-hidden">, Load in</span></td>',
                          html)
        self.assertInHTML('<caption>August 2026</caption>', html)


class TimerangeTests(SimpleTestCase):

    def test_times_of_one_day_and_an_end_on_the_next(self):
        self.assertEqual(timerange(at(12, 10), at(12, 14)), '10:00 AM – 2:00 PM')
        self.assertEqual(timerange(at(14, 21), at(15, 2)), '9:00 PM – Sat, Aug 15, 2026 · 2:00 AM')
        self.assertEqual(timerange(at(12, 10), None), '10:00 AM')


class ScheduleTabTests(ViewTestCase):

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.event = Event2019Factory.create(event_name='Spring Concert', datetime_start=at(14, 19),
                                             datetime_end=at(14, 22))

    def test_parts_are_grouped_by_the_day_they_start_in_time_order(self):
        baker.make('events.EventOccurrence', event=self.event, name='Strike', start=at(14, 22), end=at(15, 1))
        baker.make('events.EventOccurrence', event=self.event, name='Setup', start=at(12, 10), end=at(12, 14))
        baker.make('events.EventOccurrence', event=self.event, name='Show', start=at(14, 19), end=at(14, 22))
        days, marked, notes = schedule_by_day(self.event)
        self.assertEqual([(day['date'].day, [part.name for part in day['parts']]) for day in days],
                         [(12, ['Setup']), (14, ['Show', 'Strike'])])
        self.assertEqual([day.day for day in marked], [12, 14, 15])  # strike runs past midnight
        self.assertEqual(notes[datetime.date(2026, 8, 14)], 'Show, Strike')

    def test_with_no_parts_the_events_own_days_are_marked(self):
        days, marked, notes = schedule_by_day(self.event)
        self.assertEqual(days, [])
        self.assertEqual(marked, [datetime.date(2026, 8, 14)])
        self.assertEqual(notes, {datetime.date(2026, 8, 14): 'Spring Concert'})

    def test_the_schedule_tab_draws_the_grid_and_the_days(self):
        baker.make('events.EventOccurrence', event=self.event, name='Setup', start=at(12, 10), end=at(12, 14))
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, '<caption>August 2026</caption>', html=True)
        self.assertContains(page, '<h3 class="lnl-subsection-title">Wed, Aug 12, 2026</h3>', html=True)
        self.assertContains(page, '<th>10:00 AM – 2:00 PM</th>', html=True)
