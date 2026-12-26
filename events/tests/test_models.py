"""Tests of what an event works out from its rows: its service icons, categories and each part of its price."""
from django.test import TestCase
from decimal import Decimal

from .generators import Event2019Factory, EventFactory, ServiceFactory, ServiceInstanceFactory
from .. import models

class ServiceIconTests(TestCase):
    def test_a_2012_event_shows_other_services_only_when_it_has_some(self):
        event = EventFactory.create(event_name='Old show')
        self.assertEqual(event.allservices, [])
        event.otherservices.add(ServiceFactory.create())
        self.assertEqual([icon['title'] for icon in event.allservices], ['other services'])


class Event2019PropertyTests(TestCase):
    def setup(self):
        self.event = Event2019Factory.create(event_name="2019 Test Event")
        self.category = models.Category.objects.create(name="test category")
        self.lighting = models.Category.objects.create(name="Lighting", purpose="lighting")
        self.sound = models.Category.objects.create(name="Sound", purpose="sound")
        self.projection = models.Category.objects.create(name="Projection", purpose="projection", is_projection=True)
        self.service = ServiceFactory(category=self.category, base_cost=10.01)
        self.service2 = ServiceFactory(category=self.category, base_cost=20.02)
        self.film_service = ServiceFactory(longname="film projection", category=self.projection, base_cost=23.32)
        self.extra = models.Extra.objects.create(name="Mirror Ball", cost=4500.99, desc="A very nice mirror ball.", category=self.lighting)
        self.extra2 = models.Extra.objects.create(name="caring", cost=1.99, desc="", category=self.category)

        self.pricelist = models.Pricelist.objects.create(name="test pricelist")
        models.ServicePrice.objects.create(service=self.service, pricelist=self.pricelist, cost=100.11)
    
    def test_has_projection(self):
        self.setup()
        
        self.assertFalse(self.event.has_projection)
        # Booking projection doesn't make an event projection; only being a film does
        ServiceInstanceFactory(service=self.film_service, event=self.event)
        self.assertFalse(self.event.has_projection)
        self.event.kind = models.EventKind.for_purpose(models.EventKind.Purpose.FILM)
        self.assertTrue(self.event.has_projection)
    
    def test_event_services(self):
        self.setup()
        self.assertEqual(list(self.event.eventservices), [])
        ServiceInstanceFactory(service=self.service, event=self.event)
        self.assertEqual(list(self.event.eventservices), [self.service])
    
    def test_service_categories(self):
        self.setup()
        self.assertEqual(self.event.service_categories, "")
        # Two services in one category name it once, and categories come in their own order, not the booking order
        ServiceInstanceFactory(service=self.service, event=self.event)
        ServiceInstanceFactory(service=self.service2, event=self.event)
        self.assertEqual(self.event.service_categories, "test category")
        ServiceInstanceFactory(service=self.film_service, event=self.event)
        self.projection.order = 1
        self.projection.save()
        self.assertEqual(models.Event2019.objects.get(pk=self.event.pk).service_categories,
                         "Projection, test category")

    def test_service_categories_of_a_2012_event(self):
        lighting = models.Lighting.objects.create(longname="Big lighting", base_cost=1, addtl_cost=1,
                                                  category=models.Category.objects.create(name="Lighting", purpose="lighting"))
        self.assertEqual(EventFactory.create(lighting=lighting).service_categories, "Lighting")
    
    def test_event_count(self):
        self.setup()
        self.assertEqual(self.event.eventcount, 0)
        
        # even though they are associated with categories, extras don't count towards this
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra, quant=2)
        self.assertEqual(self.event.eventcount, 0)

        ServiceInstanceFactory(service=self.service, event=self.event)
        self.assertEqual(self.event.eventcount, 1)
        ServiceInstanceFactory(service=self.film_service, event=self.event)
        self.assertEqual(self.event.eventcount, 2)
    
    def test_pricelist(self):
        self.setup()
        pricelist2  = models.Pricelist.objects.create(name="test pricelist 2")
        self.pricelist.is_default_pricelist = True
        self.pricelist.save()
        self.pricelist.refresh_from_db()
        self.assertTrue(self.pricelist.is_default_pricelist)

        pricelist2.is_default_pricelist = True
        pricelist2.save()
        pricelist2.refresh_from_db()
        self.pricelist.refresh_from_db()
        self.assertTrue(pricelist2.is_default_pricelist)
        self.assertFalse(self.pricelist.is_default_pricelist)
        
    def test_services_total(self):
        self.setup()
        self.assertEqual(self.event.services_total, 0)
        ServiceInstanceFactory(service=self.service, event=self.event)
        self.assertEqual(self.event.services_total, Decimal('10.01'))
        ServiceInstanceFactory(service=self.service2, event=self.event)
        self.assertEqual(self.event.services_total, Decimal('30.03'))
        
        self.event.pricelist = self.pricelist
        self.event.save()
        self.assertEqual(self.event.services_total, Decimal('120.13'))
        models.ServicePrice.objects.create(service=self.service2, pricelist=self.pricelist, cost=200.22)
        self.assertEqual(self.event.services_total, Decimal('300.33'))

        # extras shouldn't effect services total
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra, quant=2)
        self.assertEqual(self.event.services_total, Decimal('300.33'))
    
    def test_extras_total(self):
        self.setup()
        self.assertEqual(self.event.extras_total, 0)
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra, quant=2)
        self.assertEqual(self.event.extras_total, Decimal('9001.98'))
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra2, quant=1)
        self.assertEqual(self.event.extras_total, Decimal('9003.97'))

        # services shouldn't effect extras total
        ServiceInstanceFactory(service=self.service, event=self.event)
        self.assertEqual(self.event.extras_total, Decimal('9003.97'))
    
    def test_cost_total_pre_discount(self):
        self.setup()
        self.assertEqual(self.event.cost_total_pre_discount, 0)
        ServiceInstanceFactory(service=self.service, event=self.event)
        self.assertEqual(self.event.cost_total_pre_discount, Decimal('10.01'))
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra2, quant=1)
        self.assertEqual(self.event.cost_total_pre_discount, Decimal('12.00'))
        models.EventArbitrary.objects.create(event=self.event, key_name="extra fee", key_value="52.93")
        self.assertEqual(self.event.cost_total_pre_discount, Decimal('64.93'))

        self.event.pricelist = self.pricelist
        self.event.save()
        self.assertEqual(self.event.cost_total_pre_discount, Decimal('155.03'))
    
    def test_discount_applied(self):
        self.setup()
        self.assertFalse(self.event.discount_applied)
        
        sound_service = ServiceFactory(category=self.sound)
        ServiceInstanceFactory(service=sound_service, event=self.event)
        self.assertFalse(self.event.discount_applied)

        # extras don't count towards the combo discount
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra, quant=2)
        self.assertFalse(self.event.discount_applied)
        
        lighting_service = ServiceFactory(category=self.lighting)
        ServiceInstanceFactory(service=lighting_service, event=self.event)
        self.assertTrue(self.event.discount_applied)
    
    def test_discount_value_and_cost_total(self):
        self.setup()
        self.assertEqual(self.event.discount_value, 0)
        self.assertEqual(self.event.cost_total, 0)
        
        # without both lighting and sound, no discount yet
        lighting_service = ServiceFactory(category=self.lighting, base_cost=51.35)
        ServiceInstanceFactory(service=lighting_service, event=self.event)
        self.assertFalse(self.event.discount_applied)
        self.assertEqual(self.event.discount_value, 0)
        self.assertEqual(self.event.cost_total, Decimal('51.35'))

        ServiceInstanceFactory(service=self.film_service, event=self.event)
        self.assertFalse(self.event.discount_applied)
        self.assertEqual(self.event.discount_value, 0)
        self.assertEqual(self.event.cost_total, Decimal('74.67'))

        # discount gets applied correctly, projection service doesn't get discounted
        sound_service = ServiceFactory(category=self.sound, base_cost=70)
        ServiceInstanceFactory(service=sound_service, event=self.event)
        self.assertTrue(self.event.discount_applied)
        self.assertEqual(self.event.discount_value, Decimal('18.20'))
        self.assertEqual(self.event.cost_total, Decimal('126.47'))

        # all extras get discounted, even in other categories
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra2, quant=1)
        self.assertEqual(self.event.discount_value, Decimal('18.50'))
        self.assertEqual(self.event.cost_total, Decimal('128.16'))
        
        # rigging services get discounted
        rigging = models.Category.objects.create(name="Rigging", purpose="rigging")
        rigging_service = ServiceFactory(category=rigging, base_cost=19.20)
        ServiceInstanceFactory(service=rigging_service, event=self.event)
        self.assertEqual(self.event.discount_value, Decimal('21.38'))
        self.assertEqual(self.event.cost_total, Decimal('144.48'))

        # power services get discounted
        power = models.Category.objects.create(name="Power", purpose="power")
        power_service = ServiceFactory(category=power, base_cost=35.92)
        ServiceInstanceFactory(service=power_service, event=self.event)
        self.assertEqual(self.event.discount_value, Decimal('26.76'))
        self.assertEqual(self.event.cost_total, Decimal('175.02'))

    def test_new_combo_discount(self):
        self.setup()

        rigging = models.Category.objects.create(name="Rigging", purpose="rigging")
        power = models.Category.objects.create(name="Power", purpose="power")

        combo_discount = models.Discount.objects.create(name="Combo Discount")
        combo_discount.categories.add(self.lighting)
        combo_discount.categories.add(self.sound)
        combo_discount.categories.add(rigging)
        combo_discount.categories.add(power)
        
        self.event.uses_new_discounts = True
        self.event.applied_discounts.add(combo_discount)
        self.event.pricelist = self.pricelist
        self.event.save()

        self.assertEqual(self.event.discount_value, 0)
        self.assertEqual(self.event.cost_total, 0)
        self.assertFalse(self.event.discount_applied)
        
        # the discount is on the event but has no percentage on the price list yet, so nothing comes off
        lighting_service = ServiceFactory(category=self.lighting, base_cost=51.35)
        ServiceInstanceFactory(service=lighting_service, event=self.event)
        self.assertEqual(self.event.discount_value, 0)
        self.assertEqual(self.event.cost_total, Decimal('51.35'))

        ServiceInstanceFactory(service=self.film_service, event=self.event)
        self.assertEqual(self.event.discount_value, 0)
        self.assertEqual(self.event.cost_total, Decimal('74.67'))

        # lighting and sound together would earn the old discount, which never applies on the new system
        sound_service = ServiceFactory(category=self.sound, base_cost=70)
        ServiceInstanceFactory(service=sound_service, event=self.event)

        # if the discount isn't in the pricelist, it defaults to 0
        self.assertEqual(self.event.discount_value, Decimal('0'))
        self.assertEqual(self.event.cost_total, Decimal('144.67'))
        
        # add the combo discount to the pricelist
        models.DiscountPrice.objects.create(pricelist=self.pricelist, discount=combo_discount, percent=15)

        # discount gets applied correctly, projection service doesn't get discounted
        self.assertEqual(sum(self.event.discount_values.values()), Decimal('18.20'))
        self.assertEqual(self.event.cost_total, Decimal('126.47'))

        # extras in the wrong categories don't get discounted
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra2, quant=1)
        self.assertEqual(sum(self.event.discount_values.values()), Decimal('18.20'))
        self.assertEqual(self.event.cost_total, Decimal('128.46'))
        
        # rigging services get discounted
        rigging_service = ServiceFactory(category=rigging, base_cost=19.20)
        ServiceInstanceFactory(service=rigging_service, event=self.event)
        self.assertEqual(sum(self.event.discount_values.values()), Decimal('21.08'))
        self.assertEqual(self.event.cost_total, Decimal('144.78'))

        # power services get discounted
        power_service = ServiceFactory(category=power, base_cost=35.92)
        ServiceInstanceFactory(service=power_service, event=self.event)
        self.assertEqual(sum(self.event.discount_values.values()), Decimal('26.47'))
        self.assertEqual(self.event.cost_total, Decimal('175.31'))
        
        # projection services don't get discounted
        projection_service = ServiceFactory(category=self.projection, base_cost=10)
        ServiceInstanceFactory(service=projection_service, event=self.event)
        self.assertEqual(sum(self.event.discount_values.values()), Decimal('26.47'))
        self.assertEqual(self.event.cost_total, Decimal('185.31'))

        # extras in applicable categories get discounted
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra, quant=3)
        self.assertEqual(sum(self.event.discount_values.values()), Decimal('2051.91'))
        self.assertEqual(self.event.cost_total, Decimal('11662.84'))
    
    def test_fees(self):
        self.setup()

        test_fee = models.Fee.objects.create(name="Test Fee")
        test_fee.categories.add(self.lighting)

        test_discount = models.Discount.objects.create(name="Test Discount")
        test_discount.categories.add(self.lighting)
        
        self.event.uses_new_discounts = True
        self.event.pricelist = self.pricelist
        self.event.save()
        
        # fee isn't applied to the event yet, so nothing should happen
        lighting_service = ServiceFactory(category=self.lighting, base_cost=92.12)
        ServiceInstanceFactory(service=lighting_service, event=self.event)
        self.assertEqual(sum(self.event.fee_values.values()), Decimal('0'))
        self.assertEqual(self.event.cost_total, Decimal('92.12'))
        
        # fee doesn't have a pricelist entry yet, so should still be 0
        self.event.applied_fees.add(test_fee)
        self.assertEqual(sum(self.event.fee_values.values()), Decimal('0'))
        self.assertEqual(self.event.cost_total, Decimal('92.12'))
        
        # fee should be applied now
        models.FeePrice.objects.create(pricelist=self.pricelist, fee=test_fee, percent=25)
        self.assertEqual(sum(self.event.fee_values.values()), Decimal('23.03'))
        self.assertEqual(self.event.cost_total, Decimal('115.15'))
        
        # fees and discounts are both calculated relative to the base cost, and then added together
        self.event.applied_discounts.add(test_discount)
        models.DiscountPrice.objects.create(pricelist=self.pricelist, discount=test_discount, percent=10)
        self.assertEqual(self.event.cost_total, Decimal('105.94'))
        
        # fees don't apply to services in the wrong categories
        sound_service = ServiceFactory(category=self.sound, base_cost=9.02)
        ServiceInstanceFactory(service=sound_service, event=self.event)
        self.assertEqual(self.event.cost_total, Decimal('114.96'))
        
        # fees correctly lookup service prices in the pricelist
        models.ServicePrice.objects.create(pricelist=self.pricelist, service=lighting_service, cost=921.2)
        self.assertEqual(sum(self.event.fee_values.values()), Decimal('230.30'))
        self.assertEqual(self.event.cost_total, Decimal('1068.4'))
        
        # fees don't apply to extras in the wrong categories
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra2, quant=1)
        self.assertEqual(self.event.cost_total, Decimal('1070.39'))

        # fees apply to extras in the right categories
        models.ExtraInstance.objects.create(event=self.event, extra=self.extra, quant=1)
        self.assertEqual(self.event.cost_total, Decimal('6246.53'))
        
        # extras handle pricelists correctly
        models.ExtraPrice.objects.create(pricelist=self.pricelist, extra=self.extra, cost=123.45)
        self.assertEqual(self.event.cost_total, Decimal('1212.36'))

    def test_rentals(self):
        self.setup()

        self.assertEqual(self.event.rental_fee_total, 0)
        self.assertEqual(self.event.rentals_total, 0)

        models.Rental.objects.create(event=self.event, name="rental lights", cost=43, quantity=4, rental_fee_applied=True)
        self.assertEqual(self.event.rental_fee_total, Decimal("25.8"))
        self.assertEqual(self.event.rentals_total, Decimal("197.8"))

        models.Rental.objects.create(event=self.event, name="rental transportation", cost=72, quantity=1, rental_fee_applied=False)
        self.assertEqual(self.event.rental_fee_total, Decimal("25.8"))
        self.assertEqual(self.event.rentals_total, Decimal("269.8"))

        self.pricelist.rental_fee_percentage = 25
        self.pricelist.save()
        self.event.pricelist = self.pricelist
        self.event.uses_new_discounts = True
        self.event.save()
        self.assertEqual(self.event.rentals_total, Decimal("287"))

        self.assertEqual(self.event.cost_total, Decimal("287"))

        # SGA-funded: the gear at cost, without the fee.
        self.event.is_sga_funded = True
        self.assertEqual(self.event.cost_total, Decimal("244"))

        # The old discount system never charged for rentals, so there is no fee to take off.
        self.event.uses_new_discounts = False
        self.assertEqual(self.event.cost_total, 0)
        models.EventArbitrary.objects.create(event=self.event, key_name="Gels", key_value=20, key_quantity=3)
        self.assertEqual(self.event.cost_total, Decimal("60"))
