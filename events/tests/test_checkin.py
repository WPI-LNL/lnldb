"""Check-in: when it is open, how long someone worked, and filing hours by category."""
from datetime import timedelta, timezone as dt_timezone
from decimal import Decimal

from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from data.tests.util import ViewTestCase
from events import checkin
from events.models import Category, CrewAttendanceRecord, EventKind, EventOccurrence, Hours, ServiceInstance

from .generators import LeadFactory, Event2019Factory, ServiceFactory


class CheckinWindowTests(TestCase):
    """ Open from the earliest start among the event and its occurrences, until five hours after the latest end.
    The query and the two times must agree. """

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

    def test_closes_five_hours_after_the_latest_end(self):
        self.assertOpen(self.event(-9, -4))
        event = self.event(-9, -6)
        self.assertOpen(event, False)
        event.occurrences.create(name="Strike", start=self.now - timedelta(hours=5), end=self.now - timedelta(hours=3))
        self.assertOpen(event)

    def test_only_agreed_open_events_are_offered(self):
        placeholder = EventKind.objects.get(name='Placeholder')
        for changed in ({'state': 'accepted'}, {'state': 'closed'}, {'state': 'cancelled'}, {'kind': placeholder}):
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
        self.assertContains(self.client.post(self.url, self.times(
            self.start - timedelta(hours=2), self.start + timedelta(hours=4)), follow=True), '4 hours')
        self.client.post(self.url, {'hours_general': 4})
        self.record.refresh_from_db()
        self.assertEqual(self.record.checkin, self.start)

    def test_time_before_check_in_opened_is_said_to_be_left_out(self):
        EventOccurrence.objects.create(event=self.event, name='Setup', start=self.start - timedelta(hours=1),
                                       end=self.start)
        page = self.client.post(self.url, self.times(self.start - timedelta(hours=3), self.start + timedelta(hours=2)),
                                follow=True)
        self.assertContains(page, 'when its Setup starts, so your time counts from then')
        self.assertContains(page, '3 hours')  # from the setup, not from what was put

    def test_impossible_times_say_which_box_and_why(self):
        def errors(came, left):
            form = self.client.post(self.url, self.times(came, left)).context['form']
            return {name: ' '.join(words) for name, words in form.errors.items()}
        soon = timezone.localtime() + timedelta(hours=2)
        self.assertIn('in the future', errors(soon, soon)['checkin'])
        late = self.start.replace(hour=23)
        self.assertIn('past midnight', errors(late, late + timedelta(hours=2) - timedelta(days=1))['checkout'])
        self.assertIn('Check both dates', errors(self.start, self.start - timedelta(days=3))['checkout'])

    def test_leaving_after_check_in_closed_asks_them_to_check(self):
        type(self.event).objects.filter(pk=self.event.pk).update(datetime_end=self.start + timedelta(hours=2))
        page = self.client.post(self.url, self.times(self.start, self.start + timedelta(hours=12)), follow=True)
        self.assertContains(page, 'Check-in closed')
        self.assertContains(page, '12 hours')  # a warning, not a refusal: they may really have stayed

    def test_my_calls_names_the_event_under_the_title_and_not_in_the_button(self):
        page = self.client.get(reverse("my:calls"))
        self.assertContains(page, "You're checked in to")
        self.assertContains(page, '<a class="btn btn-primary" href="%s">'
                            '<i class="bi bi-box-arrow-right" aria-hidden="true"></i> Check out</a>' % self.url, html=True)

    def test_the_menu_and_my_calls_open_when_the_event_is_gone(self):
        CrewAttendanceRecord.objects.update(event=None)  # what deleting the event leaves
        self.assertContains(self.client.get(reverse("events:crew-tracker")), 'an event that no longer exists')
        page = self.client.get(reverse("my:calls"))
        self.assertContains(page, 'Check out</a>')
        self.assertNotContains(page, 'None')

    def test_an_event_deleted_since_checks_out_with_no_hours(self):
        CrewAttendanceRecord.objects.update(event=None)  # what deleting the event leaves
        self.assertContains(self.client.get(self.url), 'That event no longer exists')
        self.record.refresh_from_db()
        self.assertFalse(self.record.active)
        self.assertIsNotNone(self.record.checkout)
        self.assertFalse(Hours.objects.exists())

    def test_work_over_before_check_in_opened_is_refused(self):
        page = self.client.post(self.url, self.times(self.start - timedelta(hours=3), self.start - timedelta(hours=2)))
        self.assertContains(page, 'before check-in opened')
        self.record.refresh_from_db()
        self.assertIsNone(self.record.checkout)
        # Straight out again the minute it opened is no work at all
        self.assertEqual(self.client.post(self.url, self.times(self.start, self.start)).status_code, 302)

    def test_a_shift_over_a_day_keeps_its_days(self):
        # 26 real hours later; adding to a local time moves its wall clock, and a clock change makes that 25 or 27
        end = timezone.localtime(self.start.astimezone(dt_timezone.utc) + timedelta(hours=26))
        response = self.client.post(self.url, self.times(self.start, end), follow=True)
        self.assertEqual(response.context['form'].total_hrs, Decimal('26'))

    def check_out(self, hours):
        self.client.post(self.url, self.times(self.start, self.start + timedelta(hours=hours)))
        return self.client.post(self.url, {'hours_%d' % self.category.pk: hours})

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
        LeadFactory.create(event=self.event, crew_chief=self.user)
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

    def test_a_row_can_be_replaced_in_one_save(self):
        for category, service in ((self.lighting.category, None), (None, self.lighting)):
            old = Hours.objects.create(event=self.event, user=self.user, hours=2, service=service,
                                       category=self.lighting.category)
            response = self.client.post(self.url, {
                'hours-TOTAL_FORMS': 2, 'hours-INITIAL_FORMS': 1, 'hours-0-id': old.pk, 'hours-0-user': self.user.pk,
                'hours-0-hours': 2, 'hours-0-category': self.lighting.category.pk,
                'hours-0-service': service.pk if service else '', 'hours-0-DELETE': 'on',
                'hours-1-user': self.user.pk, 'hours-1-hours': 3, 'hours-1-category': category.pk if category else '',
                'hours-1-service': service.pk if service else ''})
            self.assertEqual(response.status_code, 302, response.context and response.context['formset'].errors)
            self.assertEqual(Hours.objects.get().hours, 3)
            Hours.objects.all().delete()

    def test_a_row_can_take_the_service_of_one_removed_below_it(self):
        rows = [Hours.objects.create(event=self.event, user=self.user, hours=hours, service=service, category=service.category)
                for hours, service in ((1, self.lighting), (2, self.sound))]
        data = {'hours-TOTAL_FORMS': 2, 'hours-INITIAL_FORMS': 2, 'hours-1-DELETE': 'on'}
        for n, row in enumerate(rows):
            data.update({'hours-%d-id' % n: row.pk, 'hours-%d-user' % n: self.user.pk, 'hours-%d-hours' % n: row.hours,
                         'hours-%d-category' % n: self.sound.category.pk, 'hours-%d-service' % n: self.sound.pk})
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual([(row.pk, row.service) for row in Hours.objects.all()], [(rows[0].pk, self.sound)])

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


