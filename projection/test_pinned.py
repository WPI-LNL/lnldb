"""What the projection pages answer where their code was reshaped to read more easily: the PIT request forms, the
license marks on the two lists of projectionists, the two steps of the bulk film form, the event an address names,
and saving the titles of the weeks waiting for one.
Every test here passed on the code as it was before, and has to keep passing."""
import datetime
from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import BaseEvent, EventKind
from events.tests.generators import Event2019Factory, LocationFactory, UserFactory
from events.visibility import Visibility
from projection import film_showings
from projection.models import FilmShowing, PITLevel, PitRequest, Projectionist


class Pinned(ViewTestCase):
    def grant(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))


class PitFormTests(Pinned):
    def setUp(self):
        super().setUp()
        self.level = PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)
        self.asked = PitRequest.objects.create(projectionist=Projectionist.objects.create(user=self.user),
                                               level=self.level)

    def places(self, page, *words):
        text = page.content.decode()
        return [text.index(word) for word in words]

    def test_asking_and_changing_have_a_level_a_time_and_their_button(self):
        self.grant('view_pits')
        for url, button in ((reverse('projection:pit-request'), 'value="Request PIT"'),
                            (reverse('projection:edit-request', args=[self.asked.pk]), 'value="Save changes"')):
            page = self.client.get(url)
            self.assertContains(page, button, count=1)
            self.assertNotContains(page, 'approved')
            # The page's own form and the menu's sign-out: the PIT form writes none
            self.assertContains(page, '<form method="post" action="" class="lnl-form-page">', count=1)
            self.assertContains(page, '<form', count=2)
            found = self.places(page, 'level"', 'scheduled_for_0"', button)
            self.assertEqual(found, sorted(found))

    def test_the_head_projectionists_form_also_approves_and_says_save_changes(self):
        self.grant('view_pits', 'edit_pits')
        page = self.client.get(reverse('projection:manage-request', args=[self.asked.pk]))
        self.assertContains(page, 'value="Save changes"', count=1)
        self.assertNotContains(page, 'Request PIT')
        self.assertContains(page, 'Approves the request and schedules the PIT.')
        self.assertEqual(page.context['title'], 'Review PIT request')  # one approved already is edited
        PitRequest.objects.filter(pk=self.asked.pk).update(approved=True)
        self.assertEqual(self.client.get(reverse('projection:manage-request', args=[self.asked.pk])).context['title'],
                         'Edit PIT request')
        found = self.places(page, 'name="main-level"', 'name="main-scheduled_for_0"', 'name="main-approved"',
                            'value="Save changes"')
        self.assertEqual(found, sorted(found))

    def test_the_form_to_add_a_projectionist_posts_to_its_own_page(self):
        self.grant('view_pits', 'edit_pits')
        page = self.client.get(reverse('projection:new'))
        self.assertContains(page, '<form  method="post" >', count=1)  # no action, so it posts to where it is
        self.assertContains(page, 'value="Add projectionist"')


class LicenseMarkTests(Pinned):
    def setUp(self):
        super().setUp()
        self.grant('view_pits')
        today = timezone.localdate()
        level = PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)
        self.people = {}
        for name, expiry in (('Lapsed', today - datetime.timedelta(days=1)), ('Soon', today + datetime.timedelta(days=30)),
                             ('Fine', today + datetime.timedelta(days=31)), ('None', None)):
            person = Projectionist.objects.create(user=UserFactory(first_name=name, last_name='Invented'),
                                                  license_expiry=expiry)
            person.grant(level, today)
            self.people[name] = person

    def test_a_license_is_expired_from_the_day_after_its_last_and_expiring_for_thirty_days_before(self):
        self.assertEqual({name: (person.expired, person.expiring) for name, person in self.people.items()},
                         {'Lapsed': (True, False), 'Soon': (False, True), 'Fine': (False, False),
                          'None': (None, None)})

    def test_a_license_goes_by_the_day_where_lnl_is(self):
        # 11:30 PM on June 1 in Worcester, already June 2 in UTC: a license whose last day is June 1 is still good
        late = datetime.datetime(2031, 6, 2, 3, 30, tzinfo=datetime.timezone.utc)
        self.assertEqual(timezone.localtime(late).date(), datetime.date(2031, 6, 1))
        person = Projectionist(license_expiry=datetime.date(2031, 6, 1))
        with mock.patch('django.utils.timezone.now', return_value=late):
            self.assertEqual((person.expired, person.expiring), (False, True))
        with mock.patch('django.utils.timezone.now', return_value=late + datetime.timedelta(hours=1)):
            self.assertEqual((person.expired, person.expiring), (True, False))

    def test_both_lists_color_a_row_once_and_leave_the_rest_plain(self):
        for name in ('projection:list', 'projection:grid'):
            page = self.client.get(reverse(name))
            self.assertContains(page, '<tr class="table-danger">', count=1)
            self.assertContains(page, '<tr class="table-warning">', count=1)
            self.assertContains(page, '<tr>', count=3)  # the headings, and the two with nothing to say
            self.assertContains(page, 'Expired</span>', count=1)
            self.assertContains(page, 'Expiring soon</span>', count=1)

    def test_someone_retired_has_a_plain_row_on_the_simple_list(self):
        for person in self.people.values():
            person.user.groups.add(Group.objects.get_or_create(name='Alumni')[0])
        page = self.client.get(reverse('projection:list'))
        self.assertNotContains(page, 'table-danger')
        self.assertNotContains(page, 'table-warning')
        self.assertContains(page, '<tr>', count=5)

    def test_a_page_starts_with_its_doctype(self):
        for name in ('projection:list', 'projection:grid'):
            self.assertTrue(self.client.get(reverse(name)).content.lstrip().startswith(b'<!DOCTYPE html>'))


