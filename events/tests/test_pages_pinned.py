"""What some event pages say and do, written down before their views and templates were split into smaller pieces:
the event page's More menu and its "who and when" rows, what confirming and reviewing say afterwards, starting a
transfer of a client, and the two steps of checking out. Each of these passed on the code as it was, so a failure here
means a restructuring changed what people see."""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import workflow
from events.models import BaseEvent, CrewAttendanceRecord, EventKind, Hours, OrganizationTransfer, StatusChange
from events.states import State

from .generators import Event2019Factory, LeadFactory, OrgFactory, ServiceInstanceFactory, UserFactory

HOUR = datetime.timedelta(hours=1)


class Pinned(ViewTestCase):
    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def said(self, response):
        """What the answer says, read as the next page would show it, so the next answer starts with nothing said."""
        words = [str(message) for message in get_messages(response.wsgi_request)]
        self.client.get(reverse('events:crew-tracker'))
        return words

    def event(self, state=State.CONFIRMED, over=False, **values):
        start = timezone.now() + (-20 * HOUR if over else 24 * HOUR)
        return Event2019Factory.create(**dict(dict(
            event_name='Spring Concert', state=state, datetime_start=start, datetime_end=start + 2 * HOUR), **values))


class MoreMenuTests(Pinned):
    def menu(self, event):
        """The event page's More menu as it is drawn, or None when it is left out."""
        page = self.client.get(reverse('events:detail', args=[event.pk])).content.decode()
        if '>More</button>' not in page:
            return None
        return page.split('>More</button>', 1)[1].split('</ul>', 1)[0] + '</ul>'

    def test_everything_in_it_in_order(self):
        self.allow('view_events', 'view_event_reports', 'add_raw_event', 'cancel_event')
        event = self.event(event_id=4242)
        self.assertHTMLEqual(self.menu(event), '''
            <ul class="dropdown-menu dropdown-menu-end">
            <li><a class="dropdown-item" href="/db/events/view/{pk}/pdf/">
                <i class="bi bi-file-earmark-pdf me-2" aria-hidden="true"></i>Workorder PDF</a></li>
            <li><a class="dropdown-item" target="_blank" rel="noopener"
                   href="https://25live.collegenet.com/pro/wpi#!/home/event/4242/details">
                <i class="bi bi-box-arrow-up-right me-2" aria-hidden="true"></i>Open in 25Live
                <span class="visually-hidden">(opens in a new tab)</span></a></li>
            <li><a class="dropdown-item" href="/db/events/duplicate/{pk}/">
                <i class="bi bi-copy me-2" aria-hidden="true"></i>Duplicate</a></li>
            <li><hr class="dropdown-divider"></li>
            <li><a class="dropdown-item text-danger" href="/db/events/cancel/{pk}/">Cancel event</a></li>
            </ul>'''.format(pk=event.pk))

    def test_each_part_by_itself(self):
        self.allow('view_events')
        plain, booked = self.event(), self.event(event_id=4242)
        self.assertIsNone(self.menu(plain))
        self.assertIsNone(self.menu(booked))  # one link is a button, not a menu of one
        self.assertContains(self.client.get(reverse('events:detail', args=[booked.pk])), '''
            <a class="btn btn-outline-secondary" target="_blank" rel="noopener"
               href="https://25live.collegenet.com/pro/wpi#!/home/event/4242/details">
                <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i> Open in 25Live
                <span class="visually-hidden">(opens in a new tab)</span></a>''', html=True)
        self.allow('cancel_event')
        self.assertHTMLEqual(self.menu(plain), '''
            <ul class="dropdown-menu dropdown-menu-end">
            <li><a class="dropdown-item text-danger" href="/db/events/cancel/%d/">Cancel event</a></li>
            </ul>''' % plain.pk)


