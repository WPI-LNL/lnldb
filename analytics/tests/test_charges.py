"""What charges are for: the rules, what a person says instead, the two charts of them, and the pages that sort them."""
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from analytics import charges, money
from analytics.models import ChargeChoice, ChargeKind, ChargeRule, EquipmentType
from analytics.tests.util import PageShows, Shows
from data.tests.util import ViewTestCase
from events.copying import charge_copied
from events.models import EventArbitrary, PullItem, Rental
from finance.models import MultiBilling, MultiBillingCharge
from finance.tests.test_activity import TODAY, show, when


class Charges(Shows):
    """An event of this fall with nothing on it yet, and one of last fall."""

    def setUp(self):
        super().setUp()
        self.event = show('Big Fall Show', when(2026, 9, 18), self.student, uses_new_discounts=True)
        self.last = show('Big Last Fall Show', when(2025, 9, 18), self.student, uses_new_discounts=True)

    def rent(self, name, cost, quantity=1, event=None):
        return Rental.objects.create(event=event or self.event, name=name, cost=Decimal(cost), quantity=quantity)

    def charge(self, name, value, event=None):
        return EventArbitrary.objects.create(event=event or self.event, key_name=name, key_value=Decimal(value))

    def found(self):
        return {charge.item: charge for charge in charges.for_page(self.ask())}

    def placed(self, item):
        charge = self.found()[item]
        return charge.kind.name, charge.equipment.name if charge.equipment else None


class RulesTests(Charges, TestCase):

    def test_what_it_was_for_comes_from_the_first_rule_that_says(self):
        self.rent('Truss, 10 ft', '80', 4)
        self.rent('Truck transport', '200')
        self.charge('Rental fee', '30')
        self.charge('Late booking fee', '50')
        self.charge('Rental fee, waived', '-30')
        self.charge('Something odd', '10')
        self.assertEqual(self.placed('Truss, 10 ft'), ('Sub-rentals', 'Rigging, truss and drape'))
        self.assertEqual(self.placed('Truck transport'), ('Rental transport', 'Transport'))
        self.assertEqual(self.placed('Rental fee'), ("LNL's rental fee", None))
        self.assertEqual(self.placed('Late booking fee'), ('Fee or surcharge', None))
        self.assertEqual(self.placed('Something odd'), ('Not placed', None))
        self.assertEqual(self.found()['Truss, 10 ft'].amount, 320)
        self.assertTrue(self.found()['Something odd'].unsure)

    def test_several_sorts_of_gear_are_mixed_unless_they_go_together(self):
        self.rent('Lighting and power package', '500')
        self.rent('Speakers, projector and drape', '900')
        self.rent('A box of bits', '5')
        self.assertEqual(self.placed('Lighting and power package'), ('Sub-rentals', 'Lighting'))
        self.assertEqual(self.placed('Speakers, projector and drape'), ('Sub-rentals', 'Mixed package'))
        self.assertEqual(self.placed('A box of bits'), ('Sub-rentals', 'Not placed'))
        self.assertTrue(self.found()['Speakers, projector and drape'].unsure)

    def test_gear_on_an_event_priced_by_its_gear_is_lnls_own(self):
        kind = self.event.kind.__class__.objects.create(name='Example Rental', priced_by_gear=True)
        self.event.kind = kind
        self.event.save()
        PullItem.objects.create(event=self.event, item='Speaker', quantity=2, unit_price=Decimal('40'), per='rental')
        PullItem.objects.create(event=self.event, item='Free cable', quantity=1)
        self.charge('Delivery of speakers', '25')
        self.assertEqual(self.placed('Speaker'), ("LNL's gear rented out", 'Sound and backline'))
        self.assertEqual(self.found()['Speaker'].amount, 80)
        self.assertEqual(self.placed('Delivery of speakers')[0], "LNL's gear rented out")
        self.assertNotIn('Free cable', self.found())

    def test_a_rule_can_go_by_the_event_and_a_change_shows_at_once(self):
        self.charge('Something odd', '10')
        ChargeRule.objects.create(order=1, event_pattern='^big fall', kind=ChargeKind.objects.get(name='Film rights'))
        self.assertEqual(self.placed('Something odd')[0], 'Film rights')
        self.assertFalse(ChargeChoice.objects.exists())

    def test_a_multi_bills_charge_counts_once_on_its_first_events_day(self):
        bill = MultiBilling.objects.create(date_billed=TODAY, amount=Decimal('500'), org=self.student)
        bill.events.set([self.event, self.last])
        MultiBillingCharge.objects.create(multibilling=bill, kind='rental', description='Stage for both', quantity=1,
                                          unit_price=Decimal('200'), rental_fee_percent=Decimal('15'))
        found = charges.for_page(self.ask())
        self.assertEqual([(charge.source, charge.amount, charge.year) for charge in found],
                         [('rental', Decimal('200.00'), 2026), ('fee', Decimal('30.00'), 2026)])
        self.assertEqual(found[0].equipment.name, 'Staging')

    def test_a_percentage_is_of_its_own_bill_and_more_of_them_ask_nothing_more(self):
        def bill(number):
            event = show('Run %d' % number, when(2026, 9, 1), self.student)
            self.charge('Set of masks', 100 * number, event=event)
            made = MultiBilling.objects.create(date_billed=TODAY, amount=Decimal('500'), org=self.student)
            made.events.set([event])
            MultiBillingCharge.objects.create(multibilling=made, kind='percent', description='Percent %d' % number,
                                              percent=Decimal('10'))

        def ask():
            with CaptureQueriesContext(connection) as queries:
                found = self.found()
            return len(queries), found
        bill(1)
        ask()
        one, _ = ask()
        bill(2)
        bill(3)
        three, found = ask()
        self.assertEqual([found['Percent %d' % number].amount for number in (1, 2, 3)], [10, 20, 30])
        self.assertEqual(three, one)

    def test_canceled_events_and_ones_to_come_have_no_charges(self):
        self.rent('Truss', '10', event=show('Next Month', when(2026, 11, 1), self.student))
        self.rent('Truss', '10', event=show('Called Off', when(2026, 9, 2), self.student, cancelled=True))
        self.assertEqual(self.found(), {})

    def test_a_split_charge_whose_price_changes_later_needs_a_person_again(self):
        odd = self.charge('Something odd', '100')
        lighting = EquipmentType.objects.get(name='Lighting')
        choice = ChargeChoice.objects.create(oneoff=odd, kind=ChargeKind.objects.get(purpose='hired'), equipment=lighting)
        choice.splits.create(equipment=lighting, amount=Decimal('100'))
        self.assertFalse(self.found()['Something odd'].unsure)
        EventArbitrary.objects.filter(pk=odd.pk).update(key_value=Decimal('150'))
        self.assertTrue(self.found()['Something odd'].unsure)
        ChargeChoice.objects.update(split_note='The rest was more of the same')
        self.assertFalse(self.found()['Something odd'].unsure)


