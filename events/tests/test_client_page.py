"""What an event's page and the event lists say to a client and to someone who can't open clients' pages."""
from django.contrib.auth.models import Group, Permission
from django.core.files.base import ContentFile
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import Document, Event2019, EventGroup
from events.progress import next_step
from events.states import State
from finance.models import Billing, MultiBilling

from .generators import Event2019Factory, LeadFactory, OrgFactory, ServiceInstanceFactory, UserFactory
from .test_workflow import event_at, priced


def someone(*codenames):
    person = UserFactory.create(is_superuser=False)
    person.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    return person


class HeaderTests(ViewTestCase):
    """The top of the event page: the way back, and what happens next."""

    def page(self, person, event):
        self.client.force_login(person)
        return self.client.get(reverse('events:detail', args=[event.pk]))

    def test_the_way_back_is_to_a_page_that_opens(self):
        event = event_at(State.CONFIRMED)
        client, chief = someone(), someone()
        event.org.add(OrgFactory.create(user_in_charge=client))
        LeadFactory.create(event=event, crew_chief=chief)
        self.assertContains(self.page(client, event), '&larr; My requests')
        self.assertContains(self.page(chief, event), '&larr; My events')
        self.assertNotContains(self.page(someone('view_events'), event), '&larr; My ')

    def test_nothing_is_next_once_it_is_settled(self):
        officer = someone('view_events')
        self.assertContains(self.page(officer, event_at(State.CONFIRMED)), 'Next: </span>')
        for state in (State.CLOSED, State.CANCELLED, State.DECLINED):
            with self.subTest(state):
                self.assertNotContains(self.page(officer, event_at(state)), 'Next: </span>')

    def test_a_client_is_offered_edit_services_only_once_something_is_booked(self):
        client, event = someone(), event_at(State.REQUESTED)
        org = OrgFactory.create(user_in_charge=client)
        event.org.add(org)
        event.contact = event.submitted_by = client
        event.save()
        self.assertTrue(client.has_perm('events.edit_event_text', event))
        self.assertFalse(client.has_perm('events.adjust_event_charges', event))
        self.assertFalse(self.page(client, event).context['edits_services'])
        ServiceInstanceFactory.create(event=event)
        self.assertTrue(self.page(client, event).context['edits_services'])


