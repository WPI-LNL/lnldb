"""Tests of the event pages: making, editing and moving one event through its steps, its crew, hours, files, charges and
reports, the client's Workday form, the event lists and their feeds, Home, the survey results, the template tags, the
lookups and the event form's fields."""
import logging
from unittest import mock

from django.urls import reverse
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.contrib.messages import get_messages
from django.http import QueryDict
from django.test import TestCase
from django.test.client import RequestFactory
from data.models import ClubDetails
from data.tests.util import ViewTestCase
from finance.models import Billing, MultiBilling
from django.utils import timezone
from reversion.models import Version

from .generators import (mark, UserFactory, CCReportFactory, EventFactory, Event2019Factory, OrgFactory, LeadFactory,
                         ServiceFactory)
from .. import models, lookups, cal
from ..templatetags import append_get, gpa_scale_emoji


logging.disable(logging.WARNING)


class EventBasicViewTest(ViewTestCase):
    def setup(self):
        self.e = EventFactory.create(event_name="Test Event")
        self.e2 = EventFactory.create(event_name="Other Test Event")
        self.e3 = Event2019Factory.create(event_name="2019 Test Event")
        self.report = CCReportFactory.create(event=self.e)
        self.org = OrgFactory.create(name="Test Org")

    def test_detail(self):
        self.setup()

        self.e2.set_visibility('involved')
        self.e2.save()

        # By default, user should not have permission to view event details
        self.assertOk(self.client.get(reverse('events:detail', args=[self.e.pk])), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:detail", args=[self.e.pk])))

        # Check that you need permission to view a sensitive event
        self.assertOk(self.client.get(reverse("events:detail", args=[self.e2.pk])), 403)

        permission = Permission.objects.get(codename="view_hidden_event")
        self.user.user_permissions.add(permission)

        # Check that we get no errors when including survey results (will need permission)
        permission = Permission.objects.get(codename="view_posteventsurveyresults")
        self.user.user_permissions.add(permission)

        models.PostEventSurvey.objects.create(event=self.e, person=self.user, services_quality=1, lighting_quality=2,
                                              sound_quality=3, work_order_method=1, work_order_experience=4,
                                              work_order_ease=1, communication_responsiveness=0, pricelist_ux=1,
                                              setup_on_time=2, crew_respectfulness=3, price_appropriate=4,
                                              customer_would_return=4, comments="Things were alright")
        models.PostEventSurvey.objects.create(event=self.e2, person=self.user, services_quality=-1,
                                              lighting_quality=-1, sound_quality=-1, work_order_method=2,
                                              work_order_experience=-1, work_order_ease=-1, pricelist_ux=-1,
                                              communication_responsiveness=-1, setup_on_time=-1, crew_respectfulness=-1,
                                              price_appropriate=-1, customer_would_return=-1)

        self.assertOk(self.client.get(reverse("events:detail", args=[self.e.pk])))
        self.assertOk(self.client.get(reverse("events:detail", args=[self.e2.pk])))

    def test_billing_tab_of_a_billed_event_entered_after_it_started(self):
        self.setup()
        self.user.is_superuser = True
        self.user.save()
        mark(self.e3, approved=True, reviewed=True)
        self.e3.save()
        models.BaseEvent.objects.filter(pk=self.e3.pk).update(datetime_start=timezone.now() - timezone.timedelta(days=2))
        models.EventArbitrary.objects.create(event=self.e3, key_name="Video wall", key_value=12000, key_quantity=2)
        models.EventArbitrary.objects.create(event=self.e3, key_name="Loan", key_value=0)
        models.EventArbitrary.objects.create(event=self.e3, key_name="Credit", key_value=-45)
        address = reverse("events:detail", args=[self.e3.pk])
        new_bill = '<a class="btn %s" href="' + reverse("finance:bill-new", args=[self.e3.pk]) + '">Add bill</a>'

        page = self.client.get(address)
        self.assertContains(page, new_bill % 'btn-primary', html=True)
        self.assertContains(page, "booked after it started")
        self.assertContains(page, "$24,000.00")  # as the invoice writes it
        self.assertContains(page, "Video wall ($12,000.00)")
        self.assertContains(page, "Credit (-$45.00)")
        self.assertNotContains(page, "-$0.00")

        # A second bill is only a correction, so it isn't offered as the next step
        Billing.objects.create(event=self.e3, date_billed=timezone.now().date(), amount=24000)
        self.assertContains(self.client.get(address), new_bill % 'btn-outline-secondary', html=True)

    def test_new_event(self):
        self.setup()
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)  # who enters one sees it while a member
        pricelist1 = models.Pricelist.objects.create(name="FY26")
        pricelist2 = models.Pricelist.objects.create(name="FY27")

        self.assertOk(self.client.get(reverse("events:new")), 403)

        permission = Permission.objects.get(codename="add_raw_event")
        self.user.user_permissions.add(permission)

        # Will also need the following for adjusting required fields
        permission = Permission.objects.get(codename="edit_event_times")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="edit_event_text")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="view_event_billing")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:new")))

        # Verify pricelist defaults
        self.assertEqual(self.client.get(reverse("events:new")).context['form'].initial['pricelist'], pricelist2)

        pricelist1.is_default_pricelist = True
        pricelist1.save()
        self.assertEqual(self.client.get(reverse("events:new")).context['form'].initial['pricelist'], pricelist1)

        building = models.Building.objects.create(name="Fuller Laboratories", shortname="FL")
        booth = models.Location.objects.create(name="Booth", building=building)
        category = models.Category.objects.create(name="Lighting")
        service = ServiceFactory.create(category=category)
        valid_data = {
            "event_name": "New Event",
            "location": str(booth.pk),
            "description": "A new test event for stuff",
            "internal_notes": "",
            "billed_in_bulk": False,
            "sensitive": False,
            "test_event": True,
            "entered_into_workday": False,
            "send_survey": True,
            "org": "|",
            "reference_code": "",
            "datetime_setup_complete_0": timezone.localdate(),
            "datetime_setup_complete_1": timezone.now().time(),
            "datetime_start_0": timezone.localdate(),
            "datetime_start_1": timezone.now().time(),
            "datetime_end_0": timezone.localdate(),
            "datetime_end_1": timezone.now().time(),
            "serviceinstance_set-TOTAL_FORMS": 1,
            "serviceinstance_set-INITIAL_FORMS": 0,
            "serviceinstance_set-MIN_NUM_FORMS": 0,
            "serviceinstance_set-MAX_NUM_FORMS": 1000,
            "serviceinstance_set-0-id": '',
            "serviceinstance_set-0-service": str(service.pk),
            "serviceinstance_set-0-detail": "Services for things and stuff",
            "save": "Save Changes"
        }

        # Services aren't on the form: any sent are ignored, and the new event goes on to its services page
        self.assertRedirects(self.client.post(reverse("events:new"), valid_data), reverse("events:services", args=[4]))
        made = models.Event2019.objects.get(event_name="New Event")
        self.assertFalse(made.serviceinstance_set.exists())

    def test_automatic_combo_discount(self):
        self.setup()
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)  # who enters one sees it while a member
        self.assertOk(self.client.get(reverse("events:new")), 403)

        permission = Permission.objects.get(codename="add_raw_event")
        self.user.user_permissions.add(permission)

        # Will also need the following for adjusting required fields
        permission = Permission.objects.get(codename="edit_event_times")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="edit_event_text")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:new")))

        building = models.Building.objects.create(name="Fuller Laboratories", shortname="FL")
        booth = models.Location.objects.create(name="Booth", building=building)

        lighting = models.Category.objects.create(name="Lighting")
        lighting_service = ServiceFactory.create(category=lighting)
        sound = models.Category.objects.create(name="Sound")
        sound_service = ServiceFactory.create(category=sound)

        combo_discount = models.Discount.objects.create(name="Combo Discount")
        combo_discount.categories.add(lighting)
        combo_discount.categories.add(sound)
        combo_discount.required_categories.add(lighting)
        combo_discount.required_categories.add(sound)

        pricelist = models.Pricelist.objects.create(name="test pricelist")
        models.DiscountPrice.objects.create(pricelist=pricelist, discount=combo_discount, percent=10)
        models.ServicePrice.objects.create(service=lighting_service, pricelist=pricelist, cost=10)
        models.ServicePrice.objects.create(service=sound_service, pricelist=pricelist, cost=10)

        valid_data = {
            "event_name": "New Event",
            "location": str(booth.pk),
            "description": "A new test event for stuff",
            "internal_notes": "",
            "billed_in_bulk": False,
            "sensitive": False,
            "test_event": True,
            "entered_into_workday": False,
            "send_survey": True,
            "org": "|",
            "reference_code": "",
            "datetime_setup_complete_0": timezone.localdate(),
            "datetime_setup_complete_1": timezone.now().time(),
            "datetime_start_0": timezone.localdate(),
            "datetime_start_1": timezone.now().time(),
            "datetime_end_0": timezone.localdate(),
            "datetime_end_1": timezone.now().time(),
            "serviceinstance_set-TOTAL_FORMS": 1,
            "serviceinstance_set-INITIAL_FORMS": 0,
            "serviceinstance_set-MIN_NUM_FORMS": 0,
            "serviceinstance_set-MAX_NUM_FORMS": 1000,
            "serviceinstance_set-0-id": '',
            "serviceinstance_set-0-service": str(lighting_service.pk),
            "serviceinstance_set-0-detail": "Services for things and stuff",
            "pricelist": str(pricelist.pk),
            "save": "Save Changes"
        }

        self.user.user_permissions.add(Permission.objects.get(codename="adjust_event_charges"))
        self.assertRedirects(self.client.post(reverse("events:new"), valid_data), reverse("events:services", args=[4]))
        event = models.Event2019.objects.get(event_name="New Event")
        services_page = reverse("events:services", args=[event.pk])

        def add(category, service, lines):
            """Add one service on the services page, keeping the lines already booked."""
            data = {}
            for each in (lighting, sound):
                data.update({'new_%d-TOTAL_FORMS' % each.pk: 0, 'new_%d-INITIAL_FORMS' % each.pk: 0})
            for line in lines:
                data.update({'line_%d_service' % line.pk: line.service_id, 'line_%d_detail' % line.pk: '',
                             'line_%d_order' % line.pk: line.order})
            data.update({'new_%d-TOTAL_FORMS' % category.pk: 1, 'new_%d-0-service' % category.pk: service.pk})
            self.client.post(services_page, data)

        # discount requires both sound and lighting, but only lighting so far, so no automatic discount
        add(lighting, lighting_service, [])
        self.assertFalse(event.applied_discounts.exists())

        # event now has services in all of the required categories, so the discount should automatically apply
        add(sound, sound_service, list(event.serviceinstance_set.all()))
        self.assertEqual(event.serviceinstance_set.count(), 2)
        self.assertTrue(event.applied_discounts.contains(combo_discount))

    def test_edit(self):
        self.setup()

        category = models.Category.objects.create(name="Projection", is_projection=True)
        proj = models.Projection.objects.create(longname="Digital Projection", base_cost=100.00,
                                                addtl_cost=5.00, category=category)
        self.e.projection = proj
        mark(self.e, reviewed=True)
        self.e.save()

        self.assertOk(self.client.get(reverse('events:edit', args=[self.e.pk])), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse('events:edit', args=[self.e.pk])))

        LeadFactory.create(crew_chief=self.user, event=self.e)

        # Bad input
        self.assertOk(self.client.post(reverse('events:edit', args=[self.e.pk])), status_code=400)

        building = models.Building.objects.create(name="Fuller Laboratories", shortname="FL")
        booth = models.Location.objects.create(name="Booth", building=building)
        valid_data = {
            "event_name": "Edited event",
            "location": str(booth.pk),
            "description": "A new test event for stuff",
            "internal_notes": "",
            "billed_in_bulk": False,
            "sensitive": False,
            "test_event": False,
            "org": "|",
            "datetime_setup_complete_0": timezone.localdate(),
            "datetime_setup_complete_1": timezone.now().time(),
            "datetime_start_0": timezone.localdate(),
            "datetime_start_1": timezone.now().time(),
            "datetime_end_0": timezone.localdate(),
            "datetime_end_1": timezone.now().time(),
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse('events:edit', args=[self.e.pk]), valid_data),
                             reverse('events:detail', args=[self.e.pk]))

        self.e.refresh_from_db()
        self.assertEqual(self.e.event_name, "Edited event")
    
    def test_edit_2019(self):
        self.setup()

        pricelist1 = models.Pricelist.objects.create(name="FY26")
        pricelist2 = models.Pricelist.objects.create(name="FY27")
        pricelist1.is_default_pricelist = True
        pricelist1.save()

        self.e3.pricelist = pricelist2
        self.e3.save()

        self.assertOk(self.client.get(reverse('events:edit', args=[self.e3.pk])), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse('events:edit', args=[self.e3.pk])))

        # Verify pricelist is not changed in initial form
        self.assertEqual(self.client.get(reverse("events:edit", args=[self.e3.pk])).context['form'].instance.pricelist, pricelist2)


        LeadFactory.create(crew_chief=self.user, event=self.e3)

        # Bad input
        self.assertOk(self.client.post(reverse('events:edit', args=[self.e3.pk])), status_code=400)

        building = models.Building.objects.create(name="Fuller Laboratories", shortname="FL")
        booth = models.Location.objects.create(name="Booth", building=building)
        category = models.Category.objects.create(name="Lighting")
        service = ServiceFactory.create(category=category)
        # Services sent to this page are ignored (they have their own), and a crew chief can't change the price list:
        # which list it is, is for officers.
        models.ServicePrice.objects.create(pricelist=pricelist2, service=service, cost=10)
        valid_data = {
            "event_name": "Edited Event",
            "location": str(booth.pk),
            "description": "A new test event for stuff",
            "internal_notes": "",
            "billed_in_bulk": False,
            "sensitive": False,
            "test_event": True,
            "entered_into_workday": False,
            "send_survey": True,
            "org": "|",
            "reference_code": "",
            "datetime_setup_complete_0": timezone.localdate(),
            "datetime_setup_complete_1": timezone.now().time(),
            "datetime_start_0": timezone.localdate(),
            "datetime_start_1": timezone.now().time(),
            "datetime_end_0": timezone.localdate(),
            "datetime_end_1": timezone.now().time(),
            "serviceinstance_set-TOTAL_FORMS": 1,
            "serviceinstance_set-INITIAL_FORMS": 0,
            "serviceinstance_set-MIN_NUM_FORMS": 0,
            "serviceinstance_set-MAX_NUM_FORMS": 1000,
            "serviceinstance_set-0-id": '',
            "serviceinstance_set-0-service": str(service.pk),
            "serviceinstance_set-0-detail": "Services for things and stuff",
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse('events:edit', args=[self.e3.pk]), valid_data),
                             reverse('events:detail', args=[self.e3.pk]))

        self.e3.refresh_from_db()
        self.assertEqual((self.e3.event_name, self.e3.pricelist), ("Edited Event", pricelist2))

        # Its history names the fields as the form does
        comment = Version.objects.get_for_object(self.e3).first().revision.comment
        self.assertTrue(comment.startswith('Edited - Fields changed: Name, '), comment)
        self.assertNotIn('_', comment)

    def test_the_edit_page_leaves_services_alone(self):
        """ Services have their own page: the edit page neither shows nor changes them. """
        self.setup()
        service = ServiceFactory.create()
        booked = models.ServiceInstance.objects.create(event=self.e3, service=service, detail="As asked")
        data = {
            "serviceinstance_set-TOTAL_FORMS": 1,
            "serviceinstance_set-INITIAL_FORMS": 1,
            "serviceinstance_set-0-id": str(booked.pk),
            "serviceinstance_set-0-service": str(service.pk),
            "serviceinstance_set-0-detail": "Changed",
            "reference_code": "",
            "save": "Save Changes"
        }
        url = reverse('events:edit', args=[self.e3.pk])
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_events", "adjust_event_charges")))
        self.assertNotContains(self.client.get(url), "As asked")
        self.client.post(url, data)
        booked.refresh_from_db()
        self.assertEqual(booked.detail, "As asked")

    def test_edit_page_hides_a_hidden_event(self):
        self.setup()
        self.e3.set_visibility('involved')
        self.e3.save()
        self.user.user_permissions.add(Permission.objects.get(codename="view_events"))
        self.assertOk(self.client.get(reverse('events:edit', args=[self.e3.pk])), 403)
        self.user.user_permissions.add(Permission.objects.get(codename="view_hidden_event"))
        self.assertOk(self.client.get(reverse('events:edit', args=[self.e3.pk])))

    def test_duplicate_event(self):
        self.setup()
        
        # someone without the permission is refused
        self.assertOk(self.client.get(reverse('events:duplicate', args=[self.e.pk])), 403)

        # grant the correct permission
        permission = Permission.objects.get(codename="add_raw_event")
        self.user.user_permissions.add(permission)

        # should be unable to duplicate old events (pre-Event19)
        self.assertOk(self.client.get(reverse('events:duplicate', args=[self.e.pk])), 404)

        # nor one they can't see
        self.assertOk(self.client.get(reverse('events:duplicate', args=[self.e3.pk])), 403)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("view_events", "view_hidden_event")))
        self.assertOk(self.client.get(reverse('events:duplicate', args=[self.e3.pk])))

    def test_approve_does_not_name_sensitive_unbilled_events(self):
        """ The approval page warns about a client's unpaid bills without naming hidden events (#426). """
        import datetime
        from finance.models import Billing
        self.setup()
        self.e3.org.add(self.org)
        for event, sensitive in ((self.e, False), (self.e2, True)):
            event.set_visibility('involved' if sensitive else 'public')
            event.save()
            event.org.add(self.org)
            Billing.objects.create(event=event, date_billed=datetime.date.today(), amount=10)
        for codename in ('approve_event', 'view_events'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

        page = self.client.get(reverse("events:approve", args=[self.e3.pk])).content.decode()
        self.assertIn("Test Event", page)
        self.assertNotIn("Other Test Event", page)
        self.assertIn("1 hidden event", page)

        self.user.user_permissions.add(Permission.objects.get(codename='view_hidden_event'))
        page = self.client.get(reverse("events:approve", args=[self.e3.pk])).content.decode()
        self.assertIn("Other Test Event", page)

    def test_approve_warns_about_2019_events_with_unpaid_bills(self):
        import datetime
        from finance.models import Billing
        self.setup()
        unpaid = Event2019Factory.create(event_name="Unpaid 2019 Show")
        paid = Event2019Factory.create(event_name="Settled 2019 Show")
        for event in (self.e3, unpaid, paid):
            event.org.add(self.org)
        Billing.objects.create(event=unpaid, date_billed=datetime.date.today(), amount=10)
        Billing.objects.create(event=paid, date_billed=datetime.date.today(), date_paid=datetime.date.today(),
                               amount=10)
        for codename in ('approve_event', 'view_events'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

        page = self.client.get(reverse("events:approve", args=[self.e3.pk]))
        self.assertContains(page, "Unpaid 2019 Show")
        self.assertNotContains(page, "Settled 2019 Show")

    def test_reviewremind(self):
        self.setup()

        # By default, user should not have this power
        self.assertOk(self.client.post(reverse("events:remind", args=[self.e.pk, self.user.pk])), 403)

        permission = Permission.objects.get(codename="review_event")
        self.user.user_permissions.add(permission)

        # This user will also need view_events permissions for redirects
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        # Should now redirect as event has not yet been approved
        self.assertRedirects(self.client.post(reverse("events:remind", args=[self.e.pk, self.user.pk])),
                             reverse("events:detail", args=[self.e.pk]))

        mark(self.e, approved=True)
        mark(self.e, reviewed=False)
        self.e.save()

        # Someone who isn't a crew chief of it isn't reminded
        self.client.post(reverse("events:remind", args=[self.e.pk, self.user.pk]))
        self.assertFalse(models.ReportReminder.objects.exists())

        # Add CC
        LeadFactory.create(crew_chief=self.user, event=self.e)

        self.assertRedirects(self.client.post(reverse("events:remind", args=[self.e.pk, self.user.pk])),
                             reverse("events:review", args=[self.e.pk]))

    def test_remindall(self):
        self.setup()

        # By default, user should not have this power
        self.assertOk(self.client.post(reverse("events:remindall", args=[self.e.pk])), 403)

        permission = Permission.objects.get(codename="review_event")
        self.user.user_permissions.add(permission)

        # This user will also need view_events permissions for redirects
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        # Should now redirect as event has not yet been approved
        self.assertRedirects(self.client.post(reverse("events:remindall", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]))

        mark(self.e, reviewed=False)
        mark(self.e, approved=True)
        self.e.save()

        # All crew chiefs have already submitted reports
        self.assertRedirects(self.client.post(reverse("events:remindall", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]) + "#reports")

        # Add CC
        building = models.Building.objects.create(name="New Academic Building Next to the Library", shortname="NABNTTL")
        models.Location.objects.create(name="NABNTTL", building=building)

        LeadFactory.create(crew_chief=self.user, event=self.e)

        self.assertRedirects(self.client.post(reverse("events:remindall", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]) + "#reports")

        # Supply next URL
        self.assertRedirects(self.client.post(reverse("events:remindall", args=[self.e.pk]) + '?next=' + reverse("home")),
                             reverse("home"))

    def test_a_reminder_says_whether_it_was_sent(self):
        from unittest import mock
        from accounts.models import UserPreferences
        self.setup()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('review_event', 'view_events')))
        mark(self.e, approved=True)
        mark(self.e, reviewed=False)
        self.e.save()
        other = UserFactory.create()
        LeadFactory.create(crew_chief=self.user, event=self.e)
        LeadFactory.create(crew_chief=other, event=self.e)
        UserPreferences.objects.update_or_create(user=self.user, defaults={'ignore_user_action': True})

        def said(url):
            return [str(message) for message in self.client.post(url, follow=True).context['messages']]

        # Their own reminder is off, and the other chief's goes
        self.assertEqual(said(reverse("events:remind", args=[self.e.pk, self.user.pk])),
                         ["You weren't reminded: you turned off messages about what you do yourself."])
        models.ReportReminder.objects.all().delete()
        self.assertEqual(sorted(said(reverse("events:remindall", args=[self.e.pk]))),
                         ['Reminder sent.', "You weren't reminded: you turned off messages about what you do yourself."])
        # With the mail server down nothing is claimed, and the page still comes back
        models.ReportReminder.objects.all().delete()
        with mock.patch('events.reminders._send', side_effect=OSError('mail is down')), self.assertLogs('events.views.reports'):
            self.assertEqual(said(reverse("events:remind", args=[self.e.pk, other.pk])),
                             ['1 reminder could not be sent. Try again.'])
            self.assertIn('1 reminder could not be sent. Try again.', said(reverse("events:remindall", args=[self.e.pk])))
        self.assertFalse(models.ReportReminder.objects.exists())

    def test_an_address_that_isnt_an_events_number_is_not_found(self):
        self.user.is_superuser = True
        self.user.save()
        for page in ('view/abc/', 'edit/abc/', 'view/abc/pdf/', 'abc/download/ics/', 'attachments/abc/'):
            self.assertOk(self.client.get(reverse('events:list') + page), 404)
        event = Event2019Factory.create(event_name='Show')
        self.assertOk(self.client.post(reverse('events:pull-list-copy', args=[event.pk]), {'source': 'abc'}), 404)

    def test_following_a_link_reminds_and_removes_nobody(self):
        self.setup()
        self.e.crew.add(self.user)
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=("review_event", "view_events", "edit_event_hours")))
        for name, args in (("remind", [self.user.pk]), ("remindall", []), ("remove-crew", [self.user.pk])):
            self.assertOk(self.client.get(reverse("events:" + name, args=[self.e.pk, *args])), 405)
        self.assertTrue(self.e.crew.exists())

    def test_rmcrew(self):
        self.setup()

        self.e.crew.add(self.user)

        # By default user should not have permission to do this
        self.assertOk(self.client.post(reverse("events:remove-crew", args=[self.e.pk, self.user.pk])), 403)

        self.user.user_permissions.add(*Permission.objects.filter(codename__in=("edit_event_hours", "view_events")))

        self.assertRedirects(self.client.post(reverse("events:remove-crew", args=[self.e.pk, self.user.pk])),
                             reverse("events:add-crew", args=[self.e.pk]))

        # Check that crew member has been removed
        self.assertNotIn(self.user, self.e.crew.all())

        # If event is closed, redirect to detail page
        mark(self.e, closed=True)
        self.e.save()
        self.assertRedirects(self.client.post(reverse("events:remove-crew", args=[self.e.pk, self.user.pk])),
                             reverse("events:detail", args=[self.e.pk]))

    def test_assigncrew(self):
        self.setup()

        # By default user should not have permission to do this
        self.assertOk(self.client.get(reverse("events:add-crew", args=[self.e.pk])), 403)

        permission = Permission.objects.get(codename="edit_event_hours")
        self.user.user_permissions.add(permission)

        # Will also need view_events permission for redirect
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:add-crew", args=[self.e.pk])))

        # Check that page redirects if event is already closed
        mark(self.e, closed=True)
        self.e.save()
        self.assertRedirects(self.client.get(reverse("events:add-crew", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]))

        mark(self.e, closed=False)
        self.e.save()

        # Check that new (2019) events display the crew detail page instead
        self.assertRedirects(self.client.get(reverse("events:add-crew", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]) + "#crew")

        # Check valid data
        valid_data = {
            "crew": [str(self.user.pk)],
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse("events:add-crew", args=[self.e.pk]), valid_data),
                             reverse("events:detail", args=[self.e.pk]))

        self.assertIn(self.user, self.e.crew.all())

    def test_hours_bulk(self):
        self.setup()

        # By default, user should not have permission to access this page
        self.assertOk(self.client.get(reverse("events:add-bulk-crew", args=[self.e.pk])), 403)

        self.e.datetime_end = timezone.now() + timezone.timedelta(days=-15)
        self.e.save()
        building = models.Building.objects.create(name="Waste of Space", shortname="Foisie")
        models.Location.objects.create(name="Propaganda Wall", building=building)
        # Adding a user as a crew chief should give them the permissions they need
        LeadFactory.create(crew_chief=self.user, event=self.e)

        # An event that ended two weeks ago still takes hours
        self.assertOk(self.client.get(reverse("events:add-bulk-crew", args=[self.e.pk])))

        # A closed event still takes hours
        self.e.datetime_end = timezone.now()
        mark(self.e, closed=True)
        self.e.save()

        # Would be best to have view_events permissions for redirect
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:add-bulk-crew", args=[self.e.pk])))

        mark(self.e, closed=False)
        self.e.save()

        # Otherwise check that everything loads ok
        self.assertOk(self.client.get(reverse("events:add-bulk-crew", args=[self.e.pk])))

        # Check that we can submit valid data
        valid_data = {
            "hours-TOTAL_FORMS": 1,
            "hours-INITIAL_FORMS": 0,
            "hours-MIN_NUM_FORMS": 0,
            "hours-MAX_NUM_FORMS": 1000,
            "hours-0-user": str(self.user.pk),
            "hours-0-hours": 5.00,
            "hours-0-category": "",
            "hours-0-service": "",
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse("events:add-bulk-crew", args=[self.e.pk]), valid_data),
                             reverse("events:detail", args=[self.e.pk]) + '#reports')

    def test_crew_tracker(self):
        self.assertOk(self.client.get(reverse("events:crew-tracker")))

        # Ensure POST is not permitted
        self.assertOk(self.client.post(reverse("events:crew-tracker")), 405)

    def test_positions_page_on_a_closed_event(self):
        self.setup()
        for codename in ("assign_positions", "view_events"):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        for event in (self.e, self.e3):
            url = reverse("events:chiefs", args=[event.pk])
            self.assertOk(self.client.get(url))
            mark(event, closed=True)
            event.save()
            self.assertRedirects(self.client.get(url), reverse("events:detail", args=[event.pk]))

    def test_assignattach(self):
        self.setup()

        # By default, should not have permission to modify attachments
        self.assertOk(self.client.get(reverse("events:files", args=[self.e.pk])), 403)

        permission = Permission.objects.get(codename="event_attachments")
        self.user.user_permissions.add(permission)

        # Will need view_events permission for redirect
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        # Check that we redirect to detail page if event is closed
        mark(self.e, closed=True)
        self.e.save()

        self.assertRedirects(self.client.get(reverse("events:files", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]))

        mark(self.e, closed=False)
        self.e.save()

        # Everything should load ok
        self.assertOk(self.client.get(reverse("events:files", args=[self.e.pk])))

        proj = models.Category.objects.create(name="Projection", is_projection=True)
        dp = models.Projection.objects.create(category=proj, longname="Digital Projection",
                                              base_cost=1.00, addtl_cost=1.00)
        self.e.projection = dp
        self.e.save()
        LeadFactory(crew_chief=self.user, event=self.e)

        valid_data = {
            "attachments-TOTAL_FORMS": 1,
            "attachments-INITIAL_FORMS": 0,
            "attachments-MIN_NUM_FORMS": 0,
            "attachments-MAX_NUM_FORMS": 1000,
            "attachments-0-for_service": str(dp.pk),
            "attachments-0-attachment": SimpleUploadedFile('test.txt', b"some content"),
            "attachments-0-note": ""
        }

        # Check that we can add attachment ok
        self.assertRedirects(self.client.post(reverse("events:files", args=[self.e.pk]), valid_data),
                             reverse("events:detail", args=[self.e.pk]) + '#files')

    def test_ics_download(self):
        self.setup()
        self.assertOk(self.client.get(reverse('events:ics', args=[self.e.pk])), 403)

        # The same rule as the event page: view_events, and view_hidden_event as well for a hidden one
        self.user.user_permissions.add(Permission.objects.get(codename="view_events"))
        self.e.set_visibility('involved')
        self.e.save()
        self.assertOk(self.client.get(reverse('events:ics', args=[self.e.pk])), 403)
        self.e.set_visibility('public')
        self.e.save()

        resp = self.client.get(reverse('events:ics', args=[self.e.pk]))
        self.assertEqual(resp.get('Content-Disposition'), "attachment; filename=event.ics")

    def test_extras(self):
        self.setup()

        category = models.Category.objects.create(name="Lighting")
        extra = models.Extra.objects.create(name="Mirror Ball", cost=4500.99, desc="A very nice mirror ball.",
                                            category=category)

        # By default, should not have permission to modify extras
        self.assertOk(self.client.get(reverse("events:extras", args=[self.e.pk])), 403)

        permission = Permission.objects.get(codename="adjust_event_charges")
        self.user.user_permissions.add(permission)

        # Will need view_events permissions for redirect
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        mark(self.e, closed=True)
        self.e.save()

        # Check that we redirect to event detail if event is already closed
        self.assertRedirects(self.client.get(reverse("events:extras", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]))

        mark(self.e, closed=False)
        self.e.save()

        # Check that page loads ok
        self.assertOk(self.client.get(reverse("events:extras", args=[self.e.pk])))

        # Check that we can submit form ok
        valid_data = {
            "extrainstance_set-TOTAL_FORMS": 1,
            "extrainstance_set-INITIAL_FORMS": 0,
            "extrainstance_set-MIN_NUM_FORMS": 0,
            "extrainstance_set-MAX_NUM_FORMS": 1000,
            "extrainstance_set-0-extra": str(extra.pk),
            "extrainstance_set-0-quant": 1
        }
        self.assertRedirects(self.client.post(reverse("events:extras", args=[self.e.pk]), valid_data),
                             reverse("events:detail", args=[self.e.pk]) + "#billing")
        self.assertTrue(models.ExtraInstance.objects.filter(event=self.e, extra=extra).exists())

        # Check disappear warning
        extra.disappear = True
        extra.save()

        self.assertOk(self.client.get(reverse("events:extras", args=[self.e.pk])))

    def test_oneoff(self):
        self.setup()

        # By default, user should not have permission to adjust one-offs
        self.assertOk(self.client.get(reverse("events:oneoffs", args=[self.e.pk])), 403)

        # Will need view_events permission for redirects
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="adjust_event_charges")
        self.user.user_permissions.add(permission)

        # Check that we redirect to detail page when event is closed
        mark(self.e, closed=True)
        self.e.save()

        self.assertRedirects(self.client.get(reverse("events:oneoffs", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]))

        mark(self.e, closed=False)
        self.e.save()

        # Check that page loads ok
        self.assertOk(self.client.get(reverse("events:oneoffs", args=[self.e.pk])))

        # Check that form can be submitted ok
        valid_data = {
            "arbitraryfees-TOTAL_FORMS": 1,
            "arbitraryfees-INITIAL_FORMS": 0,
            "arbitraryfees-MIN_NUM_FORMS": 0,
            "arbitraryfees-MAX_NUM_FORMS": 1000,
            "arbitraryfees-0-key_name": "Labor",
            "arbitraryfees-0-key_value": 50.00,
            "arbitraryfees-0-key_quantity": 100
        }

        self.assertRedirects(self.client.post(reverse("events:oneoffs", args=[self.e.pk]), valid_data),
                             reverse("events:detail", args=[self.e.pk]) + "#billing")

    def test_rentals(self):
        self.setup()

        # By default, user should not have permission to adjust sub-rentals
        self.assertOk(self.client.get(reverse("events:rentals", args=[self.e3.pk])), 403)

        # Will need view_events permission for redirects
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="adjust_event_charges")
        self.user.user_permissions.add(permission)

        # Check that we redirect to detail page for 2012 events
        self.assertRedirects(self.client.get(reverse("events:rentals", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]))

        # Check that we redirect to detail page when event is closed
        mark(self.e3, closed=True)
        self.e3.save()
        self.assertRedirects(self.client.get(reverse("events:rentals", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]))
        mark(self.e3, closed=False)
        self.e3.save()

        # Check that we redirect to detail page for 2019 events that don't have the new discounts enabled
        self.assertRedirects(self.client.get(reverse("events:rentals", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]))

        # Check that page loads ok
        self.e3.uses_new_discounts = True
        self.e3.save()
        self.assertOk(self.client.get(reverse("events:rentals", args=[self.e3.pk])))

        valid_data = {
            "rentals-TOTAL_FORMS": 1,
            "rentals-INITIAL_FORMS": 0,
            "rentals-MIN_NUM_FORMS": 0,
            "rentals-MAX_NUM_FORMS": 1000,
            "rentals-0-name": "Lights",
            "rentals-0-cost": 50.00,
            "rentals-0-quantity": 10,
            "rentals-0-rental_fee_enabled": True,
        }

        self.assertRedirects(self.client.post(reverse("events:rentals", args=[self.e3.pk]), valid_data),
                             reverse("events:detail", args=[self.e3.pk]) + "#billing")

    def test_occurrences(self):
        self.setup()

        # By default, user should not have permission to adjust event occurrences
        self.assertOk(self.client.get(reverse("events:occurrences", args=[self.e3.pk])), 403)

        # Will need view_events permission for redirects
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        permission = Permission.objects.get(codename="edit_event_times")
        self.user.user_permissions.add(permission)

        # Check that we redirect to detail page when event is closed
        mark(self.e3, closed=True)
        self.e3.save()
        self.assertRedirects(self.client.get(reverse("events:occurrences", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]))
        mark(self.e3, closed=False)
        self.e3.save()

        # Check that page loads ok
        self.assertOk(self.client.get(reverse("events:occurrences", args=[self.e3.pk])))

        valid_data = {
            "occurrences-TOTAL_FORMS": 1,
            "occurrences-INITIAL_FORMS": 0,
            "occurrences-MIN_NUM_FORMS": 0,
            "occurrences-MAX_NUM_FORMS": 1000,
            "occurrences-0-name": "Lights",
            "occurrences-0-start_0": "2025-08-03",
            "occurrences-0-start_1": "02:00 PM",
            "occurrences-0-end_0": "2025-08-03",
            "occurrences-0-end_1": "05:00 PM",
            "occurrences-0-display_on_cal": True,
        }

        self.assertRedirects(self.client.post(reverse("events:occurrences", args=[self.e3.pk]), valid_data),
                             reverse("events:detail", args=[self.e3.pk]) + "#schedule")
        self.assertTrue(models.EventOccurrence.objects.get(event=self.e3))

    def test_ccr_add(self):
        self.setup()

        # By default user should not have permission to create a CC report
        self.assertOk(self.client.get(reverse("events:reports:new", args=[self.e.pk])), 403)

        permission = Permission.objects.get(codename="add_event_report")
        self.user.user_permissions.add(permission)

        # Will need view_events permission for redirect
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        # Until your own is in, Add report is your own page, which also asks whose it is
        self.assertRedirects(self.client.get(reverse("events:reports:new", args=[self.e.pk])),
                             reverse("my:report", args=[self.e.pk]))

        # Test valid data
        valid_data = {
            "crew_chief": str(self.user.pk),
            "report": "There was food at this event!",
        }
        self.assertRedirects(self.client.post(reverse("my:report", args=[self.e.pk]), valid_data),
                             reverse("events:detail", args=[self.e.pk]) + "#reports")

    def test_ccr_edit(self):
        self.setup()

        # By default user should not have permission to edit a cc report
        self.assertOk(self.client.get(reverse("events:reports:edit", args=[self.e.pk, self.report.pk])), 403)

        permission = Permission.objects.get(codename="change_ccreport")
        self.user.user_permissions.add(permission)

        # Will need permission for redirect
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.report.report = "There was no food"
        self.report.save()

        self.assertOk(self.client.get(reverse("events:reports:edit", args=[self.e.pk, self.report.pk])))

        # Test valid input
        valid_data = {
            "report": "Ok...there was some food. But it wasn't very good.",
        }
        self.assertRedirects(self.client.post(reverse("events:reports:edit", args=[self.e.pk, self.report.pk]),
                                              valid_data), reverse("events:detail", args=[self.e.pk]) + "#reports")

    def test_ccr_delete(self):
        self.setup()

        # By default, user should not have permission to delete a cc report
        self.assertOk(self.client.get(reverse("events:reports:remove", args=[self.e.pk, self.report.pk])), 403)

        permission = Permission.objects.get(codename="delete_ccreport")
        self.user.user_permissions.add(permission)

        # Will need the following permission for redirect
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:reports:remove", args=[self.e.pk, self.report.pk])))

        # A closed event keeps its reports
        mark(self.e, closed=True)
        self.e.save()

        self.assertOk(self.client.get(reverse("events:reports:remove", args=[self.e.pk, self.report.pk])), 403)

        mark(self.e, closed=False)
        self.e.save()

        # Check that report is deleted successfully
        self.assertRedirects(self.client.post(reverse("events:reports:remove", args=[self.e.pk, self.report.pk])),
                             reverse("events:detail", args=[self.e.pk]) + "#reports")
        self.assertFalse(models.CCReport.objects.filter(event=self.e.pk, crew_chief=self.user).exists())

    def test_ccr_delete_asks_a_visitor_to_sign_in_first(self):
        """Someone who hasn't signed in is sent to sign in, whatever the event: open, closed or none at all."""
        self.setup()
        self.client.logout()
        open_one = reverse("events:reports:remove", args=[self.e.pk, self.report.pk])
        mark(self.e, closed=True)
        self.e.save()
        for address in (open_one, reverse("events:reports:remove", args=[self.e.pk + 1000, 1])):
            for ask in (self.client.get, self.client.post):
                self.assertRedirects(ask(address), reverse("accounts:login") + "?next=" + address,
                                     fetch_redirect_response=False)
        self.assertTrue(models.CCReport.objects.filter(pk=self.report.pk).exists())

    def _billed_for_worktag(self, **fields):
        event = Event2019Factory.create(reviewed=True, **fields)
        Billing.objects.create(event=event, date_billed=timezone.localdate(), amount=500.00)
        return event

    def test_worktag_form_prefills_from_its_own_client_only(self):
        # The pre-fill used to be written into the class's shared initial dict, so it reached the next client's form.
        for codename in ('view_events', 'edit_org_billing'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        first = OrgFactory.create(name='Client A', workday_fund=810, worktag='1111-AG')
        second = OrgFactory.create(name='Client B', workday_fund=110, worktag='2222-CC')
        blank = self._billed_for_worktag(event_name='No fund yet', billing_org=first)
        own = self._billed_for_worktag(event_name='Has its own', billing_org=second, workday_fund=110,
                                       worktag='3333-GF')
        form = self.client.get(reverse("events:worktag-form", args=[blank.pk])).context['form']
        self.assertEqual((form['workday_fund'].value(), form['worktag'].value()), (810, '1111-AG'))
        form = self.client.get(reverse("events:worktag-form", args=[own.pk])).context['form']
        self.assertEqual((form['workday_fund'].value(), form['worktag'].value()), (110, '3333-GF'))

    def test_worktag_form_for_an_event_with_no_client(self):
        for codename in ('view_events', 'edit_org_billing'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        event = self._billed_for_worktag(event_name='Nobody to bill')
        self.assertOk(self.client.get(reverse("events:worktag-form", args=[event.pk])))

    def test_a_correction_bill_takes_a_worktag_after_the_first_was_paid(self):
        for codename in ('view_events', 'edit_org_billing', 'bill_event'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        event = self._billed_for_worktag(event_name='Billed twice', entered_into_workday=True)
        event.billings.update(date_paid=timezone.localdate(), isd_number='25000001-ISD')
        url = reverse("events:worktag-form", args=[event.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(models.BaseEvent.objects.get(pk=event.pk).status, 'Paid')
        second = Billing.objects.create(event=event, date_billed=timezone.localdate(), amount=50)
        self.assertOk(self.client.get(url))
        event = models.BaseEvent.objects.get(pk=event.pk)  # Paid goes by the latest bill
        self.assertEqual((event.status, event.last_bill), ('Awaiting payment', second))
        second.date_paid = timezone.localdate()
        second.save()
        self.assertEqual(models.BaseEvent.objects.get(pk=event.pk).status, 'Paid')
        second.isd_number = '25000002-ISD'
        second.save()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_worktag_form_says_nothing_before_it_is_clear_who_is_asking(self):
        sender = UserFactory.create(first_name='Pat', last_name='Example')
        event = self._billed_for_worktag(event_name='Paid by Drama', billing_org=OrgFactory.create(), workday_fund=810,
                                         worktag='1111-AG', workday_entered_by=sender)
        url = reverse("events:worktag-form", args=[event.pk])
        self.assertOk(self.client.get(url), 403)
        self.client.logout()
        response = self.client.get(url)
        self.assertRedirects(response, '/login/?next=%s' % url, fetch_redirect_response=False)
        self.assertEqual([str(message) for message in get_messages(response.wsgi_request)], [])
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse("my:workorders")), 'Pat Example')
        # The emailed link still opens it, and says who filled it in
        self.assertContains(self.client.get(url, {'verification': event.workday_form_hash}), 'Pat Example')

    def test_the_worktag_form_says_it_was_filled_out_only_when_opened(self):
        event = self._billed_for_worktag(event_name='Paid by Drama', billing_org=OrgFactory.create(), workday_fund=810,
                                         worktag='1111-AG', workday_entered_by=self.user)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'edit_org_billing')))
        url = reverse("events:worktag-form", args=[event.pk])
        self.assertContains(self.client.get(url), 'You are editing it')
        page = self.client.post(url, {'workday_fund': 810, 'worktag': '2222-AG', 'workday_form_comments': ''}, follow=True)
        self.assertContains(page, 'Billing info received')
        self.assertNotContains(page, 'You are editing it')

    def test_the_worktag_form_says_an_event_is_on_a_bill_with_others(self):
        event = self._billed_for_worktag(event_name='Paid by Drama', billing_org=OrgFactory.create())
        event.billings.all().delete()
        bill = MultiBilling.objects.create(date_billed=timezone.localdate(), amount=10)
        bill.events.add(event)
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'edit_org_billing')))
        url = reverse("events:worktag-form", args=[event.pk])
        self.assertContains(self.client.get(url, follow=True), 'on a bill with others')
        bill.date_paid = timezone.localdate()
        bill.save()
        self.assertContains(self.client.get(url, follow=True), 'already paid')

    def test_extras_with_no_services_are_on_the_services_tab(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        event = Event2019Factory.create()
        lighting = models.Category.objects.create(name='Lighting')
        hazer = models.Extra.objects.create(name='Hazer', cost=10, desc='', category=lighting)
        models.ExtraInstance.objects.create(event=event, extra=hazer, quant=2)
        page = self.client.get(reverse('events:detail', args=[event.pk]))
        self.assertContains(page, 'Hazer')
        self.assertNotContains(page, 'No services yet')

    def test_the_note_on_how_a_bill_was_sent_is_for_those_who_send_bills(self):
        org = OrgFactory.create(user_in_charge=self.user)
        event = Event2019Factory.create(event_name='Gala', reviewed=True, approved=True, billing_org=org)
        event.org.add(org)
        Billing.objects.create(event=event, date_billed=timezone.localdate(), amount=50, sent_on=timezone.localdate(),
                               sent_note='Handed to Sam')
        page = reverse('events:detail', args=[event.pk])
        self.assertContains(self.client.get(page), 'not by email')
        self.assertNotContains(self.client.get(page), 'Handed to Sam')
        self.user.user_permissions.add(Permission.objects.get(codename='bill_event'))
        self.assertContains(self.client.get(page), 'not by email: Handed to Sam')

    def test_the_treasurer_hears_of_charges_changed_after_the_review(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'adjust_event_charges')))
        event = Event2019Factory.create(event_name='Gala', approved=True, uses_new_discounts=True)

        def post(page, prefix, **fields):
            mail.outbox = []
            data = {'%s-0-%s' % (prefix, name): value for name, value in fields.items()}
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.post(reverse('events:' + page, args=[event.pk]), dict({
                    prefix + '-TOTAL_FORMS': 1 if fields else 0, prefix + '-INITIAL_FORMS': 0}, **data)).status_code, 302)
            return [(message.subject, ClubDetails().treasurer_email in message.bcc) for message in mail.outbox]

        charge = {'key_name': 'Credit', 'key_value': '-45.00', 'key_quantity': 1}
        self.assertEqual(post('oneoffs', 'arbitraryfees', **charge), [('Event charges changed', False)])
        self.assertEqual(mail.outbox[0].to, [ClubDetails().vp_list_email])  # what it costs is a big change
        mark(event, reviewed=True)
        event.save()
        told = [('Reviewed event edited', True)]
        self.assertEqual(post('oneoffs', 'arbitraryfees', **charge), told)
        self.assertIn('One-off charges', mail.outbox[0].body)
        self.assertEqual(post('rentals', 'rentals', name='Truck', cost='80.00', quantity=1), told)
        self.assertEqual(post('oneoffs', 'arbitraryfees'), [])  # nothing changed

    def test_workday_entry(self):
        self.setup()

        self.e3.billing_org = self.org
        self.e3.save()

        # Will need view_events permission for redirects
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        # User will need permission (also only works with Event2019 objects)
        self.assertOk(self.client.get(reverse("events:worktag-form", args=[self.e3.pk])), 403)

        permission = Permission.objects.get(codename="edit_org_billing")
        self.user.user_permissions.add(permission)

        # Should redirect to detail page - Event must have been reviewed
        self.assertRedirects(self.client.get(reverse("events:worktag-form", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]))

        mark(self.e3, reviewed=True)
        self.e3.save()

        # Should redirect to detail page - Event has not yet been billed
        self.assertRedirects(self.client.get(reverse("events:worktag-form", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]))

        bill = Billing.objects.create(event=self.e3, date_billed=timezone.localdate(), amount=5000.00)
        mark(self.e3, closed=True)
        self.e3.save()

        # Should redirect to detail page - Event is closed
        self.assertRedirects(self.client.get(reverse("events:worktag-form", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]))

        mark(self.e3, closed=False)
        self.e3.save()
        bill.date_paid = timezone.localdate()
        bill.save()

        # Should redirect to detail page - Bill has already been paid
        self.assertRedirects(self.client.get(reverse("events:worktag-form", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]))

        bill.date_paid = None
        bill.save()
        self.e3.entered_into_workday = True
        self.e3.save()

        # Should redirect to detail page - ISD for this event is already in Workday
        self.assertRedirects(self.client.get(reverse("events:worktag-form", args=[self.e3.pk])),
                             reverse("events:detail", args=[self.e3.pk]))

        self.e3.entered_into_workday = False
        self.e3.save()

        # Should load ok
        self.assertOk(self.client.get(reverse("events:worktag-form", args=[self.e3.pk])))

        # Test POST with data
        invalid_tag = {
            "workday_fund": 810,
            "worktag": "Example",
            "workday_form_comments": "",
            "submit": "Pay"
        }

        self.assertOk(self.client.post(reverse("events:worktag-form", args=[self.e3.pk]), invalid_tag))

        # A fund already on the event without a worktag is not a previous submission
        self.e3.workday_fund = 110
        self.e3.save()
        mail.outbox = []

        valid_data = {
            "workday_fund": 810,
            "worktag": "1234-AB",
            "workday_form_comments": "",
            "submit": "Pay"
        }
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(reverse("events:worktag-form", args=[self.e3.pk]), valid_data),
                                 reverse("events:detail", args=[self.e3.pk]))

        # Check that organization details were updated with worktag info (were initially blank)
        self.org.refresh_from_db()
        self.assertEqual(self.org.worktag, "1234-AB")
        self.assertEqual(self.org.workday_fund, 810)

        # Nobody joins a client by sending this: its people can see its billing
        self.assertNotIn(self.user, self.org.associated_users.all())

        # The Treasurer is told the worktag has arrived: not that it was "updated"
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Worktag received: 2019 Test Event")
        self.assertEqual(mail.outbox[0].to, [ClubDetails().treasurer_email])
        self.assertIn("Worktag: 1234-AB", mail.outbox[0].body)
        self.assertNotIn("updated", mail.outbox[0].body)
        mail.outbox = []

        revised_data = {
            "workday_fund": 810,
            "worktag": "5678-CC",
            "workday_form_comments": "I made a few <b>adjustments</b>",
            "submit": "Pay"
        }

        # Check that we can reload and submit the form again to edit details
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(reverse("events:worktag-form", args=[self.e3.pk]), revised_data),
                                 reverse("events:detail", args=[self.e3.pk]))

        # The Treasurer is told exactly what changed, with the client's text as they typed it and never as HTML
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Workday info changed")
        self.assertIn("Worktag: 1234-AB → 5678-CC", mail.outbox[0].body)
        self.assertIn("Comments: (blank) → I made a few <b>adjustments</b>", mail.outbox[0].body)
        self.assertIn("I made a few &lt;b&gt;adjustments&lt;/b&gt;", mail.outbox[0].alternatives[0][0])
        self.assertNotIn("Funding source", mail.outbox[0].body)
        self.assertNotIn("<b>adjustments", mail.outbox[0].alternatives[0][0])

        # The client's worktag on file follows the one they used last
        self.org.refresh_from_db()
        self.assertEqual(self.org.worktag, "5678-CC")

        # Someone passed the link who can't open the event lands somewhere they can
        self.user.user_permissions.clear()
        self.e3.refresh_from_db()
        link = '%s?verification=%s' % (reverse("events:worktag-form", args=[self.e3.pk]), self.e3.workday_form_hash)
        self.assertRedirects(self.client.post(link, dict(revised_data, worktag="1111-AB")), reverse("my:workorders"))


