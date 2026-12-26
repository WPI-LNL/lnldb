"""Buttons and words that are only for who can act on them, and what a canceled or finished event still offers."""
import datetime
from unittest import mock

from django.core import mail
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import Category, Document, Event2019, EventGroup, Hours
from events.states import State
from finance.models import Billing

from .generators import LeadFactory, UserFactory
from .test_client_page import someone
from .test_workflow import event_at, priced


class PayLinkTests(ViewTestCase):
    def test_a_link_that_was_used_says_so_and_nothing_of_the_event(self):
        event = priced(event_at(State.REVIEWED, over=True, event_name='Midnight Ball'))
        url = reverse('events:worktag-form', args=[event.pk])
        self.client.force_login(someone())
        for key in ('old', ''):
            page = self.client.get(url, {'verification': key})
            self.assertContains(page, 'This payment link no longer works', status_code=403)
            self.assertNotContains(page, 'Midnight', status_code=403)
        self.assertContains(self.client.post(url + '?verification=old', {}), "What you entered wasn't saved", status_code=403)
        self.assertNotContains(self.client.get(url), 'payment link', status_code=403)
        Billing.objects.create(event=event, date_billed=timezone.localdate(), amount=10, sent_on=timezone.localdate())
        self.assertEqual(self.client.get(url, {'verification': event.workday_form_hash}).status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(url, {'verification': 'old'}).status_code, 302)  # to sign in first


class RemindTests(ViewTestCase):
    def test_hours_are_only_missing_when_they_are(self):
        event = event_at(State.HAPPENED, over=True)
        chief = UserFactory.create(email='chief@example.com')
        LeadFactory.create(event=event, crew_chief=chief)
        self.user.is_superuser = True
        self.user.save()
        for name, args in (('remind', [chief.pk]), ('remindall', [])):
            for hours in (False, True):
                with self.subTest(name, hours=hours), \
                        mock.patch('events.views.reports.remind', return_value=True) as sent:
                    Hours.objects.all().delete()
                    if hours:
                        Hours.objects.create(event=event, user=chief, hours=3,
                                             category=Category.objects.get_or_create(name='Lighting')[0])
                    self.client.post(reverse('events:' + name, args=[event.pk, *args]))
                    self.assertEqual(sent.call_args.kwargs['hours'], not hours)

    def test_someone_with_nowhere_to_send_it(self):
        event = event_at(State.HAPPENED, over=True)
        chief = UserFactory.create(first_name='Robin', last_name='Vale')
        type(chief).objects.filter(pk=chief.pk).update(email='')  # saving a new account fills one in
        LeadFactory.create(event=event, crew_chief=chief)
        self.user.is_superuser = True
        self.user.save()
        page = self.client.post(reverse('events:remind', args=[event.pk, chief.pk]), follow=True)
        self.assertContains(page, 'Not sent to Robin Vale: no email address here, or not on Slack.')
        self.assertNotContains(page, 'Try again')
        self.assertEqual(mail.outbox, [])
        type(chief).objects.filter(pk=chief.pk).update(email='chief@example.com', is_active=False)
        page = self.client.post(reverse('events:remind', args=[event.pk, chief.pk]), follow=True)
        self.assertContains(page, 'Not sent to Robin Vale: deactivated.')
        self.assertEqual(mail.outbox, [])


class CanceledTests(ViewTestCase):
    def test_a_canceled_event_a_person_led(self):
        off = event_at(State.CANCELLED, over=True, event_name='Rained Out')
        billed = event_at(State.REVIEWED, over=True, event_name='Costs Only', costs_billed=True)
        for event in (off, billed):
            LeadFactory.create(event=event, crew_chief=self.user)
        page = self.client.get(reverse('my:events')).content.decode()
        for event in (off, billed):
            row = page.split(event.event_name, 1)[1].split('</li>', 1)[0]
            self.assertIn('Canceled', row)
            self.assertNotIn(reverse('my:report', args=[event.pk]), row)

    def test_billing_the_costs_of_one_asks_no_reports(self):
        self.user.is_superuser = True
        self.user.save()
        for state, asks in ((State.CANCELLED, False), (State.HAPPENED, True)):
            event = event_at(state, over=True)
            LeadFactory.create(event=event, crew_chief=UserFactory.create())
            page = self.client.get(reverse('events:review', args=[event.pk]))
            self.assertEqual('>Remind</button>' in page.content.decode(), asks, state)


