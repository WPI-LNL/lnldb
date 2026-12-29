"""devdata, the invented rows for a development database (``data/devdata.py``, ``manage.py devdata``)."""
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from data.devdata import APPS, FOREIGN_LIMIT, NO_ROWS, PASSWORD
from data.navigation import destinations


def ours():
    """The apps in this repository, not the libraries: a new app is counted without anyone listing it."""
    root = Path(__file__).resolve().parents[2]
    return [config for config in apps.get_app_configs()
            if root in Path(config.path).resolve().parents and 'site-packages' not in config.path]


def counts():
    return {model._meta.label: model._base_manager.count() for config in ours() for model in config.get_models()
            if model._meta.managed and not model._meta.proxy}


@override_settings(DEBUG=True)
class DevdataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('devdata', stdout=StringIO())

    def test_running_it_again_on_a_later_day_adds_nothing(self):
        before = counts()
        later = timezone.localdate() + timedelta(days=3)
        with mock.patch('data.devdata.timezone.localdate', return_value=later):
            call_command('devdata', stdout=StringIO())
        self.assertEqual({label: (before[label], count) for label, count in counts().items() if before[label] != count},
                         {}, 'Find each row by a name, not by a date that moves with today.')

    def test_every_model_has_rows_or_a_reason_not_to(self):
        found = counts()
        self.assertEqual([label for label in NO_ROWS if label not in found], [], 'NO_ROWS names a model that is gone')
        self.assertEqual([label for label, count in found.items() if not count and label not in NO_ROWS], [],
                         "Give each its rows in its app's devdata.py (an app's own needs its name in APPS in "
                         "data/devdata.py), or say in NO_ROWS why it has none.")

    def test_every_app_with_models_runs_its_part(self):
        self.assertEqual([config.label for config in ours() if config.label not in APPS and any(
            model._meta.managed for model in config.get_models())], [])

    def test_every_menu_entry_opens_for_the_sample_officer(self):
        officer = get_user_model().objects.get(username='sample-officer')
        self.assertTrue(self.client.login(username='sample-officer', password=PASSWORD))
        broken = []
        for page in destinations(officer):
            status = self.client.get(page.url).status_code
            if status >= 400:
                broken.append((page.where, page.label, page.url, status))
        self.assertEqual(broken, [])

    def test_a_developers_own_account_is_fine_and_a_copy_of_production_is_refused(self):
        get_user_model().objects.create(username='my-own-account')
        call_command('devdata', stdout=StringIO())
        get_user_model().objects.bulk_create(get_user_model()(username='person-%d' % n) for n in range(FOREIGN_LIMIT))
        with self.assertRaisesMessage(CommandError, 'people'):
            call_command('devdata', stdout=StringIO())


class RefusalTests(TestCase):
    def test_it_refuses_with_debug_off(self):
        with self.assertRaisesMessage(CommandError, 'DEBUG'):
            call_command('devdata', stdout=StringIO())
