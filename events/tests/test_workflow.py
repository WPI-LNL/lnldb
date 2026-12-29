"""Statuses: which moves exist, what each changes, who may make it, and what the pages and jobs do."""
import datetime
import importlib
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from reversion.models import Version

from data.jobs import SomeFailed
from data.tests.util import ViewTestCase
from events import entries, jobs, workflow
from events.models import BaseEvent, Category, Event2019, EventKind, StatusChange
from events.progress import next_step
from events.states import State
from events.views.steps import buttons
from finance.models import Billing, MultiBilling, NoBillNeeded

from .generators import (LeadFactory, CCReportFactory, Event2019Factory, OrgFactory, ServiceFactory,
                         ServiceInstanceFactory, UserFactory, mark)
from .util import EventViewTestCase

HOUR = datetime.timedelta(hours=1)
DAY = datetime.timedelta(days=1)
S = State


def event_at(state, over=False, **values):
    """An event with a status, yet to come unless it is ``over``, its crew checked out and all."""
    now = timezone.now()
    start = now - 20 * HOUR if over else now + 24 * HOUR
    return Event2019Factory.create(**{'event_name': 'Spring Concert', 'state': state, 'datetime_start': start,
                                      'datetime_end': start + 2 * HOUR, **values})


def priced(event, cost=100):
    ServiceInstanceFactory.create(event=event, service__base_cost=cost)
    return event


def bill(event, paid=False):
    today = timezone.localdate()
    return Billing.objects.create(event=event, amount=100, date_billed=today, date_paid=today if paid else None)


class MoveTests(TestCase):
    def setUp(self):
        self.user = UserFactory.create()

    #: The plan's table (docs/plans/events-overhaul.md, 1.2).
    ALLOWED = {
        S.EXPECTED: {S.REQUESTED, S.ACCEPTED, S.CONFIRMED, S.CANCELLED},
        S.REQUESTED: {S.ACCEPTED, S.CONFIRMED, S.DECLINED, S.CANCELLED},
        S.ACCEPTED: {S.CONFIRMED, S.CANCELLED, S.REQUESTED},
        S.CONFIRMED: {S.HAPPENED, S.REVIEWED, S.CANCELLED, S.ACCEPTED},
        S.HAPPENED: {S.REVIEWED, S.CONFIRMED},
        S.REVIEWED: {S.CLOSED, S.HAPPENED},
        S.CLOSED: {S.REVIEWED},
        S.CANCELLED: {S.REVIEWED, S.EXPECTED, S.REQUESTED},
        S.DECLINED: {S.EXPECTED, S.REQUESTED},
    }

    def test_only_the_moves_in_the_table(self):
        for state, targets in self.ALLOWED.items():
            self.assertEqual(set(workflow.moves(event_at(state))), targets, state)
            for other in set(State) - targets:
                event = event_at(state)
                with self.assertRaises(workflow.Refused, msg='%s to %s' % (state, other)):
                    workflow.move(event, other, self.user)
                self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, state)

    def test_each_move_is_logged_and_the_words_follow(self):
        event = priced(event_at(S.REQUESTED))
        path = ((S.ACCEPTED, set()), (S.CONFIRMED, {'approved'}), (S.HAPPENED, {'approved'}),
                (S.REVIEWED, {'approved', 'reviewed'}), (S.CLOSED, {'approved', 'reviewed', 'closed'}))
        for state, flags in path:
            workflow.move(event, state, self.user, note='Because')
            event = BaseEvent.objects.get(pk=event.pk)
            self.assertEqual(event.state, state)
            for name in ('approved', 'reviewed', 'closed', 'cancelled'):
                self.assertEqual(getattr(event, name), name in flags, (state, name))
        log = list(event.status_changes.values_list('from_state', 'to_state', 'by', 'note'))
        self.assertEqual(log[0], (S.REVIEWED, S.CLOSED, self.user.pk, 'Because'))
        self.assertEqual(len(log), 5)

    def test_the_log_knows_who_did_what(self):
        event = workflow.move(event_at(S.REQUESTED), S.CONFIRMED, self.user)
        self.assertIsNone(event.closed_change)
        for state in (S.HAPPENED, S.CONFIRMED, S.HAPPENED, S.REVIEWED, S.CLOSED):
            workflow.move(event, state)
        workflow.move(event, S.REVIEWED, UserFactory.create())  # reopened, which isn't reviewing it again
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.confirmed_change.by, event.reviewed_change.by), (self.user, None))
        self.assertEqual(event.reviewed_change.from_state, S.HAPPENED)

    def test_the_words_cannot_be_set(self):
        with self.assertRaises(AttributeError):
            event_at(S.REQUESTED).closed = True

    def test_someone_elses_change_is_not_overwritten(self):
        event = event_at(S.REQUESTED)
        workflow.move(BaseEvent.objects.get(pk=event.pk), S.DECLINED, self.user)
        with self.assertRaisesMessage(workflow.Refused, 'just made it declined'):
            workflow.move(event, S.CONFIRMED, self.user)

    def test_visibility_opens_at_confirmed_only(self):
        event = event_at(S.REQUESTED, visibility='officers')
        workflow.move(event, S.ACCEPTED, self.user)
        self.assertEqual(event.visibility, 'officers')
        workflow.move(event, S.CONFIRMED, self.user)
        self.assertEqual(event.visibility, 'public')
        # Moving back keeps it
        workflow.move(event, S.ACCEPTED, self.user)
        self.assertEqual(event.visibility, 'public')

    def test_confirmed_but_kept_hidden(self):
        event = workflow.move(event_at(S.REQUESTED, visibility='officers'), S.CONFIRMED, self.user, keep_hidden=True)
        self.assertEqual((event.visibility, event.visibility_by_hand, event.approved), ('officers', True, True))

    def test_reopening_goes_back_to_what_it_was(self):
        for before in (S.EXPECTED, S.REQUESTED, S.ACCEPTED, S.CONFIRMED):
            event = workflow.move(event_at(before), S.CANCELLED, self.user, note='Rain')
            self.assertEqual(event.cancelled_reason, 'Rain')
            self.assertEqual(workflow.reopen_choices(event)[0], before)
            workflow.move(event, before, self.user, note='Back on')
            event = BaseEvent.objects.get(pk=event.pk)
            self.assertEqual((event.state, event.cancelled, event.closed), (before, False, False))
        declined = workflow.move(event_at(S.REQUESTED), S.DECLINED, self.user)
        self.assertTrue(declined.cancelled and declined.closed)
        self.assertEqual(workflow.reopen_choices(declined), [S.REQUESTED, S.EXPECTED])
        workflow.move(declined, S.REQUESTED, self.user)
        self.assertFalse(declined.cancelled or declined.closed)

    def test_undoing_a_review_goes_back_to_before_it(self):
        early = workflow.move(priced(event_at(S.CONFIRMED)), S.REVIEWED, self.user)
        self.assertEqual(workflow.status_before(early), S.CONFIRMED)
        late = workflow.move(priced(event_at(S.HAPPENED, over=True)), S.REVIEWED, self.user)
        workflow.move(late, S.CLOSED, self.user)
        workflow.move(late, S.REVIEWED, self.user)
        self.assertEqual(workflow.status_before(late), S.HAPPENED)
        workflow.move(late, S.HAPPENED, self.user)
        self.assertFalse(late.reviewed)

    def test_a_review_cannot_be_undone_once_billed(self):
        event = workflow.move(priced(event_at(S.HAPPENED, over=True)), S.REVIEWED, self.user)
        bill(event)
        with self.assertRaisesMessage(workflow.Refused, 'has a bill'):
            workflow.move(event, S.HAPPENED, self.user)


