"""The test runner: Django's own, made safe for ``--keepdb`` with parallel runs on SQLite, and loading the reference
files' ``everywhere`` lists into the test database once it is migrated, with WPI's 2026 to 2027 academic year, which
the tests are written against."""
import datetime
import glob
import json
import os

from django.apps import apps
from django.db import connections
from django.db.models.signals import post_migrate, pre_migrate
from django.test.runner import DiscoverRunner

from data.reference import EVERYWHERE, entries, load


def _apps_with_models():
    return [config for config in apps.get_app_configs() if config.models_module]


def count_before(sender, **kwargs):
    # pre_migrate comes once per app, all before the first migration runs.
    if sender is _apps_with_models()[0]:
        global _before
        _before = reference_counts()


def load_reference(sender, **kwargs):
    # post_migrate comes once per app; the last one comes after every permission is made. Parallel workers copy the
    # database after this, so each copy has the lists, and they are new processes, which get the environment.
    if sender is _apps_with_models()[-1]:
        after = reference_counts()
        os.environ[MADE_BY_MIGRATIONS] = json.dumps(sorted(label for label, count in after.items()
                                                           if count > _before.get(label, 0)))
        load(tier=EVERYWHERE)
        load_test_year()


#: The environment variable holding, as JSON, the reference lists that gained rows while the test database migrated,
#: which only a migration can have done. A kept database (``--keepdb``) is counted too: only its new migrations run.
MADE_BY_MIGRATIONS = 'LNL_REFERENCE_MADE_BY_MIGRATIONS'
_before = {}


def reference_counts():
    """How many rows each reference list has, by label; 0 for a table not made yet. A migration never seeds: a new
    list or row goes in the reference files."""
    tables = set(connections['default'].introspection.table_names())
    counts = {}
    for label in {entry['model'] for entry in entries()}:
        model = apps.get_model(label)
        counts[label] = model._base_manager.count() if model._meta.db_table in tables else 0
    return counts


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
        pre_migrate.connect(count_before, dispatch_uid='count_before')
        post_migrate.connect(load_reference, dispatch_uid='load_reference')
        try:
            return super().setup_databases(**kwargs)
        finally:
            post_migrate.disconnect(dispatch_uid='load_reference')
            pre_migrate.disconnect(dispatch_uid='count_before')
