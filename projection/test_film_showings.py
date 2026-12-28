"""Film showings and their nights (docs/plans/films.md): reading old names, the pages and who may use them, attaching
any kind of event, the poster upload, the public films page, and the bulk film form's film showings."""
import io
import shutil
import datetime
import tempfile
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from data.images import compress
from data.models import ClubDetails
from data.templatetags.lnldb_tags import day
from data.tests.util import ViewTestCase
from events.models import BaseEvent, Category, EventKind, Organization, Service
from events.states import State
from events.tests.generators import Event2019Factory
from events.visibility import Visibility
from finance.models import Billing
from projection import film_showings, films
from projection.models import POSTER_MAX_BYTES, FilmShowing, Night


#: A Saturday about a year off, for what only lists films still to come.
SATURDAY = timezone.localdate() + timedelta(days=364 + (5 - timezone.localdate().weekday()) % 7)


def billed(event):
    """Put a bill for the event out."""
    Billing.objects.create(event=event, date_billed=timezone.localdate(), amount=10)


def fmt(name):
    """One of the four Projection services a film can be shown in, made with the others if they aren't yet."""
    category, _ = Category.objects.get_or_create(name='Projection', defaults={'is_projection': True})
    made = {n: Service.objects.get_or_create(longname=n, category=category, defaults={'base_cost': 10, 'addtl_cost': 0})[0]
            for n in ('16mm', '35mm', '70mm', 'Digital Projection')}
    return made[name]


