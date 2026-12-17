"""Films and their showings (docs/plans/films.md): reading old names, the pages and who may use them, attaching any
kind of event without changing it, the poster upload, and the public movies page."""
import io
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from data.tests.util import ViewTestCase
from events.models import BaseEvent, EventKind
from events.states import State
from events.tests.generators import Event2019Factory
from events.visibility import Visibility
from projection import films, movies
from projection.models import POSTER_MAX_BYTES, Film, Showing


class ReadNameTests(TestCase):
    """A new film started from an old event is filled in from its name."""

    def test_the_usual_name(self):
        self.assertEqual(films.read_name('LNL Presents: Die Hard (35mm) #1'),
                         {'presents': 'LNL Presents', 'title': 'Die Hard', 'format': '35mm'})

    def test_a_year_and_a_format(self):
        self.assertEqual(films.read_name('LNL Presents: Dune (2021) (DCP) #3'),
                         {'presents': 'LNL Presents', 'title': 'Dune', 'year': 2021, 'format': 'DCP'})

    def test_a_colon_in_the_title_stays(self):
        self.assertEqual(films.read_name('Star Wars: A New Hope'), {'title': 'Star Wars: A New Hope'})
        self.assertEqual(films.read_name('SocComm and LNL present: Star Wars: A New Hope #2'),
                         {'presents': 'SocComm and LNL present', 'title': 'Star Wars: A New Hope'})

    def test_a_format_said_in_words(self):
        self.assertEqual(films.read_name('LNL Presents: Jaws on DCP'),
                         {'presents': 'LNL Presents', 'title': 'Jaws', 'format': 'DCP'})
        self.assertEqual(films.read_name('LNL Presents: Alien (1979) on 35mm Film'),
                         {'presents': 'LNL Presents', 'title': 'Alien', 'year': 1979, 'format': '35mm'})
        self.assertEqual(films.read_name('Dr. Strangelove in 70mm'), {'title': 'Dr. Strangelove', 'format': '70mm'})
        self.assertEqual(films.read_name('Live on Broadway'), {'title': 'Live on Broadway'})

    def test_a_plain_name(self):
        self.assertEqual(films.read_name('Movie on the Quad'), {'title': 'Movie on the Quad'})
        self.assertEqual(films.base_name('LNL Presents: Die Hard (35mm) #12'), 'LNL Presents: Die Hard (35mm)')


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FilmPageTests(ViewTestCase):

    @classmethod
    def tearDownClass(cls):
        from django.conf import settings
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.film = Film.objects.create(title='Die Hard', format='35mm')
        self.movie = EventKind.for_purpose(EventKind.Purpose.MOVIE)

    def grant(self, *codenames):
        for codename in codenames:
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='projection'))

    def test_the_pages_need_their_permissions(self):
        for name, args in (('projection:films', []), ('projection:film', [self.film.pk]),
                           ('projection:film-new', []), ('projection:film-edit', [self.film.pk]),
                           ('projection:film-attach', [self.film.pk])):
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 403, name)
        self.grant('view_film')
        self.assertOk(self.client.get(reverse('projection:films')))
        self.assertOk(self.client.get(reverse('projection:film', args=[self.film.pk])))
        self.assertEqual(self.client.get(reverse('projection:film-edit', args=[self.film.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse('projection:film-delete', args=[self.film.pk])).status_code, 403)

    def test_officers_get_the_permissions_on_a_new_database(self):
        import json
        officer = next(g for g in json.load(open('fixtures/groups.json')) if g['fields']['name'] == 'Officer')
        for codename in ('add_film', 'change_film', 'delete_film', 'view_film'):
            self.assertIn([codename, 'projection', 'film'], officer['fields']['permissions'])

    def test_a_new_film_from_an_event_is_filled_in_and_finds_its_other_showings(self):
        self.grant('add_film', 'change_film', 'view_film')
        first = Event2019Factory(event_name='LNL Presents: Die Hard (35mm) #1', kind=self.movie)
        second = Event2019Factory(event_name='LNL Presents: Die Hard (35mm) #2', kind=self.movie)
        Event2019Factory(event_name='LNL Presents: Die Hard 2 (35mm) #1', kind=self.movie)
        response = self.client.get(reverse('projection:film-new') + '?from=%d' % first.pk)
        self.assertEqual(response.context['form'].initial,
                         {'presents': 'LNL Presents', 'title': 'Die Hard', 'format': '35mm'})
        response = self.client.post(reverse('projection:film-new') + '?from=%d' % first.pk,
                                    {'title': 'Die Hard', 'presents': 'LNL Presents', 'format': '35mm'})
        film = Film.objects.get(title='Die Hard', year=None, pk__gt=self.film.pk)
        self.assertRedirects(response, reverse('projection:film-attach', args=[film.pk]) + '?suggest=%d' % first.pk)
        response = self.client.get(response.url)
        self.assertEqual(response.context['ticked'], {first.pk, second.pk})
        self.client.post(reverse('projection:film-attach', args=[film.pk]), {'event': [first.pk, second.pk]})
        self.assertEqual(set(film.showings.values_list('event', flat=True)), {first.pk, second.pk})

    def test_any_kind_can_be_a_showing_and_stays_as_it_was(self):
        """A movie on the quad stays an Event: its kind and its projection mark don't change (F2)."""
        self.grant('change_film', 'view_film')
        quad = Event2019Factory(event_name='Movie on the Quad')
        kind = quad.kind
        self.client.post(reverse('projection:film-attach', args=[self.film.pk]), {'event': [quad.pk]})
        quad = BaseEvent.objects.get(pk=quad.pk)
        self.assertEqual(quad.showing.film, self.film)
        self.assertEqual(quad.kind, kind)
        self.assertFalse(quad.has_projection)
        self.user.user_permissions.add(Permission.objects.get(codename='view_events', content_type__app_label='events'))
        self.assertContains(self.client.get(reverse('events:detail', args=[quad.pk])), 'Showing of')

    def test_attaching_moves_a_showing_from_another_film_and_removing_keeps_the_event(self):
        self.grant('change_film', 'view_film', 'delete_film')
        event = Event2019Factory(event_name='LNL Presents: Die Hard #1', kind=self.movie)
        other = Film.objects.create(title='Die Hard 2')
        Showing.objects.create(event=event, film=other, mywpi_url='https://example.com/old')
        self.client.post(reverse('projection:film-attach', args=[self.film.pk]), {'event': [event.pk]})
        showing = Showing.objects.get(event=event)
        self.assertEqual((showing.film, showing.mywpi_url), (self.film, ''))
        self.client.post(reverse('projection:showing-edit', args=[showing.pk]), {'mywpi_url': 'https://example.com/e'})
        self.assertEqual(Showing.objects.get(pk=showing.pk).mywpi_url, 'https://example.com/e')
        self.client.post(reverse('projection:showing-remove', args=[showing.pk]))
        self.assertFalse(Showing.objects.filter(event=event).exists())
        self.assertTrue(BaseEvent.objects.filter(pk=event.pk).exists())
        Showing.objects.create(event=event, film=self.film)
        self.client.post(reverse('projection:film-delete', args=[self.film.pk]))
        self.assertFalse(Film.objects.filter(pk=self.film.pk).exists())
        self.assertTrue(BaseEvent.objects.filter(pk=event.pk).exists())

    def test_hidden_events_can_be_neither_found_nor_attached(self):
        self.grant('change_film', 'view_film')
        hidden = Event2019Factory(event_name='Secret screening', visibility=Visibility.OFFICERS)
        response = self.client.get(reverse('projection:film-attach', args=[self.film.pk]) + '?name=Secret')
        self.assertEqual(response.context['found'], [])
        self.client.post(reverse('projection:film-attach', args=[self.film.pk]), {'event': [hidden.pk]})
        self.assertFalse(Showing.objects.exists())

    def poster(self, size=(20, 30)):
        out = io.BytesIO()
        Image.new('RGB', size, 'black').save(out, 'PNG')
        return SimpleUploadedFile('poster.png', out.getvalue(), content_type='image/png')

    def test_the_poster_must_be_a_small_enough_image(self):
        self.grant('change_film', 'view_film')
        url = reverse('projection:film-edit', args=[self.film.pk])
        data = {'title': 'Die Hard', 'presents': 'LNL Presents'}
        response = self.client.post(url, dict(data, poster=SimpleUploadedFile('poster.png', b'not an image')))
        self.assertTrue(response.context['form'].errors['poster'])
        big = SimpleUploadedFile('poster.png', b'0' * (POSTER_MAX_BYTES + 1), content_type='image/png')
        response = self.client.post(url, dict(data, poster=big))
        self.assertTrue(response.context['form'].errors['poster'])
        self.assertRedirects(self.client.post(url, dict(data, poster=self.poster())), self.film.get_absolute_url())
        self.assertTrue(Film.objects.get(pk=self.film.pk).poster.name.startswith('films/'))
        self.assertContains(self.client.get(self.film.get_absolute_url()), 'Poster for Die Hard')


class MoviesPageTests(TestCase):
    """The public /movies/ page (Phase 2): what shows, in what order, and that it never names an event."""

    def showing(self, film, days, name='LNL Presents: Internal name #1', **fields):
        start = timezone.now() + timedelta(days=days)
        fields.setdefault('visibility', Visibility.PUBLIC)
        event = Event2019Factory(event_name=name, datetime_start=start, datetime_end=start + timedelta(hours=2),
                                 **fields)
        return Showing.objects.create(event=event, film=film, mywpi_url='https://mywpi.example/%d' % event.pk)

    def test_only_advertised_films_with_public_showings_still_on(self):
        shown = Film.objects.create(title='Shown Film')
        self.showing(shown, 3)
        quiet = Film.objects.create(title='Unadvertised Film', advertised=False)
        self.showing(quiet, 3)
        members = Film.objects.create(title='Members Film')
        self.showing(members, 3, visibility=Visibility.MEMBERS)
        off = Film.objects.create(title='Called Off Film')
        self.showing(off, 3, state=State.CANCELLED)
        Film.objects.create(title='Empty Film')
        response = self.client.get(reverse('movies'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Shown Film')
        self.assertContains(response, 'Check in on MyWPI')
        for title in ('Unadvertised Film', 'Members Film', 'Called Off Film', 'Empty Film', 'Internal name'):
            self.assertNotContains(response, title)

    def test_upcoming_soonest_first_then_past_by_term_newest_first(self):
        later, sooner = Film.objects.create(title='Later'), Film.objects.create(title='Sooner')
        old, older = Film.objects.create(title='Old'), Film.objects.create(title='Older')
        self.showing(later, 10)
        self.showing(sooner, 2)
        self.showing(sooner, -400)  # an old run of an upcoming film isn't listed with it
        self.showing(old, -20)
        self.showing(older, -60)
        entries = movies.films_on_show()
        self.assertEqual([e.film.title for e in entries], ['Sooner', 'Later', 'Old', 'Older'])
        self.assertEqual(len(entries[0].showings), 1)
        self.assertEqual(entries[0].heading, 'Coming up')
        self.assertNotEqual(entries[2].heading, 'Coming up')

    def test_past_showings_have_no_check_in_link(self):
        self.showing(Film.objects.create(title='Past Film'), -5)
        response = self.client.get(reverse('movies'))
        self.assertContains(response, 'Past Film')
        self.assertNotContains(response, 'Check in on MyWPI')

    def test_the_pager(self):
        for i in range(movies.PER_PAGE + 1):
            self.showing(Film.objects.create(title='Film %02d' % i), i + 1)
        self.assertNotContains(self.client.get(reverse('movies')), 'Film %02d' % movies.PER_PAGE)
        self.assertContains(self.client.get(reverse('movies') + '?page=2'), 'Film %02d' % movies.PER_PAGE)