class WhoAndWhenTests(Pinned):
    """The Progress card's rows that say who made a move and when, or a word when the log doesn't know."""

    def rows(self, event):
        self.allow('view_events', 'view_event_billing')
        page = self.client.get(reverse('events:detail', args=[event.pk])).content.decode()
        card = page.split('>Progress</h2>', 1)[1].split('</table>', 1)[0]
        found = {}
        for row in card.split('<tr>')[1:]:
            label = row.split('<th scope="row">', 1)[1].split('</th>', 1)[0]
            found[label] = ' '.join(row.split('<td>', 1)[1].split('</td>', 1)[0].split())
        return found

    def test_with_nothing_in_the_log(self):
        self.assertEqual(self.rows(self.event(State.REQUESTED))['Confirmed'], 'Not yet')
        self.assertEqual(self.rows(self.event())['Confirmed'], 'Yes')
        self.assertEqual(self.rows(self.event(State.CANCELLED))['Canceled'], 'Yes')
        self.assertEqual(self.rows(self.event(State.DECLINED))['Declined'], 'Yes')
        closed = self.rows(self.event(State.CLOSED, over=True))
        self.assertEqual(closed['Closed'], 'Yes')
        self.assertEqual(closed['Reviewed for billing'], '<span class="lnl-na" title="None">&mdash;</span>')

    def test_with_the_move_logged(self):
        event, officer = self.event(State.CLOSED, over=True), UserFactory.create(first_name='Robin', last_name='Vale')
        at = timezone.now() - 3 * HOUR
        for index, (old, new) in enumerate(((State.REQUESTED, State.CONFIRMED), (State.HAPPENED, State.REVIEWED),
                                            (State.REVIEWED, State.CLOSED))):
            change = StatusChange.objects.create(event=event, from_state=old, to_state=new,
                                                 by=None if new == State.CLOSED else officer)
            StatusChange.objects.filter(pk=change.pk).update(at=at + index * HOUR)
        rows = self.rows(event)
        for label in ('Confirmed', 'Reviewed for billing'):
            self.assertRegex(rows[label], r'^Robin Vale on \S')  # this reader may not open profiles, so no link
        self.assertNotIn(' on ', rows['Closed'])  # the site closed it
        self.assertNotIn(rows['Closed'], ('Yes', ''))


