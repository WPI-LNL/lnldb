# -*- coding: utf-8 -*-
from __future__ import unicode_literals
from data.tests.util import ViewTestCase
from django.core.management import call_command
from django.utils import timezone
from . import generators
from events.models import Category, Service, ServiceInstance
from events.tests.generators import Event2019Factory
import logging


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

    def test_event_start_end_emails(self):
        self.setup()

        self.event1.datetime_start = timezone.now()
        self.event1.save()

        # Try with start email (should return nothing)
        self.assertIsNone(generators.generate_event_start_end_emails())

        self.event1.datetime_start = timezone.now() + timezone.timedelta(hours=-1)
        self.event1.datetime_end = timezone.now()
        self.event1.save()

        # Try with strike email
        self.assertIsNone(generators.generate_event_start_end_emails())
