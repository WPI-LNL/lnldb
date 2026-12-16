"""The test runner: Django's own, made safe for ``--keepdb`` with parallel runs on SQLite."""
import glob
import os

from django.db import connections
from django.test.runner import DiscoverRunner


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
        return super().setup_databases(**kwargs)
