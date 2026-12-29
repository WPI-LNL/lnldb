"""Quotes and bills worked out by hand: every heading and line a bill prints, and that they add up to its total."""
import re
from decimal import Decimal
from io import BytesIO
from unittest import skipUnless

from django.test import TestCase
from pypdf import PdfReader

from events.models import (Category, Discount, DiscountPrice, Extra, ExtraInstance, Fee, FeePrice, Lighting, Pricelist,
                           PullItem, Rental, ServiceInstance, Sound)
from events.tests.generators import Event2019Factory, EventFactory, ServiceFactory
from finance.tests.util import WEASYPRINT_DRAWS

from .. import views

D = Decimal


def headings(html):
    """What the 2025 bill prints at the right of each section's heading, in order, and its grand total."""
    return (re.findall(r'<span class="right category-header">(.*?)</span>', html),
            re.search(r'<span class="right grand-total">(.*?)</span>', html).group(1))


def old_total(html):
    return re.search(r'Grand total.*?<b>\$(.*?)</b>', html, re.S).group(1)


class Bills(TestCase):
    """A price list, and Lighting and Sound with a service each and an extra."""

    def setUp(self):
        self.pricelist = Pricelist.objects.create(name='Example Prices', rental_fee_percentage=15)
        self.lighting, self.sound = Category.objects.create(name='Lighting', purpose='lighting'), Category.objects.create(name='Sound', purpose='sound')
        self.cable = Extra.objects.create(name='Cable', cost=D('12.50'), desc='', category=self.lighting)

    def event(self, lights, sound, **fields):
        """A 2019 event with one service in each category at these prices."""
        event = Event2019Factory.create(event_name='Example Show', pricelist=self.pricelist, **fields)
        for category, cost in ((self.lighting, lights), (self.sound, sound)):
            ServiceInstance.objects.create(event=event, service=ServiceFactory(category=category, base_cost=D(cost)))
        return event

    def discount(self, event, percent, *categories):
        discount = Discount.objects.create(name='Example Discount %s' % percent)
        discount.categories.set(categories)
        DiscountPrice.objects.create(pricelist=self.pricelist, discount=discount, percent=percent)
        event.applied_discounts.add(discount)

    def fee(self, event, percent, *categories):
        fee = Fee.objects.create(name='Example Fee')
        fee.categories.set(categories)
        FeePrice.objects.create(pricelist=self.pricelist, fee=fee, percent=percent)
        event.applied_fees.add(fee)


class NewBillTests(Bills):

    def whole_bill(self, **fields):
        """Lighting $400.00 and three cables at $12.50, Sound $300.00, 10% off both and a 25% fee on Lighting, four lights
        hired at $43.00 with LNL's fee and a truck at $72.00 without, two $20.00 charges and a $25.00 credit."""
        event = self.event('400.00', '300.00', uses_new_discounts=True, **fields)
        ExtraInstance.objects.create(event=event, extra=self.cable, quant=3)
        self.discount(event, 10, self.lighting, self.sound)
        self.fee(event, 25, self.lighting)
        Rental.objects.create(event=event, name='Lights', cost=D('43.00'), quantity=4, rental_fee_applied=True)
        Rental.objects.create(event=event, name='Truck', cost=D('72.00'), quantity=1, rental_fee_applied=False)
        event.arbitraryfees.create(key_name='Tape', key_value=D('20.00'), key_quantity=2)
        event.arbitraryfees.create(key_name='Sorry about the rain', key_value=D('-25.00'), key_quantity=1)
        return event

    def test_every_heading_of_a_bill_is_what_its_lines_come_to(self):
        event = self.whole_bill()
        # Lighting: 400.00 + 37.50 = 437.50, less 43.75, plus 25% of 437.50 = 109.375, which is 109.37. Sound: 300.00
        # less 30.00. Sub-rentals: 172.00 + 72.00 and 15% of 172.00 = 25.80. Additional fees: 40.00 less 25.00.
        self.assertEqual(headings(views._event_html(event)),
                         (['$503.12', '$270.00', '$269.80', '$15.00'], '$1,057.92'))
        self.assertEqual(event.cost_total, D('1057.92'))

    def test_an_sga_funded_bill_charges_the_hired_gear_at_cost_and_the_charges(self):
        html = views._event_html(self.whole_bill(is_sga_funded=True))
        self.assertEqual(headings(html), (['$0.00', '$0.00', '$244.00', '$15.00'], '$259.00'))
        # What it would have been is still on the bill, taken off again.
        for amount in ('-$503.12', '-$270.00', '-$25.80'):
            self.assertIn('<td>%s</td>' % amount, html)

    def test_gear_rented_out_is_taken_off_an_sga_funded_bill(self):
        event = self.event('10.00', '10.00', uses_new_discounts=True, is_sga_funded=True)
        event.pull_list.create(item='Example lights', quantity=2, unit_price=D('30.25'), per=PullItem.RENTAL)
        html = views._event_html(event)
        self.assertEqual(headings(html), (['$0.00', '$0.00', '$0.00'], '$0.00'))
        self.assertIn('<td>-$60.50</td>', html)

    def test_the_categories_add_up_to_the_total_when_each_rounds_a_cent_away(self):
        # 10% of 10.05 is 1.005, a dollar in each category, and 10% of 20.10 is 2.01 on the whole event.
        event = self.event('10.05', '10.05', uses_new_discounts=True)
        self.discount(event, 10, self.lighting, self.sound)
        data = views.get_quote_data(event)
        totals = [category['total'] for category in data['categories']]
        self.assertEqual(sum(totals), event.cost_total)
        self.assertEqual(sorted(totals), [D('9.04'), D('9.05')])
        # Each category's own lines still come to its heading.
        for category in data['categories']:
            self.assertEqual(category['total'], D('10.05') - sum(category['discounts'].values()))
        self.assertEqual(headings(views._event_html(event))[1], '$18.09')

    def test_three_categories_and_a_fee_add_up_too(self):
        power = Category.objects.create(name='Power', purpose='power')
        event = self.event('33.33', '33.33', uses_new_discounts=True)
        ServiceInstance.objects.create(event=event, service=ServiceFactory(category=power, base_cost=D('33.33')))
        self.discount(event, 5, self.lighting, self.sound, power)
        self.fee(event, 7, self.lighting, self.sound, power)
        data = views.get_quote_data(event)
        self.assertEqual(sum(category['total'] for category in data['categories']), event.cost_total)
        self.assertEqual(event.cost_total, D('99.99') - D('4.99') + D('6.99'))

    def test_two_spare_cents_go_to_the_two_largest_categories(self):
        # 10% of 10.09, 20.09 and 30.09 is 1.00, 2.00 and 3.00 with the rest rounded away, and of the 60.27 it is 6.02.
        power = Category.objects.create(name='Power', purpose='power')
        event = self.event('10.09', '30.09', uses_new_discounts=True)
        ServiceInstance.objects.create(event=event, service=ServiceFactory(category=power, base_cost=D('20.09')))
        self.discount(event, 10, self.lighting, self.sound, power)
        taken = {category['category'].name: sum(category['discounts'].values())
                 for category in views.get_quote_data(event)['categories']}
        self.assertEqual(taken, {'Lighting': D('1.00'), 'Power': D('2.01'), 'Sound': D('3.01')})
        self.assertEqual(event.cost_total, D('54.25'))

    def test_a_bill_for_nothing_comes_to_nothing(self):
        event = Event2019Factory.create(event_name='Example Show', pricelist=self.pricelist, uses_new_discounts=True)
        self.assertEqual(headings(views._event_html(event)), ([], '$0.00'))


