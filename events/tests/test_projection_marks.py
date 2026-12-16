"""The purple bar on events with projection, and the event list's partition switch (DESIGN.md, "The two sides")."""
import json

from django.contrib.auth.models import Permission
from django.template import Context, Template
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from ..models import Category, Projection, events_with_projection
from .generators import clear_academic_calendar, LeadFactory, Event2019Factory, EventFactory, ServiceFactory, ServiceInstanceFactory

BAR = 'lnl-row-projection'


class ProjectionMarksTests(ViewTestCase):
    def setUp(self):
        super(ProjectionMarksTests, self).setUp()
        clear_academic_calendar()
        film = Category.objects.get_or_create(name='Projection', is_projection=True)[0]
        sound = Category.objects.get_or_create(name='Sound')[0]
        self.film_service = ServiceFactory.create(category=film)
        self.sound_service = ServiceFactory.create(category=sound)
        self.film = self.event('Invented Film', self.film_service)
        self.mixed = self.event('Invented Gala', self.film_service, self.sound_service)
        self.concert = self.event('Invented Concert', self.sound_service)
        for codename in ('view_events', 'approve_event', 'view_hidden_event', 'view_test_event'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

    @staticmethod
    def event(name, *services):
        start = timezone.now() + timezone.timedelta(days=1)
        event = Event2019Factory.create(event_name=name, approved=True, datetime_start=start,
                                        datetime_end=start + timezone.timedelta(hours=2))
        for service in services:
            ServiceInstanceFactory.create(event=event, service=service)
        return event

    def test_any_projection_service_counts(self):
        old = EventFactory.create(event_name='Old Film')
        old.projection = Projection.objects.create(longname='Digital', base_cost=1, addtl_cost=1,
                                                   category=self.film_service.category)
        old.save()
        ids = [self.film.pk, self.mixed.pk, self.concert.pk, old.pk]
        self.assertEqual(events_with_projection(ids), {self.film.pk, self.mixed.pk, old.pk})

    def test_nothing_to_ask_asks_nothing(self):
        with self.assertNumQueries(0):
            self.assertEqual(events_with_projection([]), set())

    def test_a_row_can_be_anything_about_an_event(self):
        template = Template('{% load projection_marks %}{% projection_rows rows as films %}'
                            '{% for row in rows %}[{{ row|projection_class:films }}]{% endfor %}')
        chief = LeadFactory.create(event=self.film, crew_chief=self.user)
        rows = [self.film, self.concert, {'event': self.mixed}, chief, {'meeting': 1}]
        with self.assertNumQueries(1):
            drawn = template.render(Context({'rows': rows}))
        self.assertEqual(drawn, '[%s][][%s][%s][]' % (BAR, BAR, BAR))

    def test_the_list_marks_events_with_projection(self):
        response = self.client.get('/db/events/?status=upcoming&projection=show', follow=True)
        self.assertContains(response, 'Invented Concert')
        self.assertContains(response, BAR, count=2)
        self.assertContains(response, '(Projection)', count=2)

    def test_the_switch_uses_finances_words_and_colours(self):
        for choice, words, colour in (('show', 'All', None), ('hide', 'Event Production', 'is-event'),
                                      ('only', 'Projection', 'is-projection')):
            response = self.client.get('/db/events/?status=upcoming&projection=%s' % choice, follow=True)
            self.assertContains(response, 'aria-current="true"')
            for each in ('is-event', 'is-projection'):
                (self.assertContains if each == colour else self.assertNotContains)(response, 'active %s"' % each)
            self.assertContains(response, '>%s</a>' % words)

    def test_projection_shows_the_marked_events_and_event_production_drops_films(self):
        only = self.client.get('/db/events/?status=upcoming&projection=only', follow=True)
        self.assertContains(only, 'Invented Film')
        self.assertContains(only, 'Invented Gala')
        self.assertNotContains(only, 'Invented Concert')
        hide = self.client.get('/db/events/?status=upcoming&projection=hide', follow=True)
        self.assertNotContains(hide, 'Invented Film')
        self.assertContains(hide, 'Invented Gala')
        self.assertContains(hide, 'Invented Concert')

    def test_the_calendar_page_keeps_to_the_side_chosen(self):
        def titles(choice):
            return {row['title'] for row in json.loads(self.client.get(
                reverse('cal:api-everything'), {'show': 'event,undecided', 'projection': choice}).content)}
        self.assertTrue({'Invented Film', 'Invented Gala'} <= titles('only'))
        self.assertNotIn('Invented Concert', titles('only'))
        self.assertTrue({'Invented Gala', 'Invented Concert'} <= titles('hide'))
        self.assertNotIn('Invented Film', titles('hide'))
        self.assertTrue({'Invented Film', 'Invented Gala', 'Invented Concert'} <= titles('show'))

    def test_the_calendar_marks_them_beside_their_status(self):
        data = json.loads(self.client.get(reverse('cal:api-public')).content)
        classes = {event['title']: event['className'].split() for event in data}
        self.assertIn('cal-projection', classes['Invented Film'])
        self.assertNotIn('cal-projection', classes['Invented Concert'])
        self.assertTrue(all(any(c.startswith('cal-status-') for c in each) for each in classes.values()))