class CrewTabCheckInTests(ViewTestCase):
    """The event's Crew tab offers Check in while its check-in is open, and Check out while you're checked in to it."""

    def setUp(self):
        super().setUp()
        Group.objects.create(name="Active").user_set.add(self.user)
        self.user.user_permissions.add(Permission.objects.get(codename="view_events"))
        start = timezone.now() - timedelta(hours=1)
        self.event = Event2019Factory.create(datetime_start=start, datetime_end=start + timedelta(hours=3),
                                             approved=True)
        self.later = Event2019Factory.create(datetime_start=start + timedelta(days=2),
                                             datetime_end=start + timedelta(days=2, hours=3), approved=True)
        self.checkin = reverse('events:crew-checkin') + '?event=%s' % self.event.pk

    def tab(self, event):
        return self.client.get(reverse('events:detail', args=[event.pk]))

    def test_check_in_while_it_is_open_and_the_page_has_the_event_picked(self):
        self.assertContains(self.tab(self.event), self.checkin)
        self.assertNotContains(self.tab(self.later), 'Check-in is open.')
        other = Event2019Factory.create(datetime_start=self.event.datetime_start,
                                        datetime_end=self.event.datetime_end, approved=True)
        form = self.client.get(self.checkin).context['form']
        self.assertEqual(form.fields['event'].initial, str(self.event.pk))
        self.assertIn(str(other.pk), dict(form.fields['event'].choices))

    def test_check_out_once_checked_in_here_and_nothing_once_checked_in_elsewhere(self):
        record = CrewAttendanceRecord.objects.create(user=self.user, event=self.event, checkin=timezone.now())
        page = self.tab(self.event)
        self.assertContains(page, "You're checked in to this event.")
        self.assertContains(page, reverse('events:crew-checkout'))
        record.event = self.later
        record.save()
        self.assertNotContains(self.tab(self.event), 'Check-in is open.')
