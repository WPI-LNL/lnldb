"""Programs and Groups: what a group's events share, who sees them, and reviewing and billing them together."""
import datetime
import re
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.models import ClubDetails
from data.tests.util import ViewTestCase
from events import groups, jobs
from events.models import (BaseEvent, EventAttachment, EventGroup, EventKind, EventLocation, Event2019, LocationRole,
                           Program, PullItem, StatusChange)
from events.places import call_rain_plan
from events.states import State
from events.workflow import Refused, move, not_ours
from finance.billing import billable_events, billing_items
from finance.models import MultiBilling, NoBillNeeded, ParsedTransaction

from .generators import Event2019Factory, LeadFactory, LocationFactory, OrgFactory, ServiceInstanceFactory, UserFactory

HOUR = datetime.timedelta(hours=1)


def show(name='Session 1', state=State.HAPPENED, cost=100, over=True, **values):
    now = timezone.now()
    start = now - 20 * HOUR if over else now + 48 * HOUR
    event = Event2019Factory.create(**dict(dict(event_name=name, state=state, datetime_start=start,
                                                datetime_end=start + HOUR), **values))
    if cost:
        ServiceInstanceFactory.create(event=event, service__base_cost=cost)
    return event


def again(event):
    return Event2019.objects.get(pk=event.pk)


class InAGroup:
    """ A group with a payer, a place and a program, and a way to put events in it. """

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


class GroupTests(InAGroup, TestCase):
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

    def test_calling_off_the_rain_plan_goes_to_the_groups_new_place(self):
        event, = self.put(show(state=State.CONFIRMED))
        EventLocation.objects.create(event=event, location=LocationFactory.create(name='Alden'),
                                     role=LocationRole.objects.get(purpose='rain'))
        call_rain_plan(event, self.user, True)
        old = self.group.location_id
        self.group.location = LocationFactory.create(name='Quad')
        self.group.save()
        groups.apply(self.group, self.user, old_location=old)
        self.assertEqual(again(event).location.name, 'Alden')
        self.assertEqual(call_rain_plan(again(event), self.user, False).name, 'Quad')

    def test_reopening_an_event_follows_what_its_group_became(self):
        event, = self.put(show(state=State.CONFIRMED, over=False))
        move(event, State.CANCELLED, self.user)
        self.group.payer, self.group.lnl_own = None, True
        self.group.save()
        groups.apply(self.group, self.user)
        event = move(again(event), State.CONFIRMED, self.user)
        self.assertEqual((event.lnl_own, event.billing_org, event.billed_in_bulk), (True, None, False))
        self.assertTrue(NoBillNeeded.objects.filter(event=event).exists())

    def test_summary(self):
        self.put(show(), show(state=State.CONFIRMED), show(state=State.CONFIRMED))
        self.assertEqual(groups.summary(self.group.events.all()), '2 confirmed, 1 happened')
        self.assertEqual(groups.summary([]), 'no events')


