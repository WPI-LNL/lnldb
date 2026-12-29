"""The test runner: Django's own, made safe for ``--keepdb`` with parallel runs on SQLite, and loading the reference
files' ``everywhere`` lists into the test database once it is migrated, with WPI's 2026 to 2027 academic year, which
the tests are written against."""
import datetime
import glob
import json
import os

from django.apps import apps
from django.db import connections
from django.db.models.signals import post_migrate
from django.test.runner import DiscoverRunner

from data.reference import EVERYWHERE, entries, load


def load_reference(sender, **kwargs):
    # post_migrate comes once per app; the last one comes after every permission is made. Parallel workers copy the
    # database after this, so each copy has the lists.
    if sender is [config for config in apps.get_app_configs() if config.models_module][-1]:
        # A database kept from an earlier run (--keepdb) has every list already, and says nothing. Parallel workers
        # are new processes, which get the environment.
        missing = any(what == 'missing' for _, what in load(tier=EVERYWHERE, check=True).counts)
        os.environ[MADE_BY_MIGRATIONS] = json.dumps(made_by_migrations() if missing else None)
        load(tier=EVERYWHERE)
        load_test_year()


#: The environment variable holding, as JSON, the reference lists that had rows before the load, which only a migration
#: can have made (``made_by_migrations``), or null on a database kept from an earlier run.
MADE_BY_MIGRATIONS = 'LNL_REFERENCE_MADE_BY_MIGRATIONS'


def made_by_migrations():
    """The labels of the reference lists that have rows. A migration never seeds: a new list or row goes in the
    reference files."""
    labels = {entry['model'] for entry in entries()}
    return sorted(label for label in labels if apps.get_model(label)._base_manager.exists())


#: The academic year the test database gets: the one a migration seeded before the collapse.
TEST_YEAR = (datetime.date(2026, 8, 1), datetime.date(2027, 8, 9))


def load_test_year():
    """The terms and academic days of ``TEST_YEAR`` from ``events/data/``, as ``load_terms`` makes them."""
    from events.management.commands.load_terms import read_days, read_terms
    from events.models import CalendarNote, Term
    first, last = TEST_YEAR
    for letter, year, start, end in read_terms():
        if first <= start <= last:
            Term.objects.get_or_create(term=letter, year=year, defaults={'classes_start': start, 'classes_end': end})
    for title, start, end in read_days():
        if first <= start <= last:
            CalendarNote.objects.get_or_create(title=title, start=start, defaults={'end': end, 'audience': 'public'})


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
