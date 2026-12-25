"""What finance and analytics count an event's client as: the order of the rule, and who may change it for one event."""
import importlib
import io
import json
import os
import tempfile

from django.apps import apps
from django.contrib.auth.models import Permission
from django.core.management import CommandError, call_command
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.models import BaseEvent, ClientCategory, Organization
from events.tests.generators import Event2019Factory, OrgFactory
from finance.models import (ClientType, client_type_answer, client_type_for, client_type_for_multibill,
                            reset_finance_cache)


class CountsAsTests(ViewTestCase):

    def setUp(self):
        super().setUp()
        # Finance keeps the categories in memory for a minute, past the end of a test that changes one
        reset_finance_cache('client_categories')
        self.addCleanup(reset_finance_cache, 'client_categories')
        self.student, self.department, self.external, self.lnl = (
            ClientCategory.objects.get(counts_as=value) for value in ('student_org', 'department', 'external', 'internal'))
        self.org = OrgFactory.create(name='Example Club', workday_fund=810)
        self.event = Event2019Factory.create(billing_org=self.org)

    def answer(self):
        answer = client_type_answer(self.event)
        return answer.group, answer.external

    def test_a_category_comes_before_any_fund_and_says_nothing_when_it_has_no_answer(self):
        self.assertEqual(self.answer(), (ClientType.STUDENT_ORG, False))
        self.org.category = self.department
        self.assertEqual(self.answer(), (ClientType.DEPARTMENT, False))
        self.event.workday_fund = 810
        self.assertEqual(self.answer(), (ClientType.DEPARTMENT, False))
        self.org.category = ClientCategory.objects.get(name='Joke/Test')
        self.assertEqual(self.answer(), (ClientType.STUDENT_ORG, False))

    def test_an_outside_client_is_with_the_departments_in_finance_and_marked_as_outside(self):
        self.org.category, self.org.workday_fund = self.external, None
        self.assertEqual(self.answer(), (ClientType.DEPARTMENT, True))

    def test_the_lnl_own_box_beats_everything_and_an_events_own_category_beats_its_clients(self):
        self.org.category = self.student
        self.event.category_override = self.external
        self.assertEqual(self.answer(), (ClientType.DEPARTMENT, True))
        self.event.lnl_own = True
        self.assertEqual(self.answer(), (ClientType.INTERNAL, False))

    def test_a_client_that_is_lnl_itself_makes_its_events_lnls_own(self):
        self.org.category = self.lnl
        self.assertEqual(client_type_for(self.event), ClientType.INTERNAL)

    def test_a_category_for_lnl_itself_that_says_nothing_is_filled_in(self):
        ClientCategory.objects.filter(pk=self.lnl.pk).update(counts_as='')
        importlib.import_module('events.migrations.0101_lnl_itself_counts_as_lnls_own').say(apps, None)
        self.lnl.refresh_from_db()
        self.assertEqual((self.lnl.name, self.lnl.counts_as), ('LNL itself', 'internal'))

    def test_a_multi_bill_goes_by_the_category_of_who_it_is_billed_to(self):
        from finance.models import MultiBilling
        self.org.category = self.department
        self.assertEqual(client_type_for_multibill(MultiBilling(org=self.org)), ClientType.DEPARTMENT)

    def test_changing_what_a_category_counts_as_is_seen_at_once(self):
        self.org.category = self.department
        client_type_for(self.event)
        self.department.counts_as = 'student_org'
        self.department.save()
        self.assertEqual(client_type_for(self.event), ClientType.STUDENT_ORG)

    def test_one_event_is_counted_as_something_else_with_a_reason_by_whoever_sets_its_funding(self):
        address = reverse('events:counts-as', args=[self.event.pk])
        data = {'counts-category': self.external.pk, 'counts-reason': 'Their alumni paid for it'}
        self.assertEqual(self.client.post(address, data).status_code, 403)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_event_fund', 'view_events',
                                                                                'view_hidden_event', 'view_event_billing')))
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])), address)
        self.client.post(address, {'counts-category': self.external.pk})
        self.event.refresh_from_db()
        self.assertIsNone(self.event.category_override)  # no reason, no change
        self.client.post(address, data)
        self.event.refresh_from_db()
        self.assertEqual((self.event.category_override, self.event.category_reason),
                         (self.external, 'Their alumni paid for it'))
        self.assertContains(self.client.get(reverse('events:detail', args=[self.event.pk])),
                            '(set on this event: Their alumni paid for it)')
        BaseEvent.objects.filter(pk=self.event.pk).update(lnl_own=True)  # the reason isn't why it counts as LNL's own
        self.assertNotContains(self.client.get(reverse('events:detail', args=[self.event.pk])), 'Their alumni paid for it')
        BaseEvent.objects.filter(pk=self.event.pk).update(lnl_own=False)
        self.client.post(address, {'counts-category': self.lnl.pk, 'counts-reason': 'x'})
        self.client.post(address, {'counts-category': '', 'counts-reason': 'left over'})
        self.event.refresh_from_db()
        self.assertEqual((self.event.category_override, self.event.category_reason), (None, ''))

    def test_it_is_for_events_the_person_can_open(self):
        address = reverse('events:counts-as', args=[self.event.pk])
        data = {'counts-category': self.external.pk, 'counts-reason': 'Their alumni paid for it'}
        self.event.visibility = 'officers'
        self.event.save()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_event_fund', 'view_events')))
        self.assertEqual(self.client.post(address, data).status_code, 403)
        self.event.refresh_from_db()
        self.assertIsNone(self.event.category_override)
        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        self.assertEqual(self.client.post(address, data).status_code, 302)
        self.event.refresh_from_db()
        self.assertEqual(self.event.category_override, self.external)

    def test_a_client_cant_change_its_own_category(self):
        self.org.user_in_charge = self.user
        self.org.save()
        self.assertEqual(self.client.get(reverse('orgs:edit', args=[self.org.pk])).status_code, 403)
        self.org.category = self.student
        self.org.save()
        self.client.post(reverse('my:org-edit', args=[self.org.pk]), {
            'exec_email': 'club@example.com', 'address': '1 Example Street', 'phone': '(555) 010 0100',
            'associated_users': [str(self.user.pk)], 'category': self.external.pk})
        self.org.refresh_from_db()
        self.assertEqual((self.org.exec_email, self.org.category), ('club@example.com', self.student))


