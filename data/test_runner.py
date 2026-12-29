"""The test runner: Django's own, made safe for ``--keepdb`` with parallel runs on SQLite, and loading the reference
files' ``everywhere`` lists into the test database once it is migrated."""
import glob
import os

from django.apps import apps
from django.db import connections
from django.db.models.signals import post_migrate
from django.test.runner import DiscoverRunner

from data.reference import EVERYWHERE, load


def load_reference(sender, **kwargs):
    # post_migrate comes once per app; the last one comes after every permission is made. Parallel workers copy the
    # database after this, so each copy has the lists.
    if sender is [config for config in apps.get_app_configs() if config.models_module][-1]:
        load(tier=EVERYWHERE)


class TestRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        # Under --keepdb Django reuses each worker's copy of a file database as it is, so a copy made before a new
        # migration would miss it. Copying again takes a few milliseconds, so throw the copies away every run.
        if self.keepdb and self.parallel > 1:
            for conn in connections.all():
                name = conn.settings_dict.get('TEST', {}).get('NAME')
                if conn.vendor == 'sqlite' and name:
                    root, ext = os.path.splitext(name)
                    for copy in glob.glob(f'{glob.escape(root)}_*{ext}'):
                        os.remove(copy)
        post_migrate.connect(load_reference, dispatch_uid='load_reference')
        try:
            return super().setup_databases(**kwargs)
        finally:
            post_migrate.disconnect(dispatch_uid='load_reference')
