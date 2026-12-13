"""A client's type: the list, the rule finance reads, and setting it on the client's page."""
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.models import ClientGroup, ClientType, Organization
from finance.models import (TYPE_FROM_CLIENT_FUND, TYPE_FROM_EVENT_FUND, TYPE_FROM_HAND, TYPE_FROM_LNL_OWN,
                            TYPE_FROM_LOADED, TYPE_FROM_NOTHING, MultiBilling, changes_client_type,
                            client_type_answer, client_type_for, client_type_for_multibill, org_client_type,
                            reset_finance_cache)

from .generators import Event2019Factory, OrgFactory


def seeded(name):
    return ClientType.objects.get(name=name)


class ClientTypeRuleTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        reset_finance_cache('client_types')
        self.addCleanup(reset_finance_cache, 'client_types')
        self.org = OrgFactory.create(name='Chess Club')
        self.event = Event2019Factory.create(event_name='Chess night', billing_org=self.org)

    def test_the_seeded_types(self):
        self.assertEqual(ClientType.for_purpose(ClientGroup.STUDENT_ORG), seeded('Student organization'))
        self.assertEqual(ClientType.for_purpose(ClientGroup.DEPARTMENT), seeded('Department'))
        self.assertEqual(ClientType.for_purpose(ClientGroup.INTERNAL), seeded("LNL's own"))
        self.assertEqual(seeded('External').group, ClientGroup.DEPARTMENT)
        self.assertEqual(seeded("Can't be placed").group, ClientGroup.UNKNOWN)

    def test_one_type_for_each_purpose_in_its_own_group(self):
        with self.assertRaises(ValidationError):
            ClientType(name='Another', group=ClientGroup.DEPARTMENT, purpose=ClientGroup.DEPARTMENT).full_clean()
        with self.assertRaises(ValidationError):
            ClientType(name='Odd', group=ClientGroup.UNKNOWN, purpose=ClientGroup.STUDENT_ORG).full_clean()

    def test_nothing_on_file_is_unknown(self):
        answer = client_type_answer(self.event)
        self.assertEqual((answer.group, answer.type, answer.source), (ClientGroup.UNKNOWN, None, TYPE_FROM_NOTHING))

    def test_the_clients_fund(self):
        self.org.workday_fund = 810
        self.org.save()
        answer = client_type_answer(self.event)
        self.assertEqual((answer.group, answer.type, answer.source),
                         (ClientGroup.STUDENT_ORG, seeded('Student organization'), TYPE_FROM_CLIENT_FUND))

    def test_the_events_own_fund_beats_the_clients(self):
        self.org.workday_fund = 810
        self.org.save()
        self.event.workday_fund = 110
        self.event.save()
        answer = client_type_answer(self.event)
        self.assertEqual((answer.group, answer.source), (ClientGroup.DEPARTMENT, TYPE_FROM_EVENT_FUND))

    def test_a_type_on_the_client_beats_every_fund(self):
        self.org.workday_fund = 810
        self.org.save()
        self.event.workday_fund = 810
        self.event.save()
        self.org.set_client_type(seeded('Department'))
        answer = client_type_answer(self.event)
        self.assertEqual((answer.group, answer.type, answer.source),
                         (ClientGroup.DEPARTMENT, seeded('Department'), TYPE_FROM_HAND))
        self.assertEqual(client_type_for(self.event), ClientGroup.DEPARTMENT)

    def test_a_loaded_type_says_so(self):
        self.org.set_client_type(seeded('External'), Organization.TYPE_LOADED)
        answer = client_type_answer(self.event)
        self.assertEqual((answer.group, answer.type, answer.source),
                         (ClientGroup.DEPARTMENT, seeded('External'), TYPE_FROM_LOADED))

    def test_lnl_own_beats_everything(self):
        self.org.set_client_type(seeded('Department'))
        self.event.lnl_own = True
        self.event.save()
        answer = client_type_answer(self.event)
        self.assertEqual((answer.group, answer.type, answer.source),
                         (ClientGroup.INTERNAL, seeded("LNL's own"), TYPE_FROM_LNL_OWN))

    def test_clearing_the_type_goes_back_to_the_fund(self):
        self.org.workday_fund = 110
        self.org.save()
        self.org.set_client_type(seeded('Student organization'))
        self.assertEqual(client_type_for(self.event), ClientGroup.STUDENT_ORG)
        self.org.set_client_type(None)
        self.assertEqual(self.org.client_type_source, '')
        self.assertEqual(client_type_for(self.event), ClientGroup.DEPARTMENT)

    def test_without_a_payer_the_first_client(self):
        event = Event2019Factory.create(event_name='No payer')
        event.org.add(self.org)
        self.org.set_client_type(seeded('External'))
        self.assertEqual(client_type_answer(event).type, seeded('External'))

    def test_a_multibill_goes_by_its_bill_tos_type(self):
        self.org.workday_fund = 810
        self.org.save()
        bill = MultiBilling.objects.create(date_billed='2026-09-01', amount=100, org=self.org)
        bill.events.add(self.event)
        self.assertEqual(client_type_for_multibill(bill), ClientGroup.STUDENT_ORG)
        self.org.set_client_type(seeded('Department'))
        self.assertEqual(client_type_for_multibill(bill), ClientGroup.DEPARTMENT)

    def test_a_type_another_worker_made_is_still_found(self):
        reset_finance_cache('client_types')
        org_client_type(self.org)
        made = ClientType.objects.bulk_create([ClientType(name='Alumni', group=ClientGroup.DEPARTMENT)])[0]
        Organization.objects.filter(pk=self.org.pk).update(client_type=made, client_type_source='hand')
        self.org.refresh_from_db()
        self.assertEqual(org_client_type(self.org).type.name, 'Alumni')

    def test_a_new_fund_cant_switch_a_client_with_no_type(self):
        self.org.workday_fund = 810
        self.org.save()
        self.assertTrue(changes_client_type(self.org, 110))
        self.assertFalse(changes_client_type(self.org, 810))

    def test_a_client_with_a_type_takes_any_fund(self):
        self.org.workday_fund = 810
        self.org.save()
        self.org.set_client_type(seeded('Department'))
        self.assertFalse(changes_client_type(self.org, 110))


class ClientTypePageTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        reset_finance_cache('client_types')
        self.addCleanup(reset_finance_cache, 'client_types')
        self.org = OrgFactory.create(name='Robotics Club', workday_fund=810)
        self.url = reverse('orgs:client-type', args=[self.org.pk])
        self.user.user_permissions.add(Permission.objects.get(codename='view_org'))

    def grant(self, codename):
        self.user.user_permissions.add(Permission.objects.get(codename=codename))

    def test_officers_who_see_billing_see_the_type(self):
        page = self.client.get(self.org.get_absolute_url())
        self.assertNotContains(page, 'Client type')
        self.grant('show_org_billing')
        page = self.client.get(self.org.get_absolute_url())
        self.assertContains(page, "The client&#x27;s Workday fund")
        self.assertNotContains(page, self.url)

    def test_setting_and_clearing_it(self):
        self.grant('edit_analytics')
        self.assertContains(self.client.get(self.org.get_absolute_url()), self.url)
        department = seeded('Department')
        self.assertRedirects(self.client.post(self.url, {'client_type': department.pk}), self.org.get_absolute_url())
        self.org.refresh_from_db()
        self.assertEqual((self.org.client_type, self.org.client_type_source), (department, 'hand'))
        self.assertRedirects(self.client.post(self.url, {'client_type': ''}), self.org.get_absolute_url())
        self.org.refresh_from_db()
        self.assertEqual((self.org.client_type, self.org.client_type_source), (None, ''))

    def test_saving_a_loaded_type_marks_it_looked_at(self):
        self.grant('edit_analytics')
        external = seeded('External')
        self.org.set_client_type(external, Organization.TYPE_LOADED)
        self.client.post(self.url, {'client_type': external.pk})
        self.org.refresh_from_db()
        self.assertEqual(self.org.client_type_source, 'hand')

    def test_a_clients_own_people_cant_set_it(self):
        """Its people may edit its billing on the client, but how it is counted is for officers."""
        self.org.user_in_charge = self.user
        self.org.save()
        self.org.associated_users.add(self.user)
        self.assertTrue(self.user.has_perm('events.edit_org_billing', self.org))
        self.assertEqual(self.client.post(self.url, {'client_type': seeded('Department').pk}).status_code, 403)
        self.org.refresh_from_db()
        self.assertIsNone(self.org.client_type)

    def test_editing_billing_isnt_enough(self):
        self.grant('edit_org_billing')
        self.assertNotContains(self.client.get(self.org.get_absolute_url()), self.url)
        self.assertEqual(self.client.post(self.url, {'client_type': ''}).status_code, 403)

    def test_only_by_post(self):
        self.grant('edit_analytics')
        self.assertEqual(self.client.get(self.url).status_code, 405)
