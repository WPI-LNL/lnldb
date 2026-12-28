"""Projectionists and their licenses, PIT requests, the bulk film form, the films list and the admin pages."""
from django.core import mail
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from data.tests.util import ViewTestCase
from django.contrib.auth.models import Group, Permission
from django.forms.formsets import formset_factory
from events.tests.generators import (CategoryFactory, LeadFactory, Event2019Factory, EventFactory, LocationFactory,
                                     ServiceFactory, ServiceInstanceFactory, UserFactory)
from events import pricing
from events.crew import categories_on
from events.models import (Organization, Program, Event2019, EventKind, Pricelist, Projection, ServicePrice, get_host,
                           events_with_projection)
from django.utils import timezone
from . import models, forms, views
import datetime
import logging
from unittest import mock
from urllib.parse import urlencode


# Disable annoying permission warnings
logging.disable(logging.WARNING)


class ProjectionistModelTests(TestCase):
    def setUp(self):
        self.user = UserFactory.create(password="123")
        self.projectionist = models.Projectionist(user=self.user)
        self.projectionist.save()

    def test_expired(self):
        today = timezone.localdate()
        yesterday = today + timezone.timedelta(days=-1)
        tomorrow = today + timezone.timedelta(days=1)

        self.projectionist.license_expiry = today  # its last day still counts
        self.projectionist.save()
        self.assertFalse(self.projectionist.expired)
        self.assertTrue(self.projectionist.expiring)

        self.projectionist.license_expiry = yesterday
        self.projectionist.save()
        self.assertTrue(self.projectionist.expired)

        self.projectionist.license_expiry = tomorrow
        self.projectionist.save()
        self.assertFalse(self.projectionist.expired)

    def test_expiring(self):
        today = timezone.localdate()
        day_15 = today + timezone.timedelta(days=15)
        day_30 = today + timezone.timedelta(days=30)
        day_45 = today + timezone.timedelta(days=45)

        self.projectionist.license_expiry = day_15
        self.projectionist.save()
        self.assertTrue(self.projectionist.expiring)

        self.projectionist.license_expiry = day_45
        self.projectionist.save()
        self.assertFalse(self.projectionist.expiring)

        # Assumes 30 day warning
        self.projectionist.license_expiry = day_30
        self.projectionist.save()
        self.assertTrue(self.projectionist.expiring)


