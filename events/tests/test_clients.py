"""Client categories, the warnings they give, and the Clients page."""
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import clients
from events.models import BaseEvent, ClientCategory
from events.states import State
from finance.models import reset_finance_cache

from .generators import Event2019Factory, OrgFactory


class ClientCategoryTests(ViewTestCase):
    """Categories, the SGA warning they drive, and the Clients page's filters."""

    def setUp(self):
        super().setUp()
        # Finance keeps the categories in memory for a minute, past the end of a test that makes one
        reset_finance_cache('client_categories')
        self.addCleanup(reset_finance_cache, 'client_categories')
        self.student_org = ClientCategory.objects.get(name='WPI Student Organization')
        self.org = OrgFactory.create(name='Masque', category=self.student_org, workday_fund=810)

    def test_a_student_org_payer_without_sga_is_warned_of(self):
        event = Event2019Factory.create(billing_org=self.org)
        self.assertIn("isn't SGA-funded", clients.sga_warning(event))
        event.is_sga_funded = True
        self.assertIsNone(clients.sga_warning(event))
        event.is_sga_funded, event.lnl_own = False, True
        self.assertIsNone(clients.sga_warning(event))

    def test_sga_funded_for_a_client_sga_doesnt_pay_for_is_warned_of(self):
        department = OrgFactory.create(name='A department', category=ClientCategory.objects.get(name='WPI Department'))
        event = Event2019Factory.create(billing_org=department)
        self.assertIsNone(clients.sga_warning(event))
        event.is_sga_funded = True
        self.assertIn('untick SGA-funded', clients.sga_warning(event))
        event.lnl_own = True
        self.assertIsNone(clients.sga_warning(event))
        # A payer with neither category nor fund can't be judged either way
        event.lnl_own, event.billing_org = False, OrgFactory.create(name='Unsorted', category=None)
        for event.is_sga_funded in (True, False):
            self.assertIsNone(clients.sga_warning(event))

    def test_what_a_client_counts_as_decides_who_is_a_student_organization(self):
        counts = ClientCategory.CountsAs
        clubs, plain = (ClientCategory.objects.create(name=name, counts_as=value) for name, value in (
            ('Clubs', counts.STUDENT_ORG), ('Sorted by fund', '')))
        department = ClientCategory.objects.get(name='WPI Department')
        funded = ClientCategory.objects.create(name='Funded', counts_as=department.counts_as, expects_sga_funding=True)
        payer = OrgFactory.create(name='Chess')
        for payer.category, payer.workday_fund, warned in ((clubs, None, 'is down as Clubs'), (department, 810, None), (plain, 160, None),
                                       (funded, None, 'is down as Funded'),
                                       (plain, 810, 'counts as a student organization'),
                                       (None, 810, 'counts as a student organization'), (None, 160, None)):
            event = Event2019Factory.create(billing_org=payer)
            said = clients.sga_warning(event)
            self.assertEqual(said and said.split(',')[0], warned and 'Chess %s' % warned, (payer.category, payer.workday_fund))
            if warned:
                event.is_sga_funded = True
                self.assertIsNone(clients.sga_warning(event))

    def test_confirming_warns_but_goes_ahead(self):
        from events.workflow import warnings_for
        department = OrgFactory.create(name='A department', category=ClientCategory.objects.get(name='WPI Department'))
        for payer, funded in ((self.org, False), (department, True)):
            event = Event2019Factory.create(billing_org=payer, is_sga_funded=funded, state=State.REQUESTED)
            found = [caution for caution in warnings_for(event, State.CONFIRMED) if 'SGA' in caution.text]
            self.assertEqual(len(found), 1)
            self.assertFalse(found[0].reason)

    def test_a_review_warns_of_it_and_of_a_payer_chosen_on_its_page(self):
        self.user.is_superuser = True
        self.user.save()
        past = timezone.now() - timezone.timedelta(days=3)
        for payer, on_page in ((self.org, True), (None, False)):
            event = Event2019Factory.create(billing_org=payer, state=State.HAPPENED, datetime_start=past, datetime_end=past)
            url = reverse('events:review', args=[event.pk])
            page = self.client.get(url)
            self.assertEqual('Masque is down as' in page.content.decode(), on_page)
            form = page.context['formset']
            answer = self.client.post(url, {'opened': form.opened_with, 'org': '|%d|' % self.org.pk, 'note': 'Fine',
                                            'billing_org': self.org.pk, 'internal_notes': ''}, follow=True)
            self.assertEqual(BaseEvent.objects.get(pk=event.pk).state, State.REVIEWED)
            said = [str(message) for message in answer.context['messages'] if "isn't SGA-funded" in str(message)]
            self.assertEqual(len(said), 0 if on_page else 1)

    def test_the_event_page_warns_whoever_sets_sga(self):
        self.user.is_superuser = True
        self.user.save()
        event = Event2019Factory.create(billing_org=self.org)
        self.assertContains(self.client.get(reverse('events:detail', args=[event.pk])), "tick SGA-funded")

    def test_a_category_that_disagrees_with_the_fund_is_flagged(self):
        self.assertIsNone(clients.fund_mismatch(self.org))
        self.org.workday_fund = 110
        self.assertIn('Finance counts it as a student organization, from the category', clients.fund_mismatch(self.org))
        self.org.category = ClientCategory.objects.get(name='WPI Department')
        self.assertIsNone(clients.fund_mismatch(self.org))
        self.org.workday_fund = 810
        self.assertIn('Finance counts it as a department, from the category', clients.fund_mismatch(self.org))
        ClientCategory.objects.update(counts_as='')
        self.org.category.refresh_from_db()
        self.assertIn('Finance counts it as a student organization, from the fund', clients.fund_mismatch(self.org))
        self.org.category = None
        self.assertIsNone(clients.fund_mismatch(self.org))

    def test_a_warning_reads_right_for_any_category(self):
        outside = OrgFactory.create(name='Touring Company', category=ClientCategory.objects.get(name='External'))
        event = Event2019Factory.create(billing_org=outside, is_sga_funded=True)
        self.assertIn('Touring Company is down as External, but', clients.sga_warning(event))

    def test_the_clients_page_filters_by_category(self):
        self.user.is_superuser = True
        self.user.save()
        OrgFactory.create(name='Nobody yet')
        page = self.client.get(reverse('orgs:list'), {'category': self.student_org.pk})
        self.assertContains(page, 'Masque')
        self.assertNotContains(page, 'Nobody yet')
        page = self.client.get(reverse('orgs:list'), {'category': 'none'})
        self.assertContains(page, 'Nobody yet')
        self.assertNotContains(page, 'Masque')

    def test_only_officers_see_archived_clients(self):
        OrgFactory.create(name='Long gone', archived=True)
        self.user.user_permissions.add(Permission.objects.get(codename='view_org'))
        page = self.client.get(reverse('orgs:list'), {'archived': '1'})
        self.assertNotContains(page, 'Long gone')
        self.assertNotContains(page, 'Archived <span')
        self.user.user_permissions.add(Permission.objects.get(codename='deprecate_org'))
        page = self.client.get(reverse('orgs:list'), {'archived': '1'})
        self.assertContains(page, 'Long gone')
        self.assertNotContains(page, 'Masque')


