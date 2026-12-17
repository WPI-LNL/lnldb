# -*- coding: utf-8 -*-
from __future__ import unicode_literals
from data.tests.util import ViewTestCase
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.management import call_command
from django.template.loader import render_to_string
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from . import generators
from events.models import Category, Service, ServiceInstance
from events.tests.generators import mark, Event2019Factory
from finance.models import Billing
import logging
from unittest import mock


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

    def test_a_training_request_keeps_its_links(self):
        from projection.models import PITLevel
        self.user.user_permissions.add(Permission.objects.get(codename='view_pits'))
        self.user.first_name = '<i>Pat</i>'
        self.user.save()
        level = PITLevel.objects.create(name_short='P1', name_long='PIT1', ordering=1)
        self.client.post(reverse('projection:pit-request'), {'level': level.pk})
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn('<strong>Projectionist:</strong> &lt;i&gt;Pat&lt;/i&gt;', html)
        self.assertIn("'>Review</a>", html)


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
