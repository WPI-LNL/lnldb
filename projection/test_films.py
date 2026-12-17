"""Films and their showings (docs/plans/films.md): reading old names, the pages and who may use them, attaching any
kind of event without changing it, the poster upload, the public movies page, and the bulk movie form's films."""
import io
import shutil
import datetime
import tempfile
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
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

    def test_the_search_says_when_it_stopped_short(self):
        self.grant('change_film', 'view_film')
        for n in range(2):
            Event2019Factory(event_name='Jaws', visibility=Visibility.PUBLIC)
        url = reverse('projection:film-attach', args=[self.film.pk]) + '?name=Jaws'
        self.assertNotContains(self.client.get(url), 'Only the newest')
        with mock.patch('projection.films.MOST_FOUND', 2):
            self.assertContains(self.client.get(url), 'Only the newest 2 are listed')

    def test_a_film_whose_poster_file_is_gone_can_still_be_edited(self):
        self.grant('change_film', 'view_film')
        Film.objects.filter(pk=self.film.pk).update(poster='films/gone.png')
        self.assertRedirects(self.client.post(reverse('projection:film-edit', args=[self.film.pk]),
                                              {'title': 'Die Hard', 'presents': 'LNL Presents', 'year': 1988}),
                             self.film.get_absolute_url())
        self.assertEqual(Film.objects.get(pk=self.film.pk).year, 1988)

    def test_a_search_by_day_counts_both_ends_and_ignores_a_day_that_does_not_exist(self):
        self.grant('change_film', 'view_film')
        url = reverse('projection:film-attach', args=[self.film.pk])
        # 9 PM here is already the next day in UTC, which is what is stored
        start = timezone.make_aware(datetime.datetime(2027, 2, 27, 21))
        event = Event2019Factory(event_name='Jaws', visibility=Visibility.PUBLIC, datetime_start=start,
                                 datetime_end=start + timedelta(hours=2))
        for query, found in (('from=2027-02-27&to=2027-02-27', [event]), ('from=2027-02-28', []), ('to=2027-02-26', []),
                             ('from=2027-02-30&name=Jaws', [event])):
            self.assertEqual(self.client.get(url + '?' + query).context['found'], found, query)

    def test_a_showing_of_a_hidden_event_is_not_named_dated_or_changed(self):
        self.grant('change_film', 'view_film')
        start = timezone.now() + timedelta(days=400)
        hidden = Event2019Factory(event_name='Secret screening', visibility=Visibility.OFFICERS, datetime_start=start,
                                  datetime_end=start + timedelta(hours=2))
        showing = Showing.objects.create(event=hidden, film=self.film)
        self.assertEqual(self.client.get(reverse('projection:showing-edit', args=[showing.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('projection:showing-remove', args=[showing.pk])).status_code, 404)
        self.assertTrue(Showing.objects.filter(pk=showing.pk).exists())
        film = self.client.get(reverse('projection:films')).context['films'][0]
        self.assertEqual((film.first, film.last, film.count), (None, None, 1))
        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        self.assertOk(self.client.get(reverse('projection:showing-edit', args=[showing.pk])))
        self.assertEqual(self.client.get(reverse('projection:films')).context['films'][0].first, start)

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


class BulkFilmTests(ViewTestCase):
    """The bulk movie form and the event page's film picker (Phase 3): films found or made from the typed name, the
    events named and attached from them, and TBD for a film not chosen yet."""

    def week(self, name, day=datetime.date(2030, 1, 5), **ticks):
        from events.tests.generators import LocationFactory
        from projection.forms import DateEntryFormSetBase
        form = DateEntryFormSetBase(data=dict({'date': day, 'name': name, 'saturday': True, 'sunday': True}, **ticks))
        self.assertTrue(form.is_valid(), form.errors)
        return form.save_objects(self.user, {'showing': 'lnl', 'contact': self.user,
                                             'location': LocationFactory(name='Test Auditorium')}, ip='127.0.0.1')

    def test_film_for_reads_the_name_and_finds_the_film(self):
        jaws = Film.objects.create(title='Jaws', format='35mm')
        self.assertEqual(films.film_for('jaws'), jaws)
        new = films.film_for('SocComm Films presents: Alien (1979) (35mm)')
        self.assertIsNone(new.pk)
        self.assertEqual((new.presents, new.title, new.year, new.format), ('SocComm Films presents', 'Alien', 1979, '35mm'))
        Film.objects.create(title='Dune', year=1984)
        Film.objects.create(title='Dune', year=2021)
        with self.assertRaisesMessage(ValidationError, 'More than one film is called Dune'):
            films.film_for('Dune')
        self.assertEqual(films.film_for('Dune (2021)').year, 2021)

    def test_showing_names(self):
        self.assertEqual(films.showing_name(Film(title='Jaws', format='35mm'), 3), 'LNL Presents: Jaws (35mm) #3')
        self.assertEqual(films.showing_name(Film(title='Jaws'), 1), 'LNL Presents: Jaws #1')
        self.assertEqual(len(films.showing_name(Film(title='x' * 200, format='35mm'), 12)), films.EVENT_NAME_MAX)
        self.assertEqual(len(films.showing_name(Film(title='Jaws', presents='x' * 128, format='35mm'), 12)),
                         films.EVENT_NAME_MAX)

    def test_the_bulk_form_makes_the_film_once_and_numbers_its_showings(self):
        first = self.week('Jaws (35mm)')
        later = self.week('Jaws', day=datetime.date(2030, 1, 12), friday=True)
        film = Film.objects.get(title='Jaws')
        self.assertEqual(film.format, '35mm')
        self.assertEqual([e.event_name for e in first + later],
                         ['LNL Presents: Jaws (35mm) #%d' % n for n in range(1, 6)])
        self.assertEqual(Showing.objects.filter(film=film).count(), 5)

    def test_an_ambiguous_title_is_an_error_on_the_week(self):
        from projection.forms import DateEntryFormSetBase
        Film.objects.create(title='Dune', year=1984)
        Film.objects.create(title='Dune', year=2021)
        form = DateEntryFormSetBase(data={'date': datetime.date(2030, 1, 5), 'name': 'Dune', 'saturday': True})
        self.assertIn('name', form.errors)

    def test_tbd_makes_events_without_a_film_and_attaching_renames_them(self):
        made = self.week('tbd')
        self.assertEqual([e.event_name for e in made], ['Movie TBD #1', 'Movie TBD #2'])
        self.assertFalse(Showing.objects.exists())
        self.assertFalse(Film.objects.exists())
        film = Film.objects.create(title='Jaws', format='35mm')
        kept = Event2019Factory(event_name='Jaws on the Quad')
        films.attach(film, [made[0], kept])
        made[0].refresh_from_db()
        kept.refresh_from_db()
        self.assertEqual(made[0].event_name, 'LNL Presents: Jaws (35mm) #1')
        self.assertEqual(kept.event_name, 'Jaws on the Quad')

    def test_a_film_too_long_to_save_is_an_error_on_the_week(self):
        """ SQLite saves it anyway. MySQL refuses, which was an error page. """
        from projection.forms import DateEntryFormSetBase
        for name, said in (('Jaws (a members and alumni night with the student government)', 'Format: '),
                           ('x' * 200, 'Title: '), ('x' * 130 + ' presents: Jaws', 'Presents line: ')):
            form = DateEntryFormSetBase(data={'date': datetime.date(2030, 1, 5), 'name': name, 'saturday': True})
            self.assertIn(said, str(form.errors.get('name')))

    def test_a_film_started_from_a_tbd_week_takes_only_that_week(self):
        for codename in ('add_film', 'change_film', 'view_film'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='projection'))
        first, _ = self.week('TBD'), self.week('TBD', day=datetime.date(2030, 1, 12))
        BaseEvent.objects.update(visibility=Visibility.PUBLIC)
        page = self.client.get(reverse('projection:film-new') + '?from=%d' % first[0].pk)
        self.assertFalse(page.context['form'].initial.get('title'))
        film = Film.objects.create(title='Jaws')
        page = self.client.get(reverse('projection:film-attach', args=[film.pk]) + '?suggest=%d' % first[0].pk)
        self.assertEqual(page.context['ticked'], {event.pk for event in first})
        alone = Event2019Factory(event_name='Movie TBD #1', visibility=Visibility.PUBLIC)
        Event2019Factory(event_name='Movie TBD #2', visibility=Visibility.PUBLIC)
        self.assertEqual([event.pk for event in films.siblings(self.user, BaseEvent.objects.get(pk=alone.pk))], [alone.pk])

    def test_tbd_showings_attached_together_are_numbered_soonest_first(self):
        self.user.user_permissions.add(Permission.objects.get(codename='change_film'))
        now, film = timezone.now(), Film.objects.create(title='Jaws')
        later, sooner = [Event2019Factory(event_name='Movie TBD #%d' % n, visibility=Visibility.PUBLIC, datetime_end=now + timedelta(days=9),
                                          datetime_start=now + timedelta(days=days)) for n, days in ((1, 8), (2, 1))]
        self.client.post(reverse('projection:film-attach', args=[film.pk]), {'event': [later.pk, sooner.pk]})
        self.assertEqual(BaseEvent.objects.get(pk=sooner.pk).event_name, 'LNL Presents: Jaws #1')
        self.assertEqual(BaseEvent.objects.get(pk=later.pk).event_name, 'LNL Presents: Jaws #2')

    def test_tbd_with_a_presents_line_or_a_format_is_still_tbd(self):
        for name in ('LNL Presents: TBD', 'TBD (35mm)', 'Movie TBD #2'):
            self.assertEqual([e.event_name for e in self.week(name)], ['Movie TBD #1', 'Movie TBD #2'], name)
        self.assertFalse(Film.objects.exists())

    def test_a_number_is_never_given_twice(self):
        first = self.week('Jaws')
        film = Film.objects.get(title='Jaws')
        Showing.objects.get(event=first[0]).delete()
        later = self.week('Jaws', day=datetime.date(2030, 1, 12))
        self.assertEqual([e.event_name for e in later], ['LNL Presents: Jaws #3', 'LNL Presents: Jaws #4'])
        tbd = self.week('TBD', day=datetime.date(2030, 1, 19))
        films.attach(film, tbd[:1])
        self.assertEqual(BaseEvent.objects.get(pk=tbd[0].pk).event_name, 'LNL Presents: Jaws #5')

    def test_showings_with_no_number_in_their_names_count_too(self):
        film = Film.objects.create(title='Jaws')
        films.attach(film, [Event2019Factory(event_name='Jaws on DCP'), Event2019Factory(event_name='Jaws on the Quad')])
        self.assertEqual(films.next_number(film), 3)

    def test_the_group_and_the_rights_take_the_films_name_too(self):
        from events.tests.generators import LocationFactory, OrgFactory, ServiceFactory
        from projection.forms import DateEntryFormSetBase
        basics = {'showing': 'client', 'billing': OrgFactory(name='Film Club'), 'contact': self.user, 'gets_rights': True,
                  'rights_cost': 100, 'location': LocationFactory(name='Test Auditorium'), 'service': ServiceFactory()}
        weeks = []
        for day in (5, 12):
            form = DateEntryFormSetBase(data={'date': datetime.date(2030, 1, day), 'name': 'TBD', 'saturday': True, 'sunday': True})
            self.assertTrue(form.is_valid())
            weeks.append(form.save_objects(self.user, basics, ip='127.0.0.1'))
        renamed = weeks[1][0]
        renamed.group.name = 'Spring finale'
        renamed.group.save()
        film = Film.objects.create(title='Jaws', year=1975)
        films.attach(film, BaseEvent.objects.filter(pk__in=[e.pk for week in weeks for e in week]).order_by('datetime_start'))
        first, last = (BaseEvent.objects.get(pk=week[0].pk) for week in weeks)
        self.assertEqual((first.group.name, last.group.name), ('Jaws', 'Spring finale'))
        self.assertEqual([r.name for r in first.rentals.all()], ['Showing rights: Jaws (1975)'])

    def test_a_title_alone_is_the_film_without_a_year(self):
        plain, _ = Film.objects.create(title='Dune'), Film.objects.create(title='Dune', year=2021)
        self.assertEqual(films.film_for('Dune'), plain)
        Film.objects.create(title='Dune', year=1984)
        self.assertEqual(films.film_for('dune'), plain)
        self.assertEqual(films.film_for('Dune (1984)').year, 1984)

    def test_three_films_with_one_title_can_be_made_in_one_batch(self):
        from events.tests.generators import LocationFactory
        from projection.forms import DateEntryFormSetBase
        forms = [DateEntryFormSetBase(data={'date': datetime.date(2030, 1, 5), 'name': name, 'saturday': True})
                 for name in ('Up (1984)', 'Up (2021)', 'Up')]
        self.assertTrue(all([form.is_valid() for form in forms]))
        for form in forms:
            form.save_objects(self.user, {'showing': 'lnl', 'contact': self.user, 'location': LocationFactory(name='Hall')},
                              ip='127.0.0.1')
        self.assertEqual(sorted(Film.objects.values_list('year', flat=True), key=str), [1984, 2021, None])

    def test_the_event_page_attaches_any_event(self):
        film = Film.objects.create(title='Jaws')
        quad = Event2019Factory(event_name='Movie on the Quad', visibility=Visibility.PUBLIC)
        url = reverse('projection:event-film', args=[quad.pk])
        self.assertOk(self.client.get(url), 403)
        for codename in ('change_film', 'view_film'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='projection'))
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.assertOk(self.client.get(url))
        self.assertRedirects(self.client.post(url, {'film': film.pk}), reverse('events:detail', args=[quad.pk]))
        self.assertEqual(Showing.objects.get(event=quad).film, film)
        self.assertContains(self.client.get(reverse('events:detail', args=[quad.pk])), 'Showing of')
        hidden = Event2019Factory(event_name='Secret', visibility=Visibility.OFFICERS)
        self.assertOk(self.client.get(reverse('projection:event-film', args=[hidden.pk])), 404)

    def test_the_bulk_page_shows_a_weeks_film_error(self):
        from events.tests.generators import LocationFactory
        Film.objects.create(title='Dune', year=1984)
        Film.objects.create(title='Dune', year=2021)
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        room = LocationFactory(name='Test Auditorium', show_in_wo_form=True)
        url = '%s?showing=lnl&contact=%d&location=%d&date_first=2030-01-01&date_second=2030-01-07&save=Continue' % (
            reverse('projection:add-movies'), self.user.pk, room.pk)
        response = self.client.post(url, {
            'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 1, 'form-MIN_NUM_FORMS': 0, 'form-MAX_NUM_FORMS': 1000,
            'form-0-date': '2030-01-05', 'form-0-name': 'Dune', 'form-0-saturday': 'on'})
        self.assertContains(response, 'More than one film is called Dune')
        self.assertContains(response, 'Add the movies')
        self.assertFalse(BaseEvent.objects.filter(event_name__contains='Dune').exists())