class OldBillTests(Bills):

    def old_bill(self, **fields):
        """Lighting $400.00, Sound $300.00, three cables at $12.50 and two $20.00 charges, on the first discount: 15% off
        services and extras with both lighting and sound, 110.625, which is 110.62."""
        event = self.event('400.00', '300.00', uses_new_discounts=False, **fields)
        ExtraInstance.objects.create(event=event, extra=self.cable, quant=3)
        event.arbitraryfees.create(key_name='Tape', key_value=D('20.00'), key_quantity=2)
        return event

    def test_an_old_bill_is_its_lines_less_the_combo_discount(self):
        html = views._event_html(self.old_bill())
        for amount in ('$400.00', '$300.00', '$37.50', '$40.00', '$777.50', '-$110.62'):
            self.assertIn(amount, html)
        self.assertEqual(old_total(html), '666.88')
        self.assertNotIn('SGA-funded', html)

    def test_an_sga_funded_old_bill_says_what_came_off(self):
        # It pays its one-off charges alone, so the 666.88 less 40.00 is taken off in a line of its own.
        html = views._event_html(self.old_bill(is_sga_funded=True))
        self.assertEqual(old_total(html), '40.00')
        self.assertIn('SGA-funded student organization', html)
        self.assertIn('-$626.88', html)

    def test_a_2012_bill_is_its_lines_less_15_percent_of_lighting_and_sound(self):
        lights = Lighting.objects.create(longname='Example Lighting', base_cost=D('400.00'), category=self.lighting)
        sound = Sound.objects.create(longname='Example Sound', base_cost=D('300.00'), category=self.sound)
        event = EventFactory.create(event_name='Example Show', lighting=lights, sound=sound)
        ExtraInstance.objects.create(event=event, extra=self.cable, quant=3)
        event.arbitraryfees.create(key_name='Tape', key_value=D('20.00'), key_quantity=2)
        # 400.00 + 37.50 + 300.00 + 40.00 = 777.50, less 15% of 700.00.
        self.assertEqual(old_total(views._event_html(event)), '672.50')

    def test_only_a_2019_invoice_has_the_link_to_pay(self):
        old = EventFactory.create(event_name='Example Show', reviewed=True, approved=True)
        self.assertNotIn('enter-worktag', views._event_html(old))
        self.assertIn('contact our treasurer', views._event_html(old))
        new = self.old_bill(reviewed=True, approved=True)
        self.assertIn('enter-worktag/%d' % new.pk, views._event_html(new))

    @skipUnless(WEASYPRINT_DRAWS, 'WeasyPrint needs pango')
    def test_a_long_bill_with_a_long_name_runs_onto_a_second_page_and_keeps_its_total(self):
        event = self.old_bill()
        event.event_name = ('An Example Show With A Name As Long As The Box Lets Anybody Type ' * 2)[:128]  # the column's length
        event.save()
        for number in range(60):
            event.arbitraryfees.create(key_name='Example charge number %d' % number, key_value=D('1.01'), key_quantity=1)
        pages = PdfReader(BytesIO(views._event_pdf(event).getvalue())).pages
        self.assertGreater(len(pages), 1)
        text = ' '.join(page.extract_text() for page in pages)
        self.assertIn('Example charge number 59', text)
        # 666.88 and sixty charges of 1.01.
        self.assertIn('727.48', text)
