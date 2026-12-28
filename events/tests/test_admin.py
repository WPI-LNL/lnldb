"""Tests of the events pages in the Django admin: an event's history, a visibility picked there, its bills, adding one,
price lists and next year's, how clients sort, who may use the actions, and how much an event's rows ask the database."""
import datetime
import uuid
from types import SimpleNamespace
from unittest import mock

import reversion
from django.contrib.admin import site
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from reversion.models import Version

from data.tests.util import ViewTestCase
from events.admin import next_years
from events.models import (Building, CCReport, Discount, DiscountPrice, Document, Event, Event2019, EventAttachment,
                           EventDiscount, EventFee, EventGroup, EventKind, Extra, ExtraInstance, ExtraPrice, Fee, FeePrice,
                           Hours, LocationRole, OfficeHour, OrganizationTransfer, Position, PostEventSurvey, Pricelist,
                           PullItem, Quote, ServiceInstance, ServicePrice, StatusChange, SurveyResponse, Term)
from events.tests.generators import (crew_row, Event2019Factory, EventFactory, CategoryFactory, LocationFactory, OrgFactory,
                                     ServiceFactory, UserFactory)
from finance.models import Billing, MultiBilling
from meetings.models import MeetingType, TermMeeting


def sent(page):
    """What a browser sends when an admin form is saved as it opened."""
    data = {}
    for form in [page.context['adminform'].form, *(form for formset in page.context['inline_admin_formsets']
                                                   for form in (formset.formset.management_form, *formset.formset.forms))]:
        for box in form:
            widget, value = box.field.widget, box.value()
            if getattr(widget, 'widget', None) is not None:
                widget = widget.widget
            if value is None or value is False:
                continue
            data[box.html_name] = 'on' if value is True else value
    return data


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


class OldVersionTests(ViewTestCase):
    """ A version of a record that has since moved or gone says so. It gave an error page. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def opens(self, version, name, *args):
        response = self.client.get(reverse('admin:%s' % name, args=[*args, version.pk]), follow=True)
        return 'be opened. It was saved with' not in response.content.decode()

    def test_a_deleted_bill_saved_before_bills_moved_to_finance(self):
        event = Event2019Factory.create()
        with reversion.create_revision():
            bill = Billing.objects.create(event=event, date_billed=datetime.date(2026, 1, 5), amount=100)
        bill.delete()
        version = Version.objects.get_deleted(Billing).get()
        self.assertTrue(self.opens(version, 'finance_billing_recover'))
        version.serialized_data = version.serialized_data.replace('finance.billing', 'events.billing')
        version.save()
        self.assertFalse(self.opens(version, 'finance_billing_recover'))

    def test_a_version_saved_with_a_model_that_is_gone(self):
        """ It opens all the same: only the record itself goes back. """
        with reversion.create_revision():
            org = OrgFactory.create()
        version = Version.objects.get_for_object(org).get()
        self.assertTrue(self.opens(version, 'events_organization_revision', org.pk))
        gone = ContentType.objects.create(app_label='events', model='gone')
        version.revision.version_set.create(content_type=gone, object_id='1', db='default', format='json',
                                            serialized_data='[{"model": "events.gone", "pk": 1, "fields": {}}]')
        self.assertTrue(self.opens(version, 'events_organization_revision', org.pk))


class VisibilityTests(SimpleTestCase):
    def test_one_picked_in_the_admin_counts_as_picked_by_hand(self):
        for model in (Event, Event2019):
            for changed, by_hand in ((['event_name'], False), (['visibility'], True)):
                event = model(visibility='involved')
                with mock.patch.object(model, 'save'):
                    site._registry[model].save_model(None, event, SimpleNamespace(changed_data=changed), True)
                self.assertEqual(event.visibility_by_hand, by_hand)


class EventBillsTests(ViewTestCase):
    def test_an_events_bills_are_only_shown(self):
        """ They are changed on the bill pages, which make finance's checks. """
        self.user.is_superuser = True
        self.user.save()
        event = Event2019Factory.create(event_name='Sample event')
        Billing.objects.create(event=event, amount=100, date_billed=datetime.date(2027, 1, 1))
        page = self.client.get(reverse('admin:events_event2019_change', args=[event.pk]))
        inline = next(found for found in page.context['inline_admin_formsets'] if found.opts.model is Billing)
        self.assertEqual((inline.has_add_permission, inline.has_change_permission, inline.formset.can_delete),
                         (False, False, False))


class BilledPricelistTests(ViewTestCase):
    """ Changing a price list that billed events use leaves what those events come to alone, since their prices froze
    when they were billed, and "Save as new" makes a copy instead. """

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
        self.assertEqual(self.save(cost=120).status_code, 302)
        self.assertEqual(self.price.cost, 120)

    def test_billed_events_keep_their_prices(self):
        self.bill()
        was = self.event.cost_total
        self.assertEqual(self.save(cost=120, fee=20).status_code, 302)
        self.assertEqual((self.price.cost, self.pricelist.rental_fee_percentage), (120, 20))
        self.assertEqual(type(self.event).objects.get(pk=self.event.pk).cost_total, was)


