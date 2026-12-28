"""Crew wanted: what is offered, asking for one, and exec choosing."""
import datetime

from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.test import TestCase

from events import calls, copying, interest
from events.models import CallChoice, Category, CrewCall, CrewSignup, EventGroup, EventKind, Position, PositionInterest
from events.states import State

from .generators import crew_row, Event2019Factory, ServiceFactory, ServiceInstanceFactory, UserFactory
from .util import person, EventViewTestCase

DAY = datetime.timedelta(days=1)


class InterestTests(EventViewTestCase):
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

    def offered(self):
        return [(item['event'].event_name, [opening.job for opening in item['openings']])
                for item in interest.openings(self.user)]

    def test_what_is_offered(self):
        crew_row(event=self.event, roles=['A1'])
        crew_row(event=self.event, roles=['LD'], person=UserFactory.create())
        self.show('Nobody yet', 5)  # a missing crew chief isn't offered until someone posts it
        self.show('Asked for', 5, state=State.REQUESTED)
        self.show('Over', -5)
        self.show('Hidden', 5, visibility='officers', visibility_by_hand=True)
        self.show('Rental', 5, kind=EventKind.objects.get(name='Rental'))
        self.assertEqual(self.offered(), [('Gala', ['Crew chief', 'A1'])])

    def test_the_partition_switch_picks_a_side(self):
        film = self.show('Jaws', 5, kind=EventKind.for_purpose(EventKind.Purpose.FILM))
        crew_row(event=film, roles=['Projectionist'])
        self.assertEqual([item['event'].event_name for item in interest.openings(self.user)], ['Jaws', 'Gala'])
        self.assertEqual([item['event'].event_name for item in interest.openings(self.user, 'only')], ['Jaws'])
        self.assertEqual([item['event'].event_name for item in interest.openings(self.user, 'hide')], ['Gala'])
        page = self.client.get(self.page + '?projection=only')
        self.assertContains(page, 'Jaws')
        self.assertNotContains(page, 'Gala')
        self.assertRedirects(self.client.get(self.page), self.page + '?projection=only', fetch_redirect_response=False)

    def test_an_event_in_a_call_asks_for_its_chiefs_there(self):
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
        self.assertContains(self.client.get(self.page), 'Opens soon: C term')
        calls.move(call, CrewCall.OPEN)
        self.assertContains(self.client.get(self.page), '>Asked in C term<')
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)
        self.assertContains(self.client.get(self.page), '>Answer the call<')
        # Exec still finds who asked here before the call, but nobody whose account is deactivated
        PositionInterest.objects.create(position=self.lead, person=UserFactory.create())
        PositionInterest.objects.create(position=self.lead, person=UserFactory.create(is_active=False))
        self.assertNotContains(self.client.get(self.page), 'interested before the call')
        self.allow('see_crew_interest')
        self.assertContains(self.client.get(self.page), '1 interested before the call<')
        self.assertEqual(len(interest.candidates(self.lead, self.user)), 1)
        PositionInterest.objects.all().delete()
        # A department the card has nothing to tick for is still asked for here
        wanted = crew_row(event=self.event, tier='chief', departments=[lighting])
        self.assertEqual(self.offered(), [('Gala', ['Crew chief', 'Crew chief, Example two', 'A1'])])
        wanted.delete()
        # And is still a gap to post, while the call's own department isn't
        self.lead.delete()
        for category in (sound, lighting):
            ServiceInstanceFactory.create(event=self.event, service=ServiceFactory.create(category=category))
        event, = interest.mark_postings(self.user, [type(self.event).objects.get(pk=self.event.pk)])
        self.assertEqual((event.posting.to_post, event.posting.call), ([lighting], call))
        self.assertEqual([interest.may_post(event, each) for each in (sound, lighting)], [False, True])
        self.lead = interest.missing_chief(event, sound)
        # Asking here sends them to the call
        response = self.client.post(reverse('events:ask-for-position', args=[self.lead.pk]))
        self.assertRedirects(response, reverse('events:call-answer', args=[call.pk]), fetch_redirect_response=False)
        self.assertFalse(PositionInterest.objects.exists())
        # Once it closes, they are asked for here again
        calls.move(call, CrewCall.CLOSED)
        self.assertEqual(self.offered(), [('Gala', ['Crew chief, Example one', 'A1'])])

    def test_only_members_ask(self):
        """ A client can open their own event, but not Crew wanted, so they can't ask for a place on its crew. """
        client = UserFactory.create(is_superuser=False)
        mine = self.show('My show', 5, contact=client)
        self.client.force_login(client)
        self.assertEqual(self.client.get(reverse('events:detail', args=[mine.pk])).status_code, 200)
        wanted = crew_row(event=mine, tier='chief')
        self.assertEqual(self.client.post(reverse('events:ask-for-position', args=[wanted.pk])).status_code, 403)
        self.assertFalse(PositionInterest.objects.exists())

    def test_asking_and_taking_it_back(self):
        url = reverse('events:ask-for-position', args=[self.lead.pk])
        self.client.post(url, {'note': 'Did it last year'})
        self.client.post(url, {'note': 'Did it twice'})
        mine = PositionInterest.objects.get()
        self.assertEqual((mine.person, mine.note), (self.user, 'Did it twice'))
        page = self.client.get(self.page)
        self.assertContains(page, 'You&#x27;re interested')
        self.assertNotContains(page, '1 interested')  # who asked is for exec
        self.assertEqual(self.client.get(reverse('events:position-candidates', args=[self.lead.pk])).status_code, 403)
        self.client.post(url, {'withdraw': 1})
        self.assertFalse(PositionInterest.objects.exists())

    def test_a_chief_sees_and_picks_only_for_their_own_event(self):
        """Posting a position tells the chief they pick who gets it, so they see who is interested on their own event."""
        sound = Category.objects.create(name='Sound')
        mine, other = self.show('Mine', 5), self.show('Theirs', 6)
        crew_row(event=mine, tier='chief', person=self.user, departments=[sound])
        wanted, elsewhere = (crew_row(event=event, departments=[sound], roles=['A2']) for event in (mine, other))
        helper = UserFactory.create()
        for position in (wanted, elsewhere):
            PositionInterest.objects.create(position=position, person=helper)
        sees = {item['event'].event_name: item['sees'] for item in interest.openings(self.user)}
        self.assertEqual((sees['Mine'], sees['Theirs']), (True, False))
        self.assertContains(self.client.get(self.page), 'href="%s"' % reverse('events:position-candidates', args=[wanted.pk]))
        self.assertNotContains(self.client.get(self.page), 'href="%s"' % reverse('events:position-candidates', args=[elsewhere.pk]))
        url = reverse('events:position-candidates', args=[wanted.pk])
        self.assertContains(self.client.get(url), '>Assign</button>')
        self.assertRedirects(self.client.post(url, {'person': helper.pk}), self.page)
        wanted.refresh_from_db()
        self.assertEqual(wanted.person, helper)
        url = reverse('events:position-candidates', args=[elsewhere.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {'person': helper.pk}).status_code, 403)
        elsewhere.refresh_from_db()
        self.assertIsNone(elsewhere.person)

    def test_a_member_sees_nobody_elses_interest(self):
        PositionInterest.objects.create(position=self.lead, person=UserFactory.create())
        self.assertNotContains(self.client.get(self.page), '1 interested')
        url = reverse('events:position-candidates', args=[self.lead.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {'person': self.user.pk}).status_code, 403)

    def test_exec_choosing_sees_times_as_chief_that_week_and_warnings(self):
        self.allow('see_crew_interest', 'assign_positions')
        active, other = UserFactory.create(email='active@example.com', is_superuser=False), UserFactory.create()
        Group.objects.create(name='Active').user_set.add(active)
        for days in (-300, -20):
            crew_row(event=self.show('Before', days, state=State.CLOSED), tier='chief', person=active)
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

    def test_an_associate_cant_be_given_a_chiefs_row(self):
        self.allow('see_crew_interest', 'assign_positions')
        associate = UserFactory.create()
        Group.objects.get_or_create(name='Associate')[0].user_set.add(associate)
        PositionInterest.objects.create(position=self.lead, person=associate)
        url = reverse('events:position-candidates', args=[self.lead.pk])
        self.assertContains(self.client.post(url, {'person': associate.pk, 'anyway': 'on'}),
                            "can&#x27;t be a crew chief until they are active")
        self.lead.refresh_from_db()
        self.assertIsNone(self.lead.person)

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
        self.assertEqual(interest.missing_chiefs(self.event), [lighting, sound])
        self.assertEqual(self.offered(), [])  # nobody posted either
        interest.missing_chief(self.event, lighting)  # posting one leaves the other missing
        self.assertEqual(self.offered(), [('Gala', ['Crew chief, Lighting'])])
        self.assertEqual(interest.missing_chiefs(self.event), [sound])

    def test_posting_a_missing_chief(self):
        sound = Category.objects.create(name='Sound')
        self.lead.delete()
        ServiceInstanceFactory.create(event=self.event, service=ServiceFactory.create(category=sound))
        url = reverse('events:post-chief', args=[self.event.pk])
        self.assertEqual(self.client.post(url, {'department': sound.pk}).status_code, 403)  # takes assigning crew
        event, = interest.mark_postings(self.user, [self.event])
        self.assertEqual((event.posting.to_post, event.posting.posted, event.posting.may_post), ([sound], 0, False))
        self.allow('assign_positions')
        back = reverse('events:list') + '?status=needs-chief'
        self.assertRedirects(self.client.post(url, {'department': sound.pk, 'next': back}), back,
                             fetch_redirect_response=False)
        self.assertEqual(self.offered(), [('Gala', ['Crew chief, Sound'])])
        PositionInterest.objects.create(position=Position.objects.get(event=self.event), person=UserFactory.create())
        fresh = type(self.user).objects.get(pk=self.user.pk)  # Django keeps the permissions it read first
        event, = interest.mark_postings(fresh, [type(self.event).objects.get(pk=self.event.pk)])
        posting = event.posting
        self.assertEqual((posting.to_post, posting.posted, posting.asked, posting.may_post), ([], 1, 1, True))
        page = self.client.post(url, {'department': sound.pk, 'next': 'https://example.com/'})  # posted already
        self.assertRedirects(page, self.event.get_absolute_url() + '#crew', fetch_redirect_response=False)
        self.assertEqual(Position.objects.filter(event=self.event).count(), 1)
        over = self.show('Over', -5)
        self.client.post(reverse('events:post-chief', args=[over.pk]))
        self.assertFalse(over.positions.exists())

    def test_the_needs_a_chief_list_posts_and_asks_no_more_as_it_grows(self):
        sound = Category.objects.create(name='Sound')
        self.allow('assign_positions')

        def add(count):
            for n in range(count):
                event = self.show('Concert', 5)
                ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=sound))
                if n % 2:
                    interest.missing_chief(event, sound)
        page = reverse('events:list') + '?status=needs-chief'
        self.assertQueriesHold(page, add)
        self.assertContains(self.client.get(page), 'Not posted')
        self.assertContains(self.client.get(page), 'Posted · 0 interested')

    def test_the_needs_a_chief_list_asks_no_more_for_a_chief_who_may_post_only_their_own(self):
        sound, lighting = Category.objects.create(name='Sound'), Category.objects.create(name='Lighting')

        def add(count):
            for n in range(count):
                event = self.show('Concert', 5)
                ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=sound))
                if n % 2:  # chief of lighting there, so may post its sound chief; the rest only show
                    crew_row(event=event, tier='chief', person=self.user, departments=[lighting])
        page = reverse('events:list') + '?status=needs-chief'
        self.assertQueriesHold(page, add)
        self.assertContains(self.client.get(page), 'Not posted')

    def test_posted_links_to_crew_wanted_only_for_whoever_can_open_it(self):
        """Home's and the Needs a chief list's Posted tag: Crew wanted takes view_events, which assigning one event's
        crew doesn't give."""
        from django.contrib.auth.context_processors import PermWrapper
        from django.template.loader import render_to_string
        self.event.posting = interest.Posting(to_post=[], posted=1, may_post=True)
        link = 'href="%s#event-%d"' % (self.page, self.event.pk)
        drawn = render_to_string('partials/_chief_posting.html', {'event': self.event, 'perms': PermWrapper(self.user)})
        self.assertIn(link, drawn)
        self.assertIn('Posted · 0 interested', drawn)
        outsider = UserFactory.create(is_superuser=False)
        drawn = render_to_string('partials/_chief_posting.html', {'event': self.event, 'perms': PermWrapper(outsider)})
        self.assertNotIn(link, drawn)
        self.assertIn('<span class="lnl-tag lnl-tag-ok">Posted · 0 interested</span>', drawn)

    def test_a_groups_call_and_the_events_own_ask_for_their_own_departments(self):
        sound, lighting = Category.objects.create(name='Sound'), Category.objects.create(name='Lighting')
        group = EventGroup.objects.create(name='Weekend')
        type(self.event).objects.filter(pk=self.event.pk).update(group=group)
        self.event.refresh_from_db()
        whole = calls.start(UserFactory.create(), CrewCall(title='Whole weekend'))
        on_group = calls.add(whole, group=group)
        for department in (lighting, sound):
            CallChoice.objects.create(option=on_group, department=department)
        own = calls.start(UserFactory.create(), CrewCall(title='Just Gala'))
        CallChoice.objects.create(option=calls.add(own, event=self.event), department=sound)
        for call in (whole, own):
            calls.move(call, CrewCall.PUBLISHED)
        # The event's own card wins for its department; the group's asks for the rest
        self.assertEqual(interest.calls_for([self.event]), {self.event.pk: {lighting.pk: whole, sound.pk: own}})
        self.lead.delete()
        for category in (sound, lighting):
            ServiceInstanceFactory.create(event=self.event, service=ServiceFactory.create(category=category))
        event, = interest.mark_postings(self.user, [type(self.event).objects.get(pk=self.event.pk)])
        self.assertEqual(event.posting.to_post, [])
        self.assertEqual([interest.may_post(event, each) for each in (sound, lighting)], [False, False])
        # A chief row posted for lighting links to the group's call
        crew_row(event=self.event, tier='chief', departments=[lighting])
        self.assertEqual([(o.job, o.call) for o in interest.openings(self.user)[0]['openings']], [('Crew chief', whole)])

    def test_posting_positions_from_the_event(self):
        sound = Category.objects.create(name='Sound')
        url = reverse('events:post-position', args=[self.event.pk])
        self.assertEqual(self.client.get(url).status_code, 403)  # takes assigning crew, as Edit crew does
        crew_row(event=self.event, tier='chief', person=self.user)  # an event's own crew chief may
        form = self.client.get(url)
        self.assertContains(form, '>Crew</option>')
        self.assertNotContains(form, 'Assigned crew')
        self.client.post(url, {'tier': 'assigned', 'department': sound.pk, 'role': 'Camera op', 'count': 2})
        self.assertEqual(self.offered(), [('Gala', ['Crew chief', 'Camera op (Sound)', 'Camera op (Sound)'])])
        page = self.client.post(url, {'tier': 'assigned', 'department': sound.pk, 'count': 11})
        self.assertContains(page, 'less than or equal to 10')
        over = self.show('Over', -5)
        crew_row(event=over, tier='chief', person=self.user)
        self.client.post(reverse('events:post-position', args=[over.pk]),
                         {'tier': 'assigned', 'department': sound.pk, 'count': 1})
        self.assertFalse(over.positions.filter(person__isnull=True).exists())

    def test_posting_for_stagehands_is_optional_and_comes_down_when_enough_signed_up(self):
        url = reverse('events:post-stagehands', args=[self.event.pk])
        self.assertEqual(self.client.post(url, {'wants_stagehands': 'on'}).status_code, 403)
        self.allow('assign_positions')
        type(self.event).objects.filter(pk=self.event.pk).update(state=State.ACCEPTED)
        self.client.post(url, {'wants_stagehands': 'on'})
        self.assertFalse(type(self.event).objects.get(pk=self.event.pk).wants_stagehands)  # only once confirmed
        type(self.event).objects.filter(pk=self.event.pk).update(state=State.CONFIRMED)
        self.assertFalse(interest.stagehands_wanted(self.user))  # nothing posted, and sign-ups are open anyway
        self.assertContains(self.client.post(url, {'wants_stagehands': 'on', 'stagehands_wanted': 0}),
                            'Leave it empty for any number')
        self.assertContains(self.client.get(url), 'value="Post"')
        self.client.post(url, {'wants_stagehands': 'on', 'stagehands_wanted': 2})
        self.assertContains(self.client.get(url), 'value="Save changes"')
        self.assertContains(self.client.get(url), 'Edit stagehands post')
        page = self.client.get(self.page)
        self.assertContains(page, 'Stagehands wanted')
        self.assertContains(page, '0 of 2 wanted')
        CrewSignup.objects.create(event=self.event, person=self.user)
        found, = interest.stagehands_wanted(self.user)
        self.assertEqual((found.signed, found.mine), (1, 1))
        gone = CrewSignup.objects.create(event=self.event, person=UserFactory.create(is_active=False))
        self.assertTrue(interest.stagehands_wanted(self.user))  # a deactivated account counts nowhere
        gone.delete()
        CrewSignup.objects.create(event=self.event, person=UserFactory.create())
        self.assertFalse(interest.stagehands_wanted(self.user))  # enough signed up
        self.client.post(url, {'wants_stagehands': 'on', 'stagehands_wanted': ''})
        self.assertTrue(interest.stagehands_wanted(self.user))  # any number
        type(self.event.kind).objects.filter(pk=self.event.kind_id).update(checkin_allowed=False)
        self.assertFalse(interest.stagehands_wanted(self.user))  # its kind takes no sign-ups now
        type(self.event.kind).objects.filter(pk=self.event.kind_id).update(checkin_allowed=True)
        self.client.post(url, {})
        self.assertFalse(interest.stagehands_wanted(self.user))  # taken down

    def test_the_posted_tag_links_to_crew_wanted_only_for_whoever_opens_it(self):
        type(self.event).objects.filter(pk=self.event.pk).update(wants_stagehands=True)
        crew_wanted = 'href="%s"' % self.page
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), crew_wanted)
        # The requester sees their event's Crew tab, but Crew wanted is for members (events.view_events)
        self.user.user_permissions.clear()
        type(self.event).objects.filter(pk=self.event.pk).update(contact=self.user)
        self.assertEqual(self.client.get(self.page).status_code, 403)
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Posted')
        self.assertNotContains(page, crew_wanted)

    def test_nothing_to_post_once_it_is_over_or_not_confirmed(self):
        self.lead.delete()
        sound = Category.objects.create(name='Sound')
        ServiceInstanceFactory.create(event=self.event, service=ServiceFactory.create(category=sound))
        posting = lambda: interest.mark_postings(self.user, [type(self.event).objects.get(pk=self.event.pk)])[0].posting
        self.assertEqual(posting().to_post, [sound])
        type(self.event).objects.filter(pk=self.event.pk).update(state=State.ACCEPTED)
        self.assertEqual(posting().to_post, [])
        type(self.event).objects.filter(pk=self.event.pk).update(
            state=State.CONFIRMED, datetime_start=timezone.now() - DAY, datetime_end=timezone.now() - DAY / 2)
        self.assertEqual(posting().to_post, [])

    def test_a_copy_is_posted_for_stagehands_only_with_its_crew(self):
        type(self.event).objects.filter(pk=self.event.pk).update(wants_stagehands=True, stagehands_wanted=3)
        event = type(self.event).objects.get(pk=self.event.pk)
        with_crew = copying.copy_event(event, 7, copying.What(), self.user)
        without = copying.copy_event(event, 14, copying.What(positions=''), self.user)
        self.assertEqual((with_crew.wants_stagehands, with_crew.stagehands_wanted), (True, 3))
        self.assertEqual((without.wants_stagehands, without.stagehands_wanted), (False, None))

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

    def test_a_chief_for_each_booked_department_no_chief_covers(self):
        sound, lighting = Category.objects.create(name='Sound'), Category.objects.create(name='Lighting')
        event = self.show('Concert', 5)
        for category in (sound, lighting):
            ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=category))
        crew_row(event=event, tier='chief', person=UserFactory.create(), departments=[lighting])
        self.assertEqual(interest.missing_chiefs(event), [sound])
        self.assertNotIn('Concert', [name for name, _ in self.offered()])

    def test_more_events_take_no_more_queries(self):
        sound, lighting = Category.objects.create(name='Sound'), Category.objects.create(name='Lighting')

        def add(count):
            for _ in range(count):
                booked, bare = self.show('Concert', 5), self.show('Talk', 5)  # with nothing booked, any department
                for category in (sound, lighting):
                    ServiceInstanceFactory.create(event=booked, service=ServiceFactory.create(category=category))
                crew_row(event=booked, tier='chief', person=UserFactory.create(), departments=[lighting])
                crew_row(event=booked, tier='chief', departments=[sound])
                crew_row(event=bare, person=UserFactory.create(), departments=[sound])
                crew_row(event=bare, roles=['A2'], departments=[sound])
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


class ThatWeekTests(TestCase):
    def test_next_monday_at_midnight_is_next_week(self):
        """An event whose times aren't known starts at midnight of its day."""
        def on(day, **values):
            start = timezone.make_aware(datetime.datetime(2031, 4, day))
            return Event2019Factory.create(datetime_start=start, datetime_end=start + DAY / 2, approved=True, **values)

        chooser, asking = UserFactory.create(), person()
        wanted = Position.objects.create(event=on(9), role='Rigger')
        wanted.interests.create(person=asking)
        for day in (7, 13, 14):  # Monday, Sunday, the Monday after
            crew_row(person=asking, event=on(day, event_name='Crew on %d' % day))
            CrewSignup.objects.create(person=asking, event=on(day, event_name='Coming on %d' % day))
        row, = interest.candidates(wanted, chooser)
        self.assertEqual([other.event.event_name for other in row['week']], ['Crew on 7', 'Crew on 13'])
        self.assertEqual(sorted(signup.event.event_name for signup in row['coming']), ['Coming on 13', 'Coming on 7'])
