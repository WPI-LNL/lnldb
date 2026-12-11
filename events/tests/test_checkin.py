"""Check-in: when it is open, how long someone worked, and filing hours by category."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import checkin
from events.models import Category, CrewAttendanceRecord, EventKind, Hours, ServiceInstance

from .generators import CCInstanceFactory, Event2019Factory, ServiceFactory, UserFactory


class CheckinWindowTests(TestCase):
    """ Open from the earliest start among the event, its occurrences and any chief setup time, until five hours after
    the latest end. The query and the two times must agree. """

    def setUp(self):
        self.now = timezone.now()

    def event(self, start, end, **kwargs):
        return Event2019Factory.create(datetime_start=self.now + timedelta(hours=start),
                                       datetime_end=self.now + timedelta(hours=end), approved=True, **kwargs)

    def assertOpen(self, event, expected=True):
        self.assertEqual(checkin.open_events(self.now).filter(pk=event.pk).exists(), expected)
        self.assertEqual(checkin.opens_at(event) <= self.now < checkin.closes_at(event), expected)

    def test_no_crew_chief_needed(self):
        self.assertOpen(self.event(-1, 2))

    def test_no_lead_in_before_the_earliest_start(self):
        self.assertOpen(self.event(1, 2), False)

    def test_a_setup_occurrence_opens_it(self):
        event = self.event(3, 5)
        event.occurrences.create(name="Setup", start=self.now - timedelta(minutes=5), end=self.now + timedelta(hours=1))
        self.assertOpen(event)

    def test_a_chiefs_old_setup_time_opens_it(self):
        event = self.event(3, 5)
        CCInstanceFactory.create(event=event, crew_chief=UserFactory.create(), setup_start=None)
        self.assertOpen(event, False)
        CCInstanceFactory.create(event=event, crew_chief=UserFactory.create(), setup_start=self.now)
        self.assertOpen(event)

    def test_closes_five_hours_after_the_latest_end(self):
        self.assertOpen(self.event(-9, -4))
        event = self.event(-9, -6)
        self.assertOpen(event, False)
        event.occurrences.create(name="Strike", start=self.now - timedelta(hours=5), end=self.now - timedelta(hours=3))
        self.assertOpen(event)

    def test_only_agreed_open_events_are_offered(self):
        placeholder = EventKind.objects.get(name='Placeholder')
        for changed in ({'approved': False}, {'closed': True}, {'cancelled': True}, {'visibility': 'involved'},
                        {'kind': placeholder}):
            event = self.event(-1, 2)
            type(event).objects.filter(pk=event.pk).update(**changed)
            self.assertFalse(checkin.open_events(self.now).filter(pk=event.pk).exists(), changed)


class HoursBetweenTests(TestCase):
    def test_rounds_down_to_the_quarter_hour(self):
        start = timezone.now()
        for minutes, hours in ((0, '0'), (14, '0'), (15, '0.25'), (119, '1.75'), (-30, '0')):
            self.assertEqual(checkin.hours_between(start, start + timedelta(minutes=minutes)), Decimal(hours))

    def test_days_are_not_lost(self):
        start = timezone.now()
        self.assertEqual(checkin.hours_between(start, start + timedelta(days=1, hours=2, minutes=30)), Decimal('26.5'))


class CheckoutTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        Group.objects.create(name="Active").user_set.add(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename="view_events"))
        self.category = Category.objects.create(name="Lighting")
        self.service = ServiceFactory.create(category=self.category)
        self.start = timezone.localtime(timezone.now() - timedelta(hours=30)).replace(minute=0, second=0, microsecond=0)
        self.event = Event2019Factory.create(datetime_start=self.start, approved=True)
        ServiceInstance.objects.create(event=self.event, service=self.service)
        self.record = CrewAttendanceRecord.objects.create(user=self.user, event=self.event, checkin=self.start)
        self.url = reverse("events:crew-checkout")

    def times(self, checkin_at, checkout_at):
        return {'checkin_0': checkin_at.strftime('%Y-%m-%d'), 'checkin_1': checkin_at.strftime('%I:%M %p'),
                'checkout_0': checkout_at.strftime('%Y-%m-%d'), 'checkout_1': checkout_at.strftime('%I:%M %p')}

    def test_with_no_crew_chief(self):
        """ An early check-in time moves up to when check-in opened; no chief is needed for that. """
        self.assertOk(self.client.post(self.url, self.times(self.start - timedelta(hours=2),
                                                            self.start + timedelta(hours=4))))
        self.record.refresh_from_db()
        self.assertEqual(self.record.checkin, self.start)

    def test_a_shift_over_a_day_keeps_its_days(self):
        response = self.client.post(self.url, self.times(self.start, self.start + timedelta(hours=26)))
        self.assertEqual(response.context['form'].total_hrs, Decimal('26'))

    def check_out(self, hours):
        self.record.checkout = self.start + timedelta(hours=hours)
        self.record.save()
        return self.client.post(self.url, {'hours_Lighting': hours, 'total': hours})

    def test_someone_with_two_rows_in_a_category(self):
        other = ServiceFactory.create(category=self.category)
        first = Hours.objects.create(event=self.event, user=self.user, category=self.category, service=self.service,
                                     hours=1)
        Hours.objects.create(event=self.event, user=self.user, category=self.category, service=other, hours=2)
        self.assertEqual(self.check_out(3).status_code, 302)
        first.refresh_from_db()
        self.assertEqual(first.hours, 4)

    def test_hours_typed_without_a_category_are_kept(self):
        typed = Hours.objects.create(event=self.event, user=self.user, hours=5)
        self.assertEqual(self.check_out(3).status_code, 302)
        typed.refresh_from_db()
        self.assertEqual((typed.category, typed.hours), (None, 5))
        self.assertEqual(Hours.objects.get(event=self.event, user=self.user, category=self.category).hours, 3)


class HoursRowTests(ViewTestCase):
    """ One row per person and category or service, and the pages cope with a person who has several. """

    def setUp(self):
        super().setUp()
        self.event = Event2019Factory.create()
        self.lighting = ServiceFactory.create(category=Category.objects.create(name="Lighting"))
        self.sound = ServiceFactory.create(category=Category.objects.create(name="Sound"))
        for service in (self.lighting, self.sound):
            ServiceInstance.objects.create(event=self.event, service=service)
        CCInstanceFactory.create(event=self.event, crew_chief=self.user, category=self.lighting.category)
        self.user.user_permissions.add(Permission.objects.get(codename="view_events"))
        self.url = reverse("events:add-bulk-crew", args=[self.event.pk])

    def post(self, *rows):
        data = {'hours-TOTAL_FORMS': len(rows), 'hours-INITIAL_FORMS': 0}
        for index, (hours, category, service) in enumerate(rows):
            data.update({'hours-%d-user' % index: self.user.pk, 'hours-%d-hours' % index: hours,
                         'hours-%d-category' % index: category.pk if category else '',
                         'hours-%d-service' % index: service.pk if service else ''})
        return self.client.post(self.url, data)

    def test_the_same_service_twice_is_refused(self):
        self.assertContains(self.post((1, None, self.lighting), (2, None, self.lighting)), "duplicate")
        self.assertEqual(Hours.objects.count(), 0)
        self.assertEqual(self.post((1, None, self.lighting)).status_code, 302)
        self.assertContains(self.post((2, None, self.lighting)), "already has hours")
        self.assertContains(self.post((2, self.sound.category, self.lighting)), "already has hours")

    def test_the_same_category_twice_is_refused(self):
        self.assertContains(self.post((1, self.lighting.category, None), (2, self.lighting.category, None)), "twice")

    def test_two_categories_are_fine_and_each_can_be_edited(self):
        self.assertEqual(self.post((1, None, self.lighting), (2, None, self.sound)).status_code, 302)
        page = reverse("my:hours-edit", args=[self.event.pk, self.user.pk])
        self.assertRedirects(self.client.get(page), reverse("my:hours-list", args=[self.event.pk]))

        row = Hours.objects.get(service=self.sound)
        self.assertContains(self.client.get(reverse("my:hours-list", args=[self.event.pk])), '?row=%d' % row.pk)
        self.assertEqual(self.client.post('%s?row=%d' % (page, row.pk), {'hours': 7}).status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.hours, 7)
        self.assertEqual(Hours.objects.get(service=self.lighting).hours, 1)
