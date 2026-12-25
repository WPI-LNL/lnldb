"""Office hours by term: which term they are set for, who shows, and the reminders at the start of each term."""
import datetime
from unittest import mock

from django.contrib.auth.models import Permission
from django.core import mail
from django.test import TestCase
from django.utils import timezone

from accounts.models import Officer
from data.jobs import all_jobs
from events import jobs, office_hours, terms
from events.models import OfficeHour, Term

from .generators import LocationFactory, UserFactory, clear_academic_calendar

DAY = datetime.timedelta(days=1)


def officer(title='President', can_set=True):
    person = UserFactory.create(is_superuser=False)
    Officer.objects.create(user=person, title=title)
    if can_set:
        person.user_permissions.add(Permission.objects.get(codename='manage_hours'))
    return person


def term(letter, start, end, year=None):
    return Term.objects.create(term=letter, year=year or start.year, classes_start=start, classes_end=end)


class TermNowTests(TestCase):
    def setUp(self):
        clear_academic_calendar(self)
        self.b = term('B', datetime.date(2026, 10, 19), datetime.date(2026, 12, 11))
        self.c = term('C', datetime.date(2027, 1, 13), datetime.date(2027, 3, 5))
        term('E1', datetime.date(2027, 5, 20), datetime.date(2027, 6, 25))

    def test_the_term_in_classes_or_the_next_to_start(self):
        self.assertEqual(terms.term_now(datetime.date(2026, 11, 2)), self.b)
        self.assertEqual(terms.term_now(datetime.date(2026, 12, 11)), self.b)
        # In winter break, officers set C's
        self.assertEqual(terms.term_now(datetime.date(2026, 12, 15)), self.c)

    def test_none_for_e_terms_or_with_nothing_typed_in(self):
        self.assertIsNone(terms.term_now(datetime.date(2027, 6, 1)))
        clear_academic_calendar(self)
        self.assertIsNone(terms.term_now(datetime.date(2026, 11, 2)))


class ShowingTests(TestCase):
    def test_only_people_on_exec_in_the_term(self):
        clear_academic_calendar(self)
        today = timezone.localdate()
        now, before = term('A', today - 5 * DAY, today + 30 * DAY), term('D', today - 90 * DAY, today - 40 * DAY)
        on_exec, former = officer(), UserFactory.create()
        location = LocationFactory.create()
        for person, when in ((on_exec, now), (on_exec, before), (former, now)):
            OfficeHour.objects.create(officer=person, term=when, day=1, location=location,
                                      hour_start=datetime.time(10), hour_end=datetime.time(11))
        self.assertEqual([(slot.officer, slot.term) for slot in office_hours.showing()], [(on_exec, now)])
        # Leaving exec takes them off at once
        on_exec.exec_position.delete()
        self.assertFalse(office_hours.showing().exists())


class ReminderTests(TestCase):
    def setUp(self):
        clear_academic_calendar(self)
        self.today = timezone.localdate()
        self.set, self.unset = officer('President'), officer('Treasurer')
        self.no_right = officer('Webmaster', can_set=False)

    def test_everyone_on_exec_on_the_first_day(self):
        starting = term('C', self.today, self.today + 50 * DAY)
        self.assertEqual(jobs.office_hours_reminders(), '2 officers reminded.')
        message, = mail.outbox
        self.assertEqual(sorted(message.bcc or message.to), sorted([self.set.email, self.unset.email]))
        self.assertIn('Set your office hours for %s' % starting.code, message.subject)
        self.assertIn('/my/office-hours/', message.body)

    def test_a_week_later_only_those_with_none(self):
        started = term('C', self.today - office_hours.REMIND_AGAIN * DAY, self.today + 40 * DAY)
        OfficeHour.objects.create(officer=self.set, term=started, day=2, location=LocationFactory.create(),
                                  hour_start=datetime.time(10), hour_end=datetime.time(11))
        self.assertEqual(jobs.office_hours_reminders(), '1 officer reminded.')
        message, = mail.outbox
        self.assertEqual(message.bcc or message.to, [self.unset.email])

    def test_a_reminder_that_could_not_be_sent_is_tried_again(self):
        job, = [job for job in all_jobs() if job.name == 'office-hours-reminders']
        self.assertTrue(job.retry)
        term('C', self.today, self.today + 50 * DAY)
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('refused')):
            self.assertRaises(OSError, job.function)  # the job fails, so the next hour's run is another try

    def test_nothing_on_other_days_or_for_e_terms(self):
        term('B', self.today - 3 * DAY, self.today + 40 * DAY)
        term('E1', self.today, self.today + 30 * DAY)
        self.assertEqual(jobs.office_hours_reminders(), '')
        self.assertEqual(mail.outbox, [])
