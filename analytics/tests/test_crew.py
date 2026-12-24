"""The Crew tab's charts, on invented events and people: hours, how they are shared, who stays, chiefs and reports."""
from decimal import Decimal

from django.test import TestCase

from analytics import crew
from analytics.tests.util import Shows
from events.models import CCReport, CrewAttendanceRecord, Hours, Position
from events.states import State
from events.tests.generators import UserFactory
from finance.tests.test_activity import show, when


class CrewTests(Shows, TestCase):
    tab = crew

    def setUp(self):
        super().setUp()
        self.ada, self.ben, self.cy = (UserFactory.create() for _ in range(3))
        self.last_fall = show('Last Fall', when(2025, 9, 20), self.student)
        self.worked(self.last_fall, self.ada, 4, self.lighting)
        self.worked(self.film, self.ada, 6, self.lighting)
        self.worked(self.film, self.ben, 3)

    def worked(self, event, person, hours, category=None):
        return Hours.objects.create(event=event, user=person, hours=Decimal(hours), category=category)

    def test_hours_are_by_department_and_the_ones_under_none_are_gray(self):
        answer = self.answer('crew-hours', per='year')
        self.assertEqual(self.figures(answer), {'Lighting': [0, 4, 6], 'General': [0, 0, 3]})
        self.assertEqual(answer.series[-1].color, crew.GRAY)

    def test_someone_worked_with_hours_or_a_check_in_and_counts_once(self):
        CrewAttendanceRecord.objects.create(event=self.film, user=self.cy)
        CrewAttendanceRecord.objects.create(event=self.film, user=self.ada)
        answer = self.answer('crew-hours', per='year', picks={'crew': 'people'})
        self.assertEqual(self.figures(answer), {'People who worked': [0, 1, 3]})
        self.assertIn('worked in two years counts in both', answer.covers)
        self.assertIn('worked in two terms counts in both', self.answer('crew-hours', picks={'crew': 'people'}).covers)

    def test_impossible_hours_are_left_out_and_counted(self):
        # The film ran three hours, so 75 is the most anyone could have.
        self.worked(self.film, self.cy, 75)
        self.assertEqual(self.figures(self.answer('crew-hours', per='year'))['General'][-1], 78)
        Hours.objects.filter(user=self.cy).update(hours=Decimal('75.5'))
        answer = self.answer('crew-hours', per='year')
        self.assertEqual(self.figures(answer)['General'][-1], 3)
        self.assertIn('1 impossible row left out', answer.covers)
        # Nor is it anybody's first year.
        self.assertEqual(self.figures(self.answer('newcomers'))['Worked for the first time'], [0, 1, 1])

    def test_sharing_puts_each_person_in_one_band(self):
        figures = self.figures(self.answer('sharing'))
        self.assertEqual((figures['Under 5 hours'], figures['5 to 20']), ([0, 1, 1], [0, 0, 1]))
        self.assertEqual(figures['% of hours by the busiest ten'], [None, 100, 100])

    def test_who_stays_follows_each_years_new_people(self):
        old = show('Two Falls Back', when(2024, 9, 20), self.student)
        self.worked(old, self.cy, 2)
        self.worked(self.last_fall, self.cy, 2)
        answer = self.answer('staying')
        rows = {label: [value for value, _ in cells] for label, cells in answer.rows()}
        self.assertEqual(answer.labels, ['FY25', 'FY26'])
        self.assertEqual((rows['FY25'][:3], rows['FY26'][:2]), ([100, 0, None], [100, None]))
        self.assertEqual(rows['FY26'][-1], 1)
        # The share who came back is a percentage, and how many there were is a head count.
        self.assertEqual([unit for _, unit in answer.rows()[0][1]][-2:], ['percent', 'count'])
        self.assertEqual(self.figures(self.answer('newcomers'))['Worked for the first time'], [1, 1, 1])

    def test_the_charts_the_menus_dont_narrow_say_so_when_the_page_is_narrowed(self):
        for key in ('staying', 'newcomers'):
            self.assertNotIn('Every event counts', self.answer(key).covers)
            narrowed = self.answer(key, picks={'funding': 'funded'})
            self.assertIn('Every event counts, whatever building, funding or partition is picked.', narrowed.covers)
            self.assertFalse(narrowed.is_empty)

    def test_events_with_no_chief_and_reports_missing(self):
        kind = self.film.kind.__class__.objects.get(pk=self.last_fall.kind_id)
        kind.needs_crew = kind.needs_cc_report = True
        kind.save()
        events = [self.last_fall, show('Chiefed', when(2026, 9, 21), self.student)]
        for event in events:
            type(event).objects.filter(pk=event.pk).update(state=State.HAPPENED)
            Position.objects.create(event=event, person=self.ada, tier=Position.CHIEF)
        CCReport.objects.create(event=events[1], crew_chief=self.ada, report='Went well')
        self.assertEqual([series.data[1:] for series in self.answer('reports').series], [[0, 1], [1, 0]])
        figures = self.figures(self.answer('chiefs'))
        self.assertEqual(figures['Had a crew chief'][1:], [1, 1])
        self.assertGreaterEqual(figures['Had none'][2], 1)
        self.assertEqual(self.figures(self.answer('newcomers'))['Crew chief for the first time'], [0, 1, 0])

    def test_crew_hours_say_how_many_events_have_no_hours_in(self):
        kind = self.film.kind.__class__.objects.get(pk=self.last_fall.kind_id)
        kind.needs_crew = True
        kind.save()
        held = [held for day, _, held in self.loaded()[0].held if day >= when(2026, 7, 1).date()]
        self.assertIn(' %d of %d events in FY27 have no hours in yet.' % (held.count(False), len(held)),
                      self.answer('crew-hours').covers)
        self.assertGreater(held.count(False), 0)

    def test_the_tiles_and_the_partition_switch(self):
        loaded, ask = self.loaded()
        self.assertEqual([tile.value for tile in crew.tiles(loaded, ask)], [9, 2, 0])
        self.assertEqual(crew.tiles(loaded, ask)[0].sub, '4 in FY26, same dates')
        loaded, ask = self.loaded(partition='hide')
        self.assertEqual(crew.tiles(loaded, ask)[0].value, 0)
