"""Who opens each address of analytics, the old addresses of the reports that were finance's, and what
``load_analytics_choices`` refuses from a file."""
import io
import json
import os
import tempfile
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import Client
from django.urls import reverse

from analytics.models import ChargeChoice, ChargeKind, ChargeRule
from analytics.reports import REPORTS
from analytics.tests.util import PageShows
from analytics.views import TABS
from data.tests.util import ViewTestCase
from events.models import ClientCategory, EventArbitrary

SEE, EDIT, BOOKS = 'view_analytics', 'edit_analytics', 'view_subledger'


class AccessTests(PageShows, ViewTestCase):

    def setUp(self):
        super().setUp()
        self.odd = EventArbitrary.objects.create(event=self.film, key_name='Something odd', key_value=Decimal('25'))
        self.charge = reverse('analytics:charge', args=['oneoff', self.odd.pk])

    def addresses(self):
        """Every address with what it is asked for, and the permissions that each open it alone."""
        for key, tab in TABS.items():
            address = reverse('analytics:charts' if key == 'overview' else 'analytics:%s' % key)
            yield address, {}, {SEE}
            for chart in tab.CHARTS:
                if not chart.permission:  # the rest are below: a page that opens may still not have them
                    yield address, {'csv': chart.key}, {SEE}
        yield reverse('analytics:reports'), {}, {SEE, BOOKS}
        yield reverse('analytics:workbook'), {}, {SEE}
        for slug, listed in REPORTS.items():
            for params in ({}, {'format': 'csv'}):
                # One that asks for a permission of its own opens for no single permission.
                alone = set() if listed.permission else {SEE, BOOKS} if listed.books else {SEE}
                yield reverse('analytics:report', args=[slug]), params, alone
        # Sorting charges takes seeing analytics too, so neither opens for one permission.
        yield reverse('analytics:charges'), {}, set()
        yield self.charge, {}, set()
        for model, name in (('milestone', 'milestone'), ('chargekind', 'chargekind'), ('equipmenttype', 'equipmenttype'),
                            ('chargerule', 'chargerule')):
            yield reverse('admin:analytics_%s_changelist' % model), {}, {'view_' + name}

    def test_each_address_opens_for_its_own_permissions_and_nobody_else(self):
        readers = [(), *((name,) for name in (
            SEE, EDIT, BOOKS, 'view_events', 'view_hidden_event', 'view_event_billing', 'view_milestone', 'view_chargekind',
            'view_equipmenttype', 'view_chargerule'))]
        for names in readers:
            self.user.user_permissions.clear()
            self.allow(*names)
            for address, params, opens in self.addresses():
                with self.subTest(names=names, address=address, params=params):
                    self.assertEqual(self.client.get(address, params).status_code, 200 if opens & set(names) else 403)

    def test_someone_not_signed_in_is_sent_to_sign_in_and_a_superuser_opens_everything(self):
        nobody, chief = Client(), Client()
        chief.force_login(get_user_model().objects.create_superuser('chief', 'chief@example.com', '12345', onboarded=True))
        for address, params, _ in self.addresses():
            with self.subTest(address=address, params=params):
                self.assertIn('login', nobody.get(address, params)['Location'])
                self.assertEqual(chief.get(address, params).status_code, 200)

    def test_the_list_of_rules_reads_as_words(self):
        self.allow('view_chargerule')
        kind = ChargeKind.objects.first()
        for pattern in ('example lamp|example cable', 'example (fee|surcharge)'):
            ChargeRule.objects.create(pattern=pattern, kind=kind)
        page = self.client.get(reverse('admin:analytics_chargerule_changelist'))
        for words in ('example lamp, example cable', 'example (fee|surcharge)', 'Any name', 'Only below zero'):
            self.assertContains(page, words)

    def test_the_old_addresses_open_nothing_by_themselves(self):
        old = [reverse('finance:report', args=[slug]) for slug in ('activity', 'work-split')]
        for names, status in (((), 403), ((SEE,), 403), ((BOOKS,), 302)):
            self.user.user_permissions.clear()
            self.allow(*names)
            for address in old:
                self.assertEqual(self.client.get(address).status_code, status, (names, address))

    def test_a_charge_is_changed_only_by_whoever_may_and_only_from_the_site(self):
        said = {'kind': ChargeKind.objects.get(name='Film rights').pk, 'split_note': ''}
        for names in ((), (SEE,), (EDIT,), (BOOKS,)):
            self.user.user_permissions.clear()
            self.allow(*names)
            for data in (said, {'rules': '1'}):
                self.assertEqual(self.client.post(self.charge, data).status_code, 403, names)
        self.user.user_permissions.clear()
        self.allow(SEE, EDIT)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        self.assertEqual(strict.post(self.charge, said).status_code, 403)
        self.client.get(self.charge, dict(said, rules='1'))
        self.assertFalse(ChargeChoice.objects.exists())
        self.assertEqual(self.client.post(self.charge, said).status_code, 302)
        self.client.get(self.charge, {'rules': '1'})
        self.assertTrue(ChargeChoice.objects.exists())


class LoadedRuleTests(ViewTestCase):

    def test_a_pattern_that_cant_be_read_is_refused_and_nothing_is_saved(self):
        good = {'pattern': 'example gala', 'kind': 'Film rights'}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'choices.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'client_types': [], 'rules': [good, dict(good, pattern='example (')]}, f)
            with self.assertRaisesMessage(CommandError, "isn't a regular expression"):
                call_command('load_analytics_choices', path, stdout=io.StringIO())
        self.assertFalse(ChargeRule.objects.filter(pattern__startswith='example').exists())

    def test_an_older_files_kind_is_found_by_purpose_even_when_renamed(self):
        ChargeKind.objects.filter(purpose=ChargeKind.Purpose.HIRED).update(name='Gear rented for a show')
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'choices.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'client_types': [], 'rules': [{'pattern': 'example truss', 'kind': 'Hired in'}]}, f)
            call_command('load_analytics_choices', path, stdout=io.StringIO())
        self.assertEqual(ChargeRule.objects.get(pattern='example truss').kind.purpose, ChargeKind.Purpose.HIRED)

    def test_a_file_that_cant_be_followed_says_why(self):
        ClientCategory.objects.filter(counts_as='external').update(counts_as='')
        external = {'client': 'Example Theater', 'type': 'External'}
        for loaded, said in (([], "Couldn't read"), ({'client_types': [{'client': 'Example Theater'}]}, "Couldn't read"),
                             ({'client_types': [external]}, 'No client category counts as: External')):
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, 'choices.json')
                with open(path, 'w', encoding='utf-8') as f:
                    json.dump(loaded, f)
                with self.assertRaisesMessage(CommandError, said):
                    call_command('load_analytics_choices', path, stdout=io.StringIO())
