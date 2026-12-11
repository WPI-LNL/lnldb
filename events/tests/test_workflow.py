"""Statuses: which moves exist, what each changes, who may make it, and what the pages and jobs do."""
import datetime
import importlib
from decimal import Decimal
from io import StringIO

from django.apps import apps
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import jobs, workflow
from events.models import BaseEvent, Event2019, EventKind, StatusChange
from events.states import State
from finance.models import Billing, NoBillNeeded

from .generators import (CCInstanceFactory, CCReportFactory, Event2019Factory, EventFactory, OrgFactory,
                         ServiceInstanceFactory, UserFactory)

HOUR = datetime.timedelta(hours=1)
S = State


def event_at(state, over=False, **values):
    """An event with a status, yet to come unless it is ``over``."""
    now = timezone.now()
    start = now - 5 * HOUR if over else now + 24 * HOUR
    return Event2019Factory.create(**dict(dict(
        event_name='Spring Concert', state=state, datetime_start=start, datetime_end=start + 2 * HOUR), **values))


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

    def test_each_move_is_logged_and_the_old_flags_follow(self):
        event = priced(event_at(S.REQUESTED))
        path = ((S.ACCEPTED, set()), (S.CONFIRMED, {'approved'}), (S.HAPPENED, {'approved'}),
                (S.REVIEWED, {'approved', 'reviewed'}), (S.CLOSED, {'approved', 'reviewed', 'closed'}))
        for state, flags in path:
            workflow.move(event, state, self.user, note='Because')
            event = BaseEvent.objects.get(pk=event.pk)
            self.assertEqual(event.state, state)
            for name in ('approved', 'reviewed', 'closed', 'cancelled'):
                self.assertEqual(getattr(event, name), name in flags, (state, name))
                self.assertEqual(getattr(event, name + '_by'), self.user if name in flags else None)
        log = list(event.status_changes.values_list('from_state', 'to_state', 'by', 'note'))
        self.assertEqual(log[0], (S.REVIEWED, S.CLOSED, self.user.pk, 'Because'))
        self.assertEqual(len(log), 5)

    def test_a_flag_keeps_who_set_it_first(self):
        event = workflow.move(event_at(S.REQUESTED), S.CONFIRMED, self.user)
        workflow.move(event, S.HAPPENED)
        self.assertEqual(event.approved_by, self.user)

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

    def test_old_code_still_moves_the_status(self):
        event = event_at(S.REQUESTED)
        event.approved = True
        event.save()
        self.assertEqual(event.state, S.CONFIRMED)
        self.assertEqual(event.status_changes.get().from_state, S.REQUESTED)
        event.closed = True
        event.save()
        self.assertEqual(event.state, S.CLOSED)


class FreeEventTests(TestCase):
    """ An event that comes to $0 when it is reviewed needs no bill, and says why. """

    def setUp(self):
        self.user = UserFactory.create()

    def reviewed(self, **values):
        event = priced(event_at(S.HAPPENED, over=True, **values), cost=values.pop('cost', 100))
        return workflow.move(event, S.REVIEWED, self.user, note='Checked')

    def test_reasons(self):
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
    """ A cancelled event can still owe something. Finance bills it, and everything else treats it as cancelled. """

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
        self.assertEqual(jobs.mark_happened(), '1 events happened.')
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

    def test_one_reviewed_before_statuses_existed_is_left(self):
        event = event_at(S.REVIEWED, over=True)
        NoBillNeeded.objects.create(event=event, reason='lnl')
        StatusChange.objects.create(event=event, to_state=S.REVIEWED, note='Set by migration')
        self.assertEqual(jobs.close_unbilled(), '')
        call_command('close_finished_events', '--dry-run', stdout=StringIO())
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, S.REVIEWED)
        call_command('close_finished_events', stdout=StringIO())
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, S.CLOSED)