class EventListBasicViewTest(ViewTestCase):
    def setUp(self):
        super().setUp()
        # The old list addresses now redirect to the one event list (?status=...); follow them there.
        get = self.client.get
        self.client.get = lambda *args, **kwargs: get(*args, **dict({'follow': True}, **kwargs))
        self.e = EventFactory.create(event_name="Test Event", sensitive=True,
                                     datetime_start=timezone.make_aware(timezone.datetime(2019, 12, 31, 11, 59)),
                                     datetime_end=timezone.make_aware(timezone.datetime(2020, 1, 1)))
        self.e2 = EventFactory.create(event_name="Other Event", test_event=True,
                                      datetime_start=timezone.make_aware(timezone.datetime(2020, 1, 1)),
                                      datetime_end=timezone.make_aware(timezone.datetime(2020, 2, 1)))

        # A film, so it is on Projection's side of the switch (its projection service alone wouldn't be)
        self.e2019 = Event2019Factory.create(event_name="2019 Event", approved=True,
                                             kind=models.EventKind.for_purpose(models.EventKind.Purpose.FILM),
                                             datetime_start=timezone.make_aware(timezone.datetime(2020, 1, 1)),
                                             datetime_end=timezone.make_aware(timezone.datetime(2020, 1, 2)))
        proj = models.Category.objects.create(name="Projection", is_projection=True)
        models.Category.objects.create(name="Lighting")
        models.Category.objects.create(name="Sound")
        service = ServiceFactory.create(category=proj, base_cost=100.00)
        models.ServiceInstance.objects.create(service=service, event=self.e2019)

        # all the filtering gets done by the date of the event, so it shouldn't matter that the occurrences are in completely different years
        models.EventOccurrence.objects.create(event=self.e, name="first e occurrence",
                                              start=timezone.make_aware(timezone.datetime(2025, 8, 11, hour=9)),
                                              end=timezone.make_aware(timezone.datetime(2025, 8, 11, hour=11)),
                                              display_on_cal=True)

        models.EventOccurrence.objects.create(event=self.e, name="second e occurrence",
                                              start=timezone.make_aware(timezone.datetime(2025, 8, 12, hour=8)),
                                              end=timezone.make_aware(timezone.datetime(2025, 8, 12, hour=10)),
                                              display_on_cal=False)

        models.EventOccurrence.objects.create(event=self.e2, name="e2 occurrence",
                                              start=timezone.make_aware(timezone.datetime(2025, 8, 11, hour=9)),
                                              end=timezone.make_aware(timezone.datetime(2025, 8, 11, hour=11)),
                                              display_on_cal=True)

        models.EventOccurrence.objects.create(event=self.e2019, name="e2019 occurrence",
                                              start=timezone.make_aware(timezone.datetime(2025, 8, 11, hour=9)),
                                              end=timezone.make_aware(timezone.datetime(2025, 8, 11, hour=11)),
                                              display_on_cal=True)

    def generic_list(self, url):
        # Check that page loads ok (should not include either event)
        resp = self.client.get(reverse(url))
        self.assertOk(resp)
        self.assertNotContains(resp, "Test Event")
        self.assertNotContains(resp, "Other Event")

        # Check that even with proper date range we don't see hidden events unless we have permission
        self.assertNotContains(self.client.get(reverse(url, args=['2019-12-30', '2020-02-02'])), "Test Event")

        self.e.set_visibility('public')
        self.e.save()

        self.assertContains(self.client.get(reverse(url, args=['2019-12-30', '2020-02-02'])), "Test Event")

        self.e.set_visibility('involved')
        self.e.save()

        # Add view_hidden_event permission
        permission = Permission.objects.get(codename="view_hidden_event")
        self.user.user_permissions.add(permission)

        self.assertContains(self.client.get(reverse(url, args=['2019-12-30', '2020-02-02'])), "Test Event")

        self.assertContains(self.client.get(reverse(url, args=['2019-12-30', '2020-02-02'])), "Other Event")

        # Test projection cookies
        resp = self.client.get(reverse(url, args=['2019-12-30', '2020-02-02']) + "?projection=hide")
        self.assertOk(resp)
        self.assertNotContains(resp, "2019 Event")

        resp = self.client.get(reverse(url, args=['2019-12-30', '2020-02-02']) + "?projection=only")
        self.assertOk(resp)
        self.assertContains(resp, "2019 Event")
        self.assertNotContains(resp, "Test Event")

        # The projection choice is remembered: the next visit is sent to the same choice.
        resp = self.client.get(reverse(url, args=['2019-12-30', '2020-02-02']))
        self.assertIn('projection=only', resp.redirect_chain[-1][0])

    def test_public(self):
        response = self.client.get(reverse('cal:list'))
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse('cal:api-public'))
        self.assertEqual(response.status_code, 200)

    def lately(self):
        """ The public feeds go a year back, so bring the events here closer. """
        cache.clear()
        for number, event in enumerate((self.e, self.e2, self.e2019)):
            event.datetime_start = timezone.now() - timezone.timedelta(days=20 + number)
            event.datetime_end = event.datetime_start + timezone.timedelta(hours=2)
            event.save()

    def test_cal_feed(self):
        self.lately()
        response = self.client.get(reverse('cal:feed'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Test Event")
        self.assertNotContains(response, "first e occurrence")
        self.assertNotContains(response, "Other Event")
        self.assertNotContains(response, "e2 occurrence")
        self.assertContains(response, "2019 Event")
        self.assertContains(response, "e2019 occurrence")

    def test_the_old_feed_addresses_are_gone(self):
        for old in ('/list/feed_full.ics', '/list/feed_light.ics'):
            self.assertEqual(self.client.get(old).status_code, 404)

    def test_prospective(self):
        # By default, user should not have permission to view this page
        self.assertOk(self.client.get(reverse('events:prospective')), 403)

        permission = Permission.objects.get(codename="approve_event")
        self.user.user_permissions.add(permission)

        mark(self.e2019, approved=False)
        self.e2019.save()

        # Run generic tests
        self.generic_list('events:prospective')

    def test_prospective_cal(self):
        # By default, should not have permission to view
        self.assertOk(self.client.get(reverse("events:prospective-cal")), 403)

        permission = Permission.objects.get(codename="approve_event")
        self.user.user_permissions.add(permission)
        # The old address opens the members' calendar, which takes view_events as well (calendars plan, phase 8)
        self.assertOk(self.client.get(reverse("events:prospective-cal")), 403)
        self.user.user_permissions.add(Permission.objects.get(codename="view_events"))

        self.assertOk(self.client.get(reverse("events:prospective-cal")))

    def test_chief_cal(self):
        # By default, should not have permission to view
        self.assertOk(self.client.get(reverse("events:findchief-cal")), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:findchief-cal")))

    def test_open(self):
        # By default, user should not have permission to view events
        self.assertOk(self.client.get(reverse('events:open')), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        mark(self.e, approved=True)
        mark(self.e2, approved=True)
        self.e.save()
        self.e2.save()

        # Run generic tests
        self.generic_list('events:open')

    def test_open_cal(self):
        # By default, should not have permission to view
        self.assertOk(self.client.get(reverse("events:open-cal")), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:open-cal")))

    def test_unreviewed(self):
        # By default, user should not have permission to view events
        self.assertOk(self.client.get(reverse('events:unreviewed')), 403)

        permission = Permission.objects.get(codename="review_event")
        self.user.user_permissions.add(permission)

        mark(self.e, approved=True)
        mark(self.e2, approved=True)
        self.e.save()
        self.e2.save()

        # Run generic tests
        self.generic_list('events:unreviewed')

    def test_unreviewed_cal(self):
        # By default, should not have permission to view
        self.assertOk(self.client.get(reverse("events:unreviewed-cal")), 403)

        permission = Permission.objects.get(codename="review_event")
        self.user.user_permissions.add(permission)
        # The old address opens the members' calendar, which takes view_events as well (calendars plan, phase 8)
        self.assertOk(self.client.get(reverse("events:unreviewed-cal")), 403)
        self.user.user_permissions.add(Permission.objects.get(codename="view_events"))

        self.assertOk(self.client.get(reverse("events:unreviewed-cal")))

    def test_old_billing_lists_redirect(self):
        # The billing lists became the finance app's Billing page. Their old addresses, with or without dates, and
        # their calendars, open the matching tab.
        permission = Permission.objects.get(codename="bill_event")
        self.user.user_permissions.add(permission)
        billing = reverse('finance:billing')
        for old, tab in (('unbilled', 'ready'), ('unbilledsemester', 'ready#bulk'),
                         ('unpaid', 'waiting-on-client'), ('workday', 'create-isd'),
                         ('unpaidworkday', 'waiting-on-approval'), ('paid', 'paid')):
            for suffix in ('', '2019-12-30/2020-02-02/', 'calendar/'):
                resp = self.client.get('/db/events/%s/%s' % (old, suffix))
                self.assertRedirects(resp, '%s?stage=%s' % (billing, tab), fetch_redirect_response=False)
        self.assertOk(self.client.get(billing + '?stage=paid'))

    def test_closed(self):
        # By default, user should not have permission to view events
        self.assertOk(self.client.get(reverse('events:closed')), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        mark(self.e, closed=True)
        mark(self.e2, closed=True)
        mark(self.e2019, closed=True)
        self.e.save()
        self.e2.save()
        self.e2019.save()

        # Run generic tests
        self.generic_list('events:closed')

    def test_closed_cal(self):
        # By default, should not have permission to view
        self.assertOk(self.client.get(reverse("events:closed-cal")), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:closed-cal")))

    def test_all(self):
        # By default, user should not have permission to view events
        self.assertOk(self.client.get(reverse('events:all')), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        # Without approve permission, non-approved events won't appear
        mark(self.e, approved=True)
        mark(self.e2, approved=True)
        mark(self.e2019, approved=True)
        self.e.save()
        self.e2.save()
        self.e2019.save()

        # Run generic tests
        self.generic_list('events:all')

    def test_all_cal(self):
        # By default, should not have permission to view
        self.assertOk(self.client.get(reverse("events:all-cal")), 403)

        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("events:all-cal")))

    @mock.patch('django.utils.timezone.now', return_value=timezone.now())
    def test_ical_generation(self, now):  # the clock held, as each file carries the second it was made
        # 11:59 and midnight in Worcester. In UTC, so the file names no time zone it would then have to describe
        start, end = b'20191231T165900Z', b'20200101T050000Z'
        
        # Test with no attendees
        now = timezone.now().strftime('%Y%m%dT%H%M%SZ').encode('utf-8')
        expected = b'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//WPI Lens and Lights//LNLDB//EN\r\n' \
                   b'METHOD:PUBLISH\r\nBEGIN:VEVENT\r\nSUMMARY:Test Event\r\nDTSTART:' + \
                   start + b'\r\nDTEND:' + end + b'\r\nDTSTAMP:' + now + \
                   b'\r\nUID:event1@lnldb\r\nDESCRIPTION:http://lnl.wpi.edu/db/events/view/1/\r\nLOCATION:\r\n' \
                   b'URL:http://lnl.wpi.edu/db/events/view/1/\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n'
        output = cal.generate_ics([self.e], None)
        self.assertEqual(output, expected)

        # Test response when set to generate a request: with what Outlook needs to update it later, the organizer
        # and a SEQUENCE that only grows (minutes since 2020, for an item that keeps none)
        now = timezone.now().strftime('%Y%m%dT%H%M%SZ').encode('utf-8')
        sequence = str(int((timezone.now() - cal.SEQUENCE_FROM).total_seconds() // 60)).encode()
        expected = b'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//WPI Lens and Lights//LNLDB//EN\r\n' \
                   b'METHOD:REQUEST\r\nBEGIN:VEVENT\r\nSUMMARY:Test Event\r\nDTSTART:' + \
                   start + b'\r\nDTEND:' + end + b'\r\nDTSTAMP:' + now + \
                   b'\r\nUID:event1@lnldb\r\nSEQUENCE:' + sequence + \
                   b'\r\nDESCRIPTION:http://lnl.wpi.edu/db/events/view/1/\r\nLOCATION:\r\n' \
                   b'ORGANIZER;CN="WPI Lens and Lights":mailto:lnl-no-reply@wpi.edu\r\n' \
                   b'URL:http://lnl.wpi.edu/db/events/view/1/\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n'
        output = cal.generate_ics([self.e], None, True)
        self.assertEqual(output, expected)

        # Test with multiple attendees for multiple events (should only add two attendees)
        self.user.first_name = "Test"
        self.user.last_name = "User"
        self.user.save()
        attendee1 = cal.EventAttendee(self.e, self.user)
        attendee2 = cal.EventAttendee(self.e, self.user, False)
        attendee3 = cal.EventAttendee(self.e2, self.user)
        now = timezone.now().strftime('%Y%m%dT%H%M%SZ').encode('utf-8')
        expected = b'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//WPI Lens and Lights//LNLDB//EN\r\n' \
                   b'METHOD:PUBLISH\r\nBEGIN:VEVENT\r\nSUMMARY:Test Event\r\nDTSTART:' + \
                   start + b'\r\nDTEND:' + end + b'\r\nDTSTAMP:' + now + \
                   b'\r\nUID:event1@lnldb\r\nATTENDEE;CN="Test User";ROLE=REQ-PARTICIPANT;' \
                   b'RSVP=FALSE:MAILTO:abc@foo.com\r\nATTENDEE;CN="Test User";ROLE=OPT-PARTICIPANT;' \
                   b'RSVP=FALSE:MAILTO:abc@foo.com\r\nDESCRIPTION:http://lnl.wpi.edu/db/events/view/1/\r\nLOCATION:\r\n' \
                   b'URL:http://lnl.wpi.edu/db/events/view/1/\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n'
        output = cal.generate_ics([self.e], [attendee1, attendee2, attendee3])
        self.assertEqual(output, expected)


class EventIndices(ViewTestCase):
    def test_the_old_landing_page_is_gone(self):
        self.assertEqual(self.client.get("/welcome/").status_code, 404)

    def test_admin(self):
        self.assertOk(self.client.get(reverse("home")))

    def test_survey_dashboard(self):
        event = EventFactory(event_name="An Event", datetime_start=timezone.now() + timezone.timedelta(days=-2),
                             datetime_end=timezone.now() + timezone.timedelta(minutes=-30), approved=True)
        second_event = Event2019Factory(event_name="Another Event", approved=True,
                                        datetime_end=timezone.now() + timezone.timedelta(minutes=-1),
                                        datetime_start=timezone.now() + timezone.timedelta(days=-1))
        models.PostEventSurvey.objects.create(event=event, person=self.user, services_quality=1, lighting_quality=2,
                                              sound_quality=3, work_order_method=1, work_order_experience=4,
                                              work_order_ease=-1, communication_responsiveness=0, pricelist_ux=1,
                                              setup_on_time=2, crew_respectfulness=3, price_appropriate=4,
                                              customer_would_return=4, comments="Things were alright")
        models.PostEventSurvey.objects.create(event=second_event, person=self.user, services_quality=-1,
                                              lighting_quality=-1, sound_quality=-1, work_order_method=2,
                                              work_order_experience=-1, work_order_ease=-1, pricelist_ux=-1,
                                              communication_responsiveness=-1, setup_on_time=-1, crew_respectfulness=-1,
                                              price_appropriate=-1, customer_would_return=-1)

        # By default, user should not have permission to view the dashboard
        self.assertOk(self.client.get(reverse("survey-dashboard")), 403)

        permission = Permission.objects.get(codename="view_posteventsurveyresults")
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("survey-dashboard")))


class EventTemplateTags(TestCase):
    def test_append_get(self):
        request = RequestFactory()
        get_dict = {'test': 'test-content'}
        request.GET = QueryDict('', mutable=True)
        request.GET.update(get_dict)
        context = {'request': request}

        # An argument of None adds nothing
        self.assertEqual(append_get.append_to_get(context, True, page=None), "?test=test-content")

        # None takes away a parameter that is there
        self.assertEqual(append_get.append_to_get(context, True, test=None), "")

        # Test that we can append items when everything is normal
        self.assertEqual(append_get.append_to_get(context, True, page=1), "?test=test-content&page=1")

        # Check that replace=False allows duplicate
        self.assertEqual(append_get.append_to_get(context, False, test='something-else'),
                         "?test=test-content&test=something-else")

    def test_gpa_scale_clean(self):
        dash = '<span class="lnl-na" title="None">&mdash;</span>'
        self.assertEqual(gpa_scale_emoji.gpa_scale_clean(None), dash)
        self.assertEqual(gpa_scale_emoji.gpa_scale_clean(-1), dash)
        self.assertEqual(gpa_scale_emoji.gpa_scale_clean(2.56), '2.6')

    def test_gpa_scale_class(self):
        self.assertEqual(gpa_scale_emoji.gpa_scale_class(None), '')
        self.assertEqual(gpa_scale_emoji.gpa_scale_class(-1), '')
        self.assertEqual(gpa_scale_emoji.gpa_scale_class(0), 'text-danger')
        self.assertEqual(gpa_scale_emoji.gpa_scale_class(1), 'text-danger')
        self.assertEqual(gpa_scale_emoji.gpa_scale_class(2), 'text-warning-emphasis')
        self.assertEqual(gpa_scale_emoji.gpa_scale_class(3), '')
        self.assertEqual(gpa_scale_emoji.gpa_scale_class(4), 'text-success')


class LookupTests(ViewTestCase):
    def test_a_persons_own_clients_are_listed_once_and_not_once_archived(self):
        drama, old = OrgFactory.create(name='Drama', user_in_charge=self.user), OrgFactory.create(
            name='Drama of old', user_in_charge=self.user, archived=True)
        for org in (drama, old):
            org.associated_users.add(self.user, UserFactory.create())
        drama.associated_orgs.add(*(OrgFactory.create(name=name, user_in_charge=self.user) for name in ('One', 'Two')))
        self.assertEqual([org.name for org in lookups.UserLimitedOrgLookup().get_query('drama', mock.Mock(user=self.user))],
                         ['Drama'])

    def test_org_lookup(self):
        org = OrgFactory.create(name="Lens & Lights", shortname="LNL")

        request_factory = RequestFactory()
        request = request_factory.get("/", {'term': 'test'})
        request.user = self.user
        lookup = lookups.OrgLookup()
        lookup_limited = lookups.UserLimitedOrgLookup()
        # Allowed means "doesn't raise": ajax_select ignores what check_auth returns.
        self.assertRaises(PermissionDenied, lookup.check_auth, request)
        self.user.user_permissions.add(Permission.objects.get(codename='view_org'))
        request.user = get_user_model().objects.get(pk=self.user.pk)
        self.assertIsNone(lookup.check_auth(request))
        self.assertIsNone(lookup_limited.check_auth(request))

        # Test get_query with bogus query
        self.assertEqual(list(lookup.get_query('1234', request)), [])
        self.assertEqual(list(lookup_limited.get_query('1234', request)), [])

        # Test that if user is not associated with org, it does not appear in limited lookup
        self.assertEqual(list(lookup_limited.get_query('LNL', request)), [])

        org.user_in_charge = self.user
        org.save()

        # Test get_query with valid query
        self.assertIn(org, list(lookup.get_query('LNL', request)))
        self.assertIn(org, list(lookup_limited.get_query('LNL', request)))

        # Test format_match with default user
        self.assertEqual(lookup.format_match(org), "&nbsp;<strong>Lens &amp; Lights</strong>")
        self.assertEqual(lookup_limited.format_match(org), "&nbsp;<strong>Lens &amp; Lights</strong>")

    def test_a_client_picker_waits_for_two_letters_and_answers_with_thirty_clients_at_most(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_org'))
        for number in range(lookups.LIMIT + 5):
            OrgFactory.create(name='Quokka Society %02d' % number, user_in_charge=self.user)
        for channel in ('Orgs', 'UserLimitedOrgs'):
            with self.subTest(channel=channel):
                address = '/db/lookups/ajax_lookup/%s' % channel
                self.assertEqual(self.client.get(address, {'term': 'q'}).json(), [])
                found = self.client.get(address, {'term': 'qu'}).json()
                self.assertEqual(len(found), lookups.LIMIT)
                self.assertEqual(found[0]['value'], 'Quokka Society 00')  # by name, so the cut is the same each time
                found = self.client.get(address, {'term': 'quokka society 33'}).json()
                self.assertEqual([org['value'] for org in found], ['Quokka Society 33'])

    def test_client_lookups_refuse_anyone_signed_out(self):
        # Over HTTP, because ajax_select discards check_auth's return value: only a raise refuses.
        OrgFactory.create(name="Quokka Society", shortname="QS")
        self.client.logout()
        for channel in ('Orgs', 'UserLimitedOrgs'):
            with self.subTest(channel=channel):
                response = self.client.get('/db/lookups/ajax_lookup/%s' % channel, {'term': 'Quokka'})
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(b'Quokka', response.content)


class OneEventListTests(ViewTestCase):
    """ The old lists' addresses land on the matching view of /db/events/. """

    def test_old_address_redirects_to_status(self):
        self.assertRedirects(self.client.get(reverse('events:incoming')), reverse('events:list') + '?status=accepted',
                             fetch_redirect_response=False)

    def test_old_dates_become_filters(self):
        response = self.client.get(reverse('events:closed', args=['2020-01-01', '2020-02-01']))
        self.assertRedirects(response, reverse('events:list') + '?status=closed&from=2020-01-01&to=2020-02-01',
                             fetch_redirect_response=False)

    def test_old_calendar_becomes_calendar_view(self):
        response = self.client.get(reverse('events:allfuture-cal'))
        self.assertRedirects(response, reverse('events:list') + '?status=upcoming&view=calendar',
                             fetch_redirect_response=False)

    def test_query_survives_the_redirect(self):
        response = self.client.get(reverse('events:open') + '?projection=hide')
        self.assertRedirects(response, reverse('events:list') + '?projection=hide&status=open',
                             fetch_redirect_response=False)

    def test_an_old_address_reaches_its_page_in_one_step(self):
        """ For someone who may open it. A Projection choice made earlier goes into the same step, where the list and
        the calendar would each have sent the browser round again for it. """
        self.user.is_superuser = True
        self.user.save()
        old = [reverse('events:incoming'), reverse('events:closed', args=['2020-01-01', '2020-02-01']),
               reverse('events:incoming-cal'), reverse('events:allfuture-cal', args=['2020-01-01']),
               reverse('events:list') + '?status=accepted&view=calendar', reverse('events:calendar') + '?status=accepted']
        for remembered in ('', 'hide'):
            self.client.cookies['projection'] = remembered
            for address in old:
                with self.subTest(address=address, remembered=remembered):
                    page = self.client.get(address, follow=True)
                    self.assertOk(page)
                    self.assertEqual(len(page.redirect_chain), 1)
                    self.assertEqual('projection=hide' in page.request['QUERY_STRING'], bool(remembered))
        self.assertIn('status=accepted', self.client.get(old[0], follow=True).request['QUERY_STRING'])
        # Signed out, straight to the login page, which sends them on to the list
        self.client.logout()
        self.assertRedirects(self.client.get(reverse('events:closed', args=['2020-01-01'])),
                             '/login/?next=/db/events/%3Fstatus%3Dclosed%26from%3D2020-01-01')

    def test_list_without_status_opens_the_first_allowed_view(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        response = self.client.get(reverse('events:list'))
        self.assertContains(response, 'Upcoming events')

    def test_bad_dates_are_ignored(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'))
        self.assertOk(self.client.get(reverse('events:list') + '?status=all&from=yesterday&to=1'))

    def test_a_status_not_yours_is_refused(self):
        self.assertOk(self.client.get(reverse('events:list') + '?status=pre-request'), 403)


class EventFormFieldTests(TestCase):
    def test_the_cancellation_reason_is_the_forms_own_field(self):
        # A trailing comma made it a tuple, so the model's field (labeled "Cancelled reason") was used instead.
        from events.forms import InternalEventForm2019
        field = InternalEventForm2019.base_fields['cancelled_reason']
        self.assertEqual(field.label, 'Why it was canceled')
        self.assertFalse(field.required)

    def test_the_old_events_form_spells_lnl_in_capitals(self):
        from events.forms import InternalEventForm
        self.assertEqual(InternalEventForm.base_fields['lnl_contact'].label, 'LNL contact')


class EventPageWordsTests(ViewTestCase):
    """What the event page, the review page and a program's page say when there is nothing, and of a declined event; the
    More menu left out when empty, and a phone number that can be pressed."""
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_events', 'view_hidden_event', 'event_view_sensitive', 'review_event',
                          'view_event_reports', 'edit_event_groups')))

    def test_a_declined_event_is_not_said_to_be_canceled_or_closed(self):
        from events.states import State
        declined = Event2019Factory.create(event_name="Spring Gala", state=State.DECLINED)
        page = self.client.get(reverse('events:detail', args=[declined.pk]))
        self.assertContains(page, '<th scope="row">Declined</th>', html=True)
        self.assertContains(page, '<th scope="row">Why it was declined</th>', html=True)
        for words in ('<th scope="row">Canceled</th>', '<th scope="row">Why it was canceled</th>', '<th scope="row">Closed</th>'):
            self.assertNotContains(page, words, html=True)
        canceled = Event2019Factory.create(event_name="Fall Ball", state=State.CANCELLED)
        page = self.client.get(reverse('events:detail', args=[canceled.pk]))
        self.assertContains(page, '<th scope="row">Canceled</th>', html=True)
        self.assertContains(page, '<th scope="row">Why it was canceled</th>', html=True)
        closed = Event2019Factory.create(event_name="Winter Show", state=State.CLOSED)
        self.assertContains(self.client.get(reverse('events:detail', args=[closed.pk])), '<th scope="row">Closed</th>', html=True)

    def test_the_more_menu_is_left_out_when_it_would_be_empty(self):
        self.user.user_permissions.set(Permission.objects.filter(codename='view_events'))
        url = reverse('events:detail', args=[Event2019Factory.create(event_name="Spring Gala", approved=True).pk])
        self.assertNotContains(self.client.get(url), 'dropdown-toggle" type="button" data-bs-toggle="dropdown" '
                                                     'aria-expanded="false">More</button>')
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('add_raw_event', 'view_event_reports')))
        self.assertContains(self.client.get(url), 'aria-expanded="false">More</button>')

    def test_the_requesters_phone_number_can_be_pressed(self):
        event = Event2019Factory.create(event_name="Spring Gala", approved=True,
                                        contact=UserFactory.create(phone='5085550100'))
        page = self.client.get(reverse('events:detail', args=[event.pk]))
        self.assertContains(page, '<a href="tel:(508) 555-0100">(508) 555-0100</a>', html=True)

    def test_no_table_heads_nothing(self):
        from events.models import Program
        from events.states import State
        event = Event2019Factory.create(event_name="Spring Gala", state=State.HAPPENED)
        page = self.client.get(reverse('events:detail', args=[event.pk]))
        self.assertContains(page, '<p class="lnl-empty">No files yet.</p>', html=True)
        self.assertContains(page, '<p class="lnl-empty">No hours yet.</p>', html=True)
        for words in ('No crew chief yet.', 'No changes yet.'):
            self.assertContains(page, '<p class="lnl-empty">%s</p>' % words, html=True)
        for heading in ('<th scope="col">From</th>', '<th scope="col">Category</th>', '<th scope="col">Call time</th>',
                        '<th scope="col">By</th>'):
            self.assertNotContains(page, heading, html=True)
        page = self.client.get(reverse('events:review', args=[event.pk]))
        self.assertContains(page, '<p class="lnl-empty">No hours yet.</p>', html=True)
        self.assertNotContains(page, '<th scope="col" class="lnl-num">Hours</th>', html=True)
        program = Program.objects.create(name="Winter Carnival")
        program.groups.create(name="Main stage")
        page = self.client.get(reverse('events:program', args=[program.pk]))
        self.assertContains(page, '<p class="lnl-empty lnl-section">No events yet.</p>', html=True)
        self.assertNotContains(page, '<th scope="col">Place</th>', html=True)
