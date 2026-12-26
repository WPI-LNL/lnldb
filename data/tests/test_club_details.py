"""Club details in the admin: what pages, emails and PDFs say comes from its row, and a row that isn't there breaks
nothing. Every address and place here is invented."""
import importlib
import json
import re
from pathlib import Path
from unittest import mock

from django.apps import apps
from django.contrib.auth.models import Permission
from django.core import mail
from django.db import DatabaseError, connection
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.forms import RepeaterAgreementForm
from crispy_forms.utils import render_crispy_form
from data.jobs import run_due
from data.models import ClubDetails
from data.tests.util import ViewTestCase
from emails.generators import BillingEmailGenerator, DefaultLNLEmailGenerator
from events import tell
from events.models import EventRules
from events.tests.generators import Event2019Factory
from pdfs.views import _event_html


def set_club(**values):
    club = ClubDetails.load()
    for name, value in values.items():
        setattr(club, name, value)
    club.save()


class ReadersTests(TestCase):
    def test_a_bill_says_the_new_address(self):
        set_club(email='club@example.com', treasurer_email='money@example.com', vp_email='second@example.com',
                 street='1 Elm Street', city='Springfield, MA', zip_code='01234-5678', phone='', care_of='')
        for new in (True, False):
            event = Event2019Factory.create(event_name='Show', uses_new_discounts=new)
            html = _event_html(event)
            for words in ('club@example.com', 'second@example.com', '1 Elm Street', 'Springfield, MA'):
                self.assertIn(words, html)
            self.assertNotIn('wpi.edu</a>', html)
            self.assertNotIn('c/o', html)
            self.assertNotIn('Office:', html)
        for template in ('finance/brf_pdf.html', 'finance/frrf_pdf.html', 'finance/multibill_invoice.html'):
            html = ' '.join(render_to_string(template, {}).split())
            self.assertIn('1 Elm Street', html)
            self.assertRegex(html, r'Springfield, MA 01234<')
            self.assertIn('club@example.com', html)
        self.assertIn('money@example.com', render_to_string('finance/multibill_invoice.html', {}))

    def test_emails_go_to_the_new_addresses(self):
        set_club(email='club@example.com', treasurer_email='money@example.com', vp_list_email='list@example.com')
        DefaultLNLEmailGenerator(body='Hello').send()
        tell.tell_exec_now('Hello', 'Hello')
        BillingEmailGenerator(Event2019Factory.create(event_name='Show'), to_emails=['client@example.com']).send()
        club, told, bill = mail.outbox
        self.assertEqual((club.to, told.to, bill.bcc, bill.reply_to),
                         (['club@example.com'], ['list@example.com'], ['money@example.com'], ['money@example.com']))
        self.assertIn('mailto:club@example.com', club.alternatives[0][0])

    def test_no_template_types_an_address_of_the_clubs(self):
        """But 500.html, which can't read the database."""
        typed = [str(path) for path in Path('site_tmpl').rglob('*') if path.suffix in ('.html', '.txt')
                 and path.name != '500.html'
                 and re.search(r'lnl[\w-]*@wpi\.edu|100 Institute|831-5595|legal/opt-out', path.read_text(encoding='utf-8'))]
        self.assertEqual(typed, [])

    def test_what_is_typed_shows_as_text(self):
        """A link's address and a note are drawn by a template, so neither can hold a tag of HTML or of Django's."""
        set_club(repeater_guidelines_url='https://example.com/"><b>{% now "Y" %}', callers_note='<b>Call</b> {email}',
                 slack_url='https://example.com/')
        form = render_crispy_form(RepeaterAgreementForm(onboarding=True))
        self.assertIn('https://example.com/&quot;&gt;&lt;b&gt;{% now &quot;Y&quot; %}', form)
        page = Template('{% load lnldb_tags slack %}{% club_details as club %}{{ club.for_campus_police.0 }} {{ "#sound"|slack }}')
        self.assertEqual(page.render(Context()), '&lt;b&gt;Call&lt;/b&gt; lnl@wpi.edu '
                                                 '[#sound](https://example.com/app_redirect?channel=sound)')