class BulkFilmStepsTests(Pinned):
    def setUp(self):
        super().setUp()
        self.grant('add_bulk_events', 'view_events')
        self.url = reverse('projection:add-films')
        self.step_two = '%s?showing=lnl&contact=%d&location=%d&time=20:00&days=saturday&date_first=2031-01-04' \
                        '&date_second=2031-01-18' % (self.url, self.user.pk, LocationFactory().pk)

    def weeks(self, *names, **more):
        data = {'form-TOTAL_FORMS': len(names), 'form-INITIAL_FORMS': len(names), 'form-MIN_NUM_FORMS': 0,
                'form-MAX_NUM_FORMS': 1000}
        for n, name in enumerate(names):
            data.update({'form-%d-date' % n: datetime.date(2031, 1, 4) + datetime.timedelta(weeks=n),
                         'form-%d-name' % n: name, 'form-%d-saturday' % n: 'on'})
        data.update(more)
        return data

    def test_step_one_shows_no_errors_until_it_is_sent(self):
        page = self.client.get(self.url)
        self.assertFalse(page.context['form'].is_bound)
        self.assertEqual(page.context['msg'], 'Bulk add films')
        self.assertNotContains(page, 'is-invalid')
        again = self.client.get(self.url, {'showing': 'lnl'})
        self.assertTrue(again.context['form'].is_bound)
        self.assertEqual(again.context['msg'], 'Bulk add films')
        self.assertIn('contact', again.context['form'].errors)

    def test_step_one_starts_at_the_film_kinds_usual_time(self):
        self.assertEqual(self.client.get(self.url).context['form'].fields['time'].initial, datetime.time(20))
        EventKind.objects.filter(purpose=EventKind.Purpose.FILM).update(default_start=datetime.time(19, 30))
        self.assertEqual(self.client.get(self.url).context['form'].fields['time'].initial, datetime.time(19, 30))

    def test_step_two_lists_the_weeks_with_no_errors_until_it_is_sent(self):
        for page in (self.client.get(self.step_two), self.client.post(self.step_two)):  # nothing sent is not a save
            weeks = page.context['form']
            self.assertFalse(weeks.is_bound)
            self.assertEqual([str(form.initial['date']) for form in weeks.forms],
                             ['2031-01-04', '2031-01-11', '2031-01-18'])
            self.assertEqual(page.context['msg'], 'Bulk add films: the weeks')
            self.assertNotContains(page, 'is-invalid')
        self.assertFalse(BaseEvent.objects.exists())

    def test_saving_makes_the_weeks_kept_and_goes_on_to_what_it_made(self):
        done = self.client.post(self.step_two, self.weeks('Invented One', 'Invented Two', '', **{'form-1-DELETE': 'on'}))
        self.assertRedirects(done, self.url + '?made=1')
        made = list(BaseEvent.objects.order_by('datetime_start').values_list('event_name', flat=True))
        self.assertEqual(made, ['LNL Presents: Invented One', 'Film TBD'])
        self.assertEqual(sorted(self.client.session['films_added']),
                         sorted(BaseEvent.objects.values_list('pk', flat=True)))
        self.assertEqual([event.event_name for event in self.client.get(done.url).context['result']], made)
        self.assertEqual(list(FilmShowing.objects.values_list('title', flat=True)), ['Invented One'])

    def test_a_week_that_can_not_be_saved_shows_the_weeks_again_and_makes_nothing(self):
        page = self.client.post(self.step_two, self.weeks('Invented One', 'x' * 200, ''))
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.context['form'].is_bound)
        self.assertEqual([bool(form.errors) for form in page.context['form'].forms], [False, True, False])
        self.assertFalse(BaseEvent.objects.exists())