class NextYearsPricesTests(ViewTestCase):
    """ Next year's price list starts as a copy of this year's, and one page changes every price of a service. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.this_year = Pricelist.objects.create(name='FY27', is_default_pricelist=True, rental_fee_percentage=12)
        self.service, category = ServiceFactory.create(longname='Example rig'), CategoryFactory.create()
        self.price = ServicePrice.objects.create(pricelist=self.this_year, service=self.service, cost=100)
        ExtraPrice.objects.create(pricelist=self.this_year, cost=5,
                                  extra=Extra.objects.create(name='Hazer', cost=1, category=category))
        self.fee, self.discount = Fee.objects.create(name='Example fee'), Discount.objects.create(name='Example discount')
        FeePrice.objects.create(pricelist=self.this_year, fee=self.fee, percent=10)
        DiscountPrice.objects.create(pricelist=self.this_year, discount=self.discount, percent=20)

    def test_a_copy_has_every_price_and_new_events_wait_for_it(self):
        url = '%s?copy=%d' % (reverse('admin:events_pricelist_add'), self.this_year.pk)
        self.assertContains(self.client.get(reverse('admin:events_pricelist_changelist')), url)
        self.assertContains(self.client.get(reverse('admin:events_pricelist_change', args=[self.this_year.pk])), url)
        page = self.client.get(url)
        self.assertContains(page, 'value="%d">Example rig' % self.service.pk)  # in words, not a menu a row
        self.assertEqual(Pricelist.objects.filter(name='FY28').count(), 0)
        self.assertEqual(self.client.post(url, sent(page)).status_code, 302)
        new = Pricelist.objects.get(name='FY28')
        self.assertEqual((new.is_default_pricelist, new.rental_fee_percentage), (False, 12))
        self.assertEqual([new.serviceprice_set.get().cost, new.extraprice_set.get().cost,
                          new.feeprice_set.get().percent, new.discountprice_set.get().percent], [100, 5, 10, 20])
        self.price.refresh_from_db()
        self.assertEqual((self.price.pricelist, self.this_year.serviceprice_set.count()), (self.this_year, 1))

    def test_copying_a_long_list_asks_no_more(self):
        url = '%s?copy=%d' % (reverse('admin:events_pricelist_add'), self.this_year.pk)
        self.assertQueriesHold(url, lambda rows: [ServicePrice.objects.create(
            pricelist=self.this_year, service=ServiceFactory.create(), cost=1) for _ in range(rows)])

    def test_what_the_next_one_is_called(self):
        self.assertEqual([next_years(name) for name in ('FY27', 'FY99', '2026-09', 'Outside clients')],
                         ['FY28', 'FY100', '2026-10', 'Copy of Outside clie'])

    def test_the_lists_say_what_things_cost_now(self):
        self.assertContains(self.client.get(reverse('admin:events_service_changelist')), '$100')
        self.assertContains(self.client.get(reverse('admin:events_fee_changelist')), '10%')

    def test_a_row_says_what_it_prices_and_asks_no_more_as_the_list_grows(self):
        url = reverse('admin:events_pricelist_change', args=[self.this_year.pk])
        self.assertContains(self.client.get(url), 'name="serviceprice_set-0-service" value="%d">Example rig' % self.service.pk)
        self.assertQueriesHold(url, lambda rows: [ServicePrice.objects.create(
            pricelist=self.this_year, service=ServiceFactory.create(), cost=1) for _ in range(rows)])

    def test_a_services_page_changes_its_price_and_its_history_puts_it_back(self):
        url = reverse('admin:events_service_change', args=[self.service.pk])

        def save(cost):
            answer = self.client.post(url, {
                'longname': 'Example rig', 'category': self.service.category_id, 'base_cost': 0, 'enabled_event2019': 'on',
                'serviceprice_set-TOTAL_FORMS': 1, 'serviceprice_set-INITIAL_FORMS': 1,
                'serviceprice_set-0-id': self.price.pk, 'serviceprice_set-0-service': self.service.pk,
                'serviceprice_set-0-pricelist': self.this_year.pk, 'serviceprice_set-0-cost': cost,
                'prompts-TOTAL_FORMS': 0, 'prompts-INITIAL_FORMS': 0})
            self.assertEqual(answer.status_code, 302)
            self.price.refresh_from_db()
            return self.price.cost
        self.assertEqual((save(120), save(150)), (120, 150))
        first = Version.objects.get_for_object(self.service).last()
        page = self.client.get(reverse('admin:events_service_revision', args=[self.service.pk, first.pk]))
        prices = next(found for found in page.context['inline_admin_formsets'] if found.opts.model is ServicePrice)
        self.assertEqual(prices.formset.forms[0]['cost'].value(), 120)

    def test_a_fee_or_discount_an_event_has_is_kept(self):
        event = Event2019Factory.create()
        EventFee.objects.create(event=event, fee=self.fee)
        EventDiscount.objects.create(event=event, discount=self.discount)
        for row in (self.fee, self.discount):
            page = self.client.post(reverse('admin:events_%s_delete' % row._meta.model_name, args=[row.pk]), {'post': 'yes'})
            self.assertContains(page, 'Leave it off the next price list')
            self.assertTrue(type(row).objects.filter(pk=row.pk).exists())


    def test_a_price_events_still_go_by_is_kept(self):
        """ On the list's page and on the service's: with it gone, the event would come to less without a word. """
        event = Event2019Factory.create(pricelist=self.this_year)
        line = ServiceInstance.objects.create(event=event, service=self.service)
        listed = {'name': 'FY27', 'rental_fee_percentage': 12}
        for name in ('extraprice', 'feeprice', 'discountprice'):
            listed.update({name + '_set-TOTAL_FORMS': 0, name + '_set-INITIAL_FORMS': 0})
        service = {'longname': 'Example rig', 'category': self.service.category_id, 'base_cost': 0,
                   'prompts-TOTAL_FORMS': 0, 'prompts-INITIAL_FORMS': 0}
        gone = {'serviceprice_set-TOTAL_FORMS': 1, 'serviceprice_set-INITIAL_FORMS': 1,
                'serviceprice_set-0-id': self.price.pk, 'serviceprice_set-0-service': self.service.pk,
                'serviceprice_set-0-pricelist': self.this_year.pk, 'serviceprice_set-0-cost': 100,
                'serviceprice_set-0-DELETE': 'on'}
        pages = ((reverse('admin:events_pricelist_change', args=[self.this_year.pk]), listed),
                 (reverse('admin:events_service_change', args=[self.service.pk]), service))
        for page, data in pages:
            self.assertContains(self.client.post(page, {**data, **gone}), 'Example rig is on events that go by its price on FY27')
            self.assertTrue(ServicePrice.objects.exists())
        line.frozen_unit_price = 100
        line.save()
        self.assertEqual(self.client.post(pages[0][0], {**listed, **gone}).status_code, 302)
        self.assertFalse(ServicePrice.objects.exists())


class ClientPageTests(ViewTestCase):
    """ A client's notes and what it pays from, in the admin, for whoever sees them on the site. """

    def test_what_someone_may_not_see_is_left_off_and_kept(self):
        client = OrgFactory.create(name='Example Club', notes='Pays late', worktag='1234-CC', delinquent=True)
        self.user.is_superuser = False
        self.user.save()
        self.user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label='events', codename__in=['view_organization', 'change_organization']))
        page = reverse('admin:events_organization_change', args=[client.pk])
        clients = reverse('admin:events_organization_changelist')
        data = {'name': 'Renamed Club', 'exec_email': 'club@example.com', 'phone': '5085550100', 'address': '-',
                'user_in_charge': client.user_in_charge_id, 'associated_users': str(self.user.pk),
                'notes': 'x', 'worktag': '9999-CC', 'workday_fund': ''}

        def boxes():
            return set(self.client.get(page).context['adminform'].form.fields) & {
                'notes', 'delinquent', 'worktag', 'workday_fund'}
        self.assertEqual(boxes(), set())
        self.assertNotContains(self.client.get(page), 'Pays late')
        self.assertNotContains(self.client.get(clients, {'q': '1234-CC'}), 'Example Club')
        self.assertEqual(self.client.get(clients, {'notes__startswith': 'Pays'}).status_code, 400)
        self.assertEqual(self.client.get(clients, {'worktag__startswith': '1234'}).status_code, 400)
        answer = self.client.post(page, data)
        self.assertEqual(answer.status_code, 302, answer.context and answer.context['adminform'].form.errors)
        client.refresh_from_db()
        self.assertEqual((client.name, client.notes, client.worktag, client.delinquent),
                         ('Renamed Club', 'Pays late', '1234-CC', True))

        def give(name):
            self.user.user_permissions.add(Permission.objects.get(codename=name, content_type__app_label='events'))
        give('view_org_notes')
        self.assertEqual(boxes(), {'notes', 'delinquent'})
        self.assertContains(self.client.get(clients, {'notes__startswith': 'Pays'}), 'Renamed Club')
        give('show_org_billing')
        self.assertContains(self.client.get(page), '1234-CC')
        self.assertEqual(boxes(), {'notes', 'delinquent'})  # to read
        give('edit_org_billing')
        self.assertEqual(boxes(), {'notes', 'delinquent', 'worktag', 'workday_fund'})
        self.assertContains(self.client.get(clients, {'q': '1234-CC'}), 'Renamed Club')