class RowTests(ViewTestCase):
    def reads(self, url):
        with CaptureQueriesContext(connection) as queries:
            self.assertOk(self.client.get(url))
        return sum('FROM %s' % connection.ops.quote_name('data_clubdetails') in query['sql'] for query in queries)

    def test_read_once_a_request(self):
        url = reverse('accounts:preferences')  # in its footer and in four places of its own
        self.assertEqual([self.reads(url), self.reads(url)], [1, 1])
        set_club(news_email='news@example.com')
        self.assertContains(self.client.get(url), 'news@example.com')

    def test_read_once_a_scheduled_job(self):
        def job():
            return ' '.join(ClubDetails.load().phone for _ in range(3))
        with mock.patch('data.jobs.all_jobs', return_value=[mock.Mock(function=job)]) as jobs:
            jobs.return_value[0].name = 'invented'
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(run_due(only='invented')[0].message, '508-831-5595 508-831-5595 508-831-5595')
        self.assertEqual(sum('data_clubdetails' in query['sql'] for query in queries), 1)
        with self.assertNumQueries(2):
            ClubDetails.load(), ClubDetails.load()

    def test_no_row_gives_the_defaults(self):
        ClubDetails.objects.all().delete()
        EventRules.objects.all().delete()
        self.assertContains(self.client.get(reverse('accounts:preferences')), 'lnl-news@wpi.edu')
        self.assertEqual(EventRules.load().remind_after, [1, 8, 15, 22])
        self.assertFalse(ClubDetails.objects.exists() or EventRules.objects.exists())

    def test_a_database_that_does_not_answer_gives_the_defaults(self):
        with mock.patch.object(ClubDetails.objects, 'filter', side_effect=DatabaseError):
            self.assertEqual(ClubDetails.load().webmaster_email, 'lnl-w@wpi.edu')

    def test_there_is_never_a_second_row(self):
        ClubDetails.objects.create(phone='1')
        self.assertEqual(list(ClubDetails.objects.values_list('pk', 'phone')), [(1, '1')])

    def test_the_row_starts_from_the_settings_a_site_has(self):
        migration = importlib.import_module('data.migrations.0032_club_details')
        ClubDetails.objects.all().delete()
        with override_settings(EMAIL_TARGET_T='money@example.com', REPEATER_GUIDELINES_URL='https://example.com/radios'):
            migration.make_the_row(apps, None)
        club = ClubDetails.objects.get()
        self.assertEqual((club.treasurer_email, club.repeater_guidelines_url, club.secretary_email),
                         ('money@example.com', 'https://example.com/radios', 'lnl-s@wpi.edu'))
        migration.make_the_row(apps, None)
        self.assertEqual(ClubDetails.objects.get().treasurer_email, 'money@example.com')


class AdminTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=('change_clubdetails', 'change_eventrules')))

    def test_an_officer_may_change_both(self):
        officer = next(group['fields']['permissions'] for group in json.loads(Path('fixtures/groups.json').read_text('utf-8'))
                       if group['fields']['name'] == 'Officer')
        self.assertIn(['change_clubdetails', 'data', 'clubdetails'], officer)
        self.assertIn(['change_eventrules', 'events', 'eventrules'], officer)

    def test_an_address_that_could_break_an_email_is_refused(self):
        url = reverse('admin:data_clubdetails_change', args=[1])
        typed = {field.name: getattr(ClubDetails.load(), field.name) for field in ClubDetails._meta.fields}
        for wrong in ({'treasurer_email': 'a@example.com\nBcc: b@example.com'}, {'email': 'a@example.com, b@example.com'},
                      {'privacy_url': 'javascript:alert(1)'}):
            self.assertOk(self.client.post(url, {**typed, **wrong}))
            self.assertEqual(ClubDetails.objects.get().treasurer_email, 'lnl-t@wpi.edu')
            self.assertIn(list(wrong)[0], self.client.post(url, {**typed, **wrong}).context['adminform'].form.errors)
        self.assertRedirects(self.client.post(url, {**typed, 'treasurer_email': 'money@example.com'}),
                             reverse('admin:data_clubdetails_changelist'), fetch_redirect_response=False)
        self.assertEqual(ClubDetails.load().treasurer_email, 'money@example.com')

    def test_neither_can_be_deleted_or_added_twice(self):
        self.user.is_superuser = True
        self.user.save()
        ClubDetails.objects.all().delete()
        for name in ('data_clubdetails', 'events_eventrules'):
            # The list opens the row, and makes it when there is none
            self.assertRedirects(self.client.get(reverse('admin:%s_changelist' % name)),
                                 reverse('admin:%s_change' % name, args=[1]))
            self.assertOk(self.client.get(reverse('admin:%s_add' % name)), 403)
            self.assertOk(self.client.post(reverse('admin:%s_delete' % name, args=[1]), {'post': 'yes'}), 403)