class ConfirmAndReviewWordsTests(Pinned):
    def setUp(self):
        super().setUp()
        self.allow('view_events', 'approve_event', 'review_event')

    def confirm_data(self, event, **extra):
        start, end = timezone.localtime(event.datetime_start), timezone.localtime(event.datetime_end)
        return dict({'description': '', 'internal_notes': '', 'org': '', 'billing_org': '', 'lnl_contact': self.user.pk,
                     'datetime_start_0': start.date(), 'datetime_start_1': start.time(),
                     'datetime_end_0': end.date(), 'datetime_end_1': end.time()}, **extra)

    def test_confirming(self):
        event, url = self.event(State.REQUESTED), None
        event.org.add(OrgFactory.create())
        url = reverse('events:approve', args=[event.pk])
        answer = self.client.post(url, self.confirm_data(event, org=event.org.get().pk, datetime_start_0='nonsense'))
        self.assertEqual(answer.status_code, 200)
        self.assertContains(answer, "The event isn't confirmed yet.")
        self.assertContains(answer, '1 box needs fixing')
        self.assertTrue(answer.context['cautions'])  # what it warned about stays while the date is fixed
        answer = self.client.post(url, self.confirm_data(event, org=event.org.get().pk, description='Typed'))
        self.assertRedirects(answer, reverse('events:detail', args=[event.pk]))
        self.assertEqual(self.said(answer),
                         ["Confirmed. The client isn't told automatically, so tell them the good news."])
        event = BaseEvent.objects.get(pk=event.pk)
        self.assertEqual((event.state, event.description), (State.CONFIRMED, 'Typed'))

    def test_confirming_with_a_warning_and_no_reason(self):
        event = self.event(State.REQUESTED)  # no client, which asks why
        answer = self.client.post(reverse('events:approve', args=[event.pk]), self.confirm_data(event))
        self.assertEqual(answer.status_code, 200)
        self.assertContains(answer, "The event isn't confirmed yet.")
        self.assertTrue(answer.context['cautions'])
        self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, State.REQUESTED)

    def test_a_confirm_or_review_that_is_refused_says_only_why(self):
        asked, over = self.event(State.REQUESTED), self.event(State.HAPPENED, over=True)
        asked.org.add(OrgFactory.create())
        with mock.patch('events.workflow.move', side_effect=workflow.Refused('Someone was first.')):
            confirm = self.client.post(reverse('events:approve', args=[asked.pk]),
                                       self.confirm_data(asked, org=asked.org.get().pk, description='Typed'))
            self.assertRedirects(confirm, reverse('events:detail', args=[asked.pk]), fetch_redirect_response=False)
            self.assertEqual(self.said(confirm), ['Someone was first.'])
            review = self.client.post(reverse('events:review', args=[over.pk]),
                                      {'org': OrgFactory.create().pk, 'billing_org': '', 'internal_notes': ''})
            self.assertRedirects(review, reverse('events:detail', args=[over.pk]) + '#billing',
                                 fetch_redirect_response=False)
            self.assertEqual(self.said(review), ['Someone was first.'])
        self.assertNotEqual(BaseEvent.objects.get(pk=asked.pk).description, 'Typed')

    def review(self, event, **extra):
        data = dict({'org': OrgFactory.create().pk, 'billing_org': '', 'internal_notes': ''}, **extra)
        answer = self.client.post(reverse('events:review', args=[event.pk]), data)
        self.assertRedirects(answer, reverse('events:detail', args=[event.pk]) + '#billing',
                             fetch_redirect_response=False)
        return self.said(answer), BaseEvent.objects.get(pk=event.pk).state

    def test_what_reviewing_says(self):
        owed = self.event(State.HAPPENED, over=True)
        ServiceInstanceFactory.create(event=owed, service__base_cost=100)
        self.assertEqual(self.review(owed), (['Reviewed. It is ready for billing.'], State.REVIEWED))
        self.assertEqual(self.review(self.event(State.HAPPENED, over=True)), (
            ["Reviewed. It comes to $0, so it needs no bill and will close by itself once it's over."],
            State.REVIEWED))
        internal = self.event(State.HAPPENED, over=True, kind=EventKind.objects.get(name='Internal'))
        self.assertEqual(self.review(internal), (
            ["Reviewed. It isn't billed, so it will close by itself once it's over."], State.REVIEWED))
        self.assertEqual(self.review(self.event(State.CANCELLED), note='Nothing was spent'), (
            ['Nothing is owed on it, so it stays canceled.'], State.CANCELLED))


class StartTransferTests(Pinned):
    def test_the_link_is_emailed_and_the_message_says_to_whom(self):
        self.allow('view_org', 'transfer_org_ownership')
        org, friend = OrgFactory.create(name='Chess Club'), UserFactory.create()
        org.associated_users.add(friend)
        before = timezone.now()
        answer = self.client.post(reverse('my:org-transfer', args=[org.pk]), {'new_user_in_charge': friend.pk})
        self.assertRedirects(answer, reverse('orgs:detail', args=[org.pk]), fetch_redirect_response=False)
        transfer = OrganizationTransfer.objects.get()
        self.assertEqual((transfer.org, transfer.new_user_in_charge, transfer.initiator), (org, friend, self.user))
        self.assertAlmostEqual(transfer.expiry, before + datetime.timedelta(days=7), delta=datetime.timedelta(minutes=1))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self.said(answer), [
            'Transfer request created. Finish it with the link just emailed to ' + ', '.join(mail.outbox[0].to)])