class FreeEventTests(TestCase):
    """ An event that comes to $0 when it is reviewed needs no bill, and says why. """

    def setUp(self):
        self.user = UserFactory.create()

    def reviewed(self, **values):
        event = priced(event_at(S.HAPPENED, over=True, **values), cost=values.pop('cost', 100))
        return workflow.move(event, S.REVIEWED, self.user, note='Checked')

    def test_the_record_says_why_no_bill_is_needed(self):
        decided = self.reviewed(is_sga_funded=True).no_bill_needed
        self.assertEqual((decided.reason, decided.automatic, decided.decided_by), ('sga-funded', True, self.user))
        event = workflow.move(event_at(S.HAPPENED, over=True), S.REVIEWED, self.user, note='Goodwill')
        self.assertEqual((event.no_bill_needed.reason, event.no_bill_needed.note), ('not-applicable', 'Goodwill'))

    def test_one_that_costs_something_waits_for_its_bill(self):
        self.assertFalse(NoBillNeeded.objects.filter(event=self.reviewed()).exists())

    def test_a_kind_that_is_never_billed_gets_no_record(self):
        event = self.reviewed(kind=EventKind.objects.get(name='Internal'))
        self.assertFalse(NoBillNeeded.objects.filter(event=event).exists())

    def test_undoing_the_review_takes_back_only_the_sites_own(self):
        event = self.reviewed(is_sga_funded=True)
        workflow.move(event, S.HAPPENED, self.user)
        self.assertFalse(NoBillNeeded.objects.filter(event=event).exists())
        kept = self.reviewed()
        NoBillNeeded.objects.create(event=kept, reason='lnl', decided_by=self.user)
        workflow.move(kept, S.HAPPENED, self.user)
        self.assertTrue(NoBillNeeded.objects.filter(event=kept).exists())


class CancellationCostTests(TestCase):
    """ A canceled event can still owe something. Finance bills it, and everything else treats it as canceled. """

    def test_billed_and_still_cancelled(self):
        from finance.billing import billing_items

        user = UserFactory.create()
        event = workflow.move(priced(event_at(S.CONFIRMED)), S.CANCELLED, user)
        workflow.move(event, S.REVIEWED, user, note='Rental already paid for')
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.costs_billed, event.cancelled, event.reviewed, event.closed),
                         (True, True, True, False))
        self.assertIn(event, [item.event for item in billing_items()])
        self.assertEqual(workflow.status_before(event), S.CANCELLED)
        workflow.move(event, S.CLOSED, user)
        self.assertTrue(event.cancelled and event.closed)
        workflow.move(event, S.REVIEWED, user)
        workflow.move(event, S.CANCELLED, user)
        self.assertEqual((event.costs_billed, event.reviewed), (False, False))


