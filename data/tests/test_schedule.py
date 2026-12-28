"""
The event page's Schedule tab (``events.views.event_page.schedule_by_day``): its parts day by day, and what its hour-by-hour
grid draws; and the times-of-a-day filter its list uses (``timerange`` in ``lnldb_tags``).
"""
import datetime

from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from data.templatetags.lnldb_tags import timerange
from data.tests.util import ViewTestCase
from events.tests.generators import Event2019Factory
from events.views.event_page import schedule_by_day


def at(day, hour, minute=0):
    return timezone.make_aware(datetime.datetime(2026, 8, day, hour, minute))


class TimerangeTests(SimpleTestCase):

    def test_times_of_one_day_and_an_end_on_the_next(self):
        self.assertEqual(timerange(at(12, 10), at(12, 14)), '10:00\u00a0AM – 2:00\u00a0PM')
        self.assertEqual(timerange(at(14, 21), at(15, 2)), '9:00\u00a0PM – Sat, Aug 15, 2026 · 2:00\u00a0AM')
        self.assertEqual(timerange(at(12, 10), None), '10:00\u00a0AM')


class ScheduleTabTests(ViewTestCase):

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.event = Event2019Factory.create(event_name='Spring Concert', datetime_start=at(14, 19),
                                             datetime_end=at(14, 22))

    def part(self, name, start, end, **more):
        return baker.make('events.EventOccurrence', event=self.event, name=name, start=start, end=end, **more)

    def test_parts_are_grouped_by_the_day_they_start_in_time_order(self):
        self.part('Strike', at(14, 22), at(14, 23))
        self.part('Setup', at(12, 10), at(12, 14))
        self.part('Show', at(14, 19), at(14, 22))
        days, grid = schedule_by_day(self.event)
        self.assertEqual([(day['date'].day, [part.name for part in day['parts']]) for day in days],
                         [(12, ['Setup']), (14, ['Show', 'Strike'])])
        # Wednesday to Friday, from an hour before the first start to an hour after the last end.
        self.assertEqual((grid['first'], grid['days'], grid['from'], grid['to']), ('2026-08-12', 3, '09:00:00', '24:00:00'))
        parts = [block['title'] for block in grid['blocks'] if block.get('display') != 'background']
        self.assertEqual(parts, ['Setup', 'Show', 'Strike'])

    def test_the_events_own_run_is_shaded_behind_its_parts(self):
        self.part('Setup', at(14, 15), at(14, 18))
        run, = [block for block in schedule_by_day(self.event)[1]['blocks'] if block.get('display') == 'background']
        # Local time with no zone, as the calendar feeds send it.
        self.assertEqual((run['title'], run['start']), ('Spring Concert', '2026-08-14T19:00:00'))

    def test_with_no_parts_the_event_is_the_one_block(self):
        days, grid = schedule_by_day(self.event)
        self.assertEqual(days, [])
        self.assertEqual([block['title'] for block in grid['blocks']], ['Spring Concert'])
        self.assertEqual((grid['days'], grid['from'], grid['to']), (1, '18:00:00', '23:00:00'))

    def test_overnight_shows_every_hour_and_a_long_run_opens_on_its_first_week(self):
        self.part('Strike', at(14, 22), at(15, 2))
        grid = schedule_by_day(self.event)[1]
        self.assertEqual((grid['days'], grid['from'], grid['to']), (2, '00:00:00', '24:00:00'))
        self.part('Load out', at(25, 9), at(25, 12))
        self.assertEqual(schedule_by_day(self.event)[1]['days'], 7)

    def test_an_end_at_midnight_stays_on_its_day(self):
        self.part('Show', at(14, 20), at(15, 0))
        grid = schedule_by_day(self.event)[1]
        self.assertEqual((grid['days'], grid['from'], grid['to']), (1, '19:00:00', '24:00:00'))

    def test_a_part_off_the_calendars_and_one_elsewhere_say_so(self):
        place = baker.make('events.Location', name='Quad')
        self.part('Rain check', at(14, 12), at(14, 13), display_on_cal=False, location=place)
        block = schedule_by_day(self.event)[1]['blocks'][0]
        self.assertEqual(block['extendedProps'], {'place': 'Quad', 'off': True})
        self.assertIn('lnl-part-off', block['classNames'])

    def test_an_event_with_no_time_yet_and_no_parts_draws_no_grid(self):
        self.event.time_unknown = True
        self.event.save()
        self.assertEqual(schedule_by_day(self.event), ([], None))

    def test_the_schedule_tab_draws_the_grid_and_the_days(self):
        self.part('Setup', at(12, 10), at(12, 14))
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, '<div class="lnl-schedule-grid" id="schedule-grid" data-lnl-schedule="schedule-grid-data"')
        self.assertContains(page, 'js/event-schedule.js')
        # The calendar is fetched when the grid is first shown, never with the page.
        self.assertContains(page, 'data-lnl-scripts="/static/vendor/fullcalendar-6.1.22/index.global.min.js '
                                  '/static/js/lnl-calendar.js"')
        self.assertNotContains(page, 'src="/static/vendor/fullcalendar')
        self.assertNotContains(page, 'src="/static/js/lnl-calendar.js')
        # Day by day for a phone and a printout.
        self.assertContains(page, '<div class="lnl-schedule-days lnl-schedule-days-narrow">')
        self.assertContains(page, '<h3 class="lnl-subsection-title">Wed, Aug 12, 2026</h3>', html=True)
        self.assertContains(page, '<th scope="row">10:00\u00a0AM – 2:00\u00a0PM</th>', html=True)
