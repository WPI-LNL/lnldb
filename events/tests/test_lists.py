"""The event lists (``events/lists.py``): what each holds, its links, sorting, and how much it asks the database."""
import datetime
from unittest import mock

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.navigation import EVENT_VIEWS
from data.tests.util import ViewTestCase
from events.lists import LISTS, events_url, needs_chief
from events.models import BaseEvent, Category, EventKind, Sound
from events.states import State
from events.views.list import between, paginate_helper

from .generators import (clear_academic_calendar, crew_row, Event2019Factory, EventFactory, LeadFactory, OrgFactory,
                         ServiceFactory, ServiceInstanceFactory, UserFactory)

DAY = datetime.timedelta(days=1)


class ListTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        clear_academic_calendar(self)
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'approve_event', 'review_event', 'view_hidden_event')))
        now = timezone.now()
        for state in State:
            past = state in (State.HAPPENED, State.REVIEWED, State.CLOSED)
            self.make(state.label, state, now - 5 * DAY if past else now + 5 * DAY)
        self.make('Old request', State.REQUESTED, now - 800 * DAY)
        self.make('Late confirmed', State.CONFIRMED, now - 3 * DAY)
        not_ours = EventKind.for_purpose(EventKind.Purpose.NOT_OURS)
        self.make('Not ours', State.REQUESTED, now + 4 * DAY, kind=not_ours)
        self.make('Not ours, over', State.REQUESTED, now - 4 * DAY, kind=not_ours)
        self.make('Costs owed', State.REVIEWED, now - 6 * DAY, costs_billed=True)

    def make(self, name, state, start, **values):
        return Event2019Factory.create(event_name=name, state=state, datetime_start=start, visibility='members',
                                       datetime_end=start + datetime.timedelta(hours=2), **values)

    def listed(self, status, **params):
        page = self.client.get(reverse('events:list'), dict(params, status=status))
        return {event.event_name for event in page.context['events']}

    def test_what_each_holds(self):
        wanted = {
            'upcoming': {'Expected', 'Requested', 'Accepted', 'Confirmed', 'Not ours'},
            'needs-chief': {'Confirmed'},
            'expected': {'Expected'},
            'requested': {'Requested'},
            'accepted': {'Accepted'},
            'confirmed': {'Confirmed', 'Late confirmed'},
            'open': {'Confirmed', 'Late confirmed', 'Happened', 'Reviewed'},
            'pending-review': {'Happened', 'Late confirmed'},
            'closed': {'Closed'},
            'called-off': {'Canceled', 'Declined', 'Costs owed'},
            'never-settled': {'Old request'},
        }
        for status, names in wanted.items():
            with self.subTest(status):
                self.assertEqual(self.listed(status), names)
        self.assertEqual(len(self.listed('all')), 14)

    def test_every_list_has_a_link_asking_for_the_same_permission(self):
        self.assertEqual({view.query['status']: view.perm for view in EVENT_VIEWS},
                         {status: which.perm for status, which in LISTS.items()})

    def test_bills_are_offered_only_to_whoever_may_see_them(self):
        page = reverse('events:list')
        self.assertNotContains(self.client.get(page), 'eventselect')
        self.user.user_permissions.add(Permission.objects.get(codename='view_event_billing'))
        self.assertContains(self.client.get(page), 'Get bills')

    def test_dates_that_make_no_sense(self):
        for address, ask in ((reverse('cal:api-everything'), {}), (reverse('cal:api-public'), {})):
            for start in ('yesterday', '1' * 40, '2026-13-45', ''):
                self.assertEqual(self.client.get(address, dict(ask, start=start, end=start)).status_code, 200,
                                 (address, ask, start))
        self.assertEqual(self.client.get(reverse('events:list'), {'status': 'all', 'from': '2026-02-31'}).status_code, 200)

    def test_the_last_day_counts(self):
        event = self.make('That night', State.CONFIRMED, timezone.make_aware(datetime.datetime(2020, 5, 1, 19)))
        self.assertEqual(list(between(type(event).objects.all(), '2020-05-01', '2020-05-01')), [event])
        # Also a show that runs past midnight, which is that day's
        event.datetime_end = timezone.make_aware(datetime.datetime(2020, 5, 2, 2))
        event.save()
        self.assertEqual(list(between(type(event).objects.all(), '2020-05-01', '2020-05-01')), [event])
        self.assertFalse(between(type(event).objects.all(), '2020-05-02', '2020-05-02').exists())


