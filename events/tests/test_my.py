"""Tests of a person's own pages under ``/my/``: My events, My calls, My organizations and the transfer of one, My requests,
a crew chief's hours and report pages, a client's files and request for a new client, office hours, and the pages a
requester has for their event."""
import datetime
from decimal import Decimal
from unittest import mock

from django.urls import reverse
from django.utils import timezone
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template.loader import render_to_string
from django.core import mail

from data.tests.util import ViewTestCase
from ..crew import Turnout
from ..models import (BaseEvent, Category, EventKind, Hours, Lighting, OfficeHour, OrganizationTransfer,
                      ServiceInstance, Term, EventAttachment)
from ..states import State
from .generators import mark, UserFactory, EventFactory, OrgFactory, LeadFactory, Event2019Factory, ServiceFactory, \
    LocationFactory, clear_academic_calendar, crew_row, term_around


class MyViewTest(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.e = EventFactory.create(event_name="Test Event")
        self.e2 = EventFactory.create(event_name="Other Test Event")
        self.e3 = Event2019Factory.create(event_name="2019 Event")
        self.org = OrgFactory.create(user_in_charge=self.user)
        self.org2 = OrgFactory.create()
        self.org2.associated_users.add(self.user)

    def test_my_requests_with_nothing_to_list(self):
        page = self.client.get(reverse("my:requests"))
        self.assertContains(page, '<p class="lnl-empty">None yet.</p>', html=True)
        self.assertNotContains(page, '<thead')

    def test_my_requests_leaves_out_an_event_with_no_tie_to_me(self):
        self.assertNotContains(self.client.get(reverse("my:requests")), self.e.event_name)

    def test_my_requests_lists_a_client_i_own(self):
        self.e.org.add(self.org)
        self.e.save()

        response = self.client.get(reverse("my:requests"))
        self.assertContains(response, self.e.event_name)

    def test_my_requests_lists_a_client_i_belong_to(self):
        self.e.org.add(self.org2)
        self.e.save()

        response = self.client.get(reverse("my:requests"))
        self.assertContains(response, self.e.event_name)

    def test_my_requests_and_my_events_list_what_a_member_submitted(self):
        """ The events I submitted, while I am a member. """
        self.e.submitted_by = self.user
        self.e.save()
        for page in ("my:requests", "my:events"):
            self.assertNotContains(self.client.get(reverse(page)), self.e.event_name)
        self.join()
        for page in ("my:requests", "my:events"):
            self.assertContains(self.client.get(reverse(page)), self.e.event_name)

    def join(self):
        Group.objects.get_or_create(name='Active')[0].user_set.add(self.user)

    def test_my_requests_a_page_at_a_time(self):
        """ The pages run over every event, and a client with nothing on this one is left out. """
        now = timezone.now()
        for number in range(51):
            Event2019Factory.create(event_name='Show %02d.' % number, datetime_start=now - timezone.timedelta(days=number)) \
                .org.add(self.org)
        self.e.org.add(self.org2)
        BaseEvent.objects.filter(pk=self.e.pk).update(datetime_start=now - timezone.timedelta(days=99))
        first, last = (self.client.get(reverse("my:requests"), {'page': number}) for number in (1, 2))
        self.assertContains(first, 'Show 49.')
        self.assertNotContains(first, 'Show 50.')
        self.assertContains(first, '?page=2')
        self.assertEqual(list(first.context['events']), [self.org.name])
        self.assertContains(last, 'Show 50.')
        self.assertContains(last, self.e.event_name)

    def test_my_requests_reads_every_clients_events_at_once(self):
        both = OrgFactory.create(name='Both hats', user_in_charge=self.user)
        both.associated_users.add(self.user)

        def add(n):
            for _ in range(n):
                client = OrgFactory.create(user_in_charge=self.user)
                Event2019Factory.create(event_name='Shared show').org.add(client, both)
        self.assertQueriesHold(reverse("my:requests"), add)
        listed = self.client.get(reverse("my:requests")).context['events']
        self.assertEqual(len(listed['Both hats']), 5)
        self.assertEqual(sorted(len(events) for name, events in listed.items() if name != 'Both hats'), [0, 0, 0] + [1] * 5)

    def test_my_requests_lists_an_event_i_asked_for(self):
        """ An officer enters it, and the client is who asked for it. """
        self.e.contact = self.user
        self.e.save()
        self.assertContains(self.client.get(reverse("my:requests")), self.e.event_name)

    def test_my_requests_says_which_day_the_event_is(self):
        start = timezone.make_aware(datetime.datetime(2025, 3, 1, 19))
        Event2019Factory.create(contact=self.user, datetime_start=start, datetime_end=start + datetime.timedelta(hours=2))
        self.assertContains(self.client.get(reverse("my:requests")), 'data-label="Date">Sat, Mar 1, 2025</td>')

    def test_my_calls_marks_the_films(self):
        kinds = EventKind.Purpose
        for name, purpose in (("A film", kinds.FILM), ("A concert", kinds.DEFAULT)):
            LeadFactory.create(crew_chief=self.user, event=Event2019Factory.create(
                event_name=name, kind=EventKind.for_purpose(purpose), state=State.CONFIRMED,
                datetime_start=timezone.now(), datetime_end=timezone.now() + timezone.timedelta(hours=1)))
        page = self.client.get(reverse("my:calls"))
        self.assertContains(page, "A concert")
        self.assertContains(page, "lnl-row-projection", 1)
        self.assertContains(page, 'A film</a><span class="visually-hidden"> (Projection)</span>')

    def test_my_events_totals_hours_to_the_quarter_hour(self):
        for event, hours in ((self.e, '1.25'), (self.e2, '1.00')):
            Hours.objects.create(event=event, user=self.user, hours=hours)
        page = self.client.get(reverse("my:events"))
        self.assertContains(page, '<td class="lnl-num fw-semibold" data-label="Hours">2.25</td>')

    def test_my_events_pages_each_long_list_by_itself(self):
        """ Hours and what they asked for turn their own pages, the total stays that of every hour, and a client shows its
        newest ten events. """
        now = timezone.now()
        for number in range(26):
            event = Event2019Factory.create(event_name='Show %02d.' % number, contact=self.user,
                                            datetime_start=now - timezone.timedelta(days=number))
            event.org.add(self.org)
            Hours.objects.create(event=event, user=self.user, hours=1)
        page = self.client.get(reverse("my:events"), {'hours': 2})
        self.assertEqual([row.event.event_name for row in page.context['hours']], ['Show 25.'])
        self.assertEqual([event.event_name for event in page.context['submitted_events']][::24], ['Show 00.', 'Show 24.'])
        self.assertContains(page, '<td class="lnl-num fw-semibold" data-label="Hours">26</td>')
        self.assertContains(page, '?entered=2&amp;hours=2#submitted')
        self.assertContains(page, '<a href="%s">All of ' % reverse('orgs:detail', args=[self.org.pk]), 1)
        self.assertContains(page, 'Show 09.</a>', 2)  # under what they asked for, and under the client
        self.assertContains(page, 'Show 10.</a>', 1)

    def test_my_event_files_goes_to_the_files_tab_of_the_event_page(self):
        # The event page it leads to takes view_events
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        self.assertRedirects(self.client.get(reverse("my:event-files", args=[self.e.pk])),
                             reverse('events:detail', args=[self.e.pk]) + '#files')

    def test_a_crew_chief_opens_the_hours_list(self):
        LeadFactory.create(crew_chief=self.user, event=self.e)

        self.assertOk(self.client.get(reverse("my:hours-list", args=[self.e.pk])))

    def test_a_crew_chief_adds_hours_late_and_a_new_event_goes_to_the_form_for_many(self):
        LeadFactory.create(crew_chief=self.user, event=self.e)
        LeadFactory.create(crew_chief=self.user, event=self.e3)
        category = Category.objects.create(name="Lighting")
        l1 = Lighting.objects.create(longname="Lighting", base_cost=1000.00,
                                     category=category)

        # Check that lateness doesn't matter
        self.e.lighting = l1
        self.e.datetime_end = timezone.now() - timezone.timedelta(days=30)
        self.e.save()

        self.assertIn("formset", self.client.get(reverse("my:hours-new", args=[self.e.pk])).context)

        self.e.datetime_end = timezone.now()
        self.e.save()

        self.assertIn("formset", self.client.get(reverse("my:hours-new", args=[self.e.pk])).context)

        # The event's name is shown as it is written
        self.e.event_name = "Arts & <i>Crafts</i>"
        self.e.save()
        page = self.client.get(reverse("my:hours-new", args=[self.e.pk]))
        self.assertContains(page, "Arts &amp; &lt;i&gt;Crafts&lt;/i&gt;")
        self.assertNotContains(page, "<i>Crafts</i>")

        # Check valid post
        valid_data = {
            "user": str(self.user.pk),
            "hours": 5.00,
            "service": str(l1.pk),
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse("my:hours-new", args=[self.e.pk]), valid_data),
                             reverse("my:hours-list", args=[self.e.pk]))

        # A 2019 event's hours are typed on the form for many people
        self.assertRedirects(self.client.get(reverse("my:hours-new", args=[self.e3.pk])),
                             reverse("my:hours-bulk", args=[self.e3.pk]))

    def test_a_crew_chief_edits_hours_late_and_a_bad_number_is_refused(self):
        LeadFactory.create(crew_chief=self.user, event=self.e)
        Hours.objects.create(event=self.e, user=self.user, hours=2.00)
        category = Category.objects.create(name="Lighting")
        l1 = Lighting.objects.create(longname="More Lighting", base_cost=1000.00,
                                     category=category)

        # Check that lateness doesn't matter
        self.e.lighting = l1
        self.e.datetime_end = timezone.now() - timezone.timedelta(days=30)
        self.e.save()

        self.assertIn("formset", self.client.get(reverse("my:hours-edit", args=[self.e.pk, self.user.pk])).context)

        self.e.datetime_end = timezone.now()
        self.e.save()

        self.assertIn("formset", self.client.get(reverse("my:hours-edit", args=[self.e.pk, self.user.pk])).context)

        for hours in ("-5", ""):
            self.assertOk(self.client.post(reverse("my:hours-edit", args=[self.e.pk, self.user.pk]), {"hours": hours}))
        self.assertEqual(Hours.objects.get().hours, 2)

        # Check valid post
        valid_data = {"hours": 5.00, "save": "Save Changes"}

        self.assertRedirects(self.client.post(reverse("my:hours-edit", args=[self.e.pk, self.user.pk]), valid_data),
                             reverse("my:hours-list", args=[self.e.pk]))

    def test_the_hours_forms_go_back_to_the_hours_list(self):
        LeadFactory.create(crew_chief=self.user, event=self.e)
        Hours.objects.create(event=self.e, user=self.user, hours=2.00)
        hours_list = reverse("my:hours-list", args=[self.e.pk])
        for url, title in ((reverse("my:hours-edit", args=[self.e.pk, self.user.pk]), 'Change hours'),
                           (reverse("my:hours-new", args=[self.e.pk]), 'Add hours')):
            page = self.client.get(url)
            self.assertContains(page, '<h1 class="lnl-page-title">%s</h1>' % title, html=True)
            self.assertContains(page, '<a class="lnl-page-back" href="%s">&larr; Crew hours</a>' % hours_list, html=True)
            self.assertContains(page, '<a class="btn btn-outline-secondary lnl-form-cancel" href="%s">Cancel</a>'
                                % hours_list, html=True)
        self.assertContains(page, 'Member')  # as the list and the form for many people call them
        # The form for many people is called what the button that leads to it says, here and on the event's page.
        LeadFactory.create(crew_chief=self.user, event=self.e3)
        self.assertContains(self.client.get(reverse("my:hours-bulk", args=[self.e3.pk])),
                            '<h1 class="lnl-page-title">Add hours</h1>', html=True)
        self.assertContains(self.client.get(reverse("events:add-bulk-crew", args=[self.e3.pk])),
                            '<h1 class="lnl-page-title">Edit hours</h1>', html=True)

    def test_a_crew_chief_adds_hours_for_many_people_late_on_both_kinds_of_event(self):
        LeadFactory.create(crew_chief=self.user, event=self.e)
        LeadFactory.create(crew_chief=self.user, event=self.e3)
        category = Category.objects.create(name="Lighting")
        l1 = Lighting.objects.create(longname="A bit of lighting", base_cost=1000.00,
                                     category=category)
        l2 = ServiceFactory.create(category=category)
        ServiceInstance.objects.create(service=l2, event=self.e3)

        # Check that lateness doesn't matter
        self.e.lighting = l1
        self.e.datetime_end = timezone.now() - timezone.timedelta(days=30)
        self.e.save()

        self.assertIn("formset", self.client.get(reverse("my:hours-bulk", args=[self.e.pk])).context)

        self.e.datetime_end = timezone.now()
        self.e.save()

        self.assertIn("formset", self.client.get(reverse("my:hours-bulk", args=[self.e.pk])).context)

        # Check valid post
        event_data = {
            "hours-TOTAL_FORMS": 1,
            "hours-INITIAL_FORMS": 0,
            "hours-MIN_NUM_FORMS": 0,
            "hours-MAX_NUM_FORMS": 1000,
            "hours-0-user": str(self.user.pk),
            "hours-0-hours": 5.00,
            "hours-0-category": "",
            "hours-0-service": str(l1.pk),
            "save": "Save Changes"
        }

        event2019_data = dict(event_data, **{"hours-0-category": str(category.pk), "hours-0-service": ""})

        self.assertRedirects(self.client.post(reverse("my:hours-bulk", args=[self.e.pk]), event_data),
                             reverse("my:hours-list", args=[self.e.pk]))

        self.assertRedirects(self.client.post(reverse("my:hours-bulk", args=[self.e3.pk]), event2019_data),
                             reverse("my:hours-list", args=[self.e3.pk]))

    def test_attach_needs_a_tie_to_the_event(self):
        # Seeing events is not enough: the page is for the event's clients, its requester, whoever entered it and its
        # crew chiefs
        self.user.user_permissions.add(Permission.objects.get(codename="view_events"))
        self.assertOk(self.client.get(reverse("my:event-attach", args=[self.e.pk])), 403)
        self.assertOk(self.client.post(reverse("my:event-attach", args=[self.e.pk])), 403)

        self.e.org.add(self.org2)
        self.assertOk(self.client.get(reverse("my:event-attach", args=[self.e.pk])))

    def test_a_requester_adds_a_file_to_an_open_event_and_a_closed_one_refuses(self):
        # I can get to the attachments page of an event I submitted, as a member
        self.join()
        self.e.submitted_by = self.user
        mark(self.e, closed=True)
        self.e.save()

        # Will need view_events permission for redirect
        permission = Permission.objects.get(codename="view_events")
        self.user.user_permissions.add(permission)

        # If closed, redirect to detail page
        self.assertRedirects(self.client.get(reverse("my:event-attach", args=[self.e.pk])),
                             reverse("events:detail", args=[self.e.pk]))

        mark(self.e, closed=False)
        self.e.save()

        self.assertOk(self.client.get(reverse("my:event-attach", args=[self.e.pk])))

        lighting = Category.objects.create(name="Lighting")
        l1 = Lighting.objects.create(category=lighting, longname="Big Lighting",
                                     base_cost=1.00)
        self.e.lighting = l1
        self.e.save()
        LeadFactory(crew_chief=self.user, event=self.e)

        valid_data = {
            "attachments-TOTAL_FORMS": 1,
            "attachments-INITIAL_FORMS": 0,
            "attachments-MIN_NUM_FORMS": 0,
            "attachments-MAX_NUM_FORMS": 1000,
            "attachments-0-for_service": str(l1.pk),
            "attachments-0-attachment": SimpleUploadedFile('test.txt', b"some content"),
            "attachments-0-note": "",
            "save": "Save Changes"
        }

        # Check that we can add attachment ok
        self.assertRedirects(self.client.post(reverse("my:event-attach", args=[self.e.pk]), valid_data),
                             reverse("my:requests"))

    def test_my_orgs_lists_the_clients_i_own_and_belong_to(self):
        response = self.client.get(reverse("my:orgs"))
        self.assertContains(response, self.org.name)
        self.assertContains(response, self.org2.name)

    def test_the_client_request_form_opens(self):
        self.assertOk(self.client.get(reverse("my:org-request")))

    def test_a_client_request_is_sent_or_given_back(self):
        data = {
            "client_name": "LNL",
            "email": "lnl@wpi.edu",
            "address": "Campus Center 339",
            "phone": "5088675309",
            "save": "Submit Request"
        }

        self.assertContains(self.client.post(reverse("my:org-request"), data), "Request received")

        # The email is all there is of a request, so when it can't go, what was typed comes back to send again
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('down')):
            response = self.client.post(reverse("my:org-request"), data)
        self.assertContains(response, "couldn't be sent".replace("'", "&#x27;"))
        self.assertContains(response, "Campus Center 339")
        self.assertNotContains(response, "Request received")

        # Check that nothing happens on invalid data
        data['client_name'] = ''
        self.assertContains(self.client.post(reverse("my:org-request"), data), "The request isn't sent yet")

    def test_accepting_a_client_transfer_refuses_an_expired_one_and_waits_a_day(self):
        user2 = UserFactory.create(password="123")
        self.org.user_in_charge = user2
        self.org.save()
        self.org.associated_users.add(self.user)
        transfer = OrganizationTransfer.objects.create(initiator=self.user, uuid="6ab57f4a278e470b92e428b6a2594269",
                                                       new_user_in_charge=self.user, old_user_in_charge=user2,
                                                       org=self.org)
        transfer.expiry = timezone.now() - timezone.timedelta(days=1)
        transfer.save()

        # If transfer has expired, display message
        self.assertContains(self.client.get(reverse("my:org-accept", args=[transfer.uuid])), "expired")

        transfer.expiry = timezone.now() + timezone.timedelta(days=1)
        transfer.save()

        # Someone who isn't the current owner waits a day
        self.assertContains(self.client.post(reverse("my:org-accept", args=[transfer.uuid])), "hold")

        OrganizationTransfer.objects.filter(pk=transfer.pk).update(created=timezone.now() - timezone.timedelta(days=2))
        self.assertContains(self.client.post(reverse("my:org-accept", args=[transfer.uuid])), "Transferred")
        self.org.refresh_from_db()
        self.assertEqual(self.org.user_in_charge, self.user)

        # A transfer that is done says so
        self.assertContains(self.client.get(reverse("my:org-accept", args=[transfer.uuid])), "Already completed")

    def test_the_survey_thanks_page_leaves_by_a_link(self):
        page = self.client.get(reverse("my:survey-success"))
        self.assertContains(page, '<a class="btn btn-outline-secondary" href="%s">Home</a>' % reverse('home'), html=True)
        self.assertNotContains(page, 'onclick')

    def test_the_transfer_form_asks_for_the_new_owner(self):
        page = self.client.get(reverse("my:org-transfer", args=[self.org.pk]))
        self.assertContains(page, '<h1 class="lnl-page-title">Transfer ownership</h1>', html=True)
        self.assertContains(page, 'New owner')
        self.assertNotContains(page, 'user in charge')

    def test_the_owner_edits_their_client(self):
        self.assertOk(self.client.get(reverse("my:org-edit", args=[self.org.pk])))

        invalid_data = {
            "exec_email": "lnl@wpi.edu",
            "address": "142 West Street",
            "phone": "(123) 456 7890",
            "associated_users": [str(self.user.pk)],
            "workday_fund": 810,
            "worktag": "test",
            "save": "Save Changes"
        }

        # Test invalid worktag
        self.assertOk(self.client.post(reverse("my:org-edit", args=[self.org.pk]), invalid_data))

        valid_data = dict(invalid_data, worktag="1234-AB")

        self.assertRedirects(self.client.post(reverse("my:org-edit", args=[self.org.pk]), valid_data),
                             reverse("orgs:detail", args=[self.org.pk]))

    def test_a_crew_chief_opens_the_report_form(self):
        LeadFactory.create(event=self.e, crew_chief=self.user)
        self.assertOk(self.client.get(reverse("my:report", args=[self.e.pk])))

    def test_an_empty_report_saves_nothing(self):
        LeadFactory.create(event=self.e, crew_chief=self.user)
        self.assertOk(self.client.post(reverse("my:report", args=[self.e.pk]),))
        self.assertEqual(list(self.e.ccreport_set.filter(crew_chief=self.user)), [])

    def test_a_report_is_saved(self):
        LeadFactory.create(event=self.e, crew_chief=self.user)
        self.assertRedirects(self.client.post(
            reverse("my:report", args=[self.e.pk]),
            data={
                'report': "lorem ipsum something or another",
                'crew_chief': self.user.pk
            }
        ), reverse("events:detail", args=[self.e.pk]) + "#reports", fetch_redirect_response=False)
        self.assertIsNotNone(self.e.ccreport_set.get(crew_chief=self.user))

    def test_office_hours_are_for_officers_and_your_own(self):
        url, location = reverse("my:office-hours"), LocationFactory.create(setup_only=True)
        self.assertOk(self.client.get(url), 403)
        self.user.user_permissions.add(Permission.objects.get(codename="manage_hours"))
        theirs = OfficeHour.objects.create(officer=UserFactory.create(), term=term_around(timezone.localdate(), test=self), day=2,
                                           location=location,
                                           hour_start=datetime.time(8), hour_end=datetime.time(9))
        for extra in ({}, {"form-0-DELETE": "on"}):
            self.client.post(url, dict({
                "form-TOTAL_FORMS": 1, "form-INITIAL_FORMS": 1, "form-0-id": theirs.pk, "form-0-day": 5,
                "form-0-location": location.pk, "form-0-hour_start": "08:00 AM", "form-0-hour_end": "09:00 AM"}, **extra))
            kept = OfficeHour.objects.get(pk=theirs.pk)
            self.assertEqual((kept.officer, kept.day), (theirs.officer, 2))

    def test_an_officer_saves_office_hours_for_the_current_term(self):
        self.user.user_permissions.add(Permission.objects.get(codename="manage_hours"))
        location = LocationFactory.create(name="Test Location", setup_only=True)
        term = term_around(timezone.localdate(), test=self)
        OfficeHour.objects.create(officer=self.user, term=term, day=2, location=location,
                                  hour_start=timezone.now().time(), hour_end=timezone.now().time())
        res = self.client.get(reverse("my:office-hours"))
        self.assertContains(res, 'lnl-form-cancel" href="%s"' % reverse("accounts:detail", args=[self.user.pk]))

        formset = res.context['formset']
        self.assertIsNotNone(formset.queryset)
        self.assertTrue(formset.queryset.filter(officer=self.user).exists())

        # Test POST
        valid_data = {
            "form-TOTAL_FORMS": 1,
            "form-INITIAL_FORMS": 0,
            "form-MIN_NUM_FORMS": 0,
            "form-MAX_NUM_FORMS": 1000,
            "form-0-day": 1,
            "form-0-location": location.pk,
            "form-0-hour_start": "08:00 AM",
            "form-0-hour_end": "09:00 AM",
            "form-0-DELETE": False,
            "save": "Save Changes"
        }

        self.assertRedirects(self.client.post(reverse("my:office-hours"), valid_data),
                             reverse("accounts:detail", args=[self.user.pk]))
        self.assertEqual(OfficeHour.objects.get(day=1).term, term)

    def test_office_hours_copy_from_the_last_term(self):
        self.user.user_permissions.add(Permission.objects.get(codename="manage_hours"))
        location = LocationFactory.create(setup_only=True)
        term = term_around(timezone.localdate(), test=self)
        before = term.classes_start - datetime.timedelta(days=200)
        last = Term.objects.create(term='D', year=before.year, classes_start=before,
                                   classes_end=before + datetime.timedelta(days=50))
        OfficeHour.objects.create(officer=self.user, term=last, day=2, location=location,
                                  hour_start=datetime.time(10), hour_end=datetime.time(11))
        url = reverse("my:office-hours")
        self.assertEqual(self.client.get(url).context['earlier'], last)
        self.client.post(url, {'copy': '1'})
        copied, = OfficeHour.objects.filter(term=term)
        self.assertEqual((copied.officer, copied.day, copied.hour_start), (self.user, 2, datetime.time(10)))
        # With hours set for this term, there is nothing to copy
        self.assertIsNone(self.client.get(url).context['earlier'])
        self.client.post(url, {'copy': '1'})
        self.assertEqual(OfficeHour.objects.filter(term=term).count(), 1)

    def test_office_hours_with_no_term(self):
        self.user.user_permissions.add(Permission.objects.get(codename="manage_hours"))
        clear_academic_calendar(self)
        self.assertContains(self.client.get(reverse("my:office-hours")), "No current or next term")

    def test_an_office_hour_names_its_day(self):
        location = LocationFactory.create(setup_only=True)
        hour = OfficeHour.objects.create(officer=self.user, day=3, location=location, hour_start=timezone.now().time(),
                                         hour_end=timezone.now().time())
        self.assertEqual(hour.get_day, "Wednesday")


