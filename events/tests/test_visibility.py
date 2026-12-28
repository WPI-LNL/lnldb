"""Event kinds, who can see an event, and calendar notes."""
import datetime
import json
from unittest import mock

import reversion
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import (BaseEvent, CalendarNote, CrewAttendanceRecord, CrewSignup, Event2019, EventGroup, EventKind, EventSubtype,
                           Hours, LocationRole)
from events.states import State
from events.lists import needs_chief
from events.visibility import Visibility, can_view, public, visible_to
from finance.tests.util import blank_page

from .generators import (clear_academic_calendar, crew_row, LeadFactory, Event2019Factory, LocationFactory, OrgFactory, ServiceFactory,
                         ServiceInstanceFactory, UserFactory)


def kind(name):
    return EventKind.objects.get(name=name)


def bare_event(**values):
    """An event with nothing said about who sees it, as the site itself makes one."""
    now = timezone.now()
    return Event2019.objects.create(**dict(dict(
        event_name='Spring Concert', location=LocationFactory.create(), submitted_by=UserFactory.create(),
        submitted_ip='127.0.0.1', datetime_setup_complete=now, datetime_start=now, datetime_end=now), **values))


class VisibilityRuleTests(TestCase):
    """ Public and Members are for anyone who can see events; Involved and Officers need a tie or the permission. """

    def person(self, *codenames):
        user = UserFactory.create(is_superuser=False)
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        return user

    def test_each_visibility(self):
        events = {v: Event2019Factory.create(visibility=v) for v in Visibility.values}
        member, officer = self.person('view_events'), self.person('view_events', 'view_hidden_event')
        outsider = self.person()
        for visibility, event in events.items():
            listed = visibility in ('public', 'members')
            self.assertEqual(can_view(member, event), listed, visibility)
            self.assertTrue(can_view(officer, event), visibility)
            self.assertFalse(can_view(outsider, event), visibility)
        everything = BaseEvent.objects.all()
        self.assertEqual({e.visibility for e in visible_to(member, everything)}, {'public', 'members'})
        self.assertEqual({e.visibility for e in visible_to(outsider, everything)}, {'public'})
        self.assertEqual(visible_to(officer, everything).count(), 4)
        self.assertEqual([e.visibility for e in public(everything)], ['public'])

    def test_people_tied_to_a_hidden_event_still_see_it(self):
        event = Event2019Factory.create(visibility='officers', contact=self.person(), submitted_by=self.person())
        org = OrgFactory.create(user_in_charge=self.person())
        client = self.person()
        org.associated_users.add(client)
        event.org.add(org)
        chief = self.person()
        LeadFactory.create(event=event, crew_chief=chief)
        for user in (event.contact, org.user_in_charge, client, chief):
            self.assertTrue(can_view(user, event))

    def test_whoever_submitted_it_is_tied_to_it_while_a_member(self):
        event = Event2019Factory.create(visibility='officers', submitted_by=self.person())
        perms = ('events.view_events', 'events.edit_event_text', 'events.view_event_billing')
        group = Group.objects.get_or_create(name='Active')[0]
        for member in (True, False):
            (group.user_set.add if member else group.user_set.remove)(event.submitted_by)
            user = get_user_model().objects.get(pk=event.submitted_by.pk)
            self.assertEqual(can_view(user, event), member)
            self.assertEqual([user.has_perm(perm, event) for perm in perms], [member] * 3)

    def test_the_payers_people_see_the_event_they_are_asked_to_pay_for(self):
        payer, client = OrgFactory.create(), OrgFactory.create()
        helper = UserFactory.create(is_superuser=False)
        payer.associated_users.add(helper)
        payer.user_in_charge.is_superuser = False
        payer.user_in_charge.save()
        event = bare_event(visibility='officers', billing_org=payer)
        event.org.add(client)
        for person in (helper, payer.user_in_charge):
            self.assertTrue(can_view(person, event), person)
        self.assertFalse(can_view(UserFactory.create(is_superuser=False), event))

    def test_a_cancelled_event_drops_off_public_pages_only(self):
        event = Event2019Factory.create(cancelled=True)
        self.assertFalse(public(BaseEvent.objects.all()).exists())
        self.assertTrue(can_view(self.person('view_events'), event))

    def test_the_kind_permission_is_not_a_clients(self):
        """ A client's owner and the person who entered an event can't publish it or change what it is. """
        org = OrgFactory.create(user_in_charge=self.person())
        event = Event2019Factory.create(submitted_by=self.person())
        event.org.add(org)
        for user in (org.user_in_charge, event.submitted_by):
            self.assertFalse(user.has_perm('events.edit_event_visibility', event))
            self.assertFalse(user.has_perm('events.edit_event_flags', event))