class ReviewTests(InAGroup, TestCase):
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

    def test_an_event_left_off_the_groups_bill_can_still_be_billed(self):
        first, second, left = self.put(show(), show('Session 2'), show('Session 3'))
        groups.review(self.group, self.user, 'Paid from one request')
        self.bill(first, second)
        self.assertEqual(groups.bill_address(self.group), reverse('finance:multibill-new') + '?events=%d' % left.pk)
        self.bill(left)
        self.assertIsNone(groups.bill_address(self.group))

    def test_an_event_lnl_has_not_agreed_to_holds_it_up(self):
        self.put(show(), show('Session 2', State.REQUESTED))
        with self.assertRaisesMessage(Refused, 'only requested'):
            groups.review(self.group, self.user)
        self.assertIsNone(self.group.reviewed_on)

    def test_one_that_is_not_ours_does_not(self):
        ours, theirs = self.put(show(), show('Session 2', state=State.REQUESTED))
        not_ours(again(theirs), self.user, 'Hired out')
        self.assertEqual(groups.review(self.group, self.user), [again(ours)])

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

    def test_a_group_named_away_from_its_program_says_its_program(self):
        self.allow('change_event', 'view_hidden_event', 'edit_event_groups')
        event = show('Open Session')
        self.put(event)
        self.assertEqual((self.group.full_name, EventGroup(name='Alone').full_name), ('NSO: NSO in Harrington', 'Alone'))
        page = self.client.get(reverse('events:detail', args=[event.pk]))
        self.assertContains(page, f'<a href="{self.program.get_absolute_url()}">NSO</a>: <a href="{self.group.get_absolute_url()}">NSO in Harrington</a>', html=False)
        form = self.client.get(reverse('events:edit', args=[event.pk])).context['form']
        self.assertIn('NSO: NSO in Harrington', [label for _, label in form.fields['group'].choices])

    def test_shows_only_the_events_someone_can_see(self):
        url = reverse('events:group', args=[self.group.pk])
        self.put(show('Secret Session', visibility='officers', visibility_by_hand=True))
        self.assertEqual(self.client.get(url).status_code, 403)
        # As a word: the three letters can turn up inside the page's random CSRF token
        self.assertNotRegex(self.client.get(reverse('events:programs')).content.decode(), r'\bNSO\b')
        self.put(show('Open Session'))
        for page in (url, reverse('events:program', args=[self.program.pk])):
            self.assertContains(self.client.get(page), 'Open Session')
            self.assertNotContains(self.client.get(page), 'Secret Session')
        page = self.client.get(reverse('events:programs'))
        self.assertContains(page, 'NSO')
        self.assertContains(page, '1 happened')  # the one they can't see isn't counted

    def test_its_tabs_are_only_those_the_reader_has(self):
        url = reverse('events:group', args=[self.group.pk])
        self.put(show('Open Session'))
        tabs = lambda: re.findall(r'data-bs-toggle="tab">(\w+)', self.client.get(url).content.decode())
        self.assertEqual(tabs(), ['Detail', 'Schedule', 'Resources', 'History'])
        self.allow('assign_positions', 'view_event_reports', 'send_event_documents', 'view_event_billing')
        self.assertEqual(tabs(), ['Detail', 'Schedule', 'Crew', 'Billing', 'Reports', 'Resources', 'History'])

    def test_schedule_resources_and_history_gather_its_events(self):
        url = reverse('events:group', args=[self.group.pk])
        plain, parted = show('Plain Session'), show('Parted Session')
        self.put(plain, parted)
        parted.occurrences.create(name='Load-in', start=parted.datetime_start, end=parted.datetime_end)
        EventAttachment.objects.create(event=plain, link='https://example.com/stage-plot', note='Stage plot')
        PullItem.objects.create(event=parted, quantity=2, item='Wireless mic')
        StatusChange.objects.create(event=plain, from_state=State.CONFIRMED, to_state=State.HAPPENED,
                                    note='Ran long')
        page = self.client.get(url).content.decode()
        for words in ('Plain Session</a></td>', 'Parted Session</a>: Load-in', 'example.com', '2 &times; Wireless mic',
                      'Confirmed to Happened'):
            self.assertIn(words, page)
        self.assertNotIn('Ran long', page)  # an officer's note
        self.allow('event_view_sensitive')
        self.assertContains(self.client.get(url), 'Ran long')

    def test_a_group_keeps_files_for_every_event(self):
        event = show('Open Session')
        self.put(event)
        files = reverse('events:group-files', args=[self.group.pk])
        data = {'attachments-TOTAL_FORMS': 1, 'attachments-INITIAL_FORMS': 0,
                'attachments-0-link': 'https://example.com/stage-plot', 'attachments-0-note': 'Stage plot'}
        self.assertEqual(self.client.post(files, data).status_code, 403)
        self.allow('event_attachments')
        self.assertRedirects(self.client.post(files, data), reverse('events:group', args=[self.group.pk]) + '#files',
                             fetch_redirect_response=False)
        saved = EventAttachment.objects.get()
        self.assertEqual((saved.group, saved.event, saved.uploaded_by), (self.group, None, self.user))
        self.assertContains(self.client.get(reverse('events:group', args=[self.group.pk])), 'Stage plot')
        self.assertContains(self.client.get(reverse('events:detail', args=[event.pk])), 'example.com/stage-plot')
        self.assertRedirects(self.client.get(saved.private_file_url()), saved.link, fetch_redirect_response=False)
        # Someone who can't open the group's page doesn't get its file
        self.client.force_login(UserFactory.create(is_superuser=False))
        self.assertEqual(self.client.get(saved.private_file_url()).status_code, 403)

    def test_a_group_keeps_a_pull_list_for_its_rig(self):
        event = show('Open Session')
        self.put(event)
        add = reverse('events:group-pull-list-add', args=[self.group.pk])
        self.assertEqual(self.client.post(add, {'pull-quantity': 2, 'pull-item': 'Wireless mic'}).status_code, 403)
        LeadFactory.create(event=None, group=self.group, crew_chief=self.user)  # on the group's crew
        self.client.post(add, {'pull-quantity': 2, 'pull-item': 'Wireless mic'})
        line = PullItem.objects.get()
        self.assertEqual((line.group, line.event, line.unit_price), (self.group, None, None))
        self.client.post(reverse('events:group-pull-list-pulled', args=[self.group.pk, line.pk]), {'pulled': '1'})
        self.assertTrue(PullItem.objects.get().pulled)
        self.assertContains(self.client.get(reverse('events:group-pull-list-now', args=[self.group.pk])), 'Wireless mic')
        self.assertContains(self.client.get(reverse('events:detail', args=[event.pk])), '2 &times; Wireless mic')
        self.assertOk(self.client.get(reverse('events:group-pull-list', args=[self.group.pk])))
        # Its lines are never an event's, so no price or list of an event's gear counts them
        self.assertFalse(PullItem.objects.filter(event__isnull=False).exists())

    def test_duplicating_a_group_copies_its_own_files_and_gear(self):
        from events import copying
        self.put(show())
        EventAttachment.objects.create(group=self.group, link='https://example.com/plot')
        PullItem.objects.create(group=self.group, item='Truss', pulled=True)
        copy, _ = copying.copy_group(self.group, 364, copying.What(files=True), self.user, 'NSO 2027')
        self.assertEqual(copy.attachments.get().link, 'https://example.com/plot')
        self.assertEqual([(line.item, line.pulled) for line in copy.pull_list.all()], [('Truss', False)])
        self.assertEqual(self.group.pull_list.count(), 1)
        self.group.one_survey = False
        self.group.save()
        copy, _ = copying.copy_group(self.group, 364, copying.What(), self.user, 'NSO 2028')
        self.assertFalse(copy.one_survey)  # unticked on purpose stays unticked

    def test_its_own_files_and_pull_list_keep_it_from_being_deleted(self):
        from events.groups import why_not_delete
        self.assertIsNone(why_not_delete(self.group))
        PullItem.objects.create(group=self.group, item='Truss')
        self.assertIn('a pull list', why_not_delete(self.group))

    def test_schedule_leaves_out_what_was_called_off(self):
        from events.groups import schedule
        kept, off = show('Kept Session'), show('Off Session')
        off.state = State.CANCELLED
        self.assertEqual([part.event for day in schedule([kept, off]) for part in day['parts']], [kept])

    def test_its_tabs_ask_no_more_as_the_group_grows(self):
        self.allow('event_view_sensitive', 'view_event_billing', 'view_event_reports')

        def add(n):
            for _ in range(n):
                event = show()
                self.put(event)
                event.occurrences.create(name='Show', start=event.datetime_start, end=event.datetime_end)
                EventAttachment.objects.create(event=event, link='https://example.com/plot', uploaded_by=self.user)
                PullItem.objects.create(event=event, item='Cable')
                StatusChange.objects.create(event=event, to_state=State.HAPPENED, by=self.user)
        self.assertQueriesHold(reverse('events:group', args=[self.group.pk]), add)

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
        # Changing it opens with the program it has
        self.assertEqual(self.client.get(reverse('events:group-edit', args=[group.pk])).context['form']['program'].value(),
                         program.pk)
        groups.join(show(), group, self.user)
        other = OrgFactory.create()
        self.client.post(reverse('events:group-edit', args=[group.pk]), {'name': 'Quad', 'payer': other.pk})
        self.assertEqual(group.events.get().billing_org, other)

    def test_a_refused_edit_still_names_what_is_saved(self):
        self.allow('edit_event_groups')
        for name, item in (('group-edit', self.group), ('program-edit', self.program)):
            page = self.client.post(reverse('events:' + name, args=[item.pk]), {
                'name': 'Typed name', 'payer': '', 'program': '9999', 'default_payer': '9999'})
            self.assertContains(page, '&larr; %s</a>' % item)
            self.assertContains(page, 'Typed name', count=1)  # in its box only

    def test_a_save_keeps_what_someone_else_changed_meanwhile(self):
        self.allow('edit_event_groups')
        url = reverse('events:group-edit', args=[self.group.pk])
        old, new = LocationFactory.create(name='Alden'), LocationFactory.create(name='Harrington')
        EventGroup.objects.filter(pk=self.group.pk).update(location=old, notes='First')
        groups.join(show(location=new), self.group, self.user)
        opened = self.client.get(url).context['form'].opened_with
        EventGroup.objects.filter(pk=self.group.pk).update(location=new, notes='Second')
        data = {'name': 'Renamed', 'program': self.program.pk, 'payer': self.org.pk, 'location': old.pk, 'notes': 'First',
                'move_events': 'on', 'opened': opened}
        page = self.client.post(url, dict(data, notes='Mine'))  # both changed the notes
        self.assertContains(page, 'Changed while you had the page open. It is now: Second.')
        self.client.post(url, data)
        self.group.refresh_from_db()
        self.assertEqual((self.group.name, self.group.location, self.group.notes), ('Renamed', new, 'Second'))
        self.assertEqual(self.group.events.get().location, new)
        url = reverse('events:program-edit', args=[self.program.pk])
        opened = self.client.get(url).context['form'].opened_with
        Program.objects.filter(pk=self.program.pk).update(notes='Second')
        self.client.post(url, {'name': 'Renamed', 'notes': '', 'opened': opened})
        self.program.refresh_from_db()
        self.assertEqual((self.program.name, self.program.notes), ('Renamed', 'Second'))

    def test_moving_a_group_tells_the_vps_list_at_once(self):
        self.allow('edit_event_groups')
        groups.join(show(), self.group, self.user)
        data = {'name': 'NSO', 'payer': self.group.payer_id, 'move_events': 'on',
                'location': LocationFactory.create(name='Alden').pk}
        for told in (1, 0):  # the second changes nothing
            mail.outbox = []
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse('events:group-edit', args=[self.group.pk]), data)
            self.assertEqual([message.to for message in mail.outbox], [[ClubDetails().vp_list_email]] * told)

    def test_adding_and_taking_out(self):
        self.allow('edit_event_groups')
        event = show('Loose Session')
        add = reverse('events:group-add', args=[self.group.pk])
        self.assertContains(self.client.get(add + '?q=loose'), 'Loose Session')
        self.client.post(add, {'events': [event.pk]})
        self.assertEqual(again(event).group, self.group)
        page = self.client.post(reverse('events:group-leave', args=[event.pk]), follow=True)
        self.assertContains(page, 'It keeps its place and payer.')
        self.assertIsNone(again(event).group)

    def test_deleting_a_group_takes_its_events_out_first(self):
        self.allow('edit_event_groups')
        event = show()
        self.put(event)
        self.assertContains(self.client.get(reverse('events:group-edit', args=[self.group.pk])), 'Delete group')
        crew = LeadFactory.create(event=None, group=self.group, crew_chief=self.user)
        delete = reverse('events:group-delete', args=[self.group.pk])
        self.assertContains(self.client.post(delete, follow=True), 'has crew. Remove it first.')
        self.assertIsNotNone(again(event).group)
        crew.delete()
        page = self.client.post(delete, follow=True)
        self.assertRedirects(page, reverse('events:program', args=[self.program.pk]))
        self.assertFalse(EventGroup.objects.exists())
        self.assertEqual((again(event).group, again(event).program), (None, self.program))  # still in the program

    def test_deleting_a_program_keeps_what_was_under_it(self):
        self.allow('edit_event_groups')
        loose, grouped = show('Loose Session'), show()
        loose.program = self.program
        loose.save()
        self.put(grouped)
        self.assertContains(self.client.get(reverse('events:program-edit', args=[self.program.pk])), 'Delete program')
        self.client.post(reverse('events:program-delete', args=[self.program.pk]))
        self.assertFalse(Program.objects.exists())
        self.assertIsNone(EventGroup.objects.get().program)
        self.assertEqual((again(loose).program, again(grouped).program, again(grouped).group), (None, None, self.group))

    def test_taking_a_group_or_an_event_out_of_a_program(self):
        self.allow('edit_event_groups')
        loose, grouped = show('Loose Session'), show()
        loose.program = self.program
        loose.save()
        self.put(grouped)
        page = self.client.get(reverse('events:program', args=[self.program.pk]))
        self.assertContains(page, reverse('events:program-leave', args=['group', self.group.pk]))
        self.assertContains(page, reverse('events:program-leave', args=['event', loose.pk]))
        self.assertNotContains(page, reverse('events:program-leave', args=['event', grouped.pk]))
        # An event in a group goes with its group
        self.assertEqual(self.client.post(reverse('events:program-leave', args=['event', grouped.pk])).status_code, 403)
        self.client.post(reverse('events:program-leave', args=['event', loose.pk]))
        self.assertIsNone(again(loose).program)
        self.client.post(reverse('events:program-leave', args=['group', self.group.pk]))
        self.assertIsNone(EventGroup.objects.get().program)
        self.assertEqual((again(grouped).program, again(grouped).group), (None, self.group))

    def test_deleting_and_taking_out_take_the_permission(self):
        for url in (reverse('events:group-delete', args=[self.group.pk]),
                    reverse('events:program-delete', args=[self.program.pk]),
                    reverse('events:program-leave', args=['group', self.group.pk])):
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertTrue(EventGroup.objects.filter(program=self.program).exists())

    def test_adding_says_when_the_list_is_cut_short(self):
        self.allow('edit_event_groups')
        show('First Session', cost=0), show('Second Session', cost=0)
        add = reverse('events:group-add', args=[self.group.pk])
        for most, said in ((2, False), (1, True)):
            with mock.patch('events.views.groups.MOST', most):
                page = self.client.get(add)
            self.assertEqual(len(page.context['events']), most)
            self.assertEqual('Search by name to find others' in page.content.decode(), said)

    def test_the_way_back_opens_for_whoever_reads_the_page(self):
        chief = UserFactory.create(is_superuser=False)
        event = show()
        LeadFactory.create(event=event, crew_chief=chief)
        self.put(event)
        self.client.force_login(chief)
        page = self.client.get(reverse('events:program', args=[self.program.pk]))
        self.assertContains(page, '&larr; My events')
        self.assertNotContains(page, 'href="%s"' % reverse('events:programs'))

    def test_an_odd_id_is_no_event(self):
        """ A superscript 2, or a number too long for one, was an error page. """
        self.allow('edit_event_groups', 'add_raw_event', 'view_org')
        event = show('Loose Session')
        for odd in ('\u00b2', '9' * 30):
            self.assertEqual(self.client.post(reverse('events:group-add', args=[self.group.pk]),
                                              {'events': [odd, event.pk]}).status_code, 302)
            self.assertEqual(again(event).group, self.group)
            for name in ('group', 'program'):
                self.assertOk(self.client.get(reverse('events:new'), {name: odd}))
            self.assertOk(self.client.get(reverse('events:load-pricelist'), {'pricelist': odd}), 404)
            self.assertOk(self.client.get(reverse('orgs:list'), {'category': odd}))
            self.assertOk(self.client.get(reverse('orgs:event-form-details'), {'clients': '%s,%d' % (odd, self.org.pk)}))
            self.assertOk(self.client.get(reverse('events:group-new'), {'program': odd}))

    def test_acting_on_a_group_takes_seeing_its_events(self):
        self.allow('edit_event_groups', 'review_event', 'add_raw_event')
        loose = show('Secret Session', visibility='officers')
        page = {name: reverse('events:group-' + name, args=[self.group.pk]) for name in ('add', 'edit', 'review', 'duplicate')}
        self.assertNotContains(self.client.get(page['add'] + '?q=secret'), 'Secret Session')
        self.client.post(page['add'], {'events': [loose.pk]})
        self.assertIsNone(again(loose).group)
        self.put(loose, show('Open Session'))
        leave = reverse('events:group-leave', args=[loose.pk])
        self.assertEqual(self.client.post(leave).status_code, 403)
        self.assertEqual(again(loose).group, self.group)
        for name in ('edit', 'review', 'duplicate'):
            answer = self.client.get(page[name], follow=True)
            self.assertContains(answer, 'hidden from you')
            self.assertNotContains(answer, 'Secret Session')
        self.client.post(page['review'], {'note': 'All good'})
        self.assertEqual(again(loose).state, State.HAPPENED)
        self.client.post(page['edit'], {'name': 'Renamed', 'payer': self.org.pk})
        self.assertFalse(EventGroup.objects.filter(name='Renamed').exists())
        self.allow('view_hidden_event')
        self.assertOk(self.client.get(page['edit']))
        for name in ('review', 'duplicate'):
            self.assertContains(self.client.get(page[name]), 'Secret Session')
        self.assertEqual(self.client.post(leave).status_code, 302)
        self.assertIsNone(again(loose).group)

    def test_costs_are_of_the_events_someone_can_see(self):
        self.allow('view_event_billing')
        hidden, seen = show('Secret Session', visibility='officers'), show('Open Session')
        self.put(hidden, seen)
        for event in (hidden, seen):
            ParsedTransaction.objects.create(linked_event=event, amount=-20, description='Tape')
        page = self.client.get(reverse('events:group', args=[self.group.pk]))
        self.assertEqual([entry.linked_event.pk for entry in page.context['costs']], [seen.pk])
        self.assertNotContains(page, 'Secret Session')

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
        self.assertContains(self.client.get(reverse('events:group', args=[self.group.pk])), 'Add group bill')

    def test_the_review_page_takes_no_more_queries_for_more_events(self):
        self.allow('review_event', 'view_event_billing', 'bill_event')

        def add(count):
            for _ in range(count):
                self.put(show())
        self.assertQueriesHold(reverse('events:group-review', args=[self.group.pk]), add)

    def test_more_reviewed_events_take_no_more_queries(self):
        """Each row says where its event's bill is."""
        def add(count):
            for _ in range(count):
                self.put(show(state=State.REVIEWED))
        self.assertQueriesHold(reverse('events:program', args=[self.program.pk]), add)

    def test_an_event_in_a_group_is_not_billed_alone(self):
        self.allow('bill_event')
        event = show(state=State.REVIEWED)
        self.put(event)
        self.assertRedirects(self.client.get(reverse('finance:bill-new', args=[event.pk])),
                             reverse('events:group', args=[self.group.pk]))
        self.assertNotContains(self.client.get(reverse('events:detail', args=[event.pk])), 'Add bill')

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