class ReadNameTests(TestCase):
    """A new film started from an old event is filled in from its name."""

    def test_the_usual_name(self):
        self.assertEqual(film_showings.read_name('LNL Presents: Die Hard (35mm) #1'),
                         {'presents': 'LNL Presents', 'title': 'Die Hard', 'format': '35mm'})

    def test_a_year_and_a_format(self):
        self.assertEqual(film_showings.read_name('LNL Presents: Dune (2021) (DCP) #3'),
                         {'presents': 'LNL Presents', 'title': 'Dune', 'year': 2021, 'format': 'DCP'})

    def test_a_colon_in_the_title_stays(self):
        self.assertEqual(film_showings.read_name('Star Wars: A New Hope'), {'title': 'Star Wars: A New Hope'})
        self.assertEqual(film_showings.read_name('SocComm and LNL present: Star Wars: A New Hope #2'),
                         {'presents': 'SocComm and LNL present', 'title': 'Star Wars: A New Hope'})

    def test_a_format_said_in_words(self):
        self.assertEqual(film_showings.read_name('LNL Presents: Jaws on DCP'),
                         {'presents': 'LNL Presents', 'title': 'Jaws', 'format': 'DCP'})
        self.assertEqual(film_showings.read_name('LNL Presents: Alien (1979) on 35mm Film'),
                         {'presents': 'LNL Presents', 'title': 'Alien', 'year': 1979, 'format': '35mm'})
        self.assertEqual(film_showings.read_name('Dr. Strangelove in 70mm'), {'title': 'Dr. Strangelove', 'format': '70mm'})
        self.assertEqual(film_showings.read_name('Live on Broadway'), {'title': 'Live on Broadway'})

    def test_a_plain_name(self):
        self.assertEqual(film_showings.read_name('Film on the Quad'), {'title': 'Film on the Quad'})
        self.assertEqual(film_showings.base_name('LNL Presents: Die Hard (35mm) #12'), 'LNL Presents: Die Hard (35mm)')
        self.assertEqual(film_showings.read_name('LNL Presents: Die Hard in 35mm #1'),
                         {'presents': 'LNL Presents', 'title': 'Die Hard', 'format': '35mm'})


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FilmPageTests(ViewTestCase):

    @classmethod
    def tearDownClass(cls):
        from django.conf import settings
        shutil.rmtree(settings.MEDIA_ROOT, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.film_showing = FilmShowing.objects.create(title='Die Hard', format=fmt('35mm'))
        self.film = EventKind.for_purpose(EventKind.Purpose.FILM)

    def grant(self, *codenames):
        for codename in codenames:
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='projection'))

    def test_the_pages_need_their_permissions(self):
        for name, args in (('projection:film-showings', []), ('projection:film-showing', [self.film_showing.pk]),
                           ('projection:film-showing-new', []), ('projection:film-showing-edit', [self.film_showing.pk]),
                           ('projection:film-showing-attach', [self.film_showing.pk])):
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 403, name)
        self.grant('view_filmshowing')
        self.assertOk(self.client.get(reverse('projection:film-showings')))
        self.assertOk(self.client.get(reverse('projection:film-showing', args=[self.film_showing.pk])))
        self.assertEqual(self.client.get(reverse('projection:film-showing-edit', args=[self.film_showing.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse('projection:film-showing-delete', args=[self.film_showing.pk])).status_code, 403)

    def test_officers_get_the_permissions_on_a_new_database(self):
        import json
        officer = next(g for g in json.load(open('fixtures/groups.json')) if g['fields']['name'] == 'Officer')
        for codename in ('add_filmshowing', 'change_filmshowing', 'delete_filmshowing', 'view_filmshowing'):
            self.assertIn([codename, 'projection', 'filmshowing'], officer['fields']['permissions'])

    def test_a_new_film_from_an_event_is_filled_in_and_finds_its_other_showings(self):
        self.grant('add_filmshowing', 'change_filmshowing', 'view_filmshowing')
        first = Event2019Factory(event_name='LNL Presents: Die Hard (35mm) #1', kind=self.film)
        second = Event2019Factory(event_name='LNL Presents: Die Hard (35mm) #2', kind=self.film)
        Event2019Factory(event_name='LNL Presents: Die Hard 2 (35mm) #1', kind=self.film)
        response = self.client.get(reverse('projection:film-showing-new') + '?from=%d' % first.pk)
        self.assertEqual(response.context['form'].initial,
                         {'presents': 'LNL Presents', 'title': 'Die Hard', 'format': fmt('35mm')})
        response = self.client.post(reverse('projection:film-showing-new') + '?from=%d' % first.pk,
                                    {'title': 'Die Hard', 'presents': 'LNL Presents', 'format': fmt('35mm').pk})
        film_showing = FilmShowing.objects.get(title='Die Hard', year=None, pk__gt=self.film_showing.pk)
        self.assertRedirects(response, reverse('projection:film-showing-attach', args=[film_showing.pk]) + '?suggest=%d' % first.pk)
        response = self.client.get(response.url)
        self.assertEqual(response.context['ticked'], {first.pk, second.pk})
        self.client.post(reverse('projection:film-showing-attach', args=[film_showing.pk]), {'event': [first.pk, second.pk]})
        self.assertEqual(set(film_showing.nights.values_list('event', flat=True)), {first.pk, second.pk})

    def test_an_odd_id_is_no_event(self):
        self.grant('add_filmshowing', 'change_filmshowing', 'view_filmshowing')
        attach = reverse('projection:film-showing-attach', args=[self.film_showing.pk])
        for odd in ('\u00b2', '9' * 30):
            self.assertOk(self.client.get(reverse('projection:film-showing-new'), {'from': odd}))
            self.assertOk(self.client.get(attach, {'suggest': odd}))
            self.assertEqual(self.client.post(attach, {'event': [odd]}).status_code, 302)
        self.assertFalse(self.film_showing.nights.exists())

    def test_any_kind_can_be_a_showing_and_stays_as_it_was(self):
        """A film on the quad stays an Event: its kind and its projection mark don't change (F2)."""
        self.grant('change_filmshowing', 'view_filmshowing')
        quad = Event2019Factory(event_name='Film on the Quad')
        kind = quad.kind
        self.client.post(reverse('projection:film-showing-attach', args=[self.film_showing.pk]), {'event': [quad.pk]})
        quad = BaseEvent.objects.get(pk=quad.pk)
        self.assertEqual(quad.night.film_showing, self.film_showing)
        self.assertEqual(quad.kind, kind)
        self.assertFalse(quad.has_projection)
        self.user.user_permissions.add(Permission.objects.get(codename='view_events', content_type__app_label='events'))
        self.assertContains(self.client.get(reverse('events:detail', args=[quad.pk])), 'Night of')

    def test_attaching_moves_a_showing_from_another_film_and_removing_keeps_the_event(self):
        self.grant('change_filmshowing', 'view_filmshowing', 'delete_filmshowing')
        event = Event2019Factory(event_name='LNL Presents: Die Hard #1', kind=self.film)
        other = FilmShowing.objects.create(title='Die Hard 2')
        Night.objects.create(event=event, film_showing=other, mywpi_url='https://example.com/old')
        self.client.post(reverse('projection:film-showing-attach', args=[self.film_showing.pk]), {'event': [event.pk]})
        night = Night.objects.get(event=event)
        self.assertEqual((night.film_showing, night.mywpi_url), (self.film_showing, ''))
        page = self.client.get(reverse('projection:night-edit', args=[night.pk]))
        self.assertContains(page, event.datetime_nice)  # a run's nights can share a name
        self.client.post(reverse('projection:night-edit', args=[night.pk]), {'mywpi_url': 'https://example.com/e'})
        self.assertEqual(Night.objects.get(pk=night.pk).mywpi_url, 'https://example.com/e')
        self.client.post(reverse('projection:night-remove', args=[night.pk]))
        self.assertFalse(Night.objects.filter(event=event).exists())
        self.assertTrue(BaseEvent.objects.filter(pk=event.pk).exists())
        Night.objects.create(event=event, film_showing=self.film_showing)
        self.client.post(reverse('projection:film-showing-delete', args=[self.film_showing.pk]))
        self.assertFalse(FilmShowing.objects.filter(pk=self.film_showing.pk).exists())
        self.assertTrue(BaseEvent.objects.filter(pk=event.pk).exists())

    def test_attaching_says_what_it_changed_and_a_nights_edit_page_points_to_the_film(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        event = Event2019Factory(event_name='Film TBD #1', kind=self.film)
        url = reverse('projection:film-showing-attach', args=[self.film_showing.pk])
        self.assertContains(self.client.get(url + '?name=TBD'), 'loses that film')
        page = self.client.post(url, {'event': [event.pk]}, follow=True)
        self.assertContains(page, '1 night attached. Renamed LNL Presents: Die Hard in 35mm. 35mm booked.')
        self.assertContains(page, 'one run of the film')
        self.user.is_superuser = True
        self.user.save()
        page = self.client.get(reverse('events:edit', args=[event.pk]))
        self.assertContains(page, 'A night of Die Hard')
        self.assertContains(page, reverse('projection:film-showing-edit', args=[self.film_showing.pk]))

    def test_hidden_events_can_be_neither_found_nor_attached(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        hidden = Event2019Factory(event_name='Secret screening', visibility=Visibility.OFFICERS)
        response = self.client.get(reverse('projection:film-showing-attach', args=[self.film_showing.pk]) + '?name=Secret')
        self.assertEqual(response.context['found'], [])
        self.client.post(reverse('projection:film-showing-attach', args=[self.film_showing.pk]), {'event': [hidden.pk]})
        self.assertFalse(Night.objects.exists())

    def test_a_canceled_event_says_so_where_nights_are_attached(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        Event2019Factory(event_name='Rained off', state=State.CANCELLED)
        page = self.client.get(reverse('projection:film-showing-attach', args=[self.film_showing.pk]) + '?name=Rained')
        self.assertContains(page, 'lnl-status-off')

    def test_a_poster_is_shrunk_to_webp(self):
        # A large picture comes back as WebP inside the 1100x1700 box, its shape kept; unreadable bytes are kept as
        # they came.
        data = compress(self.poster(size=(2200, 3400)).read(), (1100, 1700))
        self.assertEqual(Image.open(io.BytesIO(data)).format, 'WEBP')
        self.assertEqual(Image.open(io.BytesIO(data)).size, (1100, 1700))
        self.assertIsNone(compress(b'not an image', (1100, 1700)))
        self.film_showing.poster = self.poster(size=(2200, 3400))
        self.film_showing.save()
        self.assertTrue(self.film_showing.poster.name.endswith('.webp'))
        self.assertEqual(Image.open(self.film_showing.poster.path).size, (1100, 1700))
        self.film_showing.poster.delete(save=False)

    def poster(self, size=(20, 30)):
        out = io.BytesIO()
        Image.new('RGB', size, 'black').save(out, 'PNG')
        return SimpleUploadedFile('poster.png', out.getvalue(), content_type='image/png')

    def test_the_poster_must_be_a_small_enough_image(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        url = reverse('projection:film-showing-edit', args=[self.film_showing.pk])
        data = {'title': 'Die Hard', 'presents': 'LNL Presents'}
        response = self.client.post(url, dict(data, poster=SimpleUploadedFile('poster.png', b'not an image')))
        self.assertTrue(response.context['form'].errors['poster'])
        big = SimpleUploadedFile('poster.png', b'0' * (POSTER_MAX_BYTES + 1), content_type='image/png')
        response = self.client.post(url, dict(data, poster=big))
        self.assertTrue(response.context['form'].errors['poster'])
        self.assertRedirects(self.client.post(url, dict(data, poster=self.poster())), self.film_showing.get_absolute_url())
        self.assertTrue(FilmShowing.objects.get(pk=self.film_showing.pk).poster.name.startswith('films/'))
        self.assertContains(self.client.get(self.film_showing.get_absolute_url()), 'Poster for Die Hard')

    def test_two_people_editing_a_film_showing_keep_each_others_changes(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        url = reverse('projection:film-showing-edit', args=[self.film_showing.pk])
        opened = self.client.get(url).context['form'].opened_with
        FilmShowing.objects.filter(pk=self.film_showing.pk).update(blurb='A cop, a tower.', poster='films/theirs.webp')
        data = {'title': 'Die Hard', 'presents': 'LNL Presents', 'opened': opened}
        self.assertEqual(self.client.post(url, dict(data, rating='R')).status_code, 302)
        saved = FilmShowing.objects.get(pk=self.film_showing.pk)
        self.assertEqual((saved.blurb, saved.poster.name, saved.rating), ('A cop, a tower.', 'films/theirs.webp', 'R'))
        page = self.client.post(url, dict(data, blurb='Mine.', rating='R', poster=self.poster()))
        self.assertContains(page, 'Not saved yet.', status_code=409)
        self.assertContains(page, 'Choose the poster again', status_code=409)
        saved.refresh_from_db()
        self.assertEqual((saved.blurb, saved.poster.name), ('A cop, a tower.', 'films/theirs.webp'))

    def test_the_poster_must_be_a_kind_of_picture_the_site_keeps(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        url = reverse('projection:film-showing-edit', args=[self.film_showing.pk])
        data = {'title': 'Die Hard', 'presents': 'LNL Presents'}
        eps = b'%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n%%EndComments\nshowpage\n%%EOF\n'
        with mock.patch('PIL.EpsImagePlugin.Ghostscript') as ghostscript:
            for name in ('poster.eps', 'poster.ps', 'poster.png'):
                upload = SimpleUploadedFile(name, eps, content_type='application/postscript')
                response = self.client.post(url, dict(data, poster=upload))
                self.assertIn('JPEG, PNG, WebP or GIF', str(response.context['form'].errors['poster']))
            self.assertIsNone(compress(eps, (1100, 1700)))
        ghostscript.assert_not_called()
        self.assertFalse(FilmShowing.objects.get(pk=self.film_showing.pk).poster)
        for kind in ('JPEG', 'PNG', 'WEBP', 'GIF'):
            out = io.BytesIO()
            Image.new('RGB', (20, 30), 'black').save(out, kind)
            upload = SimpleUploadedFile('poster.' + kind.lower(), out.getvalue())
            self.assertRedirects(self.client.post(url, dict(data, poster=upload)), self.film_showing.get_absolute_url())
            self.assertTrue(FilmShowing.objects.get(pk=self.film_showing.pk).poster.name.endswith('.webp'))

    def test_the_search_says_when_it_stopped_short(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        for n in range(2):
            Event2019Factory(event_name='Jaws', visibility=Visibility.PUBLIC)
        url = reverse('projection:film-showing-attach', args=[self.film_showing.pk]) + '?name=Jaws'
        self.assertNotContains(self.client.get(url), 'Only the newest')
        with mock.patch('projection.film_showings.MOST_FOUND', 2):
            self.assertContains(self.client.get(url), 'Only the newest 2 are listed')

    def test_a_film_showing_whose_poster_file_is_gone_can_still_be_edited(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        FilmShowing.objects.filter(pk=self.film_showing.pk).update(poster='films/gone.png')
        self.assertRedirects(self.client.post(reverse('projection:film-showing-edit', args=[self.film_showing.pk]),
                                              {'title': 'Die Hard', 'format': fmt('35mm').pk, 'presents': 'LNL Presents',
                                               'year': 1988}),
                             self.film_showing.get_absolute_url())
        self.assertEqual(FilmShowing.objects.get(pk=self.film_showing.pk).year, 1988)

    def test_a_search_by_day_counts_both_ends_and_ignores_a_day_that_does_not_exist(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        url = reverse('projection:film-showing-attach', args=[self.film_showing.pk])
        # 9 PM here is already the next day in UTC, which is what is stored
        start = timezone.make_aware(datetime.datetime(2027, 2, 27, 21))
        event = Event2019Factory(event_name='Jaws', visibility=Visibility.PUBLIC, datetime_start=start,
                                 datetime_end=start + timedelta(hours=2))
        for query, found in (('from=2027-02-27&to=2027-02-27', [event]), ('from=2027-02-28', []), ('to=2027-02-26', []),
                             ('from=2027-02-30&name=Jaws', [event])):
            self.assertEqual(self.client.get(url + '?' + query).context['found'], found, query)

    def test_a_night_of_a_hidden_event_is_not_named_dated_or_changed(self):
        self.grant('change_filmshowing', 'view_filmshowing')
        start = timezone.now() + timedelta(days=400)
        hidden = Event2019Factory(event_name='Secret screening', visibility=Visibility.OFFICERS, datetime_start=start,
                                  datetime_end=start + timedelta(hours=2))
        night = Night.objects.create(event=hidden, film_showing=self.film_showing)
        self.assertEqual(self.client.get(reverse('projection:night-edit', args=[night.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('projection:night-remove', args=[night.pk])).status_code, 404)
        self.assertTrue(Night.objects.filter(pk=night.pk).exists())
        listed = self.client.get(reverse('projection:film-showings')).context['film_showings'][0]
        self.assertEqual((listed.first, listed.last, listed.count), (None, None, 1))
        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        self.assertOk(self.client.get(reverse('projection:night-edit', args=[night.pk])))
        self.assertEqual(self.client.get(reverse('projection:film-showings')).context['film_showings'][0].first, start)

    def test_more_nights_take_no_more_queries(self):
        """ A reviewed night's status reads its bills, which come with the film showing's nights. """
        self.grant('view_filmshowing', 'change_filmshowing')

        def add(n):
            for number in range(n):
                event = Event2019Factory(event_name='Die Hard', kind=self.film, visibility=Visibility.PUBLIC,
                                         approved=True, reviewed=True)
                if number:
                    billed(event)
                Night.objects.create(event=event, film_showing=self.film_showing)
        url = self.film_showing.get_absolute_url()
        self.assertQueriesHold(url, add)
        page = self.client.get(url)
        self.assertContains(page, 'Awaiting payment', count=3)
        self.assertContains(page, 'To be billed', count=2)

    def test_the_list_and_the_search_for_nights_ask_no_more_for_more_rows(self):
        self.grant('view_filmshowing', 'change_filmshowing')
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))

        def add(n):
            for _ in range(n):
                film_showing = FilmShowing.objects.create(title='Jaws', format=fmt('35mm'))
                for name in ('Jaws #1', 'Jaws #2'):
                    event = Event2019Factory(event_name=name, kind=self.film, visibility=Visibility.PUBLIC, approved=True)
                    Night.objects.create(event=event, film_showing=film_showing)
                Event2019Factory(event_name='Jaws on the quad', visibility=Visibility.PUBLIC, approved=True)
        for url in (reverse('projection:film-showings'),
                    reverse('projection:film-showing-attach', args=[self.film_showing.pk]) + '?name=Jaws'):
            with self.subTest(url=url):
                self.assertQueriesHold(url, add)
        self.assertEqual(len(self.client.get(url).context['found']), 30)

    def test_the_lists_posters_are_fetched_as_they_come_near(self):
        self.grant('view_filmshowing')
        FilmShowing.objects.filter(pk=self.film_showing.pk).update(poster='films/die-hard.webp')
        self.assertContains(self.client.get(reverse('projection:film-showings')),
                            '<img class="lnl-film-showing-thumb" src="/media/films/die-hard.webp" alt="" loading="lazy" '
                            'decoding="async">', html=True)


class FilmsPageTests(TestCase):
    """The public /films/ page (Phase 2): what shows, in what order, and that it never names an event."""

    def night(self, film_showing, days, name='LNL Presents: Internal name #1', **fields):
        start = timezone.now() + timedelta(days=days)
        fields.setdefault('visibility', Visibility.PUBLIC)
        event = Event2019Factory(event_name=name, datetime_start=start, datetime_end=start + timedelta(hours=2),
                                 **fields)
        return Night.objects.create(event=event, film_showing=film_showing, mywpi_url='https://mywpi.example/%d' % event.pk)

    def test_only_advertised_films_with_public_showings_still_on(self):
        shown = FilmShowing.objects.create(title='Shown Film')
        self.night(shown, 3)
        quiet = FilmShowing.objects.create(title='Unadvertised Film', advertised=False)
        self.night(quiet, 3)
        members = FilmShowing.objects.create(title='Members Film')
        self.night(members, 3, visibility=Visibility.MEMBERS)
        off = FilmShowing.objects.create(title='Called Off Film')
        self.night(off, 3, state=State.CANCELLED)
        FilmShowing.objects.create(title='Empty Film')
        response = self.client.get(reverse('films'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Shown Film')
        self.assertContains(response, 'Check in on MyWPI')
        for title in ('Unadvertised Film', 'Members Film', 'Called Off Film', 'Empty Film', 'Internal name'):
            self.assertNotContains(response, title)

    def test_next_film_is_the_feature_and_the_rest_are_grids(self):
        for title, days in (('Next', 2), ('After', 9), ('Gone', -30)):
            self.night(FilmShowing.objects.create(title=title), days)
        page = self.client.get(reverse('films')).context
        self.assertEqual(page['feature'].film_showing.title, 'Next')
        self.assertEqual([[e.film_showing.title for e in s['entries']] for s in page['sections']], [['After'], ['Gone']])
        self.assertEqual([s['coming'] for s in page['sections']], [True, False])

    def test_every_film_has_its_presents_line(self):
        for title, presents, days in (('Next', 'LNL Presents', 2), ('After', 'SocComm and LNL present', 9),
                                      ('Gone', 'Film Club presents', -30)):
            self.night(FilmShowing.objects.create(title=title, presents=presents), days)
        response = self.client.get(reverse('films'))
        for presents in ('LNL Presents', 'SocComm and LNL present', 'Film Club presents'):
            self.assertContains(response, presents)

    def test_check_in_only_in_the_week_before_a_showing(self):
        soon = self.night(FilmShowing.objects.create(title='Soon', runtime=101, rating='PG'), 3)
        later = self.night(FilmShowing.objects.create(title='Later', runtime=102), 12)
        response = self.client.get(reverse('films'))
        self.assertContains(response, soon.mywpi_url)
        self.assertNotContains(response, later.mywpi_url)
        self.assertContains(response, '102 min')  # the grid's films carry their tags too

    def test_upcoming_soonest_first_then_past_by_term_newest_first(self):
        later, sooner = FilmShowing.objects.create(title='Later'), FilmShowing.objects.create(title='Sooner')
        old, older = FilmShowing.objects.create(title='Old'), FilmShowing.objects.create(title='Older')
        self.night(later, 10)
        self.night(sooner, 2)
        self.night(sooner, -400)  # an old run of an upcoming film isn't listed with it
        self.night(old, -20)
        self.night(older, -60)
        entries = films.on_show(films.film_showings_on_show())
        self.assertEqual([e.film_showing.title for e in entries], ['Sooner', 'Later', 'Old', 'Older'])
        self.assertEqual(len(entries[0].nights), 1)
        self.assertEqual(entries[0].heading, 'Coming up')
        self.assertNotEqual(entries[2].heading, 'Coming up')

    def test_a_past_film_with_no_term_typed_in_goes_under_the_year_it_was_shown_in_here(self):
        # 8 PM on December 31 is already the next year in UTC, which is how the time is stored
        film_showing = FilmShowing.objects.create(title='New Year Film')
        start = timezone.make_aware(datetime.datetime(2019, 12, 31, 20, 0))
        Night.objects.create(film_showing=film_showing, event=Event2019Factory(
            event_name='LNL Presents: New Year Film', visibility=Visibility.PUBLIC, datetime_start=start,
            datetime_end=start + timedelta(hours=2)))
        self.assertEqual(start.astimezone(datetime.timezone.utc).year, 2020)
        self.assertEqual([entry.heading for entry in films.on_show(films.film_showings_on_show())], ['2019'])

    def test_past_showings_have_no_check_in_link(self):
        self.night(FilmShowing.objects.create(title='Past Film'), -5)
        response = self.client.get(reverse('films'))
        self.assertContains(response, 'Past Film')
        self.assertNotContains(response, 'Check in on MyWPI')

    @override_settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False)  # a look-up only DEBUG makes
    def test_a_page_loads_only_its_own_films(self):
        """ More films than a page holds cost a visitor nothing more: only the page's showings are read. """
        def count():
            for _ in range(films.PER_PAGE + 2):
                film_showing = FilmShowing.objects.create(title='Film')
                self.night(film_showing, -30)
                self.night(film_showing, -29)
            with CaptureQueriesContext(connection) as queries:
                page = self.client.get(reverse('films')).context
            return len(queries), sum(len(entry.nights) for section in page['sections'] for entry in section['entries'])
        count()
        # how many films, this page's films, their showings, and the club's details
        self.assertEqual((count(), count()), ((4, 2 * films.PER_PAGE), (4, 2 * films.PER_PAGE)))

    @override_settings(PERMISSION_CHECK_PERMISSION_PRESENCE=False)
    def test_films_to_come_take_no_more_queries_for_their_formats(self):
        def count(more):
            for _ in range(more):
                self.night(FilmShowing.objects.create(title='Film', format=fmt('35mm')), 3)
            with CaptureQueriesContext(connection) as queries:
                self.assertContains(self.client.get(reverse('films')), '35mm')
            return len(queries)
        count(2)
        self.assertEqual((count(0), count(3)), (4, 4))

    def test_only_the_feature_poster_is_fetched_at_once(self):
        """ The feature's poster is the first thing on screen; the others wait until they come near it. """
        for title, days in (('Next', 2), ('After', 9), ('Gone', -30)):
            self.night(FilmShowing.objects.create(title=title, poster='films/%s.webp' % title.lower()), days)
        page = self.client.get(reverse('films')).content.decode()
        self.assertEqual(page.count('<img class="lnl-film-showing-poster"'), 3)
        self.assertIn('alt="Poster for Next" fetchpriority="high" decoding="async">', page)
        self.assertEqual((page.count('fetchpriority'), page.count('loading="lazy"')), (1, 2))

    def test_the_pager(self):
        for i in range(films.PER_PAGE + 1):
            self.night(FilmShowing.objects.create(title='Film %02d' % i), i + 1)
        self.assertNotContains(self.client.get(reverse('films')), 'Film %02d' % films.PER_PAGE)
        self.assertContains(self.client.get(reverse('films') + '?page=2'), 'Film %02d' % films.PER_PAGE)


class BulkFilmTests(ViewTestCase):
    """The bulk film form and the event page's film picker (Phases 3 and 4): a film for each week's run, made from the
    typed name, the events named and attached from it, placeholders for a title not known yet, name-only batches, and
    the film list's Waiting for a title section."""

    def week(self, name, day=datetime.date(2030, 1, 5), basics=None, **ticks):
        from events.tests.generators import LocationFactory
        from projection.forms import DateEntryFormSetBase
        form = DateEntryFormSetBase(data=dict({'date': day, 'name': name, 'saturday': True, 'sunday': True}, **ticks))
        self.assertTrue(form.is_valid(), form.errors)
        return form.save_objects(self.user, dict({'showing': 'lnl', 'contact': self.user,
                                                  'location': LocationFactory(name='Test Auditorium')}, **(basics or {})),
                                 ip='127.0.0.1')

    def test_any_day_of_the_week_can_be_ticked(self):
        # The week runs Monday to Sunday around its Saturday, every showing at the same time of day.
        monday, wednesday, saturday, sunday = self.week('Jaws', monday=True, wednesday=True)
        self.assertEqual([timezone.localtime(e.datetime_start).date() for e in (monday, wednesday, saturday, sunday)],
                         [datetime.date(2029, 12, 31), datetime.date(2030, 1, 2), datetime.date(2030, 1, 5),
                          datetime.date(2030, 1, 6)])
        self.assertEqual({timezone.localtime(e.datetime_start).time() for e in (monday, wednesday, saturday, sunday)},
                         {timezone.localtime(saturday.datetime_start).time()})
        from projection.forms import DateEntryFormSetBase
        self.assertTrue(all(DateEntryFormSetBase().fields[day].initial for day in ('friday', 'saturday', 'sunday')))
        self.assertFalse(DateEntryFormSetBase().fields['monday'].initial)

    def test_a_new_run_starts_from_the_last_run_of_its_title(self):
        FilmShowing.objects.create(title='Jaws', year=1975, format=fmt('35mm'), blurb='A shark.', rating='PG', runtime=124)
        run = film_showings.new_run('jaws (DCP)')
        self.assertIsNone(run.pk)
        self.assertEqual((run.title, run.format, run.year, run.blurb, run.rating, run.runtime, bool(run.poster)),
                         ('jaws', fmt('Digital Projection'), 1975, 'A shark.', 'PG', 124, False))
        new = film_showings.new_run('SocComm Films presents: Alien (1979) (35 mm)')
        self.assertEqual((new.presents, new.title, new.year, new.format),
                         ('SocComm Films presents', 'Alien', 1979, fmt('35mm')))
        with self.assertRaisesMessage(ValidationError, "Type the film's title."):
            film_showings.new_run('#2')

    def test_showing_names(self):
        self.assertEqual(film_showings.night_name(FilmShowing(title='Jaws', format=fmt('35mm')), 3), 'LNL Presents: Jaws in 35mm #3')
        self.assertEqual(film_showings.night_name(FilmShowing(title='Jaws', format=fmt('Digital Projection')), 2),
                         'LNL Presents: Jaws #2')  # digital isn't named
        self.assertEqual(film_showings.night_name(FilmShowing(title='Jaws'), 1), 'LNL Presents: Jaws #1')
        self.assertEqual(len(film_showings.night_name(FilmShowing(title='x' * 200, format=fmt('35mm')), 12)), film_showings.EVENT_NAME_MAX)
        long_presents = film_showings.night_name(FilmShowing(title='Jaws', presents='x' * 128, format=fmt('35mm')), 12)
        self.assertEqual(len(long_presents), film_showings.EVENT_NAME_MAX)
        self.assertTrue(long_presents.endswith(' in 35mm #12'), long_presents)

    def setUp(self):
        super().setUp()
        fmt('35mm')

    def test_a_films_format_is_booked_on_its_showings(self):
        made = self.week('Jaws (35mm)')
        self.assertEqual([[s.service.longname for s in e.serviceinstance_set.all()] for e in made], [['35mm'], ['35mm']])
        film_showing = made[0].night.film_showing
        made[1].serviceinstance_set.create(service=fmt('16mm'))  # one night also on 16mm, by hand
        billed(made[0])  # left as it was
        self.user.user_permissions.add(Permission.objects.get(codename='change_filmshowing'))
        self.client.post(reverse('projection:film-showing-edit', args=[film_showing.pk]),
                         {'title': 'Jaws', 'format': fmt('70mm').pk, 'presents': 'LNL Presents', 'advertised': 'on'})
        self.assertEqual([sorted(s.service.longname for s in e.serviceinstance_set.all()) for e in made],
                         [['35mm'], ['16mm', '70mm']])
        film_showing.refresh_from_db()
        quad = Event2019Factory(event_name='Jaws on the Quad')
        film_showings.attach(film_showing, [quad])
        self.assertEqual([s.service.longname for s in quad.serviceinstance_set.all()], ['70mm'])
        film_showings.attach(film_showing, [quad])  # already its showing: not booked twice
        self.assertEqual(quad.serviceinstance_set.count(), 1)

    def test_editing_a_film_renames_its_showings(self):
        made = self.week('Jaws in 35mm', friday=True)
        film_showing = made[0].night.film_showing
        BaseEvent.objects.filter(pk=made[0].pk).update(event_name='LNL Presents: Die Hard #1')  # named for another film
        billed(made[2])
        self.user.user_permissions.add(Permission.objects.get(codename='change_filmshowing'))
        details = {'title': 'Jaws 2', 'format': fmt('Digital Projection').pk, 'presents': 'LNL Presents',
                   'advertised': 'on'}
        self.assertIn('rename', self.client.get(reverse('projection:film-showing-edit', args=[film_showing.pk])).context['form'].fields)
        self.client.post(reverse('projection:film-showing-edit', args=[film_showing.pk]), dict(details, rename='on'))
        self.assertEqual([BaseEvent.objects.get(pk=e.pk).event_name for e in made],
                         ['LNL Presents: Jaws 2 #1', 'LNL Presents: Jaws 2 #2', 'LNL Presents: Jaws in 35mm #3'])
        self.assertEqual(BaseEvent.objects.get(pk=made[0].pk).group.name, 'Jaws 2')
        BaseEvent.objects.filter(pk=made[1].pk).update(event_name='Jaws, members only')
        self.client.post(reverse('projection:film-showing-edit', args=[film_showing.pk]), dict(details, title='Jaws 3'))  # unticked
        self.assertEqual(BaseEvent.objects.get(pk=made[1].pk).event_name, 'Jaws, members only')
        from projection.forms import FilmShowingForm
        self.assertNotIn('rename', FilmShowingForm().fields)  # a new film has nothing to rename

    def test_a_format_no_longer_offered_stays_until_another_is_chosen(self):
        made = self.week('Jaws in 35mm')
        film_showing = made[0].night.film_showing
        Service.objects.filter(pk=fmt('35mm').pk).update(enabled_event2019=False)
        self.user.user_permissions.add(Permission.objects.get(codename='change_filmshowing'))
        url = reverse('projection:film-showing-edit', args=[film_showing.pk])
        self.assertContains(self.client.get(url), '35mm (no longer offered)')
        for chosen, kept in (('', '35mm'), (fmt('70mm').pk, '70mm')):
            self.client.post(url, {'title': 'Jaws', 'blurb': 'A shark.', 'format': chosen, 'presents': 'LNL Presents'})
            film_showing.refresh_from_db()
            self.assertEqual((film_showing.format.longname, film_showing.blurb), (kept, 'A shark.'))
            self.assertEqual([[s.service.longname for s in e.serviceinstance_set.all()] for e in made], [[kept], [kept]])

    def test_renaming_a_film_keeps_the_series_in_its_groups_name(self):
        made = self.week('Jaws', basics={'series': 'CS Social Movie'})
        self.user.user_permissions.add(Permission.objects.get(codename='change_filmshowing'))
        self.client.post(reverse('projection:film-showing-edit', args=[made[0].night.film_showing.pk]),
                         {'title': 'Jaws 2', 'presents': 'CS Social Movie', 'rename': 'on'})
        event = BaseEvent.objects.get(pk=made[0].pk)
        self.assertEqual((event.event_name, event.group.name), ('CS Social Movie: Jaws 2 #1', 'CS Social Movie: Jaws 2'))

    def test_renaming_a_film_renames_the_rights_on_its_open_bills(self):
        from events.tests.generators import OrgFactory, ServiceFactory
        made = self.week('Jawz (1975)', friday=True, basics={
            'showing': 'client', 'billing': OrgFactory(name='Film Club'), 'gets_rights': True, 'rights_cost': 100,
            'service': ServiceFactory()})
        friday, saturday, sunday = made
        self.assertEqual([[r.name for r in e.rentals.all()] for e in made], [['Showing rights: Jawz (1975)'], [], []])
        for event, name in ((saturday, 'Showing rights: Jawz (1975)'), (sunday, 'Rights, as agreed by email')):
            event.rentals.create(name=name, cost=100, quantity=1)
        billed(saturday)
        self.user.user_permissions.add(Permission.objects.get(codename='change_filmshowing'))
        self.client.post(reverse('projection:film-showing-edit', args=[friday.night.film_showing.pk]),
                         {'title': 'Jaws', 'year': 1975, 'presents': 'LNL Presents', 'advertised': 'on', 'rename': 'on'})
        self.assertEqual([[r.name for r in e.rentals.all()] for e in made],
                         [['Showing rights: Jaws (1975)'], ['Showing rights: Jawz (1975)'], ['Rights, as agreed by email']])

    def test_a_year_typed_wrong_is_an_error_on_the_bulk_form(self):
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        from events.tests.generators import LocationFactory
        asked = {'listing': 'listed', 'showing': 'lnl', 'contact': self.user.pk, 'days': 'friday', 'time': '20:00',
                 'location': LocationFactory(show_in_wo_form=True).pk}
        for first, last, wrong in (('2027-01-08', '2207-02-07', ['date_second']),  # a row a week, so thousands of them
                                   ('0001-01-01', '0001-01-03', ['date_first', 'date_second']),
                                   ('9999-12-30', '9999-12-31', ['date_first', 'date_second']),
                                   ('2027-01-08', '2027-02-07', [])):
            page = self.client.get(reverse('projection:add-films'), dict(asked, date_first=first, date_second=last))
            self.assertEqual(page.status_code, 200)
            self.assertEqual([name for name in getattr(page.context['form'], 'errors', {}) if name], wrong)
            (self.assertContains if wrong else self.assertNotContains)(page, "This step isn't done yet.")
        self.assertNotContains(self.client.get(reverse('projection:add-films')), "This step isn't done yet.")

    def test_the_place_starts_as_the_last_batchs(self):
        from projection.forms import BulkCreateForm
        batch = self.week('Jaws')[0]
        film = EventKind.for_purpose(EventKind.Purpose.FILM)
        Event2019Factory(kind=film, datetime_start=batch.datetime_start + timedelta(days=9),
                         datetime_end=batch.datetime_start + timedelta(days=9))  # one made by hand, elsewhere
        self.assertEqual(BulkCreateForm().fields['location'].initial, batch.location_id)

    def test_the_format_is_chosen_from_the_projection_services(self):
        from projection.forms import FilmShowingForm
        fmt('35mm')
        Service.objects.create(longname='Flown Projector', category=fmt('35mm').category, base_cost=1, addtl_cost=0,
                               enabled_event2019=False)
        self.assertEqual([str(s) for s in FilmShowingForm().fields['format'].queryset],
                         ['16mm', '35mm', '70mm', 'Digital Projection'])
        self.assertEqual(film_showings.format_for('in 70 mm'), fmt('70mm'))
        self.assertEqual(film_showings.format_for('Blu-ray'), fmt('Digital Projection'))
        self.assertIsNone(film_showings.format_for('8mm'))

    def test_each_week_is_a_run_of_its_own(self):
        first = self.week('Jaws (35mm)')
        later = self.week('Jaws', day=datetime.date(2030, 1, 12), friday=True)
        self.assertEqual([e.event_name for e in first], ['LNL Presents: Jaws in 35mm #1', 'LNL Presents: Jaws in 35mm #2'])
        self.assertEqual([e.event_name for e in later], ['LNL Presents: Jaws #%d' % n for n in (1, 2, 3)])
        self.assertEqual(FilmShowing.objects.filter(title='Jaws').count(), 2)
        self.assertEqual({e.night.film_showing for e in later}, {FilmShowing.objects.order_by('-pk').first()})

    def test_a_week_without_a_title_is_an_error_only_when_typed(self):
        from projection.forms import DateEntryFormSetBase
        self.assertIn('name', DateEntryFormSetBase(data={'date': datetime.date(2030, 1, 5), 'name': '#2'}).errors)
        self.assertTrue(DateEntryFormSetBase(data={'date': datetime.date(2030, 1, 5), 'name': ''}).is_valid())

    def test_the_time_comes_from_step_one(self):
        made = self.week('Jaws', basics={'time': datetime.time(19)}, sunday=False)
        self.assertEqual(timezone.localtime(made[0].datetime_start).time(), datetime.time(19))
        self.assertEqual(made[0].datetime_end - made[0].datetime_start, datetime.timedelta(hours=3))

    def test_tbd_makes_events_without_a_film_and_attaching_renames_them(self):
        made = self.week('tbd')
        self.assertEqual([e.event_name for e in made], ['Film TBD #1', 'Film TBD #2'])
        self.assertEqual([e.event_name for e in self.week('', day=datetime.date(2030, 1, 12))],
                         ['Film TBD #1', 'Film TBD #2'])  # an empty week is a placeholder too
        self.assertFalse(Night.objects.exists())
        self.assertFalse(FilmShowing.objects.exists())
        film_showing = FilmShowing.objects.create(title='Jaws', format=fmt('35mm'))
        kept = Event2019Factory(event_name='Jaws on the Quad')
        film_showings.attach(film_showing, [made[0], kept])
        made[0].refresh_from_db()
        kept.refresh_from_db()
        self.assertEqual(made[0].event_name, 'LNL Presents: Jaws in 35mm #1')
        self.assertEqual(kept.event_name, 'Jaws on the Quad')
        for settled in (Event2019Factory(event_name='Film TBD #3', closed=True),
                        Event2019Factory(event_name='Film TBD #4', costs_billed=True)):
            name = settled.event_name
            film_showings.attach(film_showing, [settled])
            settled.refresh_from_db()
            self.assertEqual(settled.event_name, name)  # closed or billed keeps its name
            self.assertTrue(Night.objects.filter(event=settled, film_showing=film_showing).exists())

    def test_the_event_page_attaches_any_event(self):
        film_showing = FilmShowing.objects.create(title='Jaws')
        quad = Event2019Factory(event_name='Film on the Quad', visibility=Visibility.PUBLIC)
        url = reverse('projection:event-film-showing', args=[quad.pk])
        self.assertOk(self.client.get(url), 403)
        for codename in ('change_filmshowing', 'view_filmshowing'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='projection'))
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.assertOk(self.client.get(url))
        self.assertRedirects(self.client.post(url, {'film_showing': film_showing.pk}), reverse('events:detail', args=[quad.pk]))
        self.assertEqual(Night.objects.get(event=quad).film_showing, film_showing)
        self.assertContains(self.client.get(reverse('events:detail', args=[quad.pk])), 'Night of')
        hidden = Event2019Factory(event_name='Secret', visibility=Visibility.OFFICERS)
        self.assertOk(self.client.get(reverse('projection:event-film-showing', args=[hidden.pk])), 404)

    def test_the_event_page_offers_film_showings_near_it_with_their_days(self):
        for codename in ('change_filmshowing', 'view_filmshowing'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='projection'))
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        start = timezone.now() + datetime.timedelta(days=10)
        quad = Event2019Factory(event_name='Film on the Quad', visibility=Visibility.PUBLIC, datetime_start=start,
                                datetime_end=start + datetime.timedelta(hours=2))
        this_year, long_ago, new = (FilmShowing.objects.create(title='Jaws', year=1975) for _ in range(3))
        for film_showing, days in ((this_year, 3), (long_ago, -700)):
            when = start + datetime.timedelta(days=days)
            Night.objects.create(film_showing=film_showing, event=Event2019Factory(
                datetime_start=when, datetime_end=when + datetime.timedelta(hours=2)))
        url = reverse('projection:event-film-showing', args=[quad.pk])
        offered = self.client.get(url).context['form'].fields['film_showing']
        self.assertEqual(list(offered.queryset), [this_year, new])
        labels = [label for value, label in offered.choices][1:]
        self.assertTrue(labels[0].startswith('Jaws (1975) · '), labels)
        self.assertEqual(labels[1], 'Jaws (1975) · no nights yet')
        everything = self.client.get(url, {'every': 1}).context['form'].fields['film_showing'].queryset
        self.assertEqual(list(everything), [new, this_year, long_ago])
        self.assertRedirects(self.client.post(url + '?every=1', {'film_showing': long_ago.pk}),
                             reverse('events:detail', args=[quad.pk]))
        # Attached to an old one, the page still offers it
        self.assertIn(long_ago, self.client.get(url).context['form'].fields['film_showing'].queryset)

        def add(n):
            for _ in range(n):
                Night.objects.create(film_showing=FilmShowing.objects.create(title='Alien'), event=Event2019Factory(
                    datetime_start=start, datetime_end=start + datetime.timedelta(hours=2)))
        self.assertQueriesHold(url, add)

    def test_the_event_page_puts_first_the_film_with_the_next_night(self):
        self.user.user_permissions.add(Permission.objects.get(codename='change_filmshowing'),
                                       Permission.objects.get(codename='view_events'))
        now = timezone.now()

        def night(film_showing, days):
            when = now + datetime.timedelta(days=days)
            return Night.objects.create(film_showing=film_showing, event=Event2019Factory(
                visibility=Visibility.PUBLIC, datetime_start=when, datetime_end=when + datetime.timedelta(hours=2))).event
        over, running, soon, new = (FilmShowing.objects.create(title=title) for title in ('Over', 'Running', 'Soon', 'New'))
        for film_showing, days in ((over, -9), (running, -20), (running, 12), (soon, 5)):
            night(film_showing, days)
        quad = night(FilmShowing.objects.create(title='Quad'), 3)
        quad.night.delete()
        page = self.client.get(reverse('projection:event-film-showing', args=[quad.pk]))
        offered = list(page.context['form'].fields['film_showing'].queryset.exclude(title='Quad'))
        self.assertEqual(offered, [soon, running, over, new])

    def test_the_event_page_gives_only_the_days_of_nights_they_may_see(self):
        self.user.user_permissions.add(Permission.objects.get(codename='change_filmshowing'),
                                       Permission.objects.get(codename='view_events'))
        start = timezone.now() + datetime.timedelta(days=10)
        quad, hidden = (Event2019Factory(visibility=seen_by, datetime_start=start + datetime.timedelta(days=days),
                                         datetime_end=start + datetime.timedelta(days=days, hours=2))
                        for seen_by, days in ((Visibility.PUBLIC, 0), (Visibility.OFFICERS, 3)))
        film_showing = FilmShowing.objects.create(title='Jaws')
        Night.objects.create(film_showing=film_showing, event=hidden)
        url = reverse('projection:event-film-showing', args=[quad.pk])
        its_day = day(hidden.datetime_start)
        self.assertNotContains(self.client.get(url), 'Jaws')
        everything = self.client.get(url, {'every': 1})
        self.assertContains(everything, "Jaws · 1 night you can&#x27;t see")
        self.assertNotContains(everything, its_day)
        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        self.assertContains(self.client.get(url), 'Jaws · ' + its_day)

    def test_the_treasurer_hears_when_a_film_changes_a_reviewed_events_services(self):
        from django.core import mail
        film_showing = FilmShowing.objects.create(title='Jaws', format=fmt('35mm'))
        for codename in ('change_filmshowing', 'view_filmshowing'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='projection'))
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        reviewed = Event2019Factory(event_name='Film on the Quad', visibility=Visibility.PUBLIC, approved=True,
                                    reviewed=True)
        new = Event2019Factory(event_name='Film in the Hall', visibility=Visibility.PUBLIC)
        for event in (new, reviewed):
            mail.outbox = []
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse('projection:event-film-showing', args=[event.pk]),
                                 {'film_showing': film_showing.pk})
            self.assertEqual(event.serviceinstance_set.get().service, fmt('35mm'))
            told = [m for m in mail.outbox if ClubDetails().treasurer_email in m.bcc]
            self.assertEqual(len(told), 1 if event == reviewed else 0)
        self.assertIn('Reviewed event edited', told[0].subject)
        # A new format on the film's edit page tells of the reviewed night too
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('projection:film-showing-edit', args=[film_showing.pk]),
                             {'title': 'Jaws', 'format': fmt('70mm').pk, 'presents': 'LNL Presents', 'advertised': 'on'})
        self.assertEqual(reviewed.serviceinstance_set.get().service, fmt('70mm'))
        self.assertEqual(len([m for m in mail.outbox if ClubDetails().treasurer_email in m.bcc]), 1)

    def test_the_bulk_page_shows_a_weeks_film_error(self):
        from events.tests.generators import LocationFactory
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        room = LocationFactory(name='Test Auditorium', show_in_wo_form=True)
        url = ('%s?showing=lnl&contact=%d&location=%d&date_first=2030-01-01&date_second=2030-01-07&days=saturday'
               '&time=20:00&save=Continue') % (reverse('projection:add-films'), self.user.pk, room.pk)
        response = self.client.post(url, {
            'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 1, 'form-MIN_NUM_FORMS': 0, 'form-MAX_NUM_FORMS': 1000,
            'form-0-date': '2030-01-05', 'form-0-name': '#2', 'form-0-saturday': 'on'})
        self.assertContains(response, "Type the film&#x27;s title.")
        self.assertContains(response, 'Add the films')
        self.assertFalse(BaseEvent.objects.exists())

    def test_page_two_starts_with_step_ones_days(self):
        from events.tests.generators import LocationFactory
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        room = LocationFactory(name='Test Auditorium', show_in_wo_form=True)
        url = ('%s?showing=lnl&contact=%d&location=%d&date_first=2030-01-01&date_second=2030-01-07&days=tuesday'
               '&time=19:00&save=Continue') % (reverse('projection:add-films'), self.user.pk, room.pk)
        form = self.client.get(url).context['form'].forms[0]
        self.assertEqual([name for name in form.fields if name in form.days and form.initial.get(name)], ['tuesday'])

    def test_not_on_the_films_page_needs_a_name_and_films_drop_one(self):
        from events.tests.generators import LocationFactory
        from projection.forms import BulkCreateForm
        details = {'contact': str(self.user.pk), 'location': str(LocationFactory().pk), 'date_first': '2030-01-01',
                   'date_second': '2030-01-14', 'days': ['tuesday'], 'time': '19:00', 'showing': 'lnl'}
        self.assertIn('series', BulkCreateForm(data=dict(details, listing='unlisted')).errors)
        named = BulkCreateForm(data=dict(details, listing='unlisted', series='CS Social Movie'))
        self.assertEqual(named.is_valid() and named.cleaned_data['series'], 'CS Social Movie')
        with_film = BulkCreateForm(data=dict(details, listing='unlisted', series='CS Social Movie: Jaws'))
        self.assertIn('Type only the name', with_film.errors['series'][0])  # the film goes on the next page
        films_form = BulkCreateForm(data=dict(details, listing='listed', series='Left over'))
        self.assertEqual(films_form.is_valid() and films_form.cleaned_data['series'], '')
        plain = BulkCreateForm(data=details)
        self.assertEqual(plain.is_valid() and plain.cleaned_data['listing'], 'listed')  # an older link makes films

    def test_lnls_own_drop_what_only_another_organization_needs(self):
        from events.tests.generators import LocationFactory
        from projection.forms import BulkCreateForm
        org = Organization.objects.create(name='Film Club', phone='1', user_in_charge=self.user)
        details = {'contact': str(self.user.pk), 'location': str(LocationFactory().pk), 'date_first': '2030-01-01',
                   'date_second': '2030-01-14', 'days': ['saturday'], 'time': '20:00', 'showing': 'lnl',
                   'billing': str(org.pk), 'sga_funded': 'on', 'gets_rights': 'on', 'rights_cost': 'oops'}
        form = BulkCreateForm(data=details)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual([form.cleaned_data[name] for name in BulkCreateForm.FOR_ANOTHER], [None, False, False, None, None])
        made = self.week('Jaws', basics=form.cleaned_data, sunday=False)
        self.assertFalse(made[0].org.exists())
        self.assertIn('data-shown-for="showing:client"', str(form['billing']))
        self.assertIn('data-shown-for="showing:client gets_rights"', str(form['rights_cost']))
        client = BulkCreateForm(data=dict(details, night='client', gets_rights=''))
        self.assertTrue(client.is_valid(), client.errors)  # a rights estimate left behind the unticked box is dropped
        self.assertIsNone(client.cleaned_data['rights_cost'])

    def test_term_buttons_fill_the_days_of_classes(self):
        from events.models import Term
        from projection.forms import term_buttons
        today = datetime.date(2030, 11, 2)
        for term, year, start, end in (('A', 2030, (8, 22), (10, 11)), ('B', 2030, (10, 23), (12, 13)),
                                       ('C', 2031, (1, 14), (3, 4)), ('E1', 2031, (5, 20), (6, 26))):
            Term.objects.create(term=term, year=year, classes_start=datetime.date(year, *start),
                                classes_end=datetime.date(year, *end))
        html = term_buttons(today)
        self.assertIn('data-fill-dates="id_date_first id_date_second 2030-11-02 2030-12-15">B30<', html)  # from today to the last week's Sunday
        self.assertIn('2031-01-14 2031-03-09">C31<', html)
        self.assertNotIn('A30', html)  # over
        self.assertNotIn('E1-31', html)  # films run in A to D
        self.assertEqual(term_buttons(datetime.date(2040, 1, 1)), '')

    def test_page_one_and_two_say_which_kind_of_batch(self):
        from events.tests.generators import LocationFactory
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        page = self.client.get(reverse('projection:add-films'))
        self.assertContains(page, 'Not on the films page<span class="form-text')
        self.assertContains(page, 'data-shown-for="listing:unlisted"')
        room = LocationFactory(name='Test Auditorium', show_in_wo_form=True)
        url = ('%s?listing=unlisted&series=CS+Social+Movie&showing=lnl&contact=%d&location=%d&date_first=2030-01-01'
               '&date_second=2030-01-07&days=tuesday&time=19:00&save=Continue') % (
            reverse('projection:add-films'), self.user.pk, room.pk)
        page = self.client.get(url)
        self.assertContains(page, 'CS Social Movie: the weeks')
        self.assertEqual(page.context['form'].forms[0].fields['name'].label, 'Title')

    def test_a_film_showing_made_from_a_series_placeholder_takes_only_its_own_week(self):
        """Every week still waiting for a title in a series has the same name, as every Film TBD week does."""
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=['add_filmshowing', 'change_filmshowing', 'view_filmshowing', 'view_events', 'view_hidden_event']))
        cs = {'series': 'CS Social Movie'}
        first = self.week('', basics=cs)
        self.week('', day=datetime.date(2030, 1, 12), basics=cs)
        self.assertEqual({e.event_name for e in BaseEvent.objects.all()}, {'CS Social Movie: TBD'})
        page = self.client.get(reverse('projection:film-showing-new') + '?from=%d' % first[0].pk)
        self.assertEqual(page.context['form'].initial, {})
        film_showing = FilmShowing.objects.create(title='Jaws')
        page = self.client.get(reverse('projection:film-showing-attach', args=[film_showing.pk]) + '?suggest=%d' % first[0].pk)
        self.assertEqual(sorted(event.pk for event in page.context['found']), sorted(event.pk for event in first))

    def test_a_name_only_batch_makes_film_showings_not_advertised(self):
        cs = {'series': 'CS Social Movie'}
        self.assertEqual([e.event_name for e in self.week('', basics=cs, sunday=False)], ['CS Social Movie: TBD'])
        self.assertFalse(FilmShowing.objects.exists())
        week = self.week('Jaws (35mm)', day=datetime.date(2030, 1, 12), basics=cs, sunday=False)
        self.assertEqual([e.event_name for e in week], ['CS Social Movie: Jaws in 35mm'])  # one night: no number
        jaws = FilmShowing.objects.get()
        self.assertEqual((jaws.presents, jaws.advertised, jaws.format), ('CS Social Movie', False, fmt('35mm')))
        self.assertEqual(week[0].group.name, 'CS Social Movie: Jaws')
        self.assertTrue(week[0].serviceinstance_set.filter(service=fmt('35mm')).exists())

    def test_a_run_of_one_night_has_no_number_until_another_joins_it(self):
        one = self.week('', sunday=False)
        self.assertEqual([e.event_name for e in one], ['Film TBD'])
        film_showing = film_showings.fill_in(one, 'Jaws')
        self.assertEqual(BaseEvent.objects.get(pk=one[0].pk).event_name, 'LNL Presents: Jaws')
        more = self.week('', day=datetime.date(2030, 1, 12))
        film_showings.attach(film_showing, more)
        self.assertEqual([BaseEvent.objects.get(pk=e.pk).event_name for e in one + more],
                         ['LNL Presents: Jaws #1', 'LNL Presents: Jaws #2', 'LNL Presents: Jaws #3'])

    def test_a_title_too_long_to_save_is_an_error_on_the_week(self):
        """ SQLite saves it anyway. MySQL refuses, which was an error page. """
        from projection.forms import DateEntryFormSetBase
        for name, said in (('x' * 200, 'Title: '), ('x' * 130 + ' presents: Jaws', 'Presents line: ')):
            form = DateEntryFormSetBase(data={'date': datetime.date(2030, 1, 5), 'name': name, 'saturday': True})
            self.assertIn(said, str(form.errors.get('name')))

    def test_a_film_showing_started_from_a_tbd_week_takes_only_that_week(self):
        for codename in ('add_filmshowing', 'change_filmshowing', 'view_filmshowing'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='projection'))
        first, _ = self.week(''), self.week('', day=datetime.date(2030, 1, 12))
        BaseEvent.objects.update(visibility=Visibility.PUBLIC)
        page = self.client.get(reverse('projection:film-showing-new') + '?from=%d' % first[0].pk)
        self.assertFalse(page.context['form'].initial.get('title'))
        film_showing = FilmShowing.objects.create(title='Jaws')
        page = self.client.get(reverse('projection:film-showing-attach', args=[film_showing.pk]) + '?suggest=%d' % first[0].pk)
        self.assertEqual(page.context['ticked'], {event.pk for event in first})
        alone = Event2019Factory(event_name='Film TBD #1', visibility=Visibility.PUBLIC)
        Event2019Factory(event_name='Film TBD #2', visibility=Visibility.PUBLIC)
        self.assertEqual([event.pk for event in film_showings.siblings(self.user, BaseEvent.objects.get(pk=alone.pk))],
                         [alone.pk])

    def test_tbd_nights_attached_together_are_numbered_soonest_first(self):
        self.user.user_permissions.add(Permission.objects.get(codename='change_filmshowing'))
        now, film_showing = timezone.now(), FilmShowing.objects.create(title='Jaws')
        later, sooner = [Event2019Factory(event_name='Film TBD #%d' % n, visibility=Visibility.PUBLIC, datetime_end=now + timedelta(days=9),
                                          datetime_start=now + timedelta(days=days)) for n, days in ((1, 8), (2, 1))]
        self.client.post(reverse('projection:film-showing-attach', args=[film_showing.pk]), {'event': [later.pk, sooner.pk]})
        self.assertEqual(BaseEvent.objects.get(pk=sooner.pk).event_name, 'LNL Presents: Jaws #1')
        self.assertEqual(BaseEvent.objects.get(pk=later.pk).event_name, 'LNL Presents: Jaws #2')

    def test_tbd_with_a_presents_line_or_a_format_is_still_tbd(self):
        for name in ('LNL Presents: TBD', 'TBD (35mm)', 'Film TBD #2', 'Movie TBD #2'):
            self.assertEqual([e.event_name for e in self.week(name)], ['Film TBD #1', 'Film TBD #2'], name)
        self.assertFalse(FilmShowing.objects.exists())

    def test_a_number_is_never_given_twice(self):
        film_showing = FilmShowing.objects.create(title='Jaws')
        first = self.week('')
        film_showings.attach(film_showing, first)
        Night.objects.get(event=first[0]).delete()
        later = self.week('', day=datetime.date(2030, 1, 12))
        film_showings.attach(film_showing, later[:1])
        self.assertEqual(BaseEvent.objects.get(pk=later[0].pk).event_name, 'LNL Presents: Jaws #3')

    def test_nights_with_no_number_in_their_names_count_too(self):
        film_showing = FilmShowing.objects.create(title='Jaws')
        film_showings.attach(film_showing, [Event2019Factory(event_name='Jaws on DCP'), Event2019Factory(event_name='Jaws on the Quad')])
        self.assertEqual(film_showings.next_number(film_showing), 3)

    def test_the_group_and_the_rights_take_the_title_too(self):
        from events.tests.generators import OrgFactory, ServiceFactory
        client = {'showing': 'client', 'billing': OrgFactory(name='Film Club'), 'gets_rights': True, 'rights_cost': 100,
                  'service': ServiceFactory()}
        weeks = [self.week('', day=datetime.date(2030, 1, day), basics=client) for day in (5, 12)]
        renamed = weeks[1][0]
        renamed.group.name = 'Spring finale'
        renamed.group.save()
        film_showing = FilmShowing.objects.create(title='Jaws', year=1975)
        film_showings.attach(film_showing, BaseEvent.objects.filter(pk__in=[e.pk for week in weeks for e in week])
                             .order_by('datetime_start'))
        first, last = (BaseEvent.objects.get(pk=week[0].pk) for week in weeks)
        self.assertEqual((first.group.name, last.group.name), ('Jaws', 'Spring finale'))
        self.assertEqual([r.name for r in first.rentals.all()], ['Showing rights: Jaws (1975)'])
        cs = self.week('', day=datetime.date(2030, 1, 19), basics=dict(client, series='CS Social Movie'), sunday=False)
        film_showings.fill_in(cs, 'Up')
        self.assertEqual([r.name for r in cs[0].rentals.all()], ['Showing rights: Up'])

    def test_a_week_made_when_films_were_movies_is_filled_in_too(self):
        from events.tests.generators import OrgFactory, ServiceFactory
        client = {'showing': 'client', 'billing': OrgFactory(name='Film Club'), 'gets_rights': True, 'rights_cost': 100,
                  'service': ServiceFactory()}
        week = self.week('', basics=client)
        week[0].group.name = 'Movie TBD'
        week[0].group.save()
        for event in week:
            event.event_name = event.event_name.replace('Film', 'Movie')
            event.save()
            event.rentals.update(name='Showing rights: Movie TBD')
        film_showings.attach(FilmShowing.objects.create(title='Jaws'), week)
        event = BaseEvent.objects.get(pk=week[0].pk)
        self.assertEqual((event.event_name, event.group.name), ('LNL Presents: Jaws #1', 'Jaws'))
        self.assertEqual([r.name for r in event.rentals.all()], ['Showing rights: Jaws'])

    def test_fill_in_gives_each_week_its_title(self):
        jaws = FilmShowing.objects.create(title='Jaws', year=1975, blurb='A shark.')
        lnl = self.week('', day=SATURDAY)
        cs = self.week('', day=SATURDAY + timedelta(days=7), basics={'series': 'CS Social Movie'}, sunday=False)
        named = self.week('Alien', day=SATURDAY + timedelta(days=14))
        url, films_url = reverse('projection:fill-in'), reverse('projection:film-showings')
        self.assertOk(self.client.post(url), 403)
        self.user.user_permissions.add(Permission.objects.get(codename='view_filmshowing'))
        self.assertEqual(self.client.get(films_url).context['rows'], [])  # only for those who may bulk add films
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'),
                                       Permission.objects.get(codename='view_events'),
                                       Permission.objects.get(codename='view_hidden_event'))
        self.assertRedirects(self.client.get(url), films_url)
        page = self.client.get(films_url)
        self.assertContains(page, 'Waiting for a title')
        self.assertEqual([[e.pk for e in row['events']] for row in page.context['rows']],
                         [[e.pk for e in lnl], [e.pk for e in cs]])  # not the week that has its film
        self.assertEqual([row['unlisted'] for row in page.context['rows']], [False, True])
        self.assertContains(page, 'Not on the films page', count=1)  # the CS week's tag
        self.assertRedirects(self.client.post(url, {'title-%d' % lnl[0].pk: 'Jaws (DCP)', 'title-%d' % cs[0].pk: 'Up'}),
                             films_url)
        run = FilmShowing.objects.exclude(pk=jaws.pk).get(title='Jaws')
        self.assertEqual((run.format, run.year, run.blurb), (fmt('Digital Projection'), 1975, 'A shark.'))
        self.assertEqual([BaseEvent.objects.get(pk=e.pk).event_name for e in lnl + cs],
                         ['LNL Presents: Jaws #1', 'LNL Presents: Jaws #2', 'CS Social Movie: Up'])  # digital isn't named
        groups = lnl[0].group.__class__.objects
        self.assertEqual((groups.get(pk=lnl[0].group_id).name, groups.get(pk=cs[0].group_id).name),
                         ('Jaws', 'CS Social Movie: Up'))
        up = FilmShowing.objects.get(title='Up')  # a week not on the films page is a film showing, not advertised
        self.assertEqual((up.presents, up.advertised, up.nights.count()), ('CS Social Movie', False, 1))
        page = self.client.get(films_url + '?advertised=no')
        self.assertEqual([f.title for f in page.context['film_showings']], ['Up'])
        self.assertEqual(page.context['counts'], {'all': 4, 'yes': 3, 'no': 1})
        self.assertEqual(Night.objects.filter(event__in=named).count(), 2)
        self.assertNotContains(self.client.get(films_url), 'Waiting for a title')

    def test_fill_in_keeps_a_bad_title_and_leaves_the_week(self):
        lnl = self.week('', day=SATURDAY)
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'),
                                       Permission.objects.get(codename='view_filmshowing'),
                                       Permission.objects.get(codename='view_events'),
                                       Permission.objects.get(codename='view_hidden_event'))
        page = self.client.post(reverse('projection:fill-in'), {'title-%d' % lnl[0].pk: '#2'})
        self.assertTemplateUsed(page, 'film_showings/list.html')
        self.assertContains(page, "Type the film&#x27;s title.")
        self.assertFalse(FilmShowing.objects.exists())
        self.assertEqual(BaseEvent.objects.get(pk=lnl[0].pk).event_name, 'Film TBD #1')
        self.client.post(reverse('projection:fill-in'), {'title-%d' % lnl[0].pk: 'TBD in 35mm'})  # still not a title
        self.assertFalse(FilmShowing.objects.exists())

    def test_placeholders_leave_out_old_called_off_and_billed_weeks(self):
        old = self.week('', day=datetime.date(2020, 1, 4))
        for event in self.week('', day=SATURDAY):
            billed(event)
        gone = self.week('', day=datetime.date(2030, 1, 12))
        BaseEvent.objects.filter(pk__in=[e.pk for e in gone]).update(state=State.CANCELLED)
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'),
                                       Permission.objects.get(codename='view_hidden_event'))
        self.assertEqual(film_showings.placeholders(self.user), [])
        self.assertTrue(old)
