"""Tests of the events pages in the Django admin: an event's history, a visibility picked there, its bills, the price list
an event was billed at, how clients sort, who may use the actions, and how much an event's rows ask the database."""
import datetime
import uuid
from types import SimpleNamespace
from unittest import mock

import reversion
from django.contrib.admin import site
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from reversion.models import Version

from data.tests.util import ViewTestCase
from events.models import (CCReport, Event, Event2019, EventAttachment, EventKind, Extra, ExtraInstance, Hours,
                           LocationRole, OrganizationTransfer, PostEventSurvey, Pricelist, Quote, ServiceInstance, ServicePrice, StatusChange, SurveyResponse)
from events.tests.generators import (crew_row, Event2019Factory, EventFactory, CategoryFactory, OrgFactory, ServiceFactory,
                                     UserFactory)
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

    def test_save_as_new_leaves_the_old_list_alone(self):
        self.bill()
        self.assertEqual(self.save(cost=120, name="FY28", _saveasnew='Save as new').status_code, 302)
        self.assertEqual(self.price.cost, 100)
        self.assertEqual(Pricelist.objects.get(name="FY28").serviceprice_set.get().cost, 120)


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

    def test_an_events_people_are_asked_for_by_number_and_not_in_a_menu_of_every_account(self):
        from events.tests.generators import UserFactory
        someone = UserFactory.create(first_name='Invented', last_name='Bystander')
        for event, name in ((Event2019Factory.create(), 'events_event2019'), (EventFactory.create(), 'events_event')):
            page = self.client.get(reverse('admin:%s_change' % name, args=[event.pk]))
            for field in ('submitted_by', 'contact', 'lnl_contact', 'hours-0-user'):
                self.assertContains(page, '<input type="text" name="%s"' % field)
                self.assertNotContains(page, '<select name="%s"' % field)
            if name == 'events_event2019':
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
        """Its hours, reports, quotes, extras and survey answers: their lists, their pages, and the event a new one's box
        names. The list behind the box's look-up is the event list itself."""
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
            if not name.endswith(('response', 'survey')):  # nobody adds an answer in the admin
                pages += [reverse(address + 'add') + '?event=%d' % event.pk, reverse(address + 'delete', args=[row.pk])]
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

    def test_a_row_with_a_person_asks_only_who_they_are(self):
        """ A person asked for by number has their name beside the box, which is the one look-up a row. """
        def asked():
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get(self.url))
            return len(queries)

        def add(many):
            for _ in range(many):
                someone = UserFactory.create()
                Hours.objects.create(event=self.event, user=someone, hours=2)
                crew_row(event=self.event, person=someone)
        add(2)
        asked()  # the first look fills Django's own caches
        two = asked()
        add(3)
        self.assertEqual(asked() - two, 2 * 3)

    def test_people_are_asked_for_by_number_on_a_client_a_transfer_and_a_2012_events_crew(self):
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

        # Typed as numbers with commas between them, a client's people are saved as they were from the menu
        saved = self.client.post(reverse('admin:events_organization_change', args=[org.pk]), {
            'name': 'Invented Club', 'phone': '(508) 555-0100', 'exec_email': 'club@example.com', 'email_exec': 'on',
            'user_in_charge': owner.pk, 'associated_users': '%d,%d' % (member.pk, someone.pk)})
        self.assertEqual(saved.status_code, 302, saved.context and saved.context['adminform'].form.errors)
        self.assertEqual(set(org.associated_users.all()), {member, someone})
