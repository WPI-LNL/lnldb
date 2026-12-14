"""The filters every analytics page shares (kind of event, building, SGA-funded and program): they are kept in the
address, narrow every figure on every page the same way, say which are on, and reach the crew figures and the
workbook."""
import datetime
import io
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.urls import reverse
from openpyxl import load_workbook

from data.tests.util import ViewTestCase
from events.models import Building, EventKind, Hours, Location, Program
from finance.tests.test_activity import Catalogue, show, when

TODAY = datetime.date(2026, 12, 8)
PAGES = ('trends', 'demand', 'crew', 'people', 'rentals', 'events', 'charges')


@mock.patch('django.utils.timezone.localdate', lambda *args: TODAY)
class FilterTests(Catalogue, ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='view_analytics'))
        self.build_catalogue()
        self.movie_kind = EventKind.for_purpose(EventKind.Purpose.MOVIE)
        self.hall = Location.objects.create(name='Main Stage', building=Building.objects.create(name='Arts Hall',
                                                                                               shortname='AH'))
        self.play = self.book(show('Spring Play', when(2026, 9, 7), self.student, location=self.hall), self.l2)
        self.film = self.book(show('Film Night', when(2026, 9, 8), self.student, kind=self.movie_kind), self.dp)
        self.funded = self.book(show('Funded Gala', when(2026, 9, 9), self.student, is_sga_funded=True), self.s2)
        Hours.objects.create(event=self.play, user=self.user, hours=Decimal('4'), category=self.lighting)
        Hours.objects.create(event=self.film, user=self.user, hours=Decimal('2'), category=self.projection)

    def get(self, name, **params):
        return self.client.get(reverse('analytics:%s' % name), params)

    def first_stat(self, response):
        return response.context['report'].stats[0].value

    def test_every_page_draws_with_every_filter(self):
        for name in PAGES:
            for params in ({'kind': self.movie_kind.pk}, {'building': self.hall.building_id}, {'sga': 'yes'},
                           {'sga': 'no'}, {'kind': 'nonsense'}):
                self.assertOk(self.get(name, **params))

    def test_a_kind_narrows_the_figures_and_says_so(self):
        self.assertEqual(self.first_stat(self.get('trends')), 3)
        page = self.get('trends', kind=self.movie_kind.pk)
        self.assertEqual(self.first_stat(page), 1)
        self.assertContains(page, 'only %s' % self.movie_kind.name)
        self.assertTrue(any(note.startswith("Only %s events count." % self.movie_kind.name)
                            for note in page.context['report'].notes))

    def test_a_building_and_sga_funding_narrow_the_events_table(self):
        events = self.get('events', building=self.hall.building_id)
        self.assertContains(events, 'Spring Play')
        self.assertNotContains(events, 'Film Night')
        funded = self.get('events', sga='yes')
        self.assertContains(funded, 'Funded Gala')
        self.assertNotContains(funded, 'Spring Play')

    def test_the_crew_figures_keep_only_matching_events(self):
        page = self.get('crew', kind=self.movie_kind.pk)
        hours = [stat for stat in page.context['report'].stats if stat.label.startswith('Crew-hours')][0]
        self.assertEqual(hours.value, Decimal('2.0'))
        tiles = {stat.label: stat.value for stat in self.get('trends', building=self.hall.building_id)
                 .context['report'].stats}
        self.assertEqual(tiles['Crew-hours, FY27 so far'], 4)

    def test_program_is_offered_only_once_there_are_programs(self):
        self.assertNotContains(self.get('trends'), 'name="program"')
        Program.objects.create(name='Orientation Week')
        self.assertContains(self.get('trends'), 'name="program"')

    def test_the_workbook_says_which_events_it_holds(self):
        response = self.client.get(reverse('analytics:workbook'), {'kind': self.movie_kind.pk})
        book = load_workbook(io.BytesIO(response.content))
        self.assertIn('only %s' % self.movie_kind.name, book['Read me']['A1'].value)
        events = [row[2] for row in book['Events'].iter_rows(min_row=2, values_only=True)]
        self.assertEqual(events, ['Film Night'])

    def test_to_check_follows_the_filters_from_trends(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_analytics'))
        self.book(show('Film With Nobody', when(2026, 9, 10), None, kind=self.movie_kind), self.dp)  # no client
        trends = self.get('trends', kind=self.movie_kind.pk)
        self.assertContains(trends, '%s?kind=%s' % (reverse('analytics:quality'), self.movie_kind.pk))
        self.assertContains(self.get('quality', kind=self.movie_kind.pk), 'only %s' % self.movie_kind.name)
