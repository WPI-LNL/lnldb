"""Event rules in the admin: the jobs, pages and quotes go by its numbers and say them, and it takes none that would stop a
job. Every name here is invented."""
import datetime

from django.contrib.auth.models import Permission
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from django.utils.formats import date_format

from data.tests.util import ViewTestCase
from events import checkin, home, jobs, surveys
from events.models import Event2019, EventRules, ReportReminder
from events.progress import span
from events.states import State
from pdfs.views import _event_html

from .generators import Event2019Factory, LeadFactory, UserFactory

DAY = datetime.timedelta(days=1)


def set_rules(**values):
    EventRules.objects.update_or_create(pk=1, defaults=values)


def event_in(days, **values):
    start = timezone.now() + days * DAY
    return Event2019Factory.create(**(dict(
        event_name='Spring Gala', state=State.CONFIRMED if days > 0 else State.HAPPENED, datetime_start=start,
        datetime_end=start + DAY / 12, contact=UserFactory.create(email='client@example.com')) | values))


class RulesTests(TestCase):
    def test_what_is_refused(self):
        rules = EventRules()
        for right in ('1', '2, 9', '1,8,15,22,365'):
            rules.report_reminder_days = right
            rules.full_clean()
        self.assertEqual(rules.remind_after, [1, 8, 15, 22, 365])
        for name, wrong in (('report_reminder_days', ('', '0', '-1, 8', '8, 1', '3, 3', '1; 8', '1,', 'one', '366')),
                            ('survey_open_days', (30, 10, -1)), ('survey_send_days', (0,)), ('check_in_hours', (-1, 169)),
                            ('missing_payer_days', (0, -7)), ('missing_chief_days', (0,)), ('quote_days', (0,))):
            for value in wrong:
                with self.subTest(name=name, value=value), self.assertRaises(ValidationError):
                    EventRules(**{name: value}).full_clean()

    def test_how_far_ahead_in_words(self):
        self.assertEqual([span(days) for days in (1, 3, 7, 10, 14, 21)],
                         ['day', 'three days', 'week', '10 days', 'two weeks', 'three weeks'])

    def test_surveys_go_by_the_rules_days(self):
        event = event_in(-12)
        self.assertEqual((surveys.due().count(), surveys.is_open(event)), (1, True))
        set_rules(survey_send_days=5, survey_open_days=11)
        self.assertEqual((surveys.due().count(), surveys.is_open(event), surveys.plan(event)), (0, False, 'Will not be sent'))

    def test_check_in_closes_after_the_rules_hours(self):
        event = event_in(-0.25)  # over for four hours
        self.assertTrue(checkin.open_events().filter(pk=event.pk).exists())
        set_rules(check_in_hours=2)
        self.assertFalse(checkin.open_events().filter(pk=event.pk).exists())
        self.assertFalse(checkin.not_over(Event2019.objects.all()).exists())
        self.assertEqual(checkin.closes_at(event), event.datetime_end + datetime.timedelta(hours=2))

    def test_report_reminders_go_on_the_rules_days(self):
        LeadFactory.create(event=event_in(-3), crew_chief=UserFactory.create(email='chief@example.com'))
        set_rules(report_reminder_days='4, 9')
        self.assertEqual(jobs.report_reminders(), '')
        set_rules(report_reminder_days='2, 9')
        self.assertEqual([jobs.report_reminders(), jobs.report_reminders()], ['1 reminder sent.', ''])
        self.assertEqual(ReportReminder.objects.count(), 1)

    def test_missing_payers_look_as_far_ahead_as_the_rules_say(self):
        event_in(25)
        self.assertEqual(jobs.missing_payers(), '')
        set_rules(missing_payer_days=28)
        self.assertEqual(jobs.missing_payers(), '1 event with no payer.')
        self.assertIn('happen in the next four weeks, but', mail.outbox[0].body)

    def test_missing_chiefs_look_as_far_ahead_as_the_rules_say(self):
        event_in(9)
        self.assertEqual(jobs.no_lead(), '')
        set_rules(missing_chief_days=10)
        self.assertEqual(jobs.no_lead(), '1 event missing a crew chief.')
        self.assertEqual(mail.outbox[0].subject, '1 event in the next 10 days missing a crew chief')
        self.assertIn('These events are 10 days away or less and', mail.outbox[0].body)

    def test_a_quote_says_the_rules_note_and_expiry(self):
        set_rules(quote_days=30, quote_note='Prices <b>may</b> change.\nAsk us.')
        for new in (True, False):
            html = _event_html(event_in(9, uses_new_discounts=new))
            self.assertIn('Prices &lt;b&gt;may&lt;/b&gt; change.<br>Ask us.', html)
            self.assertNotIn('expected charges', html)
            if new:
                self.assertIn('Expires on: %s' % date_format(timezone.localtime() + 30 * DAY, 'F j, Y'), html)
        set_rules(quote_note='')
        self.assertNotIn('Prices', _event_html(event_in(9, uses_new_discounts=True)))

    def test_an_estimate_says_the_estimate_note_and_a_quote_the_quote_note(self):
        set_rules(quote_note='Quoted words.', estimate_note='Estimated words.')
        event = event_in(9, uses_new_discounts=True)
        for word, says, not_says in (('QUOTE', 'Quoted', 'Estimated'), ('ESTIMATE', 'Estimated', 'Quoted'),
                                     ('PREVIEW: ESTIMATE', 'Estimated', 'Quoted')):
            html = _event_html(event, word)
            self.assertIn('%s words.' % says, html)
            self.assertNotIn('%s words.' % not_says, html)


class HomeTests(ViewTestCase):
    def titles(self):
        return {section.key: (section.title, len(section.rows), section.empty) for section in
                home._for_running_events(self.user, timezone.now(), lambda key: key in ('chief-week', 'payers'))}

    def test_home_looks_as_far_as_the_emails(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('view_events', 'view_hidden_event')))
        event_in(25)
        self.assertEqual(self.titles(), {
            'chief-week': ('Missing a chief this week', 0, 'Every event this week has its chiefs.'),
            'payers': ('No payer yet', 0, 'Every event in the next three weeks has someone to pay for it.')})
        set_rules(missing_chief_days=28, missing_payer_days=30)
        found = self.titles()
        self.assertEqual(found['chief-week'][:2], ('Missing a chief in the next four weeks', 1))
        self.assertEqual(found['payers'][1:], (1, 'Every event in the next 30 days has someone to pay for it.'))
