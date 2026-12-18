# -*- coding: utf-8 -*-
from __future__ import unicode_literals
from data.tests.util import ViewTestCase
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from . import generators
from events.models import Category, Service, ServiceInstance
from events.tests.generators import mark, Event2019Factory
from finance.models import Billing
import logging
import pathlib
import re
from unittest import mock

from . import previews


logging.disable(logging.WARNING)


class BodyTests(ViewTestCase):
    def test_what_people_typed_is_text_and_not_html(self):
        event = Event2019Factory.create(event_name='Show')
        body = 'They said: <b>yes</b> & more\nhttps://example.test/'
        for email in (generators.DefaultLNLEmailGenerator(body=body), generators.EventEmailGenerator(event=event, body=body),
                      generators.BillingEmailGenerator(event=event, body=body)):
            html = email.email.alternatives[0][0]
            self.assertIn('They said: &lt;b&gt;yes&lt;/b&gt; &amp; more<br>', html)
            self.assertIn('<a href="https://example.test/"', html)

    def test_every_pay_link_in_a_bill_email_carries_its_key(self):
        event = Event2019Factory.create(event_name='Show')
        link = '%s?verification=%s' % (reverse('events:worktag-form', args=[event.pk]), event.workday_form_hash)
        message = render_to_string('emails/email_billing_message.txt', {'billing': Billing(event=event)})
        self.assertIn(link, message)
        email = generators.BillingEmailGenerator(event=event, body='Thanks').email
        self.assertIn(link, email.body)
        self.assertIn(link, email.alternatives[0][0])

    def test_a_training_request_is_kept_when_the_mail_server_is_down(self):
        from projection.models import PITLevel, PitRequest
        for codename in ('view_pits', 'edit_pits'):
            self.user.user_permissions.add(Permission.objects.get(codename=codename))
        level = PITLevel.objects.create(name_short='P1', name_long='PIT1', ordering=1)
        with mock.patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=OSError('down')), \
                self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(reverse('projection:pit-request'), {'level': level.pk}), reverse('projection:grid'))
            asked = PitRequest.objects.get()
            self.client.post(reverse('projection:manage-request', args=[asked.pk]), {
                'main-level': level.pk, 'main-scheduled_for_0': '2030-01-05', 'main-scheduled_for_1': '20:00',
                'main-scheduled_for': '2030-01-05 20:00', 'main-approved': 'on'})
        asked.refresh_from_db()
        self.assertTrue(asked.approved)

    def test_a_training_request_keeps_its_links(self):
        from projection.models import PITLevel
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        self.user.first_name = '<i>Pat</i>'
        self.user.save()
        level = PITLevel.objects.create(name_short='P1', name_long='PIT1', ordering=1)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('projection:pit-request'), {'level': level.pk})
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn('Projectionist: &lt;i&gt;Pat&lt;/i&gt;', html)
        self.assertIn('<a href="https://lnl.wpi.edu%s"' % reverse('projection:pit-schedule'), html)


class EmailTestCase(ViewTestCase):
    def setup(self):
        self.event1 = Event2019Factory.create(event_name="All set")
        self.event2 = Event2019Factory.create(event_name="Need Chiefs")
        self.event2.datetime_setup_complete = timezone.now() + timezone.timedelta(days=1)
        self.event2.datetime_start = timezone.now() + timezone.timedelta(days=2)
        self.event2.datetime_end = timezone.now() + timezone.timedelta(days=3)
        mark(self.event2, approved=True)
        self.event2.save()

        self.lighting = Category.objects.create(name="Lighting")
        self.sound = Category.objects.create(name="Sound")
        self.l1 = Service.objects.create(longname="Basic Lighting", base_cost=10.00, addtl_cost=5.00,
                                         category=self.lighting)
        self.s1 = Service.objects.create(longname="Basic Sound", base_cost=10.00, addtl_cost=5.00,
                                         category=self.sound)

        self.service1 = ServiceInstance.objects.create(service=self.l1, event=self.event1)
        self.service2 = ServiceInstance.objects.create(service=self.s1, event=self.event2)

    def test_management_command(self):
        # Test send_start_end command
        args = []
        opts = {}
        call_command('send_start_end', *args, **opts)

    def start_one_end_one(self):
        """ event1 starts this minute and event2 ends this minute. """
        self.setup()
        now = timezone.now()
        # Hold the clock, so the minute can't turn over between saving the events and looking for them.
        clock = mock.patch('emails.generators.timezone.now', return_value=now)
        clock.start()
        self.addCleanup(clock.stop)
        mark(self.event1, approved=True)
        self.event1.datetime_start = now
        self.event1.save()
        self.event2.datetime_start = now - timezone.timedelta(hours=2)
        self.event2.datetime_end = now
        self.event2.save()

    @override_settings(SEND_START_END_EMAILS=True, EMAIL_TARGET_START_END='crew@example.com')
    def test_event_start_end_emails(self):
        """ Current events are found, and a start and an end in the same minute both get their email. """
        self.start_one_end_one()
        generators.generate_event_start_end_emails()
        self.assertEqual([(m.subject, m.to) for m in mail.outbox],
                         [("Events Starting Now", ['crew@example.com']), ("Events Ending Now", ['crew@example.com'])])
        self.assertIn("All set", mail.outbox[0].body)
        self.assertNotIn("Need Chiefs", mail.outbox[0].body)
        self.assertIn("Need Chiefs", mail.outbox[1].body)

    @override_settings(SEND_START_END_EMAILS=True)
    def test_event_start_end_emails_leave_events_out(self):
        self.start_one_end_one()
        for field, value in (('state', 'accepted'), ('state', 'cancelled'), ('visibility', 'members'),
                             ('visibility', 'officers')):
            for event in (self.event1, self.event2):
                type(event).objects.filter(pk=event.pk).update(
                    **dict({'state': 'confirmed', 'visibility': 'public'},
                           **{field: value}))
            generators.generate_event_start_end_emails()
            self.assertEqual(mail.outbox, [], field)

    @override_settings(SEND_START_END_EMAILS=False)
    def test_event_start_end_emails_off(self):
        self.start_one_end_one()
        generators.generate_event_start_end_emails()
        self.assertEqual(mail.outbox, [])


