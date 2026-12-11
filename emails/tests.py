# -*- coding: utf-8 -*-
from __future__ import unicode_literals
from data.tests.util import ViewTestCase
from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from . import generators
from events.models import Category, Service, ServiceInstance
from events.tests.generators import Event2019Factory
import logging
from unittest import mock


logging.disable(logging.WARNING)


class EmailTestCase(ViewTestCase):
    def setup(self):
        self.event1 = Event2019Factory.create(event_name="All set")
        self.event2 = Event2019Factory.create(event_name="Need Chiefs")
        self.event2.datetime_setup_complete = timezone.now() + timezone.timedelta(days=1)
        self.event2.datetime_start = timezone.now() + timezone.timedelta(days=2)
        self.event2.datetime_end = timezone.now() + timezone.timedelta(days=3)
        self.event2.approved = True
        self.event2.save()

        self.lighting = Category.objects.create(name="Lighting")
        self.sound = Category.objects.create(name="Sound")
        self.l1 = Service.objects.create(shortname="L1", longname="Basic Lighting", base_cost=10.00, addtl_cost=5.00,
                                         category=self.lighting)
        self.s1 = Service.objects.create(shortname="S1", longname="Basic Sound", base_cost=10.00, addtl_cost=5.00,
                                         category=self.sound)

        self.service1 = ServiceInstance.objects.create(service=self.l1, event=self.event1)
        self.service2 = ServiceInstance.objects.create(service=self.s1, event=self.event2)

    def test_management_command(self):
        # Test send_start_end command
        args = []
        opts = {}
        call_command('send_start_end', *args, **opts)

    def test_send_if_necessary(self):
        self.setup()

        # Setup event
        self.event1.datetime_end = timezone.now() + timezone.timedelta(days=-1)
        self.event1.approved = True
        self.event1.send_survey = True
        self.event1.contact = self.user
        self.event1.save()

        generators.send_survey_if_necessary(self.event1)
        self.assertTrue(self.event1.survey_sent)

        # Check that it returns nothing if survey already sent
        self.assertIsNone(generators.send_survey_if_necessary(self.event1))

    def start_one_end_one(self):
        """ event1 starts this minute and event2 ends this minute. """
        self.setup()
        now = timezone.now()
        # Hold the clock, so the minute can't turn over between saving the events and looking for them.
        clock = mock.patch('emails.generators.timezone.now', return_value=now)
        clock.start()
        self.addCleanup(clock.stop)
        self.event1.approved = True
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
        for field, value in (('approved', False), ('cancelled', True), ('visibility', 'members'),
                             ('visibility', 'officers')):
            for event in (self.event1, self.event2):
                type(event).objects.filter(pk=event.pk).update(
                    **dict({'approved': True, 'cancelled': False, 'visibility': 'public'},
                           **{field: value}))
            generators.generate_event_start_end_emails()
            self.assertEqual(mail.outbox, [], field)

    @override_settings(SEND_START_END_EMAILS=False)
    def test_event_start_end_emails_off(self):
        self.start_one_end_one()
        generators.generate_event_start_end_emails()
        self.assertEqual(mail.outbox, [])
