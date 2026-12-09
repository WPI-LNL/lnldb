"""
Home ("my work", events/home.py): each person sees only what they can act on.
"""
from datetime import timedelta

from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.utils import timezone

from events import home
from events.models import CCReport, Hours
from events.tests.generators import CCInstanceFactory, Event2019Factory, UserFactory


def _member(*perms):
    user = UserFactory.create(password='x', is_superuser=False)
    user.groups.add(Group.objects.get_or_create(name='Active')[0])
    for codename in perms:
        user.user_permissions.add(Permission.objects.filter(codename=codename).first())
    return type(user).objects.get(pk=user.pk)   # drop cached permissions


def _keys(user):
    return [s.key for s in home.build(user)]


class HomeTests(TestCase):
    def setUp(self):
        self.now = timezone.now()

    def test_new_member_sees_only_their_empty_next_events(self):
        user = _member()
        sections = home.build(user)
        self.assertEqual([s.key for s in sections], ['next'])
        self.assertEqual(sections[0].rows, [])
        self.assertTrue(sections[0].empty)

    def test_client_sees_no_member_sections(self):
        client = UserFactory.create(password='x', is_superuser=False)
        self.assertEqual(_keys(client), [])

    def test_next_events_shows_chief_and_crew_roles(self):
        user = _member()
        chiefed = Event2019Factory(event_name='Chiefed', approved=True)
        CCInstanceFactory(event=chiefed, crew_chief=user)
        crewed = Event2019Factory(event_name='Crewed', approved=True,
                                  datetime_start=self.now + timedelta(days=2),
                                  datetime_end=self.now + timedelta(days=2, hours=3))
        Hours.objects.create(event=crewed, user=user)
        Event2019Factory(event_name='Cancelled', approved=True, cancelled=True)
        rows = [s for s in home.build(user) if s.key == 'next'][0].rows
        self.assertEqual([(r['event'].event_name, r['role']) for r in rows], [('Chiefed', 'Crew chief'), ('Crewed', 'Crew')])

    def test_report_owed_until_written(self):
        user = _member()
        event = Event2019Factory(event_name='Done', approved=True,
                                 datetime_start=self.now - timedelta(days=2),
                                 datetime_end=self.now - timedelta(days=2) + timedelta(hours=3))
        CCInstanceFactory(event=event, crew_chief=user)
        Hours.objects.create(event=event, user=user, hours=3)
        owed = [s for s in home.build(user) if s.key == 'owed'][0].rows
        self.assertEqual([(r['event'].event_name, r['report'], r['hours']) for r in owed], [('Done', True, False)])
        CCReport.objects.create(event=event, crew_chief=user, report='Everything went to plan tonight.')
        self.assertNotIn('owed', _keys(user))

    def test_nothing_owed_once_the_report_window_has_passed(self):
        user = _member()
        event = Event2019Factory(approved=True, datetime_start=self.now - timedelta(days=200),
                                 datetime_end=self.now - timedelta(days=200) + timedelta(hours=3))
        CCInstanceFactory(event=event, crew_chief=user)
        self.assertNotIn('owed', _keys(user))

    def test_approvers_see_waiting_events_soonest_first(self):
        user = _member('approve_event')
        later = Event2019Factory(event_name='Later', datetime_start=self.now + timedelta(days=9),
                                 datetime_end=self.now + timedelta(days=9, hours=2))
        sooner = Event2019Factory(event_name='Sooner', datetime_start=self.now + timedelta(days=1),
                                  datetime_end=self.now + timedelta(days=1, hours=2))
        Event2019Factory(event_name='Approved', approved=True)
        section = [s for s in home.build(user) if s.key == 'approve'][0]
        self.assertEqual([e.event_name for e in section.rows], ['Sooner', 'Later'])
        self.assertEqual((later.pk, sooner.pk), (later.pk, sooner.pk))

    def test_crew_without_permissions_see_no_tallies(self):
        self.assertNotIn('money', _keys(_member()))

    def test_billing_reviewer_sees_their_tally(self):
        user = _member('review_event')
        Event2019Factory(approved=True, datetime_start=self.now - timedelta(days=3),
                         datetime_end=self.now - timedelta(days=3) + timedelta(hours=2))
        money = [s for s in home.build(user) if s.key == 'money'][0]
        self.assertEqual(money.counts[0][:2], ('Waiting for billing review', 1))

    def test_home_page_renders(self):
        user = _member('approve_event', 'can_chief_event', 'view_events', 'review_event')
        self.client.force_login(user)
        user.onboarded = True
        user.save()
        response = self.client.get('/db/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Your next events')
        self.assertContains(response, 'Waiting for approval')
