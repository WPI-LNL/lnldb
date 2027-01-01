"""The Clients tab's charts, on invented events: who is new, who comes back, and where events are."""
import datetime

from django.test import TestCase

from analytics import clients
from analytics.tests.util import Shows
from events.models import BaseEvent, ClientCategory, Hours
from events.tests.generators import BuildingFactory, LocationFactory, OrgFactory, UserFactory
from finance.tests.test_activity import show, when


class ClientsTests(Shows, TestCase):
    tab = clients

    def test_a_client_is_new_in_the_year_of_its_first_event_on_file(self):
        # Masque began in FY26, the department too. LNL's own event is on Masque and counts for neither.
        self.assertEqual(self.figures(self.answer('new')), {'Returning': [0, 0, 2], 'New': [0, 2, 0],
                                                            'Events for new clients': [0, 2, 0]})
        self.book(show('Before All This', when(2019, 9, 10), self.student), self.l2)
        self.assertEqual(self.figures(self.answer('new'))['New'], [0, 1, 0])

    def test_who_comes_back_names_only_clients_of_events_the_reader_may_see(self):
        answer = self.answer('regulars')
        self.assertEqual(answer.labels, ['Masque', 'Music Department'])
        self.assertEqual(self.figures(answer)['FY27 so far'], [2, 1])
        # Until a client counts as LNL itself its events are in the chart, and the line under it says so, as the page's
        # warning does.
        self.assertIn("LNL's client has no category yet, so its events are in it.", answer.covers)
        OrgFactory.create(name='The Club', category=ClientCategory.objects.get(counts_as='internal'))
        self.assertIn("LNL's own events are left out.", self.answer('regulars').covers)
        answer = self.answer('regulars', visible={self.film.pk})
        self.assertEqual(answer.labels, ['Masque'])
        self.assertIn("4 you can't see left out", answer.covers)
        self.assertEqual(self.answer('regulars', visible=set()).empty, 'No events you can see. 5 left out.')
        # With nothing left out, seeing has nothing to do with it.
        self.assertEqual(self.answer('regulars', picks={'funding': 'funded'}).empty, 'No events')

    def test_buildings_count_events_and_what_was_booked_in_them(self):
        hall = LocationFactory.create(building=BuildingFactory.create(name='Example Hall'))
        for event in (self.film, self.hidden):
            event.location = hall
            event.save()
        answer = self.answer('buildings')
        self.assertEqual(dict(zip(answer.labels, answer.series[0].data))['Example Hall'], 2)
        answer = self.answer('building-services')
        row = answer.labels.index('Example Hall')
        self.assertEqual({series.label: series.data[row] for series in answer.series},
                         {'Lighting': 0, 'Sound': 1, 'Projection': 1, 'Events': 2})

    def test_the_tiles_count_this_year_beside_the_same_days_of_last_year(self):
        tiles = clients.tiles(*self.loaded())
        self.assertEqual([tile.value for tile in tiles[:2]], [2, 0])
        self.assertEqual([tile.sub.split()[0] for tile in tiles[:2]], ['1', '1'])

    def funded(self, name, day, **fields):
        return show(name, when(2026, 9, day), self.student, is_sga_funded=True, **fields)

    def by_year(self, measure):
        answer = self.answer('funded', picks={'measure': measure, 'per': 'year'})
        return {series.label: series.data[-1] for series in answer.series}, answer

    def test_sga_funded_events_stand_beside_the_rest(self):
        self.funded('Funded', 21)
        self.funded('Turned down', 22, approved=False, state='declined')
        self.funded('Called off', 23, state='cancelled')
        show('Asked for', when(2026, 9, 24), self.department, approved=False, state='requested')
        found, answer = self.by_year('declined')
        # Three funded, one of them declined. The four of A26 and the one still undecided are the rest.
        self.assertEqual(found, {'SGA-funded': 33.3, 'Not SGA-funded': 0, 'SGA-funded events': 3, 'Not SGA-funded events': 5})
        self.assertTrue(answer.percent)
        self.assertIn('The first SGA-funded one is in FY27.', answer.covers)
        self.assertEqual(self.by_year('canceled')[0]['SGA-funded'], 33.3)
        BaseEvent.objects.filter(state='cancelled').update(state='reviewed', costs_billed=True)
        self.assertEqual(self.by_year('canceled')[0]['SGA-funded'], 33.3)

    def test_notice_and_crew_hours_are_of_events_held(self):
        funded = self.funded('Funded', 21)
        for event, days in ((funded, 10), (self.film, 30), (self.own, 20), (self.hidden, 40)):
            BaseEvent.objects.filter(pk=event.pk).update(submitted_on=event.datetime_start - datetime.timedelta(days=days))
        found, _ = self.by_year('notice')
        self.assertEqual(found['SGA-funded'], 10)
        self.assertEqual(found['SGA-funded events'], 1)
        for event, hours in ((funded, 6), (funded, 3), (self.film, 2)):
            Hours.objects.create(event=event, user=UserFactory.create(), hours=hours)
        found, _ = self.by_year('hours')
        self.assertEqual(found, {'SGA-funded': 9, 'Not SGA-funded': 2, 'SGA-funded events': 1, 'Not SGA-funded events': 1})

    def test_nothing_declined_is_not_the_same_as_no_events(self):
        self.assertEqual(self.by_year('declined')[1].empty, 'None declined')
        self.assertIn('None of them is SGA-funded.', self.by_year('declined')[1].covers)
        self.assertEqual(self.answer('funded', building=(999999,)).empty, 'No events')