class OffersTests(ViewTestCase):
    def test_a_sign_up_can_change_until_the_event_ends(self):
        now = timezone.now()
        for ends, offered in ((now - datetime.timedelta(hours=2), False), (now + datetime.timedelta(hours=2), True)):
            event = event_at(State.CONFIRMED, datetime_start=now - datetime.timedelta(hours=3), datetime_end=ends)
            event.signups.create(person=self.user)
            page = self.client.get(reverse('my:calls'))
            self.assertContains(page, event.event_name)
            self.assertEqual(reverse('events:sign-up', args=[event.pk]) in page.content.decode(), offered)
            event.delete()

    def test_edit_crew_is_only_named_to_who_has_it(self):
        event = event_at(State.CONFIRMED)
        url = reverse('events:detail', args=[event.pk])
        self.client.force_login(someone('view_events'))
        self.assertContains(self.client.get(url), 'Nobody assigned yet.')
        self.assertNotContains(self.client.get(url), 'on Edit crew')
        self.client.force_login(someone('view_events', 'assign_positions'))
        self.assertContains(self.client.get(url), 'on Edit crew')

    def test_a_new_quote_is_asked_of_who_can_send_one(self):
        group = EventGroup.objects.create(name='Spring Festival')
        event, _ = priced(event_at(State.ACCEPTED)), priced(event_at(State.ACCEPTED, group=group))
        Document.objects.create(group=group, kind=Document.Kind.QUOTE, version=3, total=10, file='quote.pdf')
        with mock.patch('events.documents.stale_quote', return_value=(mock.Mock(version=3, group_id=None, total=10), 20)):
            for more, asked in (((), False), (('send_event_documents',), True)):
                self.client.force_login(someone('view_events', 'view_hidden_event', 'view_event_billing', *more))
                for about in (event, group):
                    page = self.client.get(about.get_absolute_url()).content.decode()
                    self.assertIn('The price has changed since quote 3', page)
                    self.assertEqual('Make a new quote so the client sees it' in page, asked)

    def test_the_list_says_the_same_status_as_the_event(self):
        event = event_at(State.REVIEWED, over=True)
        self.user.is_superuser = True
        self.user.save()
        page = self.client.get(reverse('events:list') + '?status=all').content.decode()
        cell = page.split('class="event-state', 1)[1].split('</td>', 1)[0]
        self.assertIn(Event2019.objects.get(pk=event.pk).status, cell)

    def test_review_waits_for_the_strike(self):
        now = timezone.now()
        group = EventGroup.objects.create(name='Spring Festival')
        event = event_at(State.CONFIRMED, over=True, group=group)
        strike = event.occurrences.create(name='Strike', start=now - datetime.timedelta(hours=1),
                                          end=now + datetime.timedelta(hours=1))
        self.user.is_superuser = True
        self.user.save()
        for due in (False, True):
            main = self.client.get(reverse('events:detail', args=[event.pk])).context['steps']['main']
            self.assertEqual('Review for billing' in [step['label'] for step in main], due)
            self.assertEqual(self.client.get(group.get_absolute_url()).context['review_due'], due)
            strike.end = now - datetime.timedelta(minutes=5)
            strike.save()

    def test_staff_who_entered_an_event_arent_its_client(self):
        event = priced(event_at(State.REVIEWED, over=True))
        for codenames, client in (((), True), (('view_event_billing',), False)):
            staff = someone('view_events', 'view_hidden_event', *codenames)
            Event2019.objects.filter(pk=event.pk).update(submitted_by=staff)
            self.client.force_login(staff)
            page = self.client.get(reverse('events:detail', args=[event.pk]))
            self.assertEqual(page.context['next_step'][1] == 'LNL is preparing the bill.', client)