class EventFormClientDetailsTests(ViewTestCase):
    """The details of the picked clients and payer on the event form."""

    def setUp(self):
        super().setUp()
        self.url = reverse('orgs:event-form-details')
        self.club = OrgFactory.create(name='Masque', exec_email='', workday_fund=810, worktag='123-AG')
        self.payer = OrgFactory.create(name='Dean of Students', exec_email='dos@example.com')

    def grant(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def test_needs_the_client_list_permission(self):
        self.assertEqual(self.client.get(self.url, {'clients': self.club.pk}).status_code, 403)

    def test_shows_each_client_and_the_payer_and_flags_a_missing_email(self):
        self.grant('view_org')
        page = self.client.get(self.url, {'clients': '%d,%d' % (self.club.pk, self.payer.pk), 'payer': self.payer.pk})
        self.assertContains(page, 'Masque')
        self.assertContains(page, 'No email on file')
        self.assertContains(page, 'dos@example.com')
        self.assertContains(page, 'Payer', count=1)
        self.assertNotContains(page, '123-AG')  # the worktag is for those who see billing
        self.assertNotContains(page, 'Edit client')
        self.grant('show_org_billing', 'edit_org')
        page = self.client.get(self.url, {'clients': self.club.pk})
        self.assertContains(page, '123-AG')
        self.assertContains(page, 'Edit client')

    def test_the_event_form_has_the_box_for_those_who_see_clients(self):
        self.user.is_superuser = True
        self.user.save()
        self.assertContains(self.client.get(reverse('events:new')), 'id="client-details"')
