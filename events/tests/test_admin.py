import datetime

import reversion
from django.urls import reverse

from data.tests.util import ViewTestCase
from events.models import Pricelist, ServicePrice
from events.tests.generators import Event2019Factory, EventFactory, ServiceFactory
from finance.models import Billing


class EventAdminHistoryTests(ViewTestCase):
    """
    An event's History page in the admin lists the versions django-reversion saved.

    django-polymorphic's child admin chooses its own history templates, ending in Django's,
    which cannot read reversion's list: it showed empty rows on Django 4.2 and crashes on 5.1+.
    """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def check_history(self, event, admin_name):
        with reversion.create_revision():
            reversion.set_user(self.user)
            reversion.set_comment('Changed the name')
            event.event_name = 'Renamed sample event'
            event.save()

        for url in (reverse('admin:%s_history' % admin_name, args=[event.pk]),
                    reverse('admin:events_baseevent_history', args=[event.pk])):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertContains(response, 'Changed the name')
            self.assertContains(response, 'Choose a date from the list below to revert')

    def test_a_2019_event(self):
        self.check_history(Event2019Factory.create(event_name='Sample event'), 'events_event2019')

    def test_an_old_style_event(self):
        self.check_history(EventFactory.create(event_name='Sample event'), 'events_event')


class BilledPricelistTests(ViewTestCase):
    """ Changing a price list that billed events use changes what those events come to, so it takes a tick, and "Save
    as new" makes a copy instead. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.pricelist = Pricelist.objects.create(name="FY27")
        self.price = ServicePrice.objects.create(pricelist=self.pricelist, service=ServiceFactory.create(), cost=100)
        self.event = Event2019Factory.create(pricelist=self.pricelist)
        self.url = reverse('admin:events_pricelist_change', args=[self.pricelist.pk])

    def bill(self):
        Billing.objects.create(event=self.event, amount=100, date_billed=datetime.date(2027, 1, 1))

    def save(self, cost=100, fee=15, **extra):
        data = {'name': 'FY27', 'rental_fee_percentage': fee,
                'serviceprice_set-TOTAL_FORMS': 1, 'serviceprice_set-INITIAL_FORMS': 1,
                'serviceprice_set-0-id': self.price.pk, 'serviceprice_set-0-pricelist': self.pricelist.pk,
                'serviceprice_set-0-service': self.price.service_id, 'serviceprice_set-0-cost': cost}
        for name in ('extraprice', 'feeprice', 'discountprice'):
            data.update({name + '_set-TOTAL_FORMS': 0, name + '_set-INITIAL_FORMS': 0})
        data.update(extra)
        response = self.client.post(self.url, data)
        self.price.refresh_from_db()
        self.pricelist.refresh_from_db()
        return response

    def test_a_list_no_bill_uses_changes_freely(self):
        self.assertNotContains(self.client.get(self.url), "billed event")
        self.assertEqual(self.save(cost=120).status_code, 302)
        self.assertEqual(self.price.cost, 120)

    def test_a_billed_list_warns_and_refuses(self):
        self.bill()
        self.assertContains(self.client.get(self.url), "used by 1 billed event,")
        self.assertContains(self.save(cost=120), "Save as new")
        self.assertContains(self.save(fee=20), "Save as new")
        self.assertEqual((self.price.cost, self.pricelist.rental_fee_percentage), (100, 15))

    def test_other_changes_still_save(self):
        self.bill()
        self.assertEqual(self.save(name="FY27 (old)").status_code, 302)

    def test_the_tick_changes_it_anyway(self):
        self.bill()
        self.assertEqual(self.save(cost=120, fee=20, change_billed_events='on').status_code, 302)
        self.assertEqual((self.price.cost, self.pricelist.rental_fee_percentage), (120, 20))

    def test_save_as_new_leaves_the_old_list_alone(self):
        self.bill()
        self.assertEqual(self.save(cost=120, name="FY28", _saveasnew='Save as new').status_code, 302)
        self.assertEqual(self.price.cost, 100)
        self.assertEqual(Pricelist.objects.get(name="FY28").serviceprice_set.get().cost, 120)