class ClientsBillTests(ViewTestCase):
    """A reviewed event, read by the one in charge of its client, one of the client's people, and an officer."""

    def setUp(self):
        super().setUp()
        self.owner, self.friend = someone(), someone()
        self.org = OrgFactory.create(user_in_charge=self.owner)
        self.org.associated_users.add(self.friend)
        self.event = priced(event_at(State.REVIEWED, over=True))
        self.event.org.add(self.org)
        self.officer = someone('view_events', 'view_hidden_event')
        self.officer.groups.add(Group.objects.get_or_create(name='Officer')[0])
        self.form = reverse('events:worktag-form', args=[self.event.pk])

    def reads(self, person):
        """The sentence at the top for this person, and whether the page links to the Workday form."""
        self.client.force_login(person)
        page = self.client.get(reverse('events:detail', args=[self.event.pk]))
        return page.context['next_step'][1], 'href="%s"' % self.form in page.content.decode()

    def opens(self, person):
        self.client.force_login(person)
        return self.client.get(self.form).status_code == 200

    def check(self, owner, friend, link):
        self.assertEqual(self.reads(self.owner), (owner, link))
        self.assertEqual(self.reads(self.friend), (friend, False))
        self.assertEqual((self.opens(self.owner), self.opens(self.friend)), (link, False))
        self.assertEqual(self.reads(self.officer), (next_step(Event2019.objects.get(pk=self.event.pk))[1], False))

    def test_from_the_bill_to_the_money(self):
        preparing = 'LNL is preparing the bill.'
        self.check(preparing, preparing, False)
        bill = Billing.objects.create(event=self.event, date_billed=timezone.localdate(), amount=10,
                                      sent_on=timezone.localdate())
        self.check('Bill sent. Enter your worktag to pay it.', 'Bill sent. Not paid yet.', True)
        Event2019.objects.filter(pk=self.event.pk).update(worktag='1234-AG', workday_fund=810)
        received = 'Worktag received. LNL charges it in Workday next.'
        self.check(received, received, True)
        bill.isd_number, bill.isd_entered_on = 'ISD-0001', timezone.localdate()
        bill.save()
        waiting = 'Waiting for the Internal Service Delivery to be approved in Workday.'
        self.check(waiting, waiting, False)
        bill.date_paid = timezone.localdate()
        bill.save()
        self.check('Paid.', 'Paid.', False)

    def test_a_bill_not_sent_yet_has_no_link(self):
        Billing.objects.create(event=self.event, date_billed=timezone.localdate(), amount=10)
        self.assertEqual(self.reads(self.owner), ('LNL is preparing the bill.', False))

    def test_the_payers_people_read_it_as_clients_too(self):
        owner, friend = someone(), someone()
        payer = OrgFactory.create(user_in_charge=owner)
        payer.associated_users.add(friend)
        Event2019.objects.filter(pk=self.event.pk).update(billing_org=payer)
        for person in (owner, friend):
            self.assertEqual(self.reads(person), ('LNL is preparing the bill.', False))

    def test_the_payers_people_see_the_billing_and_quote(self):
        """Of the event they pay for, on its page and as a PDF, and an old quote. Not of another event, nor is anything
        there for the people of a client that is neither on it nor its payer. A group's quote is for those on every
        event in it."""
        owner, friend, stranger = someone(), someone(), someone()
        payer = OrgFactory.create(user_in_charge=owner)
        payer.associated_users.add(friend)
        OrgFactory.create(user_in_charge=stranger).associated_users.add(stranger)
        group = EventGroup.objects.create(name='Spring Weekend')
        Event2019.objects.filter(pk=self.event.pk).update(billing_org=payer, state=State.CONFIRMED, group=group,
                                                          visibility='officers')
        other = Event2019Factory.create(group=group, visibility='public', state=State.CONFIRMED)
        quote = Document.objects.create(event=self.event, kind=Document.Kind.QUOTE, version=1, total=10)
        quote.file.save('quote.pdf', ContentFile(b'%PDF'))
        whole = Document.objects.create(group=group, kind=Document.Kind.QUOTE, version=1, total=10)
        whole.file.save('quote.pdf', ContentFile(b'%PDF'))
        page = reverse('events:detail', args=[self.event.pk])
        for person, may in ((owner, True), (friend, True), (stranger, False)):
            self.client.force_login(person)
            answer = self.client.get(page)
            self.assertEqual(answer.status_code, 200 if may else 403)
            if may:
                self.assertContains(answer, 'Price breakdown')
                self.assertEqual(answer.context['documents'], [quote])
                self.assertNotIn('counts_as', answer.context)
            pdf = self.client.get(reverse('events:bills:pdf', args=[self.event.pk]))
            if may:
                self.assertRedirects(pdf, quote.private_file_url(), fetch_redirect_response=False)
            else:
                self.assertEqual(pdf.status_code, 403)
            self.assertEqual(self.client.get(quote.private_file_url()).status_code, 200 if may else 403)
            self.assertEqual(self.client.get(whole.private_file_url()).status_code, 403)
            self.assertEqual(self.client.get(reverse('events:bills:pdf', args=[other.pk])).status_code, 403)
            self.assertEqual(self.client.get(reverse('events:detail', args=[other.pk])).status_code, 403)
            for address in ('events:edit', 'events:services', 'events:reprice'):  # they read it and change nothing
                self.assertEqual(self.client.post(reverse(address, args=[self.event.pk])).status_code, 403, address)

    def test_with_only_a_groups_quote_there_is_none_for_someone_on_one_event(self):
        payer = OrgFactory.create(user_in_charge=self.owner)
        group = EventGroup.objects.create(name='Spring Weekend')
        Event2019.objects.filter(pk=self.event.pk).update(billing_org=payer, state=State.CONFIRMED, group=group)
        Event2019Factory.create(group=group, state=State.CONFIRMED)
        quote = Document.objects.create(group=group, kind=Document.Kind.QUOTE, version=1, total=10, file='quote.pdf')
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.get(reverse('events:bills:pdf', args=[self.event.pk])), quote.private_file_url(),
                             target_status_code=403)

    def test_a_bill_with_other_events_on_it(self):
        multi = MultiBilling.objects.create(date_billed=timezone.localdate(), amount=10, org=self.org,
                                            sent_on=timezone.localdate())
        multi.events.add(self.event)
        self.check('Bill sent, with other events on it. Contact the Treasurer to pay it.', 'Bill sent. Not paid yet.',
                   False)

    def test_a_quote_says_how_to_accept_it(self):
        Event2019.objects.filter(pk=self.event.pk).update(state=State.REQUESTED)
        Document.objects.create(event=self.event, kind=Document.Kind.QUOTE, version=1, total=10, file='quote.pdf')
        url = reverse('events:detail', args=[self.event.pk])
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(url), 'To accept it, reply to the email it came in')
        self.officer.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_event_billing', 'send_event_documents')))
        self.client.force_login(self.officer)
        page = self.client.get(url)
        self.assertContains(page, 'Waiting for the client')
        self.assertNotContains(page, 'To accept it')