class ChargeTests(TestCase):
    def test_a_crew_chief_sees_the_charges_and_leaves_them_to_officers(self):
        chief = UserFactory.create(is_superuser=False)
        for state in State.values:
            event = Event2019Factory.create(state=state)
            LeadFactory.create(event=event, crew_chief=chief)
            self.assertFalse(chief.has_perm('events.adjust_event_charges', event), state)
            self.assertTrue(chief.has_perm('events.view_event_billing', event), state)
            self.assertTrue(chief.has_perm('events.edit_event_hours', event))


class EventPageTests(ViewTestCase):
    """ What the event page keeps to some of the people who can open it. """

    def setUp(self):
        super().setUp()
        self.requester = UserFactory.create(is_superuser=False, first_name='Robin', email='robin@example.com', phone='5085550100')
        self.event = Event2019Factory.create(contact=self.requester)
        self.url = reverse('events:detail', args=[self.event.pk])

    def test_how_to_reach_the_requester_is_for_the_crew_and_whoever_sees_events(self):
        Hours.objects.create(event=self.event, user=self.user, hours=2)
        page = self.client.get(self.url)  # having worked on it opens the page
        self.assertOk(page)
        for words in ('robin@example.com', '5085550100'):
            self.assertNotContains(page, words)
        signup = CrewSignup.objects.create(event=self.event, person=self.user)
        self.assertContains(self.client.get(self.url), 'robin@example.com')
        signup.delete()
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.assertContains(self.client.get(self.url), 'robin@example.com')

        helper, payer, client = (UserFactory.create(is_superuser=False) for _ in range(3))
        crew_row(event=self.event, roles=['A1'], person=helper)
        for person, field in ((payer, 'billing_org'), (client, 'org')):
            org = OrgFactory.create()
            org.associated_users.add(person)
            if field == 'org':
                self.event.org.add(org)
            else:
                Event2019.objects.filter(pk=self.event.pk).update(billing_org=org)
        for person in (helper, payer, client, self.requester):
            self.client.force_login(person)
            self.assertContains(self.client.get(self.url), 'robin@example.com')

    def test_the_historys_comments_are_for_who_sees_internal_notes(self):
        with reversion.create_revision():
            reversion.set_user(self.requester)
            reversion.set_comment('Copied from Surprise Party')
            self.event.save()
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        page = self.client.get(self.url)
        self.assertContains(page, str(self.requester))  # who and when are for everyone
        self.assertNotContains(page, 'Surprise Party')
        self.user.user_permissions.add(Permission.objects.get(codename='event_view_sensitive'))
        self.assertContains(self.client.get(self.url), 'Surprise Party')