class EmailLookTests(SimpleTestCase):
    """Every email renders on the shared base, its text part is real text, and nothing is loaded from elsewhere."""

    def test_every_email_template_has_a_sample(self):
        root = pathlib.Path(__file__).resolve().parents[1] / 'site_tmpl'
        found = {p.relative_to(root).with_suffix('').as_posix() for p in root.glob('emails/email_*.html')}
        found |= {'finance/emails/billing_digest'}
        found -= {'emails/email_base'}
        self.assertEqual(found - {s[2] for s in previews.SAMPLES}, set())

    def test_every_email_renders(self):
        for key, *_ in previews.SAMPLES:
            with self.subTest(key):
                subject, html, text = previews.build(key)
                self.assertIn('WPI Lens and Lights', html)
                self.assertIn('mailto:lnl@wpi.edu', html)
                self.assertTrue(text.strip())

    def test_the_text_part_is_text(self):
        for key, *_ in previews.SAMPLES:
            with self.subTest(key):
                _, _, text = previews.build(key)
                self.assertNotRegex(text, r'&(amp|#\d+|#x[0-9a-f]+|quot|lt|gt);')
                self.assertNotRegex(text, r'</?[a-z][^>]*>')
                self.assertNotIn('\n\n\n', text)
        self.assertIn('Spring Fling & Battle of the Bands', previews.build('crew')[2])

    def test_nothing_is_loaded_from_elsewhere(self):
        for key, *_ in previews.SAMPLES:
            with self.subTest(key):
                _, html, _ = previews.build(key)
                self.assertNotIn('<img', html)
                self.assertNotIn('<link', html)
                self.assertNotIn('url(', html)
                self.assertNotRegex(html, r'src="https?:')

    def test_nothing_is_wider_than_a_phone(self):
        """#605: only Outlook's own table, inside its conditional comment, has a fixed width."""
        for key, *_ in previews.SAMPLES:
            with self.subTest(key):
                _, html, _ = previews.build(key)
                html = re.sub(r'<!--\[if mso\]>.*?<!\[endif\]-->', '', html, flags=re.S)
                widths = [int(w) for w in re.findall(r'width="(\d+)"', html)]
                widths += [int(w) for w in re.findall(r'(?<![-\w])width:\s*(\d+)px', html)]
                self.assertEqual([w for w in widths if w > 320], [])

    def test_the_opt_out_link_has_no_slash(self):
        """#995: the address with a trailing slash is a broken page."""
        _, html, text = previews.build('meeting-notice')
        self.assertIn('href="https://lnl.wpi.edu/legal/opt-out"', html)
        self.assertIn('https://lnl.wpi.edu/legal/opt-out\n', text)
        for key, *_ in previews.SAMPLES:
            self.assertNotIn('opt-out/', ''.join(previews.build(key)[1:]))

    def test_a_message_cannot_write_html(self):
        html = render_to_string('emails/email_generic.html', {'subject': 'Hi', 'body': '<b>bold</b> & co'})
        self.assertIn('&lt;b&gt;bold&lt;/b&gt; &amp; co', html)

    def test_the_welcome_greets_by_nickname_or_first_name(self):
        _, html, text = previews.build('welcome')
        self.assertIn('Hi Jordan,', text)
        context = {'new_member': previews.Person(first_name='Jordan', last_name='Lee', nickname='Jo'), 'meetings': []}
        self.assertIn('Hi Jo,', render_to_string('emails/email_welcome.txt', context))
        self.assertNotIn('outlook.office.com', html)


class EmailPreviewPageTests(ViewTestCase):
    """The preview is for officers, and sends nothing."""

    def test_officers_see_every_email(self):
        from django.contrib.auth.models import Group
        self.user.groups.add(Group.objects.get_or_create(name='Officer')[0])
        response = self.client.get(reverse('emails:preview-list'))
        self.assertEqual(response.status_code, 200)
        for key, *_ in previews.SAMPLES:
            self.assertOk(self.client.get(reverse('emails:preview', args=[key])))
            response = self.client.get(reverse('emails:preview-html', args=[key]) + '?nostyle=1')
            self.assertOk(response)
            self.assertNotIn(b'<style>', response.content)
        self.assertEqual(self.client.get(reverse('emails:preview', args=['nothing'])).status_code, 404)
        self.assertEqual(mail.outbox, [])

    def test_others_are_refused(self):
        self.assertEqual(self.client.get(reverse('emails:preview-list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('emails:preview-html', args=['welcome'])).status_code, 403)