class JobTests(TestCase):
    def test_confirmed_events_happen_once_their_end_has_passed(self):
        over, coming = event_at(S.CONFIRMED, over=True), event_at(S.CONFIRMED)
        striking = event_at(S.CONFIRMED, over=True)
        striking.occurrences.create(name='Strike', start=timezone.now(), end=timezone.now() + HOUR)
        self.assertEqual(jobs.mark_happened(), '1 event happened.')
        self.assertEqual(jobs.mark_happened(), '')
        for event, state in ((over, S.HAPPENED), (coming, S.CONFIRMED), (striking, S.CONFIRMED)):
            self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, state)
        self.assertIsNone(over.status_changes.get().by)

    def test_reviewed_events_with_no_bill_close(self):
        user = UserFactory.create()
        internal = EventKind.objects.get(name='Internal')
        training = workflow.move(event_at(S.HAPPENED, over=True, kind=internal), S.REVIEWED, user)
        free = workflow.move(event_at(S.HAPPENED, over=True), S.REVIEWED, user)
        priced_one = workflow.move(priced(event_at(S.HAPPENED, over=True)), S.REVIEWED, user)
        self.assertEqual(jobs.close_unbilled(), '2 events closed.')
        states = {e.pk: e.state for e in BaseEvent.objects.all()}
        self.assertEqual([states[e.pk] for e in (training, free, priced_one)], [S.CLOSED, S.CLOSED, S.REVIEWED])

        # One someone reopened is left for them
        training = BaseEvent.objects.get(pk=training.pk)
        workflow.move(training, S.REVIEWED, user, note='Wrong hours')
        self.assertEqual(jobs.close_unbilled(), '')

    def test_one_that_needs_no_bill_says_so(self):
        user = UserFactory.create()
        for over, words in ((True, 'ready to close'), (False, 'closes by itself once over')):
            event = workflow.move(event_at(S.CONFIRMED, over=over), S.REVIEWED, user)
            event = BaseEvent.objects.get(pk=event.pk)
            self.assertEqual(event.status, 'No bill needed')
            self.assertIn(words, next_step(event)[1])

    def test_the_page_says_whether_the_bill_is_made_and_sent(self):
        event = workflow.move(priced(event_at(S.HAPPENED, over=True)), S.REVIEWED, UserFactory.create())

        def says():
            return next_step(BaseEvent.objects.get(pk=event.pk))[1]
        self.assertEqual(says(), 'Reviewed. Not billed yet.')
        bill = event.billings.create(date_billed=timezone.localdate(), amount=100)
        self.assertEqual(says(), 'Bill made. Not sent yet.')
        bill.sent_on = timezone.localdate()
        bill.save()
        self.assertIn('Bill sent.', says())

    def test_a_cancelled_event_whose_costs_came_to_nothing_closes_before_its_date(self):
        user = UserFactory.create()
        event = event_at(S.CONFIRMED)
        workflow.move(event, S.CANCELLED, user)
        workflow.move(event, S.REVIEWED, user)
        self.assertEqual(jobs.close_unbilled(), '1 event closed.')

    def test_one_reviewed_before_statuses_existed_is_left(self):
        event = event_at(S.REVIEWED, over=True)
        NoBillNeeded.objects.create(event=event, reason='lnl')
        StatusChange.objects.create(event=event, to_state=S.REVIEWED, note='Set by migration')
        self.assertEqual(jobs.close_unbilled(), '')
        call_command('close_finished_events', '--dry-run', stdout=StringIO())
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, S.REVIEWED)
        call_command('close_finished_events', stdout=StringIO())
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, S.CLOSED)