class ActingOnEventsTests(ViewTestCase):
    """ An officer's permissions work on the events they can see. """

    @mock.patch('pdfs.views.write_weasyprint_pdf', blank_page)  # WeasyPrint needs pango
    def test_changing_an_event_takes_seeing_it(self):
        group = EventGroup.objects.create(name='Orientation', lnl_own=True)
        event = Event2019Factory.create(event_name='Secret Show', visibility='officers', visibility_by_hand=True)
        BaseEvent.objects.filter(pk=event.pk).update(state=State.CONFIRMED, group=group)
        record = CrewAttendanceRecord.objects.create(event=event, user=UserFactory.create(), active=False, forgot=True)
        chief = crew_row(event=event, tier='chief', person=UserFactory.create())
        opened = [reverse('events:' + name, args=args) for name, args in (
            ('chiefs', [event.pk]), ('group-positions', [group.pk]), ('pull-list', [event.pk]), ('pull-list-copy', [event.pk]),
            ('services', [event.pk]), ('make-document', ['quote', event.pk]), ('group-make-document', ['quote', group.pk]),
            ('preview-document', ['quote', event.pk]), ('reprice', [event.pk]), ('fix-checkout', [record.pk]),
            ('add-bulk-crew', [event.pk]), ('files', [event.pk]), ('oneoffs', [event.pk]), ('occurrences', [event.pk]),
            ('places', [event.pk]), ('approve', [event.pk]), ('cancel', [event.pk]), ('review', [event.pk]),
            ('reopen', [event.pk]), ('not-ours', [event.pk]), ('step', [event.pk, 'happened']))]
        posted = [reverse('events:' + name, args=args) for name, args in (
            ('pull-list-add', [event.pk]), ('remind', [event.pk, chief.person_id]), ('remindall', [event.pk]),
            ('rain-plan', [event.pk]), ('remove-checkin', [record.pk]))]
        self.user.user_permissions.set(Permission.objects.filter(content_type__app_label='events').exclude(
            codename='view_hidden_event'))
        for url in opened:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        for url in posted:
            self.assertEqual(self.client.post(url).status_code, 403, url)
        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        for url in opened:
            self.assertIn(self.client.get(url).status_code, (200, 302), url)
        for url in posted:
            self.assertEqual(self.client.post(url).status_code, 302, url)


class NewEventTests(TestCase):
    """ What an event starts as, and when it opens up. """

    def test_starts_hidden_and_opens_up_by_kind(self):
        for name, visibility in (('Event', 'public'), ('Film', 'public'), ('Rental', 'members'),
                                 ('Internal', 'members'), ('Test / Joke', 'members')):
            event = bare_event(kind=kind(name))
            self.assertEqual((event.visibility, event.visibility_by_hand), ('officers', False))
            event.publish()
            self.assertEqual(event.visibility, visibility, name)

    def test_the_default_kind_is_filled_in(self):
        self.assertEqual(bare_event().kind.purpose, 'default')

    def test_a_subtype_can_have_its_own_visibility(self):
        internal = kind('Internal')
        for name, visibility in (('Setup', 'public'), ('Strike', 'public'), ('Training', 'members')):
            event = bare_event(kind=internal, subtype=EventSubtype.objects.get(kind=internal, name=name))
            event.publish()
            self.assertEqual(event.visibility, visibility, name)

    def test_one_set_by_hand_stays(self):
        event = bare_event()
        event.set_visibility('members')
        event.publish()
        self.assertEqual(event.visibility, 'members')

    def test_saving_again_changes_nothing(self):
        event = bare_event()
        event.set_visibility('officers')
        event.save()
        event = BaseEvent.objects.get(pk=event.pk)
        event.save()
        self.assertEqual(event.visibility, 'officers')