class AddedInTheAdminTests(ViewTestCase):
    """ An event added in the admin starts as one added on the site does. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def test_only_a_current_event_is_added_and_it_starts_as_the_sites_do(self):
        listed = Pricelist.objects.create(name='FY27', is_default_pricelist=True)
        kind, place = EventKind.for_purpose(EventKind.Purpose.DEFAULT), LocationFactory.create()
        page = self.client.get(reverse('admin:events_baseevent_add'), follow=True)
        self.assertContains(page, 'Add 2019 event')
        self.assertEqual(self.client.get(reverse('admin:events_event_add')).status_code, 403)
        data = {'event_name': 'Invented Banquet', 'kind': kind.pk, 'visibility': 'officers', 'location': place.pk,
                'datetime_start_0': '2026-09-05', 'datetime_start_1': '18:00', 'datetime_end_0': '2026-09-05',
                'datetime_end_1': '20:00'}
        for inline in page.context['inline_admin_formsets']:
            prefix = inline.formset.prefix
            data.update({prefix + '-TOTAL_FORMS': 0, prefix + '-INITIAL_FORMS': 0})
        answer = self.client.post(reverse('admin:events_baseevent_add') + page.redirect_chain[-1][0], data)
        self.assertEqual(answer.status_code, 302, answer.context and answer.context['adminform'].form.errors)
        event = Event2019.objects.get()
        self.assertEqual((event.submitted_by, event.pricelist, event.uses_new_discounts), (self.user, listed, True))
        self.assertTrue(event.submitted_ip)

    def test_the_crew_is_shown_with_its_departments_and_changed_on_the_event(self):
        event = Event2019Factory.create()
        crew_row(event=event, person=self.user)
        page = self.client.get(reverse('admin:events_event2019_change', args=[event.pk]))
        crew = next(found for found in page.context['inline_admin_formsets'] if found.opts.model is Position)
        self.assertEqual((crew.has_add_permission, crew.has_change_permission), (False, False))
        self.assertContains(page, reverse('events:detail', args=[event.pk]) + '#crew')


class PickersTests(ViewTestCase):
    """ What a box offers as a name is typed. """

    def test_a_place_comes_with_its_building_and_an_event_with_its_day(self):
        self.user.is_superuser = True
        self.user.save()
        building = Building.objects.create(name='Invented Hall', shortname='IH')
        LocationFactory.create(name='Lounge', building=building)
        Event2019Factory.create(event_name='Invented Banquet',
                                datetime_start=timezone.make_aware(datetime.datetime(2026, 9, 5, 18)))

        def offered(app, model, field, term):
            answer = self.client.get(reverse('admin:autocomplete'), {
                'app_label': app, 'model_name': model, 'field_name': field, 'term': term})
            return [found['text'] for found in answer.json()['results']]
        self.assertEqual(offered('events', 'event2019', 'location', 'invented'), ['Lounge, Invented Hall'])
        self.assertEqual(offered('finance', 'billing', 'event', 'banquet'), ['Invented Banquet, Sept. 5, 2026'])

    def test_someone_who_may_not_see_the_people_types_a_number(self):
        event = Event2019Factory.create()
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='events', codename__in=[
            'view_hidden_event', 'event_view_sensitive', 'view_event_billing', 'change_event2019']))
        page = self.client.get(reverse('admin:events_event2019_change', args=[event.pk]))
        self.assertContains(page, '<input type="text" name="contact"')
        self.assertContains(page, '<select name="group"')


class KeptRowsTests(ViewTestCase):
    """ What the site can't do without, and what clients answered, stay in the admin. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def delete(self, row, several=False):
        name = 'admin:events_%s_' % row._meta.model_name
        if several:
            self.client.post(reverse(name + 'changelist'), {
                'action': 'delete_selected', '_selected_action': [row.pk], 'post': 'yes'})
        else:
            self.client.post(reverse(name + 'delete', args=[row.pk]), {'post': 'yes'})
        return not type(row).objects.filter(pk=row.pk).exists()

    def keeps(self, row, *reasons):
        """Neither way of deleting it works, and its page says why."""
        page = self.client.post(reverse('admin:events_%s_delete' % row._meta.model_name, args=[row.pk]), {'post': 'yes'})
        for reason in reasons:
            self.assertContains(page, reason)
        self.assertFalse(self.delete(row))
        self.assertFalse(self.delete(row, several=True))

    def test_a_client_with_events_or_bills(self):
        booked, payer, billed, default = (OrgFactory.create(name=name) for name in ('Booked', 'Payer', 'Billed', 'Default'))
        Event2019Factory.create().org.add(booked)
        Event2019Factory.create(billing_org=payer)
        MultiBilling.objects.create(org=billed, date_billed=datetime.date(2026, 9, 5), amount=10)
        EventKind.objects.update(default_payer=default)
        for client in (booked, payer, billed, default):
            with self.subTest(client=client):
                self.keeps(client, 'Archive it instead.')
        self.assertTrue(self.delete(OrgFactory.create(name='Spare')))

    def test_an_event_somebody_worked_on_or_that_was_quoted(self):
        def event():
            return Event2019Factory.create()
        crewed, worked, reported, quoted, old, billed = event(), event(), event(), event(), EventFactory.create(), event()
        crew_row(event=crewed, person=self.user)
        Hours.objects.create(event=worked, user=self.user, hours=2, category=CategoryFactory.create())
        CCReport.objects.create(event=reported, crew_chief=self.user, report='It went well.')
        Document.objects.create(event=quoted, kind=Document.Kind.QUOTE, version=1, total=10)
        old.crew.add(self.user)
        Billing.objects.create(event=billed, date_billed=datetime.date(2026, 9, 5), amount=10)
        for row in (crewed, worked, reported, quoted, old, billed):
            with self.subTest(row=row):
                self.keeps(row, 'Cancel it on its own page instead.')
                self.client.post(reverse('admin:events_baseevent_changelist'), {
                    'action': 'delete_selected', '_selected_action': [row.pk], 'post': 'yes'})
                self.assertTrue(type(row).objects.filter(pk=row.pk).exists())
        self.assertTrue(self.delete(event()))

    def test_a_group_with_a_report_crew_or_a_quote(self):
        reported, crewed, quoted = (EventGroup.objects.create(name=name) for name in ('One', 'Two', 'Three'))
        CCReport.objects.create(group=reported, crew_chief=self.user, report='It went well.')
        crew_row(group=crewed, person=self.user)
        Document.objects.create(group=quoted, kind=Document.Kind.QUOTE, version=1, total=10)
        for group in (reported, crewed, quoted):
            with self.subTest(group=group):
                self.keeps(group, 'Take its events out of it')
        self.assertTrue(self.delete(EventGroup.objects.create(name='Spare')))

    def test_what_events_booked(self):
        old, now, extra = ServiceFactory.create(), ServiceFactory.create(), Extra.objects.create(
            name='Mirror ball', cost=5, desc='-', category=CategoryFactory.create())
        EventFactory.create().otherservices.add(old)
        event = Event2019Factory.create()
        ServiceInstance.objects.create(event=event, service=now)
        ExtraInstance.objects.create(event=event, extra=extra, quant=1)
        self.keeps(old, 'Untick Offered instead')
        self.keeps(now, 'Untick Offered instead')
        self.keeps(extra, 'Tick Retired instead')
        self.assertTrue(self.delete(ServiceFactory.create()))

    def test_a_place_a_building_a_term_and_a_price_list(self):
        held, stored, default = (LocationFactory.create(name=name) for name in ('Office', 'Store', 'Hall'))
        term = Term.objects.create(year=2031, term='A', classes_start=datetime.date(2031, 8, 25),
                                   classes_end=datetime.date(2031, 10, 10))
        TermMeeting.objects.create(term=term, day=3, start=datetime.time(17), end=datetime.time(18),
                                   meeting_type=MeetingType.objects.create(name='Example meeting'))
        OfficeHour.objects.create(officer=self.user, location=held, day=1, hour_start=datetime.time(12),
                                  hour_end=datetime.time(13), term=Term.objects.create(
                                      year=2031, term='B', classes_start=datetime.date(2031, 10, 20),
                                      classes_end=datetime.date(2031, 12, 12)))
        PullItem.objects.create(event=Event2019Factory.create(), source=stored, item='Cable')
        EventKind.objects.update(default_location=default)
        for place in (held, stored, default):
            with self.subTest(place=place):
                self.keeps(place, 'Untick what it is offered for instead')
        self.keeps(held.building, 'Move its locations')
        self.keeps(term, 'Change its dates instead')
        listed = Pricelist.objects.create(name='FY31')
        Event2019Factory.create(pricelist=listed)
        self.keeps(listed, 'leave this one')
        self.assertTrue(self.delete(LocationFactory.create(name='Spare')))

    def test_the_last_main_role_and_the_last_client_facing_kind(self):
        for model, only, name in ((LocationRole, {'purpose': 'main'}, {'name': 'Only'}),
                                  (EventKind, {'client_facing': True}, {'name': 'Only'})):
            model.objects.filter(**only).update(**{key: '' if value == 'main' else False for key, value in only.items()})
            last, other = model.objects.create(**only, **name), model.objects.create(**only, name='Another')
            for several in (False, True):
                self.assertTrue(self.delete(other, several))
                self.assertFalse(self.delete(last, several))
                other = model.objects.create(**only, name='Another')

    def test_survey_answers(self):
        response = SurveyResponse.objects.create(event=Event2019Factory.create(event_name='Gala'), person=self.user)
        self.assertEqual(self.client.get(reverse('admin:events_surveyresponse_delete', args=[response.pk])).status_code, 403)
        self.assertFalse(self.delete(response))
        self.assertFalse(self.delete(response, several=True))


