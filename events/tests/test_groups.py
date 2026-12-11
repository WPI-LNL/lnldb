"""Programs and Groups: what a group's events share, who sees them, and reviewing and billing them together."""
import datetime

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import groups, jobs
from events.models import BaseEvent, EventGroup, EventKind, Event2019, Program
from events.states import State
from events.workflow import Refused, move
from finance.billing import billing_items
from finance.billing_forms import billable_events
from finance.models import MultiBilling, NoBillNeeded

from .generators import Event2019Factory, LocationFactory, OrgFactory, ServiceInstanceFactory, UserFactory

HOUR = datetime.timedelta(hours=1)


def show(name='Session 1', state=State.HAPPENED, cost=100, over=True, **values):
    now = timezone.now()
    start = now - 5 * HOUR if over else now + 48 * HOUR
    event = Event2019Factory.create(**dict(dict(event_name=name, state=state, datetime_start=start,
                                                datetime_end=start + HOUR), **values))
    if cost:
        ServiceInstanceFactory.create(event=event, service__base_cost=cost)
    return event


def again(event):
    return Event2019.objects.get(pk=event.pk)


class GroupTests(TestCase):
    def setUp(self):
        self.user = UserFactory.create()
        self.org, self.hall = OrgFactory.create(), LocationFactory.create(name='Harrington')
        self.program = Program.objects.create(name='NSO')
        self.group = EventGroup.objects.create(name='NSO in Harrington', program=self.program, payer=self.org,
                                               location=self.hall)

    def put(self, *events):
        for event in events:
            groups.join(event, self.group, self.user)
        return events

    def test_joining_copies_what_the_group_shares(self):
        event, = self.put(show(billing_org=OrgFactory.create()))
        event = again(event)
        self.assertEqual((event.billing_org, event.location, event.program, event.billed_in_bulk),
                         (self.org, self.hall, self.program, True))

    def test_the_payer_always_matches_and_the_place_can_differ(self):
        event, = self.put(show())
        event.billing_org, event.location = OrgFactory.create(), LocationFactory.create(name='Quad')
        event.save()
        self.assertEqual((again(event).billing_org, again(event).location.name), (self.org, 'Quad'))

    def test_changing_the_group(self):
        here, elsewhere = self.put(show(), show('Session 2'))
        elsewhere.location = LocationFactory.create(name='Quad')
        elsewhere.save()
        old = self.group.location_id
        self.group.payer, self.group.location = OrgFactory.create(), LocationFactory.create(name='Alden')
        self.group.save()
        groups.apply(self.group, self.user)
        self.assertEqual((again(here).billing_org, again(here).location), (self.group.payer, self.hall))
        groups.apply(self.group, self.user, old_location=old)
        self.assertEqual([again(e).location.name for e in (here, elsewhere)], ['Alden', 'Quad'])

    def test_lnls_own_group_bills_nobody(self):
        self.group.payer, self.group.lnl_own = None, True
        self.group.save()
        event, = self.put(show())
        self.assertTrue(event.lnl_own)
        self.assertTrue(NoBillNeeded.objects.filter(event=event, automatic=True).exists())
        groups.join(event, None, self.user)
        self.assertIsNone(again(event).group)

    def test_summary(self):
        self.put(show(), show(state=State.CONFIRMED), show(state=State.CONFIRMED))
        self.assertEqual(groups.summary(self.group.events.all()), '2 confirmed, 1 happened')
        self.assertEqual(groups.summary([]), 'no events')


