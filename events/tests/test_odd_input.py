"""What the event pages do with input nobody meant: a card number with a stray dot, a number too big for its column, the
year 9999, an address someone typed. Each is an error beside its box or is left out."""
import datetime
import re

from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import CalendarNote, CrewAttendanceRecord, Document, Event2019, ExtraInstance, Organization, ServiceInstance
from events.states import State
from finance.models import Billing

from .generators import EventFactory, LeadFactory, OrgFactory, UserFactory
from .test_crew import on_now, person
from .test_services_page import ServicesPage
from .test_workflow import event_at


class SwipeOddInputTests(ViewTestCase):
    """The ID box at the door takes whatever a card reader or a thumb sends."""

    def setUp(self):
        super().setUp()
        self.event = on_now()
        LeadFactory.create(event=self.event, crew_chief=self.user)
        self.url = reverse('events:crew-bulk') + '?id=%d' % self.event.pk
        self.helper = person(student_id=123456789)

    def test_a_number_with_a_stray_dot_is_still_that_number(self):
        """ The form reads "123456789." as the number, and so does the look-up. """
        for typed in ('123456789.', '123456789.0', ' 123456789 '):
            CrewAttendanceRecord.objects.all().delete()
            self.assertContains(self.client.post(self.url, {'id': typed}), 'Welcome', msg_prefix=typed)

    def test_a_swipe_that_is_not_a_number_says_so(self):
        """ A reader that sends its track marks, or a slip of the thumb, is said to be no ID. """
        for typed in (';123456789?', 'abc', ''):
            self.assertContains(self.client.post(self.url, {'id': typed}), 'Nobody has that WPI ID', msg_prefix=typed)
        self.assertFalse(CrewAttendanceRecord.objects.exists())


class ServicesOddNumberTests(ServicesPage):
    """A number the database can't hold is an error beside its box."""

    def test_a_number_too_big_for_an_extra(self):
        response = self.client.post(self.url, self.data(**{'extra_%d' % self.truss.pk: '9' * 25}))
        self.assertEqual(response.status_code, 400)
        self.assertIn('extra_%d' % self.truss.pk, response.context['form'].errors)
        self.assertFalse(ExtraInstance.objects.filter(extra=self.truss).exists())

    def test_less_than_none_of_an_extra_is_said_once(self):
        response = self.client.post(self.url, self.data(**{'extra_%d' % self.truss.pk: '-1'}))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(response.context['form'].errors['extra_%d' % self.truss.pk]), 1)

    def test_a_place_in_the_order_that_is_no_place(self):
        line = self.event.serviceinstance_set.first()
        for odd in ('-1', '9' * 25):
            response = self.client.post(self.url, self.data(**{'line_%d_order' % line.pk: odd}))
            self.assertEqual(response.status_code, 400, odd)
            self.assertIn('line_%d_order' % line.pk, response.context['form'].errors)


class ServicesTwoPeopleTests(ServicesPage):
    """The page was open while someone else changed what is booked."""

    def test_a_service_booked_since_stays_as_it_is(self):
        """ It had no box on the page, and nobody is asked to fill one in. """
        opened = self.data()
        added = ServiceInstance.objects.create(event=self.event, service=self.desk, detail='Two of them', order=9)
        line = self.event.serviceinstance_set.exclude(pk=added.pk).first()
        opened['line_%d_detail' % line.pk] = 'By the door'
        self.assertRedirects(self.client.post(self.url, opened),
                             reverse('events:detail', args=[self.event.pk]) + '#services', fetch_redirect_response=False)
        line.refresh_from_db()
        added.refresh_from_db()
        self.assertEqual((line.detail, added.detail, added.service, added.order), ('By the door', 'Two of them', self.desk, 9))

    def test_and_is_drawn_as_it_is_when_the_save_is_refused(self):
        opened = self.data(**{'extra_%d' % self.truss.pk: '-1'})
        added = ServiceInstance.objects.create(event=self.event, service=self.desk, detail='Two of them')
        form = self.client.post(self.url, opened).context['form']
        self.assertEqual(form['line_%d_detail' % added.pk].value(), 'Two of them')
        self.assertEqual(form['line_%d_service' % added.pk].value(), self.desk.pk)

    def test_a_service_removed_since_is_said(self):
        line = self.event.serviceinstance_set.first()
        opened = self.data(**{'line_%d_detail' % line.pk: 'A long note'})
        line.delete()
        self.assertContains(self.client.post(self.url, opened, follow=True), 'A service was removed or swapped while you had this page open')


class ConfirmWithAMistakeTests(ViewTestCase):
    def test_the_warnings_stay_while_a_box_is_fixed(self):
        """ The confirm page comes back with a date to fix: what it warned about is still there to read. """
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            'view_events', 'view_hidden_event', 'approve_event')))
        event = event_at(State.REQUESTED, lnl_contact=self.user)  # no client, which confirming warns about
        url = reverse('events:approve', args=[event.pk])
        warned = self.client.get(url).context['cautions']
        self.assertTrue(warned)
        start = timezone.localtime(event.datetime_start)
        end = start - datetime.timedelta(hours=1)  # its own day too: just after midnight that is the day before
        back = self.client.post(url, {
            'description': '', 'internal_notes': '', 'org': '', 'billing_org': '', 'lnl_contact': self.user.pk,
            'datetime_start_0': start.date(), 'datetime_start_1': start.time(),
            'datetime_end_0': end.date(), 'datetime_end_1': end.time()})
        self.assertIn('datetime_end', back.context['form'].errors)
        self.assertEqual([c.text for c in back.context['cautions']], [c.text for c in warned])