class StepPageTests(EventViewTestCase):
    """ The pages behind the event page's buttons. """

    def setUp(self):
        super().setUp()
        self.allow('view_events', 'view_hidden_event')

    def page(self, name, event, *args):
        return reverse('events:' + name, args=[event.pk, *args])

    def state(self, event):
        return BaseEvent.objects.get(pk=event.pk).state

    def confirm_data(self, event, **extra):
        start, end = timezone.localtime(event.datetime_start), timezone.localtime(event.datetime_end)
        return dict({
            'description': '', 'internal_notes': '', 'org': '', 'billing_org': '', 'lnl_contact': self.user.pk,
            'datetime_start_0': start.date(), 'datetime_start_1': start.time(),
            'datetime_end_0': end.date(), 'datetime_end_1': end.time(),
            'serviceinstance_set-TOTAL_FORMS': 0, 'serviceinstance_set-INITIAL_FORMS': 0}, **extra)

    def test_the_status_logs_notes_are_for_who_sees_internal_notes(self):
        event = event_at(S.DECLINED, contact=self.user)
        StatusChange.objects.create(event=event, from_state=S.REQUESTED, to_state=S.DECLINED, note='Between ourselves')
        page = self.client.get(self.page('detail', event))
        self.assertContains(page, 'Status log')
        self.assertNotContains(page, 'Between ourselves')
        self.allow('event_view_sensitive')
        self.assertContains(self.client.get(self.page('detail', event)), 'Between ourselves')

    def test_declining_asks_for_a_reason_by_that_name(self):
        self.allow('decline_event')
        page = self.client.get(self.page('deny', event_at(S.REQUESTED)))
        self.assertContains(page, 'Reason or note')
        self.assertNotContains(page, 'Cancelled reason')

    def test_each_page_needs_its_permission(self):
        for state, name, args, codename in (
                (S.REQUESTED, 'approve', (), 'approve_event'), (S.REQUESTED, 'deny', (), 'decline_event'),
                (S.REQUESTED, 'step', ('accepted',), 'accept_event'), (S.CONFIRMED, 'cancel', (), 'cancel_event'),
                (S.HAPPENED, 'review', (), 'review_event'), (S.REVIEWED, 'step', ('closed',), 'close_event'),
                (S.CLOSED, 'reopen', (), 'reopen_event'), (S.CONFIRMED, 'step', ('happened',), 'edit_event_status'),
                (S.REQUESTED, 'not-ours', (), 'edit_event_flags')):
            url = self.page(name, event_at(state), *args)
            self.assertEqual(self.client.get(url).status_code, 403, name)
            self.assertEqual(self.client.post(url).status_code, 403, name)
            self.allow(codename)
            self.assertOk(self.client.get(url))

    def test_a_move_that_is_not_possible_goes_back_to_the_event(self):
        self.allow('approve_event', 'cancel_event', 'review_event', 'reopen_event')
        for state, name in ((S.CLOSED, 'approve'), (S.CLOSED, 'cancel'), (S.HAPPENED, 'cancel'),
                            (S.REVIEWED, 'review'), (S.REQUESTED, 'review'), (S.CONFIRMED, 'reopen')):
            event = event_at(state)
            self.assertRedirects(self.client.get(self.page(name, event)), self.page('detail', event))
            self.client.post(self.page(name, event))
            self.assertEqual(self.state(event), state)

    def test_confirming_warns_of_a_delinquent_client_and_publishes_the_event(self):
        self.allow('approve_event')
        org = OrgFactory.create(delinquent=True)
        event = event_at(S.REQUESTED, visibility='officers', contact=UserFactory.create())
        event.org.add(org)
        response = self.client.get(self.page('approve', event))
        self.assertContains(response, 'delinquent')
        self.assertContains(response, 'becomes: public')
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.page('approve', event),
                                        self.confirm_data(event, org=org.pk, billing_org=org.pk, note='Agreed by email'))
        self.assertRedirects(response, self.page('detail', event))
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.visibility, event.confirmed_change.by), (S.CONFIRMED, 'public', self.user))
        self.assertIn('has been confirmed', mail.outbox[0].body)
        # Confirming never adds the contact to the client; an officer does that by hand
        self.assertNotIn(event.contact, org.associated_users.all())

    def test_with_no_payer_the_client_pays(self):
        event = event_at(S.ACCEPTED)
        masque, glee = OrgFactory.create(name='Masque'), OrgFactory.create(name='Glee')
        event.org.add(masque)
        self.assertFalse([c for c in workflow.warnings_for(event, S.CONFIRMED) if 'billed' in c.text or 'bill.' in c.text])
        event.org.add(glee)
        found = [c for c in workflow.warnings_for(event, S.CONFIRMED) if 'first client' in c.text]
        self.assertEqual(len(found), 1)
        self.assertIn(str(event.org_to_be_billed), found[0].text)
        self.assertFalse(found[0].reason)
        event.billing_org = glee
        self.assertFalse([c for c in workflow.warnings_for(event, S.CONFIRMED) if 'first client' in c.text])

    def test_a_confirm_that_asks_why_leaves_no_history(self):
        self.allow('approve_event')
        event = event_at(S.REQUESTED)  # no client
        before = Version.objects.count()
        self.client.post(self.page('approve', event), self.confirm_data(event, description='Typed words'))
        self.assertEqual((self.state(event), Version.objects.count()), (S.REQUESTED, before))
        self.client.post(self.page('approve', event), self.confirm_data(event, description='Typed words', note='Walk-in'))
        self.assertEqual(self.state(event), S.CONFIRMED)
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).description, 'Typed words')
        for version in Version.objects.get_for_object(BaseEvent.objects.get(pk=event.pk)):
            self.assertTrue(version.revision.comment.startswith('Confirmed'), version.revision.comment)

    def test_a_refused_move_keeps_nothing_typed_on_its_form(self):
        self.allow('approve_event', 'review_event')
        client = OrgFactory.create()
        asked, happened = event_at(S.REQUESTED), priced(event_at(S.HAPPENED, over=True))
        before = Version.objects.count()
        with mock.patch('events.workflow.move', side_effect=workflow.Refused('Someone was first.')):
            for name, event, data in (
                    ('approve', asked, self.confirm_data(asked, internal_notes='Typed', note='Walk-in')),
                    ('review', happened, {'org': client.pk, 'billing_org': '', 'internal_notes': 'Typed', 'note': 'x'})):
                page = self.client.post(self.page(name, event), data, follow=True)
                self.assertContains(page, 'Someone was first.')
                event = BaseEvent.objects.get(pk=event.pk)
                self.assertNotEqual(event.internal_notes, 'Typed', name)
                self.assertFalse(event.org.exists(), name)
        self.assertEqual(Version.objects.count(), before)

    def test_what_is_typed_on_a_review_is_kept(self):
        self.allow('review_event')
        event, client = priced(event_at(S.HAPPENED, over=True)), OrgFactory.create()
        self.client.post(self.page('review', event), {'org': client.pk, 'billing_org': client.pk, 'internal_notes': 'Typed'})
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.internal_notes, event.billing_org, event.org.get()),
                         (S.REVIEWED, 'Typed', client, client))

    def test_confirming_goes_by_each_events_latest_bill(self):
        self.allow('approve_event')
        org, today = OrgFactory.create(), timezone.localdate()
        event, corrected, settled = event_at(S.REQUESTED), *[
            event_at(S.REVIEWED, event_name=name) for name in ('Corrected Bill', 'Settled Bill')]
        for each in (event, corrected, settled):
            each.org.add(org)
        for billed, first, second in ((corrected, today, None), (settled, None, today)):
            Billing.objects.create(event=billed, date_billed=today - 2 * DAY, date_paid=first, amount=10)
            Billing.objects.create(event=billed, date_billed=today, date_paid=second, amount=12)
        page = self.client.get(self.page('approve', event))
        said = [str(message) for message in page.context['messages'] if 'unpaid bills' in str(message)]
        self.assertEqual(said, ['This client has unpaid bills for: Corrected Bill'])

    def test_confirming_names_the_clients_unpaid_events(self):
        self.allow('approve_event')
        org, today = OrgFactory.create(), timezone.localdate()
        alone, together, paid, never = [event_at(S.REVIEWED, event_name=name) for name in (
            'Billed Alone', 'Billed Together', 'Paid Together', 'Never Billed')]
        Billing.objects.create(event=alone, date_billed=today, amount=10)
        MultiBilling.objects.create(date_billed=today, amount=10, org=org).events.add(together)
        MultiBilling.objects.create(date_billed=today, date_paid=today, amount=10, org=org).events.add(paid)
        event = event_at(S.REQUESTED)
        for each in (event, alone, together, paid, never):
            each.org.add(org)
        page = self.client.get(self.page('approve', event))
        said = next(str(message) for message in page.context['messages'] if 'unpaid bills' in str(message))
        self.assertTrue('Billed Alone' in said and 'Billed Together' in said, said)
        self.assertFalse('Paid Together' in said or 'Never Billed' in said, said)

    def test_confirming_without_a_client_asks_why(self):
        self.allow('approve_event')
        event = event_at(S.ACCEPTED, visibility='officers')
        url = self.page('approve', event)
        self.assertContains(self.client.get(url), 'nobody to bill')
        refused = self.client.post(url, self.confirm_data(event, description='New'))
        self.assertContains(refused, 'Say why')
        self.assertContains(refused, "The event isn't confirmed yet.")
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.description), (S.ACCEPTED, None))
        self.client.post(url, self.confirm_data(event, note='Client signs up tomorrow', keep_hidden='on'))
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.visibility), (S.CONFIRMED, 'officers'))
        self.assertTrue(event.status_changes.get().note.startswith('Client signs up tomorrow\nWarned: It has no payer and no client'))

    def test_decline_keeps_the_reason_and_emails_nobody_outside(self):
        self.allow('decline_event')
        event = event_at(S.REQUESTED, contact=UserFactory.create(email='client@example.com'))
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.page('deny', event), {'note': 'Fully booked'})
        self.assertEqual(self.state(event), S.DECLINED)
        self.assertEqual(event.status_changes.get().note, 'Fully booked')
        self.assertNotIn(['client@example.com'], [m.to for m in mail.outbox])

    def test_declining_tells_the_crew(self):
        """A crew chief already on a request hears that it was declined, as they would a cancellation (#721)."""
        self.allow('decline_event')
        event = event_at(S.REQUESTED)
        LeadFactory.create(event=event, crew_chief=UserFactory.create(email='chief@example.com'))
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.page('deny', event), {'note': 'Fully booked'})
        self.assertEqual([(m.subject, m.bcc or m.to) for m in mail.outbox],
                         [('Event declined: %s' % event.event_name, ['chief@example.com'])])

    def test_officer_cancels(self):
        self.allow('cancel_event')
        event = event_at(S.CONFIRMED, contact=UserFactory.create(email='client@example.com'))
        chief = UserFactory.create(email='chief@example.com')
        LeadFactory.create(event=event, crew_chief=chief)
        mail.outbox = []
        self.assertContains(self.client.post(self.page('cancel', event)), 'required')
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.page('cancel', event), {'called_off_by': 'lnl', 'note': 'No crew'})
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.cancelled_reason), (S.CANCELLED, 'No crew'))
        self.assertEqual(event.status_changes.first().called_off_by, 'lnl')
        self.assertEqual([m.bcc or m.to for m in mail.outbox][0], ['chief@example.com'])
        self.assertNotIn(['client@example.com'], [m.to for m in mail.outbox])

    def test_only_officers_cancel(self):
        org = OrgFactory.create(user_in_charge=self.user)
        event = event_at(S.CONFIRMED, submitted_by=self.user, contact=self.user)
        event.org.add(org)
        LeadFactory.create(event=event, crew_chief=self.user)
        self.assertEqual(self.client.post(self.page('cancel', event), {'called_off_by': 'client', 'note': 'We moved it'})
                         .status_code, 403)
        self.assertNotContains(self.client.get(self.page('detail', event)), self.page('cancel', event))
        self.assertEqual(self.state(event), S.CONFIRMED)

    def test_review_lists_what_is_missing_and_drops_empty_hours(self):
        self.allow('review_event')
        event = priced(event_at(S.HAPPENED, over=True))
        LeadFactory.create(event=event, crew_chief=UserFactory.create())
        waiting = event.hours.create(user=UserFactory.create())
        page = self.client.get(self.page('review', event))
        self.assertContains(page, '1 CC report missing.')
        self.assertContains(page, 'No hours entered.')
        self.assertNotContains(page, 'Going ahead needs a reason')
        data = {'org': OrgFactory.create().pk, 'billing_org': '', 'internal_notes': ''}
        self.assertRedirects(self.client.post(self.page('review', event), data),
                             self.page('detail', event) + '#billing')
        self.assertEqual(self.state(event), S.REVIEWED)
        self.assertFalse(event.hours.filter(pk=waiting.pk).exists())

    def test_reviewing_early_asks_why(self):
        self.allow('review_event')
        event = priced(event_at(S.CONFIRMED))
        data = {'org': OrgFactory.create().pk, 'billing_org': '', 'internal_notes': ''}
        refused = self.client.post(self.page('review', event), data)
        self.assertContains(refused, "happened yet. Going ahead")
        self.assertContains(refused, "The event isn't reviewed yet.")
        self.assertEqual(self.state(event), S.CONFIRMED)
        self.client.post(self.page('review', event), dict(data, note='Billed before the break'))
        self.assertEqual(self.state(event), S.REVIEWED)

    def test_review_says_when_it_comes_to_nothing(self):
        self.allow('review_event')
        page = self.client.get(self.page('review', event_at(S.HAPPENED, over=True)))
        self.assertContains(page, 'This event comes to $0. It will be marked No bill needed and closed.')

    def test_an_internal_event_needs_no_client(self):
        self.allow('review_event')
        event = event_at(S.HAPPENED, over=True, kind=EventKind.objects.get(name='Internal'))
        self.client.post(self.page('review', event), {'org': '', 'internal_notes': ''})
        self.assertEqual(self.state(event), S.REVIEWED)

    def test_cancellation_costs(self):
        self.allow('review_event')
        free = event_at(S.CANCELLED)
        data = {'org': OrgFactory.create().pk, 'billing_org': '', 'internal_notes': '', 'note': 'Truck was paid for'}
        self.client.post(self.page('review', free), data)
        self.assertEqual(self.state(free), S.CANCELLED)
        owed = priced(event_at(S.CANCELLED))
        self.client.post(self.page('review', owed), data)
        self.assertEqual(self.state(owed), S.REVIEWED)

    def test_close_and_reopen(self):
        self.allow('close_event', 'reopen_event')
        event = priced(event_at(S.REVIEWED, over=True))
        bill(event, paid=True)
        close = self.page('step', event, 'closed')
        self.assertContains(self.client.get(close), 'none of the $100.00 billed has been received')
        self.client.post(close, {'note': 'Paid in cash'})
        self.assertEqual(self.state(event), S.CLOSED)
        self.assertContains(self.client.get(self.page('reopen', event)), 'paid bill')
        self.assertContains(self.client.post(self.page('reopen', event), {'to': 'reviewed'}), 'required')
        self.client.post(self.page('reopen', event), {'to': 'reviewed', 'note': 'Wrong client'})
        self.assertEqual(self.state(event), S.REVIEWED)

    def test_reopening_a_cancelled_event_tells_its_crew(self):
        self.allow('reopen_event')
        event = event_at(S.CONFIRMED)
        LeadFactory.create(event=event, crew_chief=UserFactory.create(email='chief@example.com'))
        workflow.move(event, S.CANCELLED, self.user)
        mail.outbox = []
        self.assertContains(self.client.get(self.page('reopen', event)), '<option value="confirmed" selected')
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.page('reopen', event), {'to': 'accepted', 'note': 'New date'})
        self.assertEqual(self.state(event), S.ACCEPTED)
        self.assertIn('back on', mail.outbox[0].body)

    def test_not_ours_needs_a_reason_and_moves_it_to_the_members_calendar(self):
        self.allow('edit_event_flags')
        event = event_at(S.REQUESTED, visibility='officers')
        self.assertContains(self.client.post(self.page('not-ours', event)), 'required')
        self.client.post(self.page('not-ours', event), {'note': 'They hired a DJ'})
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.kind.name, event.state, event.visibility), ('Placeholder', S.REQUESTED, 'members'))
        self.assertIn('They hired a DJ', event.status_changes.get().note)

    def test_the_event_page_offers_the_moves(self):
        self.allow('approve_event', 'accept_event', 'decline_event', 'cancel_event', 'review_event', 'close_event',
                   'reopen_event', 'edit_event_status', 'edit_event_flags', 'bill_event')
        for state, words in ((S.EXPECTED, 'The client has asked'), (S.REQUESTED, 'Decline'),
                             (S.ACCEPTED, 'Back to requested'), (S.CONFIRMED, 'Review early'),
                             (S.HAPPENED, 'Review for billing'), (S.REVIEWED, 'Undo the review'),
                             (S.CLOSED, 'Reopen'), (S.CANCELLED, 'Bill cancellation costs'), (S.DECLINED, 'Reopen')):
            response = self.client.get(self.page('detail', event_at(state, over=state in (S.HAPPENED, S.REVIEWED))))
            self.assertContains(response, words)

    def test_closed_takes_reports_and_hours_and_nothing_else(self):
        self.allow('edit_event_text', 'edit_event_hours', 'add_event_report', 'view_event_reports')
        event = event_at(S.CLOSED, over=True)
        self.assertRedirects(self.client.get(self.page('edit', event)), self.page('detail', event))
        self.assertOk(self.client.get(self.page('add-bulk-crew', event)))
        page = self.client.get(self.page('detail', event))
        self.assertContains(page, 'Edit hours')
        self.assertContains(page, 'Add report')

    def test_lnls_own_event_needs_no_client_to_be_reviewed(self):
        self.allow('review_event')
        event = event_at(S.HAPPENED, over=True, kind=EventKind.objects.get(name='Film'), lnl_own=True)
        self.client.post(self.page('review', event), {'org': '', 'billing_org': '', 'internal_notes': ''})
        self.assertEqual(self.state(event), S.REVIEWED)
        self.assertEqual(jobs.close_unbilled(), '1 event closed.')

    def test_confirming_lists_the_services_and_leaves_them_alone(self):
        self.allow('approve_event')
        lighting, sound = (ServiceFactory.create(category=Category.objects.create(name=name))
                           for name in ('Lighting', 'Sound'))
        event = event_at(S.REQUESTED, uses_new_discounts=True)
        line = event.serviceinstance_set.create(service=lighting)
        page = self.client.get(self.page('approve', event))
        self.assertContains(page, str(lighting))
        self.assertContains(page, reverse('events:services', args=[event.pk]))
        data = self.confirm_data(event, note='Fine')
        data.update({'serviceinstance_set-TOTAL_FORMS': 2, 'serviceinstance_set-INITIAL_FORMS': 1,
                     'serviceinstance_set-0-id': line.pk, 'serviceinstance_set-0-service': lighting.pk,
                     'serviceinstance_set-1-service': sound.pk})
        self.client.post(self.page('approve', event), data)
        self.assertEqual(self.state(event), S.CONFIRMED)
        self.assertEqual([line.service for line in event.serviceinstance_set.all()], [lighting])

    def test_closing_an_event_that_is_not_over_asks_why(self):
        self.allow('close_event')
        event = event_at(S.REVIEWED, kind=EventKind.objects.get(name='Internal'))
        url = self.page('step', event, 'closed')
        self.assertContains(self.client.get(url), 'reports and checking out still work')
        self.client.post(url, {'note': ''})
        self.assertEqual(self.state(event), S.REVIEWED)
        self.client.post(url, {'note': 'It moved to another night'})
        self.assertEqual(self.state(event), S.CLOSED)

    def test_closing_an_event_money_is_still_owed_on_asks_why(self):
        self.allow('close_event', 'view_events')
        settled = priced(event_at(S.REVIEWED, over=True))
        NoBillNeeded.objects.create(event=settled, reason='lnl')
        url = self.page('step', settled, 'closed')
        self.assertNotContains(self.client.get(url), 'needs a reason')
        self.client.post(url, {'note': ''})
        self.assertEqual(self.state(settled), S.CLOSED)
        for paid, words in ((None, "been billed"), (False, "settled: it is not paid")):
            event = priced(event_at(S.REVIEWED, over=True))
            if paid is not None:
                bill(event, paid=paid)
            url = self.page('step', event, 'closed')
            self.assertContains(self.client.get(url), words)
            self.client.post(url, {'note': ''})
            self.assertEqual(self.state(event), S.REVIEWED)
            self.client.post(url, {'note': 'Written off'})
            self.assertEqual(self.state(event), S.CLOSED)
            note = event.status_changes.first().note
            self.assertTrue(note.startswith('Written off\nWarned: '), note)

    def test_the_log_says_it_was_confirmed_on_an_estimate(self):
        self.allow('approve_event')
        org = OrgFactory.create()
        event = event_at(S.REQUESTED, lnl_contact=self.user)
        data = self.confirm_data(event, org=org.pk, billing_org=org.pk, lnl_contact=self.user.pk)
        self.assertContains(self.client.get(self.page('approve', event)), 'If you know how they agreed')
        # Saying how is welcome, not required
        self.client.post(self.page('approve', event), data)
        self.assertEqual(self.state(event), S.CONFIRMED)
        self.assertIn('confirmed on an estimate', event.status_changes.get().note)
        event = event_at(S.REQUESTED, lnl_contact=self.user)
        data = self.confirm_data(event, org=org.pk, billing_org=org.pk, lnl_contact=self.user.pk)
        self.client.post(self.page('approve', event), dict(data, note='They said yes by email'))
        note = event.status_changes.get().note
        self.assertIn('They said yes by email', note)
        self.assertIn('confirmed on an estimate', note)

    def test_confirming_with_a_new_client_asks_about_its_members(self):
        self.allow('approve_event', 'edit_org_members')
        org, asker = OrgFactory.create(), UserFactory.create()
        event = event_at(S.REQUESTED, contact=asker)
        response = self.client.post(self.page('approve', event), self.confirm_data(
            event, org=org.pk, billing_org=org.pk, note='Fine'))
        self.assertRedirects(response, reverse('events:add-to-clients', args=[event.pk]), fetch_redirect_response=False)
        self.assertNotIn(asker, org.associated_users.all())


