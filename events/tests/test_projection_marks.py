"""The purple bar on films, and the event list's partition switch (DESIGN.md, "The two sides"). Every film is projection
and nothing else is, whatever services an event books (docs/plans/projection-by-kind.md)."""
import json

from django.contrib.auth.models import Permission
from django.template import Context, Template
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from ..models import BaseEvent, Category, EventKind, Projection, events_with_projection, projection_filter
from .generators import clear_academic_calendar, LeadFactory, Event2019Factory, EventFactory, ServiceFactory, ServiceInstanceFactory

BAR = 'lnl-row-projection'


class ProjectionMarksTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        clear_academic_calendar(self)
        film = Category.objects.get_or_create(name='Projection', is_projection=True)[0]
        sound = Category.objects.get_or_create(name='Sound')[0]
        self.film_service = ServiceFactory.create(category=film)
        self.sound_service = ServiceFactory.create(category=sound)
        self.film = self.event('Invented Film', self.film_service, kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        # An Event that books projection, such as a film on the quad run as an event: Event Production's
        self.mixed = self.event('Invented Gala', self.film_service, self.sound_service)
        self.concert = self.event('Invented Concert', self.sound_service)
        for codename in ('view_events', 'approve_event', 'view_hidden_event', 'view_test_event'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

    @staticmethod
    def event(name, *services, **values):
        start = timezone.now() + timezone.timedelta(days=1)
        event = Event2019Factory.create(event_name=name, approved=True, datetime_start=start,
                                        datetime_end=start + timezone.timedelta(hours=2), **values)
        for service in services:
            ServiceInstanceFactory.create(event=event, service=service)
        return event

    def test_only_films_count_whatever_their_services(self):
        old = EventFactory.create(event_name='Old Film', kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        talk = EventFactory.create(event_name='Old Talk')  # a 2012 event that booked a projector
        talk.projection = Projection.objects.create(longname='Digital', base_cost=1, addtl_cost=1,
                                                    category=self.film_service.category)
        talk.save()
        ids = [self.film.pk, self.mixed.pk, self.concert.pk, old.pk, talk.pk]
        self.assertEqual(events_with_projection(ids), {self.film.pk, old.pk})
        self.assertEqual([event.has_projection for event in (self.film, self.mixed, old, talk)], [True, False, True, False])

    def test_nothing_to_ask_asks_nothing(self):
        with self.assertNumQueries(0):
            self.assertEqual(events_with_projection([]), set())

    def test_a_row_can_be_anything_about_an_event(self):
        template = Template('{% load projection_marks %}{% projection_rows rows as films %}'
                            '{% for row in rows %}[{{ row|projection_class:films }}]{% endfor %}')
        chief = LeadFactory.create(event=self.film, crew_chief=self.user)
        rows = [self.film, self.concert, {'event': self.mixed}, chief, {'event': self.film}, {'meeting': 1}]
        with self.assertNumQueries(1):
            drawn = template.render(Context({'rows': rows}))
        self.assertEqual(drawn, '[%s][][][%s][%s][]' % (BAR, BAR, BAR))

    def test_a_multibill_is_marked_when_every_event_on_it_is_a_film(self):
        from finance.models import MultiBilling
        template = Template('{% load projection_marks %}{% projection_rows rows as films %}'
                            '{% for row in rows %}[{{ row|projection_class:films }}]{% endfor %}')
        both = (self.film, self.event('Second Film', kind=self.film.kind)), (self.film, self.concert), (self.concert,), ()
        for events in both:
            MultiBilling.objects.create(date_billed=timezone.localdate(), amount=1).events.add(*events)
        rows = list(MultiBilling.objects.order_by('pk').prefetch_related('events'))
        self.assertEqual(template.render(Context({'rows': rows})), '[%s][][][]' % BAR)

    def test_the_list_marks_events_with_projection(self):
        response = self.client.get('/db/events/?status=upcoming&projection=show', follow=True)
        self.assertContains(response, 'Invented Concert')
        self.assertContains(response, BAR, count=1)
        self.assertContains(response, '(Projection)', count=1)

    def test_the_switch_uses_finances_words_and_colors(self):
        for choice, words, color in (('show', 'All', None), ('hide', 'Event Production', 'is-event'),
                                      ('only', 'Projection', 'is-projection')):
            response = self.client.get('/db/events/?status=upcoming&projection=%s' % choice, follow=True)
            self.assertContains(response, 'aria-current="true"')
            for each in ('is-event', 'is-projection'):
                (self.assertContains if each == color else self.assertNotContains)(response, 'active %s"' % each)
            self.assertContains(response, '>%s</a>' % words)

    def test_projection_shows_the_marked_events_and_event_production_drops_films(self):
        only = self.client.get('/db/events/?status=upcoming&projection=only', follow=True)
        self.assertContains(only, 'Invented Film')
        self.assertNotContains(only, 'Invented Gala')
        self.assertNotContains(only, 'Invented Concert')
        hide = self.client.get('/db/events/?status=upcoming&projection=hide', follow=True)
        self.assertNotContains(hide, 'Invented Film')
        self.assertContains(hide, 'Invented Gala')
        self.assertContains(hide, 'Invented Concert')

    def test_the_calendar_marks_each_events_side_and_keeps_to_the_one_chosen(self):
        # The feed sends both sides, whatever the switch says, and marks each event for lnl-calendar.js to keep to one
        rows = json.loads(self.client.get(reverse('cal:api-everything'), {'show': 'event,undecided', 'projection': 'only'}).content)
        sides = {row['title']: row.get('projection') for row in rows}
        self.assertEqual((sides['Invented Film'], sides['Invented Gala'], sides['Invented Concert']), (True, None, None))
        # The script's rule (kept() in lnl-calendar.js) leaves the same events as the event list's switch
        for choice, keeps in (('only', lambda side: bool(side)), ('hide', lambda side: not side)):
            chosen = projection_filter(BaseEvent.objects.filter(event_name__in=sides), choice)
            self.assertEqual({name for name, side in sides.items() if keeps(side)},
                             set(chosen.values_list('event_name', flat=True)), choice)

    def test_the_calendar_marks_them_beside_their_status(self):
        data = json.loads(self.client.get(reverse('cal:api-public')).content)
        classes = {event['title']: event['className'].split() for event in data}
        self.assertIn('cal-projection', classes['Invented Film'])
        self.assertNotIn('cal-projection', classes['Invented Concert'])
        self.assertTrue(all(any(c.startswith('cal-status-') for c in each) for each in classes.values()))
