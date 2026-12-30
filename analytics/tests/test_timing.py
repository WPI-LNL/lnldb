"""The Timing tab's charts, on invented events: busy weeks, starting hours, notice and events at once."""
import datetime

from django.test import TestCase

from analytics import timing
from analytics.tests.util import Shows
from events import terms
from events.models import BaseEvent, Hours, Term
from events.tests.generators import UserFactory
from finance.tests.test_activity import show, when


class TimingTests(Shows, TestCase):
    tab = timing

    def put_in(self, event, days):
        """Have been put in the database so many days before it started."""
        BaseEvent.objects.filter(pk=event.pk).update(submitted_on=event.datetime_start - datetime.timedelta(days=days))

    def test_a_row_for_each_term_and_a_cell_for_each_week_it_has_had(self):
        answer = self.answer('weeks')
        figures = self.figures(answer)
        self.assertEqual(answer.labels, ['A25', 'C26', 'A26 so far'])
        # A26: two events in week 4 and two in week 5. Today is in week 7, so week 8 isn't there yet.
        self.assertEqual((figures['Wk 4'][2], figures['Wk 5'][2], figures['Wk 7'][2]), (2, 2, 0))
        self.assertEqual((figures['Wk 8'][2], figures['After'][2]), (None, None))
        self.assertEqual(figures['Wk 4'][0], 1)

    def test_busy_weeks_counts_crew_hours_when_asked_and_reads_them_only_then(self):
        for hours in ('2.5', '4'):
            Hours.objects.create(event=self.film, user=UserFactory.create(), hours=hours)
        self.assertIsNone(self.loaded()[1].hours)
        answer = self.answer('weeks', weeks='hours')
        figures = self.figures(answer)
        # 6.5 hours on the film in week 4 of A26, shown whole. A week with events and no hours in is a zero.
        self.assertEqual((figures['Wk 4'][2], figures['Wk 5'][2], figures['Wk 4'][0], figures['Wk 8'][2]), (6, 0, 0, None))
        self.assertIn('Crew-hours', answer.covers)

    def test_events_start_by_weekday_and_hour_and_unknown_times_are_left_out(self):
        self.assertEqual(sum(sum(series.data) for series in self.answer('hours').series), 6)
        BaseEvent.objects.filter(pk=self.film.pk).update(time_unknown=True)
        answer = self.answer('hours')
        self.assertEqual(sum(sum(series.data) for series in answer.series), 5)
        self.assertEqual([series.label for series in answer.series], list(timing.WEEKDAYS))

    def test_notice_is_from_being_put_in_and_one_put_in_late_is_apart(self):
        for event, days in ((self.film, 3), (self.hidden, 20), (self.own, 14)):
            self.put_in(event, days)
        figures = {label: data[-1] for label, data in self.figures(self.answer('notice')).items()}
        self.assertEqual((figures['Under a week'], figures['One to two weeks'], figures['Two to four weeks']), (1, 0, 2))
        BaseEvent.objects.filter(pk=self.film.pk).update(submitted_on=self.film.datetime_start + datetime.timedelta(1))
        figures = {label: data[-1] for label, data in self.figures(self.answer('notice')).items()}
        self.assertEqual((figures['Under a week'], figures[timing.ENTERED_AFTER]), (0, 2))  # and one never moved

    def test_the_first_days_of_the_first_year_make_no_row_for_a_term_of_the_year_before(self):
        Term.objects.create(term='E1', year=2024, classes_start=datetime.date(2024, 5, 20),
                            classes_end=datetime.date(2024, 7, 5))
        terms.forget()
        show('Early July', when(2024, 7, 2), self.student)
        self.assertEqual(self.answer('weeks').labels, ['A25', 'C26', 'A26 so far'])

    def test_events_that_run_past_midnight_together_are_at_once_on_every_day_of_it(self):
        def run(name, start, end):
            event = show(name, start, self.student)
            BaseEvent.objects.filter(pk=event.pk).update(datetime_end=end)
        # In LNL's time from 3 pm on the 26th: one until 2 am on the 28th, the other until midnight ends the 27th.
        run('Overnight', when(2026, 9, 26), datetime.datetime(2026, 9, 28, 6, tzinfo=datetime.timezone.utc))
        run('Two Days', when(2026, 9, 26), datetime.datetime(2026, 9, 28, 4, tzinfo=datetime.timezone.utc))
        work, _ = self.loaded()
        self.assertEqual({day.day: most for day, most in timing.at_once(work)[1].items() if most > 1}, {26: 2, 27: 2})

    def test_events_at_once_go_from_start_to_end(self):
        def at(hour):
            return show('Overlap', when(2026, 9, 26) + datetime.timedelta(hours=hour), self.student)
        at(0), at(3)  # each runs three hours, so the second starts as the first ends
        self.assertTrue(self.answer('overlaps').is_empty)
        at(1), at(2)
        answer = self.answer('overlaps')
        self.assertEqual([series.data[-1] for series in answer.series], [0, 1, 3])
        self.assertEqual(timing.tiles(*self.loaded())[2].value, 3)