class NewEventTests(ViewTestCase):
    def test_says_whether_the_client_has_asked(self):
        self.user.is_superuser = True
        self.user.save()
        location = Event2019Factory.create().location
        location.show_in_wo_form = True
        location.save()
        now = timezone.localtime()
        for answer, state in (('expected', S.EXPECTED), ('requested', S.REQUESTED), ('', S.REQUESTED)):
            response = self.client.post(reverse('events:new'), {
                'event_name': 'Gala %s.' % answer, 'location': location.pk, 'starts_as': answer, 'org': '',
                'datetime_setup_complete_0': now.date(), 'datetime_setup_complete_1': now.time(),
                'datetime_start_0': now.date(), 'datetime_start_1': now.time(),
                'datetime_end_0': now.date(), 'datetime_end_1': now.time(),
                'serviceinstance_set-TOTAL_FORMS': 0, 'serviceinstance_set-INITIAL_FORMS': 0})
            self.assertEqual(response.status_code, 302, response.context and response.context['form'].errors)
            self.assertEqual(Event2019.objects.get(event_name='Gala %s.' % answer).state, state)


class MigrationRuleTests(TestCase):
    """ The order the old fields are read in, for events from before statuses. """

    def test_old_flags_come_to_these_statuses(self):
        status_of = importlib.import_module('events.migrations.0022_production_rows').status_of
        now = timezone.now()

        def asked(word='Pro', ended=True, pk=1, **flags):
            row = dict({'pk': pk, 'event_status': word, 'datetime_end': now - HOUR if ended else now + HOUR,
                        'approved': False, 'reviewed': False, 'closed': False, 'cancelled': False}, **flags)
            return status_of(row, {99}, now)

        for expected, values in (
                (('declined', 'confirmed'), {'cancelled': True, 'approved': True, 'pk': 99}),
                (('declined', 'requested'), {'cancelled': True, 'closed': True}),
                (('cancelled', 'confirmed'), {'cancelled': True, 'closed': True, 'approved': True}),
                (('cancelled', 'accepted'), {'cancelled': True, 'word': 'Incoming'}),
                (('closed', ''), {'closed': True, 'reviewed': True, 'approved': True, 'word': 'Pre-Request'}),
                (('reviewed', ''), {'reviewed': True, 'approved': True}),
                (('happened', ''), {'approved': True}),
                (('confirmed', ''), {'approved': True, 'ended': False}),
                (('expected', ''), {'word': 'Pre-Request'}),
                (('requested', ''), {}),
                (('requested', ''), {'word': 'Prospective'}),
                (('accepted', ''), {'word': 'Incoming'}),
                (('confirmed', ''), {'word': 'Confirmed'}),
                (('happened', ''), {'word': 'Post Event'})):
            self.assertEqual(asked(**values), expected, values)