class ClientSortingTests(ViewTestCase):
    """The admin's client list sets a page of categories at once, for sorting the clients after the deploy."""

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.is_staff = True
        self.user.save()

    def test_archiving_takes_changing_clients(self):
        from django.contrib.auth.models import Permission
        from events.tests.generators import OrgFactory
        org, url = OrgFactory.create(name='Invented Club'), reverse('admin:events_organization_changelist')
        archive = {'action': 'client_archive', '_selected_action': [org.pk]}
        self.user.is_superuser = False
        self.user.save()
        for codename, archived in (('view_organization', False), ('change_organization', True)):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
            self.client.post(url, archive)
            org.refresh_from_db()
            self.assertEqual(org.archived, archived, codename)

    def test_copying_notes_to_next_year_takes_adding_them(self):
        from django.contrib.auth.models import Permission
        from events.models import CalendarNote
        note = CalendarNote.objects.create(title='Invented holiday', start='2026-12-21', end='2026-12-31')
        self.user.is_superuser = False
        self.user.save()
        for codename, count in (('view_calendarnote', 1), ('add_calendarnote', 2)):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
            self.client.post(reverse('admin:events_calendarnote_changelist'),
                             {'action': 'copy_to_next_year', '_selected_action': [note.pk]})
            self.assertEqual(CalendarNote.objects.filter(title='Invented holiday').count(), count, codename)

    def test_categories_are_set_from_the_list(self):
        from events.models import ClientCategory, Organization
        from events.tests.generators import OrgFactory
        first, second = OrgFactory.create(name='Invented Club'), OrgFactory.create(name='Invented Office')
        category = ClientCategory.objects.first()
        url = reverse('admin:events_organization_changelist')
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'name="form-0-category"')
        rows = page.context['cl'].result_list
        data = {'form-TOTAL_FORMS': str(len(rows)), 'form-INITIAL_FORMS': str(len(rows)), '_save': 'Save'}
        for i, org in enumerate(rows):
            data['form-%d-id' % i] = str(org.pk)
            data['form-%d-category' % i] = str(category.pk)
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(set(Organization.objects.filter(pk__in=[first.pk, second.pk])
                             .values_list('category', flat=True)), {category.pk})

    def test_an_events_people_are_picked_by_typing_and_not_in_a_menu_of_every_account(self):
        from events.tests.generators import UserFactory
        someone = UserFactory.create(first_name='Invented', last_name='Bystander')
        for event, name in ((Event2019Factory.create(), 'events_event2019'), (EventFactory.create(), 'events_event')):
            page = self.client.get(reverse('admin:%s_change' % name, args=[event.pk]))
            for field in ('submitted_by', 'contact', 'lnl_contact', 'user'):
                self.assertContains(page, 'data-field-name="%s"' % field)
            self.assertNotContains(page, str(someone))

    def test_an_officer_with_the_admin_may_say_what_a_category_counts_as(self):
        from importlib import import_module
        from django.apps import apps
        from django.contrib.auth.models import Group
        from events.models import ClientCategory
        category, url = ClientCategory.objects.get(name='External'), 'admin:events_clientcategory_change'
        officer = Group.objects.get_or_create(name='Officer')[0]
        self.user.is_superuser, self.user.is_staff = False, True
        self.user.save()
        self.user.groups.set([officer])
        address = reverse(url, args=[category.pk])
        migration = import_module('events.migrations.0102_officers_edit_client_categories')
        for step, status in ((migration.take_back, 403), (migration.let_officers, 200), (migration.take_back, 403)):
            step(apps, None)
            self.assertEqual(self.client.get(address).status_code, status)