class CheckOutStepsTests(Pinned):
    def setUp(self):
        super().setUp()
        now = timezone.now().replace(second=0, microsecond=0)
        self.show = Event2019Factory.create(event_name='Spring Gala', state=State.CONFIRMED,
                                            datetime_start=now - 3 * HOUR, datetime_end=now + 2 * HOUR)
        self.url = reverse('events:crew-checkout')

    def times(self, came, left):
        came, left = timezone.localtime(came), timezone.localtime(left)
        return {'checkin_0': came.date(), 'checkin_1': came.time(), 'checkout_0': left.date(), 'checkout_1': left.time()}

    def test_your_own(self):
        now = timezone.now().replace(second=0, microsecond=0)
        CrewAttendanceRecord.objects.create(user=self.user, event=self.show, checkin=now - 2 * HOUR)
        self.assertEqual(self.client.get(self.url).context['msg'], 'Check out')
        # Before check-in opened, all of it: refused. Some of it: counted from when it opened.
        early = self.client.post(self.url, self.times(now - 6 * HOUR, now - 5 * HOUR))
        self.assertContains(early, 'Check-in opened at')
        self.assertRedirects(self.client.post(self.url, self.times(now - 6 * HOUR, now - HOUR)), self.url)
        step_two = self.client.get(self.url)
        self.assertFalse(step_two.context['form'].is_bound)  # opened, not sent: nothing to complain about yet
        self.assertContains(step_two, 'You were here for <strong>2 hours</strong>')
        self.assertContains(step_two, '<a href="?again=1">Change the times</a>')
        # Asking for the times again forgets the ones kept
        self.assertContains(self.client.get(self.url + '?again=1'), 'Does this look correct?')
        self.assertContains(self.client.get(self.url), 'Does this look correct?')
        self.client.post(self.url, self.times(now - 2 * HOUR, now - HOUR))
        answer = self.client.post(self.url, {'hours_general': '1'})
        self.assertRedirects(answer, reverse('events:crew-tracker'), fetch_redirect_response=False)
        self.assertEqual(self.said(answer), ["You're checked out."])
        self.assertEqual([(row.user, row.hours) for row in Hours.objects.all()], [(self.user, Decimal('1'))])

    def test_times_kept_too_long_are_asked_for_again(self):
        now = timezone.now().replace(second=0, microsecond=0)
        record = CrewAttendanceRecord.objects.create(user=self.user, event=self.show, checkin=now - 2 * HOUR)
        self.client.post(self.url, self.times(now - 2 * HOUR, now - HOUR))
        session = self.client.session
        came, left, kept = session['checkout_%d' % record.pk]
        session['checkout_%d' % record.pk] = [came, left, (now - HOUR).isoformat()]
        session.save()
        self.assertContains(self.client.get(self.url), 'Does this look correct?')
        self.assertFalse(Hours.objects.exists())

    def test_a_crew_chief_answers_for_someone(self):
        now = timezone.now().replace(second=0, microsecond=0)
        LeadFactory.create(event=self.show, crew_chief=self.user)
        helper = UserFactory.create(first_name='Sam', last_name='Reed')
        record = CrewAttendanceRecord.objects.create(user=helper, event=self.show, checkin=now - 2 * HOUR)
        url = reverse('events:fix-checkout', args=[record.pk])
        self.assertEqual(self.client.get(url).context['msg'], 'Check Sam Reed out')
        self.assertRedirects(self.client.post(url, self.times(now - 2 * HOUR, now - HOUR)), url)
        answer = self.client.post(url, {'hours_general': '1'})
        self.assertRedirects(answer, reverse('events:detail', args=[self.show.pk]) + '#crew',
                             fetch_redirect_response=False)
        self.assertEqual(self.said(answer), ['Sam Reed is checked out.'])
        self.assertEqual([(row.user, row.hours) for row in Hours.objects.all()], [(helper, Decimal('1'))])