class FinanceWordsTests(TestCase):
    def test_an_internal_event_is_not_billable_rather_than_not_billed(self):
        from finance.calculators import event_financials

        for name, word in (('Internal', 'not_billable'), ('Event', 'not_billed')):
            event = event_at(S.HAPPENED, over=True, kind=EventKind.objects.get(name=name))
            self.assertEqual(event_financials(event)['payment_state'], word)

    def test_cost_total_is_read_from_the_event(self):
        self.assertEqual(priced(event_at(S.HAPPENED)).cost_total, Decimal(100))


class ReportWarningTests(TestCase):
    def test_a_written_report_is_not_missing(self):
        event = event_at(S.HAPPENED, over=True)
        chief = UserFactory.create()
        LeadFactory.create(event=event, crew_chief=chief)
        CCReportFactory.create(event=event, crew_chief=chief, report='It all went very well indeed.')
        self.assertFalse(any('report' in caution.text for caution in workflow.warnings_for(event, S.REVIEWED)))


class CancelledCostsTests(TestCase):
    """ A canceled event whose costs were reviewed, and the review then undone. """

    def setUp(self):
        self.user = UserFactory.create()
        self.event = priced(event_at(S.CONFIRMED))
        LeadFactory.create(event=self.event, crew_chief=UserFactory.create(email='cc@example.com'))
        for state in (S.CANCELLED, S.REVIEWED, S.CANCELLED):
            mail.outbox = []
            with self.captureOnCommitCallbacks(execute=True):
                workflow.move(self.event, state, self.user)

    def test_reopening_goes_back_to_before_it_was_called_off(self):
        self.assertEqual(workflow.reopen_choices(self.event), [S.CONFIRMED, S.ACCEPTED, S.REQUESTED, S.EXPECTED])

    def test_the_crew_do_not_hear_again(self):
        self.assertEqual(mail.outbox, [])