class WhoOpensAnEventTests(ViewTestCase):
    """An event's admin pages show all of it, so they take seeing all of it on the site as well as the admin's own
    permission. A crew chief report that isn't handed in is its author's alone there too."""
    SITE = ('view_hidden_event', 'event_view_sensitive', 'view_event_billing')

    def allow(self, *codenames):
        from django.contrib.auth.models import Permission
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='events', codename__in=codenames))

    def test_an_events_pages_take_seeing_all_of_it_on_the_site(self):
        event = Event2019Factory.create(event_name='Invented Banquet', visibility='officers', internal_notes='Invented note')
        pages = (reverse('admin:events_baseevent_changelist'), reverse('admin:events_event2019_change', args=[event.pk]),
                 reverse('admin:events_baseevent_history', args=[event.pk]))
        for missing in self.SITE:
            self.user.user_permissions.clear()
            self.allow('view_baseevent', 'view_event2019', 'change_baseevent', 'change_event2019',
                       *(name for name in self.SITE if name != missing))
            for page in pages:
                self.assertEqual(self.client.get(page).status_code, 403, (missing, page))
        self.allow(*self.SITE)
        for page in pages:
            self.assertContains(self.client.get(page), 'Invented', msg_prefix=page)
        self.user.user_permissions.clear()
        self.allow(*self.SITE)  # and never without the admin's own permission
        self.assertEqual(self.client.get(pages[0]).status_code, 403)

    def test_rows_that_name_their_event_take_the_same(self):
        """Its hours, reports, quotes, extras and survey answers: their lists and their pages, which only
        read. The list behind the box's look-up is the event list itself."""
        event = Event2019Factory.create(event_name='Invented Banquet', visibility='officers')
        person = UserFactory.create()
        extra = Extra.objects.create(name='Hazer', cost=1, category=CategoryFactory.create())
        answers = {field.name: 1 for field in PostEventSurvey._meta.fields if field.get_internal_type() == 'IntegerField'}
        rows = [Hours.objects.create(event=event, user=person, hours=1),
                CCReport.objects.create(event=event, crew_chief=person, report='All went well'),
                Quote.objects.create(event=event),
                ExtraInstance.objects.create(event=event, extra=extra, quant=1),
                SurveyResponse.objects.create(event=event, person=person),
                PostEventSurvey.objects.create(event=event, person=person, **answers)]
        for row in rows:
            name = row._meta.model_name
            address = 'admin:events_%s_' % name
            pages = [reverse(address + 'changelist'), reverse(address + 'change', args=[row.pk])]
            own = ['%s_%s' % (may, name) for may in ('view', 'add', 'change', 'delete')]
            for missing in self.SITE:
                self.user.user_permissions.clear()
                self.allow(*own, *(each for each in self.SITE if each != missing))
                for page in [*pages, reverse('admin:events_baseevent_changelist') + '?_popup=1']:
                    self.assertEqual(self.client.get(page).status_code, 403, (missing, page))
            self.allow(*self.SITE)
            for page in pages:
                self.assertEqual(self.client.get(page).status_code, 200, page)
            self.assertContains(self.client.get(pages[1]), 'Invented Banquet')
            self.user.user_permissions.clear()
            self.allow(*self.SITE)
            for page in pages:
                self.assertEqual(self.client.get(page).status_code, 403, page)

    def test_a_report_not_handed_in_is_its_authors_alone(self):
        author, event = UserFactory.create(), Event2019Factory.create(event_name='Invented Banquet')
        draft = CCReport.objects.create(event=event, crew_chief=author, report='Half written', draft=True)
        handed_in = CCReport.objects.create(event=event, crew_chief=UserFactory.create(), report='All went well')
        mine = CCReport.objects.create(event=event, crew_chief=self.user, report='Mine so far', draft=True)
        self.allow('view_ccreport', 'change_ccreport', *self.SITE)

        listed = self.client.get(reverse('admin:events_ccreport_changelist'))
        self.assertEqual({report.pk for report in listed.context['cl'].result_list}, {handed_in.pk, mine.pk})
        self.assertContains(self.client.get(reverse('admin:events_ccreport_change', args=[handed_in.pk])), 'All went well')
        self.assertContains(self.client.get(reverse('admin:events_ccreport_change', args=[mine.pk])), 'Mine so far')
        self.assertNotContains(self.client.get(reverse('admin:events_ccreport_change', args=[draft.pk]), follow=True),
                               'Half written')


