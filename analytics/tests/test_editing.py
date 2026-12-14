"""The pages where people classify: client types, charge lines and splits, rules, equipment types, leaving an event out,
and the "to check" list."""
import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission
from django.urls import reverse

from analytics.models import ChargeClassification, ChargeSplit, ClassificationRule, EquipmentType, EventExclusion
from data.tests.util import ViewTestCase
from events.models import ClientType, EventArbitrary, Organization, Rental
from finance.models import Billing
from finance.tests.test_activity import Catalogue, show, when

TODAY = datetime.date(2026, 12, 8)
EDITING = ('clients', 'review', 'rules', 'rule-new', 'equipment', 'quality')


@mock.patch('django.utils.timezone.localdate', lambda *args: TODAY)
class EditingTests(Catalogue, ViewTestCase):
    def setUp(self):
        super().setUp()
        for codename in ('view_analytics', 'edit_analytics'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        self.build_catalogue()
        self.event = self.book(show('Spring Gala', when(2026, 3, 1), self.student), self.l2)
        self.rental = Rental.objects.create(event=self.event, name='Sound and lighting package',
                                            cost=Decimal('1000.00'))
        self.stored = ChargeClassification.objects.get(rental=self.rental)

    def test_they_need_the_editing_permission(self):
        self.user.user_permissions.remove(Permission.objects.get(codename='edit_analytics'))
        for name in EDITING:
            self.assertEqual(self.client.get(reverse('analytics:%s' % name)).status_code, 403, name)
        self.assertEqual(self.client.post(reverse('analytics:exclude', args=[self.event.pk]),
                                          {'reason': 'x'}).status_code, 403)

    def test_they_draw(self):
        for name in EDITING:
            self.assertOk(self.client.get(reverse('analytics:%s' % name)))
        self.assertOk(self.client.get(reverse('analytics:split', args=['rental', self.rental.pk])))
        self.assertOk(self.client.get(reverse('analytics:rule-edit', args=[ClassificationRule.objects.first().pk])))

    # Clients

    def test_several_client_types_saved_at_once(self):
        department = ClientType.objects.get(name='Department')
        other = Organization.objects.get(pk=self.department.pk)
        self.book(show('Recital', when(2026, 3, 2), other), self.s2)
        response = self.client.post(reverse('analytics:clients'), {
            'type-%s' % self.student.pk: department.pk, 'type-%s' % other.pk: ''})
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual((self.student.client_type, self.student.client_type_source), (department, 'hand'))
        self.assertIsNone(Organization.objects.get(pk=other.pk).client_type)

    def test_a_loaded_type_marked_right(self):
        external = ClientType.objects.get(name='External')
        self.student.set_client_type(external, Organization.TYPE_LOADED)
        self.assertContains(self.client.get(reverse('analytics:clients'), {'show': 'loaded'}), 'This is right')
        data = {'type-%s' % self.student.pk: external.pk, 'right-%s' % self.student.pk: '1'}
        self.client.post(reverse('analytics:clients'), data)
        self.student.refresh_from_db()
        self.assertEqual(self.student.client_type_source, 'hand')

    def test_the_unknown_view(self):
        unplaced = OrgFactoryLike.make('Unplaced Club')
        self.book(show('Mixer', when(2026, 3, 3), unplaced), self.l2)
        page = self.client.get(reverse('analytics:clients'), {'show': 'unknown'})
        self.assertContains(page, 'Unplaced Club')
        self.assertNotContains(page, 'Masque')

    # Charge lines

    def test_saving_a_line_makes_it_a_persons(self):
        prefix = 'rental-%s' % self.rental.pk
        staging = EquipmentType.objects.get(name='Staging')
        self.client.post(reverse('analytics:charge-edit', args=['rental', self.rental.pk]), {
            'action': 'save', prefix + '-kind': self.stored.kind_id, prefix + '-equipment_type': staging.pk})
        self.stored.refresh_from_db()
        self.assertEqual((self.stored.source, self.stored.equipment_type, self.stored.updated_by),
                         ('hand', staging, self.user))

    def test_accepting_a_rules_answer(self):
        self.client.post(reverse('analytics:charge-edit', args=['rental', self.rental.pk]), {'action': 'accept'})
        self.stored.refresh_from_db()
        self.assertEqual((self.stored.source, self.stored.reviewed), ('auto', True))
        rows = self.client.get(reverse('analytics:review'), {'show': 'auto'}).context['rows']
        self.assertNotIn(self.rental.pk, [row['line'].row.pk for row in rows if row['line'].source == 'rental'])

    def test_accept_with_a_box_changed_saves_it(self):
        """The review page's one button accepts the boxes as they were, and saves them when one was changed."""
        prefix = 'rental-%s' % self.rental.pk
        url = reverse('analytics:charge-edit', args=['rental', self.rental.pk])
        self.client.post(url, {'action': 'accept', prefix + '-kind': self.stored.kind_id,
                               prefix + '-equipment_type': self.stored.equipment_type_id})
        self.stored.refresh_from_db()
        self.assertEqual((self.stored.source, self.stored.reviewed), ('auto', True))
        staging = EquipmentType.objects.get(name='Staging')
        self.client.post(url, {'action': 'accept', prefix + '-kind': self.stored.kind_id,
                               prefix + '-equipment_type': staging.pk})
        self.stored.refresh_from_db()
        self.assertEqual((self.stored.source, self.stored.equipment_type), ('hand', staging))

    def test_a_line_never_classified_is_classified_when_saved(self):
        oneoff = EventArbitrary.objects.create(event=self.event, key_name='Gels', key_value=Decimal('5.00'))
        ChargeClassification.objects.filter(oneoff=oneoff).delete()
        self.client.post(reverse('analytics:charge-edit', args=['oneoff', oneoff.pk]), {'action': 'accept'})
        self.assertTrue(ChargeClassification.objects.get(oneoff=oneoff).reviewed)

    def split(self, *rows, note=''):
        data = {'splits-TOTAL_FORMS': str(len(rows)), 'splits-INITIAL_FORMS': '0', 'splits-MIN_NUM_FORMS': '0',
                'splits-MAX_NUM_FORMS': '1000', 'split_note': note}
        for index, (name, amount) in enumerate(rows):
            data['splits-%s-equipment_type' % index] = EquipmentType.objects.get(name=name).pk
            data['splits-%s-amount' % index] = amount
        return self.client.post(reverse('analytics:split', args=['rental', self.rental.pk]), data)

    def test_a_split_that_adds_up(self):
        self.assertEqual(self.split(('Sound and backline', '600.00'), ('Lighting', '400.00')).status_code, 302)
        self.stored.refresh_from_db()
        self.assertEqual(sorted(s.amount for s in self.stored.splits.all()), [Decimal('400.00'), Decimal('600.00')])
        self.assertEqual(self.stored.source, 'hand')

    def test_a_split_that_doesnt_add_up_needs_a_reason(self):
        response = self.split(('Sound and backline', '600.00'), ('Lighting', '300.00'))
        self.assertContains(response, 'Say why to save them anyway')
        self.assertFalse(ChargeSplit.objects.exists())
        self.assertEqual(self.split(('Sound and backline', '600.00'), ('Lighting', '300.00'),
                                    note='The quote included a discount').status_code, 302)
        self.stored.refresh_from_db()
        self.assertEqual(self.stored.split_note, 'The quote included a discount')

    # Rules

    def rule_data(self, **values):
        data = {'priority': '1', 'active': 'on', 'match_on': 'item', 'pattern': 'package', 'applies_to': 'any',
                'kind': self.stored.kind_id, 'equipment_type': EquipmentType.objects.get(name='Staging').pk,
                'notes': 'Staging packages'}
        data.update(values)
        return data

    def test_a_preview_changes_nothing(self):
        response = self.client.post(reverse('analytics:rule-new'), self.rule_data(action='preview'))
        self.assertContains(response, 'Saving this would change 1 line')
        self.assertFalse(ClassificationRule.objects.filter(pattern='package').exists())
        self.stored.refresh_from_db()
        self.assertEqual(self.stored.equipment_type.name, 'Mixed package')

    def test_saving_a_rule_runs_the_rules_but_not_on_a_persons_lines(self):
        hand = Rental.objects.create(event=self.event, name='Stage package', cost=Decimal('50.00'))
        ChargeClassification.objects.filter(rental=hand).update(source='hand')
        self.client.post(reverse('analytics:rule-new'), self.rule_data(action='save'))
        self.stored.refresh_from_db()
        self.assertEqual(self.stored.equipment_type.name, 'Staging')
        self.assertEqual(ChargeClassification.objects.get(rental=hand).equipment_type.name, 'Staging')

    def test_switching_a_rule_off(self):
        rule = ClassificationRule.objects.get(priority=60)
        self.client.post(reverse('analytics:rule-switch', args=[rule.pk]))
        rule.refresh_from_db()
        self.assertFalse(rule.active)

    # Equipment types

    def test_saving_equipment_prices(self):
        queryset = EquipmentType.objects.exclude(purpose__in=('mixed', 'fallback'))
        data = {'form-TOTAL_FORMS': str(queryset.count()), 'form-INITIAL_FORMS': str(queryset.count()),
                'form-MIN_NUM_FORMS': '0', 'form-MAX_NUM_FORMS': '1000'}
        for index, row in enumerate(queryset):
            data.update({'form-%s-id' % index: row.pk, 'form-%s-replace_share' % index: '1.00'})
            if row.name == 'Lighting':
                data.update({'form-%s-purchase_price' % index: '5000', 'form-%s-yearly_upkeep' % index: '200'})
        self.assertEqual(self.client.post(reverse('analytics:equipment'), data).status_code, 302)
        self.assertEqual(EquipmentType.objects.get(name='Lighting').purchase_price, Decimal('5000'))

    # Leaving an event out

    def test_leaving_an_event_out_and_putting_it_back(self):
        url = reverse('analytics:exclude', args=[self.event.pk])
        self.client.post(url, {'reason': ''})
        self.assertFalse(EventExclusion.objects.exists())
        self.client.post(url, {'reason': 'A joke charge'})
        exclusion = EventExclusion.objects.get()
        self.assertEqual((exclusion.reason, exclusion.added_by), ('A joke charge', self.user))
        self.client.post(url, {'action': 'put-back'})
        self.assertFalse(EventExclusion.objects.exists())

    def test_the_event_page_box_is_for_editors(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        page = self.client.get(self.event.get_absolute_url())
        self.assertContains(page, 'Leave out of analytics')
        self.user.user_permissions.remove(Permission.objects.get(codename='edit_analytics'))
        self.user = type(self.user).objects.get(pk=self.user.pk)
        self.assertNotContains(self.client.get(self.event.get_absolute_url()), 'Leave out of analytics')

    # To check

    def test_the_list_finds_what_to_check(self):
        Billing.objects.create(event=self.event, date_billed=datetime.date(2026, 3, 5), amount=Decimal('-5000'))
        page = self.client.get(reverse('analytics:quality'))
        self.assertContains(page, 'Bills far from their price')
        self.assertContains(page, 'Spring Gala')
        self.assertContains(page, 'Mixed packages with no split')
        self.assertContains(page, 'billed ($5,000.00)')
        self.assertIn('Splits that don\'t add up', [item.title for item in page.context['clear']])
        trends = self.client.get(reverse('analytics:trends'), {'from': 2026, 'to': 2026})
        self.assertContains(trends, 'to check</strong>')
        self.assertContains(trends, 'href="%s?from=2026&amp;to=2026"' % reverse('analytics:quality'))


    def test_an_event_counted_as_another_type_is_listed_not_counted(self):
        from analytics import quality
        before = self.client.get(reverse('analytics:quality')).context['total']
        self.event.client_type_override = ClientType.objects.get(name='Department')
        self.event.client_type_reason = 'Run for the department this once'
        self.event.save()
        page = self.client.get(reverse('analytics:quality'))
        self.assertEqual(page.context['total'], before)
        self.assertEqual([item.key for item in page.context['by_eye']][:1], ['overridden'])
        self.assertContains(page, 'Department, over its client: Run for the department this once')
        self.assertTrue(quality.count([item for item in page.context['items'] if item.key == 'overridden']) == 0)


class OrgFactoryLike(object):
    @staticmethod
    def make(name):
        from events.tests.generators import OrgFactory
        return OrgFactory.create(name=name)