class MyClientsTests(ViewTestCase):
    def test_a_client_someone_owns_and_belongs_to_is_listed_once(self):
        org = OrgFactory.create(name='Drama', user_in_charge=self.user)
        org.associated_users.add(self.user)
        self.assertContains(self.client.get(reverse('my:orgs')), 'Drama</a>', count=1)


class CrowdedListTests(ViewTestCase):
    """ My events puts reports owed first with the one gold button; Crew wanted folds each note box away. """

    def test_a_chief_of_two_departments_has_the_event_once(self):
        event = Event2019Factory.create(state=State.HAPPENED)
        LeadFactory.create_batch(2, event=event, crew_chief=self.user)
        page = self.client.get(reverse('my:events'))
        self.assertEqual((len(page.context['owed']), page.context['led'].paginator.count), (1, 0))

    def test_reports_owed_come_first_and_the_rest_are_quiet(self):
        end = timezone.now() - timezone.timedelta(days=2)
        owed = Event2019Factory.create(event_name='Owed Show', state=State.HAPPENED, datetime_start=end - timezone.timedelta(hours=3),
                                       datetime_end=end)
        done = Event2019Factory.create(event_name='Old Show', state=State.CLOSED, datetime_start=end - timezone.timedelta(days=99),
                                       datetime_end=end - timezone.timedelta(days=98))
        for event in (owed, done):
            crew_row(event=event, tier='chief', person=self.user)
        page = self.client.get(reverse('my:events'))
        html = page.content.decode()
        self.assertLess(html.index('Reports to write'), html.index('Events you crew chiefed'))
        self.assertEqual(html.count('class="btn btn-primary" href="%s"' % reverse('my:report', args=[owed.pk])), 1)
        self.assertNotIn('class="btn btn-primary" href="%s"' % reverse('my:report', args=[done.pk]), html)
        self.assertEqual(page.context['led'].paginator.count, 1)

    def test_open_positions_have_no_blue_button_until_one_is_opened(self):
        self.user.is_superuser = True
        self.user.save()
        later = timezone.now() + timezone.timedelta(days=9)
        event = Event2019Factory.create(event_name='Wanted Show', state=State.CONFIRMED, datetime_start=later,
                                        datetime_end=later + timezone.timedelta(hours=2))
        crew_row(event=event, tier='chief', person=None)
        html = self.client.get(reverse('events:open-positions')).content.decode()
        self.assertIn('<summary class="btn btn-outline-secondary">I\'m interested</summary>', html)
        page_body = html[html.index('lnl-openings'):]
        self.assertNotIn('btn btn-primary', page_body[:page_body.index('<details')])