class ChartsTests(Charges, TestCase):
    tab = money

    def test_gear_hired_in_is_by_type_and_a_split_charge_counts_under_each_part(self):
        self.rent('Truss', '100')
        mixed = self.rent('Speakers and projector', '900')
        choice = ChargeChoice.objects.create(rental=mixed, kind=ChargeKind.objects.get(purpose='hired'),
                                             equipment=EquipmentType.objects.get(purpose='mixed'))
        choice.splits.create(equipment=EquipmentType.objects.get(name='Sound and backline'), amount=Decimal('600'))
        figures = self.figures(self.answer('charges'))
        self.assertEqual({name: data[-1] for name, data in figures.items()},
                         {'Rigging, truss and drape': 100, 'Sound and backline': 600, 'Mixed package': 300})

    def test_by_what_it_was_for_has_lnls_fee_and_keeps_credits_out_of_the_bars(self):
        self.rent('Truss', '100')
        self.charge('Goodwill', '-40')
        answer = self.answer('charges', charges='kind')
        figures = {name: data[-1] for name, data in self.figures(answer).items()}
        self.assertEqual(figures, {'Sub-rentals': 100, "LNL's rental fee": 15, 'Credits': -40})
        self.assertEqual([series.label for series in answer.series if not series.drawn], ['Credits'])
        self.assertIn('Credits are in the table', answer.covers)
        EventArbitrary.objects.all().delete()
        self.assertNotIn('Credits', self.answer('charges', charges='kind').covers)

    def test_buy_or_rent_goes_by_whole_years_and_says_when_buying_pays_off(self):
        self.rent('Truss', '9999')  # this year is still running, so it isn't in the average
        self.rent('Truss', '1200', event=self.last)
        answer = self.answer('buy-or-rent')
        # One of the two whole years had 1,200 of it.
        self.assertEqual(self.figures(answer)['Sub-rentals a year'], [600])
        self.assertIn('No purchase prices are typed in yet', answer.covers)
        EquipmentType.objects.filter(name='Rigging, truss and drape').update(
            purchase_price=Decimal('1000'), yearly_upkeep=Decimal('50'), replace_percent=50)
        figures = self.figures(self.answer('buy-or-rent'))
        self.assertEqual((figures['Saved a year by buying'], figures['Years to pay off']), ([250], [Decimal('4.0')]))
        EquipmentType.objects.filter(name='Rigging, truss and drape').update(yearly_upkeep=Decimal('500'))
        self.assertEqual(self.figures(self.answer('buy-or-rent'))['Years to pay off'], [None])

    def test_with_no_kind_for_it_in_the_admin_a_charge_still_counts(self):
        self.charge('Something odd', '10')
        self.rent('Truss', '100')
        ChargeKind.objects.filter(purpose__in=('unknown', 'rental-fee')).update(purpose='')
        self.assertTrue(self.found()['Something odd'].unsure)
        figures = self.figures(self.answer('charges', charges='kind'))
        self.assertEqual(figures['No kind'][-1], 25)  # and the 15% fee on the truss

    def test_buy_or_rent_says_what_no_type_has(self):
        self.rent('Speakers, projector and drape', '900', event=self.last)
        self.rent('Truss', '100', event=self.last)
        self.assertIn('Another $450.00 a year was mixed or not placed', self.answer('buy-or-rent').covers)
        Rental.objects.filter(name__startswith='Speakers').delete()
        self.assertNotIn('Another', self.answer('buy-or-rent').covers)


