"""A client's type: the list, the rule finance reads, and setting it on the client's page, or for one event on
the event's."""
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.copying import What, copy_event
from events.models import ClientGroup, ClientType, Organization
from finance.models import (TYPE_FROM_CLIENT_FUND, TYPE_FROM_EVENT, TYPE_FROM_EVENT_FUND, TYPE_FROM_HAND, TYPE_FROM_LNL_OWN,
                            TYPE_FROM_LOADED, TYPE_FROM_NOTHING, MultiBilling, changes_client_type,
                            client_type_answer, client_type_for, client_type_for_multibill, org_client_type,
                            client_type_of_fund, reset_finance_cache)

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

    def test_a_type_set_on_the_event_beats_the_clients(self):
        self.org.set_client_type(seeded('Department'))
        self.event.workday_fund = 110
        self.event.client_type_override = seeded('Student organization')
        self.event.client_type_reason = 'Paid from the student fund this once'
        self.event.save()
        answer = client_type_answer(self.event)
        self.assertEqual((answer.group, answer.type, answer.source),
                         (ClientGroup.STUDENT_ORG, seeded('Student organization'), TYPE_FROM_EVENT))
        self.assertEqual(client_type_for(self.event), ClientGroup.STUDENT_ORG)

    def test_lnl_own_beats_a_type_set_on_the_event(self):
        self.event.client_type_override = seeded('Department')
        self.event.lnl_own = True
        self.event.save()
        self.assertEqual(client_type_answer(self.event).source, TYPE_FROM_LNL_OWN)

    def test_the_fund_rule(self):
        self.assertEqual((client_type_of_fund(810), client_type_of_fund(110), client_type_of_fund(None)),
                         (ClientGroup.STUDENT_ORG, ClientGroup.DEPARTMENT, ClientGroup.UNKNOWN))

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


class EventClientTypeTests(ViewTestCase):
    """One event counted as another type than its client, set on the event's page."""

    def setUp(self):
        super().setUp()
        reset_finance_cache('client_types')
        self.addCleanup(reset_finance_cache, 'client_types')
        self.org = OrgFactory.create(name='Physics Department', workday_fund=110)
        self.event = Event2019Factory.create(event_name='Physics Show', billing_org=self.org)
        self.url = reverse('events:client-type', args=[self.event.pk])
        for codename in ('view_events', 'view_event_billing'):
            self.grant(codename)

    def grant(self, codename):
        self.user.user_permissions.add(Permission.objects.get(codename=codename))
        self.user = type(self.user).objects.get(pk=self.user.pk)

    def post(self, client_type, reason=''):
        return self.client.post(self.url, {'counts-client_type': client_type.pk if client_type else '',
                                           'counts-reason': reason})

    def test_either_permission_sets_it(self):
        student = seeded('Student organization')
        for codename in ('edit_event_fund', 'edit_analytics'):
            self.user.user_permissions.clear()
            for needed in ('view_events', 'view_event_billing', codename):
                self.grant(needed)
            page = self.client.get(self.event.get_absolute_url())
            self.assertContains(page, self.url, msg_prefix=codename)
            self.assertRedirects(self.post(student, 'Paid from the student fund'), self.event.get_absolute_url(),
                                 fetch_redirect_response=False)
            self.event.refresh_from_db()
            self.assertEqual((self.event.client_type_override, self.event.client_type_reason),
                             (student, 'Paid from the student fund'))
            self.post(None)
            self.event.refresh_from_db()
            self.assertEqual((self.event.client_type_override, self.event.client_type_reason), (None, ''))

    def test_seeing_billing_isnt_enough(self):
        self.grant('show_org_billing')
        page = self.client.get(self.event.get_absolute_url())
        self.assertContains(page, 'Counts as')
        self.assertNotContains(page, self.url)
        self.assertEqual(self.post(seeded('Student organization'), 'x').status_code, 403)

    def test_a_reason_is_needed(self):
        self.grant('edit_event_fund')
        self.post(seeded('Student organization'))
        self.event.refresh_from_db()
        self.assertIsNone(self.event.client_type_override)

    def test_not_on_lnl_own_and_lnl_owns_type_isnt_offered(self):
        self.grant('edit_event_fund')
        page = self.client.get(self.event.get_absolute_url())
        self.assertNotIn(seeded("LNL's own"), page.context['event_type_form'].fields['client_type'].queryset)
        self.post(seeded("LNL's own"), 'ours')
        self.event.refresh_from_db()
        self.assertIsNone(self.event.client_type_override)
        self.event.lnl_own = True
        self.event.save()
        self.post(seeded('Student organization'), 'x')
        self.event.refresh_from_db()
        self.assertIsNone(self.event.client_type_override)

    def test_the_page_says_where_it_came_from(self):
        self.grant('edit_event_fund')
        self.post(seeded('Student organization'), 'Paid from the student fund')
        page = self.client.get(self.event.get_absolute_url())
        self.assertContains(page, 'Set on this event: Paid from the student fund')

    def test_a_copy_keeps_it(self):
        self.event.client_type_override = seeded('Student organization')
        self.event.client_type_reason = 'Paid from the student fund'
        self.event.save()
        copy = copy_event(self.event, 7, What(), self.user)
        self.assertEqual((copy.client_type_override, copy.client_type_reason),
                         (seeded('Student organization'), 'Paid from the student fund'))