class SettledEventsTests(InAGroup, TestCase):
    """ Closed and called-off events keep what they had, and a reviewed group isn't left half reviewed. """

    def test_changing_a_group_leaves_its_closed_events_alone(self):
        closed, waiting = self.put(show('Session 1'), show('Session 2'))
        Event2019.objects.filter(pk=closed.pk).update(state=State.CLOSED)
        NoBillNeeded.objects.create(event=closed, reason=NoBillNeeded.LNL_EVENT, automatic=True)
        other = OrgFactory.create()
        self.group.payer = other
        self.group.program = Program.objects.create(name='Orientation')
        self.group.save()
        self.assertEqual(groups.apply(self.group, self.user), 1)
        self.assertEqual((again(closed).billing_org, again(waiting).billing_org), (self.org, other))
        self.assertEqual(again(closed).program, self.group.program)  # where it is filed still follows
        again(closed).save()
        self.assertEqual(again(closed).billing_org, self.org)
        self.assertTrue(NoBillNeeded.objects.filter(event=closed).exists())

    def test_a_closed_event_cannot_join(self):
        for state in (State.CLOSED, State.DECLINED):
            with self.assertRaises(Refused):
                self.put(show(state=state))

    def test_a_closed_event_cannot_leave(self):
        event, = self.put(show())
        Event2019.objects.filter(pk=event.pk).update(state=State.CLOSED)
        with self.assertRaises(Refused):
            groups.join(again(event), None, self.user)
        self.assertEqual(again(event).group, self.group)

    def test_joining_a_reviewed_group_means_reviewing_it_again(self):
        self.put(show())
        groups.review(self.group, self.user)
        self.assertIsNotNone(self.group.reviewed_on)
        late, = self.put(show('Session 2'))
        self.group.refresh_from_db()
        self.assertIsNone(self.group.reviewed_on)
        self.assertEqual([event for event, _ in groups.to_review(self.group)[0]], [late])
        self.assertFalse(billing_items())  # and nothing is billed until it is

    def test_a_showing_still_to_come_stays_open_after_an_early_review(self):
        self.group.lnl_own = True
        self.group.save()
        friday, sunday = self.put(show('Friday', cost=0), show('Sunday', cost=0, over=False, state=State.CONFIRMED))
        groups.review(self.group, self.user, 'Reviewed on Saturday')
        self.assertEqual(jobs.close_unbilled(), '1 event closed.')
        self.assertEqual((again(friday).state, again(sunday).state), (State.CLOSED, State.REVIEWED))
        now = timezone.now()
        # It's over, but its crew can check out for a while yet
        BaseEvent.objects.filter(pk=sunday.pk).update(datetime_start=now - 3 * HOUR, datetime_end=now - HOUR)
        self.assertEqual(jobs.close_unbilled(), '')
        BaseEvent.objects.filter(pk=sunday.pk).update(datetime_end=now - 6 * HOUR)
        self.assertEqual(jobs.close_unbilled(), '1 event closed.')

    def test_the_group_review_logs_what_each_event_was_warned_about(self):
        event, = self.put(show())
        groups.review(self.group, self.user, 'Reports are lost')
        note = event.status_changes.first().note
        self.assertIn('Reviewed with the group', note)
        self.assertIn('Warned: No hours entered.', note)


class AddingToAGroupTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('edit_event_groups', 'view_events', 'view_hidden_event', 'review_event')))
        self.group = EventGroup.objects.create(name='NSO', payer=OrgFactory.create())

    def test_reviewing_one_event_of_a_group_says_it_is_billed_with_the_rest(self):
        event = show(cost=0)
        groups.join(event, self.group, self.user)
        event.org.add(OrgFactory.create())
        url = reverse('events:review', args=[event.pk])
        page = self.client.get(url)
        self.assertContains(page, 'Review the whole group')
        self.assertNotContains(page, 'marked No bill needed and closed')
        self.assertNotContains(page, 'name="billing_org"')  # the group's
        page = self.client.post(url, {'org': event.org.get().pk, 'internal_notes': ''}, follow=True)
        self.assertContains(page, 'billed with its group')