class EventRowsTests(ViewTestCase):
    """ An event's page in the admin reads each row's menus once, however many rows the event has. Each row asked
    the database several times. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        self.event = Event2019Factory.create(event_name='Sample event')
        self.url = reverse('admin:events_event2019_change', args=[self.event.pk])

    def test_more_rows_ask_no_more(self):
        service = ServiceFactory.create()

        def add(many):
            for _ in range(many):
                ServiceInstance.objects.create(event=self.event, service=service)
                self.event.occurrences.create(name='Setup', start=self.event.datetime_start, end=self.event.datetime_end)
                StatusChange.objects.create(event=self.event, by=self.user, from_state='requested', to_state='confirmed')
                EventAttachment.objects.create(event=self.event, link='https://example.com/plot').for_service.add(service)
        self.assertQueriesHold(self.url, add)

    def test_rows_named_after_nothing_come_alone(self):
        """ A file is named after nothing else, so its rows are read without their event, its kind and its place. """
        EventAttachment.objects.create(event=self.event, link='https://example.com/plot')
        with CaptureQueriesContext(connection) as queries:
            self.assertOk(self.client.get(self.url))
        files = [query['sql'].replace('`', '"') for query in queries
                 if query['sql'].replace('`', '"').startswith('SELECT "events_eventattachment"."id"')]
        self.assertEqual(len(files), 1)
        self.assertNotIn('JOIN', files[0])

    def test_a_row_with_a_person_asks_nothing_more(self):
        """ The box shows the name of who is picked, who came with the row. The crew is only shown. """
        def add(many):
            for _ in range(many):
                someone = UserFactory.create(first_name='Robin', last_name='Sample')
                Hours.objects.create(event=self.event, user=someone, hours=2)
                crew_row(event=self.event, person=someone)
        self.assertQueriesHold(self.url, add)
        self.assertContains(self.client.get(self.url), 'selected>Robin Sample</option>', count=5)

    def test_people_are_picked_by_typing_on_a_client_a_transfer_and_a_2012_events_crew(self):
        owner, member = UserFactory.create(), UserFactory.create()
        someone = UserFactory.create(first_name='Invented', last_name='Bystander')
        org = OrgFactory.create(name='Invented Club', user_in_charge=owner)
        org.associated_users.add(member)
        transfer = OrganizationTransfer.objects.create(org=org, initiator=owner, old_user_in_charge=owner,
                                                       new_user_in_charge=member, uuid=uuid.uuid4(), expiry=timezone.now())
        old = EventFactory.create()
        old.crew.add(member)
        for name, row in (('events_organization', org), ('events_organizationtransfer', transfer), ('events_event', old)):
            page = self.client.get(reverse('admin:%s_change' % name, args=[row.pk]))
            self.assertEqual(page.status_code, 200, name)
            self.assertNotContains(page, str(someone))

        saved = self.client.post(reverse('admin:events_organization_change', args=[org.pk]), {
            'name': 'Invented Club', 'phone': '(508) 555-0100', 'exec_email': 'club@example.com',
            'user_in_charge': owner.pk, 'associated_users': [member.pk, someone.pk]})
        self.assertEqual(saved.status_code, 302, saved.context and saved.context['adminform'].form.errors)
        self.assertEqual(set(org.associated_users.all()), {member, someone})


class DuplicateTests(ViewTestCase):
    """ Duplicate opens the form for a new record, filled in from another. """

    def setUp(self):
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def test_what_only_one_can_be_stays_and_the_rows_under_it_come(self):
        kind = EventKind.objects.exclude(purpose='').first()
        kind.subtypes.create(name='Example sub-type')
        page = self.client.get('%s?copy=%d' % (reverse('admin:events_eventkind_add'), kind.pk))
        form = page.context['adminform'].form
        self.assertEqual((form['name'].value(), form['purpose'].value() or ''), ('Copy of %s' % kind.name, ''))
        self.assertContains(page, 'Example sub-type')
        self.assertEqual(self.client.post(reverse('admin:events_eventkind_add'), sent(page)).status_code, 302)
        copy = EventKind.objects.get(name='Copy of %s' % kind.name)
        self.assertEqual(copy.subtypes.count(), kind.subtypes.count())
        kind.refresh_from_db()
        self.assertTrue(kind.purpose)

    def test_every_lists_copy_opens(self):
        offered = 0
        for model, model_admin in site._registry.items():
            row = model._base_manager.first()
            if not getattr(model_admin, 'copies', False) or row is None:
                continue
            url = model_admin.duplicate_url(row)
            with self.subTest(model._meta.label):
                self.assertIn(self.client.get(url).status_code, (200, 403))
                offered += 1
        self.assertGreater(offered, 15)

    def test_not_for_an_event_nor_without_permission_to_add(self):
        event = Event2019Factory.create(event_name='Example')
        self.assertNotContains(self.client.get(reverse('admin:events_event2019_change', args=[event.pk])), '?copy=')
        self.user.is_superuser, self.user.is_staff = False, True
        self.user.save()
        self.user.user_permissions.set(Permission.objects.filter(codename__in=('view_building', 'change_building')))
        building = Building.objects.create(name='Example Hall', shortname='EH')
        for url in (reverse('admin:events_building_changelist'), reverse('admin:events_building_change', args=[building.pk])):
            self.assertNotContains(self.client.get(url), '?copy=')

    def test_a_buildings_locations_are_edited_on_its_page_and_stay_with_it(self):
        building = Building.objects.create(name='Example Hall', shortname='EH')
        room = building.location_set.create(name='Room 1')
        url = reverse('admin:events_building_change', args=[building.pk])
        self.assertContains(self.client.get(reverse('admin:events_building_changelist')),
                            '?building__id__exact=%d">1</a>' % building.pk)
        data = sent(self.client.get(url))
        data.update({'location_set-0-name': 'Room 1A', 'location_set-TOTAL_FORMS': 2, 'location_set-1-name': 'Room 2',
                     'location_set-1-building': building.pk})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(list(building.location_set.values_list('name', flat=True)), ['Room 1A', 'Room 2'])
        room.refresh_from_db()
        self.assertEqual(room.name, 'Room 1A')
        copy = self.client.get('%s?copy=%d' % (reverse('admin:events_building_add'), building.pk))
        self.assertNotContains(copy, 'Room 1A')