class SortingTests(Charges, PageShows, ViewTestCase):

    def setUp(self):
        super().setUp()
        self.odd = self.charge('Something odd', '100')
        self.address = reverse('analytics:charge', args=['oneoff', self.odd.pk])
        self.lighting_type = EquipmentType.objects.get(name='Lighting')
        self.hired = ChargeKind.objects.get(purpose='hired')

    def data(self, parts=(), **fields):
        rows = {'kind': self.hired.pk, 'equipment': self.lighting_type.pk, 'split_note': '', 'parts-TOTAL_FORMS': len(parts),
                'parts-INITIAL_FORMS': 0, 'parts-MIN_NUM_FORMS': 0, 'parts-MAX_NUM_FORMS': 1000}
        for index, (equipment, amount) in enumerate(parts):
            rows.update({'parts-%d-equipment' % index: equipment.pk, 'parts-%d-amount' % index: amount})
        return dict(rows, **fields)

    def test_sorting_charges_takes_seeing_analytics_too(self):
        self.allow('edit_analytics')
        for address in (reverse('analytics:charges'), self.address):
            self.assertEqual(self.client.get(address).status_code, 403)
        self.assertEqual(self.client.post(self.address, self.data()).status_code, 403)
        self.allow('view_analytics')
        self.assertEqual(self.client.get(reverse('analytics:charges')).status_code, 200)

    def test_only_someone_who_may_sort_charges_can(self):
        self.allow('view_analytics')
        for address in (reverse('analytics:charges'), self.address):
            self.assertEqual(self.client.get(address).status_code, 403)
        self.assertEqual(self.client.post(self.address, self.data()).status_code, 403)
        self.assertNotContains(self.client.get(reverse('analytics:money')), 'What charges were for')
        self.allow('edit_analytics', 'view_analytics')
        self.assertContains(self.client.get(reverse('analytics:money')), 'What charges were for')

    def test_a_percentage_says_what_it_comes_to(self):
        self.allow('edit_analytics', 'view_analytics')
        bill = MultiBilling.objects.create(date_billed=TODAY, amount=Decimal('500'), org=self.student)
        bill.events.set([self.event])
        row = MultiBillingCharge.objects.create(multibilling=bill, kind='percent', description='Late', percent=Decimal('10'))
        self.assertContains(self.client.get(reverse('analytics:charge', args=['multibill', row.pk])), '$10.00')

    def test_with_the_kind_for_it_gone_the_list_still_opens(self):
        self.allow('edit_analytics', 'view_analytics')
        ChargeKind.objects.filter(purpose='unknown').update(purpose='')
        self.assertContains(self.client.get(reverse('analytics:charges')), 'No kind')
        self.assertContains(self.client.get(reverse('analytics:report', args=['charges'])), 'No kind')

    def test_the_list_opens_on_the_ones_nobody_placed_and_doesnt_name_a_hidden_event(self):
        self.allow('edit_analytics', 'view_analytics')
        self.rent('Truss', '10')
        self.charge('Another oddity', '5', event=self.hidden)
        page = self.client.get(reverse('analytics:charges'))
        self.assertContains(page, 'Something odd')
        self.assertContains(page, 'Hidden event')
        self.assertNotContains(page, 'Quiet Dinner')
        self.assertNotContains(page, 'Truss')
        self.assertContains(self.client.get(reverse('analytics:charges'), {'show': 'all'}), 'Truss')
        self.assertNotContains(self.client.get(reverse('analytics:charge', args=[
            'oneoff', EventArbitrary.objects.get(key_name='Another oddity').pk])), 'Quiet Dinner')

    def test_what_a_person_says_beats_the_rules_until_they_take_it_back(self):
        self.allow('edit_analytics', 'view_analytics')
        self.assertOk(self.client.get(self.address))
        self.client.post(self.address, self.data())
        self.assertEqual(self.placed('Something odd'), ('Sub-rentals', 'Lighting'))
        self.assertEqual(ChargeChoice.objects.get().chosen_by, self.user)
        self.assertContains(self.client.get(reverse('analytics:charges'), {'show': 'person'}), 'Something odd')
        self.client.post(self.address, {'rules': '1'})
        self.assertEqual(self.placed('Something odd'), ('Not placed', None))

    def test_gear_needs_a_type_and_anything_else_has_none(self):
        self.allow('edit_analytics', 'view_analytics')
        self.assertContains(self.client.post(self.address, self.data(equipment='')), 'Say what sort of gear it was')
        self.client.post(self.address, self.data(kind=ChargeKind.objects.get(name='Film rights').pk))
        self.assertIsNone(ChargeChoice.objects.get().equipment)

    def test_a_charge_that_isnt_gear_keeps_no_parts(self):
        """The page hides them for such a kind, so they are never saved, nor in the way when half filled in."""
        self.allow('edit_analytics', 'view_analytics')
        self.client.post(self.address, self.data([(self.lighting_type, '100')]))
        rights = ChargeKind.objects.get(name='Film rights').pk
        data = self.data([(self.lighting_type, '')], kind=rights, split_note='Left over')
        self.assertRedirects(self.client.post(self.address, data), reverse('analytics:charges'))
        choice = ChargeChoice.objects.get()
        self.assertEqual((choice.kind_id, choice.equipment, choice.split_note, choice.splits.count()), (rights, None, '', 0))
        page = self.client.get(self.address)
        self.assertContains(page, 'data-shown-for="%s"' % page.context['form'].for_gear)

    def test_saving_goes_back_to_the_same_list(self):
        self.allow('edit_analytics', 'view_analytics')
        listed = reverse('analytics:charges') + '?show=all&years=10'
        self.assertContains(self.client.get(listed), self.address + '?show=all&amp;years=10')
        address = self.address + '?show=all&years=10'
        self.assertContains(self.client.get(address), 'href="%s"' % listed.replace('&', '&amp;'))
        self.assertRedirects(self.client.post(address, self.data()), listed)
        self.assertRedirects(self.client.post(address, {'rules': '1'}), listed)

    def test_a_films_charge_has_the_projection_bar(self):
        self.allow('edit_analytics', 'view_analytics')
        self.assertNotContains(self.client.get(reverse('analytics:charges')), 'lnl-row-projection')
        self.event.kind = self.event.kind.__class__.objects.get(purpose='film')
        self.event.save()
        self.assertContains(self.client.get(reverse('analytics:charges')), 'lnl-row-projection')

    def test_parts_that_dont_add_up_need_a_reason(self):
        self.allow('edit_analytics', 'view_analytics')
        sound = EquipmentType.objects.get(name='Sound and backline')
        parts = [(self.lighting_type, '60'), (sound, '30')]
        self.assertContains(self.client.post(self.address, self.data(parts)), 'The parts come to $10.00 less')
        self.assertFalse(ChargeChoice.objects.exists())
        self.client.post(self.address, self.data(parts, split_note='Rounded by the vendor'))
        self.assertEqual([(str(kind), amount) for kind, amount in self.found()['Something odd'].parts],
                         [('Lighting', 60), ('Sound and backline', 30), ('Lighting', 10)])

    def test_a_form_sent_twice_saves_its_parts_once(self):
        self.allow('edit_analytics', 'view_analytics')
        data = self.data([(self.lighting_type, '60'), (EquipmentType.objects.get(name='Sound and backline'), '40')])
        for _ in range(2):
            self.assertRedirects(self.client.post(self.address, data), reverse('analytics:charges'))
        self.assertEqual([part.amount for part in ChargeChoice.objects.get().splits.all()], [60, 40])
        # Changing the parts from the page keeps the ones it still has.
        first, second = ChargeChoice.objects.get().splits.all()
        data.update({'parts-INITIAL_FORMS': 2, 'parts-0-id': first.pk, 'parts-0-amount': '100',
                     'parts-1-id': second.pk, 'parts-1-DELETE': 'on'})
        self.assertRedirects(self.client.post(self.address, data), reverse('analytics:charges'))
        self.assertEqual([(part.pk, part.amount) for part in ChargeChoice.objects.get().splits.all()], [(first.pk, 100)])

    def test_what_somebody_else_said_since_the_page_was_opened_is_shown_first(self):
        self.allow('edit_analytics', 'view_analytics')
        opened = self.client.get(self.address).context['form'].opened_with
        rights = ChargeKind.objects.get(name='Film rights')
        ChargeChoice.objects.create(oneoff=self.odd, kind=rights)
        page = self.client.post(self.address, self.data(opened=opened))
        self.assertContains(page, 'It is now: Film rights')
        self.assertEqual(ChargeChoice.objects.get().kind, rights)
        self.client.post(self.address, self.data(opened=page.context['form'].opened_with))
        self.assertEqual(ChargeChoice.objects.get().kind, self.hired)

    def test_another_charges_parts_cant_be_changed_from_this_one(self):
        self.allow('edit_analytics', 'view_analytics')
        other = ChargeChoice.objects.create(oneoff=self.charge('Another oddity', '50'), kind=self.hired,
                                            equipment=self.lighting_type)
        part = other.splits.create(equipment=self.lighting_type, amount=Decimal('50'))
        data = self.data([(self.lighting_type, '100')], **{'parts-INITIAL_FORMS': 1, 'parts-0-id': part.pk})
        self.client.post(self.address, data)
        part.refresh_from_db()
        self.assertEqual((part.choice, part.amount), (other, 50))
        self.assertEqual(other.splits.count(), 1)

    def test_a_copy_keeps_what_a_person_said(self):
        self.allow('edit_analytics', 'view_analytics')
        self.client.post(self.address, self.data([(self.lighting_type, '100')]))
        copy = self.charge('Something odd', '100', event=self.last)
        charge_copied.send(sender=EventArbitrary, original=self.odd, copy=copy)
        kept = ChargeChoice.objects.get(oneoff=copy)
        self.assertEqual((kept.equipment, kept.splits.get().amount), (self.lighting_type, 100))

    def test_a_new_choice_starts_on_what_the_rules_said(self):
        self.allow('edit_analytics', 'view_analytics')
        truss = self.rent('Truss', '10')
        form = self.client.get(reverse('analytics:charge', args=['rental', truss.pk])).context['form']
        self.assertEqual(form.initial['kind'], self.hired.pk)
        self.assertEqual(form.initial['equipment'], EquipmentType.objects.get(name='Rigging, truss and drape').pk)
        self.assertIsNone(self.client.get(self.address).context['form'].initial['kind'])
        self.assertFalse(ChargeChoice.objects.exists())

    def test_a_charge_that_isnt_there_is_a_404(self):
        self.allow('edit_analytics', 'view_analytics')
        for source, pk in (('oneoff', 99999), ('nothing', self.odd.pk)):
            self.assertEqual(self.client.get(reverse('analytics:charge', args=[source, pk])).status_code, 404)

    def test_the_list_asks_no_more_as_charges_are_added(self):
        self.allow('edit_analytics', 'view_analytics')

        def add(count):
            for number in range(count):
                self.charge('Oddity %d' % number, '5')
        self.assertQueriesHold(reverse('analytics:charges'), add)