class LoadChoicesTests(ViewTestCase):
    """The command that puts clients in their categories from a private file."""

    def load(self, rows, *flags):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'choices.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'client_types': [{'client': name, 'type': kind} for name, kind in rows]}, f)
            out = io.StringIO()
            call_command('load_analytics_choices', path, *flags, stdout=out)
            return out.getvalue()

    def category(self, name):
        return getattr(Organization.objects.get(name=name).category, 'counts_as', None)

    def test_it_fills_in_clients_with_no_category_and_keeps_what_a_person_chose(self):
        OrgFactory.create(name='Example Theater')
        OrgFactory.create(name='Example Dept', category=ClientCategory.objects.get(counts_as='student_org'))
        rows = [('Example Theater', 'External'), ('Example Dept', 'Department'), ('Nobody', 'Department')]
        self.assertIn('1 client put in a category (nothing saved)', self.load(rows, '--dry-run'))
        self.assertIsNone(self.category('Example Theater'))
        said = self.load(rows)
        self.assertIn('Kept: Example Dept', said)
        self.assertIn('No client called: Nobody', said)
        self.assertEqual((self.category('Example Theater'), self.category('Example Dept')), ('external', 'student_org'))
        self.assertIn('0 clients', self.load(rows))
        self.load(rows, '--replace')
        self.assertEqual(self.category('Example Dept'), 'department')

    def test_it_adds_a_rule_that_goes_by_a_real_name_once(self):
        from analytics.models import ChargeRule
        rule = {'priority': 5, 'match_on': 'event', 'pattern': 'example gala', 'kind': 'LNL gear rented out', 'notes': ''}
        for said in ('1 charge rule added', '0 clients'):
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, 'choices.json')
                with open(path, 'w', encoding='utf-8') as f:
                    json.dump({'client_types': [], 'rules': [rule]}, f)
                out = io.StringIO()
                call_command('load_analytics_choices', path, stdout=out)
                self.assertIn(said, out.getvalue())
        self.assertEqual(ChargeRule.objects.get(event_pattern='example gala').kind.purpose, 'own-gear')

    def test_a_type_nobody_knows_stops_it(self):
        with self.assertRaises(CommandError):
            self.load([('Example Theater', 'Theater')])