class NotOursTests(ViewTestCase):
    """ An event LNL isn't doing stays on the members' calendar, and nobody is asked to answer it. """

    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            'view_events', 'approve_event', 'view_hidden_event', 'edit_event_flags', 'add_raw_event')))
        self.event = event_at(S.REQUESTED, event_name='Band night', visibility='officers')
        workflow.not_ours(self.event, self.user, 'They hired a DJ')

    def test_it_is_on_the_members_calendar(self):
        self.assertIn('Band night', [entry.cal_name() for entry in entries.for_members(self.user)])
        self.assertNotIn('Band night', [entry.cal_name() for entry in entries.for_feed()])  # only confirmed events go

    def test_nobody_has_to_answer_it(self):
        page = self.client.get(reverse('events:list'), {'status': 'requested'})
        self.assertNotContains(page, 'Band night')
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        self.assertContains(page, 'Not LNL&#x27;s. On the calendar only.')
        self.assertEqual(page.context['steps']['main'], [])
        self.assertIn('Confirm', [step['label'] for step in page.context['steps']['more']])

    def test_turning_out_to_be_ours_after_all_hides_it_again(self):
        was, self.event.kind = self.event.kind, EventKind.for_purpose(EventKind.Purpose.DEFAULT)
        self.event.follow_kind(was)
        self.assertEqual(self.event.visibility, 'officers')


