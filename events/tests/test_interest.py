"""Crew wanted: what is offered, asking for one, and exec choosing."""
import datetime

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import interest
from events.models import Category, CrewSignup, EventKind, Position, PositionInterest
from events.states import State

from .generators import crew_row, Event2019Factory, ServiceFactory, ServiceInstanceFactory, UserFactory

DAY = datetime.timedelta(days=1)


class InterestTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.event = self.show('Gala', 10)
        self.lead = crew_row(event=self.event, tier='chief')
        self.page = reverse('events:open-positions')

    def show(self, name, days, **values):
        start = timezone.now() + days * DAY
        return Event2019Factory.create(**dict(dict(
            event_name=name, state=State.CONFIRMED, datetime_start=start, datetime_end=start + DAY / 8), **values))

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def offered(self):
        return [(item['event'].event_name, [opening.job for opening in item['openings']])
                for item in interest.openings(self.user)]

    def test_what_is_offered(self):
        crew_row(event=self.event, roles=['A1'])
        crew_row(event=self.event, roles=['LD'], person=UserFactory.create())
        self.show('Nobody yet', 5)  # a missing crew chief counts as open
        self.show('Asked for', 5, state=State.REQUESTED)
        self.show('Over', -5)
        self.show('Hidden', 5, visibility='officers', visibility_by_hand=True)
        self.show('Rental', 5, kind=EventKind.objects.get(name='Rental'))
        self.assertEqual(self.offered(), [('Nobody yet', ['Crew chief']), ('Gala', ['Crew chief', 'A1'])])

    def test_an_event_in_a_call_asks_for_its_chiefs_there(self):
        from events import calls
        from events.models import CallChoice, CrewCall
        sound, lighting = [Category.objects.create(name=name) for name in ('Example one', 'Example two')]
        crew_row(event=self.event, roles=['A1'])
        call = calls.start(UserFactory.create(), CrewCall(title='C term'))
        CallChoice.objects.create(option=calls.add(call, event=self.event), department=sound)
        self.assertEqual(self.offered(), [('Gala', ['Crew chief', 'A1'])])  # a draft changes nothing
        calls.move(call, CrewCall.PUBLISHED)
        openings = interest.openings(self.user)[0]['openings']
        self.assertEqual([(o.job, o.call) for o in openings], [('Crew chief', call), ('A1', None)])
        # In two calls, the one that closes by a time comes before one closed by hand
        sooner = calls.start(UserFactory.create(), CrewCall(title='One-off', closes=timezone.now() + datetime.timedelta(days=1)))
        CallChoice.objects.create(option=calls.add(sooner, event=self.event), department=sound)
        calls.move(sooner, CrewCall.PUBLISHED)
        self.assertEqual(interest.calls_for([self.event]), {self.event.pk: {sound.pk: sooner}})
        sooner.delete()
        # The button says answer only when the call is open and this person may
        self.assertContains(self.client.get(self.page), 'Asked in C term, which opens soon')
        calls.move(call, CrewCall.OPEN)
        self.assertContains(self.client.get(self.page), '>Asked in C term<')
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)
        self.assertContains(self.client.get(self.page), '>Answer in C term<')
        # Exec still finds who asked here before the call, but nobody whose account is deactivated
        PositionInterest.objects.create(position=self.lead, person=UserFactory.create())
        PositionInterest.objects.create(position=self.lead, person=UserFactory.create(is_active=False))
        self.assertNotContains(self.client.get(self.page), 'asked here before')
        self.allow('see_crew_interest')
        self.assertContains(self.client.get(self.page), '1 asked here before (Crew chief)')
        self.assertEqual(len(interest.candidates(self.lead, self.user)), 1)
        PositionInterest.objects.all().delete()
        # A department the card has nothing to tick for is still asked for here, and on Home
        wanted = crew_row(event=self.event, tier='chief', departments=[lighting])
        self.assertEqual(self.offered(), [('Gala', ['Crew chief', 'Crew chief, Example two', 'A1'])])
        self.assertEqual([o.job for o in interest.openings(self.user, rows_only=True)[0]['openings']],
                         ['Crew chief, Example two', 'A1'])
        wanted.delete()
        # Asking here sends them to the call
        response = self.client.post(reverse('events:ask-for-position', args=[self.lead.pk]))
        self.assertRedirects(response, reverse('events:call-answer', args=[call.pk]), fetch_redirect_response=False)
        self.assertFalse(PositionInterest.objects.exists())
        # Once it closes, they are asked for here again
        calls.move(call, CrewCall.CLOSED)
        self.assertEqual(self.offered(), [('Gala', ['Crew chief', 'A1'])])

    def test_only_members_ask(self):
        """ A client can open their own event, but not Crew wanted, so they can't ask for a place on its crew. """
        client = UserFactory.create(is_superuser=False)
        mine = self.show('My show', 5, contact=client)
        self.client.force_login(client)
        self.assertEqual(self.client.get(reverse('events:detail', args=[mine.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse('events:ask-to-chief', args=[mine.pk])).status_code, 403)
        self.assertFalse(mine.positions.exists())

    def test_asking_and_taking_it_back(self):
        url = reverse('events:ask-for-position', args=[self.lead.pk])
        self.client.post(url, {'note': 'Did it last year'})
        self.client.post(url, {'note': 'Did it twice'})
        mine = PositionInterest.objects.get()
        self.assertEqual((mine.person, mine.note), (self.user, 'Did it twice'))
        page = self.client.get(self.page)
        self.assertContains(page, 'You asked for this')
        self.assertNotContains(page, '1 interested')  # who asked is for exec
        self.assertEqual(self.client.get(reverse('events:position-candidates', args=[self.lead.pk])).status_code, 403)
        self.client.post(url, {'withdraw': 1})
        self.assertFalse(PositionInterest.objects.exists())

    def test_asking_to_chief_an_event_with_no_positions(self):
        event = self.show('Nobody yet', 5)
        url = reverse('events:ask-to-chief', args=[event.pk])
        for someone in (self.user, UserFactory.create()):
            self.client.force_login(someone)
            self.client.post(url, {})
        self.assertEqual([(position.is_chief, position.interests.count()) for position in event.positions.all()],
                         [(True, 2)])

    def test_choosing(self):
        self.allow('see_crew_interest', 'assign_positions')
        active, other = UserFactory.create(email='active@example.com', is_superuser=False), UserFactory.create()
        Group.objects.create(name='Active').user_set.add(active)
        for days in (-300, -20):
            crew_row(event=self.show('Before', days, state=State.CLOSED), tier='chief',
                                    person=active)
        same_week = self.event.datetime_start
        busy = self.show('Other show', 0, datetime_start=same_week, datetime_end=same_week + DAY / 8)
        crew_row(event=busy, roles=['A1'], person=active)
        for someone in (active, other):
            PositionInterest.objects.create(position=self.lead, person=someone)
        first, second = interest.candidates(self.lead, self.user)
        self.assertEqual((first['person'], first['times'], first['warning']), (active, 2, ''))
        self.assertEqual([str(position.event) for position in first['week']], ['Other show'])
        self.assertIn("aren't usually a crew chief", second['warning'])

        self.assertContains(self.client.get(self.page), '2 interested')
        url = reverse('events:position-candidates', args=[self.lead.pk])
        self.assertContains(self.client.get(url), 'Other show')
        self.assertNotContains(self.client.get(url), 'anyway')
        self.assertContains(self.client.post(url, {'person': other.pk}), 'name="anyway"')  # a warning, with a tick
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.person)
        with transaction.atomic():
            self.assertRedirects(self.client.post(url, {'person': other.pk, 'anyway': 'on'}), self.page)
            self.lead.refresh_from_db()
            self.assertEqual(self.lead.person, other)
            transaction.set_rollback(True)
        self.lead.refresh_from_db()
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(url, {'person': active.pk}), self.page)
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.person, active)
        self.assertFalse(PositionInterest.objects.exists())
        self.assertEqual([message.to for message in mail.outbox], [['active@example.com']])
        self.assertContains(self.client.post(reverse('events:ask-for-position', args=[self.lead.pk]), follow=True),
                            'just been filled')

    def test_someone_on_the_crew_already_is_told_too(self):
        self.allow('see_crew_interest', 'assign_positions')
        lighting, sound = (Category.objects.create(name=name) for name in ('Lighting', 'Sound'))
        self.lead.areas.create(category=sound)
        helper = UserFactory.create(email='helper@example.com', is_superuser=False)
        Group.objects.create(name='Active').user_set.add(helper)
        crew_row(event=self.event, departments=[lighting], person=helper)
        PositionInterest.objects.create(position=self.lead, person=helper)
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('events:position-candidates', args=[self.lead.pk]), {'person': helper.pk})
        self.assertEqual([(message.to, message.subject) for message in mail.outbox],
                         [(['helper@example.com'], 'Crew chief, Sound for Gala')])

    def test_what_they_signed_up_for_that_week(self):
        """ Not the event being filled, nor one that was called off. """
        helper, start = UserFactory.create(), self.event.datetime_start
        for event in (self.event, *(self.show(name, 0, state=state, datetime_start=start, datetime_end=start + DAY / 8)
                                    for name, state in (('Off', State.CANCELLED), ('On', State.CONFIRMED)))):
            CrewSignup.objects.create(event=event, person=helper)
        PositionInterest.objects.create(position=self.lead, person=helper)
        candidate, = interest.candidates(self.lead, UserFactory.create())
        self.assertEqual([signup.event.event_name for signup in candidate['coming']], ['On'])

    def test_every_booked_department_with_no_chief_is_offered(self):
        lighting, sound = (Category.objects.create(name=name, order=order) for order, name in enumerate(('Lighting', 'Sound')))
        self.lead.delete()
        for category in (lighting, sound):
            ServiceInstanceFactory.create(event=self.event, service=ServiceFactory.create(category=category))
        self.assertEqual(self.offered(), [('Gala', ['Crew chief, Lighting', 'Crew chief, Sound'])])
        interest.missing_chief(self.event, lighting)  # someone asked for one, which leaves the other to ask for
        self.assertCountEqual(self.offered()[0][1], ['Crew chief, Lighting', 'Crew chief, Sound'])
        self.assertEqual(interest.missing_chiefs(self.event), [sound])

    def test_a_wanted_row_stays_until_the_strike_is_over(self):
        now = timezone.now()
        event = self.show('Strike to come', 0, datetime_start=now - DAY, datetime_end=now - DAY / 2)
        position = crew_row(event=event, tier='chief')
        self.assertFalse(interest.is_open(position))
        event.occurrences.create(name='Strike', start=now + DAY / 8, end=now + DAY / 4)
        self.assertTrue(interest.is_open(position))
        self.assertIn('Strike to come', [name for name, _ in self.offered()])

    def test_choosing_names_only_the_events_someone_can_see(self):
        self.allow('see_crew_interest')
        helper, start = UserFactory.create(), self.event.datetime_start
        secret, other = (self.show(name, 0, visibility='officers', datetime_start=start, datetime_end=start + DAY / 8)
                         for name in ('Secret Show', 'Secret Party'))
        crew_row(event=secret, roles=['A1'], person=helper)
        CrewSignup.objects.create(event=other, person=helper)
        hidden = crew_row(event=secret, tier='chief')
        for position in (self.lead, hidden):
            PositionInterest.objects.create(position=position, person=helper)
        url = reverse('events:position-candidates', args=[self.lead.pk])
        self.assertNotContains(self.client.get(url), 'Secret')
        url_hidden = reverse('events:position-candidates', args=[hidden.pk])
        self.assertEqual(self.client.get(url_hidden).status_code, 403)
        self.allow('view_hidden_event')
        self.assertContains(self.client.get(url), 'Secret Show')
        self.assertContains(self.client.get(url), 'Secret Party')
        self.assertOk(self.client.get(url_hidden))

    def test_seeing_is_not_assigning(self):
        self.allow('see_crew_interest')
        PositionInterest.objects.create(position=self.lead, person=self.user)
        url = reverse('events:position-candidates', args=[self.lead.pk])
        self.assertNotContains(self.client.get(url), '>Assign</button>')
        self.assertEqual(self.client.post(url, {'person': self.user.pk}).status_code, 403)

    def test_nobody_can_make_a_position_on_an_event_that_wants_none(self):
        rental = EventKind.objects.get(name='Rental')
        events = [self.show('Closed', 5, state=State.CLOSED), self.show('Off', 5, state=State.CANCELLED),
                  self.show('Over', -5), self.show('Rental', 5, kind=rental)]
        for event in events:
            page = self.client.post(reverse('events:ask-to-chief', args=[event.pk]), {}, follow=True)
            self.assertContains(page, 'looking for a crew chief')
            self.assertFalse(event.positions.exists(), event)
        wanted = self.show('Nobody yet', 5)
        self.client.post(reverse('events:ask-to-chief', args=[wanted.pk]), {'withdraw': 1})
        self.assertFalse(wanted.positions.exists())

    def test_a_chief_for_each_booked_department_no_chief_covers(self):
        from events.models import Category
        from .generators import ServiceFactory, ServiceInstanceFactory
        sound, lighting = Category.objects.create(name='Sound'), Category.objects.create(name='Lighting')
        event = self.show('Concert', 5)
        for category in (sound, lighting):
            ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=category))
        crew_row(event=event, tier='chief', person=UserFactory.create(), departments=[lighting])
        self.assertIn(('Concert', ['Crew chief, Sound']), self.offered())
        url = reverse('events:ask-to-chief', args=[event.pk])
        self.client.post(url, {'department': lighting.pk})  # covered already
        self.assertEqual(event.positions.filter(person__isnull=True).count(), 0)
        self.client.post(url, {'department': sound.pk})
        wanted = event.positions.get(person__isnull=True)
        self.assertEqual((wanted.is_chief, wanted.departments, wanted.interests.count()), (True, 'Sound', 1))

    def test_more_events_take_no_more_queries(self):
        from events.models import Category
        from .generators import ServiceFactory, ServiceInstanceFactory
        sound, lighting = Category.objects.create(name='Sound'), Category.objects.create(name='Lighting')

        def add(count):
            for _ in range(count):
                booked, bare = self.show('Concert', 5), self.show('Talk', 5)  # with nothing booked, any department
                for category in (sound, lighting):
                    ServiceInstanceFactory.create(event=booked, service=ServiceFactory.create(category=category))
                crew_row(event=booked, tier='chief', person=UserFactory.create(), departments=[lighting])
                crew_row(event=bare, person=UserFactory.create(), departments=[sound])
        self.assertQueriesHold(self.page, add)

    def test_giving_a_wanted_row_to_someone_already_on_the_crew(self):
        engineer = UserFactory.create()
        own = crew_row(event=self.event, roles=['A2'], person=engineer)
        wanted = crew_row(event=self.event, roles=['A1'])
        self.assertEqual(interest.assign(wanted, engineer), own)
        own.refresh_from_db()
        self.assertEqual((own.tier, own.role), ('assigned', 'A2'))  # same department: theirs keeps its own role
        self.assertFalse(Position.objects.filter(pk=wanted.pk).exists())
        self.assertEqual(interest.assign(self.lead, engineer).tier, 'chief')
