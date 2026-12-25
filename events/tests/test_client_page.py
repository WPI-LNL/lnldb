"""What an event's page and the event lists say to a client and to someone who can't open clients' pages."""
from django.contrib.auth.models import Group, Permission
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events.models import Document, Event2019
from events.progress import next_step
from events.states import State
from finance.models import Billing, MultiBilling

from .generators import Event2019Factory, OrgFactory, UserFactory
from .test_workflow import event_at, priced


def someone(*codenames):
    person = UserFactory.create(is_superuser=False)
    person.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    return person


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