class StepPageTests(ViewTestCase):
    """ The pages behind the event page's buttons. """

    def setUp(self):
        super().setUp()
        self.allow('view_events', 'view_hidden_event')

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def page(self, name, event, *args):
        return reverse('events:' + name, args=[event.pk, *args])

    def state(self, event):
        return BaseEvent.objects.get(pk=event.pk).state

    def confirm_data(self, event, **extra):
        start, end = timezone.localtime(event.datetime_start), timezone.localtime(event.datetime_end)
        return dict({
            'description': '', 'internal_notes': '', 'org': '', 'billing_org': '',
            'datetime_setup_complete_0': start.date(), 'datetime_setup_complete_1': start.time(),
            'datetime_start_0': start.date(), 'datetime_start_1': start.time(),
            'datetime_end_0': end.date(), 'datetime_end_1': end.time(),
            'serviceinstance_set-TOTAL_FORMS': 0, 'serviceinstance_set-INITIAL_FORMS': 0}, **extra)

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

    def test_confirm(self):
        self.allow('approve_event')
        org = OrgFactory.create(delinquent=True)
        event = event_at(S.REQUESTED, visibility='officers', contact=UserFactory.create())
        event.org.add(org)
        response = self.client.get(self.page('approve', event))
        self.assertContains(response, 'delinquent')
        self.assertContains(response, 'becomes: public')
        self.assertRedirects(self.client.post(self.page('approve', event), self.confirm_data(event, org=org.pk)),
                             self.page('detail', event))
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.visibility, event.approved_by), (S.CONFIRMED, 'public', self.user))
        self.assertIn('has been approved', mail.outbox[0].body)
        # Confirming never adds the contact to the client; an officer does that by hand
        self.assertNotIn(event.contact, org.associated_users.all())

    def test_confirming_without_a_client_asks_why(self):
        self.allow('approve_event')
        event = event_at(S.ACCEPTED, visibility='officers')
        url = self.page('approve', event)
        self.assertContains(self.client.get(url), 'nobody to bill')
        self.assertContains(self.client.post(url, self.confirm_data(event, description='New')), 'Say why')
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.description), (S.ACCEPTED, None))
        self.client.post(url, self.confirm_data(event, note='Client signs up tomorrow', keep_hidden='on'))
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.visibility), (S.CONFIRMED, 'officers'))
        self.assertEqual(event.status_changes.get().note, 'Client signs up tomorrow')

    def test_decline_can_email_the_reason(self):
        self.allow('decline_event')
        event = event_at(S.REQUESTED, contact=UserFactory.create(email='client@example.com'))
        self.client.post(self.page('deny', event), {'cancelled_reason': 'Fully booked', 'send_email': 'on'})
        self.assertEqual(self.state(event), S.DECLINED)
        self.assertEqual(mail.outbox[0].to, ['client@example.com'])
        self.assertIn('Fully booked', mail.outbox[0].body)

    def test_officer_cancels(self):
        self.allow('cancel_event')
        event = event_at(S.CONFIRMED, contact=UserFactory.create(email='client@example.com'))
        chief = UserFactory.create(email='chief@example.com')
        CCInstanceFactory.create(event=event, crew_chief=chief)
        mail.outbox = []
        self.assertContains(self.client.post(self.page('cancel', event)), 'required')
        self.client.post(self.page('cancel', event), {'called_off_by': 'lnl', 'note': 'No crew', 'notify': 'on'})
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.cancelled_reason), (S.CANCELLED, 'No crew'))
        self.assertEqual(event.status_changes.first().called_off_by, 'lnl')
        self.assertEqual([m.bcc or m.to for m in mail.outbox][0], ['chief@example.com'])
        self.assertIn(['client@example.com'], [m.to for m in mail.outbox])

    def test_a_client_cancels_their_own_before_it_happens(self):
        event = event_at(S.CONFIRMED, contact=self.user)
        self.assertNotContains(self.client.get(self.page('cancel', event)), 'called_off_by')
        self.client.post(self.page('cancel', event), {'note': 'We moved it'})
        self.assertEqual(self.state(event), S.CANCELLED)
        self.assertEqual(event.status_changes.get().called_off_by, 'client')
        self.assertEqual(mail.outbox[0].subject, 'Event Cancelled by the client')

    def test_chiefs_and_whoever_entered_it_cannot_cancel(self):
        event = event_at(S.CONFIRMED, submitted_by=self.user)
        CCInstanceFactory.create(event=event, crew_chief=self.user)
        self.assertEqual(self.client.get(self.page('cancel', event)).status_code, 403)

    def test_review(self):
        self.allow('review_event')
        event = priced(event_at(S.HAPPENED, over=True))
        CCInstanceFactory.create(event=event, crew_chief=UserFactory.create())
        waiting = event.hours.create(user=UserFactory.create())
        page = self.client.get(self.page('review', event))
        self.assertContains(page, '1 crew chief report is still missing.')
        self.assertContains(page, 'No hours have been entered.')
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
        self.assertContains(self.client.post(self.page('review', event), data), "happened yet. Going ahead")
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
        self.assertEqual(self.client.get(self.page('close', event)).status_code, 405)
        self.client.post(self.page('close', event))
        self.assertEqual(self.state(event), S.CLOSED)
        self.assertContains(self.client.get(self.page('reopen', event)), 'paid bill')
        self.assertContains(self.client.post(self.page('reopen', event), {'to': 'reviewed'}), 'required')
        self.client.post(self.page('reopen', event), {'to': 'reviewed', 'note': 'Wrong client'})
        self.assertEqual(self.state(event), S.REVIEWED)

    def test_reopening_a_cancelled_event_tells_its_crew(self):
        self.allow('reopen_event')
        event = event_at(S.CONFIRMED)
        CCInstanceFactory.create(event=event, crew_chief=UserFactory.create(email='chief@example.com'))
        workflow.move(event, S.CANCELLED, self.user)
        mail.outbox = []
        self.assertContains(self.client.get(self.page('reopen', event)), '<option value="confirmed" selected')
        self.client.post(self.page('reopen', event), {'to': 'accepted', 'note': 'New date'})
        self.assertEqual(self.state(event), S.ACCEPTED)
        self.assertIn('back on', mail.outbox[0].body)

    def test_not_ours(self):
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

    def test_status_of(self):
        status_of = importlib.import_module('events.migrations.0028_fill_statuses').status_of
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

    def test_fill_and_undo(self):
        migration = importlib.import_module('events.migrations.0028_fill_statuses')
        old = EventFactory.create(approved=True, datetime_end=timezone.now() - HOUR)
        old_cancelled = EventFactory.create(cancelled=True)
        new = event_at(S.HAPPENED, over=True)
        StatusChange.objects.all().delete()
        migration.fill(apps, None)
        states = {e.pk: (e.state, e.closed) for e in BaseEvent.objects.all()}
        self.assertEqual(states, {old.pk: (S.CLOSED, True), old_cancelled.pk: (S.CANCELLED, False),
                                  new.pk: (S.HAPPENED, False)})
        self.assertEqual(old.status_changes.count(), 2)
        migration.unclose(apps, None)
        self.assertFalse(BaseEvent.objects.get(pk=old.pk).closed)
        self.assertEqual(StatusChange.objects.count(), 0)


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
        CCInstanceFactory.create(event=event, crew_chief=chief)
        CCReportFactory.create(event=event, crew_chief=chief, report='It all went very well indeed.')
        self.assertFalse(any('report' in caution.text for caution in workflow.warnings_for(event, S.REVIEWED)))