class OneBadRowTests(TestCase):
    """ An event a job can't move doesn't hold up the ones after it. """

    def test_the_rest_still_happen(self):
        events = [event_at(S.CONFIRMED, over=True, event_name=name) for name in ('First', 'Broken', 'Last')]

        def break_one(event, *args, **kwargs):
            if event.event_name == 'Broken':
                raise ValueError('bad row')
            return workflow.move(event, *args, **kwargs)
        with mock.patch('events.jobs.move', side_effect=break_one), self.assertLogs('data.jobs', 'ERROR'):
            with self.assertRaisesMessage(SomeFailed, '2 worked and 1 failed'):
                jobs.mark_happened()
        self.assertEqual([BaseEvent.objects.get(pk=event.pk).state for event in events],
                         [S.HAPPENED, S.CONFIRMED, S.HAPPENED])


class ReviewJobQueryTests(TestCase):
    def test_more_events_waiting_for_review_ask_no_more(self):
        def asked():
            with CaptureQueriesContext(connection) as queries:
                self.assertIn('waiting for review', jobs.to_review())
            return len(queries)
        for _ in range(2):
            event_at(S.HAPPENED, over=True)
        two = asked()
        for _ in range(3):
            event_at(S.HAPPENED, over=True)
        self.assertEqual(asked(), two)


class CreateBillButtonTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.event = Event2019Factory.create(event_name="Fall show")
        mark(self.event, approved=True, reviewed=True)
        self.event.save()
        BaseEvent.objects.filter(pk=self.event.pk).update(datetime_start=timezone.now() - timezone.timedelta(days=2))
        self.event = BaseEvent.objects.get(pk=self.event.pk)

    def treasurer(self):
        person = UserFactory.create(is_superuser=False)
        person.user_permissions.add(Permission.objects.get(codename='bill_event'))
        return person

    def labels(self, user):
        return [step['label'] for step in buttons(user, self.event)['main']]

    def test_only_for_the_site_wide_permission(self):
        """Add bill is the last main step of a reviewed event, for someone who may bill any event. The payer's own
        people, who hold the permission on their event alone, aren't offered it."""
        self.event.billing_org = OrgFactory.create(user_in_charge=self.user)
        self.event.save()
        self.event = BaseEvent.objects.get(pk=self.event.pk)
        self.assertTrue(self.user.has_perm('events.bill_event', self.event))
        self.assertNotIn('Add bill', self.labels(self.user))
        self.assertEqual(self.labels(self.treasurer())[-1], 'Add bill')

    def test_not_before_review(self):
        mark(self.event, approved=True, reviewed=False)
        self.event.save()
        self.assertNotIn('Add bill', self.labels(self.treasurer()))


class CalledOffTests(TestCase):
    def test_undoing_the_review_of_its_costs_is_not_calling_it_off(self):
        client, officer = UserFactory.create(), UserFactory.create()
        event = Event2019Factory.create(approved=True)
        workflow.move(event, State.CANCELLED, client, note='The room fell through', called_off_by=StatusChange.CLIENT)
        workflow.move(event, State.REVIEWED, officer, note='The truck was already hired',
                      cautions=workflow.warnings_for(event, State.REVIEWED))
        workflow.move(event, State.CANCELLED, officer, note='Nothing is owed after all')
        event = Event2019.objects.get(pk=event.pk)
        self.assertEqual((event.called_off_change.by, event.called_off_change.called_off_by), (client, StatusChange.CLIENT))
        self.assertEqual(event.cancelled_reason, 'The room fell through')  # not why the review was undone
