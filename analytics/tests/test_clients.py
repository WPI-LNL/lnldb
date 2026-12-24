"""The Clients tab's charts, on invented events: who is new, who comes back, and where events are."""
from django.test import TestCase

from analytics import clients
from analytics.tests.test_charts import Shows
from events.tests.generators import BuildingFactory, LocationFactory
from finance.tests.test_activity import show, when


class ClientsTests(Shows, TestCase):

    def answer(self, key, visible=None, **choices):
        ask = self.ask(visible=visible, **choices)
        return {chart.key: chart for chart in clients.CHARTS}[key].answer(clients.load(ask), ask)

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
        ask = self.ask()
        tiles = clients.tiles(clients.load(ask), ask)
        self.assertEqual([tile.value for tile in tiles[:2]], [2, 0])
        self.assertEqual([tile.sub.split()[0] for tile in tiles[:2]], ['1', '1'])