class ClientsWordsTests(ViewTestCase):
    """Before the review too, a client reads where the event stands and what LNL needs from them, never what officers and
    crew still have to do."""

    def test_every_status_until_the_review(self):
        client, chief = someone(), someone('view_events', 'view_hidden_event')
        payer = OrgFactory.create(user_in_charge=client)
        theirs = {
            (State.EXPECTED, False): "Expected. LNL hasn't agreed to it yet.",
            (State.REQUESTED, False): 'Requested. LNL will get back to you.',
            (State.ACCEPTED, False): 'LNL can do it. Tell us if you want to go ahead.',
            (State.CONFIRMED, False): 'Confirmed. Starts in ',
            (State.CONFIRMED, True): 'Over. LNL works out the bill next.',
            (State.HAPPENED, True): 'Over. LNL works out the bill next.',
            (State.CANCELLED, False): 'Canceled.', (State.DECLINED, False): 'Declined.', (State.CLOSED, True): 'Closed.'}
        for (state, over), words in theirs.items():
            event = priced(event_at(state, over=over))
            LeadFactory.create(event=event, crew_chief=UserFactory.create())
            Event2019.objects.filter(pk=event.pk).update(billing_org=payer)
            if not over:
                event.positions.all().delete()
            address = reverse('events:detail', args=[event.pk])
            self.client.force_login(client)
            page = self.client.get(address)
            self.assertTrue(page.context['next_step'][1].startswith(words), (state, page.context['next_step']))
            self.assertEqual(page.context['tab_flags'], {})
            for todo in ('the first client', 'Needs a CC', 'Needs an officer', 'CC report', 'Needs billing review', 'chief needed', ' due<'):
                self.assertNotContains(page, todo)
            self.client.force_login(chief)
            self.assertEqual(self.client.get(address).context['next_step'], next_step(Event2019.objects.get(pk=event.pk)))

    def test_a_canceled_event_whose_costs_are_billed(self):
        client = someone()
        event = priced(event_at(State.REVIEWED, over=True, costs_billed=True))
        event.org.add(OrgFactory.create(user_in_charge=client))
        self.client.force_login(client)
        page = self.client.get(reverse('events:detail', args=[event.pk]))
        self.assertEqual(page.context['next_step'][1], 'Canceled. LNL is preparing the bill.')

    def test_a_crew_chief_who_is_a_client_too(self):
        """Keeps what they have to do until the review, then reads it as a client, who may be the one to pay."""
        both = someone('view_events', 'view_hidden_event')
        event = priced(event_at(State.HAPPENED, over=True))
        event.org.add(OrgFactory.create(user_in_charge=both))
        LeadFactory.create(event=event, crew_chief=both)
        self.client.force_login(both)
        address = reverse('events:detail', args=[event.pk])
        page = self.client.get(address)
        self.assertEqual(page.context['next_step'], next_step(Event2019.objects.get(pk=event.pk)))
        self.assertIn('reports', page.context['tab_flags'])
        Event2019.objects.filter(pk=event.pk).update(state=State.REVIEWED)
        self.assertEqual(self.client.get(address).context['next_step'][1], 'LNL is preparing the bill.')

    def test_nothing_about_a_price_that_needs_fixing(self):
        client = someone()
        event = event_at(State.REQUESTED)
        event.org.add(OrgFactory.create(user_in_charge=client))
        event.uses_new_discounts, event.pricelist = True, None
        event.save()
        ServiceInstanceFactory.create(event=event)
        address = reverse('events:detail', args=[event.pk])
        for person, seen in ((self.officer(), True), (client, False)):
            self.client.force_login(person)
            self.assertEqual('It has no price list' in self.client.get(address).content.decode(), seen)

    def officer(self):
        return someone('view_events', 'view_hidden_event', 'view_event_billing')


class ClientLinkTests(ViewTestCase):
    def test_a_clients_name_is_a_link_for_whoever_can_open_its_page(self):
        org = OrgFactory.create(name='Drama Club')
        event = Event2019Factory.create(state=State.CONFIRMED, visibility='members', datetime_start=timezone.now()
                                        + timezone.timedelta(days=2), datetime_end=timezone.now() + timezone.timedelta(days=3))
        event.org.add(org)
        reader, member, theirs = someone('view_events'), someone('view_events', 'view_org'), someone('view_events')
        org.associated_users.add(theirs)
        link = reverse('orgs:detail', args=[org.pk])
        for person, may in ((reader, False), (member, True), (theirs, True)):
            self.client.force_login(person)
            self.assertEqual(self.client.get(link).status_code == 200, may)
            for page in (reverse('events:list') + '?status=upcoming', reverse('events:detail', args=[event.pk])):
                answer = self.client.get(page)
                self.assertContains(answer, 'Drama Club')
                self.assertEqual('href="%s"' % link in answer.content.decode(), may, page)

    def test_related_clients_too(self):
        reader = someone()
        org, related = OrgFactory.create(user_in_charge=reader), OrgFactory.create(name='Dance Club')
        org.associated_orgs.add(related)
        self.client.force_login(reader)
        page = self.client.get(reverse('orgs:detail', args=[org.pk]))
        self.assertContains(page, 'Dance Club')
        self.assertNotContains(page, 'href="%s"' % reverse('orgs:detail', args=[related.pk]))