class KindBoxTests(TestCase):
    """ The boxes on a kind, where each one is read. """

    def test_giving_a_kind_a_purpose_takes_it_from_the_one_that_had_it(self):
        show = EventKind(name='Show', purpose='default')
        show.full_clean()
        show.save()
        self.assertEqual(list(EventKind.objects.filter(purpose='default')), [show])
        self.assertEqual(EventKind.for_purpose('default'), show)

    def test_a_purpose_cannot_be_left_with_no_kind(self):
        """ New event is an error page with no kind to start as. """
        for purpose in ('', 'test'):
            default = EventKind.for_purpose('default')
            default.purpose = purpose
            with self.assertRaisesMessage(ValidationError, 'it moves there from this one'):
                default.full_clean()

    def test_a_place_purpose_cannot_be_left_with_no_role(self):
        """ Calling a rain plan was an error page with no main role. """
        main = LocationRole.objects.get(purpose='main')
        main.purpose = ''
        with self.assertRaisesMessage(ValidationError, 'Give it to another location role first'):
            main.full_clean()
        LocationRole.objects.create(name='Stage', purpose='main')
        main.full_clean()

    def test_a_kind_with_no_crew_never_needs_a_chief(self):
        for name, wanted in (('Event', True), ('Rental', False)):
            instance = ServiceInstanceFactory.create(event=Event2019Factory.create(kind=kind(name)))
            self.assertEqual(needs_chief(BaseEvent.objects.all()).filter(pk=instance.event.pk).exists(), wanted)

    def test_a_kind_with_no_reports_owes_none(self):
        for name, owed in (('Event', 1), ('Film', 1), ('Internal', 0)):
            event = Event2019Factory.create(kind=kind(name))
            LeadFactory.create(event=event, crew_chief=UserFactory.create())
            self.assertEqual(event.num_crew_needing_reports, owed, name)


class KindFormTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = bare_event(state='confirmed', visibility='public')
        self.url = reverse('events:edit', args=[self.event.pk])
        self.allow('view_events', 'edit_event_text')

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def post(self, **values):
        response = self.client.post(self.url, dict({
            'event_name': 'Spring Concert', 'location': self.event.location_id, 'reference_code': '',
            'serviceinstance_set-TOTAL_FORMS': 0, 'serviceinstance_set-INITIAL_FORMS': 0}, **values))
        self.event = Event2019.objects.get(pk=self.event.pk)
        return response

    def test_ignored_without_the_permission(self):
        self.assertNotContains(self.client.get(self.url), 'id_visibility')
        self.assertEqual(self.post(visibility='members', kind=kind('Internal').pk).status_code, 302)
        self.assertEqual((self.event.visibility, self.event.kind.name), ('public', 'Event'))

    def test_choosing_one_makes_it_stay(self):
        self.allow('edit_event_visibility')
        self.post(visibility='public')
        self.assertFalse(self.event.visibility_by_hand)
        self.post(visibility='officers')
        self.assertEqual((self.event.visibility, self.event.visibility_by_hand), ('officers', True))

    def test_a_new_kind_brings_its_visibility(self):
        self.allow('edit_event_flags')
        training = EventSubtype.objects.get(name='Training')
        self.assertEqual(self.post(kind=kind('Internal').pk, subtype=training.pk).status_code, 302)
        self.assertEqual((self.event.kind.name, self.event.subtype, self.event.visibility),
                         ('Internal', training, 'members'))

    def test_a_subtype_must_be_the_kinds_own(self):
        self.allow('edit_event_flags')
        training = EventSubtype.objects.get(name='Training')
        self.assertContains(self.post(kind=kind('Film').pk, subtype=training.pk), "a sort of Film", status_code=400)

    def test_a_kind_can_need_a_subtype(self):
        """Internal needs one, so a film shown for members isn't saved as Internal. An event that already is keeps
        saving without one, and an admin can untick the box."""
        self.allow('edit_event_flags')
        self.assertTrue(kind('Internal').subtype_required)  # ticked by events 0120
        page = self.post(kind=kind('Internal').pk)
        self.assertContains(page, "Choose what sort of Internal event this is. A film shown for members is a Film.",
                            status_code=400)
        Event2019.objects.filter(pk=self.event.pk).update(kind=kind('Internal'))
        self.assertEqual(self.post(kind=kind('Internal').pk).status_code, 302)
        EventKind.objects.filter(name='Internal').update(subtype_required=False)
        Event2019.objects.filter(pk=self.event.pk).update(kind=kind('Event'))
        self.assertEqual(self.post(kind=kind('Internal').pk).status_code, 302)