class ReviewTests(GroupTests):
    def bill(self, *events):
        bill = MultiBilling.objects.create(date_billed=timezone.localdate(), amount=100)
        bill.events.set(events)
        return bill

    def test_reviewed_in_one_step(self):
        internal = EventKind.objects.get(name='Internal')
        happened, coming, setup, off = self.put(
            show(), show('Session 2', State.CONFIRMED, over=False), show('Setup', cost=0, kind=internal),
            show('Session 3', State.CANCELLED))
        _, cautions = groups.to_review(self.group)[0][-1]
        self.assertTrue(any(caution.reason for caution in cautions))
        self.assertIsNone(groups.bill_address(self.group))
        groups.review(self.group, self.user, 'Paid from one request')
        self.assertEqual([again(e).state for e in (happened, coming, setup, off)],
                         [State.REVIEWED, State.REVIEWED, State.REVIEWED, State.CANCELLED])
        self.assertIn('Reviewed with the group', happened.status_changes.first().note)
        self.assertEqual(self.group.reviewed_by, self.user)
        address = groups.bill_address(self.group)
        for event, billed in ((happened, True), (coming, True), (setup, False), (off, False)):
            self.assertEqual('events=%d' % event.pk in address, billed)

    def test_an_event_lnl_has_not_agreed_to_holds_it_up(self):
        self.put(show(), show('Session 2', State.REQUESTED))
        with self.assertRaisesMessage(Refused, 'only requested'):
            groups.review(self.group, self.user)
        self.assertIsNone(self.group.reviewed_on)

    def test_one_event_reviewed_alone_does_not_make_the_bill_ready(self):
        first, second = self.put(show(), show('Session 2'))
        move(first, State.REVIEWED, self.user)
        self.assertFalse(billable_events(include_unmarked=True).exists())
        self.assertEqual(billing_items(), [])
        groups.review(self.group, self.user)
        self.assertEqual(billable_events().count(), 2)
        self.assertEqual(len(billing_items()), 2)

    def test_undoing_one_review_undoes_the_groups(self):
        event, = self.put(show())
        groups.review(self.group, self.user)
        move(again(event), State.HAPPENED, self.user)
        self.group.refresh_from_db()
        self.assertIsNone(self.group.reviewed_on)

    def test_a_free_show_stays_on_a_bill_that_is_not_free(self):
        free, priced = self.put(show(cost=0), show('Session 2'))
        groups.review(self.group, self.user)
        self.assertFalse(NoBillNeeded.objects.exists())
        self.assertEqual(jobs.close_unbilled(), '')

    def test_a_group_that_comes_to_nothing_needs_no_bill(self):
        events = self.put(show(cost=0), show('Session 2', is_sga_funded=True))
        groups.review(self.group, self.user)
        self.assertEqual(NoBillNeeded.objects.count(), 2)
        jobs.close_unbilled()
        self.assertEqual({again(event).state for event in events}, {State.CLOSED})

    def test_nothing_joins_or_leaves_once_it_is_billed(self):
        event, = self.put(show())
        groups.review(self.group, self.user)
        self.bill(event)
        for change in (lambda: groups.join(show('Late'), self.group, self.user),
                       lambda: groups.join(again(event), None, self.user)):
            with self.assertRaises(Refused):
                change()


class GroupPageTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.org = OrgFactory.create()
        self.program = Program.objects.create(name='NSO')
        self.group = EventGroup.objects.create(name='NSO in Harrington', program=self.program, payer=self.org)
        self.allow('view_events')

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def put(self, *events):
        for event in events:
            groups.join(event, self.group, self.user)

    def test_shows_only_the_events_someone_can_see(self):
        url = reverse('events:group', args=[self.group.pk])
        self.put(show('Secret Session', visibility='officers', visibility_by_hand=True))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertNotContains(self.client.get(reverse('events:programs')), 'NSO')
        self.put(show('Open Session'))
        for page in (url, reverse('events:program', args=[self.program.pk])):
            self.assertContains(self.client.get(page), 'Open Session')
            self.assertNotContains(self.client.get(page), 'Secret Session')
        self.assertContains(self.client.get(reverse('events:programs')), 'NSO')

    def test_a_client_sees_their_own_groups(self):
        self.user.user_permissions.clear()
        event = show('Their Session', visibility='officers', visibility_by_hand=True)
        event.org.add(self.org)
        self.put(event)
        self.org.associated_users.add(self.user)
        self.assertContains(self.client.get(reverse('events:group', args=[self.group.pk])), 'Their Session')

    def test_making_and_changing_them(self):
        for name in ('program-new', 'group-new'):
            self.assertEqual(self.client.get(reverse('events:' + name)).status_code, 403)
        self.allow('edit_event_groups')
        self.client.post(reverse('events:program-new'), {'name': 'Homecoming'})
        program = Program.objects.get(name='Homecoming')
        url = reverse('events:group-new') + '?program=%d' % program.pk
        self.assertEqual(self.client.get(url).context['form'].initial['program'], str(program.pk))
        self.assertContains(self.client.post(url, {'name': 'Quad'}), 'Choose who pays')
        self.client.post(url, {'name': 'Quad', 'program': program.pk, 'payer': self.org.pk})
        group = EventGroup.objects.get(name='Quad')
        self.assertEqual((group.program, group.payer), (program, self.org))
        groups.join(show(), group, self.user)
        other = OrgFactory.create()
        self.client.post(reverse('events:group-edit', args=[group.pk]), {'name': 'Quad', 'payer': other.pk})
        self.assertEqual(group.events.get().billing_org, other)

    def test_adding_and_taking_out(self):
        self.allow('edit_event_groups')
        event = show('Loose Session')
        add = reverse('events:group-add', args=[self.group.pk])
        self.assertContains(self.client.get(add + '?q=loose'), 'Loose Session')
        self.client.post(add, {'events': [event.pk]})
        self.assertEqual(again(event).group, self.group)
        self.client.post(reverse('events:group-leave', args=[event.pk]))
        self.assertIsNone(again(event).group)

    def test_review_page(self):
        self.put(show('Session 1'), show('Session 2', State.CONFIRMED, over=False))
        url = reverse('events:group-review', args=[self.group.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.allow('review_event', 'view_event_billing', 'bill_event')
        page = self.client.get(url)
        self.assertContains(page, '$200.00')
        self.assertContains(self.client.post(url, {}), 'required')
        self.client.post(url, {'note': 'One bill for both'})
        self.assertEqual(set(self.group.events.values_list('state', flat=True)), {State.REVIEWED})
        self.assertContains(self.client.get(reverse('events:group', args=[self.group.pk])), "Create the group's bill")

    def test_an_event_in_a_group_is_not_billed_alone(self):
        self.allow('bill_event')
        event = show(state=State.REVIEWED)
        self.put(event)
        self.assertRedirects(self.client.get(reverse('finance:bill-new', args=[event.pk])),
                             reverse('events:group', args=[self.group.pk]))
        self.assertNotContains(self.client.get(reverse('events:detail', args=[event.pk])), 'Create bill')

    def test_event_form(self):
        """ The group's payer isn't offered on its events, and a new event can start in a group. """
        self.allow('edit_event_groups', 'edit_event_text', 'edit_event_fund', 'view_event_billing', 'add_raw_event')
        event = show()
        self.put(event)
        self.assertNotIn('billing_org', self.client.get(reverse('events:edit', args=[event.pk])).context['form'].fields)
        new = self.client.get(reverse('events:new') + '?group=%d' % self.group.pk)
        self.assertEqual(new.context['form'].initial['group'], self.group)


class OccurrencePlaceTests(TestCase):
    def test_its_own_place_or_the_events(self):
        event = show()
        strike = event.occurrences.create(name='Strike', start=event.datetime_start, end=event.datetime_end)
        self.assertEqual(strike.cal_location(), event.location)
        strike.location = LocationFactory.create(name='Dock')
        self.assertEqual(strike.cal_location().name, 'Dock')

    def test_nothing_is_in_a_group_until_someone_puts_it_there(self):
        show()
        self.assertFalse(BaseEvent.objects.filter(group__isnull=False).exists())