class ProjViewTest(ViewTestCase):
    def test_plist(self):
        # make sure normies can't see this
        self.assertOk(self.client.get(reverse("projection:list")), 403)

        permission = Permission.objects.get(codename='view_pits')
        self.user.user_permissions.add(permission)

        # blank
        self.assertOk(self.client.get(reverse("projection:list")))

        proj = models.Projectionist.objects.create(user=self.user)
        proj.save()

        # with people
        self.assertOk(self.client.get(reverse("projection:list")))

    def test_a_lapsed_license_is_marked_unless_they_have_retired(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        models.Projectionist.objects.create(user=self.user, license_expiry=datetime.date(2020, 1, 1))
        page = self.client.get(reverse("projection:list"))
        self.assertContains(page, 'table-danger')
        self.assertContains(page, 'Expired')
        self.user.groups.add(Group.objects.get_or_create(name='Alumni')[0])
        page = self.client.get(reverse("projection:list"))
        self.assertNotContains(page, 'table-danger')
        self.assertNotContains(page, 'Expired')

    def test_plist_detail(self):
        # make sure normies can't see this
        self.assertOk(self.client.get(reverse("projection:grid")), 403)

        permission = Permission.objects.get(codename='view_pits')
        self.user.user_permissions.add(permission)
        self.assertOk(self.client.get(reverse("projection:grid")))  # blank

        proj = models.Projectionist.objects.create(user=self.user)
        proj.save()

        # with people. An expired license is in words, not only the row's color
        self.assertNotContains(self.client.get(reverse("projection:grid")), 'Expired')
        self.assertNotContains(self.client.get(reverse("projection:grid")), 'Alumni projectionists')  # no heading over nothing
        level = models.PITLevel.objects.create(name_long="PIT 1", name_short="P1")
        models.PitInstance.objects.create(projectionist=proj, pit_level=level, created_on=timezone.now())
        proj.license_expiry = timezone.localdate() - timezone.timedelta(days=1)
        proj.save()
        for name in ('grid', 'list'):
            self.assertContains(self.client.get(reverse("projection:" + name)), '<span class="lnl-tag lnl-tag-danger">Expired</span>')

    def test_projectionists_are_listed_by_last_name(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        level = models.PITLevel.objects.create(name_long="PIT 1", name_short="P1")
        for first, last in (('Zed', 'Young'), ('Amy', 'Zhou'), ('Bea', 'Abbott'), ('Ada', 'Young')):
            models.PitInstance.objects.create(
                projectionist=models.Projectionist.objects.create(user=UserFactory(first_name=first, last_name=last)),
                pit_level=level, created_on=timezone.now())
        for name, key in (('projection:list', 'users'), ('projection:grid', 'current_users')):
            with self.subTest(name=name):
                self.assertEqual([str(p.user) for p in self.client.get(reverse(name)).context[key]],
                                 ['Bea Abbott', 'Ada Young', 'Zed Young', 'Amy Zhou'])

    def test_the_lists_show_valid_levels_and_take_no_more_queries_for_more_people(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        levels = [models.PITLevel.objects.create(name_short='P%d' % n, name_long='PIT %d' % n, ordering=n)
                  for n in (1, 2, 3)]

        def trained(n):
            for person in UserFactory.create_batch(n):
                projectionist = models.Projectionist.objects.create(user=person)
                for level in levels:  # the highest was taken away again
                    models.PitInstance.objects.create(projectionist=projectionist, pit_level=level,
                                                      created_on=timezone.localdate(), valid=level != levels[2])
        for name in ('projection:list', 'projection:grid'):
            with self.subTest(name=name):
                self.assertQueriesHold(reverse(name), trained)
        someone = models.Projectionist.objects.first()
        self.assertEqual((someone.level.pit_level, sorted(someone.validlevels)), (levels[1], ['P1', 'P2']))
        someone = models.Projectionist.objects.first()
        with self.assertNumQueries(1):  # where nothing was prefetched, such as the PDF, not one a level either
            self.assertEqual(len(someone.validlevels), 2)
        self.assertContains(self.client.get(reverse('projection:list')), 'PIT 2 (P2)', count=10)

    def test_pdf(self):
        # make sure normies can't see this
        self.assertOk(self.client.get(reverse("projection:pdf")), 403)

        permission = Permission.objects.get(codename='view_pits')
        self.user.user_permissions.add(permission)

        # blank
        self.assertOk(self.client.get(reverse("projection:pdf")+"?raw=true"))
        self.assertOk(self.client.get(reverse("projection:pdf")), binary=True)

        proj = models.Projectionist.objects.create(user=self.user)
        proj.save()

        # with people
        self.assertNotContains(self.client.get(reverse("projection:pdf")+"?raw=true"), 'license expired')
        self.assertOk(self.client.get(reverse("projection:pdf")), binary=True)

        # An expired license is in words: paper has no red row
        level = models.PITLevel.objects.create(name_long="PIT 1", name_short="P1")
        models.PitInstance.objects.create(projectionist=proj, pit_level=level, created_on=timezone.now())
        proj.license_expiry = timezone.localdate() - timezone.timedelta(days=1)
        proj.save()
        self.assertContains(self.client.get(reverse("projection:pdf")+"?raw=true"), '(license expired)')

    def test_create(self):
        valid_form_data = {
            'user_text': "",
            'user': self.user.pk,
            'license_number': "",
            'license_expiry': "",
            'pitinstances-TOTAL_FORMS': 1,
            'pitinstances-INITIAL_FORMS': 0,
            'pitinstances-MIN_NUM_FORMS': 0,
            'pitinstances-MAX_NUM_FORMS': 1000,
            'pitinstances-0-id': "",
            'pitinstances-0-pit_level': "",
            'pitinstances-0-created_on': "",
            'pitinstances-0-valid': "on",
            'submit': 'Save changes'
        }

        # make sure normies can't see this
        self.assertOk(self.client.get(reverse("projection:new")), 403)

        # give ourselves permissions
        permission = Permission.objects.get(codename='edit_pits')
        self.user.user_permissions.add(permission)

        # with the permission, the form opens
        self.assertOk(self.client.get(reverse("projection:new")))

        # submitting with invalid data redisplays form
        self.assertOk(self.client.post(reverse("projection:new")))

        # needed for the page we redirect to
        permission = Permission.objects.get(codename='view_pits')
        self.user.user_permissions.add(permission)

        # Get a redirect on valid data
        resp = self.client.post(reverse("projection:new"), valid_form_data)
        self.assertRedirects(resp, reverse("projection:grid"))

        # check it was created
        self.assertTrue(models.Projectionist.objects.filter(user=self.user).exists())

    def test_delete(self):
        # make an object for us
        proj = models.Projectionist.objects.create(user=self.user)
        proj.save()

        # make sure normies can't see this
        self.assertOk(self.client.get(reverse("projection:remove", args=[proj.pk])), 403)

        # give ourselves permissions
        permission = Permission.objects.get(codename='edit_pits')
        self.user.user_permissions.add(permission)

        # with the permission, the form opens
        self.assertOk(self.client.get(reverse("projection:remove", args=[proj.pk])))

        # needed for the page we redirect to
        permission = Permission.objects.get(codename='view_pits')
        self.user.user_permissions.add(permission)

        # Get a redirect on valid data
        self.assertRedirects(self.client.post(reverse("projection:remove", args=[proj.pk])),
                             reverse("projection:grid"))

        # check it was deleted
        self.assertFalse(models.Projectionist.objects.filter(user=self.user).exists())

    def test_the_delete_page_names_the_person_and_has_a_way_back(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_pits', 'view_pits')))
        person = UserFactory(first_name='Bea', last_name='Abbott')
        projectionist = models.Projectionist.objects.create(user=person)
        page = self.client.get(reverse("projection:remove", args=[projectionist.pk]))
        self.assertContains(page, 'Bea Abbott')
        # Back and Cancel go to the projectionist's form, where Delete was pressed
        self.assertContains(page, 'href="%s"' % reverse("projection:edit", args=[projectionist.pk]), count=2)

    def test_a_picker_opens_under_its_own_box(self):
        # Each picker was told to open beside "#id_person_name_text", a box no page has, so its list of names
        # opened at the top of the page, over the menu
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_pits', 'add_bulk_events')))
        for name in ('projection:new', 'projection:bulk-edit', 'projection:add-films'):
            with self.subTest(name=name):
                page = self.client.get(reverse(name))
                self.assertOk(page)
                self.assertNotContains(page, 'id_person_name_text')

    def test_edit(self):
        # make an object for us
        proj = models.Projectionist.objects.create(user=self.user)
        proj.save()

        valid_form_data = {
            'main-license_number': "12345",
            'main-license_expiry': "",
            'nested-TOTAL_FORMS': 1,
            'nested-INITIAL_FORMS': 0,
            'nested-MIN_NUM_FORMS': 0,
            'nested-MAX_NUM_FORMS': 1000,
            'nested-0-id': "",
            'nested-0-pit_level': "",
            'nested-0-created_on': "",
            'nested-0-valid': "on",
            'submit': 'Save changes'
        }

        invalid_form_data = {
            'main-license_number': "",
            'main-license_expiry': "invalid",
            'nested-TOTAL_FORMS': 1,
            'nested-INITIAL_FORMS': 0,
            'nested-MIN_NUM_FORMS': 0,
            'nested-MAX_NUM_FORMS': 1000,
            'nested-0-id': "",
            'nested-0-pit_level': "",
            'nested-0-created_on': "",
            'nested-0-valid': "on",
            'submit': 'Save changes'
        }

        # make sure normies can't see this
        self.assertOk(self.client.get(reverse("projection:edit", args=[proj.pk])), 403)

        # give ourselves permissions
        permission = Permission.objects.get(codename='edit_pits')
        self.user.user_permissions.add(permission)
        # needed for the page we redirect to
        permission = Permission.objects.get(codename='view_pits')
        self.user.user_permissions.add(permission)

        # with the permission, the form opens
        self.assertOk(self.client.get(reverse("projection:edit", args=[proj.pk])))

        # Get a redirect on valid data
        resp = self.client.post(reverse("projection:edit", args=[proj.pk]), valid_form_data)
        self.assertRedirects(resp, reverse("projection:grid"))

        # Get the forms back on invalid data
        resp = self.client.post(reverse("projection:edit", args=[proj.pk]), invalid_form_data)
        self.assertOk(resp)

        # check it was changed
        self.assertEqual(models.Projectionist.objects.get(user=self.user).license_number, '12345')

    def test_bulk_edit(self):
        # make sure normies can't see this
        self.assertOk(self.client.get(reverse("projection:bulk-edit")), 403)

        permission = Permission.objects.get(codename='edit_pits')
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("projection:bulk-edit")))

        level = models.PITLevel.objects.create(name_short="P1", name_long="PIT1", ordering=1)
        level.save()

        cleaned_data = {
            'users': str(self.user.pk),
            'date': timezone.datetime.today().date(),
            'pit_level': str(level.pk),
            'submit': 'Save Changes'
        }

        # Test form
        form = forms.BulkUpdateForm(data=cleaned_data)
        self.assertTrue(form.is_valid())

        permission = Permission.objects.get(codename="view_pits")
        self.user.user_permissions.add(permission)

        self.assertRedirects(self.client.post(reverse("projection:bulk-edit"), cleaned_data),
                             reverse("projection:grid"))

        # Test that updates are applied correctly
        instances = models.PitInstance.objects.all()
        self.assertTrue(instances.filter(projectionist__user=self.user, pit_level=level).exists())

    def test_bulk_projection(self):
        # make sure normies can't see this
        self.assertOk(self.client.get(reverse("projection:add-films")), 403)

        permission = Permission.objects.get(codename='add_bulk_events')
        self.user.user_permissions.add(permission)
        self.assertContains(self.client.get(reverse("projection:add-films")), 'Bulk add films')  # the name its button has

        invalid_details = {
            'contact': '',
            'billing': '',
            'date_first': '',
            'date_second': '',
            'submit': 'Save Changes'
        }

        # Create test organization
        org = Organization.objects.create(name="LNL", email="test@test.com", phone="1234567890",
                                          user_in_charge=self.user)
        org.save()
        org.associated_users.add(self.user)
        org.save()

        projection = CategoryFactory(name="Projection", is_projection=True)
        screen = ServiceFactory(longname="Film Projection", category=projection)
        sound = ServiceFactory(longname="Basic Sound", category=CategoryFactory(name="Sound"))
        room = LocationFactory(name="Test Auditorium")
        picks = "showing=client&location=%s&service=%s&days=saturday&days=sunday&time=20:00&" % (room.pk, screen.pk)

        # Nothing to start from yet, and only projection services are offered.
        first_form = forms.BulkCreateForm()
        self.assertIsNone(first_form.fields['location'].initial)
        self.assertNotIn(sound, first_form.fields['service'].queryset)

        valid_details = {
            'contact': str(self.user.pk),
            'showing': 'client',
            'billing': str(org.pk),
            'location': str(room.pk),
            'service': str(screen.pk),
            'date_first': timezone.datetime.today().date(),
            'date_second': timezone.datetime.today().date() + timezone.timedelta(days=14),
            'days': ['saturday', 'sunday'],
            'time': '20:00',
            'submit': 'Save Changes'
        }
        # Should present errors on invalid data
        again = self.client.get(reverse("projection:add-films"), invalid_details)
        self.assertEqual(again.context['msg'], 'Bulk add films')  # the fields show the errors, not the title

        first_form = forms.BulkCreateForm(data=invalid_details)
        self.assertFalse(first_form.is_valid())

        first_form = forms.BulkCreateForm(data=valid_details)
        self.assertTrue(first_form.is_valid())

        # Test DateEntryFormsetBase is valid / invalid
        formset = formset_factory(forms.DateEntryFormSetBase, extra=0)

        valid_data = {
            'form-TOTAL_FORMS': 1,
            'form-INITIAL_FORMS': 1,
            'form-MIN_NUM_FORMS': 0,
            'form-MAX_NUM_FORMS': 1000,
            'form-0-date': datetime.date(2020, 1, 4),
            'form-0-name': 'Test Film',
            'form-0-friday': False,
            'form-0-saturday': True,
            'form-0-sunday': True,
            'submit': 'Submit'
        }

        invalid_data = {
            'form-TOTAL_FORMS': 1,
            'form-INITIAL_FORMS': 1,
            'form-MIN_NUM_FORMS': 0,
            'form-MAX_NUM_FORMS': 1000,
            'form-0-date': '',
            'form-0-name': 'Test Film',
            'form-0-friday': False,
            'form-0-saturday': True,
            'form-0-sunday': True,
            'submit': 'Submit'
        }
        valid_form = formset(data=valid_data)
        invalid_form = formset(data=invalid_data)

        self.assertTrue(valid_form.is_valid())
        self.assertFalse(invalid_form.is_valid())

        # A week with no day ticked makes nothing (an empty film makes placeholders)
        empty_data = {
            'form-TOTAL_FORMS': 1,
            'form-INITIAL_FORMS': 1,
            'form-MIN_NUM_FORMS': 0,
            'form-MAX_NUM_FORMS': 1000,
            'form-0-date': datetime.date(2020, 1, 4),
            'form-0-name': 'Test Film',
            'form-0-friday': False,
            'form-0-saturday': False,
            'form-0-sunday': False,
            'submit': 'Submit'
        }
        empty_formset = formset(data=empty_data)
        for form in empty_formset:
            output = form.save_objects(self.user, {'showing': 'client', 'contact': self.user, 'billing': org,
                                                   'location': room, 'service': screen})
            self.assertEqual(output, [])

        # Give permissions to approve event
        permission = Permission.objects.get(codename="approve_event")
        self.user.user_permissions.add(permission)

        # Test posting of data (invalid and valid)
        resp = self.client.post(("%s?" + picks + "contact=%s&billing=1&date_first=2020-01-01&date_second=2020-01-08&auto_approve=True&save=Continue") %
                                (reverse("projection:add-films"), self.user.pk), invalid_data)
        self.assertNotContains(resp, "Events added")
        self.assertOk(resp)

        resp = self.client.post(("%s?" + picks + "contact=%s&billing=1&date_first=2020-01-01&date_second=2020-01-08&auto_approve=True&save=Continue") %
                                (reverse("projection:add-films"), self.user.pk), valid_data, follow=True)
        self.assertContains(resp, "Events added")
        self.assertOk(resp)
        made = Event2019.objects.count()
        self.assertContains(self.client.get(resp.redirect_chain[-1][0]), "Test Film #2")  # opened again, it makes nothing
        self.assertEqual(Event2019.objects.count(), made)

        # Check that event was automatically approved
        film = Event2019.objects.get(
            event_name="LNL Presents: Test Film #1",
            datetime_start=timezone.make_aware(datetime.datetime.combine(datetime.date(2020, 1, 4), datetime.time(20)))
        )
        self.assertTrue(film.approved)
        self.assertEqual(film.location, room)
        self.assertEqual([s.service for s in film.serviceinstance_set.all()], [screen])
        self.assertEqual((film.kind.name, film.billing_org, film.lnl_own, film.is_sga_funded, film.billed_in_bulk),
                         ('Film', org, False, False, True))

        # The form now starts from that showing's place; the service starts empty.
        first_form = forms.BulkCreateForm()
        self.assertEqual(first_form.fields['location'].initial, room.pk)
        self.assertIsNone(first_form.fields['service'].initial)
        self.assertEqual(film.state, "confirmed")

        # Check for both saturday and sunday events in output
        self.assertTrue(Event2019.objects.filter(
            event_name="LNL Presents: Test Film #2",
            datetime_start=timezone.make_aware(datetime.datetime.combine(datetime.date(2020, 1, 5),
                                                                         datetime.time(20)))).exists())

        # test that events don't automatically get approved if we tell them not to
        valid_data['form-0-name'] = "Test Film 3"
        resp = self.client.post(("%s?" + picks + "contact=%s&billing=1&date_first=2020-01-01&date_second=2020-01-08&auto_approve=False&save=Continue") %
                                (reverse("projection:add-films"), self.user.pk), valid_data, follow=True)
        self.assertContains(resp, "Events added")
        self.assertOk(resp)
        film = Event2019.objects.get(
            event_name="LNL Presents: Test Film 3 #1",
            datetime_start=timezone.make_aware(datetime.datetime.combine(datetime.date(2020, 1, 4), datetime.time(20)))
        )
        self.assertFalse(film.approved)
        self.assertEqual(film.state, "requested")
        
        # test that events don't automatically get approved without the correct permissions
        self.user.user_permissions.remove(permission)
        valid_data['form-0-name'] = "Test Film 2"
        resp = self.client.post(("%s?" + picks + "contact=%s&billing=1&date_first=2020-01-01&date_second=2020-01-08&auto_approve=True&save=Continue") %
                                (reverse("projection:add-films"), self.user.pk), valid_data, follow=True)
        self.assertContains(resp, "Events added")
        self.assertOk(resp)
        film = Event2019.objects.get(
            event_name="LNL Presents: Test Film 2 #1",
            datetime_start=timezone.make_aware(datetime.datetime.combine(datetime.date(2020, 1, 4), datetime.time(20)))
        )
        self.assertFalse(film.approved)
        self.assertEqual(film.state, "requested")

    def test_who_is_showing(self):
        """ LNL's own films bill nobody and book only their film's format (none here, as no format is typed); another
        organization needs a payer, and its service can wait. """
        room = LocationFactory(name="Test Auditorium")
        service = ServiceFactory(category=CategoryFactory(name="Projection", is_projection=True))
        org = Organization.objects.create(name="Film Club", phone="1", user_in_charge=self.user)
        details = {'contact': str(self.user.pk), 'location': str(room.pk), 'date_first': '2030-01-01',
                   'date_second': '2030-01-14', 'days': ['saturday'], 'time': '20:00'}
        self.assertTrue(forms.BulkCreateForm(data=dict(details, showing='lnl')).is_valid())
        missing = forms.BulkCreateForm(data=dict(details, showing='client'))
        self.assertEqual(set(missing.errors), {'billing'})  # the service can be added on each event later

        week = {'date': timezone.localdate() + datetime.timedelta(days=300), 'name': 'Dune', 'saturday': True}

        def make(**basics):
            return forms.DateEntryFormSetBase(data=week).save_objects(
                self.user, dict({'contact': self.user, 'location': room}, **basics), ip='127.0.0.1')[0]
        own = make(showing='lnl')
        self.assertEqual((own.lnl_own, own.billing_org, own.billed_in_bulk, own.serviceinstance_set.count()),
                         (True, None, False, 0))
        self.assertEqual(own.no_bill_needed.reason, 'lnl')
        # It has no service, and is projection all the same
        self.assertTrue(own.has_projection)
        self.assertEqual(events_with_projection([own.pk]), {own.pk})
        self.user.user_permissions.add(Permission.objects.get(codename='view_events'),
                                       Permission.objects.get(codename='view_hidden_event'))
        self.assertContains(self.client.get(reverse('projection:films')), 'Dune')
        self.assertEqual([category.name for category in categories_on(own)], ['Projection'])
        theirs = make(showing='client', billing=org, service=service, sga_funded=True)
        self.assertEqual((theirs.billing_org, theirs.is_sga_funded, theirs.billed_in_bulk), (org, True, True))
        self.assertEqual(make(showing='client', billing=org).serviceinstance_set.count(), 0)

    def test_a_removed_week_makes_nothing(self):
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        room = LocationFactory(name="Test Auditorium")
        query = '?showing=lnl&contact=%s&location=%s&date_first=2030-01-01&date_second=2030-01-14&days=saturday&time=20:00' % (
            self.user.pk, room.pk)
        week = {'name': 'Dune', 'friday': 'on', 'saturday': 'on', 'sunday': 'on'}
        data = {'form-TOTAL_FORMS': 2, 'form-INITIAL_FORMS': 2, 'form-MIN_NUM_FORMS': 0, 'form-MAX_NUM_FORMS': 1000}
        data.update({'form-0-%s' % k: v for k, v in dict(week, date='2030-01-05').items()})
        data.update({'form-1-%s' % k: v for k, v in dict(week, name='Jaws', DELETE='on').items()})  # removed, date and all
        page = self.client.get(reverse('projection:add-films') + query)
        self.assertContains(page, 'lnl-row-drop', count=3)  # the last date, a Monday, is in a third week
        self.assertNotContains(page, '>Delete<')
        self.client.post(reverse('projection:add-films') + query, data)
        self.assertEqual(sorted(Event2019.objects.values_list('event_name', flat=True)),
                         ['LNL Presents: Dune #1', 'LNL Presents: Dune #2', 'LNL Presents: Dune #3'])

    def test_the_program_is_picked_from_a_list_or_made_on_purpose(self):
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        fall = Program.objects.create(name='B29 Films')
        details = {'showing': 'lnl', 'contact': self.user.pk, 'location': LocationFactory().pk, 'days': 'saturday',
                   'date_first': '2030-01-05', 'date_second': '2030-01-05', 'time': '20:00'}
        week = {'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 1, 'form-0-date': '2030-01-05', 'form-0-name': 'Dune',
                'form-0-saturday': 'on'}

        def add(**chosen):
            url = '%s?%s' % (reverse('projection:add-films'), urlencode(dict(details, **chosen)))
            self.assertRedirects(self.client.post(url, week), reverse('projection:add-films') + '?made=1')
            return Event2019.objects.latest('pk').program

        self.assertEqual(add(program=fall.pk, new_program='Typed, then not wanted'), fall)
        self.assertIsNone(add())
        self.assertEqual(add(program='new', new_program='b29 films'), fall)  # already there
        self.assertEqual(add(program='new', new_program='C30 Films').name, 'C30 Films')
        self.assertEqual(Program.objects.count(), 2)
        self.assertIn('new_program', forms.BulkCreateForm(data=dict(details, program='new')).errors)
        self.assertIn('program', forms.BulkCreateForm(data=dict(details, program='B29 Flims')).errors)

    def test_films_for_a_client_follow_the_price_list_and_carry_the_rights(self):
        service = ServiceFactory(category=CategoryFactory(name="Projection", is_projection=True), base_cost=50)
        listed = Pricelist.objects.create(name='FY27', is_default_pricelist=True)
        ServicePrice.objects.create(pricelist=listed, service=service, cost=51)
        org = Organization.objects.create(name="Film Club", phone="1", user_in_charge=self.user)
        details = {'contact': str(self.user.pk), 'location': str(LocationFactory().pk), 'date_first': '2030-01-01',
                   'date_second': '2030-01-14', 'showing': 'client', 'billing': str(org.pk), 'service': str(service.pk),
                   'days': ['saturday'], 'time': '20:00'}
        self.assertIn('rights_cost', forms.BulkCreateForm(data=dict(details, gets_rights='on')).errors)
        form = forms.BulkCreateForm(data=dict(details, gets_rights='on', rights_cost='450'))
        self.assertTrue(form.is_valid(), form.errors)
        week = forms.DateEntryFormSetBase(data={'date': datetime.date(2030, 1, 5), 'name': 'Dune', 'saturday': True,
                                                'friday': True})
        friday, saturday = week.save_objects(self.user, form.cleaned_data, ip='127.0.0.1')
        self.assertLess(friday.datetime_start, saturday.datetime_start)
        # Once for the weekend, on the first showing, at cost
        self.assertEqual([(rental.name, rental.totalcost) for rental in friday.rentals.all()], [('Showing rights: Dune', 450)])
        self.assertFalse(saturday.rentals.exists())
        self.assertEqual((friday.cost_total, saturday.cost_total), (501, 51))
        friday.is_sga_funded = True
        self.assertEqual(friday.cost_total, 450)  # SGA covers the showing, never the rights
        self.assertEqual(pricing.problems(friday), [])

    def test_every_day_in_the_dates_has_a_box_and_only_those_start_ticked(self):
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        query = '?showing=lnl&contact=%s&location=%s&time=20:00&days=monday&days=friday&days=sunday' % (
            self.user.pk, LocationFactory().pk)

        def weeks(first, last):
            page = self.client.get('%s%s&date_first=%s&date_second=%s' % (
                reverse('projection:add-films'), query, first, last))
            return [(str(form.initial['date']), [name for name in ('monday', 'friday', 'sunday') if form.initial[name]])
                    for form in page.context['form'].forms]
        # Friday to Friday: the last Friday has a row, and the Monday before the first starts unticked
        self.assertEqual(weeks('2027-01-15', '2027-01-29'), [
            ('2027-01-16', ['friday', 'sunday']), ('2027-01-23', ['monday', 'friday', 'sunday']),
            ('2027-01-30', ['monday', 'friday'])])
        # Sunday to Sunday: the first Sunday has a row
        self.assertEqual(weeks('2027-01-17', '2027-01-31'), [
            ('2027-01-16', ['sunday']), ('2027-01-23', ['monday', 'friday', 'sunday']),
            ('2027-01-30', ['monday', 'friday', 'sunday'])])
        # Dates with no Saturday in them still have their week
        self.assertEqual(weeks('2027-01-11', '2027-01-15'), [('2027-01-16', ['monday', 'friday'])])

    def test_a_weeks_saturday_is_written_out_and_sent_back(self):
        self.user.user_permissions.add(Permission.objects.get(codename='add_bulk_events'))
        page = self.client.get('%s?showing=lnl&contact=%s&location=%s&time=20:00&days=friday&date_first=2027-01-15'
                               '&date_second=2027-01-16' % (reverse('projection:add-films'), self.user.pk,
                                                            LocationFactory().pk))
        # Nobody types the day: it is words, with a hidden box that sends it back
        self.assertContains(page, '<input type="hidden" name="form-0-date" value="2027-01-16" aria-label="Saturday" '
                            'id="id_form-0-date">', html=True)
        self.assertContains(page, 'Sat, Jan 16, 2027')
        self.assertNotContains(page, 'readonly')

    def test_get_saturdays_for_range(self):
        # Test no Saturday in range
        output = views.get_saturdays_for_range(datetime.date(2020, 1, 1), datetime.date(2020, 1, 2))
        self.assertEqual(output, [])

        # Test one Saturday in range
        output = views.get_saturdays_for_range(datetime.date(2020, 1, 1), datetime.date(2020, 1, 8))
        self.assertEqual(output, [datetime.date(2020, 1, 4)])

        # Test two Saturdays in range and include end date if Saturday
        output = views.get_saturdays_for_range(datetime.date(2020, 1, 1), datetime.date(2020, 1, 11))
        self.assertEqual(output, [datetime.date(2020, 1, 4), datetime.date(2020, 1, 11)])

    def test_pit_request(self):
        level = models.PITLevel.objects.create(name_short="P1", name_long="PIT1", ordering=1)
        level.save()

        data = {
            "level": str(level.pk),
            "submitted_for": '',  # no box of the form has this name: the date and time are left out, which is allowed
            "requested_on": timezone.now()
        }

        # Takes view_pits
        res = self.client.post(reverse("projection:pit-request"), data)
        self.assertEqual(res.status_code, 403)

        permission = Permission.objects.get(codename='view_pits')
        self.user.user_permissions.add(permission)

        # Test form is valid
        form = forms.PITRequestForm(data=data)
        self.assertTrue(form.is_valid())

        self.assertRedirects(self.client.post(reverse("projection:pit-request"), data), reverse("projection:pit-request"))

        # Test that new projectionist has been created
        self.assertTrue(models.Projectionist.objects.filter(user=self.user).exists())

    def test_pit_schedule(self):
        # Only those with editing permissions should have access
        self.assertOk(self.client.get(reverse("projection:pit-schedule")), 403)

        permission = Permission.objects.get(codename='edit_pits')
        self.user.user_permissions.add(permission)

        # No heading over nothing: an empty list is a line of words, not a table
        page = self.client.get(reverse("projection:pit-schedule"))
        self.assertContains(page, 'No PITs scheduled.')
        self.assertContains(page, 'Nothing is waiting for approval.')
        self.assertNotContains(page, '<table')

    def test_the_pit_schedule_asks_no_more_for_more_requests(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_pits'))
        level = models.PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)

        def add(n):
            for number in range(n):
                person = models.Projectionist.objects.create(user=UserFactory.create())
                models.PitRequest.objects.create(projectionist=person, level=level, approved=bool(number % 2),
                                                 scheduled_for=timezone.now())
        self.assertQueriesHold(reverse("projection:pit-schedule"), add)

    def test_the_pit_pages_end_with_the_footer_every_page_has(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_pits', 'view_pits')))
        for name in ('projection:pit-request', 'projection:pit-schedule'):
            with self.subTest(name=name):
                self.assertContains(self.client.get(reverse(name)), 'class="lnl-footer')

    def test_pit_request_management(self):
        proj = models.Projectionist.objects.create(user=self.user)
        proj.save()
        date = timezone.now()
        level = models.PITLevel.objects.create(name_long="PIT 3", name_short="P3")
        level.save()
        request = models.PitRequest.objects.create(projectionist=proj, level=level, requested_on=date,
                                                   scheduled_for=date)
        request.save()

        # Only those with view permissions should have access to update a PIT request
        self.assertOk(self.client.get(reverse("projection:edit-request", args=[request.id])), 403)
        self.assertOk(self.client.get(reverse("projection:cancel-request", args=[request.id])), 403)

        permission = Permission.objects.get(codename='view_pits')
        self.user.user_permissions.add(permission)

        page = self.client.get(reverse("projection:edit-request", args=[request.id]))
        self.assertContains(page, '<a class="lnl-page-back" href="%s">' % reverse("projection:pit-request"))
        self.assertOk(self.client.get(reverse("projection:cancel-request", args=[request.id])), 200)

        # On valid post, without edit permissions, should redirect to Request PIT
        valid_data = {
            'main-level': str(level.pk),
            'main-scheduled_for_0': timezone.datetime.today().date(),
            'main-scheduled_for_1': timezone.now().time(),
            'main-approved': True,
            'submit': 'Update'
        }
        self.assertRedirects(self.client.post(reverse("projection:edit-request", args=[request.id]), valid_data),
                             reverse("projection:pit-request"))

        # Only those with edit access should be able to manage/approve PIT requests
        self.assertOk(self.client.get(reverse("projection:manage-request", args=[request.id])), 403)

        permission = Permission.objects.get(codename='edit_pits')
        self.user.user_permissions.add(permission)

        self.assertOk(self.client.get(reverse("projection:manage-request", args=[request.id])), 200)

        invalid_data = {
            'main-level': str(level.pk),
            'main-scheduled_for_0': '',
            'main-scheduled_for_1': '',
            'main-approved': True,
            'submit': 'Update'
        }

        admin_form = forms.PITRequestAdminForm(data=valid_data, instance=request, prefix='main')
        user_form = forms.PITRequestForm(data=valid_data, instance=request, prefix='main')

        self.assertTrue(admin_form.is_valid())
        self.assertTrue(user_form.is_valid())

        admin_form = forms.PITRequestAdminForm(data=invalid_data, prefix='main')
        invalid_data['main-level'] = ''
        user_form = forms.PITRequestForm(data=invalid_data, prefix='main')

        self.assertFalse(admin_form.is_valid())
        self.assertFalse(user_form.is_valid())

        # On error, we should get the forms back (should not redirect)
        self.assertOk(self.client.post(reverse("projection:edit-request", args=[request.pk]), invalid_data))
        self.assertOk(self.client.post(reverse("projection:manage-request", args=[request.pk]), invalid_data))

        # On success, all redirects should go to the pit schedule
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(reverse("projection:edit-request", args=[request.pk]),
                                                  {**valid_data, 'main-scheduled_for_1': '12:34'}),
                                 reverse("projection:pit-schedule"))
            self.assertRedirects(self.client.post(reverse("projection:manage-request", args=[request.pk]), valid_data),
                                 reverse("projection:pit-schedule"))
        # Each email's links are at this site's own address
        updated, approved = [message.body for message in mail.outbox[-2:]]
        self.assertIn(get_host() + reverse("projection:pit-schedule"), updated)
        for name in ("edit-request", "cancel-request"):
            self.assertIn(get_host() + reverse("projection:" + name, args=[request.pk]), approved)

    def test_a_pit_request_is_its_own_persons_and_only_the_hp_approves(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        level = models.PITLevel.objects.create(name_short="P1", name_long="PIT1", ordering=1)
        other = models.Projectionist.objects.create(user=UserFactory.create(password="123"))
        theirs = models.PitRequest.objects.create(projectionist=other, level=level)
        data = {'main-level': level.pk, 'main-approved': 'on'}
        for name in ('edit-request', 'cancel-request'):
            self.assertOk(self.client.get(reverse('projection:' + name, args=[theirs.pk])), 403)
            self.assertOk(self.client.post(reverse('projection:' + name, args=[theirs.pk]), data), 403)
        self.client.post(reverse('projection:pit-request'), {'level': level.pk, 'approved': 'on'})
        mine = models.PitRequest.objects.get(projectionist__user=self.user)
        self.assertFalse(mine.approved)
        self.client.post(reverse('projection:edit-request', args=[mine.pk]), data)
        mine.refresh_from_db()
        self.assertFalse(mine.approved)
        self.user.user_permissions.add(Permission.objects.get(codename='edit_pits'))
        self.assertOk(self.client.get(reverse('projection:edit-request', args=[theirs.pk])))

    def test_a_pit_taken_away_meanwhile_stays_away_when_the_license_is_saved(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('edit_pits', 'view_pits')))
        person = models.Projectionist.objects.create(user=self.user, license_number='1')
        level = models.PITLevel.objects.create(name_short="P1", name_long="PIT1", ordering=1)
        pit = models.PitInstance.objects.create(projectionist=person, pit_level=level, created_on='2026-01-05')
        url = reverse('projection:edit', args=[person.pk])
        page = self.client.get(url)
        form, row = page.context['form'], page.context['formset'].forms[0]
        self.assertContains(page, 'name="main-opened"')
        self.assertContains(page, 'name="nested-0-opened"')
        models.PitInstance.objects.filter(pk=pit.pk).update(valid=False)
        data = {'main-license_number': '2', 'main-license_expiry': '', 'main-opened': form.opened_with,
                'nested-TOTAL_FORMS': 1, 'nested-INITIAL_FORMS': 1, 'nested-MIN_NUM_FORMS': 0, 'nested-MAX_NUM_FORMS': 1000,
                'nested-0-id': pit.pk, 'nested-0-projectionist': person.pk, 'nested-0-pit_level': level.pk,
                'nested-0-created_on': '2026-01-05', 'nested-0-valid': 'on', 'nested-0-opened': row.opened_with}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        person.refresh_from_db()
        pit.refresh_from_db()
        self.assertEqual((person.license_number, pit.valid), ('2', False))

    def test_an_approved_request_changed_by_its_person_waits_for_approval_again(self):
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        first = models.PITLevel.objects.create(name_short="P1", name_long="PIT1", ordering=1)
        last = models.PITLevel.objects.create(name_short="L", name_long="License", ordering=2)
        when = timezone.now().replace(microsecond=0) + timezone.timedelta(days=3)
        local = timezone.localtime(when)
        mine = models.PitRequest.objects.create(projectionist=models.Projectionist.objects.create(user=self.user),
                                                level=first, scheduled_for=when, approved=True)
        url = reverse('projection:edit-request', args=[mine.pk])
        same = {'main-level': first.pk, 'main-scheduled_for_0': local.strftime('%Y-%m-%d'),
                'main-scheduled_for_1': local.strftime('%H:%M:%S')}
        # Saved as it was, it stays approved
        self.client.post(url, same)
        mine.refresh_from_db()
        self.assertTrue(mine.approved)
        for change in ({'main-level': last.pk}, {'main-scheduled_for_0': '', 'main-scheduled_for_1': ''}):
            models.PitRequest.objects.filter(pk=mine.pk).update(level=first, scheduled_for=when, approved=True)
            self.client.post(url, {**same, **change})
            mine.refresh_from_db()
            self.assertFalse(mine.approved)
        # Whoever manages PITs changes one without undoing the approval
        models.PitRequest.objects.filter(pk=mine.pk).update(level=first, scheduled_for=when, approved=True)
        self.user.user_permissions.add(Permission.objects.get(codename='edit_pits'))
        self.client.post(url, {**same, 'main-level': last.pk})
        mine.refresh_from_db()
        self.assertEqual((mine.level, mine.approved), (last, True))

    def test_cancel_pit_request(self):
        projectionist = models.Projectionist(user=self.user)
        projectionist.save()
        level = models.PITLevel.objects.create(name_short="P1", name_long="PIT1", ordering=1)
        level.save()
        request = models.PitRequest(projectionist=projectionist, level=level)
        request.save()
        request2 = models.PitRequest(projectionist=projectionist, level=level)
        request2.save()

        # The user should not be able to cancel a request without permission
        self.assertOk(self.client.get(reverse("projection:cancel-request", args=[1])), 403)

        permission = Permission.objects.get(codename="view_pits")
        self.user.user_permissions.add(permission)

        # Says whose request it is, and Keep it leads somewhere even when the page was opened from an email
        page = self.client.get(reverse("projection:cancel-request", args=[1]))
        self.assertContains(page, str(self.user))
        self.assertContains(page, '<a class="btn btn-outline-secondary" href="%s">Keep it</a>' % reverse("projection:pit-request"))

        self.assertRedirects(self.client.post(reverse("projection:cancel-request", args=[1])),
                             reverse("projection:pit-request"))

        # Check redirect on edit perms
        permission = Permission.objects.get(codename="edit_pits")
        self.user.user_permissions.add(permission)

        self.assertRedirects(self.client.post(reverse("projection:cancel-request", args=[2])),
                             reverse("projection:pit-schedule"))

    def test_a_level_taken_away_is_not_licensed_and_nobody_is_listed_twice(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=['view_pits', 'edit_pits']))
        level = models.PITLevel.objects.create(name_short="L", name_long="Licensed", ordering=9, purpose="license")
        twice, revoked = [models.Projectionist.objects.create(user=person) for person in UserFactory.create_batch(2)]
        for person, valid in ((twice, True), (twice, True), (revoked, False)):
            models.PitInstance.objects.create(projectionist=person, pit_level=level, valid=valid,
                                              created_on=timezone.localdate())
        with mock.patch('pdfs.views.generate_pdf', side_effect=lambda data, *args: HttpResponse()) as drawn:
            self.client.get(reverse('projection:pdf'))
        self.assertEqual(list(drawn.call_args.args[0]['licensed_users']), [twice])
        self.assertEqual(list(drawn.call_args.args[0]['unlicensed_users']), [revoked])
        alumni = Group.objects.get_or_create(name='Alumni')[0]
        alumni.user_set.add(twice.user, revoked.user)
        with mock.patch('pdfs.views.generate_pdf', side_effect=lambda data, *args: HttpResponse()) as drawn:
            self.client.get(reverse('projection:pdf'))
        self.assertEqual(list(drawn.call_args.args[0]['alumni_users']), [twice])
        self.assertContains(self.client.get(reverse('projection:grid')), 'Alumni projectionists')
        alumni.user_set.clear()
        self.assertEqual(list(self.client.get(reverse('projection:grid')).context['licensed_users']), [twice])
        # Bulk entry gives it back on the row they have, and makes no second one
        form = forms.BulkUpdateForm(data={'users': str(revoked.user.pk), 'date': timezone.localdate(),
                                          'pit_level': str(level.pk)})
        self.assertTrue(form.is_valid(), form.errors)
        form.create_updates()
        self.assertTrue(revoked.pitinstances.get().valid)

    def test_completing_a_pit_with_no_date_records_today(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_pits'))
        person = models.Projectionist.objects.create(user=self.user)
        level = models.PITLevel.objects.create(name_short="P2", name_long="PIT2", ordering=1)
        request = models.PitRequest.objects.create(projectionist=person, level=level, approved=True)
        self.client.post(reverse('projection:pit-complete', args=[request.pk]))
        self.assertEqual(person.pitinstances.get().created_on, timezone.localdate())

    def test_completing_a_pit_they_have_rows_for_already(self):
        self.user.user_permissions.add(Permission.objects.get(codename='edit_pits'))
        person = models.Projectionist.objects.create(user=self.user)
        level = models.PITLevel.objects.create(name_short="P2", name_long="PIT2", ordering=1)
        for rows in (1, 2):  # taken away once, then passed twice over
            models.PitInstance.objects.create(projectionist=person, pit_level=level, valid=False,
                                              created_on=timezone.now())
            request = models.PitRequest.objects.create(projectionist=person, level=level)
            self.assertRedirects(self.client.post(reverse('projection:pit-complete', args=[request.pk])),
                                 reverse('projection:pit-schedule'))
            self.assertEqual(list(models.PitInstance.objects.values_list('valid', flat=True)), [True] * rows)

    def test_mark_pit_complete(self):
        projectionist = models.Projectionist(user=self.user)
        projectionist.save()
        level = models.PITLevel.objects.create(name_short="P2", name_long="PIT2", ordering=1)
        level.save()
        request = models.PitRequest(projectionist=projectionist, level=level, scheduled_for=timezone.now())
        request.save()

        # The user should not have permission to mark a PIT as complete by default
        self.assertOk(self.client.get(reverse("projection:pit-complete", args=[1])), 403)

        permission = Permission.objects.get(codename="edit_pits")
        self.user.user_permissions.add(permission)

        # Only POST requests are permitted
        self.assertOk(self.client.get(reverse("projection:pit-complete", args=[1])), 405)

        self.assertRedirects(self.client.post(reverse("projection:pit-complete", args=[1])),
                             reverse('projection:pit-schedule'))

        self.assertFalse(models.PitRequest.objects.filter(pk=request.pk).exists())
        self.assertTrue(models.PitInstance.objects.filter(projectionist=projectionist).exists())


class FilmsTests(ViewTestCase):
    """ Projection > Films: the films, upcoming or past. Only films are projection, whatever services an event books. """

    def setUp(self):
        super().setUp()
        self.film = ServiceFactory.create(category=CategoryFactory(name="Projection", is_projection=True))
        self.sound = ServiceFactory.create(category=CategoryFactory(name="Sound"))
        self.url = reverse("projection:films")

    def event(self, name, days, *services, **kwargs):
        """A film, unless ``kind`` says otherwise."""
        start = timezone.now() + datetime.timedelta(days=days)
        event = Event2019Factory.create(event_name=name, datetime_start=start, **{
            'approved': True, 'datetime_end': start + datetime.timedelta(hours=3),
            'kind': EventKind.for_purpose(EventKind.Purpose.FILM), **kwargs})
        for service in services:
            ServiceInstanceFactory.create(event=event, service=service)
        return event

    def allow(self, *codenames):
        for codename in codenames:
            self.user.user_permissions.add(Permission.objects.get(codename=codename))

    def names(self, query=''):
        return [e.event_name for e in self.client.get(self.url + query).context['events']]

    def test_needs_permission_to_view_events(self):
        self.assertOk(self.client.get(self.url), 403)
        self.allow('view_events')
        self.assertContains(self.client.get(self.url), 'No films are coming up.')
        self.assertContains(self.client.get(self.url + '?when=past'), 'No films are over yet.')

    def test_lists_every_film_once(self):
        self.allow('view_events')
        event = EventKind.for_purpose(EventKind.Purpose.DEFAULT)
        self.event('Later Film', 9, self.film)
        self.event('Film With Sound', 2, self.film, self.sound, self.film)
        self.event('Film On The Quad', 2, self.film, kind=event)  # an Event that books projection isn't one
        self.event('Concert', 3, self.sound, kind=event)
        self.event('On Now', 0)  # a showing with no title yet may book no service
        self.event('Last Week', -7, self.film)
        old = EventFactory.create(event_name='Old Film', approved=True, kind=EventKind.for_purpose(EventKind.Purpose.FILM),
                                  datetime_start=timezone.now() - datetime.timedelta(days=900),
                                  datetime_end=timezone.now() - datetime.timedelta(days=899))
        old.projection = Projection.objects.create(longname='Digital', base_cost=1, addtl_cost=1,
                                                   category=self.film.category)
        old.save()
        old.crew_chief.add(self.user)
        self.assertEqual(self.names(), ['On Now', 'Film With Sound', 'Later Film'])
        self.assertEqual(self.names('?when=past'), ['Last Week', 'Old Film'])
        self.assertContains(self.client.get(self.url + '?when=past'), str(self.user))
        self.event('Called Off', 4, cancelled=True)
        self.assertContains(self.client.get(self.url), 'lnl-status-off')

    def test_leaves_out_what_the_event_list_leaves_out(self):
        self.event('Hidden Film', 1, self.film, sensitive=True)
        self.event('Test Film', 2, self.film, test_event=True)
        self.event('Unapproved Film', 3, self.film, approved=False, visibility='officers')
        self.allow('view_events')
        self.assertEqual(self.names(), [])
        self.allow('view_hidden_event', 'view_test_event')
        # A test event is the Test kind, not a film, so never projection
        self.assertEqual(self.names(), ['Hidden Film', 'Unapproved Film'])
        self.assertContains(self.client.get(self.url), 'Not confirmed yet')

    def test_does_not_change_the_event_lists_filter(self):
        self.allow('view_events')
        self.client.get(self.url)
        self.assertNotIn('projection', self.client.cookies)

    def test_more_films_take_no_more_queries(self):
        """ Coming up or past, with their crew chiefs, and the pre-2019 films with theirs. """
        self.allow('view_events', 'view_member')
        old_kind = Projection.objects.create(longname='Digital', base_cost=1, addtl_cost=1, category=self.film.category)

        def add(n):
            for number in range(n):
                for days in (-1 - number, 1 + number):
                    LeadFactory.create(event=self.event('Film', days, self.film), crew_chief=UserFactory.create())
                old = EventFactory.create(event_name='Old Film', approved=True,
                                          kind=EventKind.for_purpose(EventKind.Purpose.FILM), projection=old_kind,
                                          datetime_start=timezone.now() - datetime.timedelta(days=900 + number),
                                          datetime_end=timezone.now() - datetime.timedelta(days=899 + number))
                old.crew_chief.add(UserFactory.create())
        for query in ('', '?when=past'):
            with self.subTest(query=query):
                self.assertQueriesHold(self.url + query, add)

    def test_names_the_crew_chief(self):
        self.allow('view_events')
        event = self.event('Film', 1, self.film)
        self.assertContains(self.client.get(self.url), 'class="lnl-na"', count=1)
        LeadFactory.create(event=event, crew_chief=self.user)
        response = self.client.get(self.url)
        self.assertContains(response, str(self.user))
        self.assertNotContains(response, 'class="lnl-na"')
        # Linked only for someone the profile opens for
        chief = UserFactory.create()
        LeadFactory.create(event=event, crew_chief=chief)
        profile = reverse('accounts:detail', args=[chief.pk])
        self.assertNotContains(self.client.get(self.url), profile)
        self.allow('view_user')
        self.assertContains(self.client.get(self.url), profile)


class AdminTests(ViewTestCase):
    """ The admin's pages ask no more as there are more projectionists, PIT requests or nights. """

    def test_lists_and_forms_hold(self):
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True)
        level = models.PITLevel.objects.create(name_short='P1', name_long='PIT 1', ordering=1)

        def add(n):
            for _ in range(n):
                person = models.Projectionist.objects.create(user=UserFactory.create())
                models.PitRequest.objects.create(projectionist=person, level=level)
        for name in ('projectionist_changelist', 'projectionist_add', 'pitrequest_changelist', 'pitrequest_add'):
            self.assertQueriesHold(reverse('admin:projection_' + name), add)

    def test_a_film_showings_nights_are_named_from_one_query(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        type(self.user).objects.filter(pk=self.user.pk).update(is_superuser=True)
        film_showing = models.FilmShowing.objects.create(title='Jaws')

        def count(more):
            for _ in range(more):
                models.Night.objects.create(event=Event2019Factory.create(), film_showing=film_showing)
            with CaptureQueriesContext(connection) as queries:
                self.assertOk(self.client.get(reverse('admin:projection_filmshowing_change', args=[film_showing.pk])))
            return len(queries)
        count(2)
        two, five = count(0), count(3)
        # What is left for each night is the box for its event's number, which looks the event up as Django's does
        self.assertLessEqual(five - two, 3 * 2)
