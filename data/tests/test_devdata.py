"""devdata, the invented rows for a development database (``data/devdata.py``, ``manage.py devdata``)."""
from io import StringIO

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from data.devdata import APPS, NO_ROWS, PASSWORD
from data.navigation import destinations


def counts():
    return {model._meta.label: model._base_manager.count() for model in apps.get_models()
            if model._meta.app_label in APPS and model._meta.managed and not model._meta.proxy}


@override_settings(DEBUG=True)
class DevdataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('devdata', stdout=StringIO())

    def test_running_it_again_adds_nothing(self):
        before = counts()
        call_command('devdata', stdout=StringIO())
        self.assertEqual({label: (before[label], count) for label, count in counts().items() if before[label] != count},
                         {})

    def test_every_model_has_rows_or_a_reason_not_to(self):
        found = counts()
        self.assertEqual([label for label in NO_ROWS if label not in found], [], 'NO_ROWS names a model that is gone')
        self.assertEqual([label for label, count in found.items() if not count and label not in NO_ROWS], [])

    def test_every_menu_entry_opens_for_the_sample_officer(self):
        officer = get_user_model().objects.get(username='sample-officer')
        self.assertTrue(self.client.login(username='sample-officer', password=PASSWORD))
        broken = []
        for page in destinations(officer):
            status = self.client.get(page.url).status_code
            if status >= 400:
                broken.append((page.where, page.label, page.url, status))
        self.assertEqual(broken, [])

    def test_it_refuses_a_database_with_people_it_did_not_make(self):
        get_user_model().objects.create(username='someone-real')
        with self.assertRaisesMessage(CommandError, 'people'):
            call_command('devdata', stdout=StringIO())


class RefusalTests(TestCase):
    def test_it_refuses_with_debug_off(self):
        with self.assertRaisesMessage(CommandError, 'DEBUG'):
            call_command('devdata', stdout=StringIO())