class LastYearTests(ViewTestCase):
    """A day in the year 9999 is refused."""

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def test_a_calendar_note(self):
        row = {'notes-TOTAL_FORMS': 1, 'notes-INITIAL_FORMS': 0, 'notes-0-title': 'No classes',
               'notes-0-start': '2027-03-01', 'notes-0-end': '9999-12-31', 'notes-0-audience': 'public'}
        response = self.client.post(reverse('events:calendar-note-new'), row)
        self.assertContains(response, 'Check the year.')
        self.assertFalse(CalendarNote.objects.filter(title='No classes').exists())

    def test_a_copy(self):
        event = event_at(State.CONFIRMED)
        url = reverse('events:duplicate', args=[event.pk])
        form = self.client.get(url).context['form']
        data = {name: form[name].value() for name in form.fields if form[name].value() not in (None, False)}
        for more in ({}, {'repeat': 7, 'count': 30}):
            response = self.client.post(url, {**data, 'date': '9999-12-01', **more})
            self.assertContains(response, 'Check the year.')
        self.assertEqual(Event2019.objects.count(), 1)


class ProjectionChoiceTests(ViewTestCase):
    def test_only_the_switch_s_own_choices_are_kept(self):
        """ Anything else in the address is left out of the cookie. """
        self.user.is_superuser = True
        self.user.save()
        for page in (reverse('events:list'), reverse('events:calendar')):
            for typed in ('\U0001f3a4', 'zz'):
                self.assertNotIn('projection', self.client.get(page, {'projection': typed}).cookies)
            self.assertEqual(self.client.get(page, {'projection': 'only'}).cookies['projection'].value, 'only')
            self.client.cookies.clear()
            self.client.force_login(self.user)


class WorkdayFormTests(ViewTestCase):
    def test_a_form_filled_out_by_nobody_on_record(self):
        """ A worktag an officer typed in the admin leaves no name. """
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'edit_org_billing')))
        event = event_at(State.REVIEWED, worktag='1111-AG', workday_fund=810)
        Billing.objects.create(event=event, date_billed=timezone.localdate(), amount=10)
        page = self.client.get(reverse('events:worktag-form', args=[event.pk]))
        self.assertContains(page, 'filled out by someone.')


class WorkorderButtonTests(ViewTestCase):
    def test_only_whoever_can_open_the_workorder_has_a_button_for_it(self):
        """ My workorders has none for anyone, and a former member's My events none to a page that refuses them. """
        event = event_at(State.CONFIRMED, contact=self.user)
        LeadFactory.create(event=event, crew_chief=self.user)
        workorder = reverse('events:pdf', args=[event.pk])
        for page in (reverse('my:workorders'), reverse('my:events')):
            response = self.client.get(page)
            self.assertContains(response, event.event_name)
            self.assertNotContains(response, workorder)
        self.assertEqual(self.client.get(workorder).status_code, 403)
        self.user.user_permissions.add(Permission.objects.get(codename='view_event_reports'))
        self.assertContains(self.client.get(reverse('my:events')), workorder)
        self.assertNotContains(self.client.get(reverse('my:workorders')), workorder)


class QuoteAcceptedTests(ViewTestCase):
    def test_only_an_event_still_to_confirm_asks_to_be_confirmed(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=(
            'view_events', 'view_hidden_event', 'send_event_documents')))
        for state, asked in ((State.REQUESTED, True), (State.CONFIRMED, False)):
            quote = Document.objects.create(event=event_at(state), kind=Document.Kind.QUOTE, version=1, total=10,
                                            file='quote.pdf')
            url = reverse('events:accept-quote', args=[quote.pk])
            self.assertEqual('until an officer confirms it' in self.client.get(url).content.decode(), asked)
            answer = self.client.post(url, {'who': 'Pat', 'note': ''})
            said = str(list(get_messages(answer.wsgi_request))[-1])
            self.assertTrue(said.startswith('Recorded. Exec have been told.'), said)
            self.assertEqual('Confirm the event' in said, asked)


class TransferButtonTests(ViewTestCase):
    def test_the_client_page_offers_a_transfer_to_whoever_may_start_one(self):
        """ A client's own people while it isn't locked, and an officer who may transfer any client always. """
        org = OrgFactory.create(user_in_charge=self.user)
        page, transfer = reverse('orgs:detail', args=[org.pk]), reverse('my:org-transfer', args=[org.pk])
        officer = UserFactory.create(is_superuser=False)
        officer.user_permissions.add(*Permission.objects.filter(codename__in=('view_org', 'transfer_org_ownership')))
        for locked, reader, may in ((False, self.user, True), (False, officer, True), (True, self.user, False),
                                    (True, officer, True)):
            Organization.objects.filter(pk=org.pk).update(locked=locked)
            self.client.force_login(reader)
            self.assertEqual(self.client.get(transfer).status_code, 200 if may else 403, (locked, may))
            self.assertEqual('href="%s"' % transfer in self.client.get(page).content.decode(), may, (locked, may))


class OldEventFormTests(ViewTestCase):
    def test_each_copy_button_beside_a_time_does_something(self):
        """ The 2012 form draws a button beside its start and one beside its end, and the page's script answers both. """
        self.user.is_superuser = True
        self.user.save()
        page = self.client.get(reverse('events:edit', args=[EventFactory.create().pk])).content.decode()
        buttons = re.findall(r'id="(samedate[0-9]+)"', page)
        self.assertEqual(len(buttons), 2)
        for button in buttons:
            self.assertIn('"#%s"' % button, page)
