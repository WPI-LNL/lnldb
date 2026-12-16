"""The event lists (``events/lists.py``): what each holds, and that its calendar holds the same."""
import datetime
import json

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.navigation import EVENT_VIEWS
from data.tests.util import ViewTestCase
from events.lists import LISTS, needs_chief
from events.models import BaseEvent, EventKind
from events.states import State
from events.views.list import between, paginate_helper

from .generators import clear_academic_calendar, crew_row, Event2019Factory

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

    def on_calendar(self, status):
        rows = json.loads(self.client.get(reverse('cal:api-everything'), {'status': status}).content)
        return {row['title'].replace('Cancelled: ', '') for row in rows}

    def test_what_each_holds(self):
        wanted = {
            'upcoming': {'Expected', 'Requested', 'Accepted', 'Confirmed', 'Declined', 'Cancelled', 'Not ours'},
            'needs-chief': {'Confirmed'},
            'expected': {'Expected'},
            'requested': {'Requested'},
            'accepted': {'Accepted'},
            'confirmed': {'Confirmed', 'Late confirmed'},
            'open': {'Confirmed', 'Late confirmed', 'Happened', 'Reviewed'},
            'pending-review': {'Happened', 'Late confirmed'},
            'closed': {'Closed'},
            'called-off': {'Cancelled', 'Declined'},
            'never-settled': {'Old request'},
        }
        for status, names in wanted.items():
            with self.subTest(status):
                self.assertEqual(self.listed(status), names)
        self.assertEqual(len(self.listed('all')), 14)

    def test_a_calendar_holds_what_its_list_does(self):
        for status in LISTS:
            with self.subTest(status):
                calendar, listed = self.on_calendar(status), self.listed(status)
                # A list that opens on a few dates has a calendar with them all.
                self.assertEqual(calendar, listed) if LISTS[status].back is None else self.assertLessEqual(listed, calendar)

    def test_every_list_has_a_link_asking_for_the_same_permission(self):
        self.assertEqual({view.query['status']: view.perm for view in EVENT_VIEWS},
                         {status: which.perm for status, which in LISTS.items()})

    def test_a_calendar_asks_for_its_lists_permission(self):
        self.user.user_permissions.clear()
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        for status, which in LISTS.items():
            wanted = 200 if which.perm == 'events.view_events' else 403
            self.assertEqual(self.client.get(reverse('cal:api-everything'), {'status': status}).status_code, wanted, status)
        self.assertEqual(self.client.get(reverse('cal:api-everything'), {'status': 'nonsense'}).status_code, 404)

    def test_dates_that_make_no_sense(self):
        for address, ask in ((reverse('cal:api-everything'), {'status': 'all'}), (reverse('cal:api-everything'), {}),
                             (reverse('cal:api-public'), {})):
            for start in ('yesterday', '1' * 40, '2026-13-45', ''):
                self.assertEqual(self.client.get(address, dict(ask, start=start, end=start)).status_code, 200,
                                 (address, ask, start))
        self.assertEqual(self.client.get(reverse('events:list'), {'status': 'all', 'from': '2026-02-31'}).status_code, 200)

    def test_the_last_day_counts(self):
        event = self.make('That night', State.CONFIRMED, timezone.make_aware(datetime.datetime(2020, 5, 1, 19)))
        self.assertEqual(list(between(type(event).objects.all(), '2020-05-01', '2020-05-01')), [event])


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