class RequesterPagesTests(ViewTestCase):
    """ What a client sees of an event they asked for but an officer typed in. """

    def setUp(self):
        super().setUp()
        self.officer = UserFactory.create(is_superuser=False, first_name='Robin', last_name='Example')
        self.officer.groups.add(Group.objects.get_or_create(name='Active')[0])
        self.event = Event2019Factory.create(event_name='Requested Show', contact=self.user,
                                             submitted_by=self.officer, lnl_contact=self.officer)
        self.link = reverse('events:detail', args=[self.event.pk])
        self.profile = reverse('accounts:detail', args=[self.officer.pk])

    def test_my_events_lists_an_event_the_person_only_asked_for(self):
        page = self.client.get(reverse('my:events'))
        self.assertContains(page, 'Events you requested or entered')
        self.assertContains(page, '<a href="%s">Requested Show</a>' % self.link)

    def test_my_requests_links_each_event(self):
        self.assertContains(self.client.get(reverse('my:requests')), '<a href="%s">Requested Show</a>' % self.link)

    def test_the_event_page_links_no_profile_that_would_refuse_the_reader(self):
        """ A member's profile needs ``accounts.view_member``, which a client doesn't hold. """
        self.assertEqual(self.client.get(self.profile).status_code, 403)
        page = self.client.get(self.link)
        self.assertContains(page, 'Robin Example')
        self.assertNotContains(page, self.profile)
        # Their own profile opens, so their own name is a link
        self.assertContains(page, reverse('accounts:detail', args=[self.user.pk]))

    def test_the_event_page_links_profiles_for_someone_who_may_open_them(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))
        self.assertOk(self.client.get(self.profile))
        self.assertContains(self.client.get(self.link), '<a href="%s">' % self.profile)

    def test_someone_who_may_see_everyone_keeps_the_link_to_a_member(self):
        """ ``accounts.view_user`` alone opens every profile, a member's too, so the link stays. """
        self.user.user_permissions.add(Permission.objects.get(codename='view_user'))
        self.assertOk(self.client.get(self.profile))
        self.assertContains(self.client.get(self.link), '<a href="%s">' % self.profile)

    def test_the_names_ask_the_database_no_more_as_the_crew_grows(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_member'))
        active = Group.objects.get(name='Active')

        def crew(n):
            for _ in range(n):
                person = UserFactory.create()
                person.groups.add(active)
                crew_row(event=self.event, person=person)
        self.assertQueriesHold(self.link, crew)

    def test_the_lists_link_only_the_profiles_that_open(self):
        """ The event list, a client's page and Home link a member and not someone who isn't one, and ask the database no
        more as the names grow. """
        self.user.user_permissions.add(*Permission.objects.filter(
            codename__in=('view_member', 'view_events', 'view_org', 'list_org_members')))
        active = Group.objects.get_or_create(name='Active')[0]
        active.user_set.add(self.user)
        member, former = UserFactory.create(), UserFactory.create()
        member.groups.add(active)
        org = OrgFactory.create(user_in_charge=member)
        org.associated_users.add(former)
        now = timezone.now()

        def show(n, *people):
            for _ in range(n):
                event = Event2019Factory.create(
                    event_name='Gala', state=State.CONFIRMED, datetime_start=now + timezone.timedelta(days=1),
                    datetime_end=now + timezone.timedelta(days=2))
                for person in people or (UserFactory.create(), UserFactory.create()):
                    crew_row(event=event, tier='chief', person=person)
        show(1, member, former)
        client, home = reverse('orgs:detail', args=[org.pk]), reverse('home')
        for page in (reverse('events:list') + '?status=confirmed', client, home):
            answer = self.client.get(page)
            self.assertContains(answer, str(former), msg_prefix=page)
            self.assertContains(answer, reverse('accounts:detail', args=[member.pk]))
            self.assertNotContains(answer, reverse('accounts:detail', args=[former.pk]))
        for page in (reverse('events:list') + '?status=confirmed', home):
            BaseEvent.objects.filter(event_name='Gala').update(datetime_end=now - timezone.timedelta(days=9))
            self.assertQueriesHold(page, show)
        self.assertQueriesHold(client, lambda n: [org.associated_users.add(UserFactory.create()) for _ in range(n)])

    def test_came_says_one_hour_not_one_hours(self):
        for hours, words in ((Decimal('1.00'), 'Came, 1 hour<'), (Decimal('1.50'), 'Came, 1.50 hours<')):
            self.assertIn(words, render_to_string('partials/_crew_came.html', {
                'came': Turnout(person=self.user, who='assigned', state='done', hours=hours)}))


class ClientFilesPageTests(ViewTestCase):
    def test_the_old_address_still_opens_it(self):
        self.assertRedirects(self.client.get('/my/workorders/?page=2'), reverse('my:requests') + '?page=2', status_code=301)

    def test_a_client_file_is_marked_and_nobody_is_emailed(self):
        """A file added from My requests counts as the client's, goes back to My requests and emails nobody, whoever
        adds it. The event page's own files page emails the VP."""
        event = Event2019Factory.create(event_name="Spring concert", submitted_by=self.user)
        self.user.user_permissions.add(Permission.objects.get(codename='event_attachments'),
                                       Permission.objects.get(codename='view_events'))

        def post(address):
            with self.captureOnCommitCallbacks(execute=True):
                return self.client.post(reverse(address, args=[event.pk]), {
                    'attachments-TOTAL_FORMS': 1, 'attachments-INITIAL_FORMS': 0, 'attachments-MIN_NUM_FORMS': 0,
                    'attachments-MAX_NUM_FORMS': 1000, 'attachments-0-for_service': '', 'attachments-0-note': '',
                    'attachments-0-attachment': SimpleUploadedFile('plot.txt', b'a stage plot')})

        self.assertRedirects(post('my:event-attach'), reverse('my:requests'))
        self.assertTrue(EventAttachment.objects.get(event=event).externally_uploaded)
        self.assertEqual(mail.outbox, [])

        self.assertRedirects(post('events:files'), reverse('events:detail', args=[event.pk]) + '#files')
        self.assertEqual(EventAttachment.objects.filter(event=event, externally_uploaded=False).count(), 1)
        self.assertEqual([message.subject for message in mail.outbox], [])  # the VP's list gets it in the daily summary