class CalendarNoteTests(ViewTestCase):
    """ Notes show on calendars, to their audience, and nowhere else. """

    def setUp(self):
        super().setUp()
        clear_academic_calendar(self)
        cache.clear()
        today = timezone.localdate()
        for audience in ('public', 'members', 'officers'):
            CalendarNote.objects.create(title='%s day' % audience, start=today, end=today, audience=audience)

    def titles(self, url, **ask):
        return {row['title'] for row in json.loads(self.client.get(reverse(url), ask).content)}

    def test_audiences(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.assertEqual(self.titles('cal:api-everything', status='all'), {'public day', 'members day'})
        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        self.assertEqual(self.titles('cal:api-everything', status='all'), {'public day', 'members day', 'officers day'})
        self.client.logout()
        self.assertEqual(self.titles('cal:api-public'), {'public day'})

    def test_notes_stay_off_the_feed(self):
        feed = self.client.get(reverse('cal:feed'))
        for audience in ('public', 'members', 'officers'):
            self.assertNotContains(feed, '%s day' % audience)

    def test_the_feed_carries_what_members_see(self):
        for name, visibility in (('Maybe Gala', 'officers'), ('Club Night', 'members'), ('Open Show', 'public')):
            Event2019Factory.create(event_name=name, visibility=visibility, state=State.CONFIRMED)
        feed = self.client.get(reverse('cal:feed'))
        self.assertContains(feed, 'Open Show')
        self.assertContains(feed, 'Club Night')
        self.assertNotContains(feed, 'Maybe Gala')

    def test_copying_a_year_forward(self):
        self.user.is_superuser = True
        self.user.save()
        note = CalendarNote.objects.get(title='public day')
        data = {'action': 'copy_to_next_year', '_selected_action': [note.pk]}
        for _ in range(2):
            self.client.post(reverse('admin:events_calendarnote_changelist'), data)
        copy = CalendarNote.objects.get(title='public day', start__gt=note.start)
        self.assertEqual(copy.start - note.start, datetime.timedelta(weeks=52))


class KindAdminTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.url = reverse('admin:events_baseevent_changelist')

    def test_likely_rentals_are_listed_and_changed_by_hand(self):
        rental = Event2019Factory.create(event_name='Speaker rental', approved=True)
        Event2019Factory.create(event_name='Gala')
        page = self.client.get(self.url + '?looks_like=rental')
        self.assertContains(page, 'Speaker rental')
        self.assertNotContains(page, 'Gala')
        self.assertEqual(Event2019.objects.get(pk=rental.pk).kind.name, 'Event')

        self.client.post(self.url, {'action': 'change_kind_%d' % kind('Rental').pk, '_selected_action': [rental.pk]})
        rental = Event2019.objects.get(pk=rental.pk)
        self.assertEqual((rental.kind.name, rental.visibility), ('Rental', 'members'))

    def test_an_event_that_books_projection_may_be_a_film(self):
        film = ServiceFactory.create(category__is_projection=True)
        concert = Event2019Factory.create(event_name='Concert with a screen')
        for service in (film, ServiceFactory.create()):
            ServiceInstanceFactory.create(event=concert, service=service)
        ServiceInstanceFactory.create(event=Event2019Factory.create(event_name='Just a film'), service=film)
        ServiceInstanceFactory.create(event=Event2019Factory.create(event_name='A real film', kind=kind('Film')), service=film)
        Event2019Factory.create(event_name='No projection')
        page = self.client.get(self.url + '?looks_like=mixed')
        self.assertContains(page, 'Concert with a screen')
        self.assertContains(page, 'Just a film')
        self.assertNotContains(page, 'A real film')  # already one
        self.assertNotContains(page, 'No projection')


class ActivityTests(TestCase):
    def test_test_events_and_placeholders_dont_count(self):
        user = UserFactory.create()
        for name in ('Event', 'Internal', 'Test / Joke', 'Placeholder'):
            Hours.objects.create(event=Event2019Factory.create(kind=kind(name)), user=user, hours=1)
        counted = Hours.objects.filter(event__kind__counts_for_activity=True).values_list('event__kind__name', flat=True)
        self.assertCountEqual(counted, ['Event', 'Internal'])