class EmptyCellTests(ViewTestCase):
    def test_no_lnl_contact_is_a_dash(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        Event2019Factory.create(event_name='Show', state='confirmed', lnl_contact=None)
        page = self.client.get(reverse('events:list'), {'status': 'upcoming'})
        self.assertContains(page, 'Show')
        self.assertNotRegex(page.content.decode(), r'>\s*None\s*<')


class ClientColumnTests(ViewTestCase):
    def test_two_clients_have_a_comma_between(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        Event2019Factory.create(state='confirmed').org.add(OrgFactory.create(name='Band'), OrgFactory.create(name='Drama'))
        self.assertRegex(self.client.get(reverse('events:list'), {'status': 'upcoming'}).content.decode(),
                         r'Band,\s+Drama\s+</td>')


class SortTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def names(self, sort):
        page = self.client.get(reverse('events:list'), {'status': 'upcoming', 'sort': sort})
        return [event.event_name for event in page.context['events']]

    def test_by_client_lists_every_event_once(self):
        for name, clients in (('Both', ('Drama', 'Band')), ('Choir night', ('Choir',)), ('Nobody', ())):
            Event2019Factory.create(event_name=name, state='confirmed').org.add(
                *(OrgFactory.create(name=client) for client in clients))
        self.assertEqual([name for name in self.names('org') if name != 'Nobody'], ['Both', 'Choir night'])
        self.assertEqual(sorted(self.names('-org')), ['Both', 'Choir night', 'Nobody'])

    def test_only_by_a_column_that_offers_it(self):
        Event2019Factory.create(event_name='Show', state='confirmed')
        with mock.patch('events.models.Event2019.cost_total', new_callable=mock.PropertyMock) as price:
            self.names('cost_total')
        price.assert_not_called()


class QueryTests(ViewTestCase):
    """More events take no more queries, 2012 ones, which keep their services on themselves, included."""

    def add(self, count):
        for _ in range(count):
            start = timezone.now() - 3 * DAY
            for factory in (EventFactory, Event2019Factory):
                event = factory.create(state=State.HAPPENED, datetime_start=start, datetime_end=start + DAY / 8)
                event.org.add(self.client_of_all)
                LeadFactory.create(event=event, crew_chief=UserFactory.create(), departments=[self.sound])
                if factory is EventFactory:
                    event.sound = Sound.objects.create(longname='S1', base_cost=1, addtl_cost=1, category=self.sound)
                    event.save()
                    event.otherservices.add(ServiceFactory.create(category=self.sound))
                else:
                    ServiceInstanceFactory.create(event=event, service=ServiceFactory.create(category=self.sound))

    def setUp(self):
        super().setUp()
        self.sound, self.client_of_all = Category.objects.create(name='Sound'), OrgFactory.create()

    def test_a_list_and_its_missing_reports(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'review_event')))
        self.assertQueriesHold(events_url('pending-review', sort='num_crew_needing_reports'), self.add)

    def test_a_clients_page_for_one_of_its_people(self):
        self.client_of_all.associated_users.add(self.user)
        self.assertQueriesHold(reverse('orgs:detail', args=[self.client_of_all.pk]), self.add)


class HelperTests(TestCase):
    def test_sorting_newest_first_is_done_by_the_database(self):
        page = paginate_helper(BaseEvent.objects.all(), 1, '-datetime_start')
        self.assertNotIsInstance(page.paginator.object_list, list)  # a list means every event was loaded to sort them
        self.assertIsInstance(paginate_helper(BaseEvent.objects.all(), 1, 'num_crew_needing_reports').paginator.object_list, list)

    def test_needs_chief_counts_wanted_crew_chiefs(self):
        event = Event2019Factory.create(state=State.CONFIRMED)
        everything = type(event).objects.all()
        self.assertEqual(needs_chief(everything).count(), 1)
        crew_row(event=event, tier='chief', person=event.submitted_by)
        self.assertEqual(needs_chief(everything).count(), 0)
        crew_row(event=event, tier='chief')
        self.assertEqual(needs_chief(everything).count(), 1)