class EventNamedTests(Pinned):
    def setUp(self):
        super().setUp()
        self.grant('add_filmshowing', 'change_filmshowing', 'view_filmshowing')
        self.film_showing = FilmShowing.objects.create(title='Invented')
        self.seen = Event2019Factory(event_name='Invented Night #1')
        self.other = Event2019Factory(event_name='Invented Night #2')
        self.hidden = Event2019Factory(event_name='Closed Night #1', visibility=Visibility.OFFICERS)

    def test_a_new_film_showing_starts_from_an_event_only_if_it_can_be_seen(self):
        new = reverse('projection:film-showing-new')
        page = self.client.get(new, {'from': self.seen.pk})
        self.assertEqual((page.context['msg'], page.context['back_label'], page.context['form'].initial['title']),
                         ('Add film showing', 'Invented Night #1', 'Invented Night'))
        for nothing in ({'from': self.hidden.pk}, {'from': ''}, {}):
            page = self.client.get(new, nothing)
            self.assertEqual((page.context['msg'], page.context['back_label'], page.context['form'].initial),
                             ('Add film showing', 'Film showings', {}))

    def test_attach_suggests_a_runs_nights_only_from_an_event_that_can_be_seen(self):
        attach = reverse('projection:film-showing-attach', args=[self.film_showing.pk])
        page = self.client.get(attach, {'suggest': self.seen.pk})
        self.assertEqual((page.context['ticked'], page.context['found'], page.context['searched']),
                         ({self.seen.pk, self.other.pk}, [self.seen, self.other], True))
        for nothing in ({'suggest': self.hidden.pk}, {'suggest': ''}, {}):
            page = self.client.get(attach, nothing)
            self.assertEqual((page.context['ticked'], page.context['found'], page.context['searched']),
                             (set(), [], False))


class FillInTests(Pinned):
    def test_opening_the_save_address_saves_nothing_and_goes_to_the_list(self):
        self.grant('add_bulk_events', 'view_filmshowing', 'view_events')
        week = Event2019Factory(event_name='Film TBD', datetime_start=timezone.now() + datetime.timedelta(days=9),
                                datetime_end=timezone.now() + datetime.timedelta(days=9, hours=3))
        url = reverse('projection:fill-in')
        self.assertRedirects(self.client.get(url, {'title-%d' % week.pk: 'Invented'}), reverse('projection:film-showings'))
        self.assertRedirects(self.client.post(url), reverse('projection:film-showings'))
        self.assertFalse(FilmShowing.objects.exists())
        self.assertRedirects(self.client.post(url, {'title-%d' % week.pk: 'Invented'}),
                             reverse('projection:film-showings'))
        self.assertEqual(FilmShowing.objects.get().title, 'Invented')

    def test_a_title_that_can_not_be_saved_comes_back_with_its_error_and_counts_as_nothing(self):
        self.grant('add_bulk_events', 'view_filmshowing', 'view_events')
        week = Event2019Factory(event_name='Film TBD', datetime_start=timezone.now() + datetime.timedelta(days=9),
                                datetime_end=timezone.now() + datetime.timedelta(days=9, hours=3))
        page = self.client.post(reverse('projection:fill-in'), {'title-%d' % week.pk: 'x' * 400})
        self.assertEqual(page.status_code, 200)
        self.assertEqual([(row['key'], bool(row['error']), row['value']) for row in page.context['rows']],
                         [(week.pk, True, 'x' * 400)])
        self.assertEqual([str(message) for message in page.context['messages']], [])
        self.assertFalse(FilmShowing.objects.exists())

    def test_attaching_counts_only_the_nights_it_adds_or_moves(self):
        film, other = FilmShowing.objects.create(title='Invented'), FilmShowing.objects.create(title='Another')
        first, second = (Event2019Factory(event_name='Invented Night #%d' % number) for number in (1, 2))
        self.assertEqual(film_showings.attach(film, [first]), 1)
        self.assertEqual(film_showings.attach(film, [first, second]), 1)  # the first is a night of it already
        self.assertEqual(film_showings.attach(film, [first, second]), 0)
        self.assertEqual(film_showings.attach(other, [second]), 1)  # moved from the first film
        self.assertEqual(sorted(film.nights.values_list('event', flat=True)), [first.pk])
